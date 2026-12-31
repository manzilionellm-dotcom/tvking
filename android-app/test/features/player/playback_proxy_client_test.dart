import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/player/data/local_stream_relay.dart';
import 'package:tv_king/features/player/data/playback_network_settings.dart';
import 'package:tv_king/features/player/data/playback_proxy_client.dart';

// Ce banc utilise uniquement des serveurs de test liés à la boucle locale.
// Garder le vrai HttpClient, au lieu du client factice HTTP 400 des widgets.
class _PlaybackNetworkBinding extends AutomatedTestWidgetsFlutterBinding {
  @override
  bool get overrideHttpClient => false;
}

void main() {
  _PlaybackNetworkBinding();
  const channel = MethodChannel('zuno/playback_network');
  final settings = PlaybackNetworkSettings.instance;

  setUp(() {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (_) async => null);
  });
  tearDown(() async {
    await settings.reset();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    debugDefaultTargetPlatformOverride = null;
  });

  Map<String, Object?> route(int port, {bool auth = false}) => {
    'host': '127.0.0.1',
    'port': port,
    'username': auth ? 'fixture-user' : '',
    'password': auth ? 'fixture-password' : '',
  };

  test(
    'désactivé : la connexion et les en-têtes existants sont conservés',
    () async {
      final origin = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final received = Completer<HttpHeaders>();
      origin.listen((request) async {
        received.complete(request.headers);
        request.response.write('direct');
        await request.response.close();
      });
      final client = HttpClient()..userAgent = 'fixture-agent';
      try {
        configurePlaybackProxy(client, null);
        final request = await client.getUrl(
          Uri.parse('http://127.0.0.1:${origin.port}/stream'),
        );
        final response = await request.close();
        expect(await utf8.decoder.bind(response).join(), 'direct');
        expect((await received.future).value('user-agent'), 'fixture-agent');
        expect((await received.future).value('proxy-authorization'), isNull);
      } finally {
        client.close(force: true);
        await origin.close(force: true);
      }
    },
  );

  test(
    'redirection CDN : une même route conserve les requêtes Range',
    () async {
      final proxy = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final requests = <String>[];
      final ranges = <String?>[];
      proxy.listen((request) async {
        requests.add(request.uri.toString());
        ranges.add(request.headers.value(HttpHeaders.rangeHeader));
        if (request.uri.host == 'source.example.invalid') {
          await request.response.redirect(
            Uri.parse('http://cdn.example.invalid/media.ts'),
          );
        } else {
          request.response.statusCode = HttpStatus.partialContent;
          request.response.headers.set('content-range', 'bytes 2-5/6');
          request.response.write('cdef');
          await request.response.close();
        }
      });
      final client = HttpClient();
      try {
        configurePlaybackProxy(client, route(proxy.port));
        final request = await client.getUrl(
          Uri.parse('http://source.example.invalid/start'),
        );
        request.headers.set(HttpHeaders.rangeHeader, 'bytes=2-5');
        final response = await request.close();
        expect(await utf8.decoder.bind(response).join(), 'cdef');
        expect(response.statusCode, HttpStatus.partialContent);
        expect(requests, [
          'http://source.example.invalid/start',
          'http://cdn.example.invalid/media.ts',
        ]);
        expect(ranges, ['bytes=2-5', 'bytes=2-5']);
      } finally {
        client.close(force: true);
        await proxy.close(force: true);
      }
    },
  );

  test(
    'le secret répond au challenge du proxy, jamais à un 401 de source',
    () async {
      final proxy = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final seen = <Map<String, String?>>[];
      proxy.listen((request) async {
        seen.add({
          'proxy': request.headers.value('proxy-authorization'),
          'origin': request.headers.value('authorization'),
        });
        if (seen.length == 1) {
          request.response.statusCode = HttpStatus.proxyAuthenticationRequired;
          request.response.headers.set(
            'proxy-authenticate',
            'Basic realm="relay"',
          );
        } else {
          request.response.statusCode = HttpStatus.unauthorized;
          request.response.headers.set(
            'www-authenticate',
            'Basic realm="source"',
          );
        }
        await request.response.close();
      });
      final client = HttpClient();
      try {
        configurePlaybackProxy(client, route(proxy.port, auth: true));
        final response = await (await client.getUrl(
          Uri.parse('http://source.example.invalid/stream'),
        )).close();
        await response.drain<void>();
        expect(response.statusCode, HttpStatus.unauthorized);
        expect(seen, hasLength(2));
        expect(seen.first['proxy'], isNull);
        expect(
          seen.last['proxy'],
          'Basic ${base64Encode(utf8.encode('fixture-user:fixture-password'))}',
        );
        expect(seen.every((headers) => headers['origin'] == null), isTrue);
      } finally {
        client.close(force: true);
        await proxy.close(force: true);
      }
    },
  );

  test(
    'une configuration illisible bloque le client au lieu de sortir en direct',
    () {
      final client = HttpClient();
      try {
        expect(
          () => configurePlaybackProxy(client, {'invalid': true}),
          throwsA(isA<HttpException>()),
        );
      } finally {
        client.close(force: true);
      }
    },
  );

  test('REC distingue les réponses vides via le proxy, un arrêt manuel et un fichier inaccessible', () async {
    final proxy = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final dir = await Directory.systemTemp.createTemp('zuno-relais-rec-');
    final relay = LocalStreamRelay.instance;
    const source = 'http://source.example.invalid';
    var emptyRequests = 0;
    final liveReady = Completer<void>();
    proxy.listen((request) async {
      if (request.uri.path == '/live.ts') {
        request.response.bufferOutput = false;
        request.response.add([0x47]);
        await request.response.flush();
        liveReady.complete();
      } else {
        emptyRequests++;
        await request.response.close();
      }
    });
    try {
      await settings.save(PlaybackNetworkConfig(enabled: true, host: '127.0.0.1', port: proxy.port));
      expect(await relay.startRecording(realUrl: '$source/disk.ts', filePath: dir.path), isFalse);
      expect(await relay.recordingResult('$source/disk.ts'), RelayRecordingResult.stopped);
      expect(emptyRequests, 0);
      expect(await relay.startRecording(realUrl: '$source/live.ts', filePath: '${dir.path}/live.ts'), isTrue);
      final manualStop = relay.recordingResult('$source/live.ts');
      await liveReady.future.timeout(const Duration(seconds: 5));
      await relay.stopRecording('$source/live.ts');
      expect(await manualStop, RelayRecordingResult.stopped);
      expect(await relay.startRecording(realUrl: '$source/empty.ts', filePath: '${dir.path}/empty.ts'), isTrue);
      final failed = relay.recordingResult('$source/empty.ts');
      // La session conserve la route choisie au départ malgré ce changement.
      await settings.reset();
      expect(await failed.timeout(const Duration(seconds: 15)), RelayRecordingResult.proxyStreamUnavailable);
      expect(emptyRequests, 3);
    } finally {
      await relay.stopRecording('$source/live.ts');
      await relay.stopRecording('$source/empty.ts');
      await proxy.close(force: true);
      await dir.delete(recursive: true);
    }
  });

  test('le relais REC reste local et ses segments HLS passent tous par le proxy', () async {
    final proxy = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final directory = await Directory.systemTemp.createTemp(
      'zuno-relay-proxy-',
    );
    final recorded = File('${directory.path}/capture.ts');
    final requests = <String>[];
    final manifestReady = Completer<void>();
    final segment = [0x47, ...List<int>.filled(187, 42)];
    proxy.listen((request) async {
      requests.add(request.uri.toString());
      if (request.uri.host == 'source.example.invalid') {
        await manifestReady.future;
        request.response.write(
          '#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
          '#EXTINF:0.1,\nhttp://cdn.example.invalid/part.ts\n#EXT-X-ENDLIST\n',
        );
      } else {
        request.response.add(segment);
      }
      await request.response.close();
    });
    final client = HttpClient();
    final relay = LocalStreamRelay.instance;
    const upstream = 'http://source.example.invalid/proxy-recording.m3u8';
    try {
      await settings.save(
        PlaybackNetworkConfig(
          enabled: true,
          host: '127.0.0.1',
          port: proxy.port,
          sourceHosts: ['source.example.invalid'],
        ),
      );
      final local = await relay.playUrlFor(upstream);
      expect(settings.proxyForUrl(local), isNull);
      expect(
        await relay.startRecording(realUrl: upstream, filePath: recorded.path),
        isTrue,
      );
      final done = relay.recordingFinished(upstream);
      final response = (await client.getUrl(Uri.parse(local))).close();
      // Le réglage changé après l'ouverture ne redirige pas les segments
      // ou la reconnexion de cette session déjà en cours.
      await settings.reset();
      manifestReady.complete();
      final playback = await (await response)
          .fold(<int>[], (List<int> all, List<int> part) => all..addAll(part))
          .timeout(const Duration(seconds: 8));
      expect(await done.timeout(const Duration(seconds: 8)), isTrue);
      expect(playback, segment);
      expect(await recorded.readAsBytes(), segment);
      expect(requests, [upstream, 'http://cdn.example.invalid/part.ts']);
    } finally {
      if (!manifestReady.isCompleted) manifestReady.complete();
      client.close(force: true);
      await relay.stopRecording(upstream);
      await proxy.close(force: true);
      await directory.delete(recursive: true);
    }
  });
}
