import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';
import 'package:tv_king/features/tv/presentation/zuno_atlas.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

const _mac = 'MK:01:23:45:67:89';
const _package = 'com.sevenmotion.tv.seven_tv.atlastest';
const _server = 1796000000000;
const _week = 7 * Duration.millisecondsPerDay;
const _trial = <String, Object>{
  'ok': true,
  'mac': _mac,
  'pending': false,
  'access': 'trial',
  'protocol': 2,
  'registered': true,
  'paired': true,
  'code_consumed': true,
  'source_revision': 0,
  'acknowledged': false,
  'paid_mode': true,
  'ads_enabled': false,
  'dvr_enabled': true,
  'server_time': _server,
  'expires_at': _server + _week,
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Map<String, Object> response;

  setUp(() {
    response = {..._trial};
    SharedPreferences.setMockInitialValues({
      'device.virtual_mac.v1': _mac,
      'device.secret.v1': 'x' * 44,
    });
  });
  ZunoPairing make() {
    final device = ZunoPairing.forTesting(
      clients: () => MockClient((req) async {
        expect(jsonDecode(req.body)['issueCode'], isFalse);
        return http.Response(jsonEncode(response), 200);
      }),
    );
    addTearDown(device.dispose);
    return device;
  }

  test('Essai Atlas de sept jours, sans publicité, conservé hors connexion',
      () async {
    final box = make();
    await box.pollForTesting();
    expect(box.access.value, ZunoAccess.trial);
    expect(box.trialDaysLeft, 7);
    expect(box.paidMode, isTrue);
    expect(box.adsEnabled, isFalse);
    expect(box.dvrEnabled, isTrue);
    final restart = make();
    await restart.loadCachedAccess();
    expect(restart.access.value, ZunoAccess.trial);
    expect(restart.trialDaysLeft, 7);
    expect(restart.registered, isFalse);
    expect(restart.code, isEmpty);
    expect(restart.mac, isEmpty);
  });

  test(
      'Expiration en cours de lecture, redémarrage, renouvellement et suspension',
      () async {
    final box = make();
    final expiry = Completer<void>();
    box.access.addListener(() {
      if (box.blocked && !expiry.isCompleted) expiry.complete();
    });
    response['expires_at'] = _server + 120;
    await box.pollForTesting();
    await expiry.future.timeout(const Duration(seconds: 3));
    final restart = make();
    await restart.loadCachedAccess();
    expect(restart.access.value, ZunoAccess.expired);
    expect(restart.granted, isFalse);
    response.addAll(
        {'access': 'paid', 'expires_at': _server + _week, 'ads_enabled': true});
    await restart.pollForTesting();
    expect(restart.access.value, ZunoAccess.paid);
    expect(restart.adsEnabled, isFalse);
    expect(restart.granted, isTrue);
    response['access'] = 'paused';
    await restart.pollForTesting();
    expect(restart.access.value, ZunoAccess.paused);
    expect(restart.granted, isFalse);
    final paused = make();
    await paused.loadCachedAccess();
    expect(paused.blocked, isTrue);
  });

  test('Droit DVR indépendant de la licence, puis retour au mode gratuit',
      () async {
    final box = make();
    await box.pollForTesting();
    final before = box.licenseRevision.value;
    response['dvr_enabled'] = false;
    await box.pollForTesting();
    expect(box.licenseRevision.value, before + 1);
    expect(box.dvrEnabled, isFalse);
    expect(box.granted, isTrue);
    final restored = make();
    await restored.loadCachedAccess();
    expect(restored.dvrEnabled, isFalse);
    response
        .addAll({'access': 'free', 'paid_mode': false, 'ads_enabled': true});
    response.remove('expires_at');
    await restored.pollForTesting();
    expect(restored.adsEnabled, isTrue);
    expect(restored.paidMode, isFalse);
    expect(restored.trialDaysLeft, 0);
    expect(restored.granted, isTrue);
  });

  test('Un verdict incomplet ne rouvre pas une licence fermée', () async {
    final box = make();
    response['access'] = 'expired';
    await box.pollForTesting();
    for (final fields in [
      {'ads_enabled': 'false'},
      {'dvr_enabled': 0},
      {'paid_mode': 1},
      {'server_time': -1},
      {'access': 'free'},
    ]) {
      response = {..._trial, ...fields};
      await box.pollForTesting();
      expect(box.blocked, isTrue);
    }
    response = {..._trial}..remove('expires_at');
    await box.pollForTesting();
    expect(box.blocked, isTrue);
  });

  test('Le support direct ne peut pas être activé sur le paquet Google Play',
      () {
    expect(showZunoSupport(play: true, lab: true, package: _package), isTrue);
    expect(showZunoSupport(play: true, lab: false, package: _package), isFalse);
    expect(
        showZunoSupport(
            play: true, lab: true, package: 'com.sevenmotion.tv.seven_tv'),
        isFalse);
    expect(zunoSupportQr, 'https://wa.me/447307410512');
  });

  testWidgets('Porte au-dessus de la navigation, WhatsApp, reprise après P1',
      (tester) async {
    tester.view.physicalSize = const Size(360, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    PackageInfo.setMockInitialValues(
        appName: 'ZUNO TEST',
        packageName: _package,
        version: '125-test.2',
        buildNumber: '1794999786',
        buildSignature: '');
    final access = ZunoPairing.instance.access;
    access.value = ZunoAccess.expired;
    addTearDown(() => access.value = ZunoAccess.inherit);
    await tester.pumpWidget(MaterialApp(
        locale: const Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        builder: (context, child) => ZunoAtlas(child: child!),
        home: const Scaffold(body: Text('Lecture'))));
    await tester.pumpAndSettle();
    expect(find.text('Lecture'), findsNothing);
    expect(find.text('Activer l’application'), findsOneWidget);
    expect(find.text('Vérifier l’activation'), findsOneWidget);
    if (!kIsPlayBuild || const bool.fromEnvironment('ZUNO_DIRECT_LAB')) {
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.text('Contacter le support'), findsOneWidget);
    } else {
      expect(find.byType(QrImageView), findsNothing);
    }
    access.value = ZunoAccess.paid;
    await tester.pumpAndSettle();
    expect(find.text('Lecture'), findsOneWidget);
    expect(find.text('Activer l’application'), findsNothing);
    access.value = ZunoAccess.paused;
    await tester.pumpAndSettle();
    expect(find.text('Lecture'), findsNothing);
    expect(find.byType(QrImageView), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.takeException(), isNull);
  });
}
