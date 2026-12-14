// =========================================================
//  last_known_good_test.dart — Une mauvaise liste ne détruit jamais la
//  dernière bonne (vrai code de synchronisation, vrai SQLite)
// =========================================================
//  RemoteSourceRepository.sync() réel, PlaylistRepository réel (SQLite via
//  sqflite_common_ffi), serveur et fournisseurs simulés par MockClient
//  (http.runWithClient) — aucune adresse réelle.
//
//  Pannes injectées sur la NOUVELLE liste, l'ancienne étant retirée par le
//  panel : HTTP 500, délai dépassé, liste vide, fichier invalide ; puis le
//  tour suivant où la nouvelle liste est mise de côté (délai de réessai).
//  Attendu : l'ancienne liste reste chargée (mêmes chaînes) tant qu'aucune
//  nouvelle n'est chargée ; le rapport de lecture dit « refusée, ancienne
//  gardée » avec la révision servie.
//  Contre-preuve : avec le repli `zuno.source.drop_first_legacy` (ancien
//  ordre), le même scénario efface la bonne liste — le test détecte bien
//  le défaut.
// =========================================================
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/app/repair_flags.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/playlists/data/favorites_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/playlists/data/remote_source_repository.dart';
import 'package:tv_king/features/playlists/domain/playlist.dart';
import 'package:tv_king/features/subscription/data/box_signal_client.dart';
import 'package:tv_king/features/subscription/data/remote_activation_watch.dart';

const String kMac = 'MK:AA:BB:CC:DD:EE';

String _m3u(String tag, int n) {
  final StringBuffer sb = StringBuffer('#EXTM3U\n');
  for (int i = 0; i < n; i++) {
    sb.write('#EXTINF:-1 tvg-id="$tag$i" group-title="G",$tag $i\nhttp://127.0.0.1/s/$tag/$i.ts\n');
  }
  return sb.toString();
}

/// Serveur simulé : `served` = listes que le panel sert, `rev` = révision.
class _World {
  List<Map<String, Object?>> served = <Map<String, Object?>>[];
  List<Map<String, Object?>> revoked = <Map<String, Object?>>[];
  Map<String, Object?>? legacySource;
  int rev = 0;
  int reads = 0;
  bool blocked = false;
  String revisionField = 'rev';
  Future<http.Response> Function()? supplier;
  final List<Map<String, dynamic>> acknowledgements = [];
  final confirmed = Completer<void>();

  http.Client client() => MockClient((http.Request r) async {
        final String path = r.url.path;
        if (path == '/api/heartbeat' || path.startsWith('/api/status/')) {
          return http.Response(jsonEncode({
            'exists': true, 'paid': true, 'status': 'active', 'source_rev': rev,
          }), 200);
        }
        if (path.startsWith('/api/box/ack/')) {
          final ack = jsonDecode(r.body)['orders'].single as Map<String, dynamic>;
          acknowledgements.add(ack);
          if (ack['state'] != 'received' && !confirmed.isCompleted) confirmed.complete();
          return http.Response('{"ok":true}', 200);
        }
        if (path.startsWith('/api/device-source/')) {
          return http.Response(jsonEncode(<String, Object?>{
            'mac': kMac,
            if (blocked) 'blocked': 'expired',
            'sources': blocked ? [] : served,
            'source': legacySource ?? (served.isEmpty ? null : served.first),
            'revoked': revoked,
            'updated_at': 1791300000000 + rev,
            revisionField: rev,
          }), 200);
        }
        if (path.startsWith('/api/')) return http.Response('{}', 404);
        switch (r.url.host) {
          case 'good-a.invalid':
            reads++;
            if (supplier != null) return supplier!();
            return http.Response(_m3u('A', 5), 200);
          case 'good-b.invalid':
            return http.Response(_m3u('B', 7), 200);
          case 'http500.invalid':
            return http.Response('erreur', 500);
          case 'timeout.invalid':
            throw TimeoutException('fournisseur muet (injecté)');
          case 'empty.invalid':
            return http.Response('', 200);
          case 'html.invalid':
            return http.Response('<html><body>Forbidden</body></html>', 200);
        }
        return http.Response('inconnu', 404);
      });

