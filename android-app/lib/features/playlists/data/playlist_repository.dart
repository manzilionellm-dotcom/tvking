// =========================================================
//  playlist_repository.dart — Façade haut niveau pour
//  manipuler playlists et chaînes (M3U + Xtream + SQLite)
// =========================================================
//  C'est l'INTERFACE que l'UI utilise. Elle masque tous les
//  détails :
//    - téléchargement HTTP du .m3u
//    - appels API Xtream
//    - parsing
//    - persistance SQLite
//    - notification de changement (via Stream)
//
//  Implémentation : singleton simple (on passera à Riverpod
//  Phase 1.4 quand l'app aura plus de viewmodels).
//
//  Stream :
//    - `channelsStream` émet la liste à jour des chaînes
//      visibles (toutes playlists confondues, on ne supporte
//      qu'une playlist active pour l'instant mais c'est
//      facile à étendre).
//    - L'écran d'accueil s'abonne via `StreamBuilder`.
// =========================================================

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:sqflite/sqflite.dart';
// ignore: depend_on_referenced_packages — dart:async fournit unawaited


import '../../../core/app/app_platform.dart';
import '../../../core/app/repair_flags.dart';
import '../../../core/flavor/flavor.dart';
import '../../../core/blackbox/black_box.dart';
import '../../channels/domain/channel.dart';
import '../../epg/data/epg_repository.dart';
import '../../epg/data/epg_targets.dart';
import '../../profiles/data/active_profile.dart';
import '../../profiles/data/profile_repository.dart';
import '../../profiles/domain/family_profile.dart';
import '../domain/playlist.dart';
import '../domain/open_source_input.dart';
import 'clipboard_import_failure.dart';
import 'clipboard_provider_client.dart';
import 'playlist_import_limits.dart' show PlaylistImportTooLarge, liveChannelLimit;
import '../domain/source_fingerprint.dart';
import 'deleted_sources.dart';
import 'playlist_secret.dart';
import 'profile_source_switches.dart';
import 'local_m3u_bytes.dart';
import 'm3u_fetcher.dart';
import 'import_progress.dart';
import 'm3u_parser.dart';
import 'm3u_variant_catalog.dart';
import 'playlist_database.dart';
import 'xtream_client.dart';
import 'xtream_server_clock.dart';

/// Résultat individuel d'un import en lot.
class BatchImportResult {
  const BatchImportResult.success({
    required this.name,
    required this.channelCount,
  })  : ok = true,
        error = null;

  const BatchImportResult.failure({
    required this.name,
    required this.error,
  })  : ok = false,
        channelCount = 0;

  final bool ok;
  final String name;
  final int channelCount;
  final String? error;
}

class PlaylistRepository {
  PlaylistRepository._();
  static final PlaylistRepository instance = PlaylistRepository._();

  // Notifie chaque écran abonné quand les chaînes/playlists changent.
  final StreamController<List<Channel>> _channelsController =
      StreamController<List<Channel>>.broadcast();
  final StreamController<List<Playlist>> _playlistsController =
      StreamController<List<Playlist>>.broadcast();

  // Dernier snapshot émis — sert d'`initialData` aux nouveaux
  // abonnés du Stream (qui ne reçoivent PAS l'event passé d'un
  // broadcast stream). Sans ça, naviguer d'un écran à l'autre
  // affichait "0 chaînes" jusqu'à la prochaine mise à jour.
  List<Channel> _channelsCache = const <Channel>[];
  List<Playlist> _playlistsCache = const <Playlist>[];
  ({int id, Completer<bool> result})? _pendingXtream;
  // Les objets du lot provisoire gardent leur verdict même si l'import finit
  // pendant la transition de route. Une chaîne définitive n'a aucune entrée.
  final _xtreamOutcomes = Expando<Future<bool>>('provisional Xtream');

  Future<bool>? provisionalXtreamResult(Channel channel) => _xtreamOutcomes[channel];

  void _settleXtream(int? id, {required bool accepted}) {
    final pending = _pendingXtream;
    if (pending == null || pending.id != id) return;
    _pendingXtream = null;
    pending.result.complete(accepted);
  }

  static bool get progressiveXtream =>
      const bool.fromEnvironment('ZUNO_LAB_PROGRESSIVE_XTREAM') &&
      (AppPlatform.isZunoAndroidTv ||
       (AppPlatform.isZuno && AppPlatform.usesZunoHandsetLayout));

  // FILTRE FLAVOR (POINT UNIQUE) : sur un flavor `adultOnly` (ex. « Privé »),
  // on ne laisse passer QUE les chaînes du genre Adulte. Comme tout l'UI
  // (accueil, recherche, favoris, EPG, reco) lit les chaînes par ICI, la
  // restriction est héritée partout, sans toucher chaque écran. Sur les
  // flavors normaux (The Few, TV), `adultOnly` = false → aucune restriction.
  List<Channel> _applyFlavorFilter(List<Channel> all) {
    if (!FlavorConfig.current.adultOnly) return all;
    return all
        .where((Channel c) => c.genre == ChannelGenre.adult)
        .toList(growable: false);
  }

  Stream<List<Channel>> get channelsStream => _channelsController.stream
      .where((list) => !progressiveXtream || identical(list, _channelsCache))
      .map(_applyFlavorFilter);
  Stream<List<Playlist>> get playlistsStream => _playlistsController.stream;

  /// Snapshot synchrone des chaînes actuellement chargées. À utiliser
  /// en `initialData` d'un StreamBuilder pour avoir l'état immédiatement.
  List<Channel> get currentChannels => _applyFlavorFilter(_channelsCache);

  /// Snapshot synchrone des playlists actuellement chargées.
  List<Playlist> get currentPlaylists => _playlistsCache;

  /// Charge initialement les chaînes depuis la base et émet sur le stream.
  /// À appeler une fois au démarrage de l'app.
  static final int _clipboardSession = DateTime.now().microsecondsSinceEpoch;
  static const _interruptedClipboard = 'clipboard_import_session IS NOT NULL AND '
      'clipboard_import_session != ? AND last_synced_at IS NULL';

  Future<void> initialize({Future<void>? beforeCatalog}) async {
    // Une mort du processus peut laisser une fiche avant son premier catalogue.
    // Seul le marqueur écrit par CET import l'autorise à être récupérée.
    final db = await PlaylistDatabase.instance.database;
    final abandoned = await db.query('playlists', columns: ['id'],
        where: _interruptedClipboard, whereArgs: [_clipboardSession]);
    for (final row in abandoned) {
      await _deletePlaylist(row['id']! as int, interruptedClipboardOnly: true);
    }
    // Fuseaux des serveurs Xtream déjà connus (heure du catch-up).
    await XtreamServerClock.load();
    await _completePendingDeletions();
    // Chaque profil a ses listes : on relit quand « qui regarde » change.
    await _loadProfileSwitches();
    ActiveProfile.instance.listenable.removeListener(_onProfileChanged);
    ActiveProfile.instance.listenable.addListener(_onProfileChanged);
    if (beforeCatalog != null) await beforeCatalog;
    await _emitCurrentState();
  }

  // ============================================================
  //  LISTES PAR PROFIL (voir profile_source_switches.dart)
  // ============================================================

  /// Listes éteintes pour le profil en cours. `null` = profil 1 :
  /// c'est la colonne `hidden` de la base qui décide, comme avant.
  Set<int>? _profileOff;

  /// Profil pour lequel [_profileOff] a été lu.
  String _profileOffOwner = '';

  Future<void> _loadProfileSwitches() async {
    final String id = ActiveProfile.instance.id;
    final Set<int>? off = await ProfileSourceSwitches.read(id);
    // Le profil a pu changer pendant la lecture du disque : on ne garde
    // que la réponse qui correspond à celui qui regarde MAINTENANT.
    if (id != ActiveProfile.instance.id) return;
    _profileOff = off;
    _profileOffOwner = id;
  }

  void _onProfileChanged() {
    // Invalide aussi un échantillon qui serait encore en décodage pendant
    // l'aller-retour rapide entre deux profils.
    if (progressiveXtream) ++_stateRevision;
    if (_pendingXtream != null) {
      _settleXtream(_pendingXtream!.id, accepted: false);
      _channelsCache = const <Channel>[];
      _channelsController.add(_channelsCache);
    }
    unawaited(() async {
      await _loadProfileSwitches();
      await _emitCurrentState();
    }());
  }

  /// Réserve une liste qui vient d'être ajoutée À LA MAIN au profil qui
  /// l'a ajoutée : elle est éteinte chez les autres ([others]), qui peuvent
  /// la rallumer dans leurs propres réglages. Un seul profil = rien à faire.
  Future<void> reserveForProfile(
    int playlistId, {
    required String owner,
    required Iterable<String> others,
    bool notify = true,
  }) async {
    bool touched = false;
    for (final String other in others) {
      if (other == owner) continue;
      touched = true;
      if (ProfileKeys.isOrigin(other)) {
        final Database db = await PlaylistDatabase.instance.database;
        await db.update(
          'playlists',
          <String, Object?>{'hidden': 1},
          where: 'id = ?',
          whereArgs: <Object>[playlistId],
        );
      } else {
        await ProfileSourceSwitches.write(other, playlistId, off: true);
      }
    }
    if (!touched) return;
    await _loadProfileSwitches();
    if (notify) await _emitCurrentState();
  }

