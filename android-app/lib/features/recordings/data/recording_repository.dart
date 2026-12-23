// =========================================================
//  recording_repository.dart — Gestion des enregistrements
// =========================================================
//  Crée des fichiers .ts dans le stockage externe accessible
//  de l'app (`/storage/emulated/0/Android/data/.../files/Recordings`)
//  et persiste leur métadonnées en SQLite.
//
//  Le contenu vidéo lui-même est écrit par le downloader HTTP Dart
//  pur (cf. http_recording_downloader.dart). Ce repo se contente de
//  gérer les chemins, les métadonnées et la liste — y compris la
//  recuperation d'orphelins au boot (Phase 1 / F-01).
// =========================================================

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite/sqflite.dart';

import '../../../core/app/app_platform.dart';
import '../../../core/observability/structured_logger.dart';
import '../../playlists/data/playlist_database.dart';
import '../../player/data/local_stream_relay.dart';
import '../domain/recording.dart';
import 'gallery_exporter.dart';
import 'http_recording_downloader.dart';
import 'nova_dvr_runtime.dart';
import 'nova_dvr_storage.dart';

// Le binaire de test ZUNO utilise le canal DVR pour les exports sans écran.
// Conserver aussi la publication existante sur les éditions Android sans DVR.
bool get _publishLocalRecordings => kNovaDvrLab ||
    (AppPlatform.isZuno && defaultTargetPlatform == TargetPlatform.android);

class RecordingRepository {
  RecordingRepository._({this.exportTimeout = const Duration(minutes: 25),
      NovaDvrStorage? storage}) : _storage = storage;
  static final RecordingRepository instance = RecordingRepository._();

  @visibleForTesting
  factory RecordingRepository.testing({
    Duration exportTimeout = const Duration(minutes: 25),
    NovaDvrStorage? storage,
  }) => RecordingRepository._(exportTimeout: exportTimeout, storage: storage);

  final Duration exportTimeout;
  final NovaDvrStorage? _storage;
  final _exportUntil = ValueNotifier<int?>(null);

  /// Échéance de la réponse du worker, indépendante du service DVR.
  ValueListenable<int?> get exportUntil => _exportUntil;

  bool _initialized = false;
  static bool get publishesToGallery => _publishLocalRecordings;
  final Map<int, Future<bool>> _publishing = {};
  final _cancelling = <int>{};

  String _galleryKey(Recording rec) =>
      '${rec.id}-${rec.startedAt}-${p.basename(rec.filePath)}';

  /// Le travail peut déjà être dans WorkManager ou attendre derrière un
  /// autre fichier. Une annulation confirmée ne doit jamais recréer ce travail.
  Future<bool> cancelDeviceCopy(Recording rec) async {
    final id = rec.id;
    if (!kNovaDvrLab || !rec.deviceCopyPending || id == null ||
        !_cancelling.add(id)) return false;
    try {
      if (!await GalleryExporter.cancelPublication(_galleryKey(rec))) return false;
      final db = await PlaylistDatabase.instance.database;
      await db.update('recordings', {'device_copy_status': 'CANCELLED'},
          where: 'id = ? AND device_copy_status = ?', whereArgs: [id, 'pending']);
      await _refresh();
      return _cache.any((r) => r.id == id && r.deviceCopyStatus == 'CANCELLED');
    } finally {
      _cancelling.remove(id);
    }
  }
  final StreamController<List<Recording>> _controller =
      StreamController<List<Recording>>.broadcast();
  List<Recording> _cache = const <Recording>[];

  Stream<List<Recording>> get stream => _controller.stream;
  List<Recording> get current => _cache;

