import 'package:tv_king/features/tv/presentation/tv_app.dart';
import 'package:tv_king/features/tv/presentation/tv_hub_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_activation_screen.dart';
import 'package:tv_king/features/pricing/presentation/handset_commerce_gate.dart';
import 'package:tv_king/features/voice/presentation/voice_navigation.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/subscription/data/now_playing.dart';
import 'package:tv_king/features/profiles/data/profile_repository.dart';
import 'package:tv_king/features/security/data/parental_controls.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:native_video_player/native_video_player.dart';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
// Le journal SQL n'est utilisé que dans ce banc de widget.
// ignore: depend_on_referenced_packages
import 'package:sqflite_common/sqflite_logger.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/features/epg/data/epg_repository.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/tv/core/tv_provider_channel_name.dart';
import 'package:tv_king/features/tv/core/tv_focusable.dart';
import 'package:tv_king/features/playlists/data/favorites_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/tv/presentation/tv_live_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_player_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_search_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'fixtures/ahem_fonts.dart';

const names = ['Mire Sport', 'Mire Sport RAW', 'Mire Sport UHD'];

class _RouteCounter extends NavigatorObserver {
  int playerPushes = 0;

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (previousRoute != null) playerPushes++;
    super.didPush(route, previousRoute);
  }
}

// Une route avec un état modifié permet de distinguer sa conservation d'une
// reconstruction visuellement semblable. Le Navigator et ses parents restent
// ceux de TvApp, sans reproduire son builder ni lui ajouter une clé de test.
class _CinemaRouteProbe extends StatefulWidget {
  const _CinemaRouteProbe();

  @override
  State<_CinemaRouteProbe> createState() => _CinemaRouteProbeState();
}

