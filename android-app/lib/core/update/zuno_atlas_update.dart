import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../app/app_platform.dart';
import 'build_flags.dart';
import 'update_check.dart';
import 'update_manifest.dart';

/// Canal APK distinct. Une compilation Play ne peut jamais l'activer.
bool get kZunoAtlasUpdates =>
    !kIsPlayBuild &&
    !kIsWeb &&
    AppPlatform.isZuno &&
    defaultTargetPlatform == TargetPlatform.android;

const zunoAtlasPackage = 'com.sevenmotion.tv.seven_tv';

/// Atlas sélectionne la version. Le client reconstruit l'unique adresse
/// GitHub admissible, sans accepter d'autre hôte, dépôt, redirection de
/// manifeste, paramètre de requête ou fichier qui ne serait pas cette APK.
class ZunoUpdate {
  const ZunoUpdate(this.status, {this.manifest, this.notes = ''});
  final UpdateCheckStatus status;
  final UpdateManifest? manifest;
  final String notes;

  static const unavailable = ZunoUpdate(UpdateCheckStatus.unavailable);
  static const current = ZunoUpdate(UpdateCheckStatus.upToDate);
  static const unsupported = ZunoUpdate(UpdateCheckStatus.unsupported);

  // L'URL est liée à la fois au nom et au code de version. On réutilise
  // cette validation pour toute demande directe au service de téléchargement.
  static bool validApk(
          String name, int code, String sha, int size, Object? url) =>
      RegExp(r'^[1-9][0-9]{0,8}$').hasMatch(name) &&
      code >= 1794999784 &&
      code <= 2100000000 &&
      RegExp(r'^[0-9a-f]{64}$').hasMatch(sha) &&
      size > 0 &&
      size <= 512 * 1024 * 1024 &&
      url ==
          'https://github.com/manzilionellm-dotcom/tvking/releases/download/'
              'zuno-download-$name-$code/ZUNO-auto-$name.apk';

  static ZunoUpdate parse(Object? body,
      {required String packageName, required int installed}) {
    if (packageName != zunoAtlasPackage || installed <= 0) return unsupported;
    if (body is! Map) return unavailable;
    if (body['enabled'] == false) return current;
    final name = body['versionName'];
    final code = body['versionCode'];
    final sha = body['sha256'];
    final size = body['size'];
    if (body['enabled'] != true ||
        body['packageName'] != packageName ||
        name is! String ||
        code is! int ||
        sha is! String ||
        size is! int ||
        body['mandatory'] is! bool ||
        !validApk(name, code, sha, size, body['url'])) {
      return unavailable;
    }
    final manifest = UpdateManifest.tryParse(body, currentBuild: 0);
    if (manifest == null) return unavailable;
    if (manifest.versionCode <= installed) return current;
    final notes = body['notes'];
    return ZunoUpdate(UpdateCheckStatus.available,
        manifest: manifest,
        notes: notes is String &&
                notes.length <= 600 &&
                !RegExp(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]').hasMatch(notes)
            ? notes.trim()
            : '');
  }

  /// Les releases redirigent normalement vers une URL signée temporaire.
  /// Aucun autre domaine, port, protocole ou deuxième saut n'est admis.
  static Future<http.StreamedResponse> fetchApk(
      http.Client client, UpdateManifest offer) async {
    if (!kZunoAtlasUpdates ||
        !validApk(offer.versionName, offer.versionCode, offer.sha256,
            offer.sizeBytes, offer.url)) {
      throw const FormatException('APK non autorisé');
    }
    Future<http.StreamedResponse> send(Uri uri) =>
        client.send(http.Request('GET', uri)..followRedirects = false);
    final first = await send(Uri.parse(offer.url));
    if (!const {301, 302, 303, 307, 308}.contains(first.statusCode)) {
      return first;
    }
    await first.stream.listen(null).cancel();
    final target = Uri.tryParse(first.headers['location'] ?? '');
    if (target == null ||
        !target.isScheme('https') ||
        target.userInfo.isNotEmpty ||
        target.port != 443 ||
        target.hasFragment ||
        !const {
          'release-assets.githubusercontent.com',
          'objects.githubusercontent.com'
        }.contains(target.host)) {
      throw const FormatException('Redirection APK refusée');
    }
    return send(target);
  }

  /// Nouvelle lecture avant l'installation : ne jamais ouvrir l'installateur
  /// si la version est suspendue ou a changé pendant le téléchargement.
  bool stillOffers(UpdateManifest offered) {
    final actual = manifest;
    return actual != null &&
        actual.versionCode == offered.versionCode &&
        actual.versionName == offered.versionName &&
        actual.sha256 == offered.sha256 &&
        actual.sizeBytes == offered.sizeBytes &&
        actual.url == offered.url;
  }