  /// Une coupure peut interrompre le nettoyage des milliers de chaînes,
  /// jamais le refus déjà enregistré. On termine avant le premier affichage.
  Future<void> _completePendingDeletions() async {
    final Set<String> deleted = await DeletedSources.read();
    if (deleted.isEmpty) return;
    final Database db = await PlaylistDatabase.instance.database;
    for (final Map<String, Object?> row in await db.query('playlists')) {
      final Playlist playlist = await _playlistFromRow(row);
      final List<String> keys = await DeletedSources.hashes(SourceFingerprint.ofPlaylist(playlist));
      if (keys.any(deleted.contains)) await _deletePlaylist(playlist.id!);
    }
  }

  // ============================================================
  //  LECTURE
  // ============================================================

  /// MODE FUSION (app TV, décision du propriétaire 25/09/2026) : quand `true`,
  /// `getAllChannels` renvoie les chaînes de TOUTES les playlists en même
  /// temps (comme TiviMate), au lieu de la seule playlist « active ». Le
  /// client (ou le panel) peut donc poser 4-5 listes et tout voir d'un coup :
  /// les catégories de même nom se rejoignent, l'ordre = ordre d'import.
  /// Le téléphone garde le comportement historique (une active à la fois).
  static bool mergeAllPlaylists = false;

  Future<List<Channel>> getAllChannels() => _getAllChannels(<String, String>{});

  Future<List<Channel>> _getAllChannels(Map<String, String> guides) async {
    final Database db = await PlaylistDatabase.instance.database;
    if (mergeAllPlaylists) return _readMergedChannels(db, guides);

    // Phase 1+/Multi-serveurs (2026-06-01) : si une playlist est
    // marquee active, on filtre les chaines pour ne renvoyer que les
    // siennes. Sinon (cas sans active marquee — peut arriver si
    // l'user a delete la derniere active sans en designer une autre),
    // on retombe sur "toutes les chaines de toutes les playlists"
    // pour ne pas casser l'app.
    final List<Map<String, Object?>> activeRows = await db.query(
      'playlists',
      columns: <String>['id'],
      where: 'is_active = 1 AND NOT ($_interruptedClipboard)',
      whereArgs: [_clipboardSession],
      limit: 1,
    );

    final int? activeId =
        activeRows.isNotEmpty ? activeRows.first['id'] as int : null;
    if (activeId == null) {
      // Aucune playlist active. AVANT de tout renvoyer, on PURGE les
      // chaînes orphelines (dont la playlist a été supprimée) : sur les
      // bases créées avant l'activation des clés étrangères, le CASCADE
      // n'avait pas joué et ces chaînes « fantômes » réapparaissaient
      // après suppression de toutes les listes. Cette purge guérit ces
      // bases au premier passage → l'écran se vide vraiment.
      await db.delete(
        'channels',
        where: 'playlist_id NOT IN (SELECT id FROM playlists)',
      );
    }
    // LECTURE PAR LOTS + PLAFOND MÉMOIRE (anti-OOM box faibles). Avant, un
    // SEUL gros SELECT ramenait TOUTES les lignes d'un coup, puis on
    // construisait la liste complète de Channel : sur une grosse source
    // (50k–100k+ chaînes), le pic mémoire (lignes brutes + objets) faisait
    // planter/redémarrer les petites box. On lit désormais par tranches
    // (keyset sur local_id, l'ordre natif de la playlist est préservé) et on
    // s'arrête au plafond. Voir _readChannelsBounded.
    final List<Channel> all = await _readChannelsBounded(db, activeId);

    // Filtre adultOnly du flavor Red Room. On le pose ICI (point
    // unique de lecture) pour que TOUS les consommateurs (home,
    // favoris, recherche, EPG, recommandations) héritent
    // automatiquement de la restriction. Aucun risque d'oubli dans
    // un widget qui contournerait le repo.
    if (FlavorConfig.current.adultOnly) {
      return all.where((Channel c) => c.genre == ChannelGenre.adult).toList();
    }
    return all;
  }

  /// Lecture FUSIONNÉE (toutes les playlists). Deux listes peuvent porter le
  /// MÊME identifiant de chaîne (`xtream-123` sur deux serveurs, `tvg-id`
  /// partagé) : le second doublon reçoit un id suffixé par sa playlist pour
  /// que favoris, récents et index restent univoques. La première occurrence
  /// garde son id d'origine → les favoris déjà enregistrés continuent de
  /// fonctionner.
  Future<List<Channel>> _readMergedChannels(
      Database db, Map<String, String> guides) async {
    // Purge des orphelines (même garde-fou que le mode « active »).
    await db.delete(
      'channels',
      where: 'playlist_id NOT IN (SELECT id FROM playlists)',
    );
    // Seules les sources NON désactivées (colonne `hidden`) sont fusionnées :
    // le client peut en activer autant qu'il veut EN MÊME TEMPS.
    final List<Channel> all =
        await _readChannelsBounded(db, null, skipHidden: true);
    if (AppPlatform.isZunoAndroidTv) {
      final variants = await M3uVariantCatalog.read(db, all, guides);
      return _applyFlavorFilter(variants);
    }
    final Set<String> seen = <String>{};
    final List<Channel> out = <Channel>[];
    for (final Channel c in all) {
      if (seen.add(c.id)) {
        out.add(c);
        continue;
      }
      final String uid = '${c.id}~p${c.playlistId ?? 0}';
      if (!seen.add(uid)) continue; // doublon strict dans la même liste
      out.add(Channel(
        id: uid,
        playlistId: c.playlistId,
        name: c.name,
        category: c.category,
        streamUrl: c.streamUrl,
        isLive: c.isLive,
        logoUrl: c.logoUrl,
        currentProgram: c.currentProgram,
        catchupSupported: c.catchupSupported,
        catchupDays: c.catchupDays,
        catchupSource: c.catchupSource,
      ));
    }
    if (FlavorConfig.current.adultOnly) {
      return out.where((Channel c) => c.genre == ChannelGenre.adult).toList();
    }
    return out;
  }

  /// Plafond de chaînes chargées EN MÉMOIRE — garde-fou anti-OOM des box
  /// faibles (Android TV/box 1 Go). Au-delà, on s'arrête : les chaînes
  /// supplémentaires restent en base (rien n'est perdu) mais ne sont pas
  /// matérialisées en RAM, ce qui empêchait la TV de planter/redémarrer sur
  /// les sources géantes. 50 000 couvre les très grosses playlists légitimes.
  static int get kMaxInMemoryChannels => liveChannelLimit;

  /// Taille d'un lot de lecture. On lit la table par tranches (keyset sur
  /// `local_id`, la clé primaire) au lieu d'un unique gros SELECT : le pic
  /// mémoire transitoire (lignes brutes SQLite) est borné à UN lot au lieu de
  /// TOUTE la playlist → moitié moins de pression mémoire à l'ouverture.
  static const int _kReadChunk = 5000;

  /// Lit les chaînes par lots successifs et borne le total à
  /// [kMaxInMemoryChannels]. Keyset pagination : `local_id > dernier` (O(1) par
  /// lot grâce à l'index PK), l'ORDRE NATIF de la playlist est préservé.
  Future<List<Channel>> _readChannelsBounded(Database db, int? activeId,
      {bool skipHidden = false}) async {
    final List<Channel> out = <Channel>[];
    int afterLocalId = 0; // local_id (AUTOINCREMENT) démarre à 1
    // Sous-requête évaluée par SQLite (index PK) : écarte les chaînes des
    // sources désactivées sans les charger en mémoire.
    // Profil 1 : colonne `hidden`. Autres profils : leur propre carnet.
    final Set<int>? profileOff = _profileOff;
    final String hiddenFilter = !skipHidden
        ? ''
        : profileOff == null
            ? ' AND playlist_id NOT IN (SELECT id FROM playlists WHERE hidden = 1)'
            : ProfileSourceSwitches.sqlFilter(profileOff);
    while (out.length < kMaxInMemoryChannels) {
      final List<Map<String, Object?>> rows = await db.query(
        'channels',
        // Seulement les colonnes lues par [_channelFromMap] : `http_headers`
        // n'est pas utilisé ici et alourdissait chaque rangée au démarrage.
        columns: _kChannelColumns,
        where: activeId != null
            ? 'playlist_id = ? AND local_id > ?'
            : 'local_id > ?$hiddenFilter',
        whereArgs: activeId != null
            ? <Object>[activeId, afterLocalId]
            : <Object>[afterLocalId],
        orderBy: 'local_id ASC',
        limit: _kReadChunk,
      );
      if (rows.isEmpty) break;
      for (final Map<String, Object?> r in rows) {
        out.add(_channelFromMap(r));
        afterLocalId = r['local_id'] as int;
      }
      if (rows.length < _kReadChunk) break; // dernière tranche
    }
    if (out.length >= kMaxInMemoryChannels) {
      debugPrint('[Playlist] plafond mémoire atteint '
          '($kMaxInMemoryChannels chaînes) → tranches suivantes NON chargées '
          '(garde-fou anti-OOM box faibles).');
    }
    return out;
  }

  Future<List<Playlist>> getAllPlaylists() async {
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> rows =
        await db.query('playlists', where: 'NOT ($_interruptedClipboard)',
            whereArgs: [_clipboardSession], orderBy: 'created_at DESC');
    final List<Playlist> out = <Playlist>[];
    for (final Map<String, Object?> row in rows) {
      out.add(await _playlistFromRow(row));
    }
    return out;
  }