class _CinemaRouteProbeState extends State<_CinemaRouteProbe> {
  int position = 17;

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Center(child: TextButton(
      onPressed: () => setState(() => position = 42),
      child: Text('Position témoin : $position'),
    )),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;
  final guideReads = <String>[];
  setUpAll(() async {
    AppPlatform.configureZuno(isAndroidHandset: false);
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
    sqfliteFfiInit();
    // Le journal SQL expérimental est utilisé uniquement par ce banc local.
    // ignore: experimental_member_use
    databaseFactory = SqfliteDatabaseFactoryLogger(
      databaseFactoryFfiNoIsolate,
      options: SqfliteLoggerOptions(log: (event) {
        if (event is SqfliteLoggerSqlEvent &&
            event.sql.contains('FROM epg_programs WHERE channel_id = ? AND start_time <= ?')) {
          guideReads.add((event.arguments as List).first as String);
        }
      }),
    );
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    dir = await Directory.systemTemp.createTemp('direct-variantes-');
    PlaylistDatabase.debugFilePath = '${dir.path}/catalogue.db';
    // La future mémoïsée du catalogue de profils doit appartenir à la
    // fixture et non à la zone fakeAsync d'un widget déjà démonté.
    await ProfileRepository.instance.load();
    await SubscriptionState.instance.initialize();
    await ParentalControls.instance.load();
    // Comme au démarrage de ZUNO, la migration des favoris est terminée
    // avant d'ouvrir le lecteur avec la télécommande.
    await FavoritesRepository.instance.initialize();
    await EpgRepository.instance.initialize();
    final server = MockClient((req) async {
      final action = req.url.queryParameters['action'];
      final Object payload = switch (action) {
        'get_live_categories' => [
          {'category_id': '1', 'category_name': 'Sports'},
        ],
        'get_live_streams' => [
          for (final (i, name) in names.indexed)
            {'stream_id': i + 1, 'name': name, 'category_id': '1'},
        ],
        _ => {
          'user_info': {'auth': 1, 'status': 'Active'},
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
        httpClient: server,
      );
    } finally {
      server.close();
    }
    expect(
      PlaylistRepository.instance.currentChannels
          .map((c) => c.streamUrl)
          .toSet(),
      hasLength(3),
    );
  });
  tearDownAll(() async {
    removeAhemFonts();
    AppPlatform.isZuno = false;
    AppPlatform.isTv = false;
    await PlaylistDatabase.instance.closeForTesting();
    PlaylistDatabase.debugFilePath = null;
    await dir.delete(recursive: true);
  });

  Future<void> show(WidgetTester tester, Widget screen, {NavigatorObserver? observer}) async {

    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1920, 1080);
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        locale: const Locale('fr'),
        navigatorObservers: [if (observer != null) observer],
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(body: screen),
      ),
    );
    await tester.pump();
  }

  test('un libellé de fournisseur vide ou porteur de secrets utilise le texte de repli', () {
    Channel channel(String name) => Channel(
      id: 'id',
      name: name,
      category: 'Sports',
      streamUrl: 'https://example.invalid/fixture',
      isLive: true,
    );
    for (final value in [
      '',
      '  ',
      'https://example.invalid/?username=secret',
      'Sports password=secret',
    ]) {
      expect(tvProviderChannelName(channel(value), 'Chaîne'), 'Chaîne');
    }
    expect(tvProviderChannelName(channel('قناة HD'), 'Chaîne'), 'قناة HD');
  });

  for (final (code, message) in [
    ('authentication', 'Le proxy demande une authentification. Vérifiez ses identifiants.'),
    ('configuration', 'Vérifiez la configuration du proxy dans Connexion de lecture.'),
  ]) {
    testWidgets('le plein écran affiche la cause du refus du proxy ($code)', (tester) async {
      try {
        await show(tester, TvPlayerScreen(channels: PlaylistRepository.instance.currentChannels, startIndex: 0));
        final player = tester.widget<NativeVideoView>(find.byType(NativeVideoView)).controller;
        player.applyBackendEvent('error', {'proxyFailure': code, 'message': 'secret-de-test'});
        await tester.pump();
        expect(find.text(message), findsOneWidget);
        expect(find.textContaining('secret-de-test'), findsNothing);
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }

  testWidgets('un appui bref ouvre le flux dès le relâchement sur ZUNO Android TV', (tester) async {
    final channels = <Channel>[
      for (final name in ['Mire Rouge', 'Mire Bleue']) Channel(
        id: name, name: name, category: 'Tests', isLive: true,
        streamUrl: 'https://example.invalid/${name.split(' ').last}',
      ),
    ];
    final compact = find.byKey(const ValueKey('zuno-zap-previous'));
    try {
      await show(tester, TvPlayerScreen(channels: channels, startIndex: 0));
      final player = tester.widget<NativeVideoView>(find.byType(NativeVideoView)).controller;
      player.applyBackendEvent('firstFrame', null);
      await tester.pump();
      await tester.sendKeyDownEvent(LogicalKeyboardKey.arrowDown);
      await tester.pump();
      expect(compact, findsOneWidget);
      expect(NowPlaying.instance.current, channels[0].cleanName);
      await tester.pump(const Duration(milliseconds: 40));
      await tester.sendKeyUpEvent(LogicalKeyboardKey.arrowDown);
      await tester.pump();
      expect(NowPlaying.instance.current, channels[1].cleanName);
      expect(player.hasRenderedCurrentSource, isFalse);
      expect(compact, findsNothing); // setUrl n’a encore aucune copie confirmée.
      player.applyBackendEvent('ack', 1);
      player.applyBackendEvent('holdFrame', true);
      await tester.pump();
      expect(compact, findsOneWidget);
      player.applyBackendEvent('firstFrame', null);
      await tester.pump();
      expect(compact, findsNothing);
      expect(player.hasRenderedCurrentSource, isTrue);
    } finally {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android),
      skip: !const bool.fromEnvironment('ZUNO_LAB_FAST_ZAP'));

  testWidgets('une seule lecture du guide par chaîne ouverte au zapping', (tester) async {
    final channels = PlaylistRepository.instance.currentChannels;
    await tester.runAsync(() async {
      final db = await PlaylistDatabase.instance.database;
      final now = DateTime.now();
      for (final ch in channels) {
        await db.insert('epg_programs', {
          'channel_id': ch.id,
          'start_time': now.subtract(const Duration(days: 1)).millisecondsSinceEpoch,
          'stop_time': now.add(const Duration(days: 1)).millisecondsSinceEpoch,
          'title': 'Programme de ${ch.name}',
        });
      }
    });
    guideReads.clear();
    try {
      await show(tester, TvPlayerScreen(channels: channels, startIndex: 0));
      await tester.pump();
      expect(find.textContaining('Programme de ${channels[0].name}'), findsOneWidget);
      expect(find.text('Suivre'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
      await tester.pump();
      expect(find.textContaining('Programme de '), findsNothing);
      final ancienneCommandeVisible = find.text('Suivre').evaluate().isNotEmpty;
      await tester.pump(const Duration(milliseconds: 50));
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pump();
      expect(find.textContaining('Programme de ${channels[2].name}'), findsOneWidget);
      expect(find.text('Suivre'), findsOneWidget);
      final indexes = guideReads.map((id) => channels.indexWhere((c) => c.id == id)).toList();
      debugPrint('ZUNO_GUIDE_TRACE reads=$indexes staleControl=$ancienneCommandeVisible');
      expect(indexes, [0, 2], reason: 'ZUNO_GUIDE_READ_COUNT');
      expect(ancienneCommandeVisible, isFalse, reason: 'ZUNO_GUIDE_STALE_CONTROL');
    } finally {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets(
    'le Direct distingue les variantes sélectionnables à la télécommande',
    (tester) async {
      await show(tester, const TvLiveScreen());
      try {
        final list = find.byType(ListView).last;
        final rows = find.descendant(of: list, matching: find.byType(Text));
        final titles = tester
            .widgetList<Text>(rows)
            .map((w) => w.data)
            .toList();
        expect(titles, containsAllInOrder(names));
        Focus.of(tester.element(find.text(names[1]).first)).requestFocus();
        await tester.pump();
        expect(
          Focus.of(tester.element(find.text(names[1]).first)).hasFocus,
          isTrue,
        );
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
        await tester.pump();
        expect(
          Focus.of(tester.element(find.text(names[2]).first)).hasFocus,
          isTrue,
        );
        await tester.sendKeyEvent(LogicalKeyboardKey.select);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        final player = tester.widget<TvPlayerScreen>(
          find.byType(TvPlayerScreen),
        );
        final selected = player.channels[player.startIndex];
        expect(selected.name, names[2]);
        expect(
          selected.streamUrl,
          PlaylistRepository.instance.currentChannels[2].streamUrl,
        );
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
      }
    },
  );
  testWidgets(
    'double OK dans Direct ouvre un seul lecteur et autorise sa réouverture',
    (tester) async {
      final observer = _RouteCounter();
      await show(tester, const TvLiveScreen(), observer: observer);
      try {
        final row = find.descendant(
          of: find.byType(ListView).last,
          matching: find.text(names[1]),
        );
        // Le test précédent couvre la traduction de la touche en sélection.
        // Ici, appeler deux fois de suite la commande de la vraie ligne isole
        // la fenêtre entre la sélection et la fermeture asynchrone de l’aperçu.
        void pressOk() {
          final control = find.ancestor(of: row, matching: find.byType(TvFocusBuilder)).first;
          tester.widget<TvFocusBuilder>(control).onSelect!();
        }

        pressOk();
        pressOk();
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        final players = find.byType(TvPlayerScreen, skipOffstage: false);
        debugPrint('ZUNO_DOUBLE_OK routes=${observer.playerPushes}');
        expect(observer.playerPushes, 1, reason: 'ZUNO_DOUBLE_OK_ROUTES');
        expect(players, findsOneWidget);
        final player = tester.widget<TvPlayerScreen>(players);
        expect(player.channels[player.startIndex].name, names[1]);

        Navigator.of(tester.element(players)).pop();
        // La route peut rester dans le sous-arbre hors écran pendant sa
        // transition inverse puis être démontée au cadre suivant.
        for (int i = 0; i < 24 && players.evaluate().isNotEmpty; i++) {
          await tester.pump(const Duration(milliseconds: 100));
        }
        expect(players, findsNothing);
        Focus.of(tester.element(row)).requestFocus();
        await tester.pump();
        pressOk();
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        expect(players, findsOneWidget);
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
      }
    },
  );
  testWidgets(
    'la recherche de la chaîne conserve chaque variante sur ZUNO TV',
    (tester) async {
      await show(tester, const TvSearchScreen(initialQuery: 'Mire Sport'));
      try {
        await tester.pump(const Duration(milliseconds: 500));
        await tester.pump();
        for (final name in names.skip(1)) {
          expect(find.text(name), findsOneWidget);
        }
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
      }
    },
  );

  // L’essai emprunte le Navigator installé par TvApp et le véritable écran
  // du lecteur. Les deux chaînes sont des mires locales sans contenu protégé.
  testWidgets('téléphone en portrait : toucher Direct conserve le catalogue local', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 800);
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(
      locale: Locale('fr'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      home: Scaffold(body: TvHubScreen()),
    ));
    try {
      await tester.pump();
      final live = find.byKey(const ValueKey<String>('zuno-handset-live'));
      expect(live, findsOneWidget);
      expect(tester.getSize(live).height, greaterThanOrEqualTo(48));
      await tester.tap(live);
      // Le système accepte la rotation sur un téléphone en plein écran.
      tester.view.physicalSize = const Size(1280, 720);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.byType(TvLiveScreen), findsOneWidget);
      expect(PlaylistRepository.instance.currentChannels.map((c) => c.name),
          containsAll(names));
    } finally {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android),
      skip: const String.fromEnvironment('ZUNO_EDITION') != 'handset');

  testWidgets('commerce préparé : la route cinéma survit au changement de canevas', (tester) async {
    final subscription = SubscriptionState.instance;
    await subscription.resetForTesting();
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('subscription.block');
    await prefs.setBool('zuno.handset.play.paid', false);
    await subscription.initialize();
    await ParentalControls.instance.setKidsMode(false);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 800);
    addTearDown(tester.view.reset);
    final transport = MockClient((request) async => http.Response(
      jsonEncode({'mode': 'free', 'productId': 'zuno_mobile_lifetime'}), 200,
    ));
    try {
      await http.runWithClient(() async {
        await tester.pumpWidget(const TvApp());
        for (var i = 0; i < 10; i++) {
          await tester.pump(const Duration(milliseconds: 30));
        }
        final gate = find.byType(HandsetCommerceGate);
        // Le fichier source ordinaire est un simple passe-plat. Ce test doit
        // réellement charger la porte Stateful générée pour le bundle Play.
        expect(tester.widget(gate), isA<StatefulWidget>());
        final gateState = tester.state(gate);
        final navigator = VoiceNavigation.navigatorKey.currentState!;
        navigator.push<void>(MaterialPageRoute<void>(
          settings: const RouteSettings(name: '/cinema-temoin'),
          builder: (_) => const _CinemaRouteProbe(),
        ));
        // L'observer bascule le canevas avant la réponse de rotation Android.
        // Garder le portrait plusieurs frames reproduit ce délai réel.
        for (var i = 0; i < 10; i++) {
          await tester.pump(const Duration(milliseconds: 30));
        }
        expect(VoiceNavigation.navigatorKey.currentState, same(navigator),
            reason: 'ZUNO_NAVIGATOR_RECREATED');
        expect(tester.state(gate), same(gateState));
        expect(find.byType(_CinemaRouteProbe), findsOneWidget);
        expect(navigator.canPop(), isTrue);
        await tester.tap(find.text('Position témoin : 17'));
        await tester.pump();
        final routeState = tester.state(find.byType(_CinemaRouteProbe));
        for (final size in [const Size(800, 360), const Size(360, 800)]) {
          tester.view.physicalSize = size;
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 500));
          expect(VoiceNavigation.navigatorKey.currentState, same(navigator),
              reason: 'ZUNO_NAVIGATOR_RECREATED');
          expect(tester.state(gate), same(gateState));
          expect(tester.state(find.byType(_CinemaRouteProbe)), same(routeState));
          expect(find.text('Position témoin : 42'), findsOneWidget);
          expect(navigator.canPop(), isTrue);
        }
        navigator.pop();
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 500));
        expect(VoiceNavigation.navigatorKey.currentState, same(navigator));
        expect(tester.state(gate), same(gateState));
        expect(find.byType(_CinemaRouteProbe), findsNothing);
        expect(find.byType(TvHubScreen), findsOneWidget);
      }, () => transport);
    } finally {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump(const Duration(seconds: 10));
      transport.close();
      await subscription.resetForTesting();
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android),
      skip: !kFreeZunoPlayer ||
          const String.fromEnvironment('ZUNO_EDITION') != 'handset' ||
          !const bool.fromEnvironment('ZUNO_COMMERCE_PREPARED'));

  for (final cause in ['frozen', 'banned', 'kids']) {
    testWidgets('le lecteur actif retire sa surface après ${cause}', (tester) async {
      expect(kFreeZunoPlayer, isTrue, reason: 'Utiliser les defines du build officiel');
      final subscription = SubscriptionState.instance;
      await subscription.resetForTesting();
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove('subscription.block');
      await subscription.initialize();
      await ParentalControls.instance.setKidsMode(false);
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(1920, 1080);
      addTearDown(tester.view.reset);
      await tester.pumpWidget(const TvApp());
      await tester.pump();
      try {
        final navigator = Navigator.of(tester.element(find.byType(TvGate)));
        final probe = Channel(
          id: 'mire-autorisation',
          name: cause == 'kids' ? 'Mire 18+' : 'Mire A',
          isLive: true,
          category: cause == 'kids' ? 'Adult' : 'Fixtures',
          streamUrl: 'http://127.0.0.1:18471/A/index.m3u8',
        );
        navigator.push<void>(
          MaterialPageRoute<void>(
            builder: (_) => TvPlayerScreen(channels: [probe], startIndex: 0),
          ),
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 500));
        expect(find.byType(TvPlayerScreen), findsOneWidget);
        expect(find.byType(NativeVideoView), findsOneWidget);
        if (cause == 'kids') {
          await ParentalControls.instance.setKidsMode(true);
          expect(ParentalControls.instance.kidsMode.value, isTrue);
        } else {
          // Le cache local de test passe par le même notifier que la lecture
          // du statut distant. Aucune commande administrative ne sort de ce test.
          await subscription.resetForTesting();
          await prefs.setString('subscription.block', cause);
          await subscription.initialize();
          expect(subscription.status.name, cause);
        }
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 500));
        final nativeAlive = find.byType(NativeVideoView, skipOffstage: false).evaluate().length;
        debugPrint('ZUNO_DROITS cause=$cause vuesNatives=$nativeAlive');
        expect(nativeAlive, 0, reason: 'ZUNO_DROITS_SURFACE_CONSERVEE');
        if (cause != 'kids') {
          expect(find.byType(TvActivationScreen), findsOneWidget);
        }
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
        await ParentalControls.instance.setKidsMode(false);
        await prefs.remove('subscription.block');
        await subscription.resetForTesting();
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android), skip: !kFreeZunoPlayer);
  }
}
