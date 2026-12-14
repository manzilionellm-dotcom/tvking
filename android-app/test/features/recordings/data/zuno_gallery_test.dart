import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/recordings/data/recording_repository.dart';
import 'package:tv_king/features/recordings/domain/recording.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('REC clôturé, reprise après refus, sans double export ni fichier partiel', () async {
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfiNoIsolate;
    final dir = await Directory.systemTemp.createTemp('zuno-gallery-');
    final database = PlaylistDatabase.instance;
    final repo = RecordingRepository.instance;
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    const channel = MethodChannel('com.manzilionellm.tvking/gallery');
    final calls = <MethodCall>[];
    final permission = Completer<void>();
    final previousBrand = AppPlatform.isZuno;
    final previousPlatform = debugDefaultTargetPlatformOverride;
    AppPlatform.isZuno = true;
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    PlaylistDatabase.debugFilePath = '${dir.path}/test.db';
    addTearDown(() async {
      messenger.setMockMethodCallHandler(channel, null);
      AppPlatform.isZuno = previousBrand;
      debugDefaultTargetPlatformOverride = previousPlatform;
      await database.closeForTesting();
      PlaylistDatabase.debugFilePath = null;
      await dir.delete(recursive: true);
    });
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      if (calls.length == 1) {
        await permission.future;
        throw PlatformException(code: 'PERMISSION_DENIED');
      }
      return true;
    });
    Future<Recording> capture(String name) async {
      final file = File('${dir.path}/$name.ts');
      await file.writeAsBytes([1, 2, 3]);
      return repo.startRecording(channelId: name, channelName: name, filePath: file.path);
    }

    final first = await capture('A');
    expect(await repo.finishRecording(first, expectedBytes: 3), isTrue);
    expect(repo.current.single.deviceCopyPending, isTrue);
    // Un deuxième événement de clôture peut venir de la sortie du lecteur.
    await repo.finishRecording(first, expectedBytes: 3);
    final failed = repo.stream
        .firstWhere((items) => items.single.deviceCopyFailed)
        .timeout(const Duration(seconds: 5));
    permission.complete();
    final retry = (await failed).single;
    expect(retry.deviceCopyStatus, 'PERMISSION_DENIED');
    expect(await File(retry.filePath).length(), 3);
    await repo.retryDeviceCopy(retry);
    expect(repo.current.single.deviceCopySaved, isTrue);
    expect(calls.map((c) => c.method), ['publishRecording', 'publishRecording']);
    expect(calls.first.arguments['recordingKey'], calls.last.arguments['recordingKey']);

    final incomplete = await capture('B');
    expect(await repo.finishRecording(incomplete, expectedBytes: 4), isFalse);
    expect(repo.current.firstWhere((r) => r.id == incomplete.id).deviceCopyStatus, isNull);
    final abandoned = await capture('C');
    await repo.finishRecording(abandoned, publish: false);
    expect(calls.length, 2);
  });
}
