import 'dart:async';

import 'package:flutter/material.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:tv_king/features/tv/desktop/desktop_cast_controls.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/cast/data/cast_manager.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/cast/data/cast_transport.dart';
import 'package:tv_king/features/cast/data/stream_probe.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';
import 'package:tv_king/features/cast/presentation/cast_picker_sheet.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

const _salon = CastDevice(
    id: 'salon',
    name: 'Salon',
    kind: CastDeviceKind.chromecast,
    host: '192.0.2.1',
    port: 8009,
    controlUrl: 'mdns://192.0.2.1:8009');
const _cuisine = CastDevice(
    id: 'cuisine',
    name: 'Cuisine',
    kind: CastDeviceKind.chromecast,
    host: '192.0.2.2',
    port: 8009,
    controlUrl: 'mdns://192.0.2.2:8009');
const _chambre = CastDevice(
    id: 'chambre',
    name: 'Chambre',
    kind: CastDeviceKind.dlna,
    host: '192.0.2.3',
    port: 80,
    controlUrl: 'http://192.0.2.3/control');
const _roku = CastDevice(
    id: 'roku',
    name: 'Roku',
    kind: CastDeviceKind.roku,
    host: '192.0.2.4',
    port: 8060,
    controlUrl: 'http://192.0.2.4');
const _url = 'https://test.invalid/movie.mp4';

class _Local extends NativeVideoController {
  final events = <String>[];
  @override
  Future<void> suspendForCast() async {
    events.add('suspend');
  }

  @override
  Future<void> resumeAfterCast() async {
    events.add('resume');
  }
}

class _Receiver implements CastTransport {
  int starts = 0;
  int stops = 0;
  Object? failure;
  Completer<void>? playGate;
  Completer<void>? stopGate;
  @override
  Future<void> playStream(
      {required String streamUrl, String title = '', String? imageUrl}) async {
    starts++;
    await playGate?.future;
    if (failure != null) throw failure!;
  }

  @override
  Future<void> stop() async {
    stops++;
    await stopGate?.future;
  }

  @override
  Future<void> pause() async {}
  @override
  Future<void> resume() async {}
}

// Garde la machine d'état réelle. Seuls le réseau local, la sonde et
// le récepteur sont simulés. Les notifications restent synchrones.
class _Manager extends CastManager {
  _Manager(_Receiver receiver)
      : super.forTesting(
          transportFactory: (_) => receiver,
          probe: (url) async =>
              StreamProbeResult(originalUrl: url, finalUrl: url, success: true),
          timeout: const Duration(seconds: 20),
        );

  bool scanning = false;
  int scans = 0;
  @override
  bool get isDiscovering => scanning;
  @override
  List<CastDevice> get discoveredDevices =>
      const [_salon, _salon, _cuisine, _chambre, _roku];

  @override
  Future<void> startDiscovery(
      {Duration timeout = const Duration(seconds: 5),
      bool keepExisting = true}) async {
    if (isDiscovering || state == CastState.connecting) return;
    scans++;
    scanning = true;
    notifyListeners();
  }

