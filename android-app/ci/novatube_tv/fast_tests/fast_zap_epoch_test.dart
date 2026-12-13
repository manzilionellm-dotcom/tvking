import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:native_video_player/native_video_player.dart';

// Moteur factice sans réseau. Les URL restent dans le test local.
class _Probe extends NativeVideoBackend {
  final opens = <Map<String, dynamic>>[];

  @override
  void bind(NativeVideoController controller) {}
  @override
  void open(Map<String, dynamic> args) => opens.add(args);
  @override
  void play() {}
  @override
  void pause() {}
  @override
  void seekTo(Duration position) {}
  @override
  void selectTrack(NativeTrack track) {}
  @override
  void disableSubtitles() {}
  @override
  Widget buildView(BuildContext context) => const SizedBox();
  @override
  void dispose() {}
}

void main() {
  test('un écouteur qui change de chaîne invalide la commande en cours', () {
    final previous = NativeVideoController.backendFactory;
    final probe = _Probe();
    NativeVideoController.backendFactory = () => probe;
    addTearDown(() => NativeVideoController.backendFactory = previous);
    final controller = NativeVideoController();
    addTearDown(controller.dispose);
    var switched = false;
    controller.addListener(() {
      if (switched) return;
      switched = true;
      controller.setUrl('https://mire.invalid/B');
    });
    controller.setUrl('https://mire.invalid/A');
    expect(probe.opens, hasLength(1));
    expect(probe.opens.single['url'], 'https://mire.invalid/B');
    expect(probe.opens.single['epoch'], 2);
    controller.applyBackendEvent(
      'firstFrame', {'view': 7, 'epoch': 1, 'timeMs': 3200},
    );
    expect(controller.hasRenderedCurrentSource, isFalse);
    controller.applyBackendEvent(
      'firstFrame', {'view': 7, 'epoch': 2, 'timeMs': 3800},
    );
    expect(controller.hasRenderedCurrentSource, isTrue);
  });
}
