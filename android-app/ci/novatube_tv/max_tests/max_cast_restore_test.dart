// MAX uniquement. Pont Google simulé, aucun appareil ni accès réseau.
import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/cast/data/cast_manager.dart';
import 'package:tv_king/features/cast/data/cast_transport.dart';
import 'package:tv_king/features/cast/data/dlna_profiles.dart';
import 'package:tv_king/features/cast/data/google_cast_api.dart';
import 'package:tv_king/features/cast/data/google_cast_transport.dart';
import 'package:tv_king/features/cast/data/stream_probe.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';

class _Receiver implements CastTransport {
  final titles = <String>[];
  @override
  Future<void> playStream({
    required String streamUrl,
    String title = 'Test',
    String? imageUrl,
  }) async {
    titles.add(title);
  }

  @override
  Future<void> pause() async {}
  @override
  Future<void> resume() async {}
  @override
  Future<void> stop() async {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('Le même format HLS peut être un direct ou une vidéo à la demande',() async {
    const bridge = MethodChannel('com.manzilionellm.tvking/cast');
    final messenger=TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final modes=<bool>[];
    messenger.setMockMethodCallHandler(bridge,(call) async {
      if (call.method=='loadMedia') modes.add(call.arguments['live'] as bool);
      return true;
    });
    addTearDown(()=>messenger.setMockMethodCallHandler(bridge,null));
    for (final live in [false,true]) {
      final result=await GoogleCastApi.instance.loadMedia(
        live:live, title:'Essai',streamUrl:'https://example.invalid/index.m3u8',
        mime:'application/x-mpegURL',receiverHost:'192.168.10.15');
      expect(result,isTrue);
    }
    expect(modes,equals([false,true]));
  });
  const bridge = MethodChannel('com.manzilionellm.tvking/cast');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const snapshot = <String, Object>{
    'host': '192.168.3.8',
    'id': 'test',
    'port': 8009,
    'name': 'Salon',
    'model': 'Test',
    'state': 'playing',
  };
  const boot = CastNativeSessionEvent('resumed_at_boot');
  group('Google Cast, pont Android simulé', () {
    late CastManager manager;
    late _Receiver receiver;
    late List<MethodCall> calls;
    late List<CastDevice> destinations;
    late Future<Object?> reply;
    setUp(() {
      receiver = _Receiver();
      calls = [];
      destinations = [];
      reply = Future.value(snapshot);
      messenger.setMockMethodCallHandler(bridge, (c) async {
        calls.add(c);
        if (c.method == 'maxRestore') return await reply;
        return null;
      });
      manager = CastManager.forTesting(
        transportFactory: (route) {
          destinations.add(route);
          return receiver;
        },
        probe: (url) async =>
            StreamProbeResult(originalUrl: url, finalUrl: url, success: true),
      );
    });
    tearDown(() async {
      await manager.disconnect();
      manager.dispose();
      messenger.setMockMethodCallHandler(bridge, null);
    });
    for (final state in ['playing', 'paused', 'waiting']) {
      test(
        'Reprise $state sans chargement, puis zap explicite sur la même destination',
        () async {
          reply = Future.value({...snapshot, 'state': state});
          manager.debugNativeSessionEvent(boot);
          expect(manager.isCasting, isFalse);
          await Future<void>.delayed(Duration.zero);
          final target = manager.device;
          expect(target?.host, snapshot['host']);
          expect(target?.port, snapshot['port']);
          expect(target?.name, snapshot['name']);
          expect(target?.kind, CastDeviceKind.chromecast);
          expect(manager.selectedDevice, same(target));
          expect(manager.hasActiveSession, isTrue);
          expect(
            manager.state,
            {
              'playing': CastState.casting,
              'paused': CastState.paused,
              'waiting': CastState.idle,
            }[state],
          );
          expect(calls.map((c) => c.method), ['maxRestore']);
          expect(receiver.titles, isEmpty);
          final changed = await manager.castChannelOnCurrentSession(
            streamUrl: 'https://example.invalid/test.webm',
            title: 'Chaîne de test',
          );
          expect(changed, isTrue);
          expect(destinations.single, same(target));
          expect(receiver.titles, ['Chaîne de test']);
          expect(
            calls.singleWhere((c) => c.method == 'stop').arguments['host'],
            snapshot['host'],
          );
        },
      );
    }
    test("La déconnexion annule la reprise en attente", () async {
      final pending = Completer<Object?>();
      reply = pending.future;
      manager.debugNativeSessionEvent(boot);
      await manager.disconnect();
      pending.complete(snapshot);
      await Future<void>.delayed(Duration.zero);
      expect(manager.hasActiveSession, isFalse);
      expect(manager.hasTarget, isFalse);
      expect(manager.device, isNull);
      expect(receiver.titles, isEmpty);
    });
    test("Refus d'une route différente ou incomplète", () async {
      final api = GoogleCastApi.instance;
      expect((await api.maxRestore('192.168.3.9')).device, isNull);
      for (final patch in [
        {'host': '127.0.0.1'},
        {'host': '0.0.0.0'},
        {'port': 0},
        {'port': 65536},
        {'id': ''},
        {'state': 'idle'},
      ]) {
        reply = Future.value({...snapshot, ...patch});
        final result = await api.maxRestore(null);
        expect(result.device, isNull);
        expect(result.status, 'idle');
      }
    });
    test(
      "L'arrêt de la session restaurée vise exclusivement la cible du SDK",
      () async {
        manager.debugNativeSessionEvent(boot);
        await Future<void>.delayed(Duration.zero);
        await manager.disconnect();
        expect(calls.map((c) => c.method), [
          'maxRestore',
          'stop',
          'disconnect',
        ]);
        for (final command in calls.skip(1)) {
          expect(command.arguments['host'], snapshot['host']);
        }
        expect(manager.hasTarget, isFalse);
      },
    );
  });
  test('WebM selon le chemin, sans confusion avec les paramètres', () {
    const url = 'https://example.invalid/live/movie.WeBm?fallback=.ts';
    expect(GoogleCastTransport.mediaMime(url), 'video/webm');
    final profile = DlnaProfiles.select(
      url: url,
      finalMime: null,
      isLive: false,
    );
    expect(profile.mime, 'video/webm');
    expect(profile.fileExtension, 'webm');
    expect(profile.profileName, isNull);
    expect(
      DlnaProfiles.select(url: url, finalMime: 'audio/webm; codecs=opus').mime,
      'audio/webm',
    );
    expect(
      GoogleCastTransport.mediaMime(
        'https://example.invalid/live/channel.ts?q=.webm',
      ),
      'video/mp2t',
    );
    expect(
      GoogleCastTransport.mediaMime('https://example.invalid/movie.mp4'),
      'video/mp4',
    );
    expect(
      GoogleCastTransport.mediaMime('https://example.invalid/live/index.m3u8'),
      'application/x-mpegURL',
    );
  });
}
