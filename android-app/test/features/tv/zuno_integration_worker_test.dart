// Ce test est lancé par integration/test-local.mjs. L’application de test
// n’embarque ni le pont HTTP local ni le jeton éphémère d’administration.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/playlists/data/remote_source_repository.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';

const _run = bool.fromEnvironment('RUN_ZUNO_WORKER');
const _legacy = bool.fromEnvironment('ZUNO_LEGACY');
final _port = int.parse(Platform.environment['ZUNO_LOCAL_PORT']!);
final _origin = Uri.parse('http://127.0.0.1:$_port');
final _headers = {
  'x-test-local': Platform.environment['ZUNO_LOCAL_TICKET']!,
  'content-type': 'application/json',
};

// Aucun service extérieur, même si un appel inattendu survient durant l’import.
class _LocalOnly extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      super.createHttpClient(context)
        ..findProxy = ((_) => 'DIRECT')
        ..connectionFactory = (uri, proxyHost, proxyPort) {
          if (uri.origin != _origin.origin) {
            throw StateError('Connexion hors du banc local interdite');
          }
          return Socket.startConnect(InternetAddress.loopbackIPv4, _port);
        };
}

class _LocalTransport extends http.BaseClient {
  _LocalTransport(this.drop);
  final bool drop;
  final _client = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    expect(
        request.url.toString(), 'https://zuno.fixture.test/api/zuno125/state');
    expect(request.headers['x-zuno-code-digits'], '7');
    expect(request.followRedirects, isFalse);
    final translated = http.Request(
        request.method, _origin.resolve(request.url.path))
      ..followRedirects = false
      ..headers.addAll(
          {..._headers, ...request.headers, if (drop) 'x-lose-response': '1'})
      ..bodyBytes = await request.finalize().toBytes();
    return _client.send(translated);
  }

  @override
  void close() => _client.close();
}

Future<Map<String, dynamic>> _panel(
  String name, {
  Map<String, Object?>? body,
  int expected = 200,
  bool drop = false,
}) async {
  final uri = _origin.resolve('/api/v1/zuno125/$name');
  final result = body == null
      ? await http.get(uri, headers: _headers)
      : await http.post(uri,
          headers: {..._headers, if (drop) 'x-lose-response': '1'},
          body: jsonEncode(body));
  final data = jsonDecode(result.body) as Map<String, dynamic>;
  expect(result.statusCode, expected, reason: '$name — ${data["error"]}');
  return data;
}

class _Box {
  _Box(this.name, this.mac, this.id);
  final String name, mac, id;
  final secret =
      base64UrlEncode(List.generate(32, (_) => Random.secure().nextInt(256)));
  late String pin;
  int attempts = 0;
  bool loseNext = false;
  String get url => _origin.resolve('/fixtures/$name.m3u').toString();

  http.Client connect() {
    attempts++;
    final drop = loseNext;
    loseNext = false;
    return _LocalTransport(drop);
  }

  Future<ZunoReply> read({bool issue = false, int? ack, int? contact}) =>
      fetchZunoReply(mac,
          issue: issue,
          ack: ack,
          contact: contact,
          secret: secret,
          clients: connect);

  Future<void> start() async {
    if (name == 'B') {
      SharedPreferences.setMockInitialValues(
          {'device.virtual_mac.v1': mac, 'device.secret.v1': secret});
      // Premier lancement à froid. La lecture initiale vient avant la
      // demande de code. Seule la réponse à cette dernière est perdue.
      final box = ZunoPairing.forTesting(clients: () {
        if (attempts == 1) loseNext = true;
        return connect();
      });
      expect(box.mac, isEmpty);
      expect(box.code, isEmpty);
      await box.pollForTesting(issue: true);
      expect(attempts, 3);
      expect(box.registered, isTrue);
      expect(box.seconds, inInclusiveRange(1, 600));
      expect(box.code, matches(_legacy ? r'^\d{6}$' : r'^\d{7}$'));
      pin = box.code;
      box.pause();
      return;
    }
    loseNext = true;
    final reply = await read(issue: true);
    expect(attempts, 2, reason: 'Nouvelle connexion après perte de la réponse');
    expect(reply.v2, !_legacy);
    expect(reply.registered, isTrue);
    expect(reply.lifetime, inInclusiveRange(1, 600));
    expect(reply.pin, matches(_legacy ? r'^\d{6}$' : r'^\d{7}$'));
    pin = reply.pin!;
    expect((await read(issue: true)).pin, pin);
  }

  Future<void> operation(String state, {String? reason}) async {
    final op = await _panel('operations/$id');
    expect(op['operation_id'], id);
    expect(op['mac'], mac);
    expect(op['state'], state);
    expect(op['reason'], reason);
    expect(op['activated'], state == 'import_completed');
    expect(op['acknowledged'], state == 'import_completed');
  }

