// SQLite sur disque et vrai canal Flutter. Aucune galerie ni source externe.
import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_storage.dart';
import 'package:tv_king/features/recordings/data/recording_repository.dart';
import 'package:tv_king/features/recordings/domain/recording.dart';

class _Bridge extends NovaDvrRuntime {
  final calls = <(int?, int?, String)>[];
  int prompts = 0;
  int storagePrompts = 0;
  @override
  Future<void> storagePermission() async {
    storagePrompts++;
    await dialog?.future;
  }
  Completer<void>? dialog;

  @override
  Future<void> permissions() async {
    prompts++;
    await dialog?.future;
  }

  @override
  Future<({bool exact, bool foreground})> sync(
    int? nextMs,
    int? untilMs,
  ) async {
    calls.add((nextMs, untilMs, phase));
    return (exact: true, foreground: untilMs != null);
  }
}

class _Capture extends NovaDvrCapture {
  _Capture(this.repo, this.rec);
  final RecordingRepository repo;
  final Recording rec;
  final _end = Completer<bool>();
  @override
  Future<bool> start(Channel channel, String title) async => true;
  @override
  Future<bool> get done => _end.future;
  @override
  Future<void> stop() async {
    if (!_end.isCompleted) {
      _end.complete(await repo.finishRecording(rec, expectedBytes: 4));
    }
  }
}