  void serve(String host) {
    rev += 1;
    served = <Map<String, Object?>>[
      <String, Object?>{'type': 'm3u', 'm3u_url': 'http://$host/list.m3u', 'origin': 'panel'},
    ];
  }

  void clear() {
    rev += 1;
    served = <Map<String, Object?>>[];
  }
}

Future<RemoteSyncResult> _sync(_World w, {bool force = true}) =>
    http.runWithClient(() => RemoteSourceRepository.sync(force: force), w.client);

Future<List<Playlist>> _lists() => PlaylistRepository.instance.getAllPlaylists();

bool _has(List<Playlist> ps, String host) => ps.any((Playlist p) => (p.m3uUrl ?? '').contains(host));

int _channels(List<Playlist> ps, String host) =>
    ps.firstWhere((Playlist p) => (p.m3uUrl ?? '').contains(host)).channelCount;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;

  setUp(() async {
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    dir = await Directory.systemTemp.createTemp('zuno-lkg-');
    await PlaylistDatabase.instance.closeForTesting();
    PlaylistDatabase.debugFilePath = '${dir.path}/tv_king.db';
    PlaylistRepository.mergeAllPlaylists = true;
    SharedPreferences.setMockInitialValues(<String, Object>{
      'device.virtual_mac.v1': kMac,
      'device.secret.v1': 'synthetic-fixture-secret-at-least-32-characters',
    });
    RepairFlags.sourceDropFirstLegacy = false;
    RepairFlags.sourceRetryAlways = false;
    RemoteSourceRepository.lastReport = null;
    RemoteSourceRepository.resetImportQueueForTesting();
  });

  tearDown(() async {
    RemoteActivationWatch.instance.stopForTesting();
    RepairFlags.sourceDropFirstLegacy = false;
    await PlaylistDatabase.instance.closeForTesting();
    try {
      await dir.delete(recursive: true);
    } catch (_) {}
  });

  test('même lien, nouvelle révision Atlas, remplacement unique et favoris intacts', () async {
    final w = _World()..revisionField = 'source_rev'..serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    final before = (await _lists()).single;
    final db = await PlaylistDatabase.instance.database;
    await FavoritesRepository.instance.initialize();
    final channel = (await db.query('channels', limit: 1)).single['external_id'];
    await db.insert('favorites', {'channel_id': channel});
    w.supplier = () async => http.Response(_m3u('A', 9), 200);
    w.rev++;
    // Deux chemins concourants, une seule requête au fournisseur.
    await Future.wait([_sync(w, force: false), _sync(w)]);
    final after = (await _lists()).single;
    expect(after.id, before.id);
    expect(after.channelCount, 9);
    expect(await db.query('channels'), hasLength(9));
    expect((await db.query('favorites')).single['channel_id'], channel);
    expect(RemoteSourceRepository.lastReport!.configRev, 2);
    expect(w.reads, 2);
    await PlaylistDatabase.instance.closeForTesting();
    expect(await _sync(w), RemoteSyncResult.loaded);
    expect(w.reads, 2, reason: 'une réouverture ne rejoue pas la publication');
    w.blocked = true;
    expect(await _sync(w), RemoteSyncResult.networkError);
    expect((await _lists()).single.channelCount, 9);
  });

  test('même lien en panne, aucune fausse confirmation puis reprise de la même révision', () async {
    final w = _World()..serve('good-a.invalid');
    await _sync(w);
    final before = (await _lists()).single;
    w.rev++;
    for (final body in ['', '<html>Erreur</html>']) {
      w.supplier = () async => http.Response(body, 200);
      expect(await _sync(w), RemoteSyncResult.sourceFailed);
      expect(RemoteSourceRepository.lastReport!.keptPrevious, isTrue);
      expect(RemoteSourceRepository.lastReport!.configRev, 2);
      expect((await _lists()).single.lastSyncedAt, before.lastSyncedAt);
      expect(PlaylistRepository.instance.currentChannels, hasLength(5));
    }
    final readsBeforeRecovery = w.reads; // Plusieurs signatures HTTP possibles sur refus.
    w.supplier = () async => http.Response(_m3u('A', 8), 200);
    expect(await _sync(w), RemoteSyncResult.loaded);
    expect((await _lists()).single.channelCount, 8);
    expect(RemoteSourceRepository.lastReport!.error, isNull);
    expect(w.reads, readsBeforeRecovery + 1);
  });

  test('activation ZUNO · reçu perdu, nouveau contenu, panne puis suppression locale', () async {
    final w = _World();
    Future<bool> activate(int revision) => http.runWithClient(
          () => RemoteSourceRepository.applyZunoActivation(
            url: 'http://good-a.invalid/list.m3u',
            label: 'Salon',
            revision: revision,
          ),
          w.client,
        );
    expect(await activate(10), isTrue);
    final first = (await _lists()).single;
    expect(await activate(10), isTrue);
    expect(w.reads, 1, reason: 'une répétition du reçu ne relit pas le lien');

    w.supplier = () async => throw TimeoutException('panne simulée');
    expect(await activate(11), isFalse);
    expect((await _lists()).single.channelCount, 5);
    w.supplier = () async => http.Response(_m3u('A', 11), 200);
    expect(await activate(11), isTrue);
    final saved = (await _lists()).single;
    expect(saved.id, first.id);
    expect(saved.channelCount, 11);

    final reads = w.reads;
    await PlaylistRepository.instance.deletePlaylist(saved.id!);
    expect(await activate(12), isFalse);
    expect(await _lists(), isEmpty);
    expect(w.reads, reads, reason: 'un retrait volontaire survit au renvoi');
  });

  test('erreur SQLite pendant le remplacement, annulation des chaînes et du compteur', () async {
    final w = _World()..serve('good-a.invalid');
    await _sync(w);
    final db = await PlaylistDatabase.instance.database;
    await db.execute("CREATE TRIGGER fail_refresh BEFORE INSERT ON channels "
        "BEGIN SELECT RAISE(ABORT, 'fixture'); END");
    w.rev++;
    w.supplier = () async => http.Response(_m3u('B', 8), 200);
    expect(await _sync(w), RemoteSyncResult.sourceFailed);
    expect(await db.query('channels'), hasLength(5));
    expect((await _lists()).single.channelCount, 5);
    await db.execute('DROP TRIGGER fail_refresh');
    expect(await _sync(w), RemoteSyncResult.loaded);
    expect((await _lists()).single.channelCount, 8);
  });

  test('accusé Atlas seulement après la réponse du fournisseur et le commit SQLite', () async {
    PackageInfo.setMockInitialValues(appName: 'ZUNO', packageName: 'com.sevenmotion.zuno.tv',
        version: '1.25.0', buildNumber: '125', buildSignature: '');
    final w = _World()..serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    final waiting = Completer<void>();
    final provider = Completer<http.Response>();
    w.rev++;
    w.supplier = () {
      waiting.complete();
      return provider.future;
    };
    await http.runWithClient(() async {
      final operation = RemoteActivationWatch.instance.applyOrdersForTesting(
        const [BoxOrder(id: 301, kind: 'source', fleet: false, orderId: 'ord_fixture_301')],
      );
      await waiting.future.timeout(const Duration(seconds: 5));
      expect(w.acknowledgements.map((ack) => ack['state']), ['received']);
      expect((await _lists()).single.channelCount, 5);
      provider.complete(http.Response(_m3u('A', 8), 200));
      expect(await operation, isTrue);
      await w.confirmed.future.timeout(const Duration(seconds: 5));
      expect(w.acknowledgements.last['state'], 'applied');
      expect(w.acknowledgements.last['config_rev'], 2);
      expect((await _lists()).single.channelCount, 8);
    }, w.client);
  });

  test('HTTP 500, délai dépassé, liste vide, fichier invalide, puis tour en délai de réessai : la liste A reste',
      () async {
    final _World w = _World();
    w.serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    expect(_channels(await _lists(), 'good-a.invalid'), 5);

    for (final String bad in <String>['http500.invalid', 'timeout.invalid', 'empty.invalid', 'html.invalid']) {
      w.serve(bad);
      final RemoteSyncResult r = await _sync(w);
      final List<Playlist> ps = await _lists();
      expect(r, RemoteSyncResult.sourceFailed, reason: bad);
      expect(_has(ps, 'good-a.invalid'), isTrue, reason: '$bad : la dernière bonne liste doit rester');
      expect(_channels(ps, 'good-a.invalid'), 5, reason: '$bad : ses chaînes aussi');
      expect(_has(ps, bad), isFalse, reason: '$bad : la candidate refusée ne reste pas');
      expect(RemoteSourceRepository.lastReport!.result, 'sourceFailed');
      expect(RemoteSourceRepository.lastReport!.keptPrevious, isTrue, reason: bad);
      expect(RemoteSourceRepository.lastReport!.configRev, w.rev, reason: 'révision servie rapportée');
    }

    // Tour suivant SANS forçage : html.invalid vient d'échouer → mise de côté
    // (non essayée). Défaut corrigé le 06/10/2026 : A était alors effacée.
    final RemoteSyncResult skipped = await _sync(w, force: false);
    expect(skipped, RemoteSyncResult.sourceFailed);
    expect(_channels(await _lists(), 'good-a.invalid'), 5, reason: 'liste en délai de réessai : A reste');

    // Une bonne liste arrive : B chargée, ALORS seulement A part.
    w.serve('good-b.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    final List<Playlist> after = await _lists();
    expect(_channels(after, 'good-b.invalid'), 7);
    expect(_has(after, 'good-a.invalid'), isFalse);
    expect(RemoteSourceRepository.lastReport!.keptPrevious, isFalse);

    // Le panel vide tout : intention explicite, on efface.
    w.clear();
    await _sync(w);
    expect(await _lists(), isEmpty);
  });

  test('contre-preuve : ancien ordre (effacer puis importer) → la bonne liste est perdue', () async {
    final _World w = _World();
    w.serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    RepairFlags.sourceDropFirstLegacy = true;
    w.serve('http500.invalid');
    await _sync(w);
    expect(_has(await _lists(), 'good-a.invalid'), isFalse,
        reason: 'l’ancien ordre détruit la dernière bonne liste : le test ci-dessus le détecterait');
  });

  test('suppression explicite au panel : retirée même si la remplaçante échoue', () async {
    final _World w = _World();
    w.serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    w.revoked = List<Map<String, Object?>>.of(w.served);
    w.serve('http500.invalid');
    expect(await _sync(w), RemoteSyncResult.sourceFailed);
    expect(_has(await _lists(), 'good-a.invalid'), isFalse);
    await PlaylistDatabase.instance.closeForTesting();
    // Une ancienne réponse de configuration ne doit pas annuler le retrait.
    w.revoked = <Map<String, Object?>>[];
    w.serve('good-a.invalid');
    await _sync(w);
    expect(_has(await _lists(), 'good-a.invalid'), isFalse);
  });

  test('sources vide fait autorité sur le champ source historique', () async {
    final _World w = _World();
    w.serve('good-a.invalid');
    expect(await _sync(w), RemoteSyncResult.loaded);
    w.legacySource = w.served.first;
    w.clear();
    await _sync(w);
    await _sync(w);
    expect(await _lists(), isEmpty);
  });
}
