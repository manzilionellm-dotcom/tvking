/// États présentables sans exposer l'URL, ses paramètres ou la réponse du serveur.
enum ClipboardImportReason { accessDenied, unreachable, invalidPlaylist, tooLarge, unavailable }

class ClipboardImportFailure implements Exception {
  const ClipboardImportFailure(this.reason, {this.status, this.allowRetry = true});

  factory ClipboardImportFailure.http(int status) {
    final reason = switch (status) {
      401 || 403 => ClipboardImportReason.accessDenied,
      404 || 405 || 410 => ClipboardImportReason.invalidPlaylist,
      _ => ClipboardImportReason.unavailable,
    };
    return ClipboardImportFailure(reason, status: status, allowRetry: status != 429);
  }

  final ClipboardImportReason reason;
  final int? status;
  final bool allowRetry;
}
