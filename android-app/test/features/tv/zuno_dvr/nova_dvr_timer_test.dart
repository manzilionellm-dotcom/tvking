import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/tv/presentation/tv_dvr_timer.dart';
import 'package:tv_king/features/tv/presentation/tv_localized_format.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);

  Future<DvrTimerChoice?> select(
    WidgetTester tester,
    Future<void> Function() interact, {
    bool recording = false,
    DateTime? programEnd,
    DateTime? deadline,
  }) async {
    GoogleFonts.config.allowRuntimeFetching = false;
    tester.view.physicalSize = const Size(960, 540);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      const MaterialApp(
        locale: Locale('fr'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        home: Scaffold(),
      ),
    );
    await tester.pumpAndSettle();
    final result = showDvrTimer(
      tester.element(find.byType(Scaffold)),
      recording: recording,
      programEnd: programEnd,
      deadline: deadline,
    );
    await tester.pumpAndSettle();
    expect(find.textContaining('changes de chaîne'), findsOneWidget);
    await interact();
    await tester.pumpAndSettle();
    expect(find.byType(Dialog), findsNothing);
    expect(find.byType(Scaffold), findsOneWidget);
    return result;
  }

  Future<void> press(WidgetTester tester, LogicalKeyboardKey key) async {
    await tester.sendKeyEvent(key);
    await tester.pumpAndSettle();
  }

  void expectDuration(DateTime until, DateTime before, Duration duration) {
    expect(until.isBefore(before.add(duration)), isFalse);
    expect(until.isAfter(DateTime.now().add(duration)), isFalse);
  }

  testWidgets('OK démarre sans minuteur, puis OK en capture demande un arrêt', (
    tester,
  ) async {
    final start = await select(
      tester,
      () => press(tester, LogicalKeyboardKey.select),
    );
    expect(start!.stop, isFalse);
    expect(start.until, isNull);
    final stop = await select(
      tester,
      () => press(tester, LogicalKeyboardKey.enter),
      recording: true,
    );
    expect(stop!.stop, isTrue);
    expect(stop.until, isNull);
  });

  testWidgets(
    'En 540p la télécommande défile sur les cinq durées puis remonte',
    (tester) async {
      final before = DateTime.now();
      final choice = await select(tester, () async {
        expect(find.text('Fin de l’émission'), findsNothing);
        for (final duration in [
          '15 min',
          '30 min',
          '1 h 0 min',
          '1 h 30 min',
          '2 h 0 min',
        ]) {
          await press(tester, LogicalKeyboardKey.arrowDown);
          expect(find.text(duration).hitTestable(), findsOneWidget);
        }
        await press(tester, LogicalKeyboardKey.arrowUp);
        await press(tester, LogicalKeyboardKey.select);
      }, programEnd: before.subtract(const Duration(minutes: 5)));
      expect(choice!.stop, isFalse);
      expectDuration(choice.until!, before, const Duration(minutes: 90));
    },
  );

  testWidgets(
    'La fin du guide se sélectionne au toucher avec ou sans capture',
    (tester) async {
      final end = DateTime.now().toUtc().add(const Duration(minutes: 47));
      for (final active in [false, true]) {
        final choice = await select(
          tester,
          () async {
            final context = tester.element(find.byType(Dialog));
            expect(find.text(tvTime(context, end.toLocal())), findsOneWidget);
            await tester.tap(find.text('Fin de l’émission'));
          },
          programEnd: end,
          recording: active,
        );
        expect(choice!.stop, isFalse);
        expect(choice.until, end.toLocal());
      }
    },
  );

  testWidgets('Prolonger conserve le temps restant et ajoute quinze minutes', (
    tester,
  ) async {
    final deadline = DateTime.now().add(const Duration(minutes: 40));
    final choice = await select(
      tester,
      () async {
        final context = tester.element(find.byType(Dialog));
        expect(
          find.text('Arrêt prévu · ${tvTime(context, deadline)}'),
          findsOneWidget,
        );
        await press(tester, LogicalKeyboardKey.arrowDown);
        await press(tester, LogicalKeyboardKey.select);
      },
      recording: true,
      deadline: deadline,
    );
    expect(choice!.until, deadline.add(const Duration(minutes: 15)));
  });

  testWidgets(
    'Sans échéance future, les quinze minutes partent de maintenant',
    (tester) async {
      final before = DateTime.now();
      final choice = await select(
        tester,
        () => tester.tap(find.text('Prolonger de 15 min')),
        recording: true,
        deadline: before.subtract(const Duration(hours: 1)),
      );
      expectDuration(choice!.until!, before, const Duration(minutes: 15));
    },
  );

  testWidgets('Retirer le minuteur ne coupe pas la capture', (tester) async {
    final choice = await select(
      tester,
      () => tester.tap(find.text('Jusqu’à l’arrêt manuel')),
      recording: true,
      deadline: DateTime.now().add(const Duration(minutes: 8)),
    );
    expect(choice!.stop, isFalse);
    expect(choice.until, isNull);
  });

  testWidgets(
    'Retour, retour système et Annuler conservent la capture intacte',
    (tester) async {
      expect(
        await select(tester, () async {
          await tester.sendKeyEvent(
            LogicalKeyboardKey.goBack,
            // Le simulateur Android n'a pas de touche physique GoBack.
            physicalKey: PhysicalKeyboardKey.escape,
          );
        }, recording: true),
        isNull,
      );
      expect(
        await select(tester, () async {
          await tester.binding.handlePopRoute();
        }, recording: true),
        isNull,
      );
      expect(
        await select(
          tester,
          () => tester.tap(find.text('Annuler')),
          recording: true,
        ),
        isNull,
      );
    },
  );
}
