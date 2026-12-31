import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_storage.dart';
import 'package:tv_king/features/tv/presentation/tv_dvr_storage.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import '../../tv/zuno_dvr/ahem_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('storage.fixture');
  final bridge =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final storage = NovaDvrStorage.testing(channel);
  // Les chemins du faux volume sont absolus aussi sur l'hôte Windows.
  final sep = Platform.pathSeparator;
  final root = Platform.isWindows ? 'C:' : '';
  final local = [root, 'app', 'files', 'Recordings'].join(sep);
  final usb = [root, 'removable', 'box', 'files', 'Recordings'].join(sep);
  final file = [usb, 'DVR-1.ts'].join(sep);
  const giB = 1024 * 1024 * 1024;
  final calls = <MethodCall>[];
  late String selected;
  late bool plugged;
  late int available;
  late bool? copied;
  Completer<bool>? check;

  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  setUp(() {
    calls.clear();
    selected = 'tv';
    plugged = true;
    available = 4 * giB;
    copied = true;
    check = null;
    bridge.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      switch (call.method) {
        case 'disks':
          return [
            {
              'id': 'tv',
              'label': '',
              'selected': selected == 'tv',
              'free': 2 * giB,
              'ready': true,
            },
            if (plugged)
              {
                'id': 'disk:4567',
                'label': 'USB · 4567',
                'selected': selected != 'tv',
                'free': available,
                'ready': available >= giB ~/ 4,
              },
          ];
        case 'select':
          final id = call.arguments['id'] as String;
          if (id != 'tv' && (!plugged || id != 'disk:4567')) {
            throw PlatformException(code: 'DVR_DISK');
          }
          if (id != 'tv' && available < giB ~/ 4) {
            throw PlatformException(code: 'DVR_LOW_SPACE');
          }
          selected = id;
          return true;
        case 'directory':
          if (selected == 'tv') return local;
          if (!plugged) throw PlatformException(code: 'DVR_DISK');
          if (available < giB ~/ 4) {
            throw PlatformException(code: 'DVR_LOW_SPACE');
          }
          return usb;
        case 'hasSpace':
          if (!plugged) throw PlatformException(code: 'DVR_DISK');
          if (check != null) return check!.future;
          return available >= giB ~/ 8;
        case 'mayExport':
          return (call.arguments['path'] as String).startsWith('$local$sep');
        case 'copyDocument':
          return copied;
        default:
          throw MissingPluginException();
      }
    });
  });
  tearDown(() => bridge.setMockMethodCallHandler(channel, null));

  test('Le support est retrouvé par identifiant et jamais par index', () async {
    expect((await storage.directory()).path, local);
    final disks = await storage.disks();
    expect(disks.first.internal, isTrue);
    expect(disks.last.freeBytes, 4 * giB);
    await storage.select(disks.last.id);
    expect((await storage.directory()).path, usb);
    plugged = false;
    expect((await storage.disks()).single.selected, isFalse);
    await expectLater(
      storage.directory(fallback: Directory(local)),
      throwsA(
        predicate((e) => NovaDvrStorage.issue(e!) == DvrDiskIssue.missing),
      ),
    );
    expect(selected, 'disk:4567');
    plugged = true;
    expect((await storage.directory()).path, usb);
  });

  test('Pas de changement de support après échec de sélection', () async {
    available = 10;
    await expectLater(
      storage.select('disk:4567'),
      throwsA(
        predicate((e) => NovaDvrStorage.issue(e!) == DvrDiskIssue.lowSpace),
      ),
    );
    await expectLater(
      storage.select('/arbitraire'),
      throwsA(isA<PlatformException>()),
    );
    expect(selected, 'tv');
    expect((await storage.directory()).path, local);
  });

  test(
    'Les écritures vérifient la capacité à nouveau après la sélection',
    () async {
      await storage.select('disk:4567');
      available = giB ~/ 4 - 1;
      await expectLater(
        storage.directory(),
        throwsA(
          predicate((e) => NovaDvrStorage.issue(e!) == DvrDiskIssue.lowSpace),
        ),
      );
      expect(await storage.hasSpace(file), isTrue);
      available = giB ~/ 8 - 1;
      expect(await storage.hasSpace(file), isFalse);
      expect(await storage.mayExport(file), isFalse);
      expect(await storage.mayExport([local, 'DVR-2.ts'].join(sep)), isTrue);
    },
  );

  test(
    'Aucun accès natif sur un chemin relatif ou contenant une remontée',
    () async {
      for (final path in [
        '../bad.ts',
        '$usb/../bad.ts',
        'file:///local.ts',
        '',
      ]) {
        expect(await storage.hasSpace(path), isFalse);
        expect(await storage.mayExport(path), isFalse);
        expect(await storage.export(path), isFalse);
      }
      expect(calls, isEmpty);
      bridge.setMockMethodCallHandler(
        channel,
        (call) async => '$usb/../Recordings',
      );
      await expectLater(
        storage.directory(),
        throwsA(isA<FileSystemException>()),
      );
    },
  );

  test('L’absence du pont Android ne change jamais le dossier', () async {
    bridge.setMockMethodCallHandler(channel, null);
    await expectLater(
      storage.directory(fallback: Directory(local)),
      throwsA(isA<MissingPluginException>()),
    );
    expect(await storage.hasSpace(file), isFalse);
  });

  test('La copie non Android continue dans le dossier transmis', () async {
    final path = await Directory.systemTemp.createTemp('dvr-stock-');
    addTearDown(() => path.delete(recursive: true));
    final other = NovaDvrStorage.testing(channel, native: false);
    final folder = Directory('${path.path}/Recordings');
    expect((await other.directory(fallback: folder)).path, folder.path);
    expect(await folder.exists(), isTrue);
    expect(other.monitor(file, () async {}), isNull);
    expect(await other.mayExport(file), isTrue);
    expect(calls, isEmpty);
  });

  for (final unplug in [true, false]) {
    testWidgets(
      'Un seul arrêt lors de ${unplug ? 'la déconnexion' : 'la saturation'}',
      (tester) async {
        final results = <String>[];
        final timer = storage.monitor(
          file,
          () async {
            results.add('full');
          },
          onMissing: () async {
            results.add('missing');
          },
        )!;
        await tester.pump(const Duration(seconds: 3));
        expect(results, isEmpty);
        if (unplug) {
          plugged = false;
        } else {
          available = 0;
        }
        await tester.pump(const Duration(seconds: 3));
        await tester.pump(const Duration(seconds: 8));
        expect(results, [unplug ? 'missing' : 'full']);
        expect(timer.isActive, isFalse);
      },
    );
  }
  testWidgets('Contrôles espacés et arrêt tardif neutralisé après clôture', (
    tester,
  ) async {
    check = Completer<bool>();
    var stopped = 0;
    final timer = storage.monitor(file, () async {
      stopped++;
    })!;
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    expect(calls, hasLength(1));
    timer.cancel();
    check!.complete(false);
    await tester.pump(const Duration(seconds: 6));
    expect(stopped, 0);
  });

  Future<BuildContext> open(WidgetTester tester) async {
    GoogleFonts.config.allowRuntimeFetching = false;
    tester.view.physicalSize = const Size(960, 540);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      const MaterialApp(
        locale: Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(),
      ),
    );
    await tester.pumpAndSettle();
    return tester.element(find.byType(Scaffold));
  }

  Future<void> press(WidgetTester tester, LogicalKeyboardKey key) async {
    await tester.sendKeyEvent(key);
    await tester.pumpAndSettle();
  }

  testWidgets('La télécommande sélectionne le disque USB en 540p', (
    tester,
  ) async {
    final result = showDvrStorage(await open(tester), storage: storage);
    await tester.pumpAndSettle();
    expect(find.textContaining('Espace libre'), findsNWidgets(2));
    await press(tester, LogicalKeyboardKey.arrowDown);
    await press(tester, LogicalKeyboardKey.select);
    expect(selected, 'disk:4567');
    expect(find.text('✓ USB · 4567'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.select);
    await result;
  });

  testWidgets(
    'Une clé retirée entre affichage et validation signale le refus',
    (tester) async {
      final result = showDvrStorage(await open(tester), storage: storage);
      await tester.pumpAndSettle();
      plugged = false;
      await press(tester, LogicalKeyboardKey.arrowDown);
      await press(tester, LogicalKeyboardKey.select);
      expect(find.textContaining('Support absent'), findsOneWidget);
      expect(selected, 'tv');
      await press(tester, LogicalKeyboardKey.select);
      await result;
    },
  );

  testWidgets('Le dialogue refuse un disque saturé sans enregistrer le choix', (
    tester,
  ) async {
    available = 1;
    final result = showDvrStorage(await open(tester), storage: storage);
    await tester.pumpAndSettle();
    await press(tester, LogicalKeyboardKey.arrowDown);
    await press(tester, LogicalKeyboardKey.select);
    expect(find.textContaining('Espace insuffisant'), findsOneWidget);
    expect(calls.map((e) => e.method), ['disks']);
    await press(tester, LogicalKeyboardKey.select);
    await result;
  });

  for (final result in [true, false, null]) {
    testWidgets('Retour du sélecteur système : $result', (tester) async {
      copied = result;
      final done = exportDvrToUsb(await open(tester), file, storage: storage);
      await tester.pumpAndSettle();
      expect(calls.single.arguments['path'], file);
      if (result == null) {
        expect(find.byType(Dialog), findsNothing);
      } else {
        expect(
          find.textContaining(result ? 'Copie vérifiée' : 'Copie impossible'),
          findsOneWidget,
        );
        await press(tester, LogicalKeyboardKey.select);
      }
      await done;
    });
  }
}
