import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/notifications/notification_service.dart';
import 'package:tv_king/features/subscription/data/subscription_backend.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const marker = 'synthetic-only';

  test('le refus des annonces, même en cours de requête, coupe les messages', () async {
    const key = NotificationService.prefAnnouncements;
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    expect(SubscriptionBackend.announcementsAllowed(null), false);
    expect(SubscriptionBackend.announcementsAllowed(prefs), true);
    await prefs.setBool(key, false);
    expect(SubscriptionBackend.announcementsAllowed(prefs), false);
    await prefs.setBool(key, true);
    expect(SubscriptionBackend.announcementsAllowed(prefs), true);
    await prefs.setString(key, 'invalide');
    expect(SubscriptionBackend.announcementsAllowed(prefs), false);
  });

  test('le statut public ne transmet jamais un texte privé au journal', () async {
    Map<String, dynamic>? observed;
    SubscriptionBackend.onStatusBody = (body) => observed = body;
    try {
      final result = await http.runWithClient(
        () => SubscriptionBackend.getStatus('MK:00:00:00:00:00'),
        () => MockClient((_) async => http.Response(jsonEncode({
          'status': 'active',
          'support_message': {'text': 'Test'},
        }), 200)),
      );
      expect(result.reached, true);
      expect(observed, {'status': 'active'});
    } finally {
      SubscriptionBackend.onStatusBody = null;
    }
  });

  test('une preuve ne doit jamais être envoyée vers une origine ambiguë', () async {
    int calls = 0;
    await http.runWithClient(() async {
      for (final url in [
        'http://example.test',
        'https://other@example.test',
        'https://example.test/path',
        'https://example.test?foo=1',
        'https://example.test#bad',
      ]) {
        await expectLater(
          SubscriptionBackend.postHeartbeat(Uri.parse(url), {}, proof: marker),
          throwsFormatException,
        );
      }
    }, () => MockClient((_) async {
      calls++;
      return http.Response('{}', 200);
    }));
    expect(calls, 0);
  });

  test('preuve dans le seul en-tête HTTPS et redirections désactivées', () async {
    final requests = <http.Request>[];
    final result = await http.runWithClient(
      () => SubscriptionBackend.postHeartbeat(
        Uri.parse('https://example.test'),
        {'support_capable': true, 'channel': 'Chaîne 🎞️'},
        proof: marker,
      ),
      () => MockClient((request) async {
        requests.add(request);
        return http.Response('', 307, headers: {'location': 'https://other.test/'});
      }),
    );
    expect(result.statusCode, 307);
    final sent = requests.single;
    expect(sent.followRedirects, false);
    expect(sent.url.toString(), 'https://example.test/api/heartbeat');
    expect(sent.headers['X-Device-Secret'], marker);
    final payload = utf8.decode(sent.bodyBytes);
    expect(payload.contains(marker), false);
    expect(jsonDecode(payload)['channel'], 'Chaîne 🎞️');
  });
}
