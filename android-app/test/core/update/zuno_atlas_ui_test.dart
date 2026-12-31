import 'dart:async';
import 'package:tv_king/core/app/app_platform.dart';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:tv_king/core/update/zuno_atlas_update.dart';
import 'package:tv_king/features/tv/presentation/tv_zuno_update_gate.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import '../../features/tv/fixtures/ahem_fonts.dart';

const installed = 1794999784;
const url = 'https://github.com/manzilionellm-dotcom/tvking/releases/download/'
    'zuno-download-126-1794999785/ZUNO-auto-126.apk';

Map<String, dynamic> release({bool mandatory = false}) => {
      'enabled': true,
      'packageName': zunoAtlasPackage,
      'versionName': '126',
      'versionCode': installed + 1,
      'size': 123456789,
      'sha256': 'a' * 64,
      'url': url,
      'mandatory': mandatory,
      'notes': 'Correctifs de lecture',
    };

ZunoUpdate offer(Map<String, dynamic> body) =>
    ZunoUpdate.parse(body, packageName: zunoAtlasPackage, installed: installed);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  if (kIsPlayBuild) return;
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  setUp(() {
    AppPlatform.configureZuno(isAndroidHandset: true);
    SharedPreferences.setMockInitialValues({});
  });
  Future<void> start(WidgetTester tester, Future<ZunoUpdate> Function() read,
      {Stream<List<ConnectivityResult>>? network,
      Future<ZunoSpace?> Function()? storage}) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    GoogleFonts.config.allowRuntimeFetching = false;
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('fr'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      home: TvZunoUpdateGate(
          read: read,
          network: network,
          storage: storage == null ? null : (_) => storage(),
          child: Scaffold(
              body: Builder(
                  builder: (context) => TextButton(
                      onPressed: () => TvZunoUpdateGate.check(context),
                      child: const Text('Vérifier'))))),
    ));
    await tester.pumpAndSettle();
  }

  testWidgets('panne au démarrage puis contrôle manuel et refus facultatif',
      (tester) async {
    var calls = 0;
    await start(tester,
        () async => ++calls == 1 ? ZunoUpdate.unavailable : offer(release()));
    expect(find.text('Plus tard · 24 h'), findsNothing);
    await tester.tap(find.text('Vérifier'));
    await tester.pumpAndSettle();
    expect(find.text('Correctifs de lecture'), findsOneWidget);
    await tester.tap(find.text('Plus tard · 24 h'));
    await tester.pumpAndSettle();
    expect(find.text('Correctifs de lecture'), findsNothing);
    expect(calls, 2);
    expect(tester.takeException(), isNull);
  });

  testWidgets('obligation et retrait de la version avant installation',
      (tester) async {
    var calls = 0;
    await start(
        tester,
        () async => ++calls == 1
            ? offer(release(mandatory: true))
            : ZunoUpdate.current);
    expect(find.text('Quitter'), findsOneWidget);
    expect(find.text('Plus tard · 24 h'), findsNothing);
    await tester.tap(find.text('Télécharger maintenant'));
    await tester.pumpAndSettle();
    expect(find.text('Quitter'), findsNothing);
    expect(calls, 2);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'plus tard persiste au redémarrage, la recherche manuelle reste disponible',
      (tester) async {
    await start(tester, () async => offer(release()));
    expect(find.text('APK · 118 Mo'), findsOneWidget);
    await tester.tap(find.text('Plus tard · 24 h'));
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox.shrink());
    await start(tester, () async => offer(release()));
    expect(find.text('Plus tard · 24 h'), findsNothing);
    await tester.tap(find.text('Vérifier'));
    await tester.pumpAndSettle();
    expect(find.text('Plus tard · 24 h'), findsOneWidget);
  });

  testWidgets(
      'espace insuffisant avant transfert, nouvelle mesure à chaque essai',
      (tester) async {
    var checks = 0;
    await start(tester, () async => offer(release()), storage: () async {
      checks++;
      return ZunoSpace(checks * 1024 * 1024, 354 * 1024 * 1024);
    });
    await tester.tap(find.text('Télécharger maintenant'));
    await tester.pumpAndSettle();
    expect(
        find.textContaining('1 Mo libres, 354 Mo nécessaires'), findsOneWidget);
    await tester.tap(find.text('Réessayer'));
    await tester.pumpAndSettle();
    expect(find.textContaining('2 Mo libres'), findsOneWidget);
    expect(checks, 2);
  });

  testWidgets(
      'panne persistante, deux reprises puis retour réseau sans doublon',
      (tester) async {
    final network =
        StreamController<List<ConnectivityResult>>.broadcast(sync: true);
    var calls = 0;
    await start(tester,
        () async => ++calls < 4 ? ZunoUpdate.unavailable : offer(release()),
        network: network.stream);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump(const Duration(seconds: 30));
    await tester.pump(const Duration(minutes: 5));
    expect(calls, 3);
    network.add([ConnectivityResult.none]);
    network.add([ConnectivityResult.wifi]);
    network.add([ConnectivityResult.wifi]);
    await tester.pumpAndSettle();
    expect(calls, 4);
    expect(find.text('Plus tard · 24 h'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
    unawaited(network.close());
  });

  testWidgets('obligation levée hors ligne et après retrait sans boucle',
      (tester) async {
    final network =
        StreamController<List<ConnectivityResult>>.broadcast(sync: true);
    var calls = 0;
    await start(
        tester,
        () async =>
            ++calls < 3 ? offer(release(mandatory: true)) : ZunoUpdate.current,
        network: network.stream);
    expect(find.text('Quitter'), findsOneWidget);
    network.add([ConnectivityResult.none]);
    await tester.pumpAndSettle();
    expect(find.text('Quitter'), findsNothing);
    network.add([ConnectivityResult.wifi]);
    await tester.pumpAndSettle();
    expect(find.text('Quitter'), findsOneWidget);
    await tester.pump(const Duration(minutes: 1));
    await tester.pumpAndSettle();
    expect(find.text('Quitter'), findsNothing);
    await tester.pump(const Duration(minutes: 5));
    expect(calls, 3);
    await tester.pumpWidget(const SizedBox.shrink());
    unawaited(network.close());
  });
}
