import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/tv/presentation/tv_cinema_common.dart';
import 'package:tv_king/features/tv/presentation/tv_vod_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

class _DesktopPlayer extends NativeVideoBackend {
  late NativeVideoController controller;
  final opens = <Map<String, dynamic>>[];
  final seeks = <Duration>[];
  final playbackCommands = <String>[];

  @override
  void bind(NativeVideoController controller) => this.controller = controller;
  @override
  void open(Map<String, dynamic> args) => opens.add(args);
  @override
  void seekTo(Duration position) => seeks.add(position);
  @override
  void play() => playbackCommands.add('play');
  @override
  void pause() => playbackCommands.add('pause');
  @override
  void selectTrack(NativeTrack track) {}
  @override
  void disableSubtitles() {}
  @override
  Widget buildView(BuildContext context) => const SizedBox.expand();
  @override
  void dispose() {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() => GoogleFonts.config.allowRuntimeFetching = false);

  for (final episode in [false, true]) {
    testWidgets('Windows mouse seeking and retry, episode=$episode', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final backend = _DesktopPlayer();
      NativeVideoController.backendFactory = () => backend;
      NativeVideoController.audiblePlayers.debugReset();
      NativeVideoController.appInBackground = false;
      tester.view.physicalSize = const Size(1280, 720);
      tester.view.devicePixelRatio = 1;
      addTearDown(() {
        NativeVideoController.backendFactory = null;
        NativeVideoController.audiblePlayers.debugReset();
        tester.view.resetPhysicalSize();
        tester.view.resetDevicePixelRatio();
      });

      await tester.pumpWidget(MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        locale: const Locale('fr'),
        home: TvVodPlayerScreen(item: VodPlayItem(
          id: 'local-fixture',
          isEpisode: episode,
          title: 'Vidéo de test',
          url: 'https://fixture.invalid/test.mp4',
        )),
      ));
      await tester.pump();
      await tester.pump();
      expect(backend.opens.single['waitForSurface'], isNull);
      final controller = backend.controller;
      controller.applyBackendEvent('firstFrame', null);
      controller.applyBackendEvent('playing', false);
      await tester.pump();

      final slider = find.byKey(const ValueKey<String>('movie-seek-slider'));
      expect(tester.widget<Slider>(slider).onChanged, isNull);
      controller.applyBackendEvent('duration', 120000);
      controller.applyBackendEvent('position', 8000);
      await tester.pump();
      await tester.tap(find.byIcon(Icons.forward_10_rounded), kind: PointerDeviceKind.mouse);
      await tester.pump();
      await tester.tap(find.byIcon(Icons.replay_10_rounded), kind: PointerDeviceKind.mouse);
      await tester.pump();
      expect(backend.seeks.map((time) => time.inSeconds), [18, 8]);

      final rect = tester.getRect(slider);
      final mouse = await tester.startGesture(
        Offset(rect.left + rect.width * 0.25, rect.center.dy),
        kind: PointerDeviceKind.mouse,
      );
      await mouse.moveTo(Offset(rect.left + rect.width * 0.75, rect.center.dy));
      await tester.pump();
      expect(backend.seeks, hasLength(2));
      await mouse.up();
      await tester.pump();
      expect(backend.seeks, hasLength(3));
      expect(backend.seeks.last.inSeconds, inInclusiveRange(80, 95));
      expect(backend.playbackCommands, isEmpty);
      expect(controller.isPlaying, isFalse);

      controller.applyBackendEvent('engineExhausted', 'test');
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey<String>('movie-retry-button')),
          kind: PointerDeviceKind.mouse);
      await tester.pump();
      expect(backend.opens, hasLength(2));
      expect(backend.opens.last['url'], backend.opens.first['url']);
      expect(backend.opens.last['startMs'], backend.seeks.last.inMilliseconds);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      expect(tester.takeException(), isNull);
    }, variant: TargetPlatformVariant.only(TargetPlatform.windows));
  }
}