  static Future<ZunoUpdate> check() async {
    if (!kZunoAtlasUpdates) return unsupported;
    try {
      final app = await PackageInfo.fromPlatform();
      final client = http.Client();
      try {
        return await read(
          client,
          packageName: app.packageName,
          installed: int.tryParse(app.buildNumber) ?? 0,
        ).timeout(const Duration(seconds: 6));
      } finally {
        client.close();
      }
    } catch (_) {
      return unavailable;
    }
  }

  /// GET public, sans MAC, code, jeton ni clé d'installation. Le mode
  /// obligatoire n’est jamais conservé hors ligne ou entre deux lancements.
  static Future<ZunoUpdate> read(
    http.Client client, {
    required String packageName,
    required int installed,
  }) async {
    if (!kZunoAtlasUpdates ||
        packageName != zunoAtlasPackage ||
        installed <= 0) {
      return unsupported;
    }
    const base = String.fromEnvironment('BACKEND_URL',
        defaultValue: 'https://api.zuno8k.com');
    try {
      final origin = Uri.parse(base);
      if (!origin.isScheme('https') ||
          origin.host.isEmpty ||
          origin.userInfo.isNotEmpty ||
          origin.hasQuery ||
          origin.hasFragment ||
          (origin.path.isNotEmpty && origin.path != '/')) {
        return unavailable;
      }
      final req =
          http.Request('GET', origin.resolve('/api/zuno125/atlas-update'))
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
      return parse(jsonDecode(utf8.decode(data)),
          packageName: packageName, installed: installed);
    } catch (_) {
      return unavailable;
    }
  }
}

/// Le seul état persistant est la date du choix « Plus tard ». Aucune
/// obligation, URL, clé ou donnée d'appareil n'est écrite sur disque.
abstract final class ZunoLater {
  static String _key(int code) => 'zuno.atlas.later.v1.$code';

  static Future<void> save(UpdateManifest offer, {DateTime? now}) async {
    if (offer.mandatory || !kZunoAtlasUpdates) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(_key(offer.versionCode),
          (now ?? DateTime.now()).millisecondsSinceEpoch);
    } catch (_) {
      // Le bouton ferme la carte même si les préférences sont inaccessibles.
    }
  }

  static Future<bool> hidden(UpdateManifest offer,
      {required bool manual, DateTime? now}) async {
    if (manual || offer.mandatory || !kZunoAtlasUpdates) return false;
    try {
      final prefs = await SharedPreferences.getInstance();
      final key = _key(offer.versionCode);
      final saved = prefs.getInt(key);
      if (saved == null) return false;
      final elapsed = (now ?? DateTime.now()).millisecondsSinceEpoch - saved;
      if (elapsed >= 0 && elapsed < const Duration(hours: 24).inMilliseconds) {
        return true;
      }
      // Un recul de l'horloge ne doit pas prolonger le report.
      await prefs.remove(key);
    } catch (_) {}
    return false;
  }
}

/// Estimer l'espace de l'APK, de sa copie installée et des bibliothèques.
/// Une mesure inconnue n'est pas assimilée à un disque plein.
class ZunoSpace {
  const ZunoSpace(this.freeBytes, this.requiredBytes);
  final int freeBytes;
  final int requiredBytes;
  int get freeMb => freeBytes ~/ (1024 * 1024);
  int get requiredMb => (requiredBytes / (1024 * 1024)).ceil();

  static ZunoSpace? warning({
    required int freeBytes,
    required int sizeBytes,
    required bool cached,
  }) {
    final required = sizeBytes * (cached ? 2 : 3);
    return freeBytes >= 0 && freeBytes < required
        ? ZunoSpace(freeBytes, required)
        : null;
  }
}

/// Après une interruption réseau, repartir une seule fois du début,
/// uniquement si Atlas confirme toujours le même APK. Les rejets de taille,
/// d'empreinte, de signature ou d'espace disque ne sont jamais retentés.
Future<T?> zunoTransfer<T>({
  required Future<T?> Function(void Function() interrupted) download,
  required Future<bool> Function() confirm,
  Duration delay = const Duration(seconds: 2),
}) async {
  var interrupted = false;
  final first = await download(() => interrupted = true);
  if (first != null || !interrupted) return first;
  await Future<void>.delayed(delay);
  if (!await confirm()) return null;
  return download(() {});
}
