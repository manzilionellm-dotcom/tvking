// Benchmark du code Dart sur Flutter Test. Aucun appel réseau, SDK ni TV.
// Pas de testWidgets, donc le chronomètre mesure le temps réel du processus.
// À lancer avec les mêmes dart-define que l'application et le rapport expanded.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/cast/data/cast_manager.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/cast/data/google_cast_api.dart';
import 'package:tv_king/features/cast/data/google_cast_transport.dart';
import 'package:tv_king/features/cast/data/stream_probe.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';
import 'package:tv_king/features/channels/domain/channel.dart';

const _bridge = MethodChannel('com.manzilionellm.tvking/cast');
const _cap = MethodChannel('com.sevenmotion.zuno/cast-capability');
const _host = '192.168.3.8';
const _snapshot = <String, Object>{
  'host': _host,
  'id': 'test',
  'port': 8009,
  'name': 'Salon',
  'model': 'Test',
  'state': 'playing',
};
const _boot = CastNativeSessionEvent('resumed_at_boot');
const _device = CastDevice(
    id: 'chromecast:test',
    name: 'Salon',
    host: _host,
    port: 8009,
    kind: CastDeviceKind.chromecast,
    controlUrl: 'mdns://$_host:8009');
const _hls = Channel(
    id: 'H',
    name: 'Direct HLS',
    category: 'Test',
    streamUrl: 'https://example.invalid/a.m3u8',
    isLive: true);
const _vod = Channel(
    id: 'V',
    name: 'Film MP4',
    category: 'Test',
    streamUrl: 'https://example.invalid/b.mp4',
    isLive: false);
const _hv = Channel(
    id: 'HV',
    name: 'Film HLS',
    category: 'Test',
    streamUrl: 'https://example.invalid/c.m3u8',
    isLive: false);
const _iterations = 30;
const _preheat = 5;

class _Timings {
  final values = <String, List<int>>{};
  bool warming = true;
  Future<T> measure<T>(String key, Future<T> Function() action) async {
    final sw = Stopwatch()..start();
    final value = await action();
    sw.stop();
    if (!warming) (values[key] ??= []).add(sw.elapsedMicroseconds);
    return value;
  }

  void report() {
    for (final entry in values.entries) {
      final raw = entry.value;
      expect(raw, hasLength(_iterations));
      final sorted = [...raw]..sort();
      print('NT111_GOOGLE ${jsonEncode({
            'case': entry.key,
            'count': raw.length,
            'unit': 'us',
            'median': (sorted[14] + sorted[15]) / 2,
            'p95': sorted[(.95 * sorted.length).ceil() - 1],
            'max': sorted.last,
            'raw': raw,
          })}');
    }
  }
}

class _Sdk {
  final calls = <MethodCall>[];
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  bool active = true;
  bool available = true;
  bool rejectPause = false;
  bool seekable = true;
  String mode = 'normal';
  String? loadId;
  String state = 'playing';
  Completer<void>? releaseEarly;
  Completer<void>? gotEarly;
  Completer<void>? gotLoad;
  Future<void> post(String method, Map<String, Object> args) async {
    final reply = await messenger.handlePlatformMessage(
        _bridge.name,
        _bridge.codec.encodeMethodCall(MethodCall(
            method, {if (loadId != null) 'loadId': loadId, ...args})),
        null);
    if (reply == null) throw StateError('Canal Dart absent');
    _bridge.codec.decodeEnvelope(reply);
  }

  Future<void> playing() => post('onMediaStateChanged', {
        'playerState': 'playing',
        'isPlaying': true,
        'isPaused': false,
        'isBuffering': false,
        'idleReason': 'none',
      });
  Future<void> deliver(String mode) async {
    if (mode == 'fail') {
      await post('onSessionEvent', {'event': 'load_failed', 'errorCode': 2100});
    } else if (mode == 'codec') {
      await post('onMediaStateChanged',
          {'playerState': 'idle', 'idleReason': 'error'});
    } else {
      await post('onSessionEvent', {'event': 'load_ok', 'errorCode': 0});
      await playing();
    }
  }

