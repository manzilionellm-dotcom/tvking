import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/playlists/domain/playlist.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_limits.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';

class _Bridge extends NovaDvrRuntime {
  final calls = <(int?, int?)>[];
  bool refused = false;
  bool visible = true;
  bool requireService = false;
  @override
  bool get requiresForeground => requireService;
  @override
  Future<bool> notificationsVisible() async => visible;
  @override
  Future<({bool exact, bool foreground})> sync(
      int? nextMs, int? untilMs) async {
    calls.add((nextMs, untilMs));
    return (exact: !refused, foreground: !refused && untilMs != null);
  }
}

class _Capture extends NovaDvrCapture {
  final finished = Completer<bool>();
  int stops = 0;
  bool opened = false;
  @override
  Future<bool> start(Channel channel, String title) async {
    opened = true;
    return true;
  }

  @override
  Future<void> stop() async {
    stops++;
    if (!finished.isCompleted) finished.complete(opened);
  }

  @override
  Future<bool> get done => finished.future;
}

DateTime at(int minute) => DateTime.utc(2035, 5, 4, 8, minute);
Channel ch(int n, {int playlist = 1}) => Channel(
    id: 'info-$n',
    name: 'Mire $n',
    category: 'Tests',
    streamUrl: 'http://example.invalid/$n.ts',
    isLive: true,
    playlistId: playlist);
