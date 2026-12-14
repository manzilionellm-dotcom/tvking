import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../app/app_platform.dart';
import 'build_flags.dart';
import 'play_store_update.dart';

bool get zunoPlayUpdates =>
    kIsPlayBuild &&
    AppPlatform.isZuno &&
    !kIsWeb &&
    defaultTargetPlatform == TargetPlatform.android;
const zunoPlayPackage = 'com.sevenmotion.tv.seven_tv';
const zunoPlayListing =
    'https://play.google.com/store/apps/details?id=$zunoPlayPackage';

/// Atlas annonce une version. Seul Google Play connaît l'éligibilité de
/// l'appareil (piste de test, pays et déploiement progressif notamment).
class ZunoPlayUpdate {
  const ZunoPlayUpdate._(
      {this.versionCode = 0,
      this.versionName = '',
      this.priority = false,
      this.notes = '',
      this.offline = false});

  static const current = ZunoPlayUpdate._();
  static const unavailable = ZunoPlayUpdate._(offline: true);
  final int versionCode;
  final String versionName;
  final bool priority;
  final String notes;
  final bool offline;
  bool get newer => versionCode > 0;

  static ZunoPlayUpdate parse(Object? body, {required int installed}) {
    if (installed <= 0 || body is! Map) return unavailable;
    if (body['enabled'] == false) return current;
    final code = body['versionCode'];
    final name = body['versionName'];
    if (body['enabled'] != true ||
        body['packageName'] != zunoPlayPackage ||
        body['url'] != zunoPlayListing ||
        body['mandatory'] is! bool ||
        code is! int ||
        code < 1794999784 ||
        code > 2100000000 ||
        name is! String ||
        !RegExp(r'^[1-9][0-9]{0,8}$').hasMatch(name)) {
      return unavailable;
    }
    if (code <= installed) return current;
    final text = body['notes'];
    return ZunoPlayUpdate._(
        versionCode: code,
        versionName: name,
        priority: body['mandatory'] == true,
        notes: text is String &&
                text.length <= 600 &&
                !RegExp(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]').hasMatch(text)
            ? text.trim()
            : '');
  }

  /// Une préférence distincte par version, indépendante de la licence.
  /// Un changement d'heure ne doit pas prolonger le report au-delà d'un jour.
  String get _key => 'zuno.play.remind.$versionCode';
  static const _delay = Duration(hours: 24);

  Future<bool> shouldNotify({bool manual = false, DateTime? now}) async {
    if (!newer || priority || manual) return newer;
    try {
      final prefs = await SharedPreferences.getInstance();
      final at = prefs.getInt(_key);
      if (at == null) return true;
      final elapsed = (now ?? DateTime.now()).millisecondsSinceEpoch - at;
      if (elapsed >= 0 && elapsed < _delay.inMilliseconds) return false;
      await prefs.remove(_key);
      return true;
    } catch (_) {
      return true;
    }
  }

  Future<void> remindLater({DateTime? now}) async {
    if (!newer || priority) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(_key, (now ?? DateTime.now()).millisecondsSinceEpoch);
    } catch (_) {
      // Même si le stockage est indisponible, le rappel peut être fermé.
    }
  }

  static Future<ZunoPlayUpdate> check() async {
    if (!zunoPlayUpdates) return unavailable;
    final client = http.Client();
    try {
      final package = await PackageInfo.fromPlatform();
      return await read(
        client,
        packageName: package.packageName,
        installed: int.tryParse(package.buildNumber) ?? 0,
      ).timeout(const Duration(seconds: 6));
    } catch (_) {
      return unavailable;
    } finally {
      client.close();
    }
  }

  /// Un seul GET public. Ne jamais associer le contrôle des versions
  /// aux données d'activation, à la MAC ou à un jeton de l'installation.
  static Future<ZunoPlayUpdate> read(
    http.Client client, {
    required String packageName,
    required int installed,
  }) async {
    if (!zunoPlayUpdates || packageName != zunoPlayPackage || installed <= 0) {
      return unavailable;
    }
    try {
      const base = String.fromEnvironment('BACKEND_URL',
          defaultValue: 'https://api.zuno8k.com');
      final endpoint = Uri.parse('$base/api/zuno125/play-update');
      if (!endpoint.isScheme('https') ||
          endpoint.userInfo.isNotEmpty ||
          endpoint.hasQuery ||
          endpoint.hasFragment) {
        return unavailable;
      }
      final req = http.Request('GET', endpoint)
        ..followRedirects = false
        ..headers.addAll(
            {'Cache-Control': 'no-cache', 'Accept': 'application/json'});
      final response = await client.send(req);
      if (response.statusCode != 200) return unavailable;
      final data = <int>[];
      await for (final chunk in response.stream) {
        if (data.length + chunk.length > 16384) return unavailable;
        data.addAll(chunk);
      }
      return parse(jsonDecode(utf8.decode(data)), installed: installed);
    } catch (_) {
      return unavailable;
    }
  }

  /// Le lanceur existant construit lui-même l'adresse HTTPS pour le
  /// paquet installé. Aucun lien fourni par le serveur n'est ouvert.
  static Future<bool> openListing() async {
    if (!zunoPlayUpdates) return false;
    try {
      if ((await PackageInfo.fromPlatform()).packageName != zunoPlayPackage) {
        return false;
      }
      return await openPlayStoreUpdate();
    } catch (_) {
      return false;
    }
  }
}