  /// Phase 1+/Multi-serveurs : retourne la playlist active, ou la 1ere
  /// (la plus ancienne) si aucune n'est marquee. `null` si la base
  /// est vide.
  Future<Playlist?> getActivePlaylist() async {
    final Database db = await PlaylistDatabase.instance.database;
    // 1) Tente la marquee active
    final List<Map<String, Object?>> active = await db.query(
      'playlists',
      where: 'is_active = 1 AND NOT ($_interruptedClipboard)',
      whereArgs: [_clipboardSession],
      limit: 1,
    );
    if (active.isNotEmpty) return _playlistFromRow(active.first);
    // 2) Fallback sur la plus ancienne
    final List<Map<String, Object?>> first = await db.query(
      'playlists',
      where: 'NOT ($_interruptedClipboard)',
      whereArgs: [_clipboardSession],
      orderBy: 'created_at ASC',
      limit: 1,
    );
    if (first.isEmpty) return null;
    return _playlistFromRow(first.first);
  }

  /// Relit une ligne SQLite en déchiffrant le mot de passe. Les
  /// anciennes lignes en clair passent (voir PlaylistSecret).
  Future<Playlist> _playlistFromRow(Map<String, Object?> row) async {
    final Map<String, Object?> next = Map<String, Object?>.from(row);
    next['xtream_password'] =
        await PlaylistSecret.open(next['xtream_password'] as String?);
    next['m3u_url'] = await PlaylistSecret.open(next['m3u_url'] as String?);
    // « Allumée / éteinte » se lit pour le profil en cours : les écrans
    // (Sources, actualisation) n'ont pas à connaître les profils.
    final Set<int>? profileOff = _profileOff;
    if (profileOff != null) {
      next['hidden'] = profileOff.contains(next['id']) ? 1 : 0;
    }
    return Playlist.fromMap(next);
  }

  /// Phase 1+/Multi-serveurs : marque [playlistId] comme la playlist
  /// active. Garantit l'exclusivite (toutes les autres passent a
  /// is_active=0) via une transaction. Refresh ensuite le stream
  /// channels pour que l'UI bascule sans recharger.
  Future<void> setActivePlaylist(int playlistId) async {
    final Database db = await PlaylistDatabase.instance.database;
    await db.transaction((Transaction txn) async {
      await txn.update(
        'playlists',
        <String, Object?>{'is_active': 0},
        // Tout sauf la cible -> 0
        where: 'id != ?',
        whereArgs: <Object>[playlistId],
      );
      await txn.update(
        'playlists',
        <String, Object?>{'is_active': 1},
        where: 'id = ?',
        whereArgs: <Object>[playlistId],
      );
    });
    // Re-emit les chaines de la nouvelle playlist active.
    await _emitCurrentState();
  }

  /// TV (mode fusion) : active ou désactive UNE source sans toucher aux
  /// autres — plusieurs sources actives en même temps, sans limite. Ses
  /// chaînes restent en base : la réactiver est instantané (pas de
  /// re-téléchargement). Ré-émet l'état pour que Direct se mette à jour.
  ///
  /// L'interrupteur est celui du PROFIL en cours : éteindre une liste ici
  /// ne l'éteint pas chez les autres. [forAll] (ordre du panel) l'applique
  /// à tous les profils.
  Future<void> setPlaylistHidden(int playlistId, bool hidden,
      {bool forAll = false}) async {
    final String profile = ActiveProfile.instance.id;
    if (forAll || ProfileKeys.isOrigin(profile)) {
      final Database db = await PlaylistDatabase.instance.database;
      await db.update(
        'playlists',
        <String, Object?>{'hidden': hidden ? 1 : 0},
        where: 'id = ?',
        whereArgs: <Object>[playlistId],
      );
    }
    if (forAll) {
      await ProfileSourceSwitches.writeAll(playlistId, off: hidden);
    } else if (!ProfileKeys.isOrigin(profile)) {
      await ProfileSourceSwitches.write(profile, playlistId, off: hidden);
    }
    await _loadProfileSwitches();
    await _emitCurrentState();
  }

  // ============================================================
  //  AJOUT PLAYLIST — M3U
  // ============================================================

  /// Fichier déjà copié dans le cache (sélecteur de documents).
  /// L'adresse enregistrée est `file:`, pour qu'une actualisation
  /// relise le fichier au lieu d'ouvrir le réseau.
  Future<Playlist> addM3uFromLocalFile({
    required String name,
    required String path,
  }) {
    return addM3uPlaylist(name: name, url: Uri.file(path).toString());
  }

  Future<Uint8List> _loadM3uBody(String url, {http.Client? httpClient}) {
    if (url.startsWith('file:')) {
      return readLocalM3uBytes(Uri.parse(url).toFilePath());
    }
    return M3uFetcher.fetchBytes(url, httpClient: httpClient);
  }

  /// Télécharge le .m3u puis stocke les chaînes en base.
  ///
  /// Lance une [Exception] si l'URL est invalide ou si le
  /// téléchargement échoue.
  /// Importe le fichier exact avant d'envisager l'API du même fournisseur.
  /// Seules les erreurs de la source autorisent une autre tentative (jamais
  /// une erreur SQLite). Chaque tentative M3U échouée retire sa fiche.
  Future<Playlist> importClipboardPlaylist(
    OpenSourceDraft draft,
    String name, {
    http.Client? httpClient,
    VoidCallback? onFirstChannels,
  }) async {
    final owner = ActiveProfile.instance.id;
    final original = draft.originalClipboardUrl;
    if (original == null) throw const ClipboardImportFailure(ClipboardImportReason.invalidPlaylist);
    final rawHttp = 'http${original.substring(original.indexOf('://'))}';
    final urls = [rawHttp, if (original.toLowerCase().startsWith('https://')) original];
    final client = httpClient ?? http.Client();
    ClipboardImportFailure? last;
    String? xtreamCandidate;
    try {
      for (final url in urls) {
        try {
          if (draft.kind == OpenSourceKind.xtream) {
            return await _importClipboardAccount(name, url, client, playlistLink: false,
                owner: owner, onFirstChannels: onFirstChannels);
          }
          return await addM3uPlaylist(
            name: name, url: url,
            httpClient: ClipboardProviderClient(client, Uri.parse(url),
              headersTimeout: urls.length > 1 && url == urls.first
                  ? const Duration(seconds: 22) : M3uFetcher.headersTimeout),
          );
        } on ClipboardImportFailure catch (e) {
          if (!e.allowRetry) rethrow;
          last = e;
          // Some providers disable only the playlist export (including HTTP
          // 884). Verify the same credentials using their documented Xtream
          // endpoint. Never turn a refusal or rate limit into another login.
          final status = e.status;
          final exportUnavailable = e.reason == ClipboardImportReason.invalidPlaylist ||
              e.reason == ClipboardImportReason.unreachable ||
              status == 884 || (status != null && status >= 500 && status < 600);
          if (draft.kind == OpenSourceKind.m3u && exportUnavailable &&
              _canUseClipboardAccount(Uri.parse(url))) {
            xtreamCandidate = url;
          }
          // Une réponse HTTPS explicite de refus/régulation prime sur HTTP.
          if (url == urls.last && e.reason == ClipboardImportReason.accessDenied) rethrow;
        }
      }
      if (xtreamCandidate != null) {
        final typed = last?.reason == ClipboardImportReason.invalidPlaylist
            ? OpenSourceInput.typedClipboardUrl(xtreamCandidate)
            : null;
        if (typed != null) {
          try {
            return await addM3uPlaylist(
              name: name, url: typed,
              httpClient: ClipboardProviderClient(client, Uri.parse(typed)),
            );
          } on ClipboardImportFailure catch (e) {
            if (!e.allowRetry || e.reason == ClipboardImportReason.accessDenied) rethrow;
          }
        }
        return await _importClipboardAccount(name, xtreamCandidate, client, playlistLink: true,
            owner: owner, onFirstChannels: onFirstChannels);
      }
      throw last ?? const ClipboardImportFailure(ClipboardImportReason.unavailable);
    } on PlaylistImportTooLarge {
      throw const ClipboardImportFailure(ClipboardImportReason.tooLarge);
    } finally {
      if (httpClient == null) client.close();
    }
  }

  static bool _canUseClipboardAccount(Uri uri) =>
      uri.pathSegments.lastOrNull?.toLowerCase() == 'get.php' &&
      OpenSourceInput.clipboardAccount(uri) != null;

  Future<Playlist> _importClipboardAccount(
    String name,
    String url,
    http.Client client, {
    required bool playlistLink,
    required String owner,
    VoidCallback? onFirstChannels,
  }) async {
    final uri = Uri.parse(url);
    final account = OpenSourceInput.clipboardAccount(uri);
    if (account == null) throw const ClipboardImportFailure(ClipboardImportReason.invalidPlaylist);
    try {
      return await addXtreamPlaylist(
        name: name, serverUrl: account.serverUrl!,
        username: account.username!, password: account.password!,
        originM3uUrl: playlistLink ? url : null,
        ownerProfileId: onFirstChannels != null ? owner : null,
        onFirstChannels: onFirstChannels,
        httpClient: ClipboardProviderClient(client, uri),
      );
    } on XtreamAuthException {
      throw const ClipboardImportFailure(ClipboardImportReason.accessDenied);
    } on XtreamException {
      throw const ClipboardImportFailure(ClipboardImportReason.invalidPlaylist);
    } on TimeoutException {
      throw const ClipboardImportFailure(ClipboardImportReason.unreachable);
    }
  }

