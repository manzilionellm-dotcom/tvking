import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:path_provider_platform_interface/path_provider_platform_interface.dart';
import 'package:tv_king/core/blackbox/black_box.dart';

class _TestPaths extends PathProviderPlatform {
  _TestPaths(this.directory);
  final Directory directory;

  @override
  Future<String?> getApplicationSupportPath() async => directory.path;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('le journal local démarre avant les sondes Android de la box', () async {
    final directory = await Directory.systemTemp.createTemp('novatube-boot-');
    final originalPaths = PathProviderPlatform.instance;
    PathProviderPlatform.instance = _TestPaths(directory);
    PackageInfo.setMockInitialValues(
      appName: 'NOVATUBE MAX',
      packageName: 'com.sevenmotion.novatube.tv',
      version: '1.0.4',
      buildNumber: '1',
      buildSignature: '',
    );
    final session = File('${directory.path}/blackbox.session');
    await session.writeAsString(jsonEncode({'clean': false, 'at': 42}));
    await File('${directory.path}/blackbox.last_action').writeAsString('lecture');

    final firstFrame = Completer<void>();
    final nativeStarted = Completer<void>();
    final deviceReply = Completer<Map<String, Object>>();
    final memorySample = Completer<void>();
    final calls = <String>[];
    const channel = MethodChannel('com.manzilionellm.tvking/device');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call.method);
      switch (call.method) {
        case 'getDeviceInfo':
          if (!nativeStarted.isCompleted) nativeStarted.complete();
          return await deviceReply.future;
        case 'getLastExitInfo':
          return [
            {'reasonName': 'ANR', 'timestamp': 42, 'pssMb': 35}
          ];
        case 'getProcessMemory':
          if (!memorySample.isCompleted) memorySample.complete();
          return null;
        default:
          return null;
      }
    });
    addTearDown(() async {
      messenger.setMockMethodCallHandler(channel, null);
      PathProviderPlatform.instance = originalPaths;
      await directory.delete(recursive: true);
    });

    final box = BlackBox.instance;
    await box.initialize(
      flavor: 'NOVATUBE MAX',
      firstFrameRasterized: firstFrame.future,
    );
    expect(calls, isEmpty);
    expect(box.isReady, isTrue);
    expect(box.lastExit?.lastAction, 'lecture');
    expect(box.lastExit?.brutal, isTrue);
    expect(jsonDecode(await session.readAsString())['at'], greaterThan(42));
    box.info('TEST', 'journal disponible');
    expect((await box.tail()).join('\n'), contains('journal disponible'));

    firstFrame.complete();
    await nativeStarted.future;
    expect(calls, ['getDeviceInfo']);
    deviceReply.complete({'manufacturer': 'Test', 'model': 'Box', 'sdk': 30});
    await memorySample.future;
    expect(box.lastExit?.nativeReason, 'ANR');
    expect(box.lastExit?.pssMb, 35);
    expect(
      calls,
      containsAllInOrder(['getLastExitInfo', 'getMemoryInfo', 'getProcessMemory']),
    );
  });
}
