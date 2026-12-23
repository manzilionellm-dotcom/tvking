// Les services historiques et Atlas partent de la même preuve. Sur ZUNO
// Android, la preuve est migrée sans la modifier dans le coffre de
// l’installation. Une rotation Atlas ne change que son propre compartiment.

import 'dart:convert';
import 'dart:math';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/app/app_platform.dart';
import 'installation_store.dart';
import '../../subscription/data/subscription_backend.dart';
import 'device_identity.dart';

/// Nom du header attendu par le Worker. À garder identique à
/// `DEVICE_SECRET_HEADER` dans worker.js.
const String kDeviceSecretHeader = 'X-Device-Secret';

class DeviceSecret {
  DeviceSecret._();
  static final DeviceSecret instance = DeviceSecret._();

  static const String _kSecret = 'device.secret.v1';

  /// Secret local, créé au besoin. Jamais vide une fois cette
  /// méthode résolue.
  Future<String> getOrCreate() =>
      _pending ??= _readOrCreate().whenComplete(() => _pending = null);

  // L’inscription historique et Atlas démarrent en parallèle. Ils doivent
  // utiliser la même identité, y compris au tout premier lancement.
  Future<String>? _pending;

  Future<String> _readOrCreate() async {
    final SharedPreferences prefs = await SharedPreferences.getInstance();
    final String? existing = prefs.getString(_kSecret);
    if (Platform.isAndroid && AppPlatform.isZuno) {
      return _cached ??= await installationProof(existing, prefs);
    }
    if (existing != null && existing.length >= 32) return existing;
    final secret = _generateSecret();
    await prefs.setString(_kSecret, secret);
    return secret;
  }

  String? _cached;

  @visibleForTesting
  Future<String> installationProof(
      String? existing, SharedPreferences prefs) async {
    final raw = await InstallationStore.readDevice();
    final String secret;
    if (raw != null) {
      final stored = raw['secret'];
      if (stored is! String || stored.length < 32) {
        throw const FormatException();
      }
      secret = stored;
    } else {
      secret = existing != null && existing.length >= 32
          ? existing
          : _generateSecret();
      await InstallationStore.saveDevice({'secret': secret});
    }
    // Ne jamais effacer la preuve historique tant que le coffre ne l'a
    // pas relue correctement, y compris si l'application a été tuée.
    if (existing != null) await prefs.remove(_kSecret);
    return secret;
  }

  String _generateSecret() {
    final Random rnd = Random.secure();
    final List<int> bytes = List<int>.generate(32, (_) => rnd.nextInt(256));
    return base64Url.encode(bytes);
  }

  /// En-têtes à poser sur device-source, backup, et le diagnostic.
  Future<Map<String, String>> headers({bool jsonBody = false}) async {
    final String secret = await getOrCreate();
    return <String, String>{
      'Accept': 'application/json',
      if (jsonBody) 'Content-Type': 'application/json',
      kDeviceSecretHeader: secret,
    };
  }

  /// Déclare le secret au Worker. Best-effort : un échec réseau ne
  /// bloque pas la lecture (l'ancien logiciel est encore accepté
  /// tant que le serveur n'a pas d'empreinte).
  Future<void> enroll(String mac) async {
    try {
      if (!mac.startsWith('MK:')) return;
      final String secret = await getOrCreate();
      final String androidId = await DeviceIdentity.instance.androidId();
      await http
          .post(
            Uri.parse('$kSubscriptionBaseUrl/api/device-proof'),
            headers: const <String, String>{
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
            body: jsonEncode(<String, String>{
              'mac': mac,
              'androidId': androidId,
              'secret': secret,
            }),
          )
          .timeout(const Duration(seconds: 8));
    } catch (e) {
      if (kDebugMode) debugPrint('[DeviceSecret] enroll: $e');
    }
  }
}
