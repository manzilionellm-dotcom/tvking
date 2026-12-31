import 'dart:async';
import 'dart:convert';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart';
import 'package:http/http.dart' as http;

import '../../../core/app/app_platform.dart';
import '../../../core/update/build_flags.dart';

bool get zunoAtlasEnabled => AppPlatform.isZuno && Platform.isAndroid;

/// Habillage public d'Atlas. Il ne contient aucun droit, code ou paramètre de
/// lecture. Une erreur laisse l'accueil et le jumelage fonctionner normalement.
class ZunoStudio {
  const ZunoStudio._({
    this.accent,
    this.title = '',
    this.subtitle = '',
    this.notice = '',
    this.sponsor = '',
  });

  final Color? accent;
  final String title;
  final String subtitle;
  final String notice;
  final String sponsor;

  static const defaults = ZunoStudio._();
  static final current = ValueNotifier<ZunoStudio>(defaults);
  static const _limit = 8192;

  // Tous les champs sont rendus par Text. Aucun lien, balisage ou caractère
  // de contrôle directionnel ne doit se faire passer pour une commande.
  static final _unsafe = RegExp(
    r'[<>\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]|://|//|'
    r'\b(?:www\.|(?:https?|javascript|data|file|intent|mailto|tel)\s*:)|'
    r'\b[a-z0-9-]+\.[a-z]{2,}\b',
    caseSensitive: false,
  );

  static ZunoStudio parse(Object? data) {
    if (data is! Map<String, dynamic>) return defaults;
    String text(String key, int limit) {
      final raw = data[key];
      if (raw is! String) return '';
      final value = raw.trim();
      return value.runes.length <= limit && !_unsafe.hasMatch(raw) ? value : '';
    }

    return ZunoStudio._(
      accent: switch (data['theme']) {
        'ocean' => const Color(0xFF61C6F8),
        'amber' => const Color(0xFFF9BD58),
        'violet' => const Color(0xFFC19AFF),
        _ => null,
      },
      title: text('title', 48),
      subtitle: text('subtitle', 140),
      notice: text('notice', 240),
      // Sur Play la valeur publicitaire n'est ni conservée ni rendue.
      sponsor: kIsPlayBuild ? '' : text('sponsor', 100),
    );
  }

  /// Client éphémère, sans en-têtes d'identification. La limite couvre aussi
  /// le corps décompressé et les réponses envoyées sans Content-Length.
  static Future<void> refresh({http.Client? client}) async {
    if (!zunoAtlasEnabled) return;
    final transport = client ?? http.Client();
    try {
      current.value =
          await _read(transport).timeout(const Duration(seconds: 3));
    } catch (_) {
      current.value = defaults;
    } finally {
      transport.close();
    }
  }

  static Future<ZunoStudio> _read(http.Client client) async {
    const base = String.fromEnvironment('BACKEND_URL',
        defaultValue: 'https://api.zuno8k.com');
    final origin = Uri.parse(base);
    if (!origin.isScheme('https') ||
        origin.host.isEmpty ||
        origin.userInfo.isNotEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        (origin.path.isNotEmpty && origin.path != '/')) {
      return defaults;
    }
    final request = http.Request('GET', origin.resolve('/api/zuno125/studio'))
      ..followRedirects = false
      ..headers
          .addAll({'Accept': 'application/json', 'Cache-Control': 'no-cache'});
    final response = await client.send(request);
    if (response.statusCode != 200 || (response.contentLength ?? 0) > _limit) {
      return defaults;
    }
    final bytes = <int>[];
    await for (final chunk in response.stream) {
      if (bytes.length + chunk.length > _limit) return defaults;
      bytes.addAll(chunk);
    }
    return parse(jsonDecode(utf8.decode(bytes)));
  }
}
