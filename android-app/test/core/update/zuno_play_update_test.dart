import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/core/update/zuno_play_update.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/features/tv/presentation/tv_settings_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_zuno_play_update.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import '../../features/tv/fixtures/ahem_fonts.dart';

const installed = 1794999784;
const release = <String, Object>{
  'enabled': true,
  'packageName': 'com.sevenmotion.tv.seven_tv',
  'versionName': '126',
  'versionCode': installed + 1,
  'url':
      'https://play.google.com/store/apps/details?id=com.sevenmotion.tv.seven_tv',
  'mandatory': false,
  'notes': 'Améliorations de lecture',
};
ZunoPlayUpdate offer([Map<String, Object> changes = const {}]) =>
    ZunoPlayUpdate.parse({...release, ...changes}, installed: installed);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  setUp(() {
    AppPlatform.configureZuno(isAndroidHandset: false);
    SharedPreferences.setMockInitialValues({});
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  test('hors Play ou autre paquet, aucun appel réseau', () async {
    var count = 0;
    final client = MockClient((req) async {
      count++;
      return http.Response('{}', 200);
    });
    for (final id in [
      'com.sevenmotion.tv.seven_tv.atlastest',
      if (!zunoPlayUpdates) zunoPlayPackage
    ]) {
      final result = await ZunoPlayUpdate.read(client,
          packageName: id, installed: installed);
      expect(result.newer, isFalse);
    }
    expect(count, 0);
  });

  test('uniquement une version supérieure annoncée sur la fiche officielle',
      () {
    expect(offer().versionName, '126');
    for (final change in <Map<String, Object>>[
      {'enabled': false},
      {'enabled': 'true'},
      {'packageName': 'com.sevenmotion.tv.seven_tv.atlastest'},
      {'mandatory': 'true'},
      {'versionCode': installed},
      {'versionCode': installed - 1},
      {'versionCode': '1794999785'},
      {'versionName': '126-test.1'},
      {'url': '$zunoPlayListing&referrer=other'},
      {
        'url': zunoPlayListing.replaceFirst(
            'play.google.com', 'play.google.com.invalid')
      },
      {'url': zunoPlayListing.replaceFirst('https:', 'http:')},
      {'url': 'https://example.invalid/data'},
    ]) {
      expect(offer(change).newer, isFalse);
    }
  });

  test('report sur 24 h par version, ignoré en manuel et en priorité',
      () async {
    final at = DateTime.utc(2026, 12, 14);
    final reminder = offer();
    await reminder.remindLater(now: at);
    final later = at.add(const Duration(hours: 23));
    expect(await reminder.shouldNotify(now: later), isFalse);
    expect(await reminder.shouldNotify(now: at.add(const Duration(hours: 24))),
        isTrue);
    expect(await reminder.shouldNotify(now: later, manual: true), isTrue);
    expect(await offer({'mandatory': true}).shouldNotify(now: later), isTrue);
    expect(await offer({'versionCode': installed + 2}).shouldNotify(now: later),
        isTrue);
  });

  if (!kIsPlayBuild) return;
  test('GET public sans identifiants, erreurs réseau et redirections refusées',
      () async {
    final calls = <http.Request>[];
    Future<ZunoPlayUpdate> read(http.Response response) =>
        ZunoPlayUpdate.read(MockClient((req) async {
          calls.add(req);
          return response;
        }), packageName: zunoPlayPackage, installed: installed);
    expect(
        (await read(http.Response.bytes(utf8.encode(jsonEncode(release)), 200)))
            .newer,
        isTrue);
    final req = calls.single;
    expect(req.method, 'GET');
    expect(req.url.path, '/api/zuno125/play-update');
    expect(req.url.query, isEmpty);
    expect(req.body, isEmpty);
    expect(req.followRedirects, isFalse);
    expect(req.headers.containsKey('Authorization'), isFalse);
    expect(req.headers.containsKey('X-Device-Key'), isFalse);
    for (final response in [
      http.Response('{}', 503),
      http.Response('[]', 200),
      http.Response('x' * 20000, 200)
    ]) {
      expect((await read(response)).offline, isTrue);
    }
  });

  test('ouverture limitée à la fiche Play du paquet officiel', () async {
    const channel = MethodChannel('plugins.flutter.io/url_launcher');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final opened = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      opened.add((call.arguments as Map)['url'] as String);
      return true;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    PackageInfo.setMockInitialValues(
        appName: 'ZUNO',
        packageName: zunoPlayPackage,
        version: '125',
        buildNumber: '$installed',
        buildSignature: '');
    expect(await ZunoPlayUpdate.openListing(), isTrue);
    expect(opened, [zunoPlayListing]);
  });

  Future<void> start(
      WidgetTester tester,
      Future<ZunoPlayUpdate> Function() read,
      Future<bool> Function() open) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('fr'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      builder: (_, child) =>
          TvZunoPlayUpdate(read: read, open: open, child: child!),
      home: Scaffold(
          body: Builder(
              builder: (context) => TextButton(
                  onPressed: () => TvZunoPlayUpdate.check(context),
                  child: const Text('Vérifier')))),
    ));
    await tester.pumpAndSettle();
  }

  testWidgets(
      'hors ligne au démarrage puis vérification manuelle et suspension',
      (tester) async {
    var calls = 0;
    var opened = 0;
    await start(
        tester,
        () async => [
              ZunoPlayUpdate.unavailable,
              offer(),
              ZunoPlayUpdate.current
            ][calls++], () async {
      opened++;
      return true;
    });
    expect(find.text('Vérifier').hitTestable(), findsOneWidget);
    await tester.tap(find.text('Vérifier'));
    await tester.pumpAndSettle();
    expect(find.text('Améliorations de lecture'), findsOneWidget);
    await tester.tap(find.text('Ouvrir Google Play'));
    await tester.pumpAndSettle();
    expect(find.text('Ouvrir Google Play'), findsOneWidget);
    expect(calls, 3);
    expect(opened, 0);
    // Le retrait empêche l'ouverture sur l'annonce. Un nouvel appui
    // volontaire donne accès à la fiche Play indépendamment du panel.
    await tester.tap(find.text('Ouvrir Google Play'));
    await tester.pumpAndSettle();
    expect(calls, 3);
    expect(opened, 1);
  });

  testWidgets('notification urgente fermable même si le Store est absent',
      (tester) async {
    var opened = 0;
    await start(tester, () async => offer({'mandatory': true}), () async {
      opened++;
      return false;
    });
    expect(opened, 0);
    expect(find.text('Mise à jour prioritaire'), findsOneWidget);
    await tester.tap(find.text('Ouvrir Google Play'));
    await tester.pumpAndSettle();
    expect(opened, 1);
    expect(
        find.textContaining('Impossible d’ouvrir Google Play'), findsOneWidget);
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.text('Vérifier').hitTestable(), findsOneWidget);
  });

  for (final handset in [false, true]) {
    testWidgets(
        'Réglages ZUNO sans annonce, accès explicite à Play, tactile=$handset',
        (tester) async {
      final tv = AppPlatform.isTv;
      final zuno = AppPlatform.isZuno;
      AppPlatform.configureZuno(isAndroidHandset: handset);
      addTearDown(() {
        AppPlatform.isTv = tv;
        AppPlatform.isZuno = zuno;
      });
      FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
      SharedPreferences.setMockInitialValues({
        'device.virtual_mac.v1': 'MK:01:23:45:67:89',
      });
      tester.view.physicalSize =
          handset ? const Size(800, 360) : const Size(1920, 1080);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      var opened = 0;
      var checks = 0;
      await tester.pumpWidget(MaterialApp(
        locale: const Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        builder: (_, child) => TvScaledViewport(
            child: TvZunoPlayUpdate(
          read: () async {
            checks++;
            await Future<void>.delayed(const Duration(milliseconds: 100));
            return handset
                ? ZunoPlayUpdate.unavailable
                : ZunoPlayUpdate.current;
          },
          open: () async {
            opened++;
            return true;
          },
          child: child!,
        )),
        home: const Scaffold(body: TvSettingsScreen()),
      ));
      await tester.pumpAndSettle();
      expect(checks, 1);
      expect(opened, 0);
      if (handset) {
        await tester.tap(find.text('MISE À JOUR'));
      } else {
        await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      }
      await tester.pumpAndSettle();
      expect(find.text('Vérifier les mises à jour'), findsOneWidget);
      if (handset) {
        await tester.tap(find.text('MISE À JOUR'));
      } else {
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      }
      await tester.pumpAndSettle();
      final button = find.text('Ouvrir Google Play');
      expect(checks, 2);
      expect(opened, 0);
      expect(button.hitTestable(), findsOneWidget);
      if (handset) {
        expect(find.text('Réessayer'), findsOneWidget);
        await tester.tap(button);
      } else {
        expect(Focus.of(tester.element(button)).hasFocus, isTrue);
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      }
      await tester.pumpAndSettle();
      expect(opened, 1);
      expect(checks, 2);
      expect(tester.takeException(), isNull);
    });
  }
}
