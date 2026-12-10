// =========================================================
//  « Bienvenue sur NovaTube » : premier écran simple et ouvert.
// =========================================================
//  Vérifie ce que le propriétaire a demandé, sans réseau :
//    • le titre et les DEUX grands boutons (M3U, Xtream Codes) ;
//    • chaque bouton ouvre le BON formulaire existant ;
//    • le code appareil complet MK:XX:XX:XX:XX:XX est visible ;
//    • le lecteur est gratuit sans code commercial ni prix ;
//    • aucun nom du panel d'administration à l'écran.
//  Données entièrement factices.
// =========================================================
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/core/app/novatube_tv_edition.dart';
import 'package:tv_king/features/device/data/novatube_identity.dart';
import 'package:tv_king/features/playlists/domain/open_source_input.dart';
import 'package:tv_king/features/subscription/data/novatube_atlas.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/tv/presentation/tv_add_source_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_novatube_welcome_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

// Code affiché : identité Zuno (MAC virtuelle) ou, dans l'édition NovaTube,
// code Atlas calculé comme le serveur à partir de la MAC brute.
const String _zunoMac = 'MK:12:34:AB:CD:56';
const String _novatubeRaw = '0123456789AB';
const String _novatubeMac = 'MK:F8:CA:83:78:18';
const String _mac = kNovatubeTv ? _novatubeMac : _zunoMac;

Widget _app(Widget child, Locale locale) => MaterialApp(
  locale: locale,
  supportedLocales: AppLocalizations.supportedLocales,
  localizationsDelegates: AppLocalizations.localizationsDelegates,
  home: Scaffold(body: child),
);

