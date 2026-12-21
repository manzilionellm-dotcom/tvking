import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/player/data/local_stream_relay.dart';

void main() {
  final relay = LocalStreamRelay.instance;
  late HttpServer server;
  late Directory root;
  late File output;
  late String url;
  final hits = <String, int>{};

  List<int> packet(int value) => [0x47, ...List.filled(187, value)];

  setUp(() async {
    hits.clear();
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    root = await Directory.systemTemp.createTemp('dvr-reprise-');
    output = File('${root.path}/capture.ts');
    url = 'http://127.0.0.1:${server.port}/direct';
  });

  tearDown(() async {
    await relay.stopRecording(url);
    await server.close(force: true);
    await root.delete(recursive: true);
  });

  Future<bool> start([String? path]) => relay.startRecording(
        realUrl: url,
        filePath: path ?? output.path,
        dvr: true,
      );

  void serve(FutureOr<void> Function(HttpResponse, String, int) handler) {
    server.listen((request) async {
      final path = request.uri.path;
      final n = hits.update(path, (count) => count + 1, ifAbsent: () => 1);
      final resp = request.response;
      resp.bufferOutput = false;
      await handler(resp, path, n);
    });
  }

  Future<void> waitForBytes(int bytes) async {
    final clock = Stopwatch()..start();
    while (relay.recordedBytes(url) < bytes) {
      expect(clock.elapsed.inSeconds, lessThan(6));
      await Future<void>.delayed(const Duration(milliseconds: 15));
    }
  }

  test(
      'TS interrompu au milieu d’un paquet, 503 puis reprise dans le même fichier',
      () async {
    serve((resp, _, n) async {
      if (n == 1) {
        final first = packet(1);
        resp.add(first.sublist(0, 7));
        await resp.flush();
        resp.add([...first.sublist(7), ...packet(2).take(112)]);
        await resp.close();
      } else if (n == 2) {
        resp.statusCode = 503;
        await resp.close();
      } else {
        resp.add(packet(3));
      }
    });
    expect(await start(), isTrue);
    expect(await relay.firstRecordedData(url), isTrue);
    final closed = relay.recordingResult(url);
    await waitForBytes(376);
    expect(await relay.stopRecording(url), 376);
    expect(await closed, RelayRecordingResult.stopped);
    expect(hits, {'/direct': 3});
    expect(await output.readAsBytes(), [...packet(1), ...packet(3)]);
  });

  test(
    'HLS opaque, un 503 sur le deuxième segment ne rejoue jamais le premier',
    () async {
      serve((resp, path, n) async {
        if (path == '/direct') {
          resp.write(
            '#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:85\n'
            '#EXTINF:0.05,\na.ts\n#EXTINF:0.05,\nb.ts\n#EXT-X-ENDLIST\n',
          );
        } else if (path == '/b.ts' && n == 1) {
          resp.statusCode = 503;
        } else {
          resp.add(packet(path == '/a.ts' ? 1 : 2));
        }
        await resp.close();
      });
      expect(await start(), isTrue);
      final result =
          await relay.recordingResult(url).timeout(const Duration(seconds: 5));
      expect(result, RelayRecordingResult.completed);
      expect(hits, {'/direct': 2, '/a.ts': 1, '/b.ts': 2});
      expect(await output.readAsBytes(), [...packet(1), ...packet(2)]);
    },
  );

  for (final denial in [
    '403',
    'clé du master',
    '401 du segment',
    'TS brouillé',
  ]) {
    test('Aucune relance pour $denial', () async {
      serve((resp, path, _) async {
        if (denial == '403') {
          resp.statusCode = 403;
        } else if (denial == 'TS brouillé') {
          resp.add(packet(1)..[3] = 0x80);
        } else if (denial == 'clé du master') {
          resp.write(
            '#EXTM3U\n#EXT-X-SESSION-KEY:METHOD=AES-128,URI="interdit"\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=1024\nlive.m3u8\n',
          );
        } else if (path == '/direct') {
          resp.write('#EXTM3U\n#EXTINF:0.2,\na.ts\n#EXT-X-ENDLIST\n');
        } else {
          resp.statusCode = 401;
        }
        await resp.close();
      });
      expect(await start(), isTrue);
      final done = relay.recordingResult(url);
      expect(await relay.firstRecordedData(url), isFalse);
      expect(
        await done.timeout(const Duration(seconds: 3)),
        RelayRecordingResult.unsupported,
      );
      expect(hits, {'/direct': 1, if (denial == '401 du segment') '/a.ts': 1});
      expect(await output.length(), 0);
      expect(relay.isRecording(url), isFalse);
    });
  }

  test('Un paquet brouillé à la reprise n’est ni écrit ni relancé', () async {
    serve((resp, _, n) async {
      resp.add(n == 1 ? packet(1) : (packet(2)..[3] = 0x40));
      await resp.close();
    });
    expect(await start(), isTrue);
    expect(await relay.recordingResult(url), RelayRecordingResult.unsupported);
    expect(hits, {'/direct': 2});
    expect(await output.readAsBytes(), packet(1));
  });

  test(
    'Une source instable qui envoie un paquet à chaque tentative est bornée',
    () async {
      serve((resp, _, n) async {
        resp.add(packet(n));
        await resp.close();
      });
      expect(await start(), isTrue);
      final done = relay.recordingResult(url);
      expect(
        await done.timeout(const Duration(seconds: 7)),
        RelayRecordingResult.sourceUnavailable,
      );
      expect(hits, {'/direct': 4});
      expect(await output.readAsBytes(), [
        for (int i = 1; i <= 4; i++) ...packet(i),
      ]);
    },
  );

  test(
    'Arrêt pendant le délai de reprise et nouvelle session indépendante',
    () async {
      serve((resp, _, n) async {
        resp.add(packet(n));
        if (n == 1) await resp.close();
      });
      expect(await start(), isTrue);
      await waitForBytes(188);
      await Future<void>.delayed(const Duration(milliseconds: 100));
      expect(await relay.stopRecording(url), 188);
      final second = File('${root.path}/suite.ts');
      expect(await start(second.path), isTrue);
      await waitForBytes(188);
      await Future<void>.delayed(const Duration(milliseconds: 600));
      expect(await relay.stopRecording(url), 188);
      expect(await output.readAsBytes(), packet(1));
      expect(await second.readAsBytes(), packet(2));
      expect(hits, {'/direct': 2});
    },
  );

  test(
    'Une URL partagée, un seul écrivain, même pendant l’ouverture',
    () async {
      serve((resp, _, n) => resp.add(packet(n)));
      final other = File('${root.path}/autre.ts');
      final results = await Future.wait([start(), start(other.path)]);
      expect(results, [true, false]);
      await waitForBytes(188);
      expect(await start(other.path), isFalse);
      expect(
        await relay.startRecording(realUrl: url, filePath: other.path),
        isFalse,
      );
      expect(await relay.stopRecording(url), 188);
      expect(await other.exists(), isFalse);
      expect(hits, {'/direct': 1});
    },
  );

  test('Un catalogue devenu chiffré pendant la coupure reste refusé', () async {
    serve((resp, path, n) async {
      if (path == '/direct') {
        resp.write(
          '#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:42\n'
          '${n > 1 ? '#EXT-X-KEY:METHOD=AES-128,URI="interdit"\n' : ''}'
          '#EXTINF:0.1,\na.ts\n#EXTINF:0.1,\nb.ts\n#EXT-X-ENDLIST\n',
        );
      } else if (path == '/b.ts') {
        resp.statusCode = 503;
      } else {
        resp.add(packet(1));
      }
      await resp.close();
    });
    expect(await start(), isTrue);
    expect(await relay.recordingResult(url), RelayRecordingResult.unsupported);
    expect(hits, {'/direct': 2, '/a.ts': 1, '/b.ts': 1});
    expect(await output.readAsBytes(), packet(1));
  });

  test(
    'Deux URL distinctes ne partagent ni le fichier ni les reconnexions',
    () async {
      serve((resp, path, n) async {
        resp.add(packet(path == '/direct' ? n : 10));
        if (path == '/direct' && n == 1) await resp.close();
      });
      final url2 = url.replaceFirst('/direct', '/second');
      final second = File('${root.path}/seconde.ts');
      addTearDown(() async {
        await relay.stopRecording(url2);
      });
      expect(await start(), isTrue);
      expect(
        await relay.startRecording(
          realUrl: url2,
          filePath: second.path,
          dvr: true,
        ),
        isTrue,
      );
      expect(await relay.firstRecordedData(url2), isTrue);
      await waitForBytes(376);
      expect(await relay.stopRecording(url), 376);
      expect(relay.isRecording(url2), isTrue);
      expect(await relay.stopRecording(url2), 188);
      expect(hits, {'/direct': 2, '/second': 1});
      expect(await output.readAsBytes(), [...packet(1), ...packet(2)]);
      expect(await second.readAsBytes(), packet(10));
    },
  );

  test('Un en-tête jamais reçu est abandonné puis retenté', () async {
    serve((resp, _, n) {
      if (n > 1) resp.add(packet(2));
    });
    expect(await start(), isTrue);
    expect(
      await relay.firstRecordedData(url).timeout(const Duration(seconds: 12)),
      isTrue,
    );
    expect(await relay.stopRecording(url), 188);
    expect(hits, {'/direct': 2});
    expect(await output.readAsBytes(), packet(2));
  });

  test(
    'Le silence après les premiers octets déclenche une nouvelle connexion',
    () async {
      serve((resp, _, n) => resp.add(packet(n)));
      expect(await start(), isTrue);
      expect(await relay.firstRecordedData(url), isTrue);
      final clock = Stopwatch()..start();
      while (relay.recordedBytes(url) < 376) {
        expect(clock.elapsed.inSeconds, lessThan(13));
        await Future<void>.delayed(const Duration(milliseconds: 50));
      }
      expect(await relay.stopRecording(url), 376);
      expect(await output.readAsBytes(), [...packet(1), ...packet(2)]);
      expect(hits, {'/direct': 2});
    },
  );
}
