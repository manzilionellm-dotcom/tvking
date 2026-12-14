import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/tv/presentation/tv_live_preview.dart';

void main() {
  for (final removePreview in [false, true]) {
    testWidgets('OK attend la libération native après un changement de focus '
        '(aperçu démonté : $removePreview)', (tester) async {
      SharedPreferences.setMockInitialValues(<String, Object>{});
      final messenger = tester.binding.defaultBinaryMessenger;
      final channels = <MethodChannel>[];
      final androidReleased = Completer<void>();
      var disposals = 0;
      messenger.setMockMethodCallHandler(SystemChannels.platform_views, (
        call,
      ) async {
        if (call.method == 'create') {
          final id = (call.arguments as Map)['id'];
          final channel = MethodChannel('native_video_player/$id');
          channels.add(channel);
          messenger.setMockMethodCallHandler(channel, (command) async {
            if (command.method == 'dispose') {
              disposals++;
              await androidReleased.future;
            }
            return null;
          });
        }
        return null;
      });

      Future<void> showChannel(String id) => tester.pumpWidget(
        MaterialApp(
          home: TvLivePreview(
            channel: Channel(
              id: id,
              name: id,
              category: 'Test',
              streamUrl: 'https://fixture.invalid/$id.ts',
              isLive: true,
            ),
            debounce: const Duration(milliseconds: 20),
          ),
        ),
      );
      try {
        await showChannel('A');
        for (var i = 0; i < 4; i++) {
          await tester.pump(const Duration(milliseconds: 25));
        }
        expect(channels, hasLength(1));
        // A se ferme pendant que le focus passe sur B. Sur une petite
        // box, l'accusé Android peut arriver après le prochain appui.
        await showChannel('B');
        if (removePreview) {
          await tester.pumpWidget(const SizedBox());
        } else {
          await tester.pump(const Duration(milliseconds: 25));
        }
        expect(disposals, 1);
        expect(channels, hasLength(1));
        var canOpenFullscreen = false;
        final transition = TvLivePreview.releaseActive().then((_) {
          canOpenFullscreen = true;
        });
        await tester.pump();
        expect(canOpenFullscreen, isFalse);
        androidReleased.complete();
        await tester.pump();
        await transition;
        expect(canOpenFullscreen, isTrue);
        await tester.pump(const Duration(seconds: 2));
        expect(channels, hasLength(1), reason: 'B a été annulée par OK');
        expect(disposals, 1);
        expect(tester.takeException(), isNull);
      } finally {
        if (!androidReleased.isCompleted) androidReleased.complete();
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
        for (final channel in channels) {
          messenger.setMockMethodCallHandler(channel, null);
        }
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }
}
