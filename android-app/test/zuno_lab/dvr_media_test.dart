// Ce test utilise une mire locale, une vraie base SQLite et le programmateur
// de l’application. La copie finale dans MediaStore est simulée sur Linux.
import 'dart:async';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path_provider_platform_interface/path_provider_platform_interface.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';
import 'package:tv_king/features/recordings/data/recording_repository.dart';

class _LocalPaths extends PathProviderPlatform {
  _LocalPaths(this.dir);
  final Directory dir;
  @override
  Future<String?> getExternalStoragePath() async => dir.path;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final temp = Platform.environment['ZUNO_TEST_MEDIA'];
  test('Un créneau restauré démarre seul, termine puis demande un seul export',
      () async {
    final ts = await File('${temp!}/source.ts').readAsBytes();
    final overrides = HttpOverrides.current;
    HttpOverrides.global = null;
    final original = PathProviderPlatform.instance;
    final dir = await Directory.systemTemp.createTemp('zuno-lecture-');
    PathProviderPlatform.instance = _LocalPaths(dir);
    SharedPreferences.setMockInitialValues({});
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    PlaylistDatabase.debugFilePath = '${dir.path}/local.db';
    final repo = RecordingRepository.instance;
    await repo.initialize();
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final channel = Channel(
        id: 'essai',
        name: 'Mire locale',
        category: 'Tests',
        streamUrl: 'http://127.0.0.1:${server.port}/live.ts',
        isLive: true,
        playlistId: 1);
    NovaDvr create() => NovaDvr.testing(
        now: DateTime.now,
        channels: () => [channel],
        factory: NovaDvrCapture.new);
    var dvr = create();
    const gallery = MethodChannel('com.manzilionellm.tvking/gallery');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final calls = <MethodCall>[];
    final exported = Completer<void>();
    messenger.setMockMethodCallHandler(gallery, (call) async {
      calls.add(call);
      if (!exported.isCompleted) exported.complete();
      return true;
    });
    addTearDown(() async {
      dvr.dispose();
      await server.close(force: true);
      messenger.setMockMethodCallHandler(gallery, null);
      HttpOverrides.global = overrides;
      PathProviderPlatform.instance = original;
      await PlaylistDatabase.instance.closeForTesting();
      PlaylistDatabase.debugFilePath = null;
      await dir.delete(recursive: true);
    });
    final starts = <int>[];
    server.listen((request) {
      starts.add(DateTime.now().millisecondsSinceEpoch);
      request.response.bufferOutput = false;
      request.response.add(ts);
      // Garder le direct ouvert pour que le minuteur arrête la capture.
    });
    await dvr.initialize();
    final start = DateTime.now().millisecondsSinceEpoch + 900;
    final p = EpgProgram(
        channelId: channel.id,
        startTime: start,
        stopTime: start + 5000,
        title: 'Mire');
    expect(await dvr.schedule(channel, p), DvrResult.saved);
    expect(await dvr.schedule(channel, p), DvrResult.conflict);
    expect(starts, isEmpty);
    dvr.dispose();
    dvr = create();
    await dvr.initialize();
    expect(dvr.plans.single.status, DvrStatus.scheduled);
    await exported.future.timeout(const Duration(seconds: 15));
    for (var i = 0;
        i < 100 &&
            (repo.exportUntil.value != null ||
                dvr.capturing ||
                dvr.plans.isNotEmpty);
        i++) {
      await Future<void>.delayed(const Duration(milliseconds: 25));
    }
    expect(starts.single, greaterThanOrEqualTo(start));
    expect(dvr.plans, isEmpty);
    final row = repo.current.single;
    expect(row.endedAt, isNotNull);
    expect(row.deviceCopySaved, isTrue);
    expect(calls.single.method, 'publishRecording');
    expect(calls.single.arguments['srcPath'], row.filePath);
    expect(await File(row.filePath).length(), ts.length);
    await File(row.filePath).copy('$temp/capture.ts');
  }, skip: temp == null ? 'Utiliser le script media.sh avec FFmpeg' : null);
}
