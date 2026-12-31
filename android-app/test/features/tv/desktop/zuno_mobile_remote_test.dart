// Le transport, les réponses Cast et la commande système Accueil sont simulés.
// Aucun flux, numéro d'appareil ni accès réseau pendant ces tests.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/cast/data/cast_manager.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/cast/data/google_cast_api.dart';
import 'package:tv_king/features/cast/data/stream_probe.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';
import 'package:tv_king/features/tv/desktop/desktop_cast_controls.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';
import '../fixtures/ahem_fonts.dart';
import 'zuno_mobile_cast_controls_test.dart' show LocalPlayer, Receiver;

const one = Channel(
    id: 'duo',
    name: 'France 2',
    category: 'France',
    streamUrl: 'https://test.invalid/2',
    isLive: true);
const two = Channel(
    id: 'duo',
    name: 'France 24',
    category: 'Actualités',
    streamUrl: 'https://test.invalid/24',
    isLive: true);
const movie = Channel(
    id: 'vod',
    name: 'Cinéma',
    category: 'Film',
    streamUrl: 'https://test.invalid/film',
    isLive: false);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  const handset = MethodChannel('com.sevenmotion.zuno/cast-capability');
  const pip = MethodChannel('com.sevenmotion.zuno/pip');
  const sdk = MethodChannel('com.manzilionellm.tvking/cast');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const device = CastDevice(
      id: 'fake',
      name: 'Salon',
      kind: CastDeviceKind.googleCast,
      host: '192.0.2.1',
      port: 8009,
      controlUrl: 'http://192.0.2.1');
  late List<String> events;
  late Receiver receiver;
  late LocalPlayer local;
  late CastManager manager;
  late bool allowed;
  setUp(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    events = [];
    receiver = Receiver(events);
    local = LocalPlayer(events);
    allowed = true;
    manager = CastManager.forTesting(
        transportFactory: (_) => receiver,
        probe: (url) async =>
            StreamProbeResult(originalUrl: url, finalUrl: url, success: true));
    messenger.setMockMethodCallHandler(handset, (_) async => true);
    messenger.setMockMethodCallHandler(pip, (call) async {
      events.add(call.method);
      return true;
    });
    messenger.setMockMethodCallHandler(sdk, (_) async => true);
  });
  tearDown(() async {
    await manager.disconnect();
    manager.dispose();
    local.dispose();
    for (final channel in [handset, pip, sdk]) {
      messenger.setMockMethodCallHandler(channel, null);
    }
  });

  Future<void> start(WidgetTester tester, {bool live = true}) async {
    await CastPlatform.initializeZuno();
    tester.view.physicalSize = const Size(640, 320);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await manager.castTo(device,
        streamUrl: one.streamUrl, title: one.name, live: live);
    await tester.pumpWidget(MaterialApp(
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      locale: const Locale('fr'),
      home: Scaffold(
          body: DesktopCastControls(
              showRemote: true,
              controller: local,
              manager: manager,
              streamUrl: one.streamUrl,
              title: one.name,
              live: live,
              channels: const [one, two, movie],
              initialChannel: one,
              mayCast: (_) => allowed)),
    ));
    await tester.pumpAndSettle();
  }

  testWidgets(
      'Accueil, catégorie puis chaîne sans reprise locale ni deuxième envoi',
      (tester) async {
    await start(tester);
    await tester.tap(find.byKey(const ValueKey('cast-remote-home')));
    await tester.pumpAndSettle();
    expect(events, ['remote-play', 'local-stop', 'castHome']);
    await tester.tap(find.byKey(const ValueKey('cast-channels')));
    await tester.pumpAndSettle();
    expect(find.text('France 2'), findsOneWidget);
    expect(find.text('France 24'), findsNothing);
    expect(find.text('Cinéma'), findsNothing);
    await tester.tap(find.text('Actualités'));
    await tester.pumpAndSettle();
    await tester.drag(find.text('France 24'), const Offset(0, -90));
    await tester.pumpAndSettle();
    allowed = false;
    await tester.tap(find.text('France 24'));
    await tester.pumpAndSettle();
    expect(receiver.urls, [one.streamUrl]);
    allowed = true;
    await tester.tap(find.text('France 24'));
    await tester.tap(find.text('France 24'));
    await tester.pumpAndSettle();
    expect(receiver.urls, [one.streamUrl, two.streamUrl]);
    expect(manager.currentCastChannel, same(two));
    expect(events, isNot(contains('local-resume')));
    await tester.tap(find.byIcon(Icons.home_rounded));
    await tester.pumpAndSettle();
    expect(events.last, 'castHome');
    await tester.tap(find.byIcon(Icons.arrow_back_rounded));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('cast-remote-play')));
    await tester.pumpAndSettle();
    expect(events.last, 'remote-pause');
    await tester.tap(find.byKey(const ValueKey('cast-remote-stop')));
    await tester.pumpAndSettle();
    expect(events.sublist(events.length - 2), ['remote-stop', 'local-resume']);
    await tester.pumpWidget(const SizedBox());
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets('VOD, Accueil conserve la session sans proposer les chaînes',
      (tester) async {
    await start(tester, live: false);
    expect(find.byKey(const ValueKey('cast-channels')), findsNothing);
    await tester.tap(find.byIcon(Icons.home_rounded));
    await tester.pumpAndSettle();
    expect(manager.isCasting, isTrue);
    expect(events.last, 'castHome');
    await tester.pumpWidget(const SizedBox());
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets(
      'reprise unique après 15 s, jamais après le retrait des droits, un ancien flux ou une pause',
      (tester) async {
    await start(tester);
    final api = GoogleCastApi.instance;
    await api.loadMedia(streamUrl: one.streamUrl, title: one.name);
    Future<void> signal(String state, {String? loadId}) async {
      await messenger.handlePlatformMessage(
          sdk.name,
          const StandardMethodCodec()
              .encodeMethodCall(MethodCall('onMediaStateChanged', {
            'playerState': state,
            'loadId': loadId ?? api.currentLoadId,
          })),
          (_) {});
      await tester.pump();
    }

    await signal('buffering', loadId: 'ancien');
    await tester.pump(const Duration(seconds: 16));
    expect(receiver.urls, [one.streamUrl]);
    await signal('buffering');
    await signal('paused');
    await tester.pump(const Duration(seconds: 16));
    expect(receiver.urls, [one.streamUrl]);
    allowed = false;
    await signal('buffering');
    await tester.pump(const Duration(seconds: 16));
    expect(receiver.urls, [one.streamUrl]);
    allowed = true;
    await signal('buffering');
    await tester.pump(const Duration(seconds: 14));
    expect(receiver.urls, [one.streamUrl]);
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(receiver.urls, [one.streamUrl, one.streamUrl]);
    await signal('buffering');
    await tester.pump(const Duration(seconds: 30));
    expect(receiver.urls, hasLength(2));
    expect(events, isNot(contains('local-resume')));
    await tester.pumpWidget(const SizedBox());
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  for (final blocked in [ZunoAccess.paused, ZunoAccess.expired]) {
    testWidgets('Atlas coupe une session persistante pendant $blocked',
        (tester) async {
      final access = ZunoPairing.instance.access;
      addTearDown(() => access.value = ZunoAccess.inherit);
      await start(tester);
      await tester.pumpWidget(const SizedBox());
      expect(manager.isCasting, isTrue);
      access.value = blocked;
      await tester.pump();
      expect(manager.isCasting, isFalse);
      expect(events.last, 'remote-stop');
      expect(manager.mayResumeLocalAfterCast, isFalse);
      await expectLater(
          manager.castTo(device,
              streamUrl: one.streamUrl, title: one.name, live: true),
          throwsStateError);
      expect(receiver.urls, [one.streamUrl]);
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }
}
