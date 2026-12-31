// Le même paquet Android est installé sur téléphone et sur TV. Seul
// le verdict natif du matériel doit débloquer le plafond du téléphone.
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/core/app/box_memory_budget.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/playlists/data/playlist_import_limits.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('com.sevenmotion.zuno/cast-capability');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final wasTv = AppPlatform.isTv;
  final wasZuno = AppPlatform.isZuno;

  tearDown(() async {
    messenger.setMockMethodCallHandler(channel, null);
    await CastPlatform.initializeZuno();
    AppPlatform.isTv = wasTv;
    AppPlatform.isZuno = wasZuno;
    BoxMemoryBudget.debugTier = null;
    debugDefaultTargetPlatformOverride = null;
  });

  for (final handset in <bool?>[true, false, null]) {
    test('ZUNO auto · détection du téléphone $handset', () async {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      messenger.setMockMethodCallHandler(channel, (call) async {
        expect(call.method, 'isHandset');
        return handset;
      });
      await CastPlatform.initializeZuno();
      AppPlatform.configureZuno(
          isAndroidHandset: CastPlatform.isAndroidHandset);
      expect(CastPlatform.isAndroidHandset, handset == true);
      expect(PlaylistRepository.progressiveXtream,
          const bool.fromEnvironment('ZUNO_LAB_PROGRESSIVE_XTREAM'));
      for (final tier in BoxRamTier.values) {
        BoxMemoryBudget.debugTier = tier;
        final expected = handset == true
            ? handsetLiveChannelLimit(tier)
            : kMaxChannelsPerImport;
        expect(liveChannelLimit, expected);
        expect(PlaylistRepository.kMaxInMemoryChannels, expected);
      }
    }, skip: const String.fromEnvironment('ZUNO_EDITION') != 'auto');
  }
}