  Future<Object?> handler(MethodCall c) async {
    calls.add(c);
    switch (c.method) {
      case 'maxRestore':
        return {..._snapshot, 'state': state};
      case 'isCastAvailable':
        return available;
      case 'hasActiveSession':
        return active;
      case 'showRoutePicker':
        if (mode == 'start') {
          Timer(const Duration(milliseconds: 20), () {
            active = true;
            unawaited(post('onSessionEvent', {'event': 'started'}));
          });
        } else {
          active = true;
        }
        return null;
      case 'loadMedia':
        if (c.arguments['receiverHost'] != _host || mode == 'mismatch') {
          throw PlatformException(
              code: 'ROUTE_MISMATCH', message: 'ROUTE_MISMATCH');
        }
        loadId = c.arguments['loadId'] as String;
        gotLoad?.complete();
        if (mode == 'early') {
          final sent = GoogleCastApi.instance.mediaStateStream.first;
          await deliver('normal');
          await sent;
          gotEarly!.complete();
          await releaseEarly!.future;
        } else if (mode != 'quiet') {
          final outcome = mode;
          Timer.run(() {
            unawaited(deliver(outcome));
          });
        }
        return true;
      case 'maxCommand':
        return c.arguments['host'] == _host &&
            (c.arguments['action'] == 'volume' || seekable);
      case 'pause':
        if (rejectPause)
          throw PlatformException(
              code: 'ROUTE_MISMATCH', message: 'ROUTE_MISMATCH');
        return null;
      case 'play':
      case 'stop':
      case 'disconnect':
        return null;
      default:
        throw StateError('Méthode non prévue ${c.method}');
    }
  }

  Iterable<String> get methods => calls.map((c) => c.method);
  void start() {
    messenger.setMockMethodCallHandler(_bridge, handler);
    messenger.setMockMethodCallHandler(
        _cap, (c) async => c.method == 'isHandset' ? true : null);
  }

  void finish() {
    messenger.setMockMethodCallHandler(_bridge, null);
    messenger.setMockMethodCallHandler(_cap, null);
  }
}

CastManager makeManager() => CastManager.forTesting(
      transportFactory: GoogleCastTransport.new,
      probe: (url) async =>
          StreamProbeResult(originalUrl: url, finalUrl: url, success: true),
      timeout: const Duration(seconds: 3),
    );
Future<void> restore(CastManager m) async {
  final done = Completer<void>();
  void ready() {
    if (m.device != null && !done.isCompleted) done.complete();
  }

  m.addListener(ready);
  try {
    m.debugNativeSessionEvent(_boot);
    await done.future.timeout(const Duration(seconds: 2));
  } finally {
    m.removeListener(ready);
  }
}

Future<bool> zap(CastManager m, Channel c) => m.castChannelOnCurrentSession(
    streamUrl: c.streamUrl, title: c.name, channel: c);
