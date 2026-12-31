import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path_provider_platform_interface/path_provider_platform_interface.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/player/data/local_stream_relay.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/features/recordings/data/recording_repository.dart';

class _Paths extends PathProviderPlatform {
  _Paths(this.root);
  final Directory root;

  @override
  Future<String?> getExternalStoragePath() async => root.path;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final originalPaths = PathProviderPlatform.instance;
  final overrides = HttpOverrides.current;
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const gallery = MethodChannel('com.manzilionellm.tvking/gallery');
  final exports = <String>[];
  final repo = RecordingRepository.instance;
  final relay = LocalStreamRelay.instance;
  final ts = [0x47, ...List.filled(187, 29)];
  late Directory root;
  late HttpServer server;
  late NovaDvrCapture capture;

  setUpAll(() async {
    HttpOverrides.global = null;
    root = await Directory.systemTemp.createTemp('nova-dvr-');
    PathProviderPlatform.instance = _Paths(root);
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    PlaylistDatabase.debugFilePath = '${root.path}/recordings.db';
    await repo.initialize();
    messenger.setMockMethodCallHandler(gallery, (call) async {
      exports.add(call.arguments['srcPath'] as String);
      return true;
    });
  });

  tearDownAll(() async {
    messenger.setMockMethodCallHandler(gallery, null);
    HttpOverrides.global = overrides;
    PathProviderPlatform.instance = originalPaths;
    await PlaylistDatabase.instance.closeForTesting();
    PlaylistDatabase.debugFilePath = null;
    await root.delete(recursive: true);
  });

  setUp(() async {
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    capture = NovaDvrCapture();
    exports.clear();
  });

  tearDown(() async {
    await capture.stop();
    await server.close(force: true);
    for (final row in repo.current) {
      await repo.delete(row);
    }
  });

  Channel live([String path = 'live']) => Channel(
        id: 'mire',
        name: 'Mire',
        category: 'Tests',
        isLive: true,
        streamUrl: 'http://127.0.0.1:${server.port}/$path?token=prive',
        logoUrl: 'http://127.0.0.1:${server.port}/logo?token=prive',
      );

  void direct(List<int> bytes) {
    server.listen((request) {
      request.response.bufferOutput = false;
      request.response.add(bytes);
    });
  }

  test('TS hors lecteur, un seul arrêt et aucune URL en base', () async {
    direct(ts);
    final source = live();
    expect(await capture.start(source, 'Journal'), isTrue);
    final path = capture.filePath!;
    expect(relay.isRecordingFile(path), isTrue);
    expect(repo.current.single.endedAt, isNull);
    expect(exports, isEmpty);
    await Future.wait([capture.stop(), capture.stop()]);
    expect(await capture.done, isTrue);
    expect(relay.isRecordingFile(path), isFalse);
    expect(await File(path).readAsBytes(), ts);
    final row = repo.current.single;
    expect(row.channelName, source.cleanName);
    expect(row.programTitle, 'Journal');
    expect(row.channelId, source.id);
    expect(row.fileSizeBytes, ts.length);
    expect(row.endedAt, isNotNull);
    expect(row.streamUrl, isNull);
    expect(row.channelLogoUrl, isNull);
    expect(row.toMap().toString(), isNot(contains('prive')));
    expect(exports, RecordingRepository.publishesToGallery ? [path] : isEmpty);
  });

  test('le dernier segment HLS clôture la capture sans arrêt manuel', () async {
    final source = live('programme.m3u8');
    server.listen((request) async {
      if (request.uri.path == '/programme.m3u8') {
        request.response.write(
          '#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
          '#EXTINF:0.1,\npart.ts\n#EXT-X-ENDLIST\n',
        );
      } else {
        request.response.add(ts);
      }
      await request.response.close();
    });
    expect(await capture.start(source, 'Journal'), isTrue);
    expect(await capture.done.timeout(const Duration(seconds: 4)), isTrue);
    expect(await File(capture.filePath!).readAsBytes(), ts);
    expect(repo.current.single.endedAt, isNotNull);
  });

  test(
    'arrêt pendant l’attente des en-têtes HTTP sans fiche fantôme',
    () async {
      final waiting = Completer<void>();
      server.listen((_) => waiting.complete());
      final source = live();
      final opening = capture.start(source, 'Journal');
      await waiting.future.timeout(const Duration(seconds: 4));
      await capture.stop().timeout(const Duration(seconds: 2));
      expect(await opening, isFalse);
      expect(await capture.done, isFalse);
      expect(relay.isRecording(source.streamUrl), isFalse);
      expect(repo.current, isEmpty);
      expect(await (await repo.getRecordingsDir()).list().isEmpty, isTrue);
      expect(exports, isEmpty);
    },
  );

