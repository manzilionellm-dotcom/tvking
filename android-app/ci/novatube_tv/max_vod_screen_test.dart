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

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() {
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
  });
  tearDownAll(removeAhemFonts);

  for (final (label, size, episode, playing) in [
    ('film en lecture', const Size(832, 384), false, true),
    ('épisode en pause', const Size(1280, 720), true, false),
  ]) {
    testWidgets('Cinéma • toucher, glisser et flèches sur un $label', (
      tester,
    ) async {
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
      List<int> seeks() => [
        for (final cmd in commands)
          if (cmd.method == 'seekTo') (cmd.arguments as Map)['ms'] as int,
      ];
      try {
        await tester.pumpWidget(
          MaterialApp(
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            supportedLocales: AppLocalizations.supportedLocales,
            locale: const Locale('fr'),
            home: TvScaledViewport(
              child: TvVodPlayerScreen(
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
        final bar = find.byKey(const ValueKey<String>('novatube-vod-seek'));
        expect(bar, findsOneWidget);
        // Le milieu de 35:16 est 17:38, y compris sur le canevas mobile réduit.
        await tester.tapAt(tester.getCenter(bar));
        await tester.pump(const Duration(milliseconds: 100));
        expect(seeks().single, closeTo(1058000, 2));
        final bounds = tester.getRect(bar);
        final gesture = await tester.startGesture(bounds.center);
        await gesture.moveTo(bounds.centerLeft + Offset(bounds.width * .35, 0));
        await tester.pump();
        await gesture.moveTo(bounds.centerLeft + Offset(bounds.width * .25, 0));
        await tester.pump();
        expect(
          seeks(),
          hasLength(1),
          reason: 'Pas de saut intermédiaire pendant le glissement',
        );
        expect(find.text('08:49'), findsOneWidget);
        await tester.pump(const Duration(seconds: 6));
        expect(bar, findsOneWidget);
        expect(seeks(), hasLength(1));
        // Une précision de durée reçue pendant le geste ne doit pas modifier
        // après coup le temps annoncé dans la bulle.
        video.applyBackendEvent('duration', 2118000);
        await tester.pump();
        expect(find.text('08:49'), findsOneWidget);
        await gesture.up();
        await tester.pump(const Duration(milliseconds: 100));
        expect(seeks(), hasLength(2));
        final back = seeks().last;
        expect(back, closeTo(529000, 2));
        video.applyBackendEvent('duration', 2116000);
        await tester.pump();

        // La télécommande contrôle toujours la barre après l'interaction tactile.
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
        await tester.pump(const Duration(milliseconds: 800));
        expect(seeks(), hasLength(3));
        expect(seeks().last, back + 10000);
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
        await tester.pump(const Duration(milliseconds: 800));
        expect(seeks(), hasLength(4));
        expect(seeks().last, back);
        // Un appui TV en attente ne doit pas écraser le geste tactile.
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
        await tester.pump(const Duration(milliseconds: 100));
        await tester.tapAt(bounds.centerLeft + Offset(bounds.width * .75, 0));
        await tester.pump(const Duration(seconds: 1));
        expect(seeks(), hasLength(5));
        expect(seeks().last, closeTo(1587000, 2));
        final aborted = await tester.startGesture(bounds.center);
        await aborted.moveTo(bounds.centerLeft + Offset(bounds.width * .1, 0));
        await tester.pump();
        await aborted.cancel();
        await tester.pump();
        expect(seeks(), hasLength(5));
        expect(video.position.inMilliseconds, closeTo(1587000, 2));

        if (playing) {
          await tester.pump(const Duration(seconds: 6));
          expect(bar, findsNothing);
          await tester.tapAt(Offset(size.width / 2, size.height / 2));
          await tester.pump();
          expect(bar, findsOneWidget);
        }
        // Un flux sans durée ne doit ni sauter ni changer l'état de pause.
        video.applyBackendEvent('duration', 0);
        await tester.pump();
        await tester.tapAt(tester.getCenter(bar));
        await tester.pump();
        expect(seeks(), hasLength(5));

        // Un glissement au-delà du bord du canevas reste dans le film.
        video.applyBackendEvent('duration', 7200000);
        await tester.pump();
        final large = tester.getRect(bar);
        final forward = await tester.startGesture(
          large.centerLeft + const Offset(5, 0),
        );
        await tester.pump();
        await forward.moveTo(large.centerRight + const Offset(80, 0));
        await tester.pump();
        expect(tester.getRect(bar).width, closeTo(large.width, .01));
        await forward.up();
        await tester.pump();
        expect(seeks().last, 7199999);
        final rewind = await tester.startGesture(large.center);
        await rewind.moveTo(large.centerLeft - const Offset(80, 0));
        await rewind.up();
        await tester.pump();
        expect(seeks().last, 0);
        expect(seeks(), hasLength(7));
        expect(video.isPlaying, playing);
        expect(
          commands.map((c) => c.method),
          isNot(anyOf(contains('play'), contains('pause'), contains('setUrl'))),
        );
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
