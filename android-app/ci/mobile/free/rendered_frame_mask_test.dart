import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/player/presentation/video_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';
import '../../support/premium_capture_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(preparePremiumCaptureFonts);
  testWidgets('Une première image native acceptée retire la carte au rendu suivant', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    int? id;
    messenger.setMockMethodCallHandler(SystemChannels.platform_views,(call) async {
      if(call.method=='create') {
        id=call.arguments['id'] as int;
        messenger.setMockMethodCallHandler(MethodChannel('novatube_video/$id'),(call)async=>null);
      }
      return null;
    });
    addTearDown(()=>messenger.setMockMethodCallHandler(SystemChannels.platform_views,null));
    Future<void> event(String method,Object? value) async {
      await messenger.handlePlatformMessage('novatube_video/$id',const StandardMethodCodec().encodeMethodCall(MethodCall(method,value)),(_){});
      await tester.idle();
    }
    await tester.pumpWidget(const MaterialApp(
      supportedLocales: AppLocalizations.supportedLocales,localizationsDelegates:AppLocalizations.localizationsDelegates,
      home:VideoPlayerScreen(channel:Channel(id:'a',name:'LAB A',category:'LAB',streamUrl:'http://127.0.0.1:18453/a',isLive:true))));
    await tester.pump();
    expect(id,isNotNull);
    final splash=find.byWidgetPredicate((w)=>w.runtimeType.toString()=='_ZapSplash');
    expect(splash,findsOneWidget);
    await event('ack',0);
    await event('videoFormat',<String,Object>{'width':1920,'height':1080});
    await tester.pump(const Duration(milliseconds:16));
    expect(splash,findsOneWidget,reason:'Le format annoncé ne prouve aucune image');
    await event('firstFrame',null);
    await tester.pump(const Duration(milliseconds:16));
    expect(splash,findsNothing,reason:'L’image native est rendue ; la carte doit disparaître au prochain rendu, sans tap ni événement buffering/playing.');
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
