import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';
import 'package:tv_king/features/tv/presentation/zuno_atlas.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

/// Les scénarios simulent volontairement une MAC ou un ancien code en cache
/// pendant un refus. Le rendu doit rester prudent même dans cette transition.
class _Fixture extends ChangeNotifier implements ZunoPairing {
  @override
  final access = ValueNotifier(ZunoAccess.inherit);
  @override
  String mac = 'MK:01:23:45:67:89';
  @override
  String code = '0000123';
  @override
  int seconds = 600;
  @override
  bool identityConflict = false;
  @override
  bool unauthorized = false;
  @override
  bool registered = false;
  @override
  bool offline = false;
  @override
  bool consumed = false;
  @override
  bool importing = false;
  @override
  bool importPending = false;
  @override
  bool importComplete = false;
  @override
  bool importFailed = false;
  @override
  bool canRequestCode = false;
  @override
  DateTime? until;
  int watchers = 0;
  int retries = 0;
  int requests = 0;
  @override
  void watch(bool visible) => watchers += visible ? 1 : -1;
  @override
  void retry() => retries++;
  @override
  void requestCode() => requests++;
  void update() => notifyListeners();
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  const locale = Locale('fr');
  late _Fixture state;
  late AppLocalizations words;
  setUp(() async {
    state = _Fixture();
    words = await AppLocalizations.delegate.load(locale);
  });
  Future<void> open(WidgetTester tester, {Locale language = locale}) async {
    await tester.pumpWidget(MaterialApp(
        locale: language,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        home: Scaffold(
            body: Center(child: ZunoActivationButton(pairing: state)))));
    await tester.pump();
    expect(state.watchers, 1);
    await tester.tap(find.byType(ZunoActivationButton));
    await tester.pumpAndSettle();
    expect(state.watchers, 2);
  }

  Finder card(String text) =>
      find.descendant(of: find.byType(Dialog), matching: find.text(text));

  testWidgets('enregistrement, 409 et 401 masquent les identifiants en cache',
      (tester) async {
    await open(tester);
    expect(card(words.tvChecking), findsOneWidget);
    expect(find.text(state.code), findsNothing);
    expect(find.textContaining(state.mac), findsNothing);
    expect(find.byIcon(Icons.copy_rounded), findsNothing);
    state
      ..registered = true
      ..identityConflict = true
      ..offline = true
      ..update();
    await tester.pump();
    expect(card(words.zunoMacConflict), findsOneWidget);
    expect(find.text(state.code), findsNothing);
    expect(find.textContaining(state.mac), findsNothing);
    expect(find.byIcon(Icons.copy_rounded), findsNothing);
    await tester.tap(card(words.tvRetry));
    expect(state.retries, 1);
    expect(state.requests, 0);
    state
      ..identityConflict = false
      ..unauthorized = true
      ..update();
    await tester.pump();
    expect(card(words.zunoDeviceRejected), findsOneWidget);
    expect(find.text(state.code), findsNothing);
    expect(find.textContaining(state.mac), findsNothing);
  });
  for (final code in ['000123', '0000123']) {
    testWidgets(
        'les zéros de $code survivent à la vérification et à la coupure',
        (tester) async {
      state
        ..registered = true
        ..code = code;
      await open(tester);
      expect(card(code), findsOneWidget);
      expect(card('10:00'), findsOneWidget);
      expect(card('MAC  ${state.mac}'), findsOneWidget);
      await tester.tap(card(words.tvRefreshStatus));
      expect(state.retries, 1);
      expect(state.requests, 0);
      state
        ..offline = true
        ..seconds = 2
        ..update();
      await tester.pump();
      expect(card(code), findsOneWidget);
      expect(card('0:02'), findsOneWidget);
      expect(card(words.tvChannelNetworkHelp), findsOneWidget);
      state
        ..seconds = 0
        ..update();
      await tester.pump();
      expect(find.text(code), findsNothing);
      expect(card(words.tvRemoteNewCode), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
      expect(state.watchers, 0);
    });
  }
  testWidgets(
      'licence, réception, import, erreur, nouvel essai et confirmation',
      (tester) async {
    state
      ..registered = true
      ..consumed = true
      ..canRequestCode = true;
    state.access.value = ZunoAccess.paid;
    await open(tester);
    expect(card(words.subActiveTitle), findsOneWidget);
    expect(card(words.tvChannelWaitingTitle), findsOneWidget);
    expect(find.text(state.code), findsNothing);
    expect(find.text(words.activationSuccess), findsNothing);
    await tester.tap(card(words.tvRefreshStatus));
    expect(state.requests, 0);
    await tester.tap(card(words.tvRemoteNewCode));
    expect(state.requests, 1);
    state
      ..canRequestCode = false
      ..importPending = true
      ..update();
    await tester.pump();
    expect(card(words.zunoListPending), findsOneWidget);
    expect(card(words.tvRemoteNewCode), findsNothing);
    state
      ..importing = true
      ..update();
    await tester.pump();
    expect(card(words.tvChannelLoadingTitle), findsOneWidget);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    state
      ..importing = false
      ..importFailed = true
      ..update();
    await tester.pump();
    expect(card(words.tvChannelSourceFailedTitle), findsOneWidget);
    expect(find.text(words.zunoListImported), findsNothing);
    await tester.tap(card(words.tvRetry));
    expect(state.retries, 2);
    expect(state.requests, 1);
    state
      ..importFailed = false
      ..importPending = false
      ..importComplete = true
      ..update();
    await tester.pump();
    expect(card(words.zunoListImported), findsOneWidget);
    expect(find.text(state.code), findsNothing);
    expect(find.text(words.activationSuccess), findsNothing);
  });
  testWidgets(
      'petit écran en arabe, le code conserve son sens et tous ses chiffres',
      (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(320, 480);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    state.registered = true;
    await open(tester, language: const Locale('ar'));
    expect(
        tester.widget<Text>(card(state.code)).textDirection, TextDirection.ltr);
    state
      ..identityConflict = true
      ..update();
    await tester.pump();
    final ar = await AppLocalizations.delegate.load(const Locale('ar'));
    expect(card(ar.zunoMacConflict), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