EpgProgram show(Channel channel, int from, int to) => EpgProgram(
    channelId: channel.id,
    title: 'Direct',
    startTime: at(from).millisecondsSinceEpoch,
    stopTime: at(to).millisecondsSinceEpoch);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final a = ch(1),
      b = ch(2),
      c = ch(3),
      d = ch(4),
      e = ch(5),
      clone = ch(6, playlist: 2);
  late NovaDvr recorder;
  late _Bridge bridge;
  final captures = <_Capture>[];
  final sources = <Playlist>[];
  late DateTime clock;
  NovaDvr create() => NovaDvr.testing(
      now: () => clock,
      channels: () => [a, b, c, d, e, clone],
      sources: () => sources,
      factory: () {
        final capture = _Capture();
        captures.add(capture);
        return capture;
      },
      runtime: bridge);
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    clock = at(0);
    sources.clear();
    captures.clear();
    bridge = _Bridge();
    recorder = create();
  });
  tearDown(() => recorder.dispose());
  Future<void> settle() => Future<void>.delayed(Duration.zero);
  Future<void> tick(int m) async {
    clock = at(m);
    await recorder.tick();
    await settle();
  }

  test('notifications refusées, aucun REC autonome ni alarme silencieuse', () async {
    bridge.visible = false;
    expect(await recorder.schedule(a, show(a, 2, 7)), DvrResult.notificationsOff);
    expect(await recorder.startNow(a, 'Mire', at(5)), DvrResult.notificationsOff);
    expect(recorder.plans, isEmpty);
    expect(captures, isEmpty);
    final owner = Object();
    expect(await recorder.reserveManual(owner, a, null), DvrResult.saved);
    recorder.releaseManual(owner);
  }, skip: !kNovaDvrLab);
  test('un refus du FGS avant le téléchargement interdit toute ouverture réseau', () async {
    bridge.requireService = true;
    expect(await recorder.schedule(a, show(a, 1, 7)), DvrResult.saved);
    bridge.refused = true;
    await tick(1);
    expect(captures.single.opened, isFalse);
    expect(recorder.capturing, isFalse);
    expect(recorder.plans.single.status, DvrStatus.failed);
    expect(bridge.calls.last.$2, isNull);
  });
  test('prochaine alarme, protection du service, fin puis désarmement',
      () async {
    expect(await recorder.schedule(a, show(a, 1, 7)), DvrResult.saved);
    expect(await recorder.schedule(b, show(b, 9, 13)), DvrResult.saved);
    expect(bridge.calls.last, (at(1).millisecondsSinceEpoch, null));
    await tick(1);
    expect(bridge.calls.last,
        (at(9).millisecondsSinceEpoch, at(7).millisecondsSinceEpoch));
    expect(recorder.foreground, isTrue);
    await tick(7);
    expect(bridge.calls.last, (at(9).millisecondsSinceEpoch, null));
    expect(await recorder.cancel(recorder.plans.single.id), isTrue);
    expect(bridge.calls.last, (null, null));
    expect(recorder.foreground, isFalse);
  });
  test('refus Android signalé, minuterie au premier plan conservée', () async {
    bridge.refused = true;
    await recorder.schedule(a, show(a, 2, 7));
    await tick(2);
    expect(recorder.exact, isFalse);
    expect(recorder.foreground, isFalse);
    expect(recorder.capturing, isTrue);
    await tick(7);
    expect(captures.single.stops, 1);
  });
  test('seuls les créneaux à réveiller passent au service, marge comprise',
      () async {
    List<int> window(int from, int to) =>
        [at(from).millisecondsSinceEpoch, at(to).millisecondsSinceEpoch];
    await recorder.schedule(b, show(b, 12, 14));
    await recorder.schedule(a, show(a, 1, 6), extraMinutes: 5);
    expect(bridge.windows, [window(1, 11), window(12, 14)]);
    await recorder.setEnabled(false);
    expect(bridge.windows, isEmpty);
    await recorder.setEnabled(true);
    expect(bridge.windows, [window(1, 11), window(12, 14)]);
    await tick(3);
    expect(captures.single.opened, isTrue);
    expect(bridge.windows, [window(12, 14)]);
    await recorder.cancel(recorder.plans.last.id);
    expect(bridge.windows, isEmpty);
    await tick(11);
    expect(bridge.windows, isEmpty);
  });
  test(
      'quatre flux maximum, fermeture indépendante et échéance la plus tardive',
      () async {
    expect(await recorder.setLimit(5), isFalse);
    expect(await recorder.setLimit(4), isTrue);
    for (final (i, channel) in [a, b, c, d].indexed) {
      expect(await recorder.schedule(channel, show(channel, 2, 10 + i)),
          DvrResult.saved);
    }
    expect(await recorder.schedule(e, show(e, 3, 7)), DvrResult.conflict);
    expect(await recorder.setLimit(3), isFalse);
    await tick(2);
    expect(captures.where((it) => it.opened).length, 4);
    expect(bridge.calls.last.$2, at(13).millisecondsSinceEpoch);
    expect(recorder.canWatch(e), isFalse);
    expect(recorder.canWatch(a), isTrue);
    await tick(10);
    expect(recorder.canWatch(e), isTrue);
    expect(recorder.plans.length, 3);
    await recorder.cancel(recorder.activeFor(b)!.id);
    expect(recorder.plans.length, 2);
    await recorder.stopAll();
    expect(recorder.plans, isEmpty);
    expect(captures.map((it) => it.stops), everyElement(1));
  });
  test('DVR à horloge fixe, quatre départs simultanés même après rechargement',
      () async {
    expect(await recorder.setLimit(4), isTrue);
    for (final channel in [a, b]) {
      expect(await recorder.schedule(channel, show(channel, 2, 10)),
          DvrResult.saved);
    }
    final initial = recorder.plans.map((p) => p.id).toSet();
    expect(initial, hasLength(2));
    recorder.dispose();
    recorder = create();
    await recorder.initialize();
    expect(recorder.plans.map((p) => p.id).toSet(), initial);
    for (final channel in [c, d]) {
      expect(await recorder.schedule(channel, show(channel, 2, 10)),
          DvrResult.saved);
    }
    expect(recorder.plans.map((p) => p.id).toSet(), hasLength(4));
    await tick(2);
    expect(captures.where((it) => it.opened), hasLength(4));
    await recorder.cancel(recorder.activeFor(b)!.id);
    expect(recorder.activeFor(b), isNull);
    for (final channel in [a, c, d]) {
      expect(recorder.activeFor(channel), isNotNull);
    }
    await recorder.stopAll();
    expect(captures.map((it) => it.stops), everyElement(1));
  });
  test('un même créneau peut recouvrir deux réservations contiguës', () async {
    await recorder.setLimit(2);
    await recorder.schedule(a, show(a, 1, 3));
    await recorder.schedule(b, show(b, 3, 5));
    expect(await recorder.schedule(c, show(c, 1, 5)), DvrResult.saved);
    await tick(1);
    await tick(3);
    expect(captures.length, 3);
    expect(captures.first.stops, 1);
    expect(recorder.plans.where((p) => p.status == DvrStatus.recording),
        hasLength(2));
  });
  test('un même flux ne peut pas avoir deux fichiers simultanés', () async {
    await recorder.setLimit(4);
    expect(await recorder.schedule(a, show(a, 1, 7)), DvrResult.saved);
    expect(await recorder.schedule(a, show(a, 2, 4)), DvrResult.conflict);
    expect(await recorder.reserveManual(Object(), a, null), DvrResult.conflict);
  });
  test(
      'maximum Xtream appliqué aux deux copies du compte sans identifiant en clair',
      () async {
    for (final n in [1, 2]) {
      sources.add(Playlist(
          id: n,
          name: 'Source',
          type: PlaylistType.xtream,
          xtreamServer: n == 1
              ? 'http://provider.invalid:80'
              : 'http://provider.invalid/',
          xtreamUsername: 'login-unique',
          createdAt: 1));
    }
    await NovaDvrLimits.remember(
        'http://provider.invalid', 'login-unique', '1');
    await recorder.setLimit(4);
    expect(await recorder.schedule(a, show(a, 1, 5)), DvrResult.saved);
    expect(
        await recorder.schedule(clone, show(clone, 2, 5)), DvrResult.conflict);
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getKeys().toString(), isNot(contains('login-unique')));
    expect(prefs.getKeys().toString(), isNot(contains('provider.invalid')));
    recorder.dispose();
    recorder = create();
    await recorder.initialize();
    expect(recorder.limit, 4);
    expect(await recorder.schedule(b, show(b, 1, 6)), DvrResult.conflict);
  });
  test(
      'une seule connexion partagée entre lecture et capture, puis sortie du lecteur',
      () async {
    final owner = Object();
    int shared = 0;
    recorder.watch(owner, a, (channel) async {
      shared++;
      return channel == a;
    });
    expect(await recorder.startNow(a, 'Journal', at(10)), DvrResult.saved);
    await settle();
    expect(shared, 1);
    expect(captures.single.opened, isTrue);
    recorder.leave(owner);
    await tick(3);
    expect(recorder.capturing, isTrue);
    expect(recorder.canWatch(b), isFalse);
    await tick(10);
    expect(recorder.capturing, isFalse);
  });
  test('la lecture d’une autre chaîne est comptabilisée', () async {
    recorder.watch(Object(), a, (_) async => true);
    await recorder.schedule(b, show(b, 2, 7));
    await tick(2);
    expect(captures.where((c) => c.opened), isEmpty);
    expect(recorder.plans.single.status, DvrStatus.failed);
  });
  test(
      'un flux en lecture et un autre en enregistrement si le plafond le permet',
      () async {
    await recorder.setLimit(2);
    recorder.watch(Object(), a, (_) async => true);
    await recorder.startNow(b, 'Documentaire', at(30));
    await settle();
    expect(captures.single.opened, isTrue);
    await recorder.setEnabled(false);
    expect(recorder.capturing, isFalse);
    expect(captures.single.stops, 1);
  });
  test('un arrêt global depuis Android garde la programmation future',
      () async {
    await recorder.setLimit(2);
    await recorder.startNow(a, 'Direct', at(12));
    await recorder.schedule(b, show(b, 20, 30));
    await recorder.stopAll();
    expect(recorder.plans.single.status, DvrStatus.scheduled);
    expect(bridge.calls.last, (at(20).millisecondsSinceEpoch, null));
  });
}
