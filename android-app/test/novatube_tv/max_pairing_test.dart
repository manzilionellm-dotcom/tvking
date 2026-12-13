// Tests propres au build MAX avec NOVATUBE_QUICK_PAIRING. Aucun serveur réel,
// aucun code client, aucune liste privée dans ces scénarios.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/features/device/data/novatube_identity.dart';
import 'package:tv_king/features/subscription/data/novatube_atlas.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/tv/presentation/tv_novatube_welcome_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

Future<void> _open(WidgetTester tester, {bool handset = false}) async {
  final oldTv = AppPlatform.isTv;
  final oldZuno = AppPlatform.isZuno;
  AppPlatform.configureZuno(isAndroidHandset: handset);
  addTearDown(() {
    AppPlatform.isTv = oldTv;
    AppPlatform.isZuno = oldZuno;
  });
  tester.view.physicalSize =
      handset ? const Size(320, 650) : const Size(1280, 720);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(const MaterialApp(
    locale: Locale('fr'),
    supportedLocales: AppLocalizations.supportedLocales,
    localizationsDelegates: AppLocalizations.localizationsDelegates,
    home: Scaffold(body: TvNovatubeWelcomeScreen()),
  ));
  await tester.pumpAndSettle();
}

void main() {
  if (!const bool.fromEnvironment('NOVATUBE_QUICK_PAIRING')) return;
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  final atlas = NovatubeAtlas.instance;
  final original = NovatubeAtlas.clientFactory;
  late List<http.Request> calls;
  late int status;
  late int lifetime;
  late String digits;
  Duration latency = Duration.zero;

  setUp(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({
      NovatubeIdentity.kRawKey: '0123456789AB',
      NovatubeIdentity.kDeviceKeyKey: 'a' * 64,
    });
    NovatubeIdentity.instance.resetForTesting();
    atlas.resetForTesting();
    calls = [];
    status = 200;
    lifetime = 600;
    digits = '000742';
    latency = Duration.zero;
    NovatubeAtlas.clientFactory = () => MockClient((req) async {
          calls.add(req);
          if (req.url.path.endsWith('/pairing/code')) {
            if (latency > Duration.zero) await Future<void>.delayed(latency);
            return http.Response(
                jsonEncode({
                  'ok': status == 200,
                  'code': digits,
                  'expires_in': lifetime,
                }),
                status);
          }
          return http.Response(
              jsonEncode({
                'ok': true,
                'status': 'active',
                'active': true,
                'playback_allowed': true,
                'access_kind': 'trial',
                'sources_ok': true,
                'sources': <Object>[],
                'source_rev': 0,
              }),
              200);
        });
    await SubscriptionState.instance.resetForTesting();
    await SubscriptionState.instance.initialize();
  });
  tearDown(() {
    NovatubeAtlas.clientFactory = original;
    atlas.resetForTesting();
  });

  test('une seule inscription pendant le démarrage et le jumelage', () async {
    final factory = NovatubeAtlas.clientFactory;
    var connections = 0;
    NovatubeAtlas.clientFactory = () {
      connections++;
      return factory();
    };
    final registration = atlas.readStatus();
    final issued = await atlas.issuePairingCode();
    await registration;
    expect(issued.code, '000742');
    expect(connections, 1);
    expect(calls.map((r) => r.url.path), [
      '/api/novatube4k/register',
      '/api/novatube4k/pairing/code',
    ]);
    final req = calls.last;
    expect(req.method, 'POST');
    expect(req.headers['X-Device-Key'], 'a' * 64);
    expect(jsonDecode(req.body), {'raw_mac': '0123456789AB'});
    expect(req.url.query, isEmpty);
  });

  test('seuls six chiffres ASCII, une durée valide et une réponse positive',
      () {
    for (final (code, ttl) in <(Object, Object)>[
      (123456, 30),
      ('123456', 0),
      ('123456', 601),
      ('123456', '90'),
      ('12345', 30),
      ('1234567', 30),
      ('12 345', 30),
      ('١٢٣٤٥٦', 30),
    ]) {
      final result = NovatubePairing.parse(NovatubeReply(200, {
        'ok': true,
        'code': code,
        'expires_in': ttl,
      }));
      expect(result.code, isNull);
    }
    for (final error in [401, 403, 404, 409, 422, 429, 503]) {
      final result = NovatubePairing.parse(NovatubeReply(error, const {
        'ok': false,
        'code': '123456',
        'expires_in': 25,
      }));
      expect(result.code, isNull);
    }
  });

  for (final handset in [false, true]) {
    testWidgets('code immédiat et copie exacte, tactile=$handset',
        (tester) async {
      final writes = <String>[];
      final messenger = tester.binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') {
          writes.add((call.arguments as Map)['text'] as String);
        }
        return null;
      });
      addTearDown(() =>
          messenger.setMockMethodCallHandler(SystemChannels.platform, null));
      await _open(tester, handset: handset);
      expect(find.text('000742'), findsOneWidget);
      expect(find.textContaining('MK:'), findsNothing);
      expect(find.text('Ajouter une liste M3U'), findsOneWidget);
      expect(find.text('Se connecter avec Xtream Codes'), findsOneWidget);
      expect(find.text('Ajoutez la liste de votre fournisseur pour commencer.'),
          findsOneWidget);
      final digitsY = tester.getTopLeft(find.text('000742')).dy;
      for (final entry in ['Ajouter une liste M3U', 'Se connecter avec Xtream Codes']) {
        expect(tester.getBottomLeft(find.text(entry)).dy, lessThan(digitsY));
      }
      expect(tester.getTopLeft(find.text('Synchroniser mes listes')).dy,
          greaterThan(digitsY));
      expect(writes, isEmpty);
      if (handset) {
        final copy = find.text('Copier le code');
        await tester.ensureVisible(copy);
        await tester.tap(copy);
      } else {
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
        await tester.pumpAndSettle();
        await tester.sendKeyEvent(LogicalKeyboardKey.select);
      }
      await tester.pump();
      expect(writes, ['000742']);
      expect(find.text('Copié'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('expiration, renouvellement explicite et retrait à la réception',
      (tester) async {
    lifetime = 5;
    await _open(tester);
    await tester.pump(const Duration(seconds: 6));
    expect(find.text('000742'), findsNothing);
    expect(find.text('Code expiré'), findsOneWidget);
    expect(
        calls.where((r) => r.url.path.endsWith('/pairing/code')), hasLength(1));
    digits = '091234';
    await tester.ensureVisible(find.text('Nouveau code'));
    await tester.tap(find.text('Nouveau code'));
    await tester.pumpAndSettle();
    expect(find.text('091234'), findsOneWidget);
    atlas.servedSources = {
      'sources': [
        {'type': 'm3u'}
      ],
      'rev': 1
    };
    await tester.pumpWidget(const SizedBox.shrink());
    await _open(tester);
    expect(find.text('091234'), findsNothing);
    expect(
        calls.where((r) => r.url.path.endsWith('/pairing/code')), hasLength(2));
  });

  testWidgets('la télécommande garde la sélection après renouvellement',
      (tester) async {
    lifetime = 5;
    await _open(tester);
    expect(Focus.of(tester.element(find.text('Ajouter une liste M3U'))).hasFocus,
        isTrue);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 6));
    expect(Focus.of(tester.element(find.text('Nouveau code'))).hasFocus, isTrue);
    digits = '001208';
    latency = const Duration(milliseconds: 350);
    await tester.sendKeyEvent(LogicalKeyboardKey.select);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect(find.text('001208'), findsOneWidget);
    expect(Focus.of(tester.element(find.text('Copier le code'))).hasFocus, isTrue);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('ancienne API, secours par identifiant et ajout manuel intact',
      (tester) async {
    status = 404;
    await _open(tester);
    expect(find.textContaining('MK:'), findsOneWidget);
    expect(find.text('000742'), findsNothing);
    expect(find.text('Synchroniser mes listes'), findsOneWidget);
    expect(find.text('Ajouter une liste M3U'), findsOneWidget);
  });

  testWidgets('réinstallation, aucun code à six chiffres sur un conflit',
      (tester) async {
    atlas.recoveryCode.value = 'ABCD-EFGH-TEST';
    await _open(tester);
    expect(find.textContaining('ABCD-EFGH-TEST'), findsOneWidget);
    expect(find.text('000742'), findsNothing);
    expect(calls, isEmpty);
  });
}
