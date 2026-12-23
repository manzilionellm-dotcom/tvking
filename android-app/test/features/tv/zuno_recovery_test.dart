import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/features/device/data/device_secret.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';

const _mac = 'MK:01:23:45:67:89';
const _v1 = <String, Object>{
  'ok': true,
  'mac': _mac,
  'pending': false,
  'access': 'inherit',
};
const _v2 = <String, Object>{
  ..._v1,
  'protocol': 2,
  'paired': true,
  'registered': true,
  'code_consumed': true,
  'source_revision': 0,
  'acknowledged': false,
};

http.Response _json(Map<String, Object> body, [int status = 200]) =>
    http.Response(jsonEncode(body), status);
Map<String, dynamic> _body(http.Request request) =>
    jsonDecode(request.body) as Map<String, dynamic>;
Map<String, Object> _playlist(int n) =>
    {'revision': n, 'url': 'https://example.invalid/list$n', 'label': 'Test'};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({
        'device.virtual_mac.v1': _mac,
        'device.secret.v1': 'x' * 44,
      }));

  test(
      'V1 : défi expiré non consommé, renouvellement à six chiffres, aucun remplacement à la reprise',
      () async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setInt('zuno.atlas.pinExpiry.$_mac',
        DateTime.now().millisecondsSinceEpoch - 1000);
    int issues = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              expect(req.headers['X-Zuno-Code-Digits'], '7');
              if (body['issueCode'] == true) {
                issues++;
                return _json({
                  ..._v1,
                  'pending': true,
                  'code': '000123',
                  'expires_in': 600
                });
              }
              return _json({..._v1, 'pending': issues > 0});
            }));
    expect(pairing.mac, isEmpty);
    await pairing.pollForTesting(issue: true);
    expect(pairing.code, '000123');
    expect(pairing.mac, isEmpty);
    expect(pairing.registered, isTrue);
    await pairing.pollForTesting(issue: true);
    expect(pairing.code, '000123');
    expect(issues, 1);
  });

  test(
      'V1 : après une licence seule, nouveau code sur demande explicite uniquement',
      () async {
    int issues = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              if (body['issueCode'] == true) {
                issues++;
                expect(body.containsKey('refreshCode'), isFalse);
                return _json({
                  ..._v1,
                  'access': 'paid',
                  'pending': true,
                  'code': '000345',
                  'expires_in': 600
                });
              }
              return _json({..._v1, 'access': 'paid'});
            }));
    await pairing.pollForTesting(issue: true);
    expect(pairing.access.value, ZunoAccess.paid);
    expect(pairing.canRequestCode, isTrue);
    expect(pairing.importComplete, isFalse);
    expect(pairing.code, isEmpty);
    expect(issues, 0);
    void explicit() => pairing.requestCode();
    pairing.addListener(explicit);
    await pairing.pollForTesting(issue: true);
    pairing.removeListener(explicit);
    await pairing.pollForTesting();
    expect(pairing.code, '000345');
    expect(issues, 1);
  });

  test(
      'V1 : réponse de l’activation perdue, liste reçue au redémarrage sans générer un nouveau code',
      () async {
    int imports = 0, requests = 0;
    var acknowledged = false;
    ZunoPairing restart() => ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              if (body['issueCode'] == true) requests++;
              if (body['ackRevision'] == 1) acknowledged = true;
              return _json({..._v1, if (!acknowledged) 'source': _playlist(1)});
            }),
        importer: (src) async {
          imports++;
          return true;
        });
    final first = restart();
    await first.pollForTesting(issue: true);
    expect(first.importPending, isTrue);
    expect(first.importComplete, isFalse);
    final second = restart();
    await second.pollForTesting(issue: true);
    expect(second.importComplete, isTrue);
    expect(acknowledged, isTrue);
    expect(imports, 1);
    expect(requests, 0);
    final third = restart();
    await third.pollForTesting(issue: true);
    expect(third.importComplete, isTrue);
    expect(requests, 0);
  });

  test(
      'V2 : le droit seul ne certifie pas l’import et le nouveau défi explicite reste à sept chiffres',
      () async {
    int issues = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              if (body['issueCode'] == true) {
                issues++;
                expect(body['refreshCode'], true);
                return _json({
                  ..._v2,
                  'code_consumed': false,
                  'pending': true,
                  'code': '0012345',
                  'expires_in': 600
                });
              }
              return _json({..._v2, 'access': 'paid'});
            }));
    await pairing.pollForTesting(issue: true);
    expect(pairing.mac, _mac);
    expect(pairing.canRequestCode, isTrue);
    expect(pairing.importComplete, isFalse);
    void explicit() => pairing.requestCode();
    pairing.addListener(explicit);
    await pairing.pollForTesting(issue: true);
    pairing.removeListener(explicit);
    await pairing.pollForTesting();
    expect(pairing.code, '0012345');
    expect(issues, 1);
  });

  test(
      'V2 : un conflit ou refus annule immédiatement tout affichage du défi sans réessai',
      () async {
    for (final status in [409, 401]) {
      int calls = 0;
      final pairing = ZunoPairing.forTesting(
          clients: () => MockClient((req) async {
                calls++;
                if (calls == 1) {
                  return _json(
                      {..._v2, 'code_consumed': false, 'pending': true});
                }
                if (calls == 2) {
                  return _json({
                    ..._v2,
                    'code_consumed': false,
                    'pending': true,
                    'code': '0001234',
                    'expires_in': 600
                  });
                }
                return _json({
                  'ok': false,
                  'error': status == 409
                      ? 'device_identity_conflict'
                      : 'device_secret_required'
                }, status);
              }));
      await pairing.pollForTesting(issue: true);
      expect(pairing.code, '0001234');
      await pairing.pollForTesting();
      expect(pairing.code, isEmpty);
      expect(pairing.mac, isEmpty);
      expect(pairing.registered, isFalse);
      expect(pairing.identityConflict, status == 409);
      expect(pairing.unauthorized, status == 401);
      expect(calls, 3);
    }
  });

  test(
      'Déconnexion et expiration de délai génèrent deux clients HTTP neufs avant réussite',
      () async {
    int connections = 0;
    final reply = await fetchZunoReply(_mac, issue: true, clients: () {
      connections++;
      return MockClient((req) async {
        if (connections == 1) throw const SocketException('coupure');
        if (connections == 2) throw TimeoutException('délai');
        return _json({
          ..._v2,
          'pending': true,
          'code_consumed': false,
          'code': '0123456',
          'expires_in': 600
        });
      });
    });
    expect(connections, 3);
    expect(reply.pin, '0123456');
  });

  test(
      'V2 : contact sans source, import une fois, réponse ACK perdue puis relue',
      () async {
    int imports = 0, acks = 0, contacts = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              final data = {..._v2, 'source_revision': 1};
              if (body['contactRevision'] == 1) {
                contacts++;
                return _json(data);
              }
              if (body['ackRevision'] == 1) {
                acks++;
                if (acks == 1) throw const SocketException('réponse perdue');
                return _json({...data, 'acknowledged': true});
              }
              return _json({...data, 'source': _playlist(1)});
            }),
        importer: (src) async {
          imports++;
          return true;
        });
    await pairing.pollForTesting(issue: true);
    expect(pairing.importComplete, isFalse);
    expect(imports, 1);
    await pairing.pollForTesting();
    expect(pairing.importComplete, isTrue);
    expect(imports, 1);
    expect(acks, 2);
    expect(contacts, 1);
  });

  test(
      'V2 : liste remplacée pendant l’import, le 409 stale_revision est purgé sans accuser la nouvelle liste à tort',
      () async {
    final revisions = <int>[];
    final prefs = await SharedPreferences.getInstance();
    await prefs.setInt('zuno.atlas.pendingAck.$_mac', 1);
    int stale = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              if (body['ackRevision'] == 1) {
                stale++;
                return _json({'ok': false, 'error': 'stale_revision'}, 409);
              }
              final data = {..._v2, 'source_revision': 2};
              if (body['contactRevision'] == 2) return _json(data);
              if (body['ackRevision'] == 2) {
                return _json({...data, 'acknowledged': true});
              }
              return _json({...data, 'source': _playlist(2)});
            }),
        importer: (src) async {
          revisions.add(src.revision);
          return true;
        });
    await pairing.pollForTesting(issue: true);
    await pairing.pollForTesting();
    expect(stale, 1);
    expect(pairing.importComplete, isTrue);
    expect(revisions, [2]);
    expect(pairing.identityConflict, isFalse);
    expect(prefs.containsKey('zuno.atlas.pendingAck.$_mac'), isFalse);
  });

  test('V2 : erreur d’import avec motif, aucun ACK ni réémission', () async {
    int failures = 0, acks = 0, issues = 0, imports = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final body = _body(req);
              final data = {..._v2, 'source_revision': 3};
              if (body['issueCode'] == true) issues++;
              if (body['contactRevision'] == 3) return _json(data);
              if (body.containsKey('ackRevision')) acks++;
              if (body['errorRevision'] == 3) {
                expect(body['reason'], 'import_failed');
                failures++;
                return _json(data);
              }
              return _json({...data, 'source': _playlist(3)});
            }),
        importer: (src) async {
          imports++;
          return false;
        });
    await pairing.pollForTesting(issue: true);
    await pairing.pollForTesting(issue: true);
    await pairing.pollForTesting(issue: true);
    expect(pairing.importComplete, isFalse);
    expect(pairing.importFailed, isTrue);
    expect(imports, 1);
    expect(failures, 1);
    expect(acks, 0);
    expect(issues, 0);
  });

  test(
      'Migration et rotation interrompue : le candidat est relu avant confirmation et le secret historique est inchangé',
      () async {
    const channel = MethodChannel('zuno/playback_network');
    final slots = <String, String>{};
    final bridge =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    bridge.setMockMethodCallHandler(channel, (call) async {
      if (call.method.startsWith('write')) {
        slots[call.method.substring(5)] =
            (call.arguments as Map)['json'] as String;
        return null;
      }
      return slots[call.method.substring(4)];
    });
    addTearDown(() => bridge.setMockMethodCallHandler(channel, null));
    final prefs = await SharedPreferences.getInstance();
    final oldKey = 'x' * 44;
    final migrated =
        await DeviceSecret.instance.installationProof(oldKey, prefs);
    expect(migrated, oldKey);
    expect(prefs.containsKey('device.secret.v1'), isFalse);
    expect(await DeviceSecret.instance.installationProof(null, prefs), oldKey);
    await prefs.setString('device.secret.v1', oldKey);
    final candidate = 'a' * 64;
    const id = 'abcdef01-2345-4678-9012-abcdef123456';
    int preparations = 0, confirmations = 0;
    http.Client clients() => MockClient((req) async {
          final body = _body(req);
          if (body['rotation'] == 'prepare') {
            preparations++;
            expect(req.headers[kDeviceSecretHeader], oldKey);
            return _json(
                {'ok': true, 'rotation_id': id, 'device_key': candidate});
          }
          confirmations++;
          expect(req.headers[kDeviceSecretHeader], candidate);
          expect(jsonDecode(slots['Atlas']!),
              {'mac': _mac, 'key': candidate, 'pending': id});
          if (confirmations == 1) return _json({'error': 'interruption'}, 400);
          return _json({'ok': true, 'rotation_id': id, 'grace_until': 12345});
        });
    await expectLater(ZunoCredentials(_mac, clients: clients).rotate(),
        throwsA(isA<ZunoRefusal>()));
    expect(await ZunoCredentials(_mac, clients: clients).active, candidate);
    expect(await ZunoCredentials(_mac, clients: clients).active, candidate);
    expect(preparations, 1);
    expect(confirmations, 2);
    expect(jsonDecode(slots['Device']!), {'secret': oldKey});
    expect(jsonDecode(slots['Atlas']!), {'mac': _mac, 'key': candidate});
  });

  test(
      'V2 : tant que le serveur ne confirme pas l’inscription, aucun code ni MAC n’est communiqué',
      () async {
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              final issue = _body(req)['issueCode'] == true;
              return _json({
                ..._v2,
                'registered': false,
                'paired': false,
                'code_consumed': false,
                'pending': issue,
                if (issue) 'code': '1234567',
                if (issue) 'expires_in': 600
              });
            }));
    await pairing.pollForTesting(issue: true);
    expect(pairing.registered, isFalse);
    expect(pairing.mac, isEmpty);
    expect(pairing.code, isEmpty);
  });

  test(
      'V2 : trois échecs réseau gardent le défi en cours et la reprise récupère le même état',
      () async {
    int calls = 0, issues = 0;
    final pairing = ZunoPairing.forTesting(
        clients: () => MockClient((req) async {
              calls++;
              final issue = _body(req)['issueCode'] == true;
              if (issue) issues++;
              if (calls >= 3 && calls <= 5) {
                throw const SocketException('réseau');
              }
              return _json({
                ..._v2,
                'code_consumed': false,
                'pending': true,
                if (issue) 'code': '0000005',
                if (issue) 'expires_in': 600
              });
            }));
    await pairing.pollForTesting(issue: true);
    expect(pairing.code, '0000005');
    await pairing.pollForTesting(issue: true);
    expect(pairing.offline, isTrue);
    expect(pairing.code, '0000005');
    expect(calls, 5);
    await pairing.pollForTesting(issue: true);
    expect(pairing.offline, isFalse);
    expect(pairing.code, '0000005');
    expect(issues, 1);
  });

  test('429 : conserver le délai de reprise et éviter la rafale des réessais',
      () async {
    int calls = 0;
    final response = fetchZunoReply(_mac,
        issue: true,
        clients: () => MockClient((req) async {
              calls++;
              return http.Response('{"ok":false,"error":"rate_limited"}', 429,
                  headers: {'retry-after': '32'});
            }));
    await expectLater(
        response,
        throwsA(isA<ZunoRefusal>()
            .having((error) => error.status, 'status', 429)
            .having((error) => error.retryAfter, 'retryAfter', 32)));
    expect(calls, 1);
  });
}