  Future<Playlist> addM3uPlaylist({
    required String name,
    required String url,
    String? epgUrl,
    http.Client? httpClient,
    bool restoreDeleted = true,
  }) async {
    if (restoreDeleted) await DeletedSources.restoreManually(SourceFingerprint.ofM3uUrl(url));
    final http.Client client = httpClient ?? http.Client();
    // On insère la playlist AVANT le download (le parser a besoin de son
    // id pour rattacher les chaînes). MAIS : si une étape échoue ensuite
    // (download KO, 0 chaîne…), on SUPPRIME cette entrée orpheline dans
    // le `catch` → on ne garde QUE les sources valides (demande client).
    int? playlistId;
    try {
      // 1) Insère la playlist (sans channelCount/lastSync)
      final Playlist newPlaylist = Playlist(
        id: null,
        name: name,
        type: PlaylistType.m3u,
        m3uUrl: url,
        epgUrl: epgUrl,
        createdAt: DateTime.now().millisecondsSinceEpoch,
      );
      playlistId = await _insertPlaylist(newPlaylist, clipboard: httpClient is ClipboardProviderClient);

      // 2) Télécharge le contenu M3U via le fetcher robuste
      //    (User-Agent navigateur + UTF-8 / Latin-1 fallback +
      //    strip BOM + timeout 90s — gère les serveurs paranos
      //    ou les exports Windows-1252 mal étiquetés).
      // 3) Téléchargement + parse (ISOLATE) + insertion, dans une fonction à
      // part : à son retour, les octets bruts (jusqu'à 60 Mo) et la liste
      // parsée ne sont plus atteignables. La relecture de setActivePlaylist
      // ne cohabite donc plus avec eux (pic mémoire des box à 1 Go).
      final _ImportedCatalog imported = await _loadParseInsertM3u(
        url,
        client: client,
        playlistId: playlistId,
        wantEpg: epgUrl != null && epgUrl.isNotEmpty,
      );
      final Playlist saved = newPlaylist.copyWith(
        id: playlistId,
        channelCount: imported.count,
        lastSyncedAt: DateTime.now().millisecondsSinceEpoch,
      );
      await _updatePlaylistMetrics(saved);

      // CORRECTIF « les chaînes n'arrivent jamais » : on ACTIVE la
      // playlist qu'on vient d'ajouter. Sans ça, seule la TOUTE 1re
      // playlist était auto-active (cf. _insertPlaylist) ; un 2e ajout
      // (nouveau code, nouvelle tentative, source poussée…) restait
      // `is_active=0` → `getAllChannels` filtrait ses chaînes et l'accueil
      // affichait l'ancienne source (ou rien) malgré le « connecté ».
      // setActivePlaylist ré-émet l'état → l'accueil bascule aussitôt.
      await setActivePlaylist(playlistId);
      ImportProgressBus.done(imported.count);

      // Si une URL EPG est fournie → on déclenche la sync en
      // arrière-plan (non bloquant : l'utilisateur peut déjà
      // naviguer pendant que l'EPG arrive).
      final _EpgPlan? epgPlan = imported.epgPlan;
      if (epgUrl != null && epgUrl.isNotEmpty && epgPlan != null) {
        unawaited(_syncEpg(epgUrl, epgPlan));
      }
      return saved;
    } catch (_) {
      // ÉCHEC après insertion (download, parse, 0 chaîne) → on retire la
      // playlist orpheline pour ne garder QUE les sources valides.
      if (playlistId != null) {
        BlackBox.instance.info('DB', 'liste $playlistId supprimée (import M3U échoué)');
        await _deletePlaylist(playlistId);
      }
      rethrow;
    } finally {
      if (httpClient == null) client.close();
    }
  }

  /// Lance l'import EPG en arrière-plan, ignore les erreurs réseau
  /// (l'utilisateur peut toujours retenter manuellement plus tard).
  /// Guide d'une liste. M3U : le tvg-id est l'identifiant de l'app.
  /// Xtream : [xtreamEpgIds] (chaîne → `epg_channel_id`) apparie le XMLTV
  /// du serveur à nos `xtream-<stream_id>` — avant le 4 octobre 2026 ce
  /// guide était sauté (aucun appariement) et l'import bloquait le fil UI ;
  /// il tourne maintenant dans un isolate (EpgRepository).
  ///
  /// MÉMOIRE (11/11/2026, journal Fire TV AFTSS 899 Mo) : le guide ne reçoit
  /// que son résumé ([_EpgPlan], identifiants seulement), calculé dès la fin
  /// de l'import par [_epgPlanFor]. Avant, la fonction recevait la liste
  /// importée (jusqu'à 50 000 objets [Channel], noms et URL compris) et la
  /// gardait dans son contexte `async` pendant les minutes du téléchargement
  /// XMLTV : deux catalogues complets coexistaient (celui de l'import + celui
  /// relu pour l'écran) pendant tout le guide.
  Future<void> _syncEpg(String epgUrl, _EpgPlan plan) async {
    try {
      final Map<String, List<String>>? map = plan.xtreamIdMap;
      if (map != null) {
        if (map.isEmpty) {
          BlackBox.instance.info('EPG', 'Xtream : aucun epg_channel_id fourni par le serveur, guide sauté');
          return;
        }
        await EpgRepository.instance.downloadAndImport(
          url: epgUrl,
          channelIdMap: map,
          replayChannelIds: plan.replayIds,
        );
        return;
      }
      await EpgRepository.instance.downloadAndImport(
        url: epgUrl,
        knownChannelIds: plan.knownIds!,
        replayChannelIds: plan.replayIds,
      );
    } catch (e) {
      // L'EPG est optionnel : la liste reste utilisable. La trace sert au support.
      BlackBox.instance.warn('EPG', 'guide non importé : $e');
    }
  }

  /// Résumé minimal pour le guide, calculé dès la fin de l'import. Xtream :
  /// la table epg_channel_id ; M3U : l'ensemble des identifiants connus.
  /// Aucune référence aux [Channel].
  static _EpgPlan _epgPlanFor(
    List<Channel> channels, {
    Map<String, String>? xtreamEpgIds,
  }) {
    final bool xtream =
        channels.isNotEmpty && channels.every((Channel c) => c.id.startsWith('xtream-'));
    // Chaînes qui déclarent un catch-up (identifiants seulement) : le guide
    // garde leur journée passée pour les pastilles REPLAY.
    final Set<String> replay = <String>{
      for (final Channel c in channels)
        if (c.catchupSupported ||
            (c.catchupSource != null && c.catchupSource!.isNotEmpty))
          c.id,
    };
    if (xtream) {
      return _EpgPlan.xtream(
          buildEpgIdMap(xtreamEpgIds ?? const <String, String>{}), replay);
    }
    return _EpgPlan.known(channels.map((Channel c) => c.id).toSet(), replay);
  }


  // ============================================================
  //  AJOUT PLAYLIST — M3U en LOT (multi-URL)
  // ============================================================

  /// Importe plusieurs URLs M3U d'un coup. La progression est
  /// rapportée via [onProgress] qui reçoit (urlActuelle, indexCourant,
  /// total, success, errorMessageOuNull).
  ///
  /// On continue même si une URL plante — on collecte les erreurs
  /// et on les renvoie à la fin.
  Future<List<BatchImportResult>> addM3uPlaylistsBatch({
    required List<({String name, String url})> entries,
    void Function(int index, int total, String name, BatchImportResult? result)?
        onProgress,
  }) async {
    final List<BatchImportResult> results = <BatchImportResult>[];
    for (int i = 0; i < entries.length; i++) {
      final ({String name, String url}) entry = entries[i];
      onProgress?.call(i, entries.length, entry.name, null);
      try {
        final Playlist saved = await addM3uPlaylist(
          name: entry.name,
          url: entry.url,
        );
        final BatchImportResult ok = BatchImportResult.success(
          name: entry.name,
          channelCount: saved.channelCount,
        );
        results.add(ok);
        onProgress?.call(i + 1, entries.length, entry.name, ok);
      } on Exception catch (e) {
        final BatchImportResult ko = BatchImportResult.failure(
          name: entry.name,
          error: e.toString(),
        );
        results.add(ko);
        onProgress?.call(i + 1, entries.length, entry.name, ko);
      }
    }
    return results;
  }

  // ============================================================
  //  AJOUT PLAYLIST — Xtream Codes
  // ============================================================

  /// URL XMLTV auto-générée pour un compte Xtream.
  /// Standard de fait : <serveur>/xmltv.php?username=X&password=Y
  static String xtreamEpgUrl({
    required String serverUrl,
    required String username,
    required String password,
  }) {
    final String base = serverUrl.endsWith('/')
        ? serverUrl.substring(0, serverUrl.length - 1)
        : serverUrl;
    return '$base/xmltv.php?username=$username&password=$password';
  }

