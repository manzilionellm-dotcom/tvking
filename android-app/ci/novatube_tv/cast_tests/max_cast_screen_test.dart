// Écran cinéma réel et canevas mis à l'échelle. Seul le pont Android est simulé.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/tv/data/zuno_pip_service.dart';
import 'package:tv_king/features/tv/presentation/tv_cinema_common.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/features/tv/presentation/tv_vod_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';
import 'package:tv_king/features/cast/data/cast_manager.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/cast/data/google_cast_api.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/tv/presentation/tv_player_screen.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() {
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
  });
  tearDownAll(removeAhemFonts);

  for (final live in [false, true]) {
    for (final size in [const Size(640, 360),const Size(832, 384),const Size(1280,720)]) {
    testWidgets('Cast • écran du téléphone et suspension native $size, direct=$live', (tester) async {
      const capability = MethodChannel('com.sevenmotion.zuno/cast-capability');
      const sdk = MethodChannel('com.manzilionellm.tvking/cast');
      final mock = tester.binding.defaultBinaryMessenger;
      mock.setMockMethodCallHandler(capability, (_) async => true);
      await CastPlatform.initializeZuno();
      final calls = <String>[];
      mock.setMockMethodCallHandler(sdk, (call) async {
        calls.add(call.method);
        if (call.method=='maxRestore') return {'host':'192.168.3.8','id':'test','port':8009,'name':'Salon','model':'Test','state':'playing'};
        if (call.method=='hasActiveSession') return false;
        return true;
      });
      final manager = CastManager.instance;
      addTearDown(() async {
        await manager.disconnect();
        mock.setMockMethodCallHandler(sdk, null);
        mock.setMockMethodCallHandler(capability, null);
      });
      const episode = false;
      const playing = true;
      SharedPreferences.setMockInitialValues(<String, Object>{});
      NativeVideoController.audiblePlayers.debugReset();
      NativeVideoController.appInBackground = false;
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = size;
      addTearDown(tester.view.reset);
      final pip = ZunoPipService.forTesting(
        enabled: false,
        channel: const MethodChannel('novatube/test-seek-pip'),
      );
      ZunoPipService.debugOverride = pip;
      final messenger = tester.binding.defaultBinaryMessenger;
      final views = <MethodChannel>[];
      final commands = <MethodCall>[];
      messenger.setMockMethodCallHandler(SystemChannels.platform_views, (
        call,
      ) async {
        if (call.method == 'create') {
          final id = (call.arguments as Map)['id'] as int;
          final channel = MethodChannel('native_video_player/$id');
          views.add(channel);
          messenger.setMockMethodCallHandler(channel, (command) async {
            commands.add(command);
            return null;
          });
        }
        return null;
      });
      try {
        await tester.pumpWidget(
          MaterialApp(
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            locale: const Locale('fr'),
            home: TvScaledViewport(
              child: live ? const TvPlayerScreen(channels: [Channel(id:'live01',name:'Canal test',streamUrl:'https://example.invalid/test.ts',category:'Tests',isLive:true)],startIndex:0) : TvVodPlayerScreen(
                item: VodPlayItem(
                  id: 'cinema-test-$episode',
                  isEpisode: episode,
                  seriesId: episode ? 'serie-test' : null,
                  title: 'Mire',
                  url: 'https://example.invalid/test.mp4',
                ),
              ),
            ),
          ),
        );
        for (var i = 0; i < 5; i++) {
          await tester.pump(const Duration(milliseconds: 20));
        }
        final open = commands.singleWhere((c) => c.method == 'setUrl');
        final video = tester
            .widget<NativeVideoView>(find.byType(NativeVideoView))
            .controller;
        video.applyBackendEvent('ack', (open.arguments as Map)['epoch']);
        video.applyBackendEvent('firstFrame', null);
        video.applyBackendEvent('duration', 2116000);
        video.applyBackendEvent('position', 12000);
        video.applyBackendEvent('playing', playing);
        await tester.pump();
        commands.clear();
        manager.debugNativeSessionEvent(const CastNativeSessionEvent('resumed_at_boot'));
        Future<void> frames() async {
          for (int i=0;i<4;i++) {await tester.pump(const Duration(milliseconds:90));}
        }
        await frames();
        final remote=find.byKey(const ValueKey('novatube-cast-remote'));
        final toggle=find.byKey(const ValueKey('cast-remote-play'));
        final stop=find.byKey(const ValueKey('cast-remote-stop'));
        expect(tester.getRect(remote),Offset.zero & size);
        expect(video.isPlaying,isFalse);
        expect(find.textContaining('Salon'),findsOneWidget);
        expect(find.text('Lecture en pause sur cet appareil'),findsOneWidget);
        expect(tester.getRect(toggle).height,greaterThanOrEqualTo(48));
        expect(tester.getRect(stop).height,greaterThanOrEqualTo(48));
        await tester.tapAt(const Offset(10,12));
        await frames();
        expect(calls, isNot(contains('pause')));
        await tester.tap(toggle);
        await frames();
        expect(manager.state,CastState.paused);
        expect(find.text('Reprendre'),findsOneWidget);
        await tester.tap(toggle);
        await frames();
        expect(manager.state,CastState.casting);
        manager.debugNativeSessionEvent(const CastNativeSessionEvent('suspended'));
        await frames();
        expect(remote,findsOneWidget);
        expect(toggle,findsNothing);
        expect(stop,findsOneWidget);
        manager.debugNativeSessionEvent(const CastNativeSessionEvent('resumed'));
        await frames();
        expect(toggle,findsOneWidget);
        expect(calls,containsAllInOrder(['maxRestore','pause','play','maxRestore']));
        expect(commands.map((c)=>c.method),isNot(anyOf(contains('play'),contains('resumeAfterCast'),contains('setUrl'))));
        await tester.tap(stop);
        await frames();
        expect(manager.hasActiveSession,isFalse);
        expect(remote,findsNothing);
        expect(commands.map((c)=>c.method).where((m)=>m.endsWith('Cast')),['suspendForCast','resumeAfterCast']);
        expect(views, hasLength(1));
        expect(tester.takeException(), isNull);
      } finally {
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump(const Duration(seconds: 10));
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
        for (final channel in views) {
          messenger.setMockMethodCallHandler(channel, null);
        }
        ZunoPipService.debugOverride = null;
        pip.dispose();
        NativeVideoController.audiblePlayers.debugReset();
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }
  }
}