Future<void> _idle(RecordingRepository repo) async {
  final idle = Completer<void>();
  void changed() {
    if (repo.exportUntil.value == null && !idle.isCompleted) idle.complete();
  }

  repo.exportUntil.addListener(changed);
  try {
    changed();
    await idle.future.timeout(const Duration(seconds: 5));
  } finally {
    repo.exportUntil.removeListener(changed);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const gallery = MethodChannel('com.manzilionellm.tvking/gallery');
  const storage = MethodChannel('test.nova/dvr_storage');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final calls = <MethodCall>[];
  late Future<bool> Function() reply;
  late Directory dir;
  late RecordingRepository repo;
  int counter = 0;

  Future<Recording> capture() async {
    counter++;
    final file =
        await File('${dir.path}${Platform.pathSeparator}DVR-$counter.ts').writeAsBytes([1, 2, 3, 4]);
    return repo.startRecording(
      channelId: 'fixture',
      channelName: 'Mire',
      filePath: file.path,
    );
  }

  group('DVR LAB, galerie sans activité', () {
    setUp(() async {
      SharedPreferences.setMockInitialValues({});
      sqfliteFfiInit();
      databaseFactory = databaseFactoryFfi;
      dir = await Directory.systemTemp.createTemp('nova-gallery-');
      PlaylistDatabase.debugFilePath = '${dir.path}/test.db';
      repo = RecordingRepository.testing();
      calls.clear();
      reply = () async => true;
      messenger.setMockMethodCallHandler(gallery, (call) async {
        calls.add(call);
        return reply();
      });
    });

    tearDown(() async {
      messenger.setMockMethodCallHandler(gallery, null);
      messenger.setMockMethodCallHandler(storage, null);
      await PlaylistDatabase.instance.closeForTesting();
      PlaylistDatabase.debugFilePath = null;
      await dir.delete(recursive: true);
    });

    test(
      'la copie différée ne démarre ni ne prolonge le service DVR',
      () async {
        final bridge = _Bridge();
        final rec = await capture();
        const channel = Channel(
          id: 'fixture',
          name: 'Mire',
          category: 'Test',
          streamUrl: 'https://test.invalid/live.ts',
          isLive: true,
        );
        var now = DateTime.now();
        final dvr = NovaDvr.testing(
          now: () => now,
          channels: () => [channel],
          factory: () => _Capture(repo, rec),
          runtime: bridge,
          recordings: repo,
        );
        final release = Completer<bool>();
        addTearDown(() async {
          if (!release.isCompleted) release.complete(false);
          await _idle(repo);
          dvr.dispose();
        });
        reply = () => release.future;
        final end = now.add(const Duration(minutes: 1));
        expect(await dvr.startNow(channel, 'Direct', end), DvrResult.saved);
        await Future<void>.delayed(Duration.zero);
        await dvr.tick();
        expect(
          bridge.calls.map((c) => c.$3),
          containsAllInOrder(['starting', 'recording']),
        );
        final next = end.add(const Duration(minutes: 2)).millisecondsSinceEpoch;
        final program = EpgProgram(
          channelId: channel.id,
          title: 'Après',
          startTime: next,
          stopTime: next + 60000,
        );
        expect(await dvr.schedule(channel, program), DvrResult.saved);
        expect(bridge.prompts, 2);
        now = end;
        final before = bridge.calls.length;
        await dvr.tick().timeout(const Duration(seconds: 3));
        await repo.resumeExports();
        expect(dvr.capturing, isFalse);
        expect(repo.current.single.deviceCopyPending, isTrue);
        expect(repo.exportUntil.value, greaterThan(next));
        expect(bridge.calls.last, (next, null, 'recording'));
        expect(bridge.calls.skip(before).every((c) => c.$2 == null), isTrue);
        expect(calls.single.arguments['expectedBytes'], 4);
        expect(await dvr.cancel(dvr.plans.single.id), isTrue);
        expect(bridge.calls.last, (null, null, 'recording'));
        release.complete(true);
        await _idle(repo);
        await dvr.tick();
        expect(bridge.calls.last.$2, isNull);
        expect(repo.current.single.deviceCopySaved, isTrue);
        expect(bridge.prompts, 2);
        expect(await File(rec.filePath).readAsBytes(), [1, 2, 3, 4]);
      },
    );

    test('annulation confirmée, original intact et aucune reprise automatique', () async {
      final rec = await capture();
      final started = Completer<void>();
      final finished = Completer<bool>();
      messenger.setMockMethodCallHandler(gallery, (call) async {
        calls.add(call);
        if (call.method == 'cancelPublication') {
          expect(call.arguments['recordingKey'], calls.first.arguments['recordingKey']);
          finished.completeError(PlatformException(code: 'CANCELLED'));
          return true;
        }
        if (call.arguments['retryCancelled'] == true) return true;
        started.complete();
        return finished.future;
      });
      await repo.finishRecording(rec, expectedBytes: 4);
      await started.future;
      expect(await repo.cancelDeviceCopy(repo.current.single), isTrue);
      await _idle(repo);
      expect(repo.current.single.deviceCopyStatus, 'CANCELLED');
      expect(await File(rec.filePath).readAsBytes(), [1, 2, 3, 4]);
      await repo.resumeExports();
      final reopened = RecordingRepository.testing();
      await reopened.initialize();
      expect(reopened.current.single.deviceCopyStatus, 'CANCELLED');
      expect(calls.map((c) => c.method), ['publishRecording', 'cancelPublication']);
      await reopened.retryDeviceCopy(reopened.current.single);
      expect(reopened.current.single.deviceCopySaved, isTrue);
      expect(calls.last.arguments['retryCancelled'], isTrue);
    });

    test('le dialogue de permission ne bloque pas la minuterie', () async {
      final bridge = _Bridge()..dialog = Completer<void>();
      const channel = Channel(
        id: 'fixture',
        name: 'Mire',
        category: 'Test',
        streamUrl: 'https://test.invalid/live.ts',
        isLive: true,
      );
      final dvr = NovaDvr.testing(
        now: DateTime.now,
        channels: () => [channel],
        factory: NovaDvrCapture.new,
        runtime: bridge,
        recordings: repo,
      );
      addTearDown(dvr.dispose);
      final owner = Object();
      final waiting = dvr.reserveManual(owner, channel, null);
      try {
        await dvr.tick().timeout(const Duration(seconds: 2));
        expect(bridge.prompts, 0);
        expect(bridge.storagePrompts, 1);
      } finally {
        bridge.dialog!.complete();
      }
      expect(await waiting, DvrResult.saved);
      dvr.releaseManual(owner);
      await dvr.tick();
    });

    test(
      'deux exports se partagent la file de copie sans service DVR',
      () async {
        final a = await capture();
        final b = await capture();
        final release = Completer<bool>();
        reply = () async => calls.length == 1 ? release.future : true;
        final states = <bool>[];
        repo.exportUntil.addListener(
          () => states.add(repo.exportUntil.value != null),
        );
        await repo.finishRecording(a);
        await repo.finishRecording(b);
        await repo.resumeExports();
        expect(calls, hasLength(1));
        expect(repo.current.every((r) => r.deviceCopyPending), isTrue);
        release.complete(true);
        await _idle(repo);
        expect(calls.map((c) => c.arguments['srcPath']), [
          a.filePath,
          b.filePath,
        ]);
        expect(states.where((active) => !active), hasLength(1));
        expect(states.last, isFalse);
        expect(repo.current.every((r) => r.deviceCopySaved), isTrue);
      },
    );

    for (final code in [
      'PERMISSION_REQUIRED',
      'CHANNEL_DETACHED',
      'NO_CHANNEL',
      'EXPORT_IN_PROGRESS',
    ]) {
      test(
        'reprise idempotente après $code avec une seule publication',
        () async {
          reply = () async => throw PlatformException(code: code);
          final rec = await capture();
          expect(
            await repo.finishRecording(rec, waitForGallery: true),
            isFalse,
          );
          expect(repo.current.single.deviceCopyPending, isTrue);
          expect(repo.exportUntil.value, isNull);
          reply = () async => true;
          await PlaylistDatabase.instance.closeForTesting();
          repo = RecordingRepository.testing();
          await repo.initialize();
          await _idle(repo);
          await repo.resumeExports();
          expect(calls, hasLength(2));
          expect(
            calls.last.arguments['recordingKey'],
            calls.first.arguments['recordingKey'],
          );
          expect(repo.current.single.deviceCopySaved, isTrue);
          expect(await File(rec.filePath).length(), 4);
        },
      );
    }

    test(
      'délai borné, accusé tardif ignoré et reprise avec la même clé',
      () async {
        repo = RecordingRepository.testing(
          exportTimeout: const Duration(milliseconds: 150),
        );
        final missing = Completer<bool>();
        reply = () => missing.future;
        final rec = await capture();
        expect(
          await repo
              .finishRecording(rec, waitForGallery: true)
              .timeout(const Duration(seconds: 3)),
          isFalse,
        );
        expect(repo.exportUntil.value, isNull);
        missing.complete(true);
        await Future<void>.delayed(Duration.zero);
        expect(repo.current.single.deviceCopyPending, isTrue);
        reply = () async => true;
        await repo.resumeExports();
        await _idle(repo);
        expect(calls, hasLength(2));
        expect(
          calls.last.arguments['recordingKey'],
          calls.first.arguments['recordingKey'],
        );
        expect(repo.current.single.deviceCopySaved, isTrue);
      },
    );

    test(
      'une source tronquée après clôture reste privée à la reprise',
      () async {
        reply = () async => throw PlatformException(code: 'CHANNEL_DETACHED');
        final rec = await capture();
        await repo.finishRecording(rec, waitForGallery: true);
        final file = await File(rec.filePath).writeAsBytes([1, 2]);
        reply = () async => true;
        await repo.resumeExports();
        await _idle(repo);
        expect(calls, hasLength(1));
        expect(repo.current.single.deviceCopyStatus, 'SRC_CHANGED');
        expect(await file.readAsBytes(), [1, 2]);
      },
    );

    test(
      'USB reste privé, mémoire pleine affichée et réessai après libération',
      () async {
        var available = 'external';
        messenger.setMockMethodCallHandler(storage, (call) async {
          expect(call.method, 'exportAvailability');
          return available;
        });
        repo = RecordingRepository.testing(
          storage: NovaDvrStorage.testing(storage),
        );
        final usb = await capture();
        await repo.finishRecording(usb, waitForGallery: true);
        expect(repo.current.single.deviceCopyStatus, isNull);
        available = 'lowSpace';
        final local = await capture();
        expect(
          await repo.finishRecording(local, waitForGallery: true),
          isFalse,
        );
        Recording getLocal() =>
            repo.current.singleWhere((r) => r.id == local.id);
        expect(getLocal().deviceCopyStatus, 'DVR_LOW_SPACE');
        expect(calls, isEmpty);
        available = 'ready';
        await repo.retryDeviceCopy(getLocal());
        expect(calls.single.arguments['srcPath'], local.filePath);
        expect(getLocal().deviceCopySaved, isTrue);
        expect(await File(usb.filePath).length(), 4);
      },
    );
  }, skip: !kNovaDvrLab || !RecordingRepository.publishesToGallery);
}