  Future<void> activate(int revision, {String? wrong}) async {
    final body = <String, Object?>{
      'code': pin,
      'revision': revision,
      'm3u_url': url,
      'label': 'Essai $name',
      if (!_legacy) 'request_id': id,
    };
    if (wrong != null) {
      final failed = await _panel('activate',
          body: {...body, 'code': wrong}, expected: 404);
      expect(failed['error'], 'invalid_or_expired_code');
      expect((await read(issue: true)).pin, pin);
    }
    if (!_legacy) {
      // Le service a déjà écrit la source quand la socket du panel se ferme.
      await expectLater(_panel('activate', body: body, drop: true),
          throwsA(isA<http.ClientException>()));
      await operation('playlist_saved');
    }
    final result = await _panel('activate', body: body);
    expect(result['ok'], isTrue);
    expect(result['mac'], mac);
    if (!_legacy) {
      expect(result['replayed'], isTrue);
      expect(result['source_rev'], 1);
      expect(result['operation_id'], id);
    }
  }

  Future<void> importAndReopen(Directory dir) async {
    SharedPreferences.setMockInitialValues(
        {'device.virtual_mac.v1': mac, 'device.secret.v1': secret});
    PlaylistDatabase.debugFilePath = '${dir.path}/$name.db';
    final repo = PlaylistRepository.instance;
    await repo.initialize();
    expect(await repo.getAllPlaylists(), isEmpty);
    final delivery = await read();
    expect(delivery.consumed, isTrue);
    expect(delivery.pin, isNull);
    expect(delivery.source?.url, url);
    expect(delivery.source?.revision, 1);
    final source = delivery.source!;
    if (!_legacy) {
      await read(contact: source.revision);
      await operation('tv_contacted');
    }
    Future<bool> apply() => RemoteSourceRepository.applyZunoActivation(
        url: source.url, label: source.label, revision: source.revision);
    expect(await apply(), isTrue);
    // Fermeture et réouverture avant ACK. La réception de la même révision
    // ne doit ni télécharger à nouveau ni créer de seconde liste.
    await PlaylistDatabase.instance.closeForTesting();
    await repo.initialize();
    expect((await read()).source, delivery.source);
    expect(await apply(), isTrue);
    final stored = await repo.getAllPlaylists();
    expect(stored, hasLength(1));
    expect(stored.single.m3uUrl, url);
    final db = await PlaylistDatabase.instance.database;
    final rows = await db.query('channels', orderBy: 'local_id');
    expect(rows.map((r) => r['name']), ['A-1', 'A-2']);
    final prior = attempts;
    loseNext = true;
    final ack = await read(ack: source.revision);
    expect(attempts - prior, 2);
    expect(ack.source, isNull);
    if (!_legacy) {
      expect(ack.acknowledged, isTrue);
      await operation('import_completed');
    }
    await PlaylistDatabase.instance.closeForTesting();
    await repo.initialize();
    // L’ancienne API émettrait un nouveau code sur demande explicite.
    final reopened = await read(issue: !_legacy);
    expect(reopened.source, isNull);
    expect(reopened.pin, isNull);
    expect((await repo.getAllPlaylists()).single.channelCount, rows.length);
    await PlaylistDatabase.instance.closeForTesting();
  }

  // Le deuxième appareil exécute l’automate de production, y compris les
  // décisions de demander ou non un autre code. Les horloges de sondage
  // sont remplacées par des appels explicites pour éviter les courses.
  Future<void> runSecond(Directory dir, int revision, String wrong) async {
    SharedPreferences.setMockInitialValues(
        {'device.virtual_mac.v1': mac, 'device.secret.v1': secret});
    PlaylistDatabase.debugFilePath = '${dir.path}/$name.db';
    final repo = PlaylistRepository.instance;
    await repo.initialize();
    expect(await repo.getAllPlaylists(), isEmpty);
    final box = ZunoPairing.forTesting(clients: connect);
    await box.pollForTesting(issue: true);
    expect(box.registered, isTrue);
    expect(box.code, pin);
    await activate(revision, wrong: wrong);
    await box.pollForTesting(issue: true);
    expect(box.consumed, isTrue);
    expect(box.code, isEmpty);
    expect(box.importFailed, isTrue, reason: 'La première liste B est vide');
    expect(box.importComplete, isFalse);
    expect(await repo.getAllPlaylists(), isEmpty);
    if (!_legacy) {
      await operation('tv_contacted');
      await box.pollForTesting();
      await operation('error', reason: 'import_failed');
      expect(box.importFailed, isTrue);
    }
    box.retry();
    await box.pollForTesting(issue: true);
    expect(box.importFailed, isFalse);
    expect(box.code, isEmpty);
    expect(box.importPending, isTrue);
    expect(box.importComplete, isFalse);
    final stored = await repo.getAllPlaylists();
    expect(stored.single.m3uUrl, url);
    final db = await PlaylistDatabase.instance.database;
    final rows = await db.query('channels', orderBy: 'local_id');
    expect(rows.map((r) => r['name']), ['B-1', 'B-2', 'B-3']);
    box.pause();
    await PlaylistDatabase.instance.closeForTesting();
    // Simuler le redémarrage entre sauvegarde et ACK. La réponse au premier
    // ACK est perdue. Seul l’ACK doit être rejoué, sans réimport.
    await repo.initialize();
    final restarted = ZunoPairing.forTesting(clients: connect);
    final prior = attempts;
    loseNext = true;
    await restarted.pollForTesting(issue: true);
    expect(attempts - prior, 2);
    expect(restarted.code, isEmpty);
    expect(restarted.importComplete, isTrue);
    if (!_legacy) await operation('import_completed');
    restarted.pause();
    final last = ZunoPairing.forTesting(clients: connect);
    await last.pollForTesting(issue: true);
    expect(last.code, isEmpty);
    expect(last.consumed, isTrue);
    expect(last.importComplete, isTrue);
    expect((await repo.getAllPlaylists()).single.channelCount, 3);
    last.pause();
    await PlaylistDatabase.instance.closeForTesting();
  }

