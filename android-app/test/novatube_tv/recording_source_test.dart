import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/core/app/novatube_tv_edition.dart';
import 'package:tv_king/features/player/data/local_stream_relay.dart';

void main() {
  test(
    'REC détecte le HLS opaque et attend les octets média du flux autorisé',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final folder = await Directory.systemTemp.createTemp('nova-source-');
      final authorized = <String>[];
      final segmentRequested = Completer<void>();
      final releaseSegment = Completer<void>();
      final ts = [0x47, ...List.filled(187, 29)];
      final relay = LocalStreamRelay.instance;
      final url = 'http://127.0.0.1:${server.port}/live/123';
      final capture = File('${folder.path}/capture.ts');
      addTearDown(() async {
        if (!releaseSegment.isCompleted) releaseSegment.complete();
        await relay.stopRecording(url);
        await server.close(force: true);
        await folder.delete(recursive: true);
      });
      server.listen((request) async {
        final response = request.response;
        if (request.headers.value(HttpHeaders.userAgentHeader) !=
            'VLC/3.0.20 LibVLC/3.0.20') {
          response.statusCode = HttpStatus.forbidden;
        } else {
          authorized.add(request.uri.path);
          if (request.uri.path == '/live/123') {
            response.headers.contentType = ContentType.text;
            response.add([0xef, 0xbb, 0xbf, 35, 69]);
            await response.flush();
            response.write(
              'XTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:0.1,\npart\n#EXT-X-ENDLIST\n',
            );
          } else if (request.uri.path == '/live/part') {
            segmentRequested.complete();
            await releaseSegment.future;
            response.add(ts);
          } else {
            response.statusCode = HttpStatus.notFound;
          }
        }
        await response.close();
      });
      expect(
        await relay.startRecording(realUrl: url, filePath: capture.path),
        isTrue,
      );
      final closed = relay.recordingResult(url);
      bool began = false;
      final ready = relay.firstRecordedData(url).then((value) => began = value);
      await segmentRequested.future.timeout(const Duration(seconds: 5));
      expect(began, isFalse);
      releaseSegment.complete();
      expect(await ready.timeout(const Duration(seconds: 5)), isTrue);
      expect(
        await closed.timeout(const Duration(seconds: 5)),
        RelayRecordingResult.completed,
      );
      expect(await capture.readAsBytes(), ts);
      expect(authorized, ['/live/123', '/live/part']);
    },
    skip: !kNovatubeTv,
  );

  test('REC conserve le préfixe d’un flux TS annoncé comme binaire', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final folder = await Directory.systemTemp.createTemp('nova-ts-');
    final release = Completer<void>();
    final relay = LocalStreamRelay.instance;
    final url = 'http://127.0.0.1:${server.port}/live/direct';
    final capture = File('${folder.path}/capture.ts');
    final ts = [0x47, ...List.filled(187, 62)];
    addTearDown(() async {
      if (!release.isCompleted) release.complete();
      await relay.stopRecording(url);
      await server.close(force: true);
      await folder.delete(recursive: true);
    });
    server.listen((req) async {
      req.response.bufferOutput = false;
      req.response.headers.contentType = ContentType.binary;
      req.response.add(ts);
      await req.response.flush();
      await release.future;
      await req.response.close();
    });
    expect(
      await relay.startRecording(realUrl: url, filePath: capture.path),
      isTrue,
    );
    expect(
      await relay.firstRecordedData(url).timeout(const Duration(seconds: 5)),
      isTrue,
    );
    expect(await relay.stopRecording(url), ts.length);
    expect(await capture.readAsBytes(), ts);
  }, skip: !kNovatubeTv);
}
