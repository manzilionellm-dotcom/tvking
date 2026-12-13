import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/tv/presentation/tv_cinematic_home.dart';
import 'package:tv_king/features/tv/presentation/tv_tonight.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching=false;
    for (final name in ['Inter-Regular','Inter-Medium','Inter-SemiBold','Inter-Bold','Oswald-Medium','JetBrainsMono-Regular']) {
      final data=ByteData.sublistView(File('assets/fonts/$name.ttf').readAsBytesSync());
      final loader=FontLoader(name)..addFont(Future.value(data));
      await loader.load();
    }
    final loader=FontLoader('MaterialIcons')..addFont(Future.value(ByteData.sublistView(
      File('${Platform.environment["FLUTTER_ROOT"]}/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf').readAsBytesSync())));
    await loader.load();
    for (final weight in [FontWeight.w400,FontWeight.w500,FontWeight.w600,FontWeight.w700]) {
      GoogleFonts.inter(fontWeight:weight);
    }
    await GoogleFonts.pendingFonts();
  });
  for (final size in [const Size(1280,720),const Size(390,844),const Size(800,600)]) {
    testWidgets('Accueil MAX, contenu sans illustration $size',(tester) async {
      final folder=Platform.environment['MAX_OUTPUT'];
      tester.view.devicePixelRatio=1;
      tester.view.physicalSize=size;
      addTearDown(tester.view.reset);
      final key=GlobalKey();
      void action(){}
      await tester.pumpWidget(MaterialApp(locale:const Locale('fr'),
        supportedLocales:AppLocalizations.supportedLocales,
        localizationsDelegates:AppLocalizations.localizationsDelegates,
        home:RepaintBoundary(key:key,child:Material(color:Colors.black, child:
          TvCinematicHome(board:const TonightBoard(),blur:false,compact:size.width<1000,
            onLive:action,onFilms:action,onSeries:action,onFavorites:action,
            onServer:action,onSettings:action,onPlay:(_){})))));
      await tester.pump(const Duration(milliseconds:500));
      await tester.pump(const Duration(milliseconds:500));
      final rect=tester.getRect(find.byIcon(Icons.live_tv_rounded).first);
      final nav=tester.getRect(find.byType(ListView).last);
      if (folder!=null) {
        final name='$folder/accueil-${size.width.toInt()}';
        final boundary=key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
        await tester.runAsync(() async {
          final img=await boundary.toImage();
          final bytes=await img.toByteData(format:ui.ImageByteFormat.png);
          File('$name.png').writeAsBytesSync(bytes!.buffer.asUint8List());
          File('$name.json').writeAsStringSync(jsonEncode({'size':[size.width,size.height],
            'icon':[rect.left,rect.top,rect.width,rect.height],
            'nav':[nav.left,nav.top,nav.width,nav.height]}));
          img.dispose();
        });
      }
      expect(tester.takeException(),isNull);
    });
  }
}