Future<Object> failure(Future<dynamic> Function() action) async {
  try {
    await action();
  } on Exception catch (e) {
    return e;
  }
  throw StateError('Erreur annoncée mais action acceptée');
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Sdk sdk;
  setUp(() async {
    sdk = _Sdk()..start();
    await CastPlatform.initializeZuno();
    expect(CastPlatform.novaTubeMobileCast, isTrue);
  });
  tearDown(() => sdk.finish());
  test(
      'Restauration et commandes avec un transport Google réel et un canal Android simulé',
      () async {
    final t = _Timings();
    for (var i = -_preheat; i < _iterations; i++) {
      t.warming = i < 0;
      final m = makeManager();
      try {
        sdk.calls.clear();
        sdk.state = 'playing';
        await t.measure('restore_playing', () => restore(m));
        expect(m.state, CastState.casting);
        expect(m.device?.host, _host);
        expect(m.hasActiveSession, isTrue);
        expect(sdk.methods, ['maxRestore']);
        for (final channel in [_hls, _vod, _hv]) {
          sdk.calls.clear();
          final ok =
              await t.measure('zap_${channel.id}', () => zap(m, channel));
          expect(ok, isTrue);
          expect(m.currentTitle, channel.name);
          expect(m.state, CastState.casting);
          expect(sdk.methods, [
            if (channel == _hls) 'stop',
            'isCastAvailable',
            'hasActiveSession',
            'loadMedia'
          ]);
          if (channel == _hls) expect(sdk.calls.first.arguments['host'], _host);
          final args = sdk.calls.last.arguments;
          expect(args['receiverHost'], _host);
          expect(args['title'], channel.name);
          expect(args['streamUrl'], channel.streamUrl);
          expect(args['live'], channel.isLive);
          expect(args['mime'],
              channel == _vod ? 'video/mp4' : 'application/x-mpegURL');
        }
        sdk.calls.clear();
        sdk.rejectPause = true;
        await t.measure('pause_rejected', m.pause);
        expect(m.state, CastState.casting);
        sdk.rejectPause = false;
        await t.measure('pause', m.pause);
        expect(m.state, CastState.paused);
        await t.measure('resume', m.resume);
        expect(m.state, CastState.casting);
        expect(sdk.methods, ['pause', 'pause', 'play']);
        expect(sdk.calls.every((c) => c.arguments['host'] == _host), isTrue);
        for (final item in [
          ('volume', 1, true),
          ('seek', 1, true),
          ('seek', -1, true),
          ('seek', 1, false)
        ]) {
          sdk.calls.clear();
          sdk.seekable = item.$3;
          final key = 'api_${item.$1}_${item.$2}_${item.$3}';
          final result = await t.measure(key,
              () => GoogleCastApi.instance.maxCommand(_host, item.$1, item.$2));
          expect(result, item.$3);
          expect(sdk.calls.single.method, 'maxCommand');
          expect(sdk.calls.single.arguments,
              {'host': _host, 'action': item.$1, 'delta': item.$2});
        }
        sdk.calls.clear();
        await t.measure('disconnect', m.disconnect);
        expect(m.state, CastState.idle);
        expect(m.hasTarget, isFalse);
        expect(sdk.methods, ['stop', 'disconnect']);
        expect(sdk.calls.every((c) => c.arguments['host'] == _host), isTrue);
        for (final state in ['paused', 'waiting']) {
          sdk.calls.clear();
          sdk.state = state;
          await t.measure('restore_$state', () => restore(m));
          expect(
              m.state, state == 'paused' ? CastState.paused : CastState.idle);
          expect(m.device?.host, _host);
          expect(m.hasActiveSession, isTrue);
          expect(sdk.methods, ['maxRestore']);
          await m.disconnect();
        }
      } finally {
        await m.disconnect();
        m.dispose();
      }
    }
    t.report();
  });

  test('Refus du flux, du décodeur, de la route et service indisponible',
      () async {
    final t = _Timings();
    for (var i = -_preheat; i < _iterations; i++) {
      t.warming = i < 0;
      for (final mode in ['fail', 'codec', 'mismatch', 'unavailable']) {
        final m = makeManager();
        try {
          sdk.mode = mode;
          sdk.available = mode != 'unavailable';
          sdk.calls.clear();
          m.selectDevice(_device);
          final err =
              await t.measure('error_$mode', () => failure(() => zap(m, _vod)));
          expect(err, isNot(isA<TimeoutException>()));
          expect(
              err.toString(),
              contains({
                'fail': '2100',
                'codec': 'codec',
                'mismatch': 'ROUTE_MISMATCH',
                'unavailable': 'Google Play Services'
              }[mode]!));
          expect(m.state, CastState.error);
          expect(m.isCasting, isFalse);
          expect(sdk.methods, [
            'isCastAvailable',
            if (sdk.available) ...['hasActiveSession', 'loadMedia']
          ]);
        } finally {
          await m.disconnect();
          m.dispose();
        }
      }
    }
    t.report();
  });

  test(
      'Sélecteur simulé avec activation immédiate, scrutation réelle de Flutter',
      () async {
    final t = _Timings();
    for (var i = -_preheat; i < _iterations; i++) {
      t.warming = i < 0;
      sdk.active = false;
      sdk.calls.clear();
      final m = makeManager();
      try {
        m.selectDevice(_device);
        expect(await t.measure('picker_instant_then_hls', () => zap(m, _hls)),
            isTrue);
        expect(m.state, CastState.casting);
        expect(sdk.methods, [
          'isCastAvailable',
          'hasActiveSession',
          'showRoutePicker',
          'hasActiveSession',
          'loadMedia'
        ]);
      } finally {
        await m.disconnect();
        m.dispose();
      }
    }
    t.report();
  }, timeout: const Timeout(Duration(seconds: 55)));

  test(
      'Ordre inversé des événements. PLAYING délivré avant la réponse de loadMedia',
      () async {
    int pending = 0;
    for (int i = 0; i < _iterations; i++) {
      sdk.mode = 'early';
      sdk.gotEarly = Completer<void>();
      sdk.releaseEarly = Completer<void>();
      final m = makeManager();
      try {
        m.selectDevice(_device);
        bool done = false;
        final action = zap(m, _vod).whenComplete(() {
          done = true;
        });
        await sdk.gotEarly!.future.timeout(const Duration(seconds: 1));
        expect(done, isFalse);
        sdk.releaseEarly!.complete();
        await Future<void>.delayed(const Duration(milliseconds: 10));
        if (!done && m.state == CastState.connecting) pending++;

        expect(await action, isTrue);
        expect(m.state, CastState.casting);
      } finally {
        await m.disconnect();
        m.dispose();
      }
    }
    expect(pending, 0);
    print('NT111_EDGE ${jsonEncode({
          'case': 'playing_before_load_response',
          'count': _iterations,
          'pending_after_10ms': pending,
          'completed_no_repeat': _iterations
        })}');
  });

  test('PLAYING et LOAD_FAILED périmés pour la même URL', () async {
    for (int i = 0; i < 30; i++) {
      final m = makeManager();
      try {
        sdk.gotLoad = null;
        sdk.mode = 'normal';
        m.selectDevice(_device);
        expect(await zap(m, _vod), isTrue);
        final old = sdk.loadId!;
        sdk.mode = 'quiet';
        sdk.gotLoad = Completer<void>();
        final job = zap(m, _vod);
        await sdk.gotLoad!.future;
        expect(sdk.loadId, isNot(old));
        await Future<void>.delayed(Duration.zero);
        await sdk.post(
            'onMediaStateChanged', {'playerState': 'playing', 'loadId': old});
        await sdk.post('onSessionEvent',
            {'event': 'load_failed', 'loadId': old, 'errorCode': 2100});
        await Future<void>.delayed(Duration.zero);
        expect(m.state, CastState.connecting);
        await sdk.playing();
        expect(await job, isTrue);
        expect(m.state, CastState.casting);
      } finally {
        await m.disconnect();
        m.dispose();
      }
    }
    print('NT111_EDGE ${jsonEncode({
          'case': 'stale_playing_and_failure',
          'count': 30,
          'ignored': 30
        })}');
  });
  test('Notification de session 20 ms après le sélecteur', () async {
    final t = _Timings();
    for (var i = -_preheat; i < _iterations; i++) {
      t.warming = i < 0;
      sdk.mode = 'start';
      sdk.active = false;
      sdk.loadId = null;
      sdk.calls.clear();
      final m = makeManager();
      try {
        m.selectDevice(_device);
        expect(
            await t.measure('picker_event_20ms_then_hls', () => zap(m, _hls)),
            isTrue);
        expect(m.state, CastState.casting);
        expect(sdk.methods, [
          'isCastAvailable',
          'hasActiveSession',
          'showRoutePicker',
          'hasActiveSession',
          'hasActiveSession',
          'loadMedia'
        ]);
      } finally {
        await m.disconnect();
        m.dispose();
      }
    }
    t.report();
  });
}
