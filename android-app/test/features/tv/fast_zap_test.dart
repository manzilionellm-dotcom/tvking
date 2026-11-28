import 'package:flutter_test/flutter_test.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/player/domain/reconnect_plan.dart';
import 'package:tv_king/features/tv/core/tv_zap.dart';

void main() {
  const delay = Duration(milliseconds: ReconnectPlan.zapSettleMs);

  testWidgets('relâcher la touche ouvre une seule fois avant la fin du délai', (
    tester,
  ) async {
    final gate = TvZapCommit<int>();
    var opens = 0;
    gate.arm(delay, () => opens++, releaseKey: 1);
    await tester.pump(const Duration(milliseconds: 40));
    expect(gate.release(2), isFalse);
    expect(opens, 0);
    expect(gate.release(1), isTrue);
    expect(opens, 1);
    expect(gate.release(1), isFalse);
    await tester.pump(delay);
    expect(opens, 1);
  });

  testWidgets(
    'répétitions, absence de relâchement et perte de focus gardent le délai',
    (tester) async {
      final gate = TvZapCommit<int>();
      final opened = <int>[];
      gate.arm(delay, () => opened.add(1), releaseKey: 1);
      await tester.pump(const Duration(milliseconds: 70));
      gate.arm(delay, () => opened.add(2));
      expect(gate.release(1), isFalse);
      await tester.pump(const Duration(milliseconds: 70));
      gate.arm(delay, () => opened.add(3));
      expect(opened, isEmpty);
      await tester.pump(delay);
      expect(opened, [3]);
      gate.arm(delay, () => opened.add(4), releaseKey: 2);
      gate.forgetRelease();
      expect(gate.release(2), isFalse);
      await tester.pump(delay);
      expect(opened, [3, 4]);
      gate.arm(delay, () => opened.add(5), releaseKey: 1);
      gate.cancel();
      expect(gate.release(1), isFalse);
      await tester.pump(delay);
      expect(opened, [3, 4]);
    },
  );

  test('le même id EPG ne déverrouille ni une variante adulte ni un film', () {
    Channel item(String name, String category, {bool live = true}) => Channel(
      id: 'shared',
      name: name,
      category: category,
      streamUrl: 'https://example.invalid/item',
      isLive: live,
    );
    expect(tvMayPreviewZapChannel(item('News', 'News')), isTrue);
    expect(tvMayPreviewZapChannel(item('XXX', 'Adult')), isFalse);
    expect(
      tvMayPreviewZapChannel(item('Cinema', 'Movies', live: false)),
      isFalse,
    );
  });

  test(
    'l’image doit venir d’un rendu de la source acquittée',
    () {
      final player = NativeVideoController();
      addTearDown(player.dispose);
      player.applyBackendEvent('firstFrame', null);
      expect(player.hasRenderedCurrentSource, isTrue);
      player.setUrl('https://example.invalid/next');
      player.applyBackendEvent('firstFrame', null);
      expect(player.hasRenderedCurrentSource, isFalse);
      player.applyBackendEvent('ack', 1);
      player.applyBackendEvent('playing', true);
      player.applyBackendEvent('position', 100);
      expect(player.firstFrame, isTrue);
      expect(player.hasRenderedCurrentSource, isFalse);
      player.applyBackendEvent('firstFrame', null);
      expect(player.hasRenderedCurrentSource, isTrue);
      player.applyBackendEvent('reopen', null);
      expect(player.hasRenderedCurrentSource, isFalse);
    },
  );
}
