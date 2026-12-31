import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/epg/domain/epg_program.dart';
import 'package:tv_king/features/recordings/data/nova_dvr.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_capture.dart';

// L'ouverture réseau et la fermeture du fichier sont deux signaux distincts.
// On peut ainsi livrer une réponse tardive après une annulation sans ouvrir
// de socket, écrire de vidéo ou attendre l'heure de diffusion réelle.
class _Capture implements NovaDvrCapture {
  final ready = Completer<bool>();
  final finished = Completer<bool>();
  late Channel source;
  late String title;
  bool stopped = false;
  bool failStop = false;

  @override
  String? get filePath => null;
  @override
  Future<bool> get done => finished.future;

  @override
  Future<bool> start(Channel channel, String title) {
    source = channel;
    this.title = title;
    return ready.future;
  }

  @override
  Future<void> stop() async {
    stopped = true;
    if (!finished.isCompleted) finished.complete(!failStop);
    if (failStop) throw StateError('Fermeture impossible');
  }
}

DateTime _at(int minute) => DateTime.utc(2030, 1, 1, 12, minute);

Channel _channel({
  String id = 'jour',
  String name = 'Actualités',
  int playlist = 4,
  bool live = true,
  String url = 'https://tv.invalid/live/compte/motDePasse?jeton=secret',
}) =>
    Channel(
      id: id,
      name: name,
      category: 'Infos',
      playlistId: playlist,
      isLive: live,
      streamUrl: url,
    );

