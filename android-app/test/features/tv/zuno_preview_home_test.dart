import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/tv/presentation/tv_live_preview.dart';

void main() {
  for (final scenario in ['attente', 'actif', 'libération', 'plein écran']) {
    testWidgets('Aperçu TV, Home pendant $scenario', (tester) async {
      SharedPreferences.setMockInitialValues({});
      final messenger = tester.binding.defaultBinaryMessenger;
      final views = <MethodChannel>[];
      final commands = <String>[];
      final release = Completer<void>();
      final lifecycle = tester.binding.handleAppLifecycleStateChanged;
      messenger.setMockMethodCallHandler(SystemChannels.platform_views,
          (call) async {
        if (call.method == 'create') {
          final id = (call.arguments as Map)['id'] as int;
          final view = MethodChannel('native_video_player/$id');
          views.add(view);
          messenger.setMockMethodCallHandler(view, (command) async {
            if (command.method == 'setUrl') {
              commands.add((command.arguments as Map)['url'] as String);
            }
            if (command.method == 'dispose') {
              commands.add('dispose');
              if (scenario == 'libération') await release.future;
            }
            return null;
          });
        }
        return null;
      });

      Future<void> focus(String id) => tester.pumpWidget(MaterialApp(
            home: TvLivePreview(
              channel: Channel(
                id: id,
                name: id,
                category: 'Test',
                streamUrl: 'https://fixture.invalid/$id.ts',
                isLive: true,
              ),
            ),
          ));
      Future<void> settle() async {
        await tester.pump(const Duration(milliseconds: 1550));
        await tester.pump();
        await tester.pump();
      }

      try {
        await focus('A');
        final early = scenario == 'attente';
        if (!early) {
          await settle();
          expect(commands, ['https://fixture.invalid/A.ts']);
        }
        if (scenario == 'libération') {
          await focus('B');
          await tester.pump(const Duration(milliseconds: 1550));
        }
        lifecycle(AppLifecycleState.inactive);
        lifecycle(AppLifecycleState.hidden);
        lifecycle(AppLifecycleState.paused);
        if (scenario == 'plein écran') await TvLivePreview.releaseActive();
        release.complete();
        await settle();
        await tester.pump(const Duration(seconds: 45));
        final expected = <String>[
          if (!early) ...['https://fixture.invalid/A.ts', 'dispose'],
        ];
        expect(commands, expected, reason: 'Aucun aperçu après Home');
        expect(views, hasLength(early ? 0 : 1));
        lifecycle(AppLifecycleState.hidden);
        lifecycle(AppLifecycleState.inactive);
        lifecycle(AppLifecycleState.resumed);
        await settle();
        if (scenario != 'plein écran') {
          final id = scenario == 'libération' ? 'B' : 'A';
          expected.add('https://fixture.invalid/$id.ts');
        }
        expect(commands, expected, reason: 'Seul le dernier focus peut revenir');
      } finally {
        if (!release.isCompleted) release.complete();
        lifecycle(AppLifecycleState.resumed);
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
        for (final view in views) {
          messenger.setMockMethodCallHandler(view, null);
        }
        messenger.setMockMethodCallHandler(SystemChannels.platform_views, null);
      }
    }, variant: TargetPlatformVariant.only(TargetPlatform.android));
  }
}
