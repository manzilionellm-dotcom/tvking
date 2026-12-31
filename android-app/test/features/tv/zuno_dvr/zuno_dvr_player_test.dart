import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/epg/data/epg_repository.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/tv/data/zuno_pip_service.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/favorites_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/tv/presentation/tv_player_screen.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/tv/desktop/desktop_cast_controls.dart';
import 'package:tv_king/features/tv/presentation/tv_recordings_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

const names = ['FOX Sports 1', 'FOX Sports 1 RAW', 'FOX Sports 1 UHD'];

// Une vraie vue Flutter avec un pont Android local, sans ouvrir de flux.
class _VideoProbe {
  _VideoProbe(this.messenger);

  final TestDefaultBinaryMessenger messenger;
  final views = <MethodChannel>[];
  final calls = <MethodCall>[];

  void attach() {
    messenger.setMockMethodCallHandler(SystemChannels.platform_views,
        (call) async {
      if (call.method == 'create') {
        final id = (call.arguments as Map)['id'] as int;
        final view = MethodChannel('native_video_player/$id');
        views.add(view);
        messenger.setMockMethodCallHandler(view, (command) async {
          calls.add(command);
          return null;
        });
      }
      return null;
    });
  }

  List<String> playback() => calls
      .map((c) => c.method)
      .where(const {
        'setUrl',
        'play',
        'resume',
        'suspend',
        'suspendForCast',
        'resumeAfterCast',
      }.contains)
      .toList();