  Future<void> initialize() async {
    if (_initialized) return;
    final Database db = await PlaylistDatabase.instance.database;

    await db.execute('''
      CREATE TABLE IF NOT EXISTS recordings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        channel_id TEXT NOT NULL,
        channel_name TEXT NOT NULL,
        program_title TEXT,
        file_path TEXT NOT NULL,
        started_at INTEGER NOT NULL,
        ended_at INTEGER,
        file_size_bytes INTEGER NOT NULL DEFAULT 0,
        channel_logo_url TEXT
      )
    ''');

    // Migration : la colonne `channel_logo_url` a été ajoutée plus tard.
    // Pour les bases existantes, on ALTER TABLE. Idempotent : si la colonne
    // existe déjà, SQLite throw une DatabaseException qu'on ignore.
    try {
      await db.execute(
        'ALTER TABLE recordings ADD COLUMN channel_logo_url TEXT',
      );
    } on DatabaseException catch (_) {
      // Colonne déjà présente — bénin
    }

    // Phase 1 / F-04 : colonne `stream_url` pour persister l'URL
    // upstream. Idempotente comme la precedente.
    try {
      await db.execute(
        'ALTER TABLE recordings ADD COLUMN stream_url TEXT',
      );
    } on DatabaseException catch (_) {
      // deja presente
    }

    // Phase 1 / F-03 : colonne `auto_stop_reason` pour distinguer
    // les causes d'arret automatique (et `interruptedByOsKill` pour
    // les orphelins recuperes par recoverOrphans — F-01).
    try {
      await db.execute(
        'ALTER TABLE recordings ADD COLUMN auto_stop_reason TEXT',
      );
    } on DatabaseException catch (_) {
      // deja presente
    }

    if (_publishLocalRecordings) {
      // Migration transactionnelle, y compris si le lecteur et le démarrage
      // ouvrent le dépôt simultanément. Les anciennes vidéos restent privées.
      await db.transaction((txn) async {
        final columns = await txn.rawQuery('PRAGMA table_info(recordings)');
        if (!columns.any((column) => column['name'] == 'device_copy_status')) {
          await txn.execute('ALTER TABLE recordings ADD COLUMN device_copy_status TEXT');
        }
      });
    }

    _initialized = true;
    await _refresh();
    if (_publishLocalRecordings) {
      // Un arrêt OS a pu survenir après la clôture du .ts et avant la fin
      // de la copie. MediaStore reconnaît la clé si la copie existe déjà.
      await resumeExports();
    }
  }

  Future<void> resumeExports() async {
    if (!_publishLocalRecordings || !_initialized) return;
    // Le canal LAB appartient au moteur, y compris au réveil sans activité.
    for (final rec in _cache.where((r) => r.deviceCopyPending)) {
      unawaited(_publishToDevice(rec));
    }
  }

  /// Dossier où stocker les .ts. Sur Android → externe (visible
  /// dans le file manager sous Android/data/...). Sur iOS →
  /// app documents.
  Future<Directory> getRecordingsDir() async {
    Directory? base;
    try {
      base = await getExternalStorageDirectory();
    } catch (_) {
      base = null;
    }
    base ??= await getApplicationDocumentsDirectory();
    final Directory dir = Directory(p.join(base.path, 'Recordings'));
    if (kNovaDvrLab) return NovaDvrStorage.instance.directory(fallback: dir);
    if (!await dir.exists()) {
      await dir.create(recursive: true);
    }
    return dir;
  }

  /// Crée un chemin de fichier suggéré pour un nouvel
  /// enregistrement.
  Future<String> createFilePath({
    required String channelName,
    String? programTitle,
    bool mp4 = false,
  }) async {
    final Directory dir = await getRecordingsDir();
    final DateTime now = DateTime.now();
    String safe(String s) => s.replaceAll(RegExp(r'[^\w\d\-_. ]+'), '_');
    final String stamp =
        '${now.year}${now.month.toString().padLeft(2, '0')}${now.day.toString().padLeft(2, '0')}'
        '-${now.hour.toString().padLeft(2, '0')}${now.minute.toString().padLeft(2, '0')}';
    final String slug = programTitle == null || programTitle.isEmpty
        ? safe(channelName)
        : '${safe(channelName)}-${safe(programTitle)}';
    // Sur LAB deux appuis REC dans la même minute doivent produire deux
    // rushes distincts, même si la première publication travaille encore.
    final suffix = _publishLocalRecordings ? '-${now.microsecondsSinceEpoch}' : '';
    final extension = mp4 ? 'mp4' : 'ts';
    return p.join(dir.path, '$slug-$stamp$suffix.$extension');
  }

  // ----- CRUD -----