  // Seul le coffre Android est simulé en mémoire. Les requêtes prepare,
  // confirm, authorize et le Durable Object de rotation sont réels.
  Future<void> checkRotation() async {
    const channel = MethodChannel('zuno/playback_network');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    String? slot;
    int losses = 0;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'readAtlas') return slot;
      if (call.method != 'writeAtlas') throw MissingPluginException();
      slot = call.arguments['json'] as String;
      if (jsonDecode(slot!)['pending'] != null) losses = 3;
      return null;
    });
    try {
      final current =
          ZunoCredentials(mac, clients: () => _LocalTransport(losses-- > 0));
      expect((await read()).rotationRequired, isTrue);
      // Les trois réponses à confirm se perdent après écriture serveur.
      await expectLater(current.rotate(), throwsA(isA<http.ClientException>()));
      expect(losses, 0);
      expect(jsonDecode(slot!)['pending'], isNotNull);
      final resumed = ZunoCredentials(mac, clients: connect);
      final key = await resumed.active;
      expect(key != secret, isTrue);
      expect(jsonDecode(slot!)['pending'], isNull);
      final status = await fetchZunoReply(mac,
          issue: false, secret: key, clients: connect);
      expect(status.acknowledged, isTrue);
      expect(status.rotationRequired, isFalse);
      expect((await read()).acknowledged, isTrue,
          reason: 'Ancienne clé acceptée pendant la grâce');
    } finally {
      messenger.setMockMethodCallHandler(channel, null);
    }
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
      'ZUNO ${_legacy ? 6 : 7} chiffres • deux installations, erreur, coupures, vrais imports et ACK',
      () async {
    HttpOverrides.global = _LocalOnly();
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    PlaylistRepository.mergeAllPlaylists = true;
    final dir = await Directory.systemTemp.createTemp('zuno-activation-');
    addTearDown(() async {
      await PlaylistDatabase.instance.closeForTesting();
      PlaylistDatabase.debugFilePath = null;
      await dir.delete(recursive: true);
      HttpOverrides.global = null;
    });
    final policy = await _panel('access');
    final revision = policy['revision'] as int;
    final a =
        _Box('A', 'MK:7A:20:01:00:01', '273434fd-0262-4c50-a1dc-8df9b5375727');
    final b =
        _Box('B', 'MK:7A:20:01:00:02', 'd8498c00-2f7b-4181-8895-694e4774102d');
    await Future.wait([a.start(), b.start()]);
    expect(a.pin, isNot(b.pin));
    await a.activate(revision);
    await a.importAndReopen(dir);
    expect((await b.read(issue: true)).pin, b.pin);
    final wrong =
        List.generate(3, (i) => i.toString().padLeft(b.pin.length, '0'))
            .firstWhere((p) => p != a.pin && p != b.pin);
    await b.runSecond(dir, revision, wrong);
    // La preuve du premier appareil ne doit jamais lire le second.
    await expectLater(
        fetchZunoReply(b.mac,
            issue: false, secret: a.secret, clients: a.connect),
        throwsA(isA<ZunoRefusal>()
            .having((e) => e.status, 'status', _legacy ? 401 : 409)
            .having(
                (e) => e.reason,
                'reason',
                _legacy
                    ? 'device_secret_required'
                    : 'device_identity_conflict')));
    if (!_legacy) await b.checkRotation();
    final members = (await _panel('access'))['members'] as List;
    expect(members, hasLength(2));
    expect(members.map((m) => m['mac']), unorderedEquals([a.mac, b.mac]));
    expect(
        members.every((m) => m['source_rev'] == 1 && m['acknowledged'] == true),
        isTrue);
  }, skip: !_run, timeout: const Timeout(Duration(minutes: 2)));
}