  void close() {
    messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
    for (final view in views) {
      messenger.setMockMethodCallHandler(view, null);
    }
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;

  setUpAll(() async {
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfiNoIsolate;
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    dir = await Directory.systemTemp.createTemp('zuno-dvr-ui-');
    PlaylistDatabase.debugFilePath = '${dir.path}/catalogue.db';
    // Préparer SQLite en temps réel, avant l’horloge simulée du widget.
    await FavoritesRepository.instance.initialize();
    await EpgRepository.instance.initialize();
    final server = MockClient((req) async {
      final action = req.url.queryParameters['action'];
      final Object payload = switch (action) {
        'get_live_categories' => [
            {'category_id': '1', 'category_name': 'Sports'}
          ],
        'get_live_streams' => [
            for (final (i, name) in names.indexed)
              {'stream_id': i + 1, 'name': name, 'category_id': '1'}
          ],
        _ => {
            'user_info': {'auth': 1, 'status': 'Active'}
          },
      };
      return http.Response(jsonEncode(payload), 200);
    });
    try {
      await PlaylistRepository.instance.addXtreamPlaylist(
          name: 'Essai',
          serverUrl: 'http://example.invalid',
          username: 'test',
          password: 'test',
          httpClient: server);
    } finally {
      server.close();
    }
    expect(
        PlaylistRepository.instance.currentChannels
            .map((c) => c.streamUrl)
            .toSet(),
        hasLength(3));
  });
  tearDownAll(() async {
    removeAhemFonts();
    await PlaylistDatabase.instance.closeForTesting();
    await dir.delete(recursive: true);
  });

  Future<void> show(
    WidgetTester tester,
    Widget screen, {
    Size size = const Size(1920, 1080),
  }) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = size;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
        locale: const Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(body: screen)));
    await tester.pump();
  }

  testWidgets(
      'Direct téléphone, DVR ouvre le planning et les vidéos sans lancer REC',
      (tester) async {
    const capability = MethodChannel('com.sevenmotion.zuno/cast-capability');
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(
        capability, (call) async => call.method == 'isHandset' ? true : null);
    await CastPlatform.initializeZuno();
    Future<void> transition() async {
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 450));
      await tester.pump();
    }

    try {
      await show(
          tester,
          TvScaledViewport(
              child: TvPlayerScreen(
            channels: PlaylistRepository.instance.currentChannels,
            startIndex: 0,
          )),
          size: const Size(640, 360));
      await transition();
      final planner = find.byKey(const ValueKey('dvr-phone-planner'));
      final rec = find.byType(TvRecordingButton);
      if (!kNovaDvrLab) {
        expect(planner, findsNothing);
        return;
      }
      expect(planner.hitTestable(), findsOneWidget);
      expect(rec.hitTestable(), findsOneWidget);
      expect(find.text('DVR'), findsOneWidget);
      final bounds = tester.getRect(planner);
      expect(bounds.width, greaterThanOrEqualTo(48));
      expect(bounds.height, greaterThanOrEqualTo(48));
      expect(bounds.overlaps(tester.getRect(rec)), isFalse);
      expect(bounds.overlaps(tester.getRect(find.byType(DesktopCastControls))),
          isFalse);
      await tester.tap(planner);
      await transition();
      expect(find.text('Programmer l’enregistrement'), findsOneWidget);
      expect(find.byKey(const ValueKey('dvr-phone-manual')), findsNothing);
      expect(find.byKey(const ValueKey('dvr-phone-duration-30')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('dvr-phone-library')));
      await transition();
      expect(find.byType(TvRecordingsScreen), findsOneWidget);
      await tester.binding.handlePopRoute();
      await transition();
      await tester.binding.handlePopRoute();
      await transition();
      expect(tester.widget<TvRecordingButton>(rec).active, isFalse);
      expect(NovaDvr.instance.plans, isEmpty);
      await tester.tap(rec);
      await transition();
      expect(
          find.byKey(const ValueKey('dvr-phone-duration-30')), findsOneWidget);
      expect(find.byKey(const ValueKey('dvr-phone-library')), findsNothing);
      expect(tester.takeException(), isNull);
    } finally {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
      // La remise en mode TV a besoin de la réponse du pont simulé.
      // Le supprimer avant la lecture laisse le test suspendu.
      messenger.setMockMethodCallHandler(capability, (_) async => false);
      await CastPlatform.initializeZuno();
      messenger.setMockMethodCallHandler(capability, null);
    }
  });

  testWidgets(
      'DVR téléphone, verrouillage puis reprise du direct après une réservation',
      (tester) async {
    const capability = MethodChannel('com.sevenmotion.zuno/cast-capability');
    const pipChannel = MethodChannel('zuno/test-dvr-lock');
    final messenger = tester.binding.defaultBinaryMessenger;
    final probe = _VideoProbe(messenger);
    final previousPip = ZunoPipService.debugOverride;
    final pip = ZunoPipService.forTesting(enabled: true, channel: pipChannel);
    ZunoPipService.debugOverride = pip;
    var visible = true;
    messenger.setMockMethodCallHandler(
        capability, (call) async => call.method == 'isHandset' ? true : null);
    messenger.setMockMethodCallHandler(pipChannel, (call) async {
      if (call.method == 'getPipState') {
        return {'inPip': false, 'visible': visible};
      }
      return null;
    });
    // Aucun flux réel. Seul le pont du lecteur reçoit les commandes natives.
    probe.attach();
    final dvr = NovaDvr.instance;
    final access = SubscriptionState.instance;
    final wasLoaded = access.isLoaded;
    final transition = tester.binding.handleAppLifecycleStateChanged;
    DvrPlan? plan;
    Future<void> drain() async {
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 20));
      }
    }

    try {
      await CastPlatform.initializeZuno();
      await access.initialize();
      final channels = PlaylistRepository.instance.currentChannels;
      await show(tester, TvPlayerScreen(channels: channels, startIndex: 0));
      await drain();
      expect(probe.views, hasLength(1));
      final video = tester
          .widget<NativeVideoView>(find.byType(NativeVideoView))
          .controller;
      final open = probe.calls.singleWhere((c) => c.method == 'setUrl');
      video.applyBackendEvent('ack', (open.arguments as Map)['epoch']);
      video.applyBackendEvent('firstFrame', null);
      video.applyBackendEvent('playing', true);
      await drain();

      // Réserver une seconde chaîne suffisamment loin pour ne jamais lancer
      // le service ni ouvrir de fichier dans ce test du cycle de vie.
      final now = DateTime.now();
      final program = EpgProgram(
        channelId: channels[1].id,
        title: 'Journal',
        startTime: now.add(const Duration(hours: 1)).millisecondsSinceEpoch,
        stopTime: now.add(const Duration(hours: 2)).millisecondsSinceEpoch,
      );
      expect(await dvr.schedule(channels[1], program), DvrResult.saved);
      plan = dvr.find(channels[1], program)!;
      await drain();
      probe.calls.clear();
      visible = false;
      transition(AppLifecycleState.inactive);
      transition(AppLifecycleState.hidden);
      transition(AppLifecycleState.paused);
      await drain();
      expect(probe.playback(), ['suspendForCast']);
      // Le chien de garde et la réévaluation du planning ne doivent pas
      // réouvrir une connexion pendant que l'écran est verrouillé.
      await tester.pump(const Duration(seconds: 20));
      await dvr.tick();
      await drain();
      expect(probe.playback(), ['suspendForCast']);
      expect(dvr.find(channels[1], program)?.status, DvrStatus.scheduled);

      visible = true;
      transition(AppLifecycleState.hidden);
      transition(AppLifecycleState.inactive);
      transition(AppLifecycleState.resumed);
      await drain();
      expect(probe.playback(), ['suspendForCast', 'setUrl', 'resumeAfterCast']);
      expect(probe.views, hasLength(1));
      expect(tester.takeException(), isNull);
    } finally {
      transition(AppLifecycleState.resumed);
      await tester.pumpWidget(const SizedBox());
      if (plan != null) await dvr.cancel(plan.id);
      if (!wasLoaded) await access.resetForTesting();
      await tester.pump(const Duration(seconds: 10));
      ZunoPipService.debugOverride = previousPip;
      pip.dispose();
      messenger.setMockMethodCallHandler(pipChannel, null);
      probe.close();
      messenger.setMockMethodCallHandler(capability, (_) async => false);
      await CastPlatform.initializeZuno();
      messenger.setMockMethodCallHandler(capability, null);
    }
  },
      variant: TargetPlatformVariant.only(TargetPlatform.android),
      skip: !kNovaDvrLab);

  testWidgets(
      'TV sans REC ni PiP, Home annule la reprise et bloque une fin tardive',
      (tester) async {
    final messenger = tester.binding.defaultBinaryMessenger;
    final probe = _VideoProbe(messenger);
    final previousPip = ZunoPipService.debugOverride;
    final pip = ZunoPipService.forTesting(enabled: false);
    ZunoPipService.debugOverride = pip;
    final transition = tester.binding.handleAppLifecycleStateChanged;
    probe.attach();
    try {
      await show(
          tester,
          TvPlayerScreen(
            channels: PlaylistRepository.instance.currentChannels,
            startIndex: 0,
          ));
      await tester.pump(const Duration(milliseconds: 350));
      final video = tester
          .widget<NativeVideoView>(find.byType(NativeVideoView))
          .controller;
      final open = probe.calls.singleWhere((c) => c.method == 'setUrl');
      video.applyBackendEvent('ack', (open.arguments as Map)['epoch']);
      video.applyBackendEvent('firstFrame', null);
      video.applyBackendEvent('playing', true);
      expect(video.firstFrame, isTrue);
      probe.calls.clear();

      // Une reconnexion est en attente quand le spectateur quitte le direct.
      video.applyBackendEvent('error', null);
      expect(video.hasError, isTrue);
      transition(AppLifecycleState.inactive);
      transition(AppLifecycleState.hidden);
      transition(AppLifecycleState.paused);
      await tester.pump();
      expect(probe.playback(), ['suspend']);
      // Volontairement sans le verrou natif, pour éprouver celui de Flutter.
      expect(NativeVideoController.blocksReopenInBackground, isFalse);
      video.applyBackendEvent('ended', null);
      expect(video.isEnded, isTrue);
      for (var i = 0; i < 12; i++) {
        await tester.pump(const Duration(seconds: 4));
        expect(probe.playback(), ['suspend']);
      }
      transition(AppLifecycleState.hidden);
      transition(AppLifecycleState.inactive);
      transition(AppLifecycleState.resumed);
      await tester.pump();
      expect(probe.playback(), ['suspend', 'resume']);
      expect(probe.views, hasLength(1));

      // Témoin positif : la même erreur au premier plan rouvre bien le flux.
      video.applyBackendEvent('error', null);
      await tester.pump(const Duration(seconds: 10));
      expect(probe.playback(), ['suspend', 'resume', 'setUrl']);
    } finally {
      transition(AppLifecycleState.resumed);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
      ZunoPipService.debugOverride = previousPip;
      pip.dispose();
      probe.close();
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets(
      'sur TV le bouton DVR ouvre le menu et la touche REC respecte Atlas',
      (tester) async {
    final dvr = NovaDvr.instance;
    try {
      await show(
          tester,
          TvPlayerScreen(
            channels: PlaylistRepository.instance.currentChannels,
            startIndex: 0,
          ));
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.byKey(const ValueKey('dvr-phone-planner')), findsNothing);
      expect(find.text('DVR'), findsOneWidget);
      await tester.tap(find.byType(TvRecordingButton));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('Programmer l’enregistrement'), findsOneWidget);
      expect(find.text('Mes enregistrements'), findsOneWidget);
      expect(find.text('REC · Durée d’enregistrement'), findsOneWidget);
      final background = find.text('Enregistrer en arrière-plan');
      expect(background, kNovaDvrLab ? findsOneWidget : findsNothing);
      if (kNovaDvrLab) {
        await tester.tap(background);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        await tester.pump(const Duration(milliseconds: 350));
        expect(find.text('Durée d’enregistrement'), findsNothing);
        expect(background, findsOneWidget);
        expect(
            find.textContaining('indépendamment du lecteur'), findsOneWidget);
      }
      await tester.binding.handlePopRoute();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('Durée d’enregistrement'), findsNothing);
      expect(find.byType(TvPlayerScreen), findsOneWidget);
      await dvr.setEnabled(false);
      await tester.sendKeyEvent(LogicalKeyboardKey.mediaRecord);
      await tester.pump();
      expect(
          find.text('Le DVR est désactivé pour cet appareil.'), findsOneWidget);
      expect(
          tester
              .widget<TvRecordingButton>(find.byType(TvRecordingButton))
              .active,
          isFalse);
    } finally {
      await dvr.setEnabled(true);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
    }
  },
      variant: TargetPlatformVariant.only(TargetPlatform.android),
      skip: !kNovaDvrLab);
}
