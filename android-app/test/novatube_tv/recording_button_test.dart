import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/tv/presentation/tv_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(installAhemFonts);
  tearDownAll(removeAhemFonts);
  testWidgets(
    'REC réagit au toucher, ignore un deuxième démarrage et affiche Stop puis Réessayer',
    (tester) async {
      GoogleFonts.config.allowRuntimeFetching = false;
      var taps = 0;
      var active = false;
      var pending = false;
      var failed = false;
      late StateSetter update;

      await tester.pumpWidget(
        MaterialApp(
          locale: const Locale('fr'),
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: Scaffold(
            body: Center(
              child: StatefulBuilder(
                builder: (_, setState) {
                  update = setState;
                  return TvRecordingButton(
                    active: active,
                    starting: pending,
                    failed: failed,
                    focused: false,
                    onPressed: () {
                      taps++;
                      setState(() {
                        if (active) {
                          active = false;
                        } else {
                          pending = true;
                          failed = false;
                        }
                      });
                    },
                  );
                },
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final rect = tester.getRect(find.byType(TvRecordingButton));
      expect(rect.width, greaterThanOrEqualTo(48));
      expect(rect.height, greaterThanOrEqualTo(48));
      expect(find.text('REC'), findsOneWidget);
      await tester.tapAt(rect.topLeft + const Offset(2, 2));
      await tester.pump();
      expect(taps, 1);
      expect(find.text('Préparation…'), findsOneWidget);
      expect(find.byIcon(Icons.hourglass_top_rounded), findsOneWidget);
      await tester.tapAt(rect.center);
      await tester.pump();
      expect(taps, 1);
      update(() {
        pending = false;
        active = true;
      });
      await tester.pump();
      expect(find.text('Stop'), findsOneWidget);
      expect(find.byIcon(Icons.stop_rounded), findsOneWidget);
      await tester.tapAt(rect.center);
      await tester.pump();
      expect(taps, 2);
      expect(find.text('REC'), findsOneWidget);
      update(() {
        failed = true;
      });
      await tester.pump();
      expect(find.text('Réessayer'), findsOneWidget);
      await tester.tap(find.text('Réessayer'));
      await tester.pump();
      expect(taps, 3);
      expect(find.text('Préparation…'), findsOneWidget);
    },
  );
}
