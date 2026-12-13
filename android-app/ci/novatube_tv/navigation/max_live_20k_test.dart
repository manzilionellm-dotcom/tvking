// Banc du widget Direct à lancer avec NOVATUBE_TV=true.
// Les chronomètres hôte ne représentent ni la latence Android ni les FPS.
// On importe réellement le fichier M3U dans SQLite avant de monter le widget.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:native_video_player/playback_lease.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/app/boot_guard.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/epg/data/epg_repository.dart';
import 'package:tv_king/features/playlists/data/favorites_repository.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/tv/presentation/tv_live_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

const _count = 20000;
const _steps = 64;
const _size = Size(1152, 648);
String _label(int index) => 'Mire ${index.toString().padLeft(5, '0')}';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dir;
  late int importUs;
  setUpAll(() async {
    installAhemFonts();
    GoogleFonts.config.allowRuntimeFetching = false;
    // Pas de synchronisation automatique du panel pendant ce banc de liste.
    SharedPreferences.setMockInitialValues({
      'bootguard.attempts': 2,
      'bootguard.last_boot_ms': DateTime.now().millisecondsSinceEpoch,
    });
    await BootGuard.instance.beginBoot();
    expect(BootGuard.instance.safeMode, isTrue);
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfiNoIsolate;
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    dir = await Directory.systemTemp.createTemp('max-direct-20k-');
    PlaylistDatabase.debugFilePath = '${dir.path}/catalogue.db';
    await FavoritesRepository.instance.initialize();
    await EpgRepository.instance.initialize();
    final list = StringBuffer('#EXTM3U\n');
    for (var i = 0; i < _count; i++) {
      list.writeln(
        '#EXTINF:-1 tvg-id="local-$i" group-title="Sports",${_label(i)}',
      );
      list.writeln('https://example.invalid/$i.ts');
    }
    final input = File('${dir.path}/local.m3u');
    await input.writeAsString(list.toString());
    final clock = Stopwatch()..start();
    await PlaylistRepository.instance.addM3uFromLocalFile(
      name: 'Mesures locales',
      path: input.path,
    );
    clock.stop();
    importUs = clock.elapsedMicroseconds;
    final loaded = PlaylistRepository.instance.currentChannels;
    expect(loaded, hasLength(_count));
    expect(loaded.first.name, _label(0));
    expect(loaded.last.name, _label(_count - 1));
  });

  tearDownAll(() async {
    removeAhemFonts();
    await PlaylistDatabase.instance.closeForTesting();
    await dir.delete(recursive: true);
  });

  testWidgets('Direct MAX • focus et défilement sur 20 000 chaînes', (
    tester,
  ) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = _size;
    final trials = <Map<String, Object?>>[];
    final result = <String, Object?>{
      'host': 'Flutter widget test, Linux',
      'timing': 'Host Stopwatch in us. Initial mount through two pumps. Each key through three pumps. Focus queries excluded.',
      'virtual_ms_per_key': 120,
      'media': 'Disabled with ForegroundPlayback. No video, Cast or network.',
      'catalogue':
          'Synthetic local M3U, one group, SQLite, panel auto-sync disabled',
      'entries': _count,
      'import_us': importUs,
      'width': _size.width,
      'height': _size.height,
      'dpr': 1,
      'planned_keys': _steps * 2,
      'trials': trials,
      'complete': false,
    };
    final channels = find.byType(ListView).last;
    final labels = find.descendant(
      of: channels,
      matching: find.textContaining(RegExp(r'^Mire [0-9]{5}$')),
    );

    // Contrôler le vrai FocusNode de la ligne affichée et son intersection
    // avec la liste. Une ligne en cache hors écran ne suffit pas.
    Map<String, Object?> snapshot(int expected) {
      final active = tester
          .elementList(labels)
          .where((e) => Focus.of(e).hasFocus)
          .toList();
      final item = active.length == 1 ? active.single : null;
      final title = (item?.widget as Text?)?.data;
      final actual = title == null ? null : int.tryParse(title.substring(5));
      final inView =
          item != null &&
          tester
              .getRect(channels)
              .contains(tester.getCenter(find.byWidget(item.widget)));
      return {
        'expected_index': expected,
        'actual_index': actual,
        'focused_labels': active.length,
        'visible': inView,
        'scroll': item == null ? null : Scrollable.of(item).position.pixels,
        'ok': actual == expected && inView,
      };
    }

    // Neutraliser les appels d'arrière-plan, y compris les tendances.
    await http.runWithClient(() async {
      ForegroundPlayback.lock();
      try {
        final mount = Stopwatch()..start();
        await tester.pumpWidget(
          MaterialApp(
            locale: const Locale('fr'),
            supportedLocales: AppLocalizations.supportedLocales,
            localizationsDelegates: AppLocalizations.localizationsDelegates,
            home: const Scaffold(body: TvLiveScreen()),
          ),
        );
        await tester.pump();
        await tester.pump();
        mount.stop();
        result['mount_us'] = mount.elapsedMicroseconds;
        final widget = tester.widget<ListView>(channels);
        final rect = tester.getRect(channels);
        result['list_rect'] = [rect.left, rect.top, rect.width, rect.height];
        result['row_extent'] = widget.itemExtent;
        result['declared_entries'] =
            widget.childrenDelegate.estimatedChildCount;
        result['built_initial_labels'] = labels.evaluate().length;
        expect(tester.getSize(find.byType(TvLiveScreen)), _size);
        expect(widget.childrenDelegate.estimatedChildCount, _count);
        expect(labels.evaluate().length, inInclusiveRange(2, _count - 1));
        final initial = snapshot(0);
        result['initial'] = initial;
        expect(
          initial['ok'],
          isTrue,
          reason: 'Focus initial de la première chaîne',
        );
        for (var i = 1; i <= 2 * _steps; i++) {
          final down = i <= _steps;
          final expected = down ? i : 2 * _steps - i;
          final stopwatch = Stopwatch()..start();
          await tester.sendKeyEvent(
            down ? LogicalKeyboardKey.arrowDown : LogicalKeyboardKey.arrowUp,
          );
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 100));
          await tester.pump(const Duration(milliseconds: 20));
          stopwatch.stop();
          trials.add({
            'n': i,
            'direction': down ? 'down' : 'up',
            'host_us': stopwatch.elapsedMicroseconds,
            ...snapshot(expected),
          });
        }
        final errors = trials.where((t) => t['ok'] != true).toList();
        result['failures'] = errors.length;
        result['complete'] = trials.length == 2 * _steps;
        expect(tester.takeException(), isNull);
        expect(trials[_steps - 1]['scroll'], greaterThan(0));
        expect(trials.last['actual_index'], 0);
        expect(trials.last['scroll'], closeTo(0, .1));
        expect(
          errors,
          isEmpty,
          reason: 'Saut, perte de focus ou ligne hors écran',
        );
      } finally {
        final output = Platform.environment['MAX_OUTPUT'];
        if (output != null) {
          Directory(output).createSync(recursive: true);
          File('$output/direct-20k.json').writeAsStringSync(jsonEncode(result));
        }
        await tester.pumpWidget(const SizedBox());
        await tester.pump(const Duration(seconds: 10));
        ForegroundPlayback.unlock();
      }
    }, () => MockClient((_) async => http.Response('{"items":[]}', 200)));
  }, timeout: const Timeout(Duration(minutes: 4)));
}
