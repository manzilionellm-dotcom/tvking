import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'clipboard_import_failure.dart';

/// Suivi explicite des redirections d'un lien copié. Les identifiants ne
/// sortent jamais de l'hôte autorisé, même si le fournisseur renvoie un 302.
class ClipboardProviderClient extends http.BaseClient {
  ClipboardProviderClient(this._inner, this.origin, {this.headersTimeout = const Duration(seconds: 120)});

  final http.Client _inner;
  final Uri origin;
  final Duration headersTimeout;

  static bool _allowed(Uri previous, Uri next) {
    if (next.host != previous.host || !{'http', 'https'}.contains(next.scheme)) return false;
    if (next.userInfo.isNotEmpty && next.userInfo != previous.userInfo) return false;
    return (next.scheme == previous.scheme && next.port == previous.port) ||
        (previous.scheme == 'http' && next.scheme == 'https' &&
          (next.port == previous.port || (previous.port == 80 && next.port == 443)));
  }

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    Uri url = request.url;
    if (request.method != 'GET' || !_allowed(origin, url)) {
      throw const ClipboardImportFailure(ClipboardImportReason.unavailable, allowRetry: false);
    }
    final limit = DateTime.now().add(headersTimeout);
    final visited = <Uri>{};
    while (visited.length < 5 && visited.add(url)) {
      final remaining = limit.difference(DateTime.now());
      if (remaining.isNegative) throw const ClipboardImportFailure(ClipboardImportReason.unreachable);
      final nextRequest = http.Request('GET', url)
        ..headers.addAll(request.headers)
        ..followRedirects = false;
      // La syntaxe utilisateur:mot-de-passe@hôte utilise l'authentification Basic.
      if (url.userInfo.contains(':')) {
        final split = url.userInfo.indexOf(':');
        final user = Uri.decodeComponent(url.userInfo.substring(0, split));
        final pass = Uri.decodeComponent(url.userInfo.substring(split + 1));
        nextRequest.headers['Authorization'] = 'Basic ${base64Encode(utf8.encode('$user:$pass'))}';
      }
      final http.StreamedResponse response;
      try {
        response = await _inner.send(nextRequest).timeout(remaining);
      } on Exception {
        throw const ClipboardImportFailure(ClipboardImportReason.unreachable);
      }
      if (response.statusCode == 200) return response;

      // Annuler sans accumuler le corps (ex. pages d'erreur volumineuses).
      await response.stream.listen((_) {}).cancel();
      if (!const {301, 302, 303, 307, 308}.contains(response.statusCode)) {
        throw ClipboardImportFailure.http(response.statusCode);
      }
      final location = response.headers['location'];
      final redirected = location == null ? null : Uri.tryParse(location);
      if (redirected == null || location == null || location.isEmpty) break;
      final target = url.resolveUri(redirected);
      if (!_allowed(url, target)) break;
      url = target;
    }
    throw const ClipboardImportFailure(ClipboardImportReason.unavailable, allowRetry: false);
  }

  // L'import possède le transport pour toute la tentative. Une étape Xtream
  // peut fermer son client sans fermer la ressource partagée de l'appelant.
  @override
  void close() {}
}