  Future<Recording> startRecording({
    required String channelId,
    required String channelName,
    String? programTitle,
    required String filePath,
    String? channelLogoUrl,
    String? streamUrl,
  }) async {
    await initialize();
    final Database db = await PlaylistDatabase.instance.database;
    final Recording rec = Recording(
      id: null,
      channelId: channelId,
      channelName: channelName,
      programTitle: programTitle,
      filePath: filePath,
      startedAt: DateTime.now().millisecondsSinceEpoch,
      channelLogoUrl: channelLogoUrl,
      streamUrl: streamUrl,
    );
    final int id = await db.insert('recordings', rec.toMap());
    await _refresh();
    return rec.copyWith(id: id);
  }

  /// Vérifie la clôture du fichier puis, si demandé, attend sa visibilité dans la galerie.
  Future<bool> finishRecording(
    Recording rec, {
    bool publish = true,
    int? expectedBytes,
    bool waitForGallery = false,
    String? stopReason,
  }) async {
    await initialize();
    if (rec.id == null) return false;
    final Database db = await PlaylistDatabase.instance.database;
    int size = 0;
    try {
      final File f = File(rec.filePath);
      if (await f.exists()) {
        size = await f.length();
      }
    } catch (_) {}
    final complete = expectedBytes == null || expectedBytes == size;
    final queueCopy = _publishLocalRecordings && publish && complete && size > 0 &&
        (!kNovaDvrLab || _safeToPublish(stopReason));
    final changed = await db.update(
      'recordings',
      <String, Object?>{
        'ended_at': DateTime.now().millisecondsSinceEpoch,
        'file_size_bytes': size,
        if (queueCopy) 'device_copy_status': 'pending',
        if (stopReason != null) 'auto_stop_reason': stopReason,
      },
      where: _publishLocalRecordings ? 'id = ? AND ended_at IS NULL' : 'id = ?',
      whereArgs: <Object>[rec.id!],
    );
    await _refresh();
    if (queueCopy && (changed == 1 || waitForGallery)) {
      final saved = _cache.where((row) => row.id == rec.id).firstOrNull;
      if (saved != null && saved.deviceCopyPending) {
        final copy = _publishToDevice(saved, justChecked: changed == 1);
        if (waitForGallery) return copy;
        unawaited(copy);
      } else if (waitForGallery) {
        return saved?.deviceCopySaved == true;
      }
    }
    return complete;
  }

  static bool _safeToPublish(String? reason) =>
      reason == null || reason == 'maxDurationReached';

  /// Le moteur Android convertit un seul fichier à la fois. Chaque délai
  /// commence à son tour, jamais en attendant la conversion précédente.
  Future<bool> _publishToDevice(Recording rec, {bool justChecked = false}) {
    final id = rec.id!;
    final current = _publishing[id];
    if (current != null) return current;
    final previous = kNovaDvrLab ? _publishing.values.lastOrNull : null;
    final copy = _copyToDevice(rec, previous, justChecked).whenComplete(() {
      _publishing.remove(id);
      if (kNovaDvrLab && _publishing.isEmpty) _exportUntil.value = null;
    });
    _publishing[id] = copy;
    return copy;
  }

  Future<GalleryExportResult> _sendToGallery(
      Recording rec, bool justChecked, int? deadline) async {
    if (kNovaDvrLab) {
      if (rec.endedAt == null || !_safeToPublish(rec.autoStopReason) ||
          rec.fileSizeBytes <= 0) {
        return const GalleryExportResult(success: false, errorCode: 'SRC_CHANGED');
      }
      if (!justChecked) {
        try {
          if (await File(rec.filePath).length() != rec.fileSizeBytes) {
            return const GalleryExportResult(success: false, errorCode: 'SRC_CHANGED');
          }
        } on FileSystemException {
          return const GalleryExportResult(success: false, errorCode: 'SRC_MISSING');
        }
      }
      if (_storage != null || NovaDvrRuntime.supported) {
        final disk = await (_storage ?? NovaDvrStorage.instance).exportAvailability(rec.filePath);
        switch (disk) {
          case DvrExportAvailability.external:
            return const GalleryExportResult(success: false, errorCode: 'LOCAL_ONLY');
          case DvrExportAvailability.lowSpace:
            return const GalleryExportResult(success: false, errorCode: 'DVR_LOW_SPACE');
          case DvrExportAvailability.unavailable:
            return const GalleryExportResult(success: false, errorCode: 'DVR_DISK');
          case DvrExportAvailability.deferred:
            return const GalleryExportResult(success: false, errorCode: 'NO_CHANNEL');
          case DvrExportAvailability.ready:
            break;
        }
      }
      if (DateTime.now().millisecondsSinceEpoch >= deadline!) {
        throw TimeoutException('Galerie');
      }
    }
    return GalleryExporter.exportVideo(
      srcPath: rec.filePath,
      displayName: p.basenameWithoutExtension(rec.filePath),
      recordingKey: _galleryKey(rec),
      retryCancelled: rec.deviceCopyStatus == 'CANCELLED',
      recordedAtMillis: rec.startedAt,
      expectedBytes: kNovaDvrLab ? rec.fileSizeBytes : null,
    );
  }

