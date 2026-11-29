import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/playback/stream_slot.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/player/presentation/video_player_screen.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

import '../../support/premium_capture_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(preparePremiumCaptureFonts);

  for (final formatFirst in [true, false]) {
    final sequence = formatFirst ? 'avec format connu' : 'avant le format';
    testWidgets('Le premier rendu $sequence retire le carton sans position',
        (tester) async {
      // Chaque scénario démarre avec sa propre file de réclamations et son horloge de test.
      StreamSlot.instance.resetForTest();
      SharedPreferences.setMockInitialValues({});
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      int? id;
      messenger.setMockMethodCallHandler(SystemChannels.platform_views,
          (call) async {
        if (call.method == 'create') {
          id = call.arguments['id'] as int;
          messenger.setMockMethodCallHandler(
              MethodChannel('novatube_video/$id'), (call) async => null);
        }
        return null;
      });
      addTearDown(() {
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
        if (id != null) {
          messenger.setMockMethodCallHandler(MethodChannel('novatube_video/$id'), null);
        }
      });
      Future<void> event(String method, Object? value) async {
        await messenger.handlePlatformMessage(
            'novatube_video/$id',
            const StandardMethodCodec().encodeMethodCall(MethodCall(method, value)),
            (_) {});
        await tester.idle();
      }

      await tester.pumpWidget(const MaterialApp(
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          home: VideoPlayerScreen(channel: Channel(
              id: 'a', name: 'LAB A', category: 'LAB',
              streamUrl: 'http://127.0.0.1:18453/a', isLive: true))));
      await tester.pump();
      expect(id, isNotNull);
      expect(StreamSlot.instance.owns(tester.state(find.byType(VideoPlayerScreen))), isTrue,
          reason: 'Le lecteur a obtenu le droit de lecture avant les événements');
      final splash = find.byWidgetPredicate((w) => w.runtimeType.toString() == '_ZapSplash');
      expect(splash, findsOneWidget);

      await event('firstFrame', null);
      await event('ack', 0);
      if (formatFirst) {
        await event('videoFormat', <String, Object>{'width': 1920, 'height': 1080});
      }
      await tester.pump(const Duration(milliseconds: 16));
      expect(splash, findsOneWidget,
          reason: 'Un événement avant attribution ou une taille seule ne suffit pas');
      await event('firstFrame', null);
      await tester.pump(const Duration(milliseconds: 16));
      expect(splash, findsNothing, reason: 'Le premier rendu accepté retire le carton');
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