  /// [originM3uUrl] : le lien get.php d'où vient ce compte quand le panel
  /// a envoyé un lien M3U lu par l'API Xtream (m3u_link.dart). Gardé dans
  /// la ligne pour que l'empreinte M3U du panel (effacement, interrupteur
  /// allumé / éteint) retrouve cette liste.
  Future<Playlist> addXtreamPlaylist({
    required String name,
    required String serverUrl,
    required String username,
    required String password,
    String? originM3uUrl,
    http.Client? httpClient,
    bool restoreDeleted = true,
    VoidCallback? onFirstChannels,
    String? ownerProfileId,
  }) async {
    final owner = ownerProfileId ?? ActiveProfile.instance.id;
    final publish = _firstXtreamChannels(owner, onFirstChannels);
    if (restoreDeleted) {
      await DeletedSources.restoreManually(<String>[
        ...SourceFingerprint.xtreamAliases(serverUrl, username),
        ...SourceFingerprint.ofM3uUrl(originM3uUrl),
      ]);
    }
    // 1) Vérifie d'abord les credentials, avant de polluer la base
    final XtreamClient xtream = XtreamClient(
      serverUrl: serverUrl,
      username: username,
      password: password,
      httpClient: httpClient,
    );
    // Orpheline : si une étape échoue APRÈS insertion, on la supprime
    // (cf. `catch`) → on ne stocke QUE les comptes valides.
    int? playlistId;
    try {
      await xtream.verifyCredentials();

      // 2) Crée la playlist en base (avec EPG URL auto-générée)
      final Playlist newPlaylist = Playlist(
        id: null,
        name: name,
        type: PlaylistType.xtream,
        m3uUrl: originM3uUrl,
        xtreamServer: serverUrl,
        xtreamUsername: username,
        xtreamPassword: password,
        epgUrl: xtreamEpgUrl(
          serverUrl: serverUrl,
          username: username,
          password: password,
        ),
        createdAt: DateTime.now().millisecondsSinceEpoch,
      );
      playlistId = await _insertPlaylist(newPlaylist, clipboard: httpClient is ClipboardProviderClient);

      // 3) Les catégories et chaînes sont chargées ensemble par le client,
      // puis insérées, dans une fonction à part : à son retour la liste
      // importée n'est plus atteignable (relecture et guide sans doublon).
      final _ImportedCatalog imported = await _fetchInsertXtream(
        xtream,
        playlistId: playlistId,
        wantEpg: newPlaylist.epgUrl != null,
        onFirstChannels: publish,
        ownerProfileId: ownerProfileId,
        clipboard: httpClient is ClipboardProviderClient,
      );
      final Playlist saved = newPlaylist.copyWith(
        id: playlistId,
        channelCount: imported.count,
        lastSyncedAt: DateTime.now().millisecondsSinceEpoch,
      );
      await _updatePlaylistMetrics(saved);

      // CORRECTIF « les chaînes n'arrivent jamais » : on ACTIVE la
      // playlist Xtream qu'on vient d'ajouter (même raison que pour le
      // M3U). Sans ça, un 2e compte ajouté restait invisible car
      // `getAllChannels` ne renvoie que les chaînes de la playlist active.
      await setActivePlaylist(playlistId);
      ImportProgressBus.done(imported.count);

      // EPG auto en arrière-plan (Xtream a sa propre URL XMLTV), apparié
      // par epg_channel_id. Le résumé a été copié : le client est libéré après.
      final _EpgPlan? epgPlan = imported.epgPlan;
      if (newPlaylist.epgUrl != null && epgPlan != null) {
        unawaited(_syncEpg(newPlaylist.epgUrl!, epgPlan));
      }
      _settleXtream(playlistId, accepted: true);
      return saved;
    } catch (_) {
      _settleXtream(playlistId, accepted: false);
      // ÉCHEC après insertion (fetch catégories/chaînes, 0 chaîne) → on
      // retire la playlist orpheline : on ne garde QUE le valide.
      if (playlistId != null) {
        BlackBox.instance.info('DB', 'liste $playlistId supprimée (import Xtream échoué)');
        await _deletePlaylist(playlistId);
        if (publish != null) {
          await _emitCurrentState();
        }
      }
      rethrow;
    } finally {
      if (httpClient == null) xtream.dispose();
    }
  }

  // ============================================================
  //  SUPPRESSION
  // ============================================================

  /// [reason] : qui retire la liste (« client », « retirée par le panel »…).
  /// Écrit dans la boîte noire : le 05/10/2026, une liste a disparu
  /// PENDANT son import (« FOREIGN KEY constraint failed ») sans qu'aucune
  /// ligne ne dise qui l'avait supprimée.
  Future<void> deletePlaylist(int playlistId, {String reason = 'client'}) async {
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> rows = await db.query(
      'playlists', where: 'id = ?', whereArgs: <Object>[playlistId], limit: 1,
    );
    if (rows.isNotEmpty) {
      // Petite écriture validée avant de vider l'écran et avant le gros DELETE.
      await DeletedSources.remember(SourceFingerprint.ofPlaylist(await _playlistFromRow(rows.single)));
    }
    // Une relecture déjà en vol ne doit pas republier l'ancien cache après
    // la suppression immédiate affichée ci-dessous.
    _stateRevision++;
    _settleXtream(playlistId, accepted: false);
    BlackBox.instance.info('DB', 'liste $playlistId supprimée ($reason)');
    // Vidage SYNCHRONE du cache mémoire + émission immédiate d'une
    // liste vide AVANT le DELETE SQL. Sur grosses playlists (20k+
    // chaînes), le delete cascade prend 10-30s — sans ce vidage,
    // l'UI continue d'afficher les vieilles chaînes pendant tout
    // ce temps et l'utilisateur a l'impression que rien ne s'est
    // passé. Avec : la home se vide instantanément, puis on
    // ré-émet l'état réel à la fin du DELETE pour rester cohérent.
    final List<Playlist> remainingPlaylists = _playlistsCache
        .where((Playlist p) => p.id != playlistId)
        .toList();
    final List<Channel> remainingChannels = _channelsCache
        .where((Channel c) => c.playlistId != playlistId)
        .toList();
    _playlistsCache = remainingPlaylists;
    _channelsCache = remainingChannels;
    if (!_playlistsController.isClosed) {
      _playlistsController.add(remainingPlaylists);
    }
    if (!_channelsController.isClosed) {
      _channelsController.add(remainingChannels);
    }

    // Maintenant le DELETE SQL réel (peut prendre du temps sur
    // grosses playlists, mais l'UI est déjà à jour).
    await _deletePlaylist(playlistId, rememberDeletion: true);
    // Re-émet l'état "officiel" depuis la DB pour rester cohérent
    // en cas d'incohérence (rare).
    await _emitCurrentState();
  }

  // ============================================================
  //  REFRESH — re-télécharge la même source
  // ============================================================

  /// Re-télécharge une playlist existante en utilisant les mêmes
  /// paramètres d'origine. Supprime les anciennes chaînes et
  /// Re-synchronise TOUTES les playlists en parallèle. Renvoie le
  /// nombre de playlists actualisées avec succès. Sert au bouton
  /// "Actualiser" de la home et à l'auto-refresh au démarrage.
  // Anti-concurrence (P1-1) : refreshAll re-télécharge + re-parse TOUTES les
  // sources (gros pics mémoire). Il est appelé par le bouton « Actualiser », le
  // timer 24 h et l'auto-refresh — sans verrou, deux passes pouvaient se
  // chevaucher et DOUBLER le pic mémoire (suspect OOM). On garantit une seule
  // passe à la fois.
  bool _refreshingAll = false;

  /// Message à montrer si la dernière actualisation a laissé une
  /// liste de côté. `null` quand tout a réussi.
  final ValueNotifier<String?> refreshWarning = ValueNotifier<String?>(null);

  ///
  /// [skipSyncedWithin] : ignore les sources synchronisées il y a moins que
  /// cette durée (ex. une source que le panel vient de poser à l'instant :
  /// inutile de la re-télécharger une 2e fois dans la foulée).
  /// Les sources DÉSACTIVÉES ne sont pas re-téléchargées (économie réseau et
  /// mémoire) : elles le seront à leur réactivation au prochain passage.
  Future<int> refreshAll({Duration? skipSyncedWithin}) async {
    if (_refreshingAll) return 0; // une passe déjà en cours → on ne double pas
    _refreshingAll = true;
    try {
      final List<Playlist> all = await getAllPlaylists();
      final int? freshAfter = skipSyncedWithin == null
          ? null
          : DateTime.now().subtract(skipSyncedWithin).millisecondsSinceEpoch;
      int ok = 0;
      int failed = 0;
      for (final Playlist p in all) {
        if (!shouldRefreshPlaylist(
          p,
          freshAfter: freshAfter,
          pendingLegacy: RepairFlags.refreshPendingLegacy,
        )) {
          continue;
        }
        try {
          final bool result = await refreshPlaylist(p);
          if (result) {
            ok++;
          } else {
            failed++;
          }
        } catch (_) {
          // On n'arrête pas les autres listes, mais on retient l'échec
          // pour le dire à l'écran (avant, c'était silencieux).
          failed++;
        }
      }
      refreshWarning.value = failed > 0
          ? 'Une liste n\'a pas pu être actualisée. Les autres sont à jour.'
          : null;
      // Nettoyage : retire toute source qui s'est vidée (code qui n'a
      // plus de chaîne) pour ne pas laisser de playlist morte traîner.
      await pruneEmptyPlaylists();
      return ok;
    } finally {
      _refreshingAll = false;
    }
  }

  /// Supprime les playlists DÉJÀ synchronisées qui n'ont AUCUNE chaîne
  /// (un code/stream qui « n'a pas marché »). Évite qu'une source morte
  /// reste et embrouille l'app. On IGNORE les playlists jamais
  /// synchronisées (last_synced_at NULL = ajout en cours), et on ne
  /// touche pas à une source temporairement injoignable (elle garde son
  /// dernier `channel_count` > 0). Renvoie le nombre supprimé.
  Future<int> pruneEmptyPlaylists() async {
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> rows = await db.query(
      'playlists',
      columns: <String>['id'],
      where: 'last_synced_at IS NOT NULL '
          'AND (channel_count IS NULL OR channel_count = 0)',
    );
    if (rows.isEmpty) return 0;
    for (final Map<String, Object?> r in rows) {
      BlackBox.instance.info('DB', 'liste ${r['id']} supprimée (vide après synchro)');
      await _deletePlaylist(r['id'] as int);
    }
    await _emitCurrentState();
    return rows.length;
  }

