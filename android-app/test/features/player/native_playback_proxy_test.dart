import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:native_video_player/native_video_player.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final calls = <MethodCall>[];
  final channels = <MethodChannel>[];
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  setUp(() {
    calls.clear();
    channels.clear();
    NativeVideoController.backendFactory = null;
    NativeVideoController.playbackProxyForUrl = null;
    NativeVideoController.audiblePlayers.debugReset();
    messenger.setMockMethodCallHandler(SystemChannels.platform_views, (
      call,
    ) async {
      if (call.method == 'create') {
        final id = (call.arguments as Map)['id'] as int;
        final channel = MethodChannel('native_video_player/$id');
        channels.add(channel);
        messenger.setMockMethodCallHandler(channel, (call) async {
          calls.add(call);
          return null;
        });
      }
      return null;
    });
  });

  tearDown(() {
    for (final channel in channels) {
      messenger.setMockMethodCallHandler(channel, null);
    }
    messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
    NativeVideoController.playbackProxyForUrl = null;
    NativeVideoController.audiblePlayers.debugReset();
  });

  Future<void> attach(
    WidgetTester tester,
    NativeVideoController controller,
  ) async {
    await tester.pumpWidget(
      Directionality(
        textDirection: TextDirection.ltr,
        child: SizedBox(
          width: 320,
          height: 180,
          child: NativeVideoView(controller: controller),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('les erreurs réseau sont bornées à la source courante', (tester) async {
    final controller = NativeVideoController(initialUrl: 'https://source.example.invalid/initial.ts');
    addTearDown(() async {
      await controller.releaseNative();
      controller.dispose();
    });
    await attach(tester, controller);
    controller.applyBackendEvent('error', {'proxyFailure': 'connection'});
    expect(controller.proxyFailure, NativeProxyFailure.connection);
    expect(controller.proxyNeedsUserAction, isFalse);
    controller.applyBackendEvent('error', {'proxyFailure': 'stream'});
    expect(controller.proxyFailure, NativeProxyFailure.stream);
    controller.applyBackendEvent('error', 'https://source.example.invalid/private');
    expect(controller.proxyFailure, isNull);
    controller.applyBackendEvent('error', {'proxyFailure': 'authentication'});
    expect(controller.proxyNeedsUserAction, isTrue);
    controller.setUrl('https://other.example.invalid/direct.ts');
    expect(controller.proxyFailure, isNull);
    controller.applyBackendEvent('error', {'proxyFailure': 'configuration'});
    expect(controller.proxyFailure, isNull);
  });

  for (final pending in [false, true]) {
    testWidgets(
      'route figée pour ${pending ? 'un zap avant attach' : 'la première URL'}',
      (tester) async {
        final proxy = <String, Object?>{
          'host': 'relay.example.invalid',
          'port': 8080,
          'username': 'fixture-user',
          'password': 'fixture-secret',
        };
        NativeVideoController.playbackProxyForUrl = (_) => proxy;
        final controller = NativeVideoController(
          initialUrl: 'https://source.example.invalid/initial.ts',
        );
        addTearDown(() async {
          await controller.releaseNative();
          controller.dispose();
        });
        if (pending) {
          controller.setUrl(
            'https://source.example.invalid/film.mp4',
            vod: true,
            startAt: const Duration(seconds: 42),
            preferredAudio: 'fr',
            preferredText: 'en',
          );
          proxy['host'] = 'changed.example.invalid';
        }
        await attach(tester, controller);
        final opens = calls.where((call) => call.method == 'setUrl').toList();
        expect(opens, hasLength(1));
        final args = Map<String, dynamic>.from(opens.single.arguments as Map);
        expect((args['httpProxy'] as Map)['host'], 'relay.example.invalid');
        expect(args['epoch'], pending ? 1 : 0);
        if (pending) {
          expect(args['vod'], isTrue);
          expect(args['startMs'], 42000);
          expect(args['preferredAudio'], 'fr');
          expect(args['preferredText'], 'en');
        }

        // La désactivation est respectée au prochain zap, sans réutiliser
        // la carte de l'ouverture précédente ni modifier son bail audio.
        NativeVideoController.playbackProxyForUrl = (_) => null;
        controller.setUrl('https://other.example.invalid/direct.ts');
        await tester.pump();
        final last = Map<String, dynamic>.from(
          calls.lastWhere((call) => call.method == 'setUrl').arguments as Map,
        );
        expect(last.containsKey('httpProxy'), isFalse);
        expect(last['epoch'], pending ? 2 : 1);
      },
    );
  }

  testWidgets('option absente : les arguments du lecteur restent identiques', (
    tester,
  ) async {
    final controller = NativeVideoController(
      initialUrl: 'https://source.example.invalid/initial.ts',
    );
    addTearDown(() async {
      await controller.releaseNative();
      controller.dispose();
    });
    await attach(tester, controller);
    final open = calls.singleWhere((call) => call.method == 'setUrl');
    expect(open.arguments, {
      'url': 'https://source.example.invalid/initial.ts',
      'epoch': 0,
    });
  });
}
