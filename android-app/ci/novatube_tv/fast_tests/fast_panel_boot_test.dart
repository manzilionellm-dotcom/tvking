// Le serveur local n'émet AUCUN ordre. Une liste déjà attribuée doit être
// importée dès register. L'accusé confirme uniquement la fin de l'écriture.
// Ces durées concernent le dépôt Flutter, pas le focus ni le rendu Android.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart' show AppLifecycleState;
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/app/novatube_tv_edition.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/device/data/novatube_identity.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/playlists/data/remote_source_repository.dart';
import 'package:tv_king/features/subscription/data/novatube_atlas.dart';
import 'package:tv_king/features/subscription/data/remote_activation_watch.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/tv/presentation/tv_app.dart';

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  test('Atlas local sans signal, cache, reprise, reconnexion et refus',
      () async {
    HttpOverrides.global = null;
    SharedPreferences.setMockInitialValues({
      NovatubeIdentity.kRawKey: '0123456789AB',
      NovatubeIdentity.kDeviceKeyKey: 'b' * 64,
    });
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    final tmp = await Directory.systemTemp.createTemp('nova-panel-');
    PlaylistDatabase.debugFilePath = '${tmp.path}/test.db';
    PlaylistRepository.mergeAllPlaylists = true;
    final repo = PlaylistRepository.instance;
    final state = SubscriptionState.instance;
    final watch = RemoteActivationWatch.instance;
    final routes = StreamController<List<ConnectivityResult>>();
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final origin = 'http://127.0.0.1:${server.port}';
    NovatubeAtlas.baseUrl = origin;
    final release = Completer<void>();
    final saved = Completer<int>();
    final resumed = Completer<void>();
    final blocked = Completer<void>();
    final elapsed = Stopwatch();
    int downloads = 0, states = 0;
    addTearDown(() async {
      watch.stop();
      if (!release.isCompleted) release.complete();
      await routes.close();
      await server.close(force: true);
      await PlaylistDatabase.instance.closeForTesting();
      await tmp.delete(recursive: true);
    });
    server.listen((req) async {
      final res = req.response;
      final path = req.uri.path;
      await req.drain<void>();
      if (path == '/test.m3u') {
        downloads++;
        res.writeln('#EXTM3U');
        for (var i = 0; i < 2000; i++) {
          res.writeln('#EXTINF:-1 group-title="A",Mire $i\n$origin/live/$i.ts');
        }
        await res.flush();
        await release.future;
        res.writeln('#EXTINF:-1 group-title="A",Fin\n$origin/live/fin.ts');
      } else if (path.endsWith('/register') || path.endsWith('/state')) {
        states++;
        res.write(jsonEncode({
          'ok': true, 'status': states >= 3 ? 'banned' : 'active',
          'active': states < 3, 'playback_allowed': states < 3,
          'access_kind': 'trial', 'source_rev': 7, 'sources_ok': true,
          'sources': [
            {'type': 'm3u', 'label': 'Local', 'm3u_url': '$origin/test.m3u'}
          ],
        }));
      } else {
        if (path.endsWith('/ack') && !saved.isCompleted) {
          saved.complete(elapsed.elapsedMilliseconds);
        }
        res.write('{"ok":true,"box":[]}');
      }
      await res.close();
    });
    await Future.wait([repo.initialize(), state.initialize()]);
    final first = repo.channelsStream.firstWhere((list) => list.isNotEmpty);
    binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    elapsed.start();
    watch.start(novaBoot: true, transports: routes.stream);
    try {
      final batch = await first.timeout(const Duration(seconds: 4));
      final firstMs = elapsed.elapsedMilliseconds;
      expect(batch.length, inInclusiveRange(1, 48));
      expect(RemoteSourceRepository.syncing.value, isTrue);
      expect(TvGate.canShowHome(hasOwnList: repo.currentChannels.isNotEmpty), isTrue);
      expect(saved.isCompleted, isFalse);
      expect(states, 1);
      release.complete();
      final ackMs = await saved.future.timeout(const Duration(seconds: 10));
      expect(repo.currentChannels, hasLength(2001));
      debugPrint('NOVA_PANEL_BENCH local_repository first_ms=$firstMs ack_ms=$ackMs');
    } finally {
      if (!release.isCompleted) release.complete();
    }

    // Aucun nouveau téléchargement à la reprise. La réponse de blocage
    // reçue après retour du Wi-Fi doit prévaloir sur le cache existant.
    void observe() {
      if (states == 2 && !resumed.isCompleted) resumed.complete();
      if (state.shouldBlockUser && !blocked.isCompleted) blocked.complete();
    }
    state.addListener(observe);
    addTearDown(() => state.removeListener(observe));
    for (final step in <AppLifecycleState>[
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      binding.handleAppLifecycleStateChanged(step);
    }
    await resumed.future.timeout(const Duration(seconds: 3));
    expect(state.canUsePlayer, isTrue);
    routes.add([ConnectivityResult.wifi]);
    routes.add([ConnectivityResult.wifi]);
    await Future<void>.delayed(const Duration(milliseconds: 100));
    expect(states, 2);
    routes.add([ConnectivityResult.none]);
    routes.add([ConnectivityResult.wifi]);
    await blocked.future.timeout(const Duration(seconds: 3));
    expect(states, 3);
    expect(downloads, 1);
    expect(NovatubeAtlas.instance.servedSources, isNull);
    expect(TvGate.canShowHome(hasOwnList: repo.currentChannels.isNotEmpty), isFalse);
    watch.stop();
    await state.resetForTesting();
    await state.initialize();
    expect(state.canUsePlayer, isFalse);
  }, skip: kNovatubeTv ? false : 'NovaTube TV uniquement');
}
