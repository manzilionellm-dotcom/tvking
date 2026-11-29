import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/playlists/data/remote_source_repository.dart';
import 'package:tv_king/features/playlists/domain/open_source_input.dart';
import 'package:tv_king/features/tv/presentation/tv_clipboard_playlist_offer.dart';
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
      'HTTPS://[::1]:8081/panel/get.php?username=u%2B1&password=P%2Fs');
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
        acceptedClipboard: OpenSourceInput.clipboardPlaylist(original),
        submitForTesting: (draft, _) async {
          requests.add(draft);
          if (requests.length == 1) throw StateError('refus du fournisseur');
        },
      ))),
    ));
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

  testWidgets('ouverture et reprise proposent le lien sans import, un appui remplit et importe une fois', (tester) async {
    GoogleFonts.config.allowRuntimeFetching = false;
    RemoteSourceRepository.resetImportQueueForTesting();
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1280, 900);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    var clipboard = m3u;
    int reads = 0;
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method != 'Clipboard.getData') return null;
      reads++;
      return <String, String>{'text': clipboard};
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    final calls = <OpenSourceDraft>[];
    final done = Completer<void>();
    final nav = GlobalKey<NavigatorState>();
    await tester.pumpWidget(MaterialApp(
      navigatorKey: nav,
      locale: const Locale('fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: Scaffold(body: TvClipboardPlaylistOffer(onPaste: (draft) {
        nav.currentState!.push<void>(MaterialPageRoute<void>(builder: (_) =>
          Scaffold(body: SingleChildScrollView(child: TvSourceEntryForm(
            acceptedClipboard: draft,
            submitForTesting: (draft, _) {
              calls.add(draft);
              return done.future;
            },
          )))));
      })),
    ));
    await tester.pumpAndSettle();
    expect(reads, 1);
    expect(find.textContaining('M3U détecté'), findsOneWidget);
    expect(find.textContaining('X%2bY'), findsNothing);
    expect(calls, isEmpty);

    await tester.tap(find.byTooltip('Annuler'));
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(reads, 2);
    expect(find.textContaining('M3U détecté'), findsNothing);

    clipboard = 'https://example.invalid:8088/get.php?username=user&password=fake';
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    expect(reads, 2);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    final paste = find.byKey(const ValueKey('clipboard-playlist-paste'));
    final press = tester.widget<FilledButton>(paste).onPressed!;
    press();
    press();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.pump();
    expect(find.text('http://example.invalid:8088'), findsOneWidget);
    expect(calls, hasLength(1));
    expect(calls.single.username, 'user');
    expect(calls.single.password, 'fake');
    done.complete();
    await tester.pumpAndSettle();
  });
}