  @override
  void stopDiscovery() {
    if (!scanning) return;
    scanning = false;
    notifyListeners();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const cap = MethodChannel('com.sevenmotion.zuno/cast-capability');
  final variant = TargetPlatformVariant.only(TargetPlatform.android);
  late _Manager manager;
  late _Receiver receiver;

  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    for (final w in [
      FontWeight.w400,
      FontWeight.w500,
      FontWeight.w600,
      FontWeight.w700,
      FontWeight.w800
    ]) {
      GoogleFonts.inter(fontWeight: w);
    }
    await GoogleFonts.pendingFonts();
    SharedPreferences.setMockInitialValues({});
  });
  setUp(() {
    receiver = _Receiver();
    manager = _Manager(receiver);
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
            cap, (call) async => call.method == 'isHandset' ? true : null);
  });
  tearDown(() async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(cap, null);
    await manager.disconnect();
    manager.dispose();
  });

  Future<void> settle(WidgetTester t) async {
    await t.pump();
    await t.pump(const Duration(milliseconds: 400));
    await t.pump();
  }

  Future<void> open(WidgetTester t, {bool global = false}) async {
    await CastPlatform.initializeZuno();
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(854, 393);
    addTearDown(() {
      t.view.resetPhysicalSize();
      t.view.resetDevicePixelRatio();
    });
    await t.pumpWidget(MaterialApp(
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      locale: const Locale('fr'),
      builder: (_, child) => TvScaledViewport(child: child!),
      theme: ThemeData(fontFamily: GoogleFonts.inter().fontFamily),
      home: Scaffold(
          body: ListenableBuilder(
              listenable: manager,
              builder: (context, _) => TextButton(
                  onPressed: () => showModalBottomSheet<void>(
                      context: context,
                      isScrollControlled: true,
                      useSafeArea: true,
                      builder: (_) => CastPickerSheet(
                            manager: manager,
                            manualPlayback: true,
                            live: false,
                            streamUrl: global ? null : _url,
                            title: 'Film',
                            noticeHost: Scaffold.of(context),
                            noticeMessenger: ScaffoldMessenger.of(context),
                          )),
                  child: const Text('Ouvrir')))),
    ));
    await t.tap(find.text('Ouvrir'));
    await settle(t);
  }

  testWidgets(
      'Sélecteur réel, doublons et protocoles, annulation puis réouverture',
      (t) async {
    await open(t, global: true);
    expect(manager.scans, 1);
    expect(find.text('Salon'), findsOneWidget);
    expect(find.text('Cuisine'), findsOneWidget);
    expect(find.text('Chambre'), findsOneWidget);
    expect(find.text('Roku'), findsNothing);
    await t.binding.handlePopRoute();
    await settle(t);
    expect(manager.isDiscovering, isFalse);
    await t.tap(find.text('Ouvrir'));
    await settle(t);
    expect(manager.scans, 2);
    await t.tap(find.text('Salon'));
    await settle(t);
    expect(manager.selectedDevice, _salon);
    expect(manager.hasActiveSession, isFalse);
    expect(receiver.starts, 0);
    expect(t.takeException(), isNull);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);

  testWidgets('Une TV présélectionnée reste activable depuis le film',
      (t) async {
    manager.selectDevice(_salon);
    await open(t);
    expect(find.text('EN COURS'), findsNothing);
    await t.tap(find.text('Salon'));
    await settle(t);
    expect(receiver.starts, 1);
    expect(manager.isCasting, isTrue);
    expect(find.text('Envoi vers Salon'), findsOneWidget);
    expect(find.byType(CastPickerSheet), findsNothing);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);

  for (final failure in [Exception('refus'), StateError('récepteur')]) {
    testWidgets(
        'Nouvel essai immédiat sur la même TV après ${failure.runtimeType}',
        (t) async {
      receiver.failure = failure;
      await open(t);
      await t.tap(find.text('Salon'));
      await settle(t);
      expect(manager.state, CastState.error);
      expect(find.byType(CastPickerSheet), findsNothing);
      expect(find.byType(SnackBar), findsOneWidget);
      await t.tap(find.text('Ouvrir'));
      await settle(t);
      expect(find.text('EN COURS'), findsNothing);
      expect(find.text('Salon'), findsOneWidget);
      expect(find.byType(CastPickerSheet), findsOneWidget);
      receiver.failure = null;
      await t.tap(find.text('Salon'));
      await settle(t);
      expect(receiver.starts, 2);
      expect(manager.isCasting, isTrue);
      expect(find.byType(CastPickerSheet), findsNothing);
      await t.pumpWidget(const SizedBox());
    }, variant: variant);
  }

  for (final live in [false, true]) {
    testWidgets(
        'Plein écran sans Scaffold, échec et reprise du téléphone, live=$live',
        (t) async {
      await CastPlatform.initializeZuno();
      final local = _Local();
      addTearDown(local.dispose);
      receiver.failure = Exception('refus');
      await t.pumpWidget(MaterialApp(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        locale: const Locale('fr'),
        builder: (_, child) => TvScaledViewport(child: child!),
        theme: ThemeData(fontFamily: GoogleFonts.inter().fontFamily),
        home: Material(
            child: Center(
                child: DesktopCastControls(
          manager: manager,
          controller: local,
          streamUrl: live ? 'https://test.invalid/live.ts' : _url,
          title: live ? 'Direct' : 'Film',
          live: live,
          picker: (context, {required streamUrl, required title, imageUrl}) =>
              showModalBottomSheet<void>(
            context: context,
            isScrollControlled: true,
            useSafeArea: true,
            builder: (_) => CastPickerSheet(
                manager: manager,
                streamUrl: streamUrl,
                title: title,
                live: live),
          ),
        ))),
      ));
      await t.tap(find.byIcon(Icons.cast));
      await settle(t);
      expect(local.events, ['suspend']);
      await t.tap(find.text('Salon'));
      await settle(t);
      expect(find.byType(CastPickerSheet), findsNothing);
      expect(find.byType(Scaffold), findsNothing);
      expect(manager.hasActiveSession, isFalse);
      expect(local.events, ['suspend', 'resume']);
      expect(find.textContaining(RegExp('Cast failed|cast a échoué')),
          findsOneWidget);
      await t.pump(const Duration(seconds: 4));
      expect(find.textContaining(RegExp('Cast failed|cast a échoué')),
          findsNothing);
      receiver.failure = null;
      await t.tap(find.byIcon(Icons.cast));
      await settle(t);
      await t.tap(find.text('Salon'));
      await settle(t);
      expect(receiver.starts, 2);
      expect(manager.isCasting, isTrue);
      expect(local.events, ['suspend', 'resume', 'suspend']);
      await t.pumpWidget(const SizedBox());
    }, variant: variant);
  }

  testWidgets('Deux appuis avant la frame puis autre TV pendant le chargement',
      (t) async {
    receiver.playGate = Completer<void>();
    await open(t);
    await t.tap(find.text('Salon'));
    await t.tap(find.text('Salon'));
    await settle(t);
    await t.tap(find.text('Cuisine'));
    await t.pump();
    expect(receiver.starts, 1);
    expect(manager.state, CastState.connecting);
    receiver.playGate!.complete();
    await settle(t);
    expect(manager.device, _salon);
    expect(find.text('Envoi vers Salon'), findsOneWidget);
    expect(find.text('Ouvrir'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);

  testWidgets('Stop pendant un envoi, réponse tardive ignorée et nouvel essai',
      (t) async {
    receiver.playGate = Completer<void>();
    await open(t);
    await t.tap(find.text('Salon'));
    await settle(t);
    await t.tap(find.byIcon(Icons.stop_circle_outlined));
    await settle(t);
    expect(manager.hasActiveSession, isFalse);
    expect(receiver.stops, 1);
    receiver.playGate!.complete();
    await settle(t);
    expect(manager.hasActiveSession, isFalse);
    expect(find.text('Envoi vers Salon'), findsNothing);
    expect(find.byType(CastPickerSheet), findsOneWidget);
    await t.tap(find.text('Cuisine'));
    await settle(t);
    expect(manager.device, _cuisine);
    expect(manager.isCasting, isTrue);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);

  testWidgets(
      'Une autre session remplace la tentative en attente sans faux succès',
      (t) async {
    final delayed = Completer<void>();
    receiver.playGate = delayed;
    await open(t);
    await t.tap(find.text('Salon'));
    await settle(t);
    receiver.playGate = null;
    await manager.castTo(_cuisine, streamUrl: _url, title: 'Film B');
    delayed.complete();
    await settle(t);
    expect(manager.device, _cuisine);
    expect(manager.currentTitle, 'Film B');
    expect(find.text('Envoi vers Salon'), findsNothing);
    expect(find.byType(CastPickerSheet), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);

  testWidgets('Retour pendant le changement de TV, aucun départ tardif',
      (t) async {
    await manager.castTo(_salon, streamUrl: _url, title: 'Film');
    receiver.stopGate = Completer<void>();
    await open(t);
    await t.tap(find.text('Cuisine'));
    await t.pump();
    expect(receiver.stops, 1);
    await t.binding.handlePopRoute();
    receiver.stopGate!.complete();
    await settle(t);
    expect(receiver.starts, 1);
    expect(manager.hasActiveSession, isFalse);
    expect(find.text('Ouvrir'), findsOneWidget);
    expect(find.byType(CastPickerSheet), findsNothing);
    await t.pumpWidget(const SizedBox());
  }, variant: variant);
}