  test('deux ouvertures concurrentes ne partagent jamais le fichier', () async {
    direct(ts);
    final source = live();
    final other = NovaDvrCapture();
    addTearDown(other.stop);
    final results = await Future.wait([
      capture.start(source, 'A'),
      other.start(source, 'B'),
    ]);
    expect(results, unorderedEquals([true, false]));
    final winner = results.first ? capture : other;
    final loser = results.first ? other : capture;
    await loser.stop();
    expect(await loser.done, isFalse);
    expect(relay.isRecordingFile(winner.filePath!), isTrue);
    await winner.stop();
    expect(await winner.done, isTrue);
    expect(repo.current.single.filePath, winner.filePath);
  });

  for (final invalid in ['chiffré', 'vide', 'HTML', 'brouillé']) {
    test(
      'refus du flux $invalid et suppression du fichier temporaire',
      () async {
        server.listen((request) async {
          if (invalid == 'HTML') {
            request.response.write('<html>${'erreur' * 40}</html>');
          } else if (invalid == 'brouillé') {
            request.response.add([...ts]..[3] = 0x80);
          } else {
            request.response.write('#EXTM3U\n#EXT-X-TARGETDURATION:1\n');
            if (invalid == 'chiffré') {
              request.response.write(
                '#EXT-X-KEY:METHOD=AES-128,URI="interdit"\n'
                '#EXTINF:0.1,\npart.ts\n',
              );
            }
            request.response.write('#EXT-X-ENDLIST\n');
          }
          await request.response.close();
        });
        final hls = invalid == 'chiffré' || invalid == 'vide';
        final source = live(hls ? 'liste.m3u8' : 'live');
        expect(await capture.start(source, 'Test'), isFalse);
        expect(await capture.done, isFalse);
        expect(repo.current, isEmpty);
        expect(exports, isEmpty);
        expect(relay.isRecording(source.streamUrl), isFalse);
        expect(await (await repo.getRecordingsDir()).list().isEmpty, isTrue);
      },
    );
  }

  test('aucune publication si les octets annoncés ont disparu', () async {
    direct(ts);
    expect(await capture.start(live(), 'Journal'), isTrue);
    await File(capture.filePath!).writeAsBytes([]);
    await capture.stop();
    expect(await capture.done, isFalse);
    expect(repo.current.single.endedAt, isNotNull);
    expect(repo.current.single.autoStopReason, 'diskError');
    expect(exports, isEmpty);
  });

  test('après arrêt OS, DVR privé et REC manuel selon édition', () async {
    final dir = await repo.getRecordingsDir();
    final dvr = '${dir.path}/DVR-${DateTime.now().microsecondsSinceEpoch}.ts';
    final manual = await repo.createFilePath(channelName: 'DVR-Culture');
    for (final path in [dvr, manual]) {
      await File(path).writeAsBytes(ts);
      await repo.startRecording(
        channelId: 'mire',
        channelName: 'Mire',
        filePath: path,
      );
    }

    expect(await repo.recoverOrphans(), hasLength(2));
    expect(await repo.recoverOrphans(), isEmpty);
    final row = repo.current.singleWhere((r) => r.filePath == dvr);
    expect(row.endedAt, isNotNull);
    expect(row.autoStopReason, 'interruptedByOsKill');
    expect(row.deviceCopyStatus, isNull);
    expect(await File(dvr).readAsBytes(), ts);
    if (kNovaDvrLab) {
      final other = repo.current.singleWhere((r) => r.filePath == manual);
      expect(other.autoStopReason, 'interruptedByOsKill');
      expect(other.deviceCopyStatus, isNull);
      expect(await File(manual).readAsBytes(), ts);
      expect(exports, isEmpty);
    } else if (RecordingRepository.publishesToGallery) {
      final other = repo.current.singleWhere((r) => r.filePath == manual);
      if (other.deviceCopyPending) {
        await repo.stream
            .firstWhere(
              (rows) => rows.any((r) => r.id == other.id && r.deviceCopySaved),
            )
            .timeout(const Duration(seconds: 4));
      }
      expect(exports, [manual]);
    } else {
      expect(exports, isEmpty);
    }
  });

  test(
    'un segment invalide après le démarrage empêche la publication',
    () async {
      final release = Completer<void>();
      addTearDown(() {
        if (!release.isCompleted) release.complete();
      });
      server.listen((request) async {
        if (request.uri.path == '/programme.m3u8') {
          request.response.write(
            '#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
            '#EXTINF:0.1,\npart.ts\n#EXTINF:0.1,\nerror.ts\n#EXT-X-ENDLIST\n',
          );
        } else if (request.uri.path == '/part.ts') {
          request.response.add(ts);
        } else {
          await release.future;
          request.response.write('<html>erreur</html>');
        }
        await request.response.close();
      });
      expect(await capture.start(live('programme.m3u8'), 'Journal'), isTrue);
      release.complete();
      expect(await capture.done.timeout(const Duration(seconds: 4)), isFalse);
      expect(repo.current.single.endedAt, isNotNull);
      expect(repo.current.single.autoStopReason, 'unsupported');
      expect(exports, isEmpty);
    },
  );
}
