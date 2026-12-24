// =========================================================
//  order_ack_client.dart — Envoi des accusés d'ordres au Worker
// =========================================================
//  POST /api/box/ack/:mac { orders: [ … ] } (voir domain/order_ack.dart).
//  Le serveur est idempotent : un même accusé reçu deux fois ne change
//  rien. On réessaie donc sans risque, trois fois au plus (1 s, 3 s, 9 s),
//  uniquement sur coupure réseau ou 5xx ; une réponse 4xx est définitive
//  (ordre inconnu, accusé refusé) et journalisée.
//  Repli `zuno.ack.off` : aucun accusé envoyé (ancien comportement).
// =========================================================
import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../../../core/app/repair_flags.dart';
import '../../../core/blackbox/black_box.dart';
import '../../device/data/device_secret.dart';
import 'subscription_backend.dart';

abstract final class OrderAckClient {
  static const List<Duration> retryDelays = <Duration>[
    Duration(seconds: 1),
    Duration(seconds: 3),
    Duration(seconds: 9),
  ];

  /// Confirme le transport des accusés, jamais l'application de la commande.
  /// Le Worker historique ne lit que les 20 premières lignes d'un lot.
  static Future<bool> send(
    String mac,
    List<Map<String, Object?>> orders, {
    http.Client? client,
    List<Duration> delays = retryDelays,
  }) async {
    if (RepairFlags.orderAckOff || orders.isEmpty) return false;
    final http.Client c = client ?? http.Client();
    try {
      bool accepted = true;
      for (int start = 0; start < orders.length; start += 20) {
        final batch = orders.skip(start).take(20).toList();
        if (!await _sendBatch(c, mac, batch, delays)) accepted = false;
      }
      return accepted;
    } finally {
      if (client == null) c.close();
    }
  }

  static Future<bool> _sendBatch(
    http.Client client,
    String mac,
    List<Map<String, Object?>> orders,
    List<Duration> delays,
  ) async {
    bool refused = false;
    var pending = orders;
    for (int attempt = 0; attempt <= delays.length; attempt++) {
      if (attempt > 0) await Future<void>.delayed(delays[attempt - 1]);
      try {
        final headers = await DeviceSecret.instance.headers(jsonBody: true);
        final resp = await client
            .post(
              Uri.parse('$kSubscriptionBaseUrl/api/box/ack/${Uri.encodeComponent(mac)}'),
              headers: headers,
              body: jsonEncode(<String, Object?>{'orders': pending}),
            )
            .timeout(const Duration(seconds: 8));
        if (resp.statusCode != 200 && resp.statusCode < 500) {
          BlackBox.instance.warn('PANEL', 'accusé refusé par le serveur (HTTP ${resp.statusCode})');
          return false;
        }
        final result = _readReceipt(resp, pending);
        if (result.refused && !refused) {
          BlackBox.instance.warn('PANEL', 'accusé incomplet ou refusé par le serveur');
          refused = true;
        }
        pending = result.retry;
        if (pending.isEmpty) return !refused;
      } catch (_) {
        // Réseau indisponible. Garder uniquement ce qui reste à confirmer.
      }
    }
    BlackBox.instance.warn('PANEL', 'accusé non transmis après ${delays.length + 1} essais');
    return false;
  }

  /// Le statut HTTP du lot ne décide pas du sort de chaque ligne. Les
  /// réponses peuvent arriver dans un ordre différent de celui de l'envoi.
  static ({bool refused, List<Map<String, Object?>> retry}) _readReceipt(
    http.Response response,
    List<Map<String, Object?>> pending,
  ) {
    final serverFailure = response.statusCode >= 500;
    final retry = <Map<String, Object?>>[];
    final malformed = (refused: !serverFailure, retry: serverFailure ? pending : retry);
    final Object? body;
    try {
      body = jsonDecode(response.body);
    } on FormatException {
      return malformed;
    }
    if (body is! Map<String, dynamic>) return malformed;
    if (!body.containsKey('results')) {
      // Les versions antérieures à la réponse détaillée accusaient le lot.
      if (!serverFailure && body['ok'] == true) return (refused: false, retry: retry);
      return malformed;
    }
    final rows = body['results'];
    if (rows is! List<Object?> || rows.length != pending.length) return malformed;
    final byId = <String, Map<String, Object?>>{};
    for (final order in pending) {
      final id = order['order_id'];
      if (id is! String || id.isEmpty || byId.containsKey(id)) return malformed;
      byId[id] = order;
    }
    bool refused = false;
    for (final row in rows) {
      if (row is! Map<String, dynamic>) return malformed;
      final order = byId.remove(row['order_id']);
      final status = row['status'];
      if (order == null || status is! int) return malformed;
      if (status >= 500) {
        retry.add(order);
        continue;
      }
      // Un RECEIVED peut arriver après le résultat final du même ordre.
      final state = row['state'];
      final reached = order['state'] == state ||
          (order['state'] == 'received' && (state == 'applied' || state == 'failed'));
      if (status != 200 || row['ok'] != true || !reached) refused = true;
    }
    if (retry.isEmpty && (serverFailure || body['ok'] != true)) return malformed;
    return (refused: refused, retry: retry);
  }
}
