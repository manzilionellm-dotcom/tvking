import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/epg/data/epg_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/favorites_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/tv/presentation/tv_live_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'package:tv_king/features/tv/presentation/tv_live_preview.dart';

import 'ahem_fonts.dart';

const names = [
  'Mire Alpha',
  'Mire Bravo',
  'Mire longue pour vérifier les listes de chaînes avec un nom très long',
];

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;
  setUpAll(() async {
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfiNoIsolate;
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    dir = await Directory.systemTemp.createTemp('direct-variantes-');
    PlaylistDatabase.debugFilePath = '${dir.path}/catalogue.db';
    // Préparer SQLite en temps réel, avant l’horloge simulée du widget.
    await FavoritesRepository.instance.initialize();
    await EpgRepository.instance.initialize();
    final server = MockClient((req) async {
      final action = req.url.queryParameters['action'];
      final Object payload = switch (action) {
        'get_live_categories' => [
            {'category_id': '1', 'category_name': 'Sports'}
          ],
        'get_live_streams' => [
            for (final (i, name) in names.indexed)
              {'stream_id': i + 1, 'name': name, 'category_id': '1'}
          ],
        _ => {
            'user_info': {'auth': 1, 'status': 'Active'}
          },
      };
      return http.Response(jsonEncode(payload), 200);
    });
    try {
      await PlaylistRepository.instance.addXtreamPlaylist(
          name: 'Essai',
          serverUrl: 'http://example.invalid',
          username: 'test',
          password: 'test',
          httpClient: server);
    } finally {
      server.close();
    }
    expect(
        PlaylistRepository.instance.currentChannels
            .map((c) => c.streamUrl)
            .toSet(),
        hasLength(3));
  });
  tearDownAll(() async {
    removeAhemFonts();
    await PlaylistDatabase.instance.closeForTesting();
    await dir.delete(recursive: true);
  });

  // Mesures de rendu Flutter sans vue Android, sans décodage vidéo.
  for (final scale in [1.0, 1.3, 1.5, 2.0]) {
    testWidgets('Direct MAX • contraintes et texte ×$scale', (tester) async {
      addTearDown(tester.view.reset);
      tester.view.devicePixelRatio = 1;
      final results = <Map<String, Object>>[];
      try {
        for (final size in [
          const Size(1152, 648),
          const Size(864, 486),
          const Size(798, 339),
          const Size(656, 312),
          const Size(480, 260),
          for (final width in [320.0, 360.0, 390.0, 412.0, 480.0, 600.0, 800.0, 1024.0]) ...[
            Size(width, width * 1.6),
            Size(width * 1.6, width),
          ],
        ]) {
          tester.view.physicalSize = size;
          final locale = const ['fr','en','sv','de','ar'][results.length % 5];
          await tester.pumpWidget(MaterialApp(
            locale: Locale(locale),
            supportedLocales: AppLocalizations.supportedLocales,
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            home: Builder(builder: (context) => MediaQuery(
              data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(scale)),
              child: const Scaffold(body: TvLiveScreen()),
            )),
          ));
          await tester.pump();
          expect(tester.takeException(), isNull);
          final surface = find.byType(TvLivePreview);
          final video = surface.evaluate().isEmpty ? Size.zero : tester.getSize(surface);
          if (size.width >= 570 || size.height >= 400) {
            expect(video.aspectRatio, closeTo(16/9, .01));
          }
          final lists = find.byType(ListView);
          if (size.width > size.height) {
            final groups = tester.getRect(lists.first);
            final channels = tester.getRect(lists.last);
            final preview = tester.getRect(surface);
            expect(tester.widget<ListView>(lists.first).scrollDirection, Axis.vertical);
            expect(tester.widget<ListView>(lists.last).scrollDirection, Axis.vertical);
            expect(groups.overlaps(channels), isFalse);
            if (locale == 'ar') {
              expect(preview.right, lessThan(channels.left));
              expect(channels.right, lessThan(groups.left));
            } else {
              expect(groups.right, lessThan(channels.left));
              expect(channels.right, lessThan(preview.left));
            }
          }
          final row = tester.widget<ListView>(lists.last).itemExtent!;
          expect(row, greaterThanOrEqualTo(54));
          final channels = tester.getSize(lists.last);
          results.add({'width':size.width,'height':size.height,'locale':locale,
              'scale':scale,'previewWidth':video.width,'previewHeight':video.height,
              'row':row,'listWidth':channels.width,'listHeight':channels.height});
        }
        final dir = Platform.environment['MAX_OUTPUT'];
        if (dir != null) File('$dir/direct-$scale.json').writeAsStringSync(jsonEncode(results));
        debugPrint('MAX-LIVE ${jsonEncode(results)}', wrapWidth: 10000);
      } finally {
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
      }
    });
  }

  testWidgets('Direct MAX • revenir au groupe puis aux chaînes', (tester) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1184, 672);
    try {
      await tester.pumpWidget(MaterialApp(
        locale: Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(body: TvLiveScreen()),
      ));
      await tester.pump();
      // Largeurs du modèle classique, sur la zone utile de la première version.
      final lists = find.byType(ListView);
      expect(tester.getSize(lists.first).width, closeTo(300 - 18, 1));
      expect(tester.getSize(lists.last).width, closeTo(374 - 18, 1));
      expect(tester.getSize(find.byType(TvLivePreview)).width, closeTo(470, 1));
      Focus.of(tester.element(find.text(names.first).first)).requestFocus();
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
      await tester.pump();
      expect(Focus.of(tester.element(find.text(names[1]).first)).hasFocus,isTrue);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
      await tester.pump();
      final groups = find.descendant(of: find.byType(ListView).first, matching: find.byType(Text));
      expect(tester.elementList(groups).any((e) => Focus.of(e).hasFocus),isTrue);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pump();
      final focused = find.descendant(of: find.byType(ListView).last, matching: find.byType(Text));
      expect(tester.elementList(focused).any((e) => Focus.of(e).hasFocus),isTrue);
    } finally {
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
    }
  });
}
