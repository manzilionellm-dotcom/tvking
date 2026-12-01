import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/core/app/box_memory_budget.dart';
import 'package:tv_king/features/playlists/data/playlist_import_limits.dart';
import 'package:tv_king/features/playlists/data/clipboard_import_failure.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/playlists/domain/open_source_input.dart';
import 'package:tv_king/features/playlists/domain/playlist.dart';

const catalogue = '#EXTM3U\n#EXTINF:-1,Fixture\nhttp://video.invalid/1.ts\n';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final repo = PlaylistRepository.instance;
  late Directory temp;
  late Database db;

  setUpAll(() async {
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    SharedPreferences.setMockInitialValues({});
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    PlaylistRepository.mergeAllPlaylists = true;
    temp = await Directory.systemTemp.createTemp('zuno-clipboard-provider-');
    PlaylistDatabase.debugFilePath = '${temp.path}/db';
    db = await PlaylistDatabase.instance.database;
  });

  setUp(() async {
    await db.delete('playlists');
    await repo.initialize();
  });

  tearDownAll(() async {
    await PlaylistDatabase.instance.closeForTesting();
    PlaylistDatabase.debugFilePath = null;
    await temp.delete(recursive: true);
  });

  Future<Playlist> connect(String url, Future<http.Response> Function(http.Request) serve) {
    return repo.importClipboardPlaylist(
      OpenSourceInput.clipboardPlaylist(url)!, 'Fixture',
      httpClient: MockClient(serve),
    );
  }

  test('get.php exact, HTTP en premier avec port et paramètres conservés', () async {
    const raw = 'https://provider.invalid:8111/panel/get.php?password=p%2Fs&username=u%2B1&token=A%2BB&token=C';
    final requests = <Uri>[];
    final playlist = await connect(raw, (request) async {
      requests.add(request.url);
      return http.Response(catalogue, 200);
    });
    expect(requests, [Uri.parse(raw.replaceFirst('https:', 'http:'))]);
    expect(playlist.type, PlaylistType.m3u);
    expect(playlist.m3uUrl, raw.replaceFirst('https:', 'http:'));
    expect(playlist.channelCount, 1);
  });

  test('le port explicite et les paramètres survivent au repli HTTPS original', () async {
    const raw = 'https://provider.invalid:8555/catalogue.m3u8?signature=A%2BB';
    final requests = <Uri>[];
    final saved = await connect(raw, (request) async {
      requests.add(request.url);
      if (request.url.scheme == 'http') throw http.ClientException('transport');
      return http.Response(catalogue, 200);
    });
    expect(requests, [Uri.parse(raw.replaceFirst('https:', 'http:')), Uri.parse(raw)]);
    expect(saved.m3uUrl, raw);
    expect(await db.query('playlists'), hasLength(1));
  });

  test('export ordinaire sans type : ajoute type sans réencoder les paramètres', () async {
    const raw = 'http://provider.invalid:8111/sub/get.php?password=p%2Fs&username=u%2B1&output=ts';
    final urls = <String>[];
    final saved = await connect(raw, (request) async {
      urls.add(request.url.toString());
      return request.url.queryParameters.containsKey('type')
          ? http.Response(catalogue, 200)
          : http.Response('', 404);
    });
    expect(urls, [raw, '$raw&type=m3u_plus']);
    expect(saved.m3uUrl, '$raw&type=m3u_plus');
    expect(OpenSourceInput.typedClipboardUrl('$raw&sig=abc'), isNull);
    expect(OpenSourceInput.typedClipboardUrl('$raw&output=m3u8'), isNull);
    expect(OpenSourceInput.typedClipboardUrl('$raw#local'), '$raw&type=m3u_plus#local');
  });

  test('export indisponible et signé : API Xtream du même dossier et identifiants exacts', () async {
    const raw = 'http://provider.invalid:8111/sub/get.php?password=p%2Fs&username=u%2B1&token=sig';
    final seen = <Uri>[];
    final saved = await connect(raw, (request) async {
      final url = request.url;
      seen.add(url);
      expect(url.host, 'provider.invalid');
      expect(url.port, 8111);
      if (url.path == '/sub/get.php') return http.Response('', 404);
      expect(url.path, '/sub/player_api.php');
      expect(url.queryParameters['username'], 'u+1');
      expect(url.queryParameters['password'], 'p/s');
      final Object data = switch (url.queryParameters['action']) {
        null => {'user_info': {'auth': 1, 'status': 'Active'}},
        'get_live_categories' => [],
        'get_live_streams' => [{'stream_id': 1, 'name': 'Direct fixture'}],
        _ => throw StateError('Action inattendue'),
      };
      return http.Response(jsonEncode(data), 200);
    });
    expect(saved.type, PlaylistType.xtream);
    expect(saved.m3uUrl, raw);
    expect(saved.xtreamServer, 'http://provider.invalid:8111/sub');
    expect(seen.where((u) => u.path.endsWith('get.php')), [Uri.parse(raw)]);
    expect((await db.query('channels')).single['stream_url'],
        'http://provider.invalid:8111/sub/u%2B1/p%2Fs/1.ts');
  });

  test('les redirections locales passent, les changements d’hôte ou port sont refusés', () async {
    const raw = 'http://provider.invalid/source.m3u?token=fixture';
    final paths = <String>[];
    await connect(raw, (request) async {
      paths.add(request.url.path);
      return request.url.path == '/source.m3u'
          ? http.Response('', 302, headers: {'location': '/export.m3u'})
          : http.Response(catalogue, 200);
    });
    expect(paths, ['/source.m3u', '/export.m3u']);
    for (final location in ['//elsewhere.invalid/file?token=fixture', '//provider.invalid:8111/file']) {
      final requests = <Uri>[];
      await expectLater(connect(raw, (request) async {
        requests.add(request.url);
        return http.Response('', 302, headers: {'location': location});
      }), throwsA(isA<ClipboardImportFailure>().having((e) => e.reason, 'reason', ClipboardImportReason.unavailable)));
      expect(requests, [Uri.parse(raw)]);
    }
  });

  test('refus du compte et limitation HTTP rapportés sans identifiants ni source orpheline', () async {
    const raw = 'http://provider.invalid/sub/get.php?username=u&password=fixture';
    for (final status in [401, 403, 429, 451]) {
      final requests = <Uri>[];
      await expectLater(connect(raw, (request) async {
        requests.add(request.url);
        return http.Response('', status);
      }), throwsA(isA<ClipboardImportFailure>().having((e) => e.reason, 'reason',
          status == 401 || status == 403 ? ClipboardImportReason.accessDenied : ClipboardImportReason.unavailable)));
      expect(requests.toSet(), {Uri.parse(raw)});
      expect(await db.query('playlists'), isEmpty);
    }
  });

  test('HTTP 884 vide : un seul export puis un compte vérifié sur la même origine', () async {
    const raw = 'http://fixture.invalid/get.php?username=demo&password=fixture&type=m3u_plus&output=ts';
    final requests = <Uri>[];
    final saved = await connect(raw, (request) async {
      final uri = request.url;
      requests.add(uri);
      expect(uri.host, 'fixture.invalid');
      if (uri.path == '/get.php') return http.Response('', 884);
      expect(uri.path, '/player_api.php');
      expect(uri.queryParameters['username'], 'demo');
      expect(uri.queryParameters['password'], 'fixture');
      final Object data = switch (uri.queryParameters['action']) {
        null => {'user_info': {'auth': 1, 'status': 'Active'}},
        'get_live_categories' => [{'category_id': '1', 'category_name': 'Fixture'}],
        'get_live_streams' => [{'stream_id': 27, 'name': 'Fixture', 'category_id': '1', 'direct_source': ''}],
        _ => throw StateError('Unexpected endpoint'),
      };
      return http.Response(jsonEncode(data), 200);
    });
    expect(saved.type, PlaylistType.xtream);
    expect(saved.channelCount, 1);
    expect(requests.where((u) => u.path == '/get.php'), hasLength(1));
    expect((await db.query('channels')).single['stream_url'], 'http://fixture.invalid/demo/fixture/27.ts');
  });

  test('un export 884 exige une authentification réussie avant tout accès au catalogue', () async {
    const raw = 'http://fixture.invalid/get.php?username=demo&password=fixture&type=m3u_plus&output=ts';
    for (final account in [
      {'auth': 0, 'status': 'Active'},
      {'auth': 1, 'status': 'Expired'},
    ]) {
      final requests = <Uri>[];
      await expectLater(connect(raw, (request) async {
        requests.add(request.url);
        if (request.url.path == '/get.php') return http.Response('', 884);
        return http.Response(jsonEncode({'user_info': account}), 200);
      }), throwsA(isA<ClipboardImportFailure>().having(
          (failure) => failure.reason, 'reason', ClipboardImportReason.accessDenied)));
      expect(requests.map((u) => u.path), ['/get.php','/player_api.php']);
      expect(requests.last.queryParameters.containsKey('action'), isFalse);
      expect(await db.query('playlists'), isEmpty);
    }
  });

  test('catalogue handset 57 778 entrées, 928 catégories, lecture SQLite complète', () async {
    if (const String.fromEnvironment('ZUNO_EDITION') != 'handset') return;
    BoxMemoryBudget.debugTier = BoxRamTier.balanced;
    addTearDown(() => BoxMemoryBudget.debugTier = null);
    expect(handsetLiveChannelLimit(BoxRamTier.tight), 50000);
    final raw = 'http://fixture.invalid/get.php?username=demo&password=fixture&type=m3u_plus&output=ts';
    final saved = await connect(raw, (request) async {
      if (request.url.path == '/get.php') return http.Response('', 884);
      final Object data = switch (request.url.queryParameters['action']) {
        null => {'user_info': {'auth': 1, 'status': 'Active'}},
        'get_live_categories' => [
          for (int i = 1; i <= 928; i++) {'category_id': '$i', 'category_name': 'Group $i'},
        ],
        'get_live_streams' => [
          for (int i = 1; i <= 57778; i++)
            {'stream_id': i, 'name': 'Channel $i', 'category_id': '${1 + (i - 1) % 928}', 'direct_source': ''},
        ],
        _ => throw StateError('Unexpected endpoint'),
      };
      return http.Response(jsonEncode(data), 200);
    });
    expect(saved.channelCount, 57778);
    final counts = (await db.rawQuery('SELECT COUNT(*) AS n FROM channels')).single;
    expect(counts['n'], 57778);
    expect(repo.currentChannels, hasLength(57778));
    expect(repo.currentChannels.last.name, 'Channel 57778');
    await PlaylistDatabase.instance.closeForTesting();
    await repo.initialize();
    db = await PlaylistDatabase.instance.database;
    expect(repo.currentChannels, hasLength(57778));
    expect((await repo.getActivePlaylist())?.channelCount, 57778);
    expect(repo.currentChannels.last.name, 'Channel 57778');
  }, timeout: const Timeout(Duration(minutes: 3)));

  test('après une interruption, seul le brouillon automatique de l’ancien processus est retiré', () async {
    Future<int> insert(String name, {int? session, int? synced, int active = 0}) =>
        db.insert('playlists', {
          'name': name, 'type': 'm3u', 'created_at': 1, 'is_active': active,
          'clipboard_import_session': session, 'last_synced_at': synced,
        });
    await insert('interrompu', session: -1, active: 1);
    expect(await repo.getAllPlaylists(), isEmpty);
    expect(await repo.getActivePlaylist(), isNull);
    await insert('ajout manuel');
    await insert('terminé', session: -1, synced: 10);
    final started = Completer<void>();
    final release = Completer<void>();
    final active = connect('http://provider.invalid/source.m3u', (_) async {
      started.complete();
      await release.future;
      return http.Response(catalogue, 200);
    });
    await started.future;
    try {
      await repo.initialize();
      expect((await db.query('playlists')).map((row) => row['name']),
          unorderedEquals(['ajout manuel', 'terminé', 'Fixture']));
    } finally {
      release.complete();
      await active;
    }
    final completed = (await db.query('playlists', where: 'name = ?', whereArgs: ['Fixture'])).single;
    expect(completed['last_synced_at'], isNotNull);
    expect(completed['clipboard_import_session'], isNull);
  });
}
