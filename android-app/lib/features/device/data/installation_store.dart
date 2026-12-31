import 'dart:convert';

import 'package:flutter/services.dart';

/// Les deux fichiers atomiques ont des clés Android Keystore différentes.
/// La clé racine continue de servir les services historiques. La clé de
/// rotation est réservée à ZUNO 125. Aucun secret en clair dans les prefs.
abstract final class InstallationStore {
  static const _channel = MethodChannel('zuno/playback_network');

  static Future<Map<String, dynamic>?> readDevice() => _read('Device');
  static Future<Map<String, dynamic>?> readAtlas() => _read('Atlas');
  static Future<void> saveDevice(Map<String, String> value) =>
      _save('Device', value);
  static Future<void> saveAtlas(Map<String, String> value) =>
      _save('Atlas', value);

  static Future<Map<String, dynamic>?> _read(String slot) async {
    final value = await _channel.invokeMethod<String>('read$slot');
    return value == null ? null : jsonDecode(value) as Map<String, dynamic>;
  }

  static Future<void> _save(String slot, Map<String, String> value) async {
    final raw = jsonEncode(value);
    await _channel.invokeMethod<void>('write$slot', {'json': raw});
    if (await _channel.invokeMethod<String>('read$slot') != raw) {
      throw StateError('Écriture de la clé non confirmée.');
    }
  }
}