  Future<bool> _copyToDevice(Recording rec, Future<bool>? previous, bool justChecked) async {
    final id = rec.id!;
    try {
      if (previous != null) await previous;
      if (kNovaDvrLab) {
        if (!_cache.any((row) => row.id == id && row.deviceCopyPending)) return false;
        _exportUntil.value = DateTime.now().add(exportTimeout).millisecondsSinceEpoch;
      }
      final request = _sendToGallery(rec, justChecked && previous == null, _exportUntil.value);
      final result = kNovaDvrLab ? await request.timeout(exportTimeout) : await request;
      // Une autorisation manquante sans écran sera réévaluée au retour.
      // Si l'activité est attachée, proposer Réessayer sans ouvrir d'office
      // une boîte de dialogue Android lors du déverrouillage.
      if (kNovaDvrLab && (const {
        'NO_CHANNEL', 'CHANNEL_DETACHED', 'EXPORT_IN_PROGRESS',
      }.contains(result.errorCode) || (result.errorCode == 'PERMISSION_REQUIRED' &&
          (!NovaDvrRuntime.supported || !await NovaDvrRuntime.attached())))) {
        // Garder pending. Le prochain réveil réutilisera la même clé.
        return false;
      }
      final localOnly = kNovaDvrLab && result.errorCode == 'LOCAL_ONLY';
      final status = localOnly ? null : result.success ? 'saved' : result.errorCode ?? 'EXPORT_FAILED';
      final db = await PlaylistDatabase.instance.database;
      await db.update(
        'recordings',
        {'device_copy_status': status},
        where: 'id = ? AND device_copy_status = ?',
        whereArgs: [id, 'pending'],
      );
      await _refresh();
      return result.success || localOnly;
    } catch (error) {
      // Une coupure de la base ou du moteur peut laisser « pending ». La
      // clé de publication permet de reprendre sans doubler le fichier.
      StructuredLogger.instance.warn(domain: 'rec', event: 'device_copy.interrupted',
          ctx: {'id': id, 'type': error.runtimeType.toString()});
      return false;
    }
  }

  Future<void> retryDeviceCopy(Recording rec) async {
    if (!_publishLocalRecordings || !rec.deviceCopyFailed || rec.id == null) return;
    // Une demande explicite ne doit pas se rattacher à l'ancien worker
    // annulé encore en train de libérer ses ressources.
    final previous = _publishing[rec.id];
    if (previous != null) await previous;
    if (kNovaDvrLab && const {'PERMISSION_DENIED', 'PERMISSION_REQUIRED'}.contains(rec.deviceCopyStatus)) {
      await NovaDvrRuntime().storagePermission();
    }
    final db = await PlaylistDatabase.instance.database;
    final changed = await db.update(
      'recordings', {'device_copy_status': 'pending'},
      where: 'id = ? AND device_copy_status = ?',
      whereArgs: [rec.id!, rec.deviceCopyStatus!],
    );
    if (changed == 1) {
      await _refresh();
      await _publishToDevice(rec);
    }
  }

