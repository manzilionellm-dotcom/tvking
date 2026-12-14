import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/features/tv/data/zuno_pip_service.dart';
import 'package:tv_king/features/tv/presentation/tv_cinema_common.dart';
import 'package:tv_king/features/tv/presentation/tv_vod_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  final slider = find.byKey(const ValueKey<String>('movie-seek-slider'));
  final forward = find.byIcon(Icons.forward_10_rounded);
  final back = find.byIcon(Icons.replay_10_rounded);
  final retry = find.byKey(const ValueKey<String>('movie-retry-button'));
  const edition = String.fromEnvironment('ZUNO_EDITION');
  const handset = edition == 'handset' || edition == 'auto';

  for (final episode in [false, true]) {
    testWidgets('cinema touch seeking on Android, episode=$episode', (
      tester,
    ) async {
      final oldTv = AppPlatform.isTv;
      final oldZuno = AppPlatform.isZuno;
      AppPlatform.configureZuno(isAndroidHandset: true);
      addTearDown(() {
        AppPlatform.isTv = oldTv;
        AppPlatform.isZuno = oldZuno;
      });
      SharedPreferences.setMockInitialValues(<String, Object>{});
      NativeVideoController.backendFactory = null;
      NativeVideoController.audiblePlayers.debugReset();
      NativeVideoController.appInBackground = false;
      tester.view.physicalSize = const Size(1280, 720);
      tester.view.devicePixelRatio = 1;

      final messenger = tester.binding.defaultBinaryMessenger;
      final nativeChannels = <MethodChannel>[];
      final calls = <MethodCall>[];
      final pip = ZunoPipService.forTesting(
        enabled: false,
        channel: const MethodChannel('zuno/cinema-seek-test/pip'),
      );
      ZunoPipService.debugOverride = pip;
      messenger.setMockMethodCallHandler(SystemChannels.platform_views, (
        call,
      ) async {
        if (call.method == 'create') {
          final id = (call.arguments as Map)['id'];
          final channel = MethodChannel('native_video_player/$id');
          nativeChannels.add(channel);
          messenger.setMockMethodCallHandler(channel, (call) async {
            calls.add(call);
            return null;
          });
        }
        return null;
      });

      List<int> seeks() => [
        for (final call in calls)
          if (call.method == 'seekTo') (call.arguments as Map)['ms'] as int,
      ];

      try {
        await tester.pumpWidget(
          MaterialApp(
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            locale: const Locale('fr'),
            home: TvVodPlayerScreen(
              item: VodPlayItem(
                id: 'seek-fixture',
                isEpisode: episode,
                title: 'Film de test',
                url: 'https://fixture.invalid/movie.mp4',
              ),
            ),
          ),
        );
        for (var i = 0; i < 5; i++) {
          await tester.pump(const Duration(milliseconds: 20));
        }
        final controller = tester
            .widget<NativeVideoView>(find.byType(NativeVideoView))
            .controller;
        final open = calls.singleWhere((call) => call.method == 'setUrl');
        // Seuls les films du téléphone attendent la vraie SurfaceView.
        expect(
          (open.arguments as Map)['waitForSurface'],
          handset && !episode ? isTrue : isNull,
        );
        controller.applyBackendEvent('ack', (open.arguments as Map)['epoch']);
        if (!handset || episode) {
          // La séparation TV/épisodes vaut aussi pendant une lecture normale,
          // avant que le panneau d'erreur puisse masquer des commandes.
          controller.applyBackendEvent('firstFrame', null);
          controller.applyBackendEvent('playing', false);
          await tester.pump();
          expect(slider, findsNothing);
          expect(forward, findsNothing);
          expect(back, findsNothing);
        }
        // Film tactile : échec avant toute image. Le bouton doit rouvrir
        // le média ; un simple play() sur STATE_IDLE ne suffit pas.
        controller.applyBackendEvent('engineExhausted', 'surface');
        await tester.pump();

        if (!handset || episode) {
          expect(retry, findsNothing);
          return;
        }

        expect(retry, findsOneWidget);
        await tester.pump(const Duration(seconds: 6));
        expect(calls.where((call) => call.method == 'setUrl'), hasLength(1));
        await tester.tap(retry);
        for (var i = 0; i < 5; i++) {
          await tester.pump(const Duration(milliseconds: 20));
        }
        final opens = calls.where((call) => call.method == 'setUrl').toList();
        expect(opens, hasLength(2));
        final reopen = opens.last.arguments as Map;
        expect(reopen['waitForSurface'], isTrue);
        expect(reopen['url'], 'https://fixture.invalid/movie.mp4');
        expect(controller.engineExhausted, isFalse);
        expect(retry, findsNothing);
        controller.applyBackendEvent('ack', reopen['epoch']);
        controller.applyBackendEvent('firstFrame', null);
        controller.applyBackendEvent('playing', false);
        await tester.pump();

        // Source sans durée connue : toucher les commandes ne déplace pas le film.
        if (forward.evaluate().isNotEmpty) await tester.tap(forward);
        if (slider.evaluate().isNotEmpty) await tester.tap(slider);
        await tester.pump();
        expect(seeks(), isEmpty);

        controller.applyBackendEvent('duration', 120000);
        controller.applyBackendEvent('position', 10000);
        await tester.pump();
        expect(slider, findsOneWidget);
        expect(forward, findsOneWidget);
        expect(back, findsOneWidget);
        calls.clear();
        await tester.tap(forward);
        await tester.pump();
        await tester.tap(forward);
        await tester.pump();
        await tester.tap(back);
        await tester.pump();
        expect(seeks(), [20000, 30000, 20000]);
        expect(controller.isPlaying, isFalse);

        controller.applyBackendEvent('position', 3000);
        await tester.pump();
        await tester.tap(back);
        await tester.pump();
        expect(seeks().last, 0);
        controller.applyBackendEvent('position', 118000);
        await tester.pump();
        await tester.tap(forward);
        await tester.pump();
        expect(seeks().last, inInclusiveRange(118000, 120000));

        controller.applyBackendEvent('position', 20000);
        await tester.pump();
        calls.clear();
        final track = tester.getRect(slider);
        final touch = await tester.startGesture(
          Offset(track.left + track.width * .2, track.center.dy),
        );
        await touch.moveTo(
          Offset(track.left + track.width * .5, track.center.dy),
        );
        await tester.pump();
        await touch.moveTo(
          Offset(track.left + track.width * .8, track.center.dy),
        );
        await tester.pump();
        expect(seeks(), isEmpty);
        await touch.up();
        await tester.pump();
        expect(seeks(), hasLength(1));
        expect(seeks().single, inInclusiveRange(84000, 114000));
        expect(
          calls.map((call) => call.method),
          isNot(anyOf(contains('pause'), contains('play'), contains('setUrl'))),
        );
        expect(controller.isPlaying, isFalse);
        expect(tester.takeException(), isNull);
      } finally {
        await tester.pumpWidget(const SizedBox.shrink());
        for (var i = 0; i < 5; i++) {
          await tester.pump(const Duration(milliseconds: 20));
        }
        for (final channel in nativeChannels) {
          messenger.setMockMethodCallHandler(channel, null);
        }
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
        ZunoPipService.debugOverride = null;
        pip.dispose();
        NativeVideoController.audiblePlayers.debugReset();
        tester.view.resetPhysicalSize();
        tester.view.resetDevicePixelRatio();
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }
}