  /// Variante "soft" pour l'auto-refresh au démarrage : ne rafraîchit
  /// que les playlists dont `lastSyncedAt` date de plus de [staleness].
  /// Évite de re-fetch à chaque ouverture d'app si l'utilisateur lance
  /// 5 fois dans l'heure.
  Future<int> refreshStale({
    Duration staleness = const Duration(hours: 12),
  }) async {
    final List<Playlist> all = await getAllPlaylists();
    final int cutoff =
        DateTime.now().subtract(staleness).millisecondsSinceEpoch;
    int ok = 0;
    for (final Playlist p in all) {
      // Même garde qu'une actualisation manuelle : ne pas télécharger une
      // liste cachée ou déjà en cours d'ajout au démarrage (double mémoire).
      if (!shouldRefreshPlaylist(
        p,
        freshAfter: cutoff,
        pendingLegacy: RepairFlags.refreshPendingLegacy,
      )) {
        continue;
      }
      try {
        if (await refreshPlaylist(p)) ok++;
      } catch (_) {}
    }
    return ok;
  }

  /// Un réveil du panel, une reprise réseau et le minuteur de mise à jour
  /// peuvent arriver ensemble. Deux remplacements concurrents risqueraient
  /// de publier la réponse la plus ancienne en dernier.
  final Map<int, Future<bool>> _refreshes = <int, Future<bool>>{};

  /// La liste garde son identifiant, les favoris et les réglages des profils.
  ///
  /// Retourne `true` si la sync a réussi, lance une Exception sinon.
  Future<bool> refreshPlaylist(Playlist playlist, {bool panelRevision = false}) async {
    final id = playlist.id;
    if (id == null) return false;
    final pending = _refreshes[id];
    if (pending != null) {
      if (!panelRevision) return pending;
      // Une demande partie avant la publication ne peut pas la confirmer.
      // Attendre sa fin puis relire, même si cette demande a échoué.
      try {
        await pending;
      } catch (_) {}
      return refreshPlaylist(playlist, panelRevision: true);
    }
    final refresh = _refreshPlaylist(playlist);
    _refreshes[id] = refresh;
    try {
      return await refresh;
    } finally {
      _refreshes.remove(id);
    }
  }

  Future<bool> _refreshPlaylist(Playlist playlist) async {
    final Database db = await PlaylistDatabase.instance.database;

    if (playlist.type == PlaylistType.m3u && playlist.m3uUrl != null) {
      final http.Client client = http.Client();
      try {
        // Même fetcher robuste qu'à l'ajout initial (Latin-1 fallback,
        // User-Agent navigateur, strip BOM, timeout 90s).
        // Remplace les chaînes existantes, ATOMIQUEMENT : si le processus
        // est tué entre l'effacement et la fin des insertions (box à 1 Go,
        // import lourd), la base garde l'ancienne liste complète au lieu
        // d'une liste vide ou tronquée jusqu'à l'actualisation suivante.
        // Fonction à part : octets et liste parsée sont libérés AVANT la
        // relecture de l'écran (_emitCurrentState).
        final String? epgUrl = playlist.epgUrl;
        final bool wantEpg =
            !RepairFlags.epgRefreshOff && epgUrl != null && epgUrl.isNotEmpty;
        final _ImportedCatalog imported = await _loadParseReplaceM3u(
          db,
          playlist,
          client: client,
          wantEpg: wantEpg,
        );
        await _emitCurrentState();
        // Le guide suit la liste : avant, il n'était téléchargé qu'à
        // l'ajout de la source et ne gardait que 48 h → vide au 3e jour.
        // Même chemin qu'à l'ajout (ids connus, Xtream sauté). Repli :
        // RepairFlags.epgRefreshOff.
        final _EpgPlan? epgPlan = imported.epgPlan;
        if (wantEpg && epgPlan != null) {
          unawaited(_syncEpg(epgUrl, epgPlan));
        }
        return true;
      } finally {
        client.close();
      }
    }

    if (playlist.type == PlaylistType.xtream &&
        playlist.xtreamServer != null &&
        playlist.xtreamUsername != null &&
        playlist.xtreamPassword != null) {
      final XtreamClient xtream = XtreamClient(
        serverUrl: playlist.xtreamServer!,
        username: playlist.xtreamUsername!,
        password: playlist.xtreamPassword!,
      );
      try {
        await xtream.verifyCredentials();
        // Atomique, même raison que pour le M3U ci-dessus. Fonction à part :
        // la liste importée est libérée AVANT la relecture de l'écran.
        final String? xtreamEpg = playlist.epgUrl;
        final bool wantEpg = !RepairFlags.epgRefreshOff &&
            xtreamEpg != null &&
            xtreamEpg.isNotEmpty;
        final _ImportedCatalog imported = await _fetchReplaceXtream(
          db,
          xtream,
          playlistId: playlist.id!,
          wantEpg: wantEpg,
        );
        await _emitCurrentState();
        // Le guide Xtream suit la liste, apparié par epg_channel_id.
        // Repli : RepairFlags.epgRefreshOff.
        final _EpgPlan? epgPlan = imported.epgPlan;
        if (wantEpg && epgPlan != null) {
          unawaited(_syncEpg(xtreamEpg, epgPlan));
        }
        return true;
      } finally {
        xtream.dispose();
      }
    }

    return false;
  }

  // ============================================================
  //  Import en fonctions courtes (libération mémoire, 11/11/2026)
  // ============================================================
  //  Chaque aide télécharge, analyse et écrit en base, puis ne rend que le
  //  NOMBRE de chaînes et le résumé du guide ([_ImportedCatalog]). Les octets
  //  bruts et la liste importée vivent dans SON cadre : à son retour ils ne
  //  sont plus atteignables, et la relecture complète qui suit
  //  (setActivePlaylist / _emitCurrentState) ne les double plus. Sur une box
  //  à 899 Mo avec 50 000 chaînes, c'était un catalogue entier en trop
  //  pendant la relecture, puis pendant tout le téléchargement du guide.

  /// Téléchargement + parse en isolate. Les octets bruts (jusqu'à 60 Mo)
  /// meurent au retour de cette fonction, avant l'insertion.
  Future<M3uParseResult> _loadAndParseM3u(
    String url, {
    required http.Client client,
    required int playlistId,
  }) async {
    // Octets bruts : décodage ET parsing dans l'isolate (le fil UI ne
    // touche jamais au contenu, même pour un fichier de 60 Mo).
    final Uint8List body = await _loadM3uBody(url, httpClient: client);
    return M3uParser.parseBytesInBackground(body, playlistId: playlistId);
  }

  Future<_ImportedCatalog> _loadParseInsertM3u(
    String url, {
    required http.Client client,
    required int playlistId,
    required bool wantEpg,
  }) async {
    final M3uParseResult parsed = await _loadAndParseM3u(
      url,
      client: client,
      playlistId: playlistId,
    );
    if (parsed.channels.isEmpty) {
      if (client is ClipboardProviderClient) {
        throw const ClipboardImportFailure(ClipboardImportReason.invalidPlaylist);
      }
      // Source invalide → on lève ; le `catch` de l'appelant retire l'orpheline.
      final String hint = parsed.warnings.isEmpty
          ? ''
          : '\n\nDétails parser :\n${parsed.warnings.take(3).join('\n')}';
      throw Exception(
        'Aucune chaîne trouvée dans le fichier M3U. '
        'URL invalide ou format incompatible ?$hint',
      );
    }
    await _ensurePlaylistRow(playlistId);
    await _insertChannels(parsed.channels);
    return _ImportedCatalog(
      parsed.channels.length,
      wantEpg ? _epgPlanFor(parsed.channels) : null,
    );
  }

  Future<_ImportedCatalog> _loadParseReplaceM3u(
    Database db,
    Playlist playlist, {
    required http.Client client,
    required bool wantEpg,
  }) async {
    final M3uParseResult parsed = await _loadAndParseM3u(
      playlist.m3uUrl!,
      client: client,
      playlistId: playlist.id!,
    );
    if (parsed.channels.isEmpty) {
      throw Exception('Aucune chaîne dans la nouvelle version.');
    }
    await _replaceChannelsOf(db, playlist.id!, parsed.channels);
    return _ImportedCatalog(
      parsed.channels.length,
      wantEpg ? _epgPlanFor(parsed.channels) : null,
    );
  }

  /// Seul un premier import TV demandé depuis le formulaire LAB peut montrer
  /// un extrait. Les chaînes provisoires restent en mémoire jusqu'au résultat
  /// complet. Une autre source ou un autre profil garde son catalogue.
  void Function(List<Channel>)? _firstXtreamChannels(String owner, VoidCallback? ready) {
    if (ready == null ||
        !progressiveXtream ||
        !mergeAllPlaylists ||
        RepairFlags.importFirstBatchOff ||
        _pendingXtream != null ||
        _channelsCache.isNotEmpty) {
      return null;
    }
    final revision = _stateRevision;
    return (channels) {
      if (channels.isEmpty ||
          owner != ActiveProfile.instance.id ||
          revision != _stateRevision ||
          _pendingXtream != null ||
          _channelsCache.isNotEmpty) {
        return;
      }
      final id = channels.first.playlistId;
      if (id == null) return;
      final result = Completer<bool>();
      _pendingXtream = (id: id, result: result);
      for (final channel in channels) {
        _xtreamOutcomes[channel] = result.future;
      }
      _channelsCache = channels;
      _channelsController.add(channels);
      ready();
    };
  }