EpgProgram _show(
  int start,
  int end, {
  String id = 'jour',
  String title = 'Journal',
}) =>
    EpgProgram(
      channelId: id,
      title: title,
      startTime: _at(start).millisecondsSinceEpoch,
      stopTime: _at(end).millisecondsSinceEpoch,
      description: 'https://guide.invalid/details',
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const queueKey = 'zuno_dvr.plans.v1';
  final channel = _channel();
  final show = _show(10, 30);
  final captures = <_Capture>[];
  late DateTime now;
  late bool allowed;
  late String profile;
  late List<Channel> channels;
  late NovaDvr dvr;

  NovaDvr create() => NovaDvr.testing(
        now: () => now,
        channels: () => channels,
        profile: () => profile,
        allowed: (_) => allowed,
        factory: () {
          final capture = _Capture();
          captures.add(capture);
          return capture;
        },
      );

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    captures.clear();
    channels = [channel];
    allowed = true;
    profile = 'parent';
    now = _at(0);
    dvr = create();
  });
  tearDown(() => dvr.dispose());

  Future<void> restart(int minute) async {
    dvr.dispose();
    now = _at(minute);
    dvr = create();
    await dvr.initialize();
  }

  Future<void> tick(int minute) async {
    now = _at(minute);
    await dvr.tick();
  }

  // Les rappels de start/done reviennent dans la file après le tick.
  Future<void> settle() => Future<void>.delayed(Duration.zero);

  Future<_Capture> start() async {
    expect(await dvr.schedule(channel, show), DvrResult.saved);
    await tick(10);
    expect(dvr.plans.single.status, DvrStatus.starting);
    final capture = captures.single;
    capture.ready.complete(true);
    await settle();
    expect(dvr.plans.single.status, DvrStatus.recording);
    return capture;
  }

  test(
    'Le planning ne contient aucune URL et retrouve le flux actualisé',
    () async {
      expect(
        await dvr.schedule(channel, show, extraMinutes: 5),
        DvrResult.saved,
      );
      final prefs = await SharedPreferences.getInstance();
      final stored = prefs.getString(queueKey)!;
      expect(stored, isNot(contains('://')));
      expect(stored, isNot(contains('motDePasse')));
      expect(stored, isNot(contains('secret')));
      expect(dvr.find(channel, show)!.endMs, _at(35).millisecondsSinceEpoch);
      expect(dvr.find(_channel(playlist: 9), show), isNull);
      channels = [_channel(url: 'https://tv.invalid/nouveau')];
      await restart(12);
      await tick(15);
      expect(captures.single.source, same(channels.single));
      expect(captures.single.title, show.title);
      captures.single.ready.complete(true);
      await settle();
      await tick(34);
      expect(captures.single.stopped, isFalse);
      await tick(35);
      expect(captures.single.stopped, isTrue);
      expect(dvr.plans, isEmpty);
      expect(prefs.getString(queueKey), '[]');
    },
  );

  test(
    'Les demandes concurrentes et la marge réservent un seul créneau',
    () async {
      expect(
        await Future.wait([
          dvr.schedule(channel, show, extraMinutes: 10),
          dvr.schedule(channel, show),
          dvr.schedule(channel, _show(39, 45)),
          dvr.schedule(channel, _show(40, 50)),
          dvr.schedule(channel, _show(1, 10)),
        ]),
        [
          DvrResult.saved,
          DvrResult.conflict,
          DvrResult.conflict,
          DvrResult.saved,
          DvrResult.saved,
        ],
      );
      expect(
        dvr.plans.map((p) => p.startMs),
        [1, 10, 40].map((n) => _at(n).millisecondsSinceEpoch),
      );
    },
  );

  test('Deux émissions contiguës se relaient sans perdre la seconde', () async {
    final first = await start();
    expect(await dvr.schedule(channel, _show(30, 45)), DvrResult.saved);
    await tick(30);
    await settle();
    expect(first.stopped, isTrue);
    expect(captures, hasLength(2));
    expect(dvr.plans.single.status, DvrStatus.starting);
    captures.last.ready.complete(true);
    await settle();
    captures.last.finished.complete(true);
    await settle();
    expect(dvr.plans, isEmpty);
  });

  test(
      'Le guide protège son créneau contre REC, y compris lors de la prolongation',
      () async {
    final owner = Object();
    await dvr.schedule(channel, show);
    expect(await dvr.reserveManual(owner, channel, null), DvrResult.conflict);
    expect(await dvr.reserveManual(owner, channel, _at(10)), DvrResult.saved);
    expect(
      await dvr.reserveManual(owner, channel, _at(11)),
      DvrResult.conflict,
    );
    dvr.releaseManual(Object());
    await tick(10);
    expect(captures, isEmpty);
    expect(dvr.plans.single.status, DvrStatus.scheduled);
    dvr.releaseManual(owner);
    await tick(10);
    expect(captures, hasLength(1));
    expect(await dvr.reserveManual(owner, channel, null), DvrResult.conflict);
  });

  testWidgets('La minuterie démarre et arrête le REC sans tick manuel', (
    tester,
  ) async {
    // Créer la file dans l'horloge simulée du test de widgets : les Timer
    // et les appels asynchrones avancent ensemble, sans délai réel.
    dvr.dispose();
    dvr = create();
    expect(await dvr.schedule(channel, _show(1, 2)), DvrResult.saved);
    now = _at(1);
    await tester.pump(const Duration(minutes: 1));
    expect(captures, hasLength(1));
    captures.single.ready.complete(true);
    await tester.pump();
    expect(dvr.plans.single.status, DvrStatus.recording);
    now = _at(2);
    await tester.pump(const Duration(minutes: 1));
    expect(captures.single.stopped, isTrue);
    expect(dvr.plans, isEmpty);
  });

  test(
      'Le REC manuel protège son propriétaire et bloque le guide jusqu’à libération',
      () async {
    final owner = Object();
    expect(
      await dvr.reserveManual(owner, channel, _at(0)),
      DvrResult.unavailable,
    );
    expect(await dvr.reserveManual(owner, channel, null), DvrResult.saved);
    expect(
      await dvr.reserveManual(Object(), channel, _at(2)),
      DvrResult.conflict,
    );
    expect(await dvr.schedule(channel, show), DvrResult.conflict);
    expect(await dvr.reserveManual(owner, channel, _at(5)), DvrResult.saved);
    expect(await dvr.schedule(channel, show), DvrResult.saved);
    dvr.releaseManual(owner);
    expect(await dvr.reserveManual(Object(), channel, _at(9)), DvrResult.saved);
  });

  test(
      'Un autre profil ne voit ni ne modifie les réservations, même après redémarrage',
      () async {
    await dvr.schedule(channel, show);
    final id = dvr.plans.single.id;
    profile = 'enfant';
    await restart(4);
    expect(dvr.plans, isEmpty);
    expect(dvr.find(channel, show), isNull);
    expect(await dvr.cancel(id), isFalse);
    expect(await dvr.schedule(channel, show), DvrResult.conflict);
    await tick(10);
    expect(captures, isEmpty);
    profile = 'parent';
    expect(dvr.plans.single.status, DvrStatus.failed);
    expect(await dvr.cancel(id), isTrue);
    expect(await dvr.cancel(id), isFalse);
  });

  test(
    'Les droits sont revérifiés à la demande et au début du programme',
    () async {
      allowed = false;
      expect(await dvr.schedule(channel, show), DvrResult.unavailable);
      expect(
        await dvr.reserveManual(Object(), channel, null),
        DvrResult.unavailable,
      );
      allowed = true;
      expect(await dvr.schedule(channel, show), DvrResult.saved);
      allowed = false;
      await tick(10);
      expect(captures, isEmpty);
      expect(dvr.plans.single.status, DvrStatus.failed);
    },
  );

  for (final change in ['profil', 'droits', 'DVR']) {
    test('La capture en cours s’arrête au changement de $change', () async {
      final capture = await start();
      if (change == 'profil') profile = 'enfant';
      if (change == 'droits') allowed = false;
      if (change == 'DVR') await dvr.setEnabled(false);
      await tick(12);
      expect(capture.stopped, isTrue);
      profile = 'parent';
      expect(dvr.plans.where((p) => p.pending), isEmpty);
    });
  }

  test(
    'Le refus du panel précède le chargement local et survit au redémarrage',
    () async {
      await dvr.setEnabled(false);
      await restart(0);
      expect(dvr.enabled, isFalse);
      expect(await dvr.schedule(channel, show), DvrResult.disabled);
      expect(
        await dvr.reserveManual(Object(), channel, null),
        DvrResult.disabled,
      );
      await dvr.setEnabled(true);
      expect(await dvr.schedule(channel, show), DvrResult.saved);
      await dvr.setEnabled(false);
      await tick(11);
      expect(dvr.plans.single.status, DvrStatus.failed);
      expect(captures, isEmpty);
    },
  );

  test(
    'Annuler en ouverture libère le REC, une réponse tardive reste sans effet',
    () async {
      await dvr.schedule(channel, show);
      await tick(10);
      final old = captures.single;
      expect(await dvr.cancel(dvr.plans.single.id), isTrue);
      expect(old.stopped, isTrue);
      expect(await dvr.schedule(channel, _show(12, 14)), DvrResult.saved);
      await tick(12);
      old.ready.complete(true);
      await settle();
      expect(dvr.plans.single.status, DvrStatus.starting);
      expect(captures.last.stopped, isFalse);
      expect(await dvr.cancel(dvr.plans.single.id), isTrue);
      expect(dvr.plans, isEmpty);
    },
  );

  for (final failure in ['refus', 'exception', 'interruption', 'fermeture']) {
    test(
      'Échec de capture ($failure) signalé sans relance ni verrou résiduel',
      () async {
        await dvr.schedule(channel, show);
        await tick(10);
        final capture = captures.single;
        if (failure == 'exception') {
          capture.ready.completeError(StateError('Indisponible'));
        } else {
          capture.ready.complete(failure != 'refus');
        }
        await settle();
        if (failure == 'interruption') capture.finished.complete(false);
        if (failure == 'fermeture') capture.failStop = true;
        await settle();
        await tick(30);
        expect(captures, hasLength(1));
        expect(dvr.plans.single.status, DvrStatus.failed);
        expect(
          await dvr.reserveManual(Object(), channel, null),
          DvrResult.saved,
        );
      },
    );
  }

  test(
      'Au redémarrage, distinguer interruption, programme manqué et créneau futur',
      () async {
    await dvr.schedule(channel, show);
    await dvr.schedule(channel, _show(31, 32));
    await dvr.schedule(channel, _show(40, 50));
    await tick(10);
    await restart(35);
    expect(dvr.plans.map((p) => p.status), [
      DvrStatus.failed,
      DvrStatus.missed,
      DvrStatus.scheduled,
    ]);
    expect(captures, hasLength(1));
    expect(captures.single.stopped, isTrue);
    await tick(40);
    expect(captures, hasLength(2));
  });

  test(
    'Un fichier illisible ou des entrées invalides ne bloquent pas le planning',
    () async {
      SharedPreferences.setMockInitialValues({queueKey: '{'});
      expect(await dvr.schedule(channel, show), DvrResult.saved);
      final plan = dvr.plans.single.toJson();
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
        queueKey,
        jsonEncode([
          null,
          <String, Object?>{},
          plan,
          plan,
          {...plan, 'id': 'a', 'status': 'inconnu'},
          {...plan, 'id': 'b', 'title': channel.streamUrl},
          {...plan, 'id': 'c', 'end': 0},
          {...plan, 'id': 'd', 'end': 8640000000000001},
          {...plan, 'id': 'e', 'status': 'recording'},
        ]),
      );
      await restart(1);
      expect(dvr.plans.map((p) => p.status), [
        DvrStatus.scheduled,
        DvrStatus.failed,
      ]);
    },
  );

  for (final entry in {
    'absente': <Channel>[],
    'ambiguë': [channel, channel],
    'dans une autre liste': [_channel(playlist: 5)],
    'renommée avec le même ID': [_channel(name: 'Documentaires')],
  }.entries) {
    test('Aucun flux ouvert si la chaîne est ${entry.key}', () async {
      await dvr.schedule(channel, show);
      channels = entry.value;
      await tick(10);
      expect(captures, isEmpty);
      expect(dvr.plans.single.status, DvrStatus.failed);
    });
  }

  test(
    'Refuser les horaires, sources et métadonnées invalides avant écriture',
    () async {
      expect(await dvr.schedule(channel, _show(0, 5)), DvrResult.past);
      expect(
        await dvr.schedule(channel, show, extraMinutes: 1),
        DvrResult.unavailable,
      );
      for (final invalid in [
        _show(4, 4),
        _show(5, 4),
        _show(1, 2, id: 'autre'),
        _show(1, 2, title: channel.streamUrl),
        _show(1, 2, title: 'Journal password=prive'),
        _show(1, 2, title: 'a\nb'),
      ]) {
        expect(await dvr.schedule(channel, invalid), DvrResult.unavailable);
      }
      for (final invalid in [
        _channel(live: false),
        _channel(url: 'file:///local'),
        _channel(url: 'http:///sans-hote'),
        _channel(name: channel.streamUrl),
        _channel(id: channel.streamUrl),
        _channel(id: '/live/demo/prive/001.ts'),
        _channel(name: 'Mire token=prive'),
      ]) {
        expect(
          await dvr.schedule(invalid, _show(1, 2, id: invalid.id)),
          DvrResult.unavailable,
        );
      }
      expect(dvr.plans, isEmpty);
    },
  );

  test(
    'La marge ne peut pas dépasser la date maximale représentable',
    () async {
      final last = EpgProgram(
        channelId: channel.id,
        title: 'Fin',
        startTime: show.startTime,
        stopTime: 8640000000000000,
      );
      expect(
        await dvr.schedule(channel, last, extraMinutes: 5),
        DvrResult.unavailable,
      );
      expect(dvr.plans, isEmpty);
    },
  );
}
