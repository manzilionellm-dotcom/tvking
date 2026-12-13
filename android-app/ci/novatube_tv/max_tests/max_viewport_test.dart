import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/cast/data/cast_platform.dart';
import 'package:tv_king/features/tv/core/max_viewport.dart';
import 'package:tv_king/features/tv/presentation/tv_scaled_viewport.dart';

void main() {
  testWidgets('MAX • fenêtre, densité, insets et mise à échelle du texte', (tester) async {
    const channel=MethodChannel('com.sevenmotion.zuno/cast-capability');
    final messenger=TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    var phone=false;
    messenger.setMockMethodCallHandler(channel,(c) async=>phone);
    addTearDown(() async {
      messenger.setMockMethodCallHandler(channel,null);
      tester.view.reset();
      tester.platformDispatcher.clearTextScaleFactorTestValue();
      await CastPlatform.initializeZuno();
    });
    final rows=<Map<String,Object>>[];
    const k=ValueKey('surface');
    for (final (width,height,dpr,handset) in <(double,double,double,bool)>[
      (1280,720,1.3333333333333,false),(1920,1080,2,false),(3840,2160,4,false),
      for (final w in [320.0,360.0,390.0,412.0,480.0,600.0,800.0,1024.0]) ...[
        (w*2,w*4,2,true),(w*4,w*2,2,true)],
      (1200,900,2,true)]) {
      phone=handset;
      await CastPlatform.initializeZuno();
      expect(CastPlatform.isAndroidHandset,handset);
      tester.view.devicePixelRatio=dpr;
      tester.view.physicalSize=Size(width,height);
      tester.view.padding=FakeViewPadding(top:phone?48:0,bottom:phone?32:0);
      for (final factor in [1.0,1.3,1.5,2.0]) {
        tester.platformDispatcher.textScaleFactorTestValue=factor;
        late double sample;
        await tester.pumpWidget(MaterialApp(home:TvScaledViewport(
          child:MaxViewport(child:Builder(builder:(c) {
            sample=MediaQuery.textScalerOf(c).scale(16);
            return Padding(padding:phone?EdgeInsets.zero:MaxMetrics.tvSafety(MediaQuery.of(c)),
              child:const SizedBox.expand(key:k));
          })))));
        await tester.pump();
        final rect=tester.getRect(find.byKey(k));
        final size=tester.getSize(find.byKey(k));
        expect(sample,closeTo(factor*16,.02));
        expect(rect.width*dpr,closeTo(phone?width:width*.9,.02));
        expect(rect.height*dpr,closeTo(phone?height-80:height*.9,.02));
        rows.add({'screen_px':[width,height],'dpr':dpr,'handset':phone,'scale':factor,
          'text16':sample,'safe_logical':[size.width,size.height],
          'safe_screen_px':[rect.width*dpr,rect.height*dpr]});
      }
    }
    final dir=Platform.environment['MAX_OUTPUT'];
    if (dir!=null) File('$dir/viewport.json').writeAsStringSync(jsonEncode(rows));
  });
}
