import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/box_memory_budget.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';
import 'package:tv_king/features/recordings/domain/recording.dart';
import 'package:tv_king/features/tv/presentation/tv_channel_guide_screen.dart';
import 'package:tv_king/features/tv/presentation/tv_dvr_schedule.dart';
import 'package:tv_king/features/tv/presentation/tv_recordings_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

const _channel = Channel(
  id: 'fr-1',
  name: 'Actualités',
  category: 'Cat',
  streamUrl: 'https://tv.invalid/1.ts',
  isLive: true,
);

EpgProgram _next() {
  final start = DateTime.now().add(const Duration(minutes: 10));
  return EpgProgram(
    channelId: _channel.id,
    title: 'Journal',
    startTime: start.millisecondsSinceEpoch,
    stopTime: start.add(const Duration(hours: 1)).millisecondsSinceEpoch,
  );
}

DvrPlan _plan(EpgProgram program, DvrStatus status, {int extra = 0}) => DvrPlan(
      id: 'id-1',
      channelId: _channel.id,
      channelName: _channel.name,
      title: program.title,
      startMs: program.startTime,
      endMs: program.stopTime + Duration(minutes: extra).inMilliseconds,
      status: status,
    );

// Aucun relais, serveur ou stockage applicatif pendant les tests de navigation.
class _Dvr extends ChangeNotifier implements NovaDvr {
  @override
  bool enabled = true;
  @override
  bool exact = true;
  @override
  List<DvrPlan> plans = [];
  DvrResult result = DvrResult.saved;
  int attempts = 0;

  @override
  DvrPlan? find(Channel channel, EpgProgram program) {
    for (final p in plans) {
      if (p.channelId == channel.id && p.startMs == program.startTime) return p;
    }
    return null;
  }

  @override
  Future<DvrResult> schedule(
    Channel channel,
    EpgProgram program, {
    int extraMinutes = 0,
  }) async {
    attempts++;
    if (result == DvrResult.saved) {
      plans = [_plan(program, DvrStatus.scheduled, extra: extraMinutes)];
      notifyListeners();
    }
    return result;
  }

