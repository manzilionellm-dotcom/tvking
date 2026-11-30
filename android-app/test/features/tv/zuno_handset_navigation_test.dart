import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/device/domain/device_identity_seed.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/features/tv/presentation/zuno_handset_navigation.dart';

void main() {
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

  testWidgets('les routes larges gardent le paysage ; Retour restitue les orientations de l’accueil',
      (tester) async {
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
    final navigator = key.currentState!;
    navigator.push<void>(
      MaterialPageRoute<void>(builder: (_) => const Scaffold(body: SizedBox())),
    );
    await tester.pumpAndSettle();
    expect(observer.legacyPage.value, isTrue);
    final landscape = zunoLegacyOrientations.map((o) => o.toString()).toList();
    final home = zunoHandsetOrientations.map((o) => o.toString()).toList();
    expect(orientations, <Object?>[landscape]);

    showDialog<void>(
      context: key.currentContext!,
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
}
