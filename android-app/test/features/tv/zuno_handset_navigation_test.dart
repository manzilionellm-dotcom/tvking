import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/device/domain/device_identity_seed.dart';
import 'package:tv_king/features/pricing/presentation/handset_commerce_gate.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/features/tv/presentation/zuno_handset_navigation.dart';

void main() {
  testWidgets('ouvrir un film conserve la navigation pendant la rotation du téléphone',
      (tester) async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(400, 800);
    addTearDown(tester.view.reset);
    final observer = ZunoHandsetNavigation();
    final key = GlobalKey<NavigatorState>();
    final transport = MockClient((_) async => http.Response('', 503));
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform, (_) async => null,
    );
    try {
      await http.runWithClient(() async {
        // Même hiérarchie que TvApp, y compris la porte d'accès réelle après
        // prepare.py --edition handset : elle masque son enfant le temps de
        // relire les préférences. La recréer fait donc perdre la route ouverte.
        await tester.pumpWidget(MaterialApp(
          navigatorKey: key,
          navigatorObservers: <NavigatorObserver>[observer],
          builder: (context, navigator) => ValueListenableBuilder<bool>(
            valueListenable: observer.legacyPage,
            child: HandsetCommerceGate(child: navigator!),
            builder: (context, legacy, page) =>
                ZunoHandsetViewport(legacyPage: legacy, child: page!),
          ),
          home: const Scaffold(body: Text('Accueil témoin')),
        ));
        await tester.pumpAndSettle();
        final navigator = key.currentState!;
        navigator.push<void>(MaterialPageRoute<void>(
          builder: (_) => const Scaffold(body: Text('Film témoin')),
        ));
        await tester.pumpAndSettle();
        expect(key.currentState, same(navigator));
        expect(find.text('Film témoin'), findsOneWidget);
        expect(observer.legacyPage.value, isTrue);

        // La fenêtre change après la demande Android; le clavier peut ensuite
        // apparaître sans remplacer le catalogue ou le lecteur déjà monté.
        tester.view.physicalSize = const Size(800, 400);
        await tester.pumpAndSettle();
        expect(key.currentState, same(navigator));
        expect(find.text('Film témoin'), findsOneWidget);
        tester.view.physicalSize = const Size(400, 800);
        tester.view.viewInsets = const FakeViewPadding(bottom: 340);
        await tester.pumpAndSettle();
        expect(key.currentState, same(navigator));
        expect(find.text('Film témoin'), findsOneWidget);
        navigator.pop();
        await tester.pumpAndSettle();
        expect(find.text('Accueil témoin'), findsOneWidget);
      }, () => transport);
    } finally {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      observer.dispose();
      transport.close();
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform, null,
      );
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  test('le téléphone garde la graine de son activation ZUNO', () {
    expect(deviceIdentitySeed('fixture', edition: 'handset'),
        deviceIdentitySeed('fixture', edition: 'auto'));
  });

  testWidgets('l’accueil tactile respecte la taille du texte, la largeur et le clavier',
      (tester) async {
    const source = MediaQueryData(
      size: Size(320, 640),
      viewInsets: EdgeInsets.only(bottom: 172),
      textScaler: TextScaler.linear(2),
    );
    late MediaQueryData result;
    await tester.pumpWidget(MediaQuery(
      data: source,
      child: TvScaledViewport(
        usePhysicalSize: true,
        child: Builder(builder: (context) {
          result = MediaQuery.of(context);
          return const SizedBox.expand();
        }),
      ),
    ));
    expect(result.size, source.size);
    expect(result.viewInsets, source.viewInsets);
    expect(result.textScaler.scale(14), 28);
  });

  testWidgets('Android garde le portrait : la page large et le clavier ne se couvrent pas', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(400, 800);
    tester.view.viewInsets = const FakeViewPadding(bottom: 340);
    addTearDown(tester.view.reset);
    late Size logicalSize;
    const input = ValueKey<String>('legacy-input');
    await tester.pumpWidget(MaterialApp(
      home: ZunoHandsetViewport(
        legacyPage: true,
        child: Builder(builder: (context) {
          logicalSize = MediaQuery.sizeOf(context);
          return const SizedBox.expand(key: input);
        }),
      ),
    ));
    expect(logicalSize.width, 1280);
    expect(logicalSize.height, closeTo(720, 0.01));
    expect(tester.getRect(find.byKey(input)).bottom, lessThanOrEqualTo(460));
  });

  Future<({NavigatorState navigator, ZunoHandsetNavigation observer, List<Object?> calls})>
      openHome(WidgetTester tester) async {
    final observer = ZunoHandsetNavigation();
    final key = GlobalKey<NavigatorState>();
    final orientations = <Object?>[];
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'SystemChrome.setPreferredOrientations') {
        orientations.add(call.arguments);
      }
      return null;
    });
    addTearDown(() {
      messenger.setMockMethodCallHandler(SystemChannels.platform, null);
      observer.dispose();
    });
    await tester.pumpWidget(MaterialApp(
      navigatorKey: key,
      navigatorObservers: <NavigatorObserver>[observer],
      home: const SizedBox(),
    ));
    return (navigator: key.currentState!, observer: observer, calls: orientations);
  }

  testWidgets('les routes larges gardent le paysage ; Retour restitue les orientations de l’accueil',
      (tester) async {
    final host = await openHome(tester);
    final navigator = host.navigator;
    final observer = host.observer;
    final orientations = host.calls;
    navigator.push<void>(
      MaterialPageRoute<void>(builder: (_) => const Scaffold(body: SizedBox())),
    );
    await tester.pumpAndSettle();
    expect(observer.legacyPage.value, isTrue);
    final landscape = zunoLegacyOrientations.map((o) => o.toString()).toList();
    final home = zunoHandsetOrientations.map((o) => o.toString()).toList();
    expect(orientations, <Object?>[landscape]);

    showDialog<void>(
      context: navigator.context,
      builder: (_) => const AlertDialog(content: Text('dialog')),
    );
    await tester.pumpAndSettle();
    navigator.pop();
    await tester.pumpAndSettle();
    expect(observer.legacyPage.value, isTrue);
    expect(orientations, <Object?>[landscape]);

    navigator.pop();
    await tester.pumpAndSettle();
    expect(observer.legacyPage.value, isFalse);
    expect(orientations, <Object?>[landscape, home]);
  });

  for (final honorsPortrait in <bool>[true, false]) {
    final outcome = honorsPortrait ? 'portrait rendu' : 'rotation refusée';
    testWidgets('Retour depuis le paysage forcé : $outcome puis rotation utilisateur',
        (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(360, 800);
      addTearDown(tester.view.reset);
      final host = await openHome(tester);
      host.navigator.push<void>(
        MaterialPageRoute<void>(builder: (_) => const SizedBox()),
      );
      await tester.pumpAndSettle();
      tester.view.physicalSize = const Size(800, 360);
      await tester.pump();
      host.navigator.pop();
      await tester.pumpAndSettle();
      final landscape = zunoLegacyOrientations.map((o) => o.toString()).toList();
      final portrait = <String>[DeviceOrientation.portraitUp.toString()];
      final user = zunoHandsetOrientations.map((o) => o.toString()).toList();
      expect(host.calls, <Object?>[landscape, portrait]);
      if (honorsPortrait) {
        tester.view.physicalSize = const Size(360, 800);
        await tester.pump();
      } else {
        // Une fenêtre qui ne peut pas tourner ne reste jamais verrouillée.
        await tester.pump(const Duration(seconds: 4));
      }
      expect(host.calls, <Object?>[landscape, portrait, user]);
      expect(host.observer.legacyPage.value, isFalse);
    });
  }
}