Future<void> _pumpWelcome(
  WidgetTester tester, {
  Locale locale = const Locale('fr'),
  bool handset = false,
  bool deviceOnly = false,
}) async {
  final bool previousTv = AppPlatform.isTv;
  final bool previousZuno = AppPlatform.isZuno;
  AppPlatform.configureZuno(isAndroidHandset: handset);
  addTearDown(() {
    AppPlatform.isTv = previousTv;
    AppPlatform.isZuno = previousZuno;
  });
  tester.view.physicalSize = handset
      ? const Size(800, 360)
      : const Size(1280, 720);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    _app(TvNovatubeWelcomeScreen(deviceOnly: deviceOnly), locale),
  );
  // Laisse DeviceIdentity lire la MAC factice des préférences.
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  setUp(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues(<String, Object>{
      'device.virtual_mac.v1': _zunoMac,
      NovatubeIdentity.kRawKey: _novatubeRaw,
      NovatubeIdentity.kDeviceKeyKey: 'a' * 64,
    });
    NovatubeIdentity.instance.resetForTesting();
    NovatubeAtlas.instance.resetForTesting();
    await SubscriptionState.instance.resetForTesting();
    await SubscriptionState.instance.initialize();
  });

  testWidgets(
    'lecteur gratuit, deux grands boutons, code MK complet, sans activation',
    (WidgetTester tester) async {
      await _pumpWelcome(tester);
      expect(find.text('Bienvenue sur NovaTube'), findsOneWidget);
      expect(find.text('Ajouter une liste M3U'), findsOneWidget);
      expect(find.text('Se connecter avec Xtream Codes'), findsOneWidget);
      expect(find.text(_mac), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('novatube-welcome-copy-code')),
        findsNothing,
      );
      expect(find.text('Lecteur gratuit'), findsOneWidget);
      expect(find.text('Synchroniser mes listes'), findsOneWidget);
      expect(find.text("Licence en attente d'activation"), findsNothing);
      expect(find.text('Vérifier mon accès'), findsNothing);
      expect(find.text('Code d’accès'), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('novatube-welcome-code')),
        findsNothing,
      );
      // Le client ne voit jamais le nom du panel ni une adresse de serveur.
      expect(find.textContaining('Atlas'), findsNothing);
      expect(find.textContaining('http'), findsNothing);
      expect(find.textContaining('zuno8k'), findsNothing);
    },
  );

  testWidgets(
    'sur téléphone, toucher Copier envoie exactement le code MK affiché',
    (WidgetTester tester) async {
      final writes = <String>[];
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') {
          writes.add((call.arguments as Map)['text'] as String);
        }
        return null;
      });
      addTearDown(
        () => messenger.setMockMethodCallHandler(SystemChannels.platform, null),
      );

      await _pumpWelcome(tester, handset: true);
      final copy = find.byKey(
        const ValueKey<String>('novatube-welcome-copy-code'),
      );
      expect(find.text(_mac), findsOneWidget);
      expect(find.text('Copier le code'), findsOneWidget);
      expect(writes, isEmpty);
      await tester.ensureVisible(copy);
      await tester.tap(copy);
      await tester.pumpAndSettle();

      expect(writes, <String>[_mac]);
      expect(find.text('Identifiant copié : $_mac'), findsOneWidget);
      expect(find.byType(TvNovatubeWelcomeScreen), findsOneWidget);
    },
  );

  testWidgets(
    'la fiche appareil garde le code MK, sans prix ni code commercial',
    (WidgetTester tester) async {
      await _pumpWelcome(tester, deviceOnly: true);
      expect(find.text('Mon appareil'), findsOneWidget);
      expect(find.text(_mac), findsOneWidget);
      expect(find.text('Lecteur gratuit'), findsOneWidget);
      expect(find.text('Synchroniser mes listes'), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('novatube-welcome-code')),
        findsNothing,
      );
      expect(find.textContaining('€'), findsNothing);
      expect(find.textContaining('NVMAX'), findsNothing);
      expect(find.textContaining('activer NovaTube'), findsNothing);
    },
  );

  testWidgets('le panel hors ligne ne réclame pas une activation du lecteur', (
    WidgetTester tester,
  ) async {
    SubscriptionState.instance.syncHint = 'offline';
    await _pumpWelcome(tester);
    expect(find.text('Lecteur gratuit'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('novatube-welcome-code')),
      findsNothing,
    );
    await tester.tap(find.text('Ajouter une liste M3U'));
    await tester.pumpAndSettle();
    expect(find.byType(TvAddSourceScreen), findsOneWidget);
  });

  testWidgets(
    'la récupération de l’association conserve son code d’assistance',
    (WidgetTester tester) async {
      NovatubeAtlas.instance.recoveryCode.value = 'SUPPORT-TEST';
      await _pumpWelcome(tester);
      expect(
        find.text("Code d'assistance pour votre revendeur : SUPPORT-TEST"),
        findsOneWidget,
      );
      expect(find.text('Lecteur gratuit'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('novatube-welcome-code')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('novatube-welcome-m3u')),
        findsOneWidget,
      );
    },
  );

  for (final (block, label) in <(String, String)>[
    ('frozen', 'Compte gelé'),
    ('banned', 'Compte banni'),
  ]) {
    testWidgets('un blocage explicite $block reste visible', (
      WidgetTester tester,
    ) async {
      await SubscriptionState.instance.resetForTesting();
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('subscription.block', block);
      await SubscriptionState.instance.initialize();
      await _pumpWelcome(tester);
      expect(find.text(label), findsOneWidget);
      expect(find.text('Lecteur gratuit'), findsNothing);
    });
  }

  testWidgets('le bouton M3U ouvre le formulaire M3U', (
    WidgetTester tester,
  ) async {
    await _pumpWelcome(tester);
    await tester.tap(find.text('Ajouter une liste M3U'));
    await tester.pumpAndSettle();
    final TvAddSourceScreen screen = tester.widget<TvAddSourceScreen>(
      find.byType(TvAddSourceScreen),
    );
    expect(screen.initialMode, OpenEntryMode.m3u);
  });

  testWidgets('le bouton Xtream ouvre le formulaire Xtream Codes', (
    WidgetTester tester,
  ) async {
    await _pumpWelcome(tester);
    await tester.tap(find.text('Se connecter avec Xtream Codes'));
    await tester.pumpAndSettle();
    final TvAddSourceScreen screen = tester.widget<TvAddSourceScreen>(
      find.byType(TvAddSourceScreen),
    );
    expect(screen.initialMode, OpenEntryMode.xtream);
  });

  testWidgets(
    'la télécommande arrive directement sur « Ajouter une liste M3U »',
    (WidgetTester tester) async {
      await _pumpWelcome(tester);
      final FocusNode? focused = FocusManager.instance.primaryFocus;
      expect(focused, isNotNull);
      // Le nœud focalisé appartient au bouton M3U (clé stable du bouton).
      final Finder m3u = find.byKey(
        const ValueKey<String>('novatube-welcome-m3u'),
      );
      expect(m3u, findsOneWidget);
      expect(
        find
                .descendant(
                  of: m3u,
                  matching: find.byWidgetPredicate(
                    (Widget w) => w is Focus && w.focusNode == focused,
                  ),
                )
                .evaluate()
                .isNotEmpty ||
            Focus.of(
              tester.element(
                find.descendant(
                  of: m3u,
                  matching: find.text('Ajouter une liste M3U'),
                ),
              ),
            ).hasFocus,
        isTrue,
      );
    },
  );

  testWidgets('anglais : textes traduits, même code', (
    WidgetTester tester,
  ) async {
    await _pumpWelcome(tester, locale: const Locale('en'));
    expect(find.text('Welcome to NovaTube'), findsOneWidget);
    expect(find.text('Add an M3U playlist'), findsOneWidget);
    expect(find.text('Sign in with Xtream Codes'), findsOneWidget);
    expect(find.text('Free player'), findsOneWidget);
    expect(find.text('Sync my playlists'), findsOneWidget);
    expect(find.text(_mac), findsOneWidget);
  });
}