  Future<_ImportedCatalog> _fetchInsertXtream(
    XtreamClient xtream, {
    required int playlistId,
    required bool wantEpg,
    bool clipboard = false,
    void Function(List<Channel>)? onFirstChannels,
    String? ownerProfileId,
  }) async {
    final List<Channel> channels = await xtream.fetchLiveChannels(
      playlistId: playlistId,
      onFirstChannels: onFirstChannels,
    );
    if (channels.isEmpty) {
      // Compte sans chaîne live → on lève ; le `catch` de l'appelant retire l'orpheline.
      if (clipboard) {
        throw const ClipboardImportFailure(ClipboardImportReason.invalidPlaylist);
      }
      throw Exception(
        'Aucune chaîne live disponible pour ce compte Xtream.',
      );
    }
    await _ensurePlaylistRow(playlistId);
    if (ownerProfileId != null) {
      // Les interrupteurs des autres profils doivent être posés AVANT que
      // leurs premières chaînes puissent être lues ou émises depuis SQLite.
      final others = <String>{
        ...ProfileRepository.instance.catalog.profiles.map((p) => p.id),
        ActiveProfile.instance.id,
      }..remove(ownerProfileId);
      await reserveForProfile(playlistId, owner: ownerProfileId, others: others, notify: false);
    }
    if (onFirstChannels == null) {
      await _insertChannels(channels);
    } else {
      // Le lot d'aperçu n'a rien écrit. Une interruption de l'écriture
      // finale ne doit pas laisser une fraction du catalogue sur disque.
      final db = await PlaylistDatabase.instance.database;
      await db.transaction((txn) => _insertChannelsImpl(channels, executor: txn));
    }
    return _ImportedCatalog(
      channels.length,
      wantEpg
          ? _epgPlanFor(
              channels,
              xtreamEpgIds: Map<String, String>.of(xtream.epgChannelIds),
            )
          : null,
    );
  }

  Future<_ImportedCatalog> _fetchReplaceXtream(
    Database db,
    XtreamClient xtream, {
    required int playlistId,
    required bool wantEpg,
  }) async {
    final List<Channel> channels = await xtream.fetchLiveChannels(
      playlistId: playlistId,
    );
    if (channels.isEmpty) {
      throw Exception('Aucune chaîne live disponible.');
    }
    await _replaceChannelsOf(db, playlistId, channels);
    return _ImportedCatalog(
      channels.length,
      wantEpg
          ? _epgPlanFor(
              channels,
              xtreamEpgIds: Map<String, String>.of(xtream.epgChannelIds),
            )
          : null,
    );
  }

  // ============================================================
  //  Helpers SQLite internes
  // ============================================================

  Future<int> _insertPlaylist(Playlist playlist, {bool clipboard = false}) async {
    await DeletedSources.migrateLegacy();
    final Database db = await PlaylistDatabase.instance.database;
    // Phase 1+/Multi-serveurs : si c'est la PREMIERE playlist (la
    // table etait vide), on la marque auto-active. Sinon, les
    // suivantes sont inactives par defaut (l'user les active
    // explicitement depuis l'UI). Comme ca le user qui n'utilise
    // qu'une playlist n'a jamais besoin de "choisir" — l'app marche
    // naturellement.
    final List<Map<String, Object?>> existing = await db.query(
      'playlists',
      columns: <String>['id'],
      limit: 1,
    );
    final bool isFirst = existing.isEmpty;
    final Map<String, Object?> map = playlist.toMap();
    if (clipboard) map['clipboard_import_session'] = _clipboardSession;
    if (isFirst) {
      map['is_active'] = 1;
    }
    map['xtream_password'] =
        await PlaylistSecret.seal(map['xtream_password'] as String?);
    map['m3u_url'] = await PlaylistSecret.seal(map['m3u_url'] as String?);
    final List<String> keys = await DeletedSources.hashes(SourceFingerprint.ofPlaylist(playlist));
    return db.transaction((Transaction txn) async {
      for (final String key in keys) {
        final List<Map<String, Object?>> deleted = await txn.query(
          'deleted_sources', where: 'fingerprint = ?', whereArgs: <Object>[key], limit: 1,
        );
        if (deleted.isNotEmpty) {
          throw const PlaylistDeletedException();
        }
      }
      return txn.insert('playlists', map);
    });
  }

  Future<void> _deletePlaylist(int id, {bool rememberDeletion = false, bool interruptedClipboardOnly = false}) async {
    BlackBox.instance.breadcrumb('Suppression de la liste $id');
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> source = await db.query(
      'playlists', where: 'id = ?', whereArgs: <Object>[id], limit: 1,
    );
    final List<String> keys = rememberDeletion && source.isNotEmpty
        ? await DeletedSources.hashes(SourceFingerprint.ofPlaylist(await _playlistFromRow(source.first)))
        : <String>[];
    // Le refus durable et l'effacement sont validés ensemble : une coupure
    // au milieu ne laisse pas une source supprimée sans sa mémoire de refus.
    await db.transaction((Transaction txn) async {
      if (interruptedClipboardOnly) {
        final pending = await txn.query('playlists', columns: ['id'],
            where: 'id = ? AND $_interruptedClipboard', whereArgs: [id, _clipboardSession]);
        if (pending.isEmpty) return;
      }
      await DeletedSources.rememberHashes(txn, keys);
      // Phase 1+/Multi-serveurs : si on delete l'active, on promeut la
      // plus ancienne playlist restante comme nouvelle active. Comme ca
      // l'user n'a pas a aller manuellement reactiver une autre source
      // apres suppression.
      final List<Map<String, Object?>> wasActive = await txn.query(
        'playlists',
        columns: <String>['id'],
        where: 'id = ? AND is_active = 1',
        whereArgs: <Object>[id],
        limit: 1,
      );
      // Suppression EXPLICITE des chaînes de cette liste AVANT la liste.
      // On ne se repose pas sur le seul `ON DELETE CASCADE` : il exige que
      // `PRAGMA foreign_keys = ON` soit actif (ce qui est désormais le cas,
      // cf. PlaylistDatabase._onConfigure), mais ce delete direct garantit
      // le nettoyage même sur d'anciennes bases et purge toute chaîne déjà
      // orpheline. Sans ça, les chaînes réapparaissaient après suppression.
      final int channelsGone =
          await txn.delete('channels', where: 'playlist_id = ?', whereArgs: <Object>[id]);
      final int rowsGone =
          await txn.delete('playlists', where: 'id = ?', whereArgs: <Object>[id]);
      // Preuve pour la boîte noire : « 0 liste » = la ligne avait DÉJÀ disparu
      // (mesuré le 06/10/2026 : « FOREIGN KEY constraint failed » à l'écriture
      // des chaînes, puis suppression d'une liste qui n'existait plus).
      BlackBox.instance.info(
          'DB', 'liste $id : $rowsGone ligne(s), $channelsGone chaîne(s) effacée(s)');
      if (wasActive.isNotEmpty) {
        final List<Map<String, Object?>> next = await txn.query(
          'playlists',
          columns: <String>['id'],
          orderBy: 'created_at ASC',
          limit: 1,
        );
        if (next.isNotEmpty) {
          await txn.update(
            'playlists',
            <String, Object?>{'is_active': 1},
            where: 'id = ?',
            whereArgs: <Object>[next.first['id'] as int],
          );
        }
      }
    });
    // Le numéro d'une liste effacée ne doit rester dans aucun carnet de
    // profil : SQLite peut le redonner à une liste ajoutée plus tard.
    await ProfileSourceSwitches.writeAll(id, off: false);
    if (_profileOffOwner.isNotEmpty) await _loadProfileSwitches();
  }

  /// Vérifie qu'un téléchargement terminé est encore demandé. Une liste
  /// retirée pendant le réseau reste retirée : jamais de réinsertion.
  Future<void> _ensurePlaylistRow(
    int playlistId,
  ) async {
    final Database db = await PlaylistDatabase.instance.database;
    final List<Map<String, Object?>> row = await db.query(
      'playlists',
      columns: <String>['id'],
      where: 'id = ?',
      whereArgs: <Object>[playlistId],
      limit: 1,
    );
    if (row.isNotEmpty) return;
    // Une disparition signifie annulation. La recréer ici annulait une
    // suppression décidée pendant les longues requêtes M3U/Xtream.
    throw const PlaylistDeletedException();
  }

  /// La passe « nouvelles chaînes » doit-elle re-télécharger [playlist] ?
  /// Règle pure (testée) : jamais une liste cachée ; jamais une liste
  /// à jour depuis moins que la fenêtre ([freshAfter]) ; et jamais une liste
  /// JAMAIS synchronisée (`lastSyncedAt` nul = ajout en cours : la
  /// re-télécharger en parallèle doublait la mémoire sur une box 1 Go),
  /// sauf repli `zuno.refresh.pending_legacy`.
  static bool shouldRefreshPlaylist(
    Playlist playlist, {
    required int? freshAfter,
    required bool pendingLegacy,
  }) {
    if (playlist.hidden) return false;
    final int? last = playlist.lastSyncedAt;
    if (last == null) return pendingLegacy;
    if (freshAfter != null && last > freshAfter) return false;
    return true;
  }

  /// Insert toutes les chaînes en CHUNKS de 1000 + ré-émet l'état
  /// après chaque chunk. Sur grosses playlists (20k+), l'utilisateur
  /// voit le compteur grimper en direct au lieu d'attendre 30s qu'un
  /// gros batch finisse.
  ///
  /// Performance comparée :
  ///   - Avant : 1 batch de 27 085 inserts = ~25s freeze, puis pop
  ///   - Après : 27 batches de 1 000 = ~25s total mais l'UI se
  ///     rafraîchit toutes les ~900ms (chunk + emit) — sensation
  ///     "ça avance" au lieu de "ça dort".
  Future<void> _insertChannels(List<Channel> channels) async {
    BlackBox.instance.breadcrumb('Insertion en base de ${channels.length} chaînes');
    final Stopwatch sw = Stopwatch()..start();
    // Premier lot affiché tout de suite, SEULEMENT si la box n'a encore
    // aucune chaîne : la relecture ne ramène alors que ce lot (≤ 1 000
    // lignes), pas toute la base. Une box déjà garnie garde la règle
    // anti-OOM (une seule lecture, à la fin). Repli : RepairFlags.
    final bool firstBatch =
        !RepairFlags.importFirstBatchOff && _channelsCache.isEmpty;
    await _insertChannelsImpl(channels, emitFirstChunk: firstBatch);
    BlackBox.instance.info('DB', '${channels.length} chaînes insérées en ${sw.elapsedMilliseconds} ms');
    BlackBox.instance.breadcrumb('');
  }

