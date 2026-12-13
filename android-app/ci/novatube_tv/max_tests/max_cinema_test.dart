import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/tv/presentation/tv_cinema_common.dart';
import 'package:tv_king/features/tv/presentation/tv_cinema_detail_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import 'ahem_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('MAX cinéma • densités de grille et agrandissement', () {
    for (final (width, columns) in [(640.0, 4), (800.0, 5), (920.0, 6)]) {
      expect(MaxCinemaMetrics.columns(width, TextScaler.noScaling), columns);
      expect(
        MaxCinemaMetrics.columns(width, const TextScaler.linear(2)),
        lessThan(columns),
      );
    }
    expect(MaxCinemaMetrics.columns(100, TextScaler.noScaling), 1);
    expect(MaxCinemaMetrics.cardHeight(140, TextScaler.noScaling),
        greaterThan(210));
  });

  testWidgets('MAX cinéma • longs textes, sans visuel et RTL', (tester) async {
    installAhemFonts();
    addTearDown(removeAhemFonts);
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    tester.view.devicePixelRatio = 1;
    final title = List.filled(15, 'Titre long').join(' ');
    final plot = List.filled(100, 'Synopsis de mesure').join(' ');
    for (final size in [
      const Size(320, 640), const Size(640, 320), const Size(800, 600),
      const Size(960, 540), const Size(1280, 720),
    ]) {
      tester.view.physicalSize = size;
      for (final factor in [1.0, 1.3, 1.5, 2.0]) {
        final locale = Locale(factor == 2 ? 'ar' : 'fr');
        await tester.pumpWidget(MaterialApp(
          locale: locale,
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: MediaQuery(
            data: MediaQueryData(size: size, textScaler: TextScaler.linear(factor)),
            child: Scaffold(
              body: MaxCinemaDetail(
                title: title,
                meta: const [],
                plot: plot,
                actions: [
                  CinemaPill(
                    icon: Icons.play_arrow_rounded,
                    label: 'Lecture du premier épisode',
                    onSelect: () {},
                  ),
                ],
              ),
            ),
          ),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: '$size × $factor');
        expect(find.text(title), findsOneWidget);
        expect(find.text(plot), findsOneWidget);
        expect(find.textContaining('★'), findsNothing);
        expect(tester.getSize(find.byType(CinemaPill).first).height,
            greaterThanOrEqualTo(48));
        expect(Directionality.of(tester.element(find.text(title))),
            locale.languageCode == 'ar' ? TextDirection.rtl : TextDirection.ltr);
      }
    }
  });
}
