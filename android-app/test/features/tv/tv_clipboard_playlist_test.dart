import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/playlists/data/remote_source_repository.dart';
import 'package:tv_king/features/playlists/domain/open_source_input.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/playlists/data/clipboard_import_failure.dart';
import 'package:tv_king/features/tv/presentation/tv_clipboard_auto_import.dart';
import 'package:tv_king/features/tv/presentation/tv_source_entry_form.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const m3u = 'https://example.invalid:8080/f.M3U?next=https://a.invalid/&k=X%2bY&username=one&password=two';
  const httpM3u = 'http://example.invalid:8080/f.M3U?next=https://a.invalid/&k=X%2bY&username=one&password=two';

  test('seul le schéma extérieur du fichier est remplacé', () {
    expect(OpenSourceInput.clipboardPlaylist('  $m3u  ')!.m3uUrl, httpM3u);
    expect(OpenSourceInput.clipboardPlaylist(httpM3u)!.m3uUrl, httpM3u);
    final xtream = OpenSourceInput.clipboardPlaylist(
      'HTTPS://[::1]:8081/panel/player_api.php?username=u%2B1&password=P%2Fs');
    expect(xtream!.serverUrl, 'http://[::1]:8081/panel');
    expect(xtream.username, 'u+1');
    expect(xtream.password, 'P/s');
  });

  test('get.php M3U explicite conserve les paramètres et ne dépend pas de Xtream', () {
    for (final params in <String>[
      'token=Q%2B007&type=m3u',
      'username=qa&password=p%2Bs&type=m3u_plus&output=ts&token=a%2Fb',
    ]) {
      final addr = 'example.invalid/get.php?$params';
      final draft = OpenSourceInput.clipboardPlaylist('https://$addr');
      expect(draft!.kind, OpenSourceKind.m3u);
      expect(draft.m3uUrl, 'http://$addr');
    }
    final api = OpenSourceInput.clipboardPlaylist(
      'https://example.invalid/player_api.php?username=qa&password=test&type=m3u');
    expect(api!.kind, OpenSourceKind.xtream);
  });

  testWidgets('un nouvel essai garde le lien get.php M3U approuvé après un refus', (tester) async {
    GoogleFonts.config.allowRuntimeFetching = false;
    RemoteSourceRepository.resetImportQueueForTesting();
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1280, 900);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    final requests = <OpenSourceDraft>[];
    const original = 'https://example.invalid/get.php?username=test&password=a%2Bb&type=m3u_plus&output=ts';
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: Scaffold(body: SingleChildScrollView(child: TvSourceEntryForm(
        readClipboardForTesting: () async => original,
        submitForTesting: (draft, _) async {
          requests.add(draft);
          if (requests.length == 1) throw StateError('refus du fournisseur');
        },
      ))),
    ));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('tv-source-paste')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('tv-source-error')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('tv-source-submit')));
    await tester.pumpAndSettle();
    expect(requests, hasLength(2));
    for (final request in requests) {
      expect(request.kind, OpenSourceKind.m3u);
      expect(request.m3uUrl, original.replaceFirst('https:', 'http:'));
    }
  });

  test('aucun texte, page ordinaire, lien incomplet ou invalide proposé', () {
    for (final raw in <String?>[null, '', 'chat', 'https://example.invalid',
      'https://example.invalid/?username=one&password=secret',
      'https://example.invalid/get.php?username=one',
      'copié https://example.invalid/ok.m3u', 'ftp://example.invalid/ok.m3u',
      'https://host.invalid:99999/test.m3u', 'https://a.invalid/l.m3u\ntexte']) {
      expect(OpenSourceInput.clipboardPlaylist(raw), isNull, reason: raw);
    }
  });

  Future<void> flush(WidgetTester t) async {
    for (var i = 0; i < 8; i++) { await t.pump(const Duration(milliseconds: 40)); }
  }

  Future<void> setup(WidgetTester t, Future<bool> Function() source,
      Future<void> Function(OpenSourceDraft, String) submit, Future<String?> Function() clipboard,
      {bool manualEntry = false, bool inlineForm = false,
       Widget? child, VoidCallback? manual, VoidCallback? added}) async {
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method != 'Clipboard.getData') return null;
      return <String, String?>{'text': await clipboard()};
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await t.pumpWidget(MaterialApp(
      locale: const Locale('fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: TvClipboardAutoImport(
        hasSource: source, importSource: submit, manualEntry: manualEntry, inlineForm: inlineForm,
        onManual: manual, onAdded: added,
        child: child ?? const Material(child: Column(children: [
          Text('Entrée normale'),
          TextField(decoration: InputDecoration(hintText: 'Identifiant de démonstration')),
        ])),
      ),
    ));
    await flush(t);
  }

  Future<void> resume(WidgetTester t) async {
    for (final state in const [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      t.binding.handleAppLifecycleStateChanged(state);
      await t.pump();
    }
    await flush(t);
  }

  testWidgets('un lien reconnu se connecte sans geste ni formulaire, même après reprise et redémarrage', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    final requests = <OpenSourceDraft>[];
    final done = Completer<void>();
    Future<void> send(OpenSourceDraft d, String _) {
      requests.add(d);
      return done.future;
    }
    await setup(t, () async => false, send, () async => m3u);
    expect(requests.single.m3uUrl, httpM3u);
    expect(find.text('Entrée normale'), findsNothing);
    expect(find.byType(TextField), findsNothing);
    expect(find.textContaining('example.invalid'), findsNothing);
    expect(find.textContaining('X%2bY'), findsNothing);
    expect(find.byType(FilledButton), findsNothing);
    await resume(t);
    expect(requests, hasLength(1));
    done.complete();
    await flush(t);
    expect(find.text('Entrée normale'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
    await setup(t, () async => false, send, () async => m3u);
    expect(requests, hasLength(1));
    final prefs = await SharedPreferences.getInstance();
    for (final key in prefs.getKeys()) {
      expect(prefs.get(key).toString(), isNot(contains('example.invalid')));
    }
  });

  testWidgets('le refus reste privé et demande une seule relance volontaire', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var attempts = 0;
    Future<void> send(OpenSourceDraft d, String _) async {
      if (++attempts == 1) throw const ClipboardImportFailure(ClipboardImportReason.accessDenied);
    }
    await setup(t, () async => false, send, () async => m3u);
    expect(attempts, 1);
    expect(find.text("Cette liste est refusée"), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    expect(find.textContaining('example.invalid'), findsNothing);
    await resume(t);
    expect(attempts, 1);
    await t.pumpWidget(const SizedBox());
    await setup(t, () async => false, send, () async => m3u);
    expect(attempts, 1);
    final retry = t.widget<FilledButton>(find.byType(FilledButton)).onPressed!;
    retry(); retry();
    await flush(t);
    expect(attempts, 2);
    expect(find.text('Entrée normale'), findsOneWidget);
  });

  testWidgets('une source existante est conservée sans lire le presse-papiers', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var reads = 0;
    var imports = 0;
    await setup(t, () async => true, (d, n) async { imports++; }, () async { reads++; return m3u; });
    await resume(t);
    expect(imports, 0);
    expect(reads, 0);
    expect(find.text('Entrée normale'), findsOneWidget);
  });

  testWidgets('une page manuelle ouverte conserve la saisie puis importe au retour de copie', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var reads = 0;
    var imports = 0;
    var finished = 0;
    await setup(t, () async => false, (d, n) async { imports++; },
        () async { reads++; return m3u; },
        manualEntry: true, added: () { finished++; });
    expect(reads, 0);
    expect(find.text('Entrée normale'), findsOneWidget);
    await resume(t);
    expect(imports, 1);
    expect(finished, 1);
  });

  testWidgets('une source arrivée après lecture empêche tout remplacement', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var reads = 0;
    var imports = 0;
    await setup(t, () async => ++reads > 1, (d, n) async { imports++; }, () async => m3u);
    expect(reads, 2);
    expect(imports, 0);
    expect(find.text('Entrée normale'), findsOneWidget);
  });

  testWidgets('autre méthode ouvre la saisie sans rejouer un lien refusé', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var imports = 0;
    var other = 0;
    await setup(t, () async => false, (d, n) async {
      imports++;
      throw const ClipboardImportFailure(ClipboardImportReason.unreachable);
    }, () async => m3u, manual: () { other++; });
    expect(find.text('Le serveur ne répond pas.'), findsOneWidget);
    await t.tap(find.text('Autre méthode'));
    await flush(t);
    expect(other, 1);
    expect(find.text('Entrée normale'), findsOneWidget);
    await resume(t);
    expect(imports, 1);
    expect(find.text('Le serveur ne répond pas.'), findsNothing);
  });

  testWidgets('le handset préremplit la forme normale pendant la connexion et après une panne', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    GoogleFonts.config.allowRuntimeFetching = false;
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(1000, 900);
    addTearDown(t.view.resetDevicePixelRatio);
    addTearDown(t.view.resetPhysicalSize);
    const raw = 'http://fixture.invalid/get.php?username=qa&password=test&type=m3u_plus&output=ts';
    var attempts = 0;
    final pending = Completer<void>();
    await setup(t, () async => false, (d, n) async {
      attempts++;
      await pending.future;
      throw const ClipboardImportFailure(ClipboardImportReason.unreachable);
    }, () async => raw, inlineForm: true,
       child: const Material(child: SingleChildScrollView(child: TvSourceEntryForm())));
    expect(attempts, 1);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.text('Autre méthode'), findsNothing);
    final field = t.widget<TextField>(find.descendant(
      of: find.byKey(const ValueKey('tv-source-m3u')), matching: find.byType(TextField)));
    expect(field.controller!.text, raw);
    expect(field.obscureText, isTrue);
    pending.complete();
    await flush(t);
    expect(find.text('Le serveur ne répond pas.'), findsOneWidget);
    expect(find.text('Autre méthode'), findsNothing);
    await t.tap(find.byKey(const ValueKey('tv-source-mode-xtream')));
    await flush(t);
    final fields = t.widgetList<TextField>(find.byType(TextField)).toList();
    expect(fields.map((f) => f.controller!.text), ['http://fixture.invalid', 'qa', 'test']);
    expect(fields.last.obscureText, isTrue);
    await resume(t);
    expect(attempts, 1);
  });

  testWidgets('un presse-papiers ordinaire ouvre directement la saisie manuelle', (t) async {
    SharedPreferences.setMockInitialValues({});
    RemoteSourceRepository.resetImportQueueForTesting();
    var imports = 0;
    await setup(t, () async => false, (d, n) async { imports++; }, () async => 'message privé');
    expect(imports, 0);
    expect(find.text('Entrée normale'), findsOneWidget);
    expect(find.textContaining('message privé'), findsNothing);
  });
}
