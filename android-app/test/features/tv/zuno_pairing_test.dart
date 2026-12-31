import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:tv_king/features/device/data/device_secret.dart';
import 'package:tv_king/features/tv/data/zuno_pairing.dart';
import 'package:tv_king/features/tv/data/zuno_studio.dart';

void main() {
  const mac = 'MK:01:23:45:67:89';
  const base = {'ok': true, 'mac': mac, 'access': 'inherit', 'pending': true};
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('Un achat Play encore vérifié survit à la fin de l’essai Atlas', () {
    ZunoAccess resolve(ZunoAccess value, int age) => resolveZunoAccess(value,
        playPhone: true, now: 200000000, verifiedAt: 200000000 - age);
    expect(resolve(ZunoAccess.expired, 60000), ZunoAccess.inherit);
    expect(resolve(ZunoAccess.paused, 60000), ZunoAccess.paused);
    expect(resolve(ZunoAccess.expired, -1), ZunoAccess.expired);
    expect(resolve(ZunoAccess.expired, 86400000), ZunoAccess.expired);
  });

  test('Même secret au premier démarrage, même avec deux parcours parallèles',
      () async {
    final secrets = await Future.wait(
        List.generate(12, (_) => DeviceSecret.instance.getOrCreate()));
    expect(secrets.toSet().length, 1);
    expect(secrets.first.length, greaterThanOrEqualTo(32));
  });

  test(
      'Code avec zéro initial, secret uniquement en en-tête, pas de redirection',
      () async {
    final reply = await fetchZunoReply(mac, issue: true,
        transport: MockClient((request) async {
      expect(request.url.path, '/api/zuno125/state');
      expect(request.url.query, isEmpty);
      expect(request.followRedirects, isFalse);
      expect(request.headers[kDeviceSecretHeader], isNotEmpty);
      expect(jsonDecode(request.body), {'mac': mac, 'issueCode': true});
      return http.Response(
          jsonEncode({...base, 'code': '000341', 'expires_in': 600}), 200);
    }));
    expect(reply.access, ZunoAccess.inherit);
    expect(reply.pin, '000341');
    expect(reply.lifetime, 600);
  });

  test('Refuser les réponses d’une autre box, incomplètes ou trop grandes',
      () async {
    for (final patch in <Map<String, Object>>[
      {'mac': 'MK:01:23:45:67:80'},
      {'code': 123456},
      {'code': '12345', 'expires_in': 5},
      {'code': '012345', 'expires_in': 601},
      {'code': '012345', 'expires_in': 0},
      {'access': 'unknown'},
      {'ok': false},
      {'expires_at': -1},
    ]) {
      expect(() => ZunoReply.parse({...base, ...patch}, mac),
          throwsFormatException);
    }
    await expectLater(
        fetchZunoReply(mac,
            issue: false,
            transport: MockClient((_) async => http.Response(
                jsonEncode({...base, 'extra': 'X' * 17000}), 200))),
        throwsFormatException);
  });

  test('Respecter la suspension et l’expiration même si une liste est jointe',
      () {
    const src = {
      'url': 'https://example.invalid/list',
      'revision': 1,
      'label': 'Test'
    };
    for (final right in ['paused', 'expired']) {
      expect(
          ZunoReply.parse({...base, 'source': src, 'access': right}, mac)
              .source,
          isNull);
    }
    final paid = ZunoReply.parse({
      ...base,
      'source': src,
      'access': 'paid',
      'pending': false,
      'expires_at': DateTime.utc(2201).millisecondsSinceEpoch - 1
    }, mac);
    expect(paid.source?.revision, 1);
    expect(paid.consumed, isTrue);
    expect(paid.until?.toUtc().year, 2200);
    expect(
        ZunoReply.parse({
          ...base,
          'source': {...src, 'url': 'file:///local'}
        }, mac)
            .source,
        isNull);
  });

  test('Le signal WebSocket ne fait que réveiller la bonne installation', () {
    expect(isZunoWake('{"v":1,"type":"hello"}', mac), isTrue);
    expect(isZunoWake('{"v":1,"type":"license"}', mac), isTrue);
    expect(isZunoWake(jsonEncode({'v': 1, 'type': 'license', 'mac': mac}), mac),
        isTrue);
    for (final value in [
      '{"v":1,"type":"license","mac":"other"}',
      '{"type":"license"}',
      '{}',
      'x' * 600,
      null
    ]) {
      expect(isZunoWake(value, mac), isFalse);
    }
  });

  test('L’habillage exclut les liens, le balisage et le sponsor sur Play', () {
    final studio = ZunoStudio.parse({
      'theme': 'ocean',
      'title': 'Salon',
      'subtitle': 'https://example.invalid',
      'notice': '<b>Texte</b>',
      'sponsor': 'Partenaire'
    });
    expect(studio.accent, isNotNull);
    expect(studio.title, 'Salon');
    expect(studio.subtitle, isEmpty);
    expect(studio.notice, isEmpty);
    expect(studio.sponsor, kIsPlayBuild ? '' : 'Partenaire');
  });
}
