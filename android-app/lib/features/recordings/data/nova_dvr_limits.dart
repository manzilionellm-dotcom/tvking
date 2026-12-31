import 'dart:convert';
import 'package:cryptography/cryptography.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../playlists/domain/playlist.dart';
import '../../playlists/domain/source_fingerprint.dart';

/// Plafond communiqué par Xtream pendant l'authentification normale.
/// Les préférences du DVR ne contiennent ni le login ni l'URL.
class NovaDvrLimits {
  static const preference = 'zuno_dvr.connections.v1';
  static const maximum = 4;
  static const _prefix = 'zuno_dvr.cap.v1.';
  static Future<String> _key(String account) async =>
      _prefix +
      base64UrlEncode((await Sha256().hash(utf8.encode(account))).bytes);

  static Future<void> remember(
      String server, String username, Object? value) async {
    final n = int.tryParse('$value');
    if (n == null || n < 1) return;
    try {
      final account = SourceFingerprint.xtreamAliases(server, username).last;
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(await _key(account), n.clamp(1, maximum));
    } catch (_) {
      // Un échec du stockage du plafond ne doit pas bloquer l'import.
    }
  }

  final _accounts = <int, String>{};
  final _caps = <String, int>{};
  int selected = 1;

  Future<void> load(SharedPreferences prefs, List<Playlist> sources) async {
    selected = (prefs.getInt(preference) ?? 1).clamp(1, maximum);
    _accounts.clear();
    _caps.clear();
    for (final p in sources) {
      if (p.id == null) continue;
      final aliases = SourceFingerprint.ofPlaylist(p);
      if (aliases.isEmpty) continue;
      final id = await _key(
          aliases.where((a) => a.startsWith('xtream|')).lastOrNull ??
              aliases.first);
      _accounts[p.id!] = id;
      final limit = prefs.getInt(id);
      if (limit != null) _caps[id] = limit.clamp(1, maximum);
    }
  }

  int cap(int? id) => (_caps[_accounts[id]] ?? selected).clamp(1, selected);
  bool same(int? a, int? b) =>
      a == b || (_accounts[a] != null && _accounts[a] == _accounts[b]);
}
