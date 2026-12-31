import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

import 'nova_dvr_runtime.dart';

/// Les chemins complets ne transitent pas par le dialogue de sélection.
/// Android retrouve le dossier autorisé à chaque nouvelle capture.
@immutable
class DvrDisk {
  const DvrDisk({
    required this.id,
    required this.label,
    required this.freeBytes,
    required this.selected,
    required this.ready,
  });

  final String id;
  final String label;
  final int freeBytes;
  final bool selected;
  final bool ready;

  bool get internal => id == 'tv';
}

enum DvrDiskIssue { lowSpace, missing }

enum DvrExportAvailability { ready, external, lowSpace, unavailable, deferred }

class NovaDvrStorage {
  static DvrDiskIssue? issue(Object error) {
    final code = error is PlatformException
        ? error.code
        : error is FileSystemException
            ? error.message
            : null;
    return switch (code) {
      'DVR_LOW_SPACE' => DvrDiskIssue.lowSpace,
      'DVR_DISK' => DvrDiskIssue.missing,
      _ => null,
    };
  }

  NovaDvrStorage._(this._native, this._channel);
  static final instance = NovaDvrStorage._(
    NovaDvrRuntime.supported,
    const MethodChannel('com.sevenmotion.zuno/dvr_storage'),
  );

  @visibleForTesting
  factory NovaDvrStorage.testing(MethodChannel channel, {bool native = true}) =>
      NovaDvrStorage._(native, channel);

  final bool _native;
  final MethodChannel _channel;

  // Un support retiré ne doit pas bloquer indéfiniment le programmateur.
  static const _timeout = Duration(seconds: 5);

  Future<List<DvrDisk>> disks() async {
    if (!_native) return const [];
    final list =
        await _channel.invokeListMethod<Object?>('disks').timeout(_timeout);
    return [
      for (final item in list ?? const [])
        if (item is Map && item['id'] is String && item['free'] is int)
          DvrDisk(
            id: item['id'] as String,
            label: item['label'] as String? ?? '',
            freeBytes: item['free'] as int,
            selected: item['selected'] == true,
            ready: item['ready'] == true,
          ),
    ];
  }

  /// Le pont revalide l'identifiant et l'espace avant de modifier le choix.
  Future<void> select(String id) async {
    if (!_native || id.isEmpty) throw const FileSystemException('DVR_DISK');
    // Une écriture tardive après un délai d'attente pourrait sélectionner
    // un autre disque après que l'interface a déjà annoncé un refus.
    final saved = await _channel.invokeMethod<bool>('select', {'id': id});
    if (saved != true) throw const FileSystemException('DVR_DISK');
  }

  /// [fallback] est le dossier Recordings de l'ancienne implémentation.
  /// Il sert aux autres plateformes et aux tests, jamais après le retrait
  /// d'un support Android choisi explicitement.
  Future<Directory> directory({Directory? fallback}) async {
    if (!_native) {
      final result = fallback ??
          Directory(
            p.join(
              (await getExternalStorageDirectory() ??
                      await getApplicationDocumentsDirectory())
                  .path,
              'Recordings',
            ),
          );
      return result.create(recursive: true);
    }
    final path = await _channel.invokeMethod<String>('directory').timeout(
          _timeout,
          onTimeout: () => throw const FileSystemException('DVR_DISK'),
        );
    if (path == null ||
        !p.isAbsolute(path) ||
        p.normalize(path) != path ||
        p.basename(path) != 'Recordings') {
      throw const FileSystemException('DVR_DISK');
    }
    return Directory(path);
  }

  Future<DvrDiskIssue?> _check(String method, String path) async {
    if (!_native) return null;
    if (!p.isAbsolute(path) || p.normalize(path) != path) {
      return DvrDiskIssue.missing;
    }
    try {
      final result = await _channel
          .invokeMethod<bool>(method, {'path': path}).timeout(_timeout);
      if (result == null) return DvrDiskIssue.missing;
      return result ? null : DvrDiskIssue.lowSpace;
    } catch (error) {
      // Un arrêt anticipé laisse le moteur fermer le fichier proprement.
      return issue(error) ?? DvrDiskIssue.missing;
    }
  }

  Future<bool> hasSpace(String filePath) async =>
      await _check('hasSpace', filePath) == null;

  /// Une vidéo écrite sur un volume amovible ne doit pas provoquer une
  /// seconde écriture de plusieurs Go sur la mémoire principale de la TV.
  Future<bool> mayExport(String filePath) async =>
      await _check('mayExport', filePath) == null;

  /// La copie automatique est réservée au stockage interne. Un manque
  /// de place sur celui-ci doit proposer de réessayer après nettoyage.
  Future<DvrExportAvailability> exportAvailability(String filePath) async {
    if (!_native) return DvrExportAvailability.ready;
    if (!p.isAbsolute(filePath) || p.normalize(filePath) != filePath) {
      return DvrExportAvailability.unavailable;
    }
    try {
      final result = await _channel.invokeMethod<String>(
          'exportAvailability', {'path': filePath}).timeout(_timeout);
      return switch (result) {
        'ready' => DvrExportAvailability.ready,
        'external' => DvrExportAvailability.external,
        'lowSpace' => DvrExportAvailability.lowSpace,
        _ => DvrExportAvailability.unavailable,
      };
    } on MissingPluginException {
      return DvrExportAvailability.deferred;
    } on TimeoutException {
      return DvrExportAvailability.deferred;
    } catch (_) {
      return DvrExportAvailability.unavailable;
    }
  }

  /// Le lecteur annule le minuteur à la clôture du fichier. Un seul contrôle
  /// à la fois, même sur une clé USB lente. Pas d'arrêt tardif du REC suivant.
  Timer? monitor(
    String filePath,
    Future<void> Function() onLowSpace, {
    Future<void> Function()? onMissing,
  }) {
    if (!_native) return null;
    var checking = false;
    return Timer.periodic(const Duration(seconds: 3), (timer) async {
      if (checking) return;
      checking = true;
      final problem = await _check('hasSpace', filePath);
      checking = false;
      if (problem == null || !timer.isActive) return;
      timer.cancel();
      if (problem == DvrDiskIssue.missing && onMissing != null) {
        await onMissing();
      } else {
        await onLowSpace();
      }
    });
  }

  /// true après vérification de la copie, null si l'utilisateur annule.
  /// Le sélecteur d'Android et la copie d'un long film n'ont pas de délai
  /// HTTP. Le fichier d'origine reste toujours dans la bibliothèque.
  Future<bool?> export(String filePath) async {
    if (!_native ||
        !p.isAbsolute(filePath) ||
        p.normalize(filePath) != filePath) {
      return false;
    }
    return _channel.invokeMethod<bool>('copyDocument', {'path': filePath});
  }
}