  @override
  Future<bool> cancel(String id) async {
    expect(id, plans.single.id);
    plans = [];
    notifyListeners();
    return true;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Capture extends NovaDvrCapture {
  final closed = Completer<bool>();

  @override
  Future<bool> start(Channel channel, String title) async => true;

  @override
  Future<void> stop() async => closed.complete(true);

  @override
  Future<bool> get done => closed.future;
}

Future<void> _mount(WidgetTester tester, Widget content) async {
  tester.view.physicalSize = const Size(960, 540);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  BoxMemoryBudget.debugTier = BoxRamTier.roomy;
  addTearDown(() => BoxMemoryBudget.debugTier = null);
  await tester.pumpWidget(
    MaterialApp(
      locale: const Locale('fr'),
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      home: Scaffold(body: content),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _key(WidgetTester tester, LogicalKeyboardKey key) async {
  await tester.sendKeyEvent(key);
  await tester.pumpAndSettle();
}

TvChannelGuideScreen _guide(_Dvr recorder, EpgProgram program) =>
    TvChannelGuideScreen(
      channel: _channel,
      loadPrograms: (_) async => [program],
      dvr: recorder,
    );

void main() {
  const ok = LogicalKeyboardKey.select;
  const up = LogicalKeyboardKey.arrowUp;
  const down = LogicalKeyboardKey.arrowDown;

  testWidgets('Un DVR désactivé ne propose aucune programmation', (
    tester,
  ) async {
    final recorder = _Dvr()..enabled = false;
    await _mount(tester, _guide(recorder, _next()));
    expect(find.byIcon(Icons.fiber_dvr_rounded), findsNothing);
    expect(recorder.attempts, 0);
  });

  if (!kNovaDvrLab) {
    testWidgets('Autres éditions : le guide ne propose pas de DVR', (
      tester,
    ) async {
      await _mount(tester, _guide(_Dvr(), _next()));
      expect(find.byIcon(Icons.fiber_dvr_rounded), findsNothing);
    });
    return;
  }

  testWidgets('Programmation sans EPG à la télécommande uniquement',
      (tester) async {
    final recorder = _Dvr();
    await _mount(tester, const SizedBox());
    final done = scheduleWithRemote(
        tester.element(find.byType(Scaffold)), recorder, _channel);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('dvr-tv-date')), findsOneWidget);
    await _key(tester, LogicalKeyboardKey.arrowRight); // lendemain
    await _key(tester, down); // heure
    await _key(tester, down); // minutes
    await _key(tester, down); // durée
    await _key(tester, LogicalKeyboardKey.arrowRight); // 30 -> 60 min
    await _key(tester, down); // confirmation
    expect(recorder.attempts, 0);
    await _key(tester, ok);
    expect(recorder.attempts, 1);
    final plan = recorder.plans.single;
    expect(plan.endMs - plan.startMs, const Duration(hours: 1).inMilliseconds);
    expect(
        plan.startMs,
        greaterThan(DateTime.now()
            .add(const Duration(hours: 20))
            .millisecondsSinceEpoch));
    expect(find.text('Programmation enregistrée'), findsOneWidget);
    await _key(tester, ok);
    await done;
    expect(tester.takeException(), isNull);
  });

  testWidgets('Retour quitte le programmateur sans enregistrer',
      (tester) async {
    final recorder = _Dvr();
    await _mount(tester, const SizedBox());
    final done = scheduleWithRemote(
        tester.element(find.byType(Scaffold)), recorder, _channel);
    await tester.pumpAndSettle();
    await _key(tester, LogicalKeyboardKey.escape);
    expect(find.byKey(const ValueKey('dvr-tv-confirm')), findsNothing);
    expect(recorder.attempts, 0);
    await done;
  });

  for (final extra in [0, 5, 10]) {
    testWidgets(
      'OK programme avec une marge de $extra min puis annule depuis le guide',
      (tester) async {
        final recorder = _Dvr();
        final program = _next();
        await _mount(tester, _guide(recorder, program));
        expect(find.byIcon(Icons.fiber_dvr_rounded), findsOneWidget);
        await _key(tester, ok);
        expect(find.text('Programmer l’enregistrement'), findsOneWidget);
        expect(recorder.attempts, 0);
        for (int i = 0; i < extra ~/ 5; i++) {
          await _key(tester, down);
        }
        await _key(tester, ok);
        expect(recorder.plans.single.startMs, program.startTime);
        expect(
          recorder.plans.single.endMs,
          program.stopTime + Duration(minutes: extra).inMilliseconds,
        );
        expect(find.text('Programmé'), findsOneWidget);
        await _key(tester, ok);
        expect(
          find.text('Annuler cet enregistrement programmé ?'),
          findsOneWidget,
        );
        await _key(tester, ok); // Retour par défaut.
        expect(recorder.plans, hasLength(1));
        await _key(tester, ok);
        await _key(tester, up);
        await _key(tester, ok);
        expect(recorder.plans, isEmpty);
        expect(recorder.attempts, 1);
        expect(find.byIcon(Icons.fiber_dvr_rounded), findsOneWidget);
      },
    );
  }

  testWidgets('Un conflit de créneau est signalé sans marquer le programme', (
    tester,
  ) async {
    final recorder = _Dvr()..result = DvrResult.conflict;
    await _mount(tester, _guide(recorder, _next()));
    await _key(tester, ok);
    await _key(tester, ok);
    expect(find.textContaining('déjà prévu'), findsOneWidget);
    expect(find.text('Programmé'), findsNothing);
    expect(recorder.attempts, 1);
  });

  for (final (status, action) in [
    (DvrStatus.scheduled, 'Annuler la programmation'),
    (DvrStatus.starting, 'Arrêter l’enregistrement'),
    (DvrStatus.recording, 'Arrêter l’enregistrement'),
    (DvrStatus.failed, 'Supprimer'),
    (DvrStatus.missed, 'Supprimer'),
  ]) {
    testWidgets('Mes enregistrements • $status • $action', (tester) async {
      final recorder = _Dvr()..plans = [_plan(_next(), status)];
      await _mount(tester, TvRecordingsScreen(dvr: recorder));
      expect(find.text(action), findsOneWidget);
      await _key(tester, ok);
      expect(recorder.plans, hasLength(1));
      await _key(tester, up);
      await _key(tester, ok);
      expect(recorder.plans, isEmpty);
      expect(find.byType(Dialog), findsNothing);
    });
  }

  testWidgets(
    'La capture en cours ne figure qu’une fois et OK permet de l’arrêter',
    (tester) async {
      SharedPreferences.setMockInitialValues({});
      final program = _next();
      var now = program.startDateTime.subtract(const Duration(minutes: 5));
      final capture = _Capture();
      final dvr = NovaDvr.testing(
        now: () => now,
        channels: () => [_channel],
        factory: () => capture,
      );
      addTearDown(dvr.dispose);
      expect(await dvr.schedule(_channel, program), DvrResult.saved);
      now = program.startDateTime;
      await dvr.tick();
      final files = StreamController<List<Recording>>();
      addTearDown(files.close);
      final file = Recording(
        id: 3,
        channelId: _channel.id,
        channelName: _channel.name,
        filePath: 'capture.ts',
        startedAt: program.startTime,
        programTitle: program.title,
      );
      files.add([file]);
      await _mount(
        tester,
        TvRecordingsScreen(dvr: dvr, recordings: files.stream),
      );
      expect(dvr.plans.single.status, DvrStatus.recording);
      expect(find.textContaining('Enregistrement en cours'), findsOneWidget);
      expect(find.byIcon(Icons.play_circle_fill_rounded), findsNothing);
      expect(find.byIcon(Icons.delete_outline_rounded), findsNothing);
      await _key(tester, ok);
      expect(capture.closed.isCompleted, isFalse);
      await _key(tester, up);
      await _key(tester, ok);
      expect(capture.closed.isCompleted, isTrue);
      expect(dvr.plans, isEmpty);
      expect(find.byIcon(Icons.play_circle_fill_rounded), findsNothing);
      files.add([
        file.copyWith(
          endedAt: program.startTime + 120000,
          fileSizeBytes: 18800,
        ),
      ]);
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.play_circle_fill_rounded), findsOneWidget);
      expect(find.byIcon(Icons.delete_outline_rounded), findsOneWidget);
    },
  );

  testWidgets('Aucune lecture ni suppression avant la clôture du fichier', (
    tester,
  ) async {
    final file = Recording(
      id: 1,
      channelId: _channel.id,
      channelName: _channel.name,
      filePath: 'capture.ts',
      startedAt: DateTime.now().millisecondsSinceEpoch,
    );
    await _mount(
      tester,
      TvRecordingsScreen(dvr: _Dvr(), recordings: Stream.value([file])),
    );
    expect(find.textContaining('Enregistrement en cours'), findsOneWidget);
    expect(find.byIcon(Icons.play_circle_fill_rounded), findsNothing);
    expect(find.byIcon(Icons.delete_outline_rounded), findsNothing);
  });
}