  /// Finalise un enregistrement par son CHEMIN de fichier, sans avoir
  /// besoin de l'objet Recording. Utilisé par l'auto-stop du
  /// downloader (plafond 6 h, serveur mort, disque plein) : à ce
  /// moment-là on ne connaît que le filePath, et la fiche peut ne
  /// plus être en mémoire côté UI. On ne touche qu'aux fiches encore
  /// "en cours" (ended_at IS NULL) pour ce chemin.
  ///
  /// [reason] (Phase 1 / F-03) est le motif d'arret persiste — null
  /// si l'arret vient d'un stop() utilisateur. Sert a l'UI pour
  /// afficher un message adapte et au diagnostic pour reperer les
  /// recordings interrompus.
  Future<void> finishRecordingByPath(
    String filePath, {
    String? reason,
  }) async {
    await initialize();
    final Database db = await PlaylistDatabase.instance.database;
    final rows = await db.query('recordings',
        where: 'file_path = ? AND ended_at IS NULL', whereArgs: [filePath]);
    // Le LAB protège aussi les REC manuels ou MP4 interrompus : leur fin
    // n'est pas vérifiée. Le lecteur historique garde sa règle par nom.
    final interruptedDvr = reason == 'interruptedByOsKill' &&
        (kNovaDvrLab || RegExp(r'^DVR-\d+\.ts$').hasMatch(p.basename(filePath)));
    for (final row in rows) {
      await finishRecording(Recording.fromMap(row),
          stopReason: reason, publish: !interruptedDvr);
    }
  }

  /// Phase 1 / F-01 : detecte et finalise les recordings "fantomes"
  /// laisses en `ended_at IS NULL` parce que le process a ete tue par
  /// l'OS pendant l'enregistrement (RecordingForegroundService renvoie
  /// `START_NOT_STICKY`, donc ni le service ni le downloader ne
  /// reprennent).
  ///
  /// Sans cette logique, l'UI affichait indefiniment le badge "EN COURS"
  /// pour ces fiches — exactement le cas "l'UI ment a l'utilisateur"
  /// identifie comme P0 dans l'audit Phase 0.
  ///
  /// Strategie :
  ///   1. SELECT * FROM recordings WHERE ended_at IS NULL.
  ///   2. Pour chaque fiche, on saute celles dont le downloader a
  ///      ENCORE un job actif sur ce filePath (cas legitime d'un
  ///      recording en cours juste apres relancement de l'app — ne
  ///      devrait pas arriver vu que `recoverOrphans` doit etre
  ///      appele avant tout `start`, mais ceinture+bretelles).
  ///   3. Pour les vrais orphelins : finishRecordingByPath avec
  ///      reason='interruptedByOsKill'.
  ///   4. Log structure pour diagnostic.
  ///
  /// Idempotent : un 2e appel ne fait rien (les fiches sont deja
  /// finalisees).
  Future<List<Recording>> recoverOrphans() async {
    await initialize();
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> rows = await db.query(
      'recordings',
      where: 'ended_at IS NULL',
    );
    if (rows.isEmpty) return const <Recording>[];

    final List<Recording> recovered = <Recording>[];
    final HttpRecordingDownloader dl = HttpRecordingDownloader.instance;

    for (final Map<String, Object?> row in rows) {
      final Recording r = Recording.fromMap(row);
      // Ceinture + bretelles : si un job tourne reellement pour ce
      // path (cas exotique), on ne touche PAS — c'est un vrai
      // recording en cours.
      if (dl.isRecordingFile(r.filePath) ||
          LocalStreamRelay.instance.isRecordingFile(r.filePath)) {
        continue;
      }
      await finishRecordingByPath(
        r.filePath,
        reason: 'interruptedByOsKill',
      );
      recovered.add(r);
      StructuredLogger.instance.warn(
        domain: 'rec',
        event: 'job.recovered_orphan',
        ctx: <String, Object?>{
          'id': r.id,
          'filePath': r.filePath,
          'channel': r.channelName,
          'startedAt': r.startedAt,
        },
      );
    }

    if (recovered.isNotEmpty && kDebugMode) {
      debugPrint(
        '[Recordings] recoverOrphans : ${recovered.length} fiche(s) '
        'finalisee(s) (orphelines apres kill OS)',
      );
    }
    return recovered;
  }

  Future<void> delete(Recording rec) async {
    await initialize();
    if (rec.id == null) return;
    try {
      final File f = File(rec.filePath);
      if (await f.exists()) await f.delete();
    } catch (e) {
      if (kDebugMode) debugPrint('[Recordings] delete file failed: $e');
    }
    final Database db = await PlaylistDatabase.instance.database;
    await db.delete('recordings', where: 'id = ?', whereArgs: <Object>[rec.id!]);
    await _refresh();
  }

  Future<void> _refresh() async {
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> rows =
        await db.query('recordings', orderBy: 'started_at DESC');
    _cache = rows.map(Recording.fromMap).toList(growable: false);
    if (!_controller.isClosed) _controller.add(_cache);
  }
}
