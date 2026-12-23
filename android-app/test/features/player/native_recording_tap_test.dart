import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';

// Exécuter avec les options Play de production (PLAY_BUILD=true,
// ZUNO_FREE_PLAYER=true, ZUNO_EDITION=auto) SANS définir ZUNO_DVR, puis
// avec les surcharges true et false. Vérifier la requête PlatformView
// réellement sérialisée, avant que la fabrique Kotlin crée le lecteur.
void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = binding.defaultBinaryMessenger;
  const explicit = bool.hasEnvironment('ZUNO_DVR');
  const adaptive = bool.fromEnvironment('PLAY_BUILD') &&
      String.fromEnvironment('ZUNO_EDITION') == 'auto';
  const enabled = explicit ? bool.fromEnvironment('ZUNO_DVR') : adaptive;

  for (final vod in <bool>[false, true]) {
    testWidgets('Création Android du lecteur ${vod ? 'VOD' : 'direct'} '
        '(Play auto=$adaptive, option explicite=$explicit, DVR=$enabled)',
        (tester) async {
      NativeVideoController.audiblePlayers.debugReset();
      final controller = NativeVideoController(openAsVod: vod);
      final requests = <Map<Object?, Object?>>[];
      final channels = <MethodChannel>[];
      messenger.setMockMethodCallHandler(SystemChannels.platform_views, (call) async {
        if (call.method != 'create') return null;
        final args = Map<Object?, Object?>.from(call.arguments as Map);
        requests.add(args);
        final channel = MethodChannel('native_video_player/${args['id']}');
        channels.add(channel);
        messenger.setMockMethodCallHandler(channel, (_) async => null);
        return null;
      });
      addTearDown(() async {
        await controller.releaseNative();
        controller.dispose();
        for (final channel in channels) {
          messenger.setMockMethodCallHandler(channel, null);
        }
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
        NativeVideoController.audiblePlayers.debugReset();
      });
      await tester.pumpWidget(Directionality(
        textDirection: TextDirection.ltr,
        child: NativeVideoView(controller: controller),
      ));
      await tester.pumpAndSettle();
      expect(kNovaDvrLab, enabled);
      expect(requests, hasLength(1));
      expect(requests.single['viewType'], 'native_video_player/view');
      final bytes = requests.single['params'] as Uint8List?;
      final params = bytes == null
          ? null
          : const StandardMessageCodec().decodeMessage(ByteData.sublistView(bytes));
      expect(params, enabled && !vod ? <String, bool>{'recordingTap': true} : null);
    });
  }
}
