import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/device/data/novatube_identity.dart';
import 'package:tv_king/features/subscription/data/novatube_atlas.dart';
import 'package:tv_king/features/subscription/data/now_playing.dart';
import 'package:tv_king/features/subscription/data/playback_health.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late NovatubeAtlas atlas;
  late PlaybackHealth health;
  late int now;
  final seed = NovatubeIdentity.seedProvider;
  final player = NowPlaying.instance;
  final original = NovatubeAtlas.clientFactory;
  final base = NovatubeAtlas.baseUrl;
  late Completer<Map<String, dynamic>> received;
  late int sent;
  late Map<String, Object> response;
  late int code;

  setUp(() async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    NovatubeIdentity.seedProvider = () async => 'test-nova-telemetry';
    NovatubeIdentity.instance.resetForTesting();
    now = 1000000;
    health = PlaybackHealth(clock: () => now);
    atlas = NovatubeAtlas.forTesting(health);
    NovatubeAtlas.baseUrl = 'https://atlas.test';
    sent = 0;
    received = Completer<Map<String, dynamic>>();
    response = {
      'ok': true,
      'mac': await NovatubeIdentity.instance.mac,
      'app_id': 'app_novatube4k',
      'telemetry_ok': true,
    };
    code = 200;
    NovatubeAtlas.clientFactory = () => MockClient((req) async {
          expect(req.url.host, 'atlas.test');
          expect(req.headers['X-Device-Key'], isNotEmpty);
          if (req.url.path == '/api/novatube4k/panel') {
            sent++;
            if (!received.isCompleted) {
              received.complete(jsonDecode(req.body) as Map<String, dynamic>);
            }
            return http.Response(jsonEncode(response), code);
          }
          expect(req.url.path,
              isIn(['/api/novatube4k/register', '/api/novatube4k/state']));
          return http.Response('{"ok":true}', 200);
        });
  });
  tearDown(() {
    player.clear();
    atlas.resetForTesting();
    NovatubeIdentity.seedProvider = seed;
    NovatubeIdentity.instance.resetForTesting();
    NovatubeAtlas.clientFactory = original;
    NovatubeAtlas.baseUrl = base;
  });

  Future<Map<String, dynamic>> send() async {
    await atlas.readStatus(telemetry: true);
    final body = await received.future.timeout(const Duration(seconds: 3));
    // L'acquittement est asynchrone, comme sur une vraie TV.
    await Future<void>.delayed(Duration.zero);
    return body;
  }

  test('le direct réellement observé accompagne la présence existante',
      () async {
    player.set('Chaîne de test');
    health.mark(stalled: true);
    now += 10100;
    final body = await send();
    expect(body['channel'], 'Chaîne de test');
    expect(body['quality'], 0);
    expect(body['platform'], 'tv');
    expect(health.snapshot(), isNull);
    await atlas.readStatus(telemetry: true);
    await Future<void>.delayed(Duration.zero);
    expect(sent, 1);
  });

  test('aucun pourcentage inventé avec moins de dix secondes', () async {
    player.set('Direct');
    health.mark(stalled: false);
    now += 9999;
    final body = await send();
    expect(body.containsKey('quality'), isFalse);
    expect(body.containsKey('channel'), isFalse);
    now++;
    expect(health.snapshot()?.percent, 100);
  });

  test('pause et Cast ne prolongent pas une mesure de lecture', () async {
    player.set('Direct');
    health.mark(stalled: false);
    now += 6000;
    health.observeLive(local: true, playing: false, stalled: false);
    now += 30000;
    health.observeLive(local: false, playing: true, stalled: false);
    now += 30000;
    expect(health.observing, isFalse);
    expect(health.snapshot(), isNull);
    health.observeLive(local: true, playing: false, stalled: true);
    now += 4000;
    final body = await send();
    expect(body['quality'], 60);
  });

  test('aucun direct à distance ne reçoit le score précédent', () async {
    player.set('Direct');
    health.mark(stalled: false);
    now += 20000;
    health.observeLive(local: false, playing: false, stalled: true);
    final body = await send();
    expect(body.containsKey('quality'), isFalse);
    expect(body.containsKey('channel'), isFalse);
  });

  for (final (label, channel) in [
    ('adresse', 'https://test.invalid/stream'),
    ('courriel', 'personne@test.invalid'),
    ('paramètre', 'token=secret'),
    ('chemin', '/live/foo/bar/123'),
    ('code', '1234567'),
    ('libellé vide', ''),
    ('libellé trop long', 'a' * 121),
  ]) {
    test('aucun envoi avec un nom de chaîne privé ou invalide ($label)',
        () async {
      player.set(channel);
      health.mark(stalled: false);
      now += 19000;
      final body = await send();
      expect(body.containsKey('quality'), isFalse);
      expect(body.containsKey('channel'), isFalse);
      expect(health.snapshot()?.percent, 100);
    });
  }

  for (final (label, status, override) in [
    ('réponse HTTP en échec', 503, <String, Object>{}),
    ('télémétrie refusée', 200, <String, Object>{'telemetry_ok': false}),
    ('acquittement mal typé', 200, <String, Object>{'telemetry_ok': 'true'}),
    ('autre application', 200, <String, Object>{'app_id': 'other'}),
    ('autre appareil', 200, <String, Object>{'mac': 'other'}),
    ('commande refusée', 200, <String, Object>{'ok': false}),
  ]) {
    test('mesure conservée après $label', () async {
      player.set('Direct');
      health.mark(stalled: true);
      now += 6000;
      health.mark(stalled: false);
      now += 14000;
      code = status;
      response.addAll(override);
      final body = await send();
      expect(body['quality'], 70);
      expect(health.snapshot()?.percent, 70);
    });
  }

  test('la sortie du lecteur réinitialise la fenêtre partagée', () {
    player.set('Direct A');
    PlaybackHealth.instance.mark(stalled: false);
    player.clear();
    expect(PlaybackHealth.instance.observing, isFalse);
    expect(PlaybackHealth.instance.snapshot(), isNull);
    expect(player.current, isEmpty);
  });
}