  /// Efface puis réinsère les chaînes de [playlistId] dans UNE transaction.
  /// Tout ou rien : une mort du processus au milieu laisse l'ancienne
  /// liste intacte (SQLite annule la transaction au prochain démarrage).
  /// Le journal de la boîte noire et la progression restent les mêmes.
  Future<void> _replaceChannelsOf(
    Database db,
    int playlistId,
    List<Channel> channels,
  ) async {
    BlackBox.instance.breadcrumb(
        'Remplacement en base de ${channels.length} chaînes (liste $playlistId)');
    final Stopwatch sw = Stopwatch()..start();
    await db.transaction((Transaction txn) async {
      // Le compteur et les chaînes sont publiés ensemble. Si la liste a
      // été retirée pendant le réseau, ne pas recréer une seule chaîne.
      final changed = await txn.update(
        'playlists',
        <String, Object?>{
          'channel_count': channels.length,
          'last_synced_at': DateTime.now().millisecondsSinceEpoch,
          'clipboard_import_session': null,
        },
        where: 'id = ?',
        whereArgs: <Object>[playlistId],
      );
      if (changed != 1) throw const PlaylistDeletedException();
      await txn.delete(
        'channels',
        where: 'playlist_id = ?',
        whereArgs: <Object>[playlistId],
      );
      await _insertChannelsImpl(channels, executor: txn);
    });
    BlackBox.instance.info('DB',
        '${channels.length} chaînes remplacées en ${sw.elapsedMilliseconds} ms');
    BlackBox.instance.breadcrumb('');
  }

  Future<void> _insertChannelsImpl(
    List<Channel> channels, {
    DatabaseExecutor? executor,
    bool emitFirstChunk = false,
  }) async {
    const int chunkSize = 1000;
    // 90 lignes × 10 colonnes = 900 paramètres : sous la limite historique
    // SQLite de 999, y compris sur les anciennes box Android. Un seul INSERT
    // par ligne créait 50 000 opérations à encoder/envoyer au moteur natif.
    // On garde les lots visibles de 1 000 et la transaction du remplacement.
    const int rowsPerStatement = 90;
    const String rowParameters = '(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)';
    const String insertPrefix = 'INSERT INTO channels '
        '(playlist_id, external_id, name, category, stream_url, logo_url, '
        'is_live, catchup_supported, catchup_days, catchup_source) VALUES ';
    // Dans une transaction, les lots DOIVENT passer par la transaction :
    // un `db.batch()` y resterait bloqué (verrou de sqflite).
    final DatabaseExecutor db =
        executor ?? await PlaylistDatabase.instance.database;
    for (int i = 0; i < channels.length; i += chunkSize) {
      final int end = (i + chunkSize > channels.length)
          ? channels.length
          : i + chunkSize;
      final Batch batch = db.batch();
      for (int j = i; j < end; j += rowsPerStatement) {
        final int statementEnd = (j + rowsPerStatement > end)
            ? end
            : j + rowsPerStatement;
        final List<Object?> values = <Object?>[];
        for (int row = j; row < statementEnd; row++) {
          final Channel ch = channels[row];
          values.addAll(<Object?>[
            ch.playlistId,
            ch.id,
            ch.name,
            ch.category,
            ch.streamUrl,
            ch.logoUrl,
            ch.isLive ? 1 : 0,
            ch.catchupSupported ? 1 : 0,
            ch.catchupDays,
            ch.catchupSource,
          ]);
        }
        // Les données restent liées : apostrophes, Unicode et URL ne sont
        // jamais concaténés dans le SQL. Une erreur annule le lot entier.
        batch.rawInsert(
          insertPrefix +
              List<String>.filled(statementEnd - j, rowParameters).join(', '),
          values,
        );
      }
      await batch.commit(noResult: true);
      ImportProgressBus.saving(end, channels.length);
      // Première liste de la box : ses 1 000 premières chaînes s'affichent
      // pendant que les suivantes s'enregistrent (hors transaction : la
      // lecture verrait une base vide). Un seul lot, pas un par tranche :
      // la relecture reste bornée à 1 000 lignes (voir ci-dessous).
      if (emitFirstChunk && i == 0 && end < channels.length && executor == null) {
        await _emitCurrentState();
      }
    }
    // ANTI-OOM (P1-3) : on N'ÉMET PLUS d'état ICI — ni par tranche, ni à la
    // fin. Chaque appelant ré-émet l'état UNE seule fois APRÈS l'insertion
    // (addM3u/addXtream → setActivePlaylist ; refreshPlaylist →
    // _emitCurrentState). Avant, `_emitCurrentState()` relisait TOUTE la base
    // (jusqu'à 50k Channel) pendant l'import → une matérialisation complète
    // supplémentaire EN PLUS de `parsed.channels` déjà en RAM = pic mémoire qui
    // faisait planter les box faibles. On lit la base une seule fois, à la fin.
    // Seule exception, bornée : le premier lot d'une box encore vide
    // (emitFirstChunk), où la relecture ne peut ramener que ce lot.
  }

  Future<void> _updatePlaylistMetrics(Playlist playlist) async {
    if (playlist.id == null) return;
    final Database db = await PlaylistDatabase.instance.database;
    final changed = await db.update(
      'playlists',
      <String, Object?>{
        'last_synced_at': playlist.lastSyncedAt,
        'clipboard_import_session': null,
        'channel_count': playlist.channelCount,
      },
      where: 'id = ?',
      whereArgs: <Object>[playlist.id!],
    );
    if (changed != 1) throw const PlaylistDeletedException();
  }

  int _stateRevision = 0;

  Future<void> _emitCurrentState() async {
    final int revision = ++_stateRevision;
    if (progressiveXtream && _profileOffOwner != ActiveProfile.instance.id) {
      await _loadProfileSwitches();
      if (revision != _stateRevision) return;
    }
    final Stopwatch sw = Stopwatch()..start();
    final guides = <String, String>{};
    final List<Channel> channels = await _getAllChannels(guides);
    final List<Playlist> playlists = await getAllPlaylists();
    if (revision != _stateRevision) return;
    BlackBox.instance.info('DB', 'lecture : ${channels.length} chaînes, ${playlists.length} liste(s) en ${sw.elapsedMilliseconds} ms');
    // Met à jour les caches synchrones avant d'émettre
    // (`currentChannels` est ainsi cohérent avec le dernier event).
    _channelsCache = channels;
    if (AppPlatform.isZunoAndroidTv) {
      EpgRepository.instance.setM3uVariantGuideIds(guides);
    }
    _playlistsCache = playlists;
    // Les noms/genres/pays déjà calculés pour des chaînes qui ont quitté le
    // catalogue (liste supprimée, source changée) ne restent plus en mémoire.
    ChannelPrecompute.retainOnly(channels);
    if (!_channelsController.isClosed) {
      _channelsController.add(channels);
    }
    if (!_playlistsController.isClosed) {
      _playlistsController.add(playlists);
    }
  }

  // ============================================================
  //  Mapping Channel ↔ SQLite
  // ============================================================

  /// Colonnes lues par [_channelFromMap], plus `local_id` (pagination).
  static const List<String> _kChannelColumns = <String>[
    'local_id',
    'external_id',
    'playlist_id',
    'name',
    'category',
    'stream_url',
    'is_live',
    'logo_url',
    'catchup_supported',
    'catchup_days',
    'catchup_source',
  ];

  Channel _channelFromMap(Map<String, Object?> map) {
    return Channel(
      id: map['external_id'] as String,
      playlistId: map['playlist_id'] as int?,
      name: map['name'] as String,
      category: map['category'] as String,
      streamUrl: map['stream_url'] as String,
      isLive: (map['is_live'] as int? ?? 1) == 1,
      logoUrl: map['logo_url'] as String?,
      catchupSupported: (map['catchup_supported'] as int? ?? 0) == 1,
      catchupDays: map['catchup_days'] as int?,
      catchupSource: map['catchup_source'] as String?,
    );
  }
}

/// Ce qui survit à un import : le nombre de chaînes et, si un guide est
/// prévu, son résumé. Jamais la liste elle-même (voir `_syncEpgFor`).
class _ImportedCatalog {
  const _ImportedCatalog(this.count, this.epgPlan);
  final int count;
  final _EpgPlan? epgPlan;
}

/// Résumé du guide : la table epg_channel_id (Xtream) OU les identifiants
/// connus (M3U). Ne référence aucun [Channel].
class _EpgPlan {
  const _EpgPlan.xtream(Map<String, List<String>> map, this.replayIds)
      : xtreamIdMap = map,
        knownIds = null;
  const _EpgPlan.known(Set<String> ids, this.replayIds)
      : xtreamIdMap = null,
        knownIds = ids;
  final Map<String, List<String>>? xtreamIdMap;
  final Set<String>? knownIds;

  /// Identifiants des chaînes à catch-up (voir [_epgPlanFor]).
  final Set<String> replayIds;
}
