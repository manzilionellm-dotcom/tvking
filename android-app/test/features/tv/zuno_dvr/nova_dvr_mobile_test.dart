import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_storage.dart';
import 'package:tv_king/features/recordings/data/recording_repository.dart';
import 'package:tv_king/features/recordings/domain/recording.dart';
import 'package:tv_king/features/tv/presentation/tv_dvr_mobile.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

const _channel = Channel(
  id: 'fr-1',
  name: 'Actualités',
  category: 'Cat',
  streamUrl: 'https://tv.invalid/1.ts',
  isLive: true,
);

// Seule la sélection est réelle. Rien ne doit lire la chaîne ni écrire
// un fichier pendant ces scénarios de navigation tactile.
class _Dvr extends ChangeNotifier implements NovaDvr {
  DateTime? nowUntil;
  String? nowTitle;
  EpgProgram? scheduled;
  @override
  bool exact = true;

  @override
  Future<DvrResult> startNow(
    Channel channel,
    String title,
    DateTime until,
  ) async {
    expect(channel.id, _channel.id);
    nowUntil = until;
    nowTitle = title;
    return DvrResult.saved;
  }

  @override
  Future<DvrResult> schedule(
    Channel channel,
    EpgProgram program, {
    int extraMinutes = 0,
  }) async {
    expect(channel.id, _channel.id);
    scheduled = program;
    return DvrResult.saved;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<void> _mount(
  WidgetTester tester, {
  Size size = const Size(360, 720),
  Widget? child,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      locale: const Locale('fr'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      home: Scaffold(body: child),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, String key) async {
  final button = find.byKey(ValueKey('dvr-phone-$key'));
  await tester.ensureVisible(button);
  await tester.tap(button);
  await tester.pumpAndSettle();
}

Future<MobileDvrChoice?> _choose(
  WidgetTester tester,
  Future<void> Function() select, {
  Size size = const Size(360, 720),
  DateTime? programEnd,
  bool internal = true,
  bool planner = false,
}) async {
  await _mount(tester, size: size);
  const channel = MethodChannel('dvr_storage_test');
  final messenger = tester.binding.defaultBinaryMessenger;
  messenger.setMockMethodCallHandler(channel, (call) async {
    expect(call.method, 'disks');
    return [
      {
        'id': internal ? 'tv' : 'usb',
        'label': 'USB',
        'selected': true,
        'ready': true,
        'free': 999999999,
      },
    ];
  });
  addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
  final result = showMobileDvr(
    tester.element(find.byType(Scaffold)),
    channelName: _channel.name,
    programEnd: programEnd,
    storage: NovaDvrStorage.testing(channel),
    recordingsBuilder: planner ? (_) => const Scaffold() : null,
  );
  await tester.pumpAndSettle();
  if (!planner) {
    expect(find.textContaining('verrouilles le téléphone'), findsOneWidget);
    expect(find.textContaining('notification ou Mes enregistrements'), findsOneWidget);
  }
  expect(
    find.textContaining('Copie automatique'),
    internal && RecordingRepository.publishesToGallery
        ? findsOneWidget
        : findsNothing,
  );
  await select();
  await tester.pumpAndSettle();
  expect(tester.takeException(), isNull);
  expect(find.byType(BottomSheet), findsNothing);
  return result;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  setUp(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets(
    'la détection matérielle préserve la TV, même en petite fenêtre',
    (tester) async {
      const channel = MethodChannel('com.sevenmotion.zuno/cast-capability');
      final messenger = tester.binding.defaultBinaryMessenger;
      bool phone = true;
      messenger.setMockMethodCallHandler(channel, (_) async => phone);
      addTearDown(() async {
        messenger.setMockMethodCallHandler(channel, null);
        await CastPlatform.initializeZuno();
      });
      await CastPlatform.initializeZuno();
      expect(mobileDvr, kNovaDvrLab);
      phone = false;
      await CastPlatform.initializeZuno();
      expect(mobileDvr, isFalse);
    },
  );

  for (final m in [15, 30, 60, 90, 120]) {
    testWidgets('REC pendant ${m} min en un choix démarre le DVR autonome', (
      tester,
    ) async {
      final before = DateTime.now();
      final selected = await _choose(
        tester,
        () => _tap(tester, 'duration-$m'),
        size: m == 120 ? const Size(640, 320) : const Size(320, 650),
      );
      final dvr = _Dvr();
      expect(selected!.manual, isFalse);
      await selected.submit(dvr, _channel, null);
      expect(dvr.scheduled, isNull);
      final duration = Duration(minutes: m);
      expect(dvr.nowUntil!.isBefore(before.add(duration)), isFalse);
      expect(dvr.nowUntil!.isAfter(DateTime.now().add(duration)), isFalse);
    });
  }

  testWidgets(
    'fin d’émission exacte, sans nouvelle durée ni copie annoncée sur USB',
    (tester) async {
      final now = DateTime.now();
      final end = now.add(const Duration(minutes: 23));
      final program = EpgProgram(
        channelId: _channel.id,
        title: 'Journal',
        startTime: now.millisecondsSinceEpoch,
        stopTime: end.millisecondsSinceEpoch,
      );
      final choice = await _choose(
        tester,
        () => _tap(tester, 'duration-0'),
        programEnd: end,
        internal: false,
      );
      final dvr = _Dvr();
      await choice!.submit(dvr, _channel, program);
      expect(dvr.nowTitle, 'Journal');
      expect(dvr.nowUntil, end);
    },
  );

  testWidgets('le mode lié au lecteur exige le choix manuel explicite', (
    tester,
  ) async {
    final choice = await _choose(tester, () async {
      expect(find.textContaining('lecteur ouvert uniquement'), findsOneWidget);
      await _tap(tester, 'manual');
    });
    expect(choice!.manual, isTrue);
    expect(choice.start, isNull);
    expect(choice.until, isNull);
  });

  testWidgets(
    'programmation sans guide demain, choix de durée puis confirmation',
    (tester) async {
      final now = DateTime.now();
      final tomorrow = DateTime(now.year, now.month, now.day + 1);
      final choice = await _choose(tester, () async {
        await _tap(tester, 'date');
        tester
            .widget<CalendarDatePicker>(find.byType(CalendarDatePicker))
            .onDateChanged(tomorrow);
        await tester.pumpAndSettle();
        await tester.tap(find.text('OK'));
        await tester.pumpAndSettle();
        expect(find.byType(TimePickerDialog), findsOneWidget);
        Navigator.of(tester.element(find.byType(TimePickerDialog)))
            .pop(const TimeOfDay(hour: 23, minute: 45));
        await tester.pumpAndSettle();
        await _tap(tester, 'duration-90');
        expect(find.byType(BottomSheet), findsOneWidget);
        await _tap(tester, 'confirm');
      });
      final dvr = _Dvr();
      await choice!.submit(dvr, _channel, null);
      expect(dvr.nowUntil, isNull);
      expect(
        dvr.scheduled!.startDateTime,
        DateTime(tomorrow.year, tomorrow.month, tomorrow.day, 23, 45),
      );
      expect(dvr.scheduled!.duration, const Duration(minutes: 90));
    },
  );

  testWidgets('DVR exige une date puis une confirmation, sans REC immédiat', (
    tester,
  ) async {
    final now = DateTime.now();
    final day = DateTime(now.year, now.month, now.day + 1);
    final choice = await _choose(
      tester,
      () async {
        expect(find.text('Mes enregistrements'), findsOneWidget);
        expect(find.byKey(const ValueKey('dvr-phone-manual')), findsNothing);
        expect(
          find.byKey(const ValueKey('dvr-phone-duration-30')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey('dvr-phone-duration-0')),
          findsNothing,
        );
        await _tap(tester, 'date');
        Navigator.of(tester.element(find.byType(DatePickerDialog))).pop(day);
        await tester.pumpAndSettle();
        Navigator.of(tester.element(find.byType(TimePickerDialog)))
            .pop(const TimeOfDay(hour: 20, minute: 10));
        await tester.pumpAndSettle();
        await _tap(tester, 'duration-60');
        expect(find.byType(BottomSheet), findsOneWidget);
        await _tap(tester, 'confirm');
      },
      size: const Size(640, 360),
      programEnd: now.add(const Duration(minutes: 25)),
      planner: true,
    );
    final dvr = _Dvr();
    await choice!.submit(dvr, _channel, null);
    expect(dvr.nowUntil, isNull);
    expect(
      dvr.scheduled!.startDateTime,
      DateTime(day.year, day.month, day.day, 20, 10),
    );
    expect(dvr.scheduled!.duration, const Duration(minutes: 60));
  });

  testWidgets(
    'une heure passée reste modifiable et ne démarre aucune capture',
    (tester) async {
      final choice = await _choose(tester, () async {
        await _tap(tester, 'date');
        Navigator.of(tester.element(find.byType(DatePickerDialog)))
            .pop(DateTime.now());
        await tester.pumpAndSettle();
        Navigator.of(tester.element(find.byType(TimePickerDialog)))
            .pop(const TimeOfDay(hour: 0, minute: 0));
        await tester.pumpAndSettle();
        expect(find.textContaining('heure à venir'), findsOneWidget);
        expect(find.byKey(const ValueKey('dvr-phone-confirm')), findsNothing);
        // Le texte de transparence peut faire défiler l'en-tête sur 360 px.
        await tester.ensureVisible(find.byIcon(Icons.close));
        await tester.pumpAndSettle();
        await tester.tap(find.byIcon(Icons.close));
      });
      expect(choice, isNull);
    },
  );

  testWidgets(
    'confirmation de programmation, avertissement seulement sans alarme précise',
    (tester) async {
      await _mount(tester);
      final dvr = _Dvr()..exact = false;
      final from = DateTime.now().add(const Duration(hours: 1));
      final done = showMobileScheduleSaved(
        tester.element(find.byType(Scaffold)),
        dvr,
        from,
        from.add(const Duration(minutes: 45)),
      );
      await tester.pumpAndSettle();
      expect(find.text('Programmation enregistrée'), findsOneWidget);
      expect(find.textContaining('écran verrouillé'), findsOneWidget);
      expect(find.textContaining('galerie'), findsNothing);
      dvr.exact = true;
      dvr.notifyListeners();
      await tester.pumpAndSettle();
      expect(find.textContaining('écran verrouillé'), findsNothing);
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      await done;
    },
  );

  testWidgets('annuler la copie est accessible pendant la progression', (tester) async {
    var cancelled = 0;
    Widget card(String state) => MobileRecordingCard(
      recording: Recording(id: 1, channelId: 'ch', channelName: 'Mire',
          filePath: 'test.ts', startedAt: 1700000000000,
          endedAt: 1700000100000, fileSizeBytes: 4096, deviceCopyStatus: state),
      onPlay: () {}, onDelete: () => fail('Aucune suppression'),
      onExport: () {}, onRetry: () async => fail('Aucune reprise'),
      onCancelCopy: () => cancelled++,
    );
    await _mount(tester, child: card('CANCELLED'));
    await tester.pumpWidget(MaterialApp(
        locale: const Locale('fr'), supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(body: card('pending'))));
    await tester.pump();
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(find.byIcon(Icons.delete_outline_rounded), findsNothing);
    await tester.tap(find.text('Annuler la copie'));
    expect(cancelled, 1);
    await _mount(tester, child: card('CANCELLED'));
    expect(find.textContaining('uniquement'), findsOneWidget);
    expect(find.byType(LinearProgressIndicator), findsNothing);
    expect(cancelled, 1);
  });

  testWidgets(
    'copie en échec, nouvelle tentative unique puis confirmation réelle dans la galerie',
    (tester) async {
      final retry = Completer<void>();
      int attempts = 0;
      Widget card(String? status) => MobileRecordingCard(
            recording: Recording(
              id: 1,
              channelId: 'ch',
              channelName: 'Actualités',
              filePath: 'test.ts',
              startedAt: 1700000000000,
              endedAt: 1700000100000,
              fileSizeBytes: 4096,
              deviceCopyStatus: status,
            ),
            onPlay: () {},
            onDelete: () {},
            onExport: () {},
            onRetry: () async {
              attempts++;
              await retry.future;
            },
          );
      await _mount(
        tester,
        child: card('PERMISSION_DENIED'),
        size: const Size(320, 650),
      );
      expect(find.textContaining('PERMISSION_DENIED'), findsNothing);
      expect(find.textContaining('Copie impossible'), findsOneWidget);
      final button = find.byKey(const ValueKey('dvr-phone-retry'));
      await tester.tap(button);
      await tester.tap(button);
      await tester.pump();
      expect(attempts, 1);
      expect(
        find.textContaining('Enregistrement dans la galerie'),
        findsOneWidget,
      );
      expect(find.byIcon(Icons.delete_outline_rounded), findsNothing);
      retry.complete();
      await tester.pump();
      await _mount(tester, child: card('saved'));
      expect(find.text('Vidéo enregistrée dans la galerie'), findsOneWidget);
      expect(button, findsNothing);
      await _mount(tester, child: card(null));
      expect(find.textContaining('uniquement'), findsOneWidget);
      expect(find.text('Vidéo enregistrée dans la galerie'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
}
