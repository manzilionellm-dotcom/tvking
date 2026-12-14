// =========================================================
//  update_service.dart — Mise a jour in-app (sideload)
// =========================================================
//  L'app n'est PAS distribuee par le Play Store : on gere donc nous-
//  memes la detection + le telechargement + l'installation du nouvel
//  APK, sans que le client desinstalle (la signature stable garantit
//  l'installation par-dessus, favoris/reglages conserves).
//
//  Source de verite : `version.json`, publie par le CI sur la release
//  `latest` a chaque build :
//    { "versionCode": 599, "versionName": "0.3.0",
//      "url": "https://.../releases/download/latest/7motion.apk",
//      "mandatory": false }
//
//  Comparaison : `versionCode` distant vs `buildNumber` local
//  (package_info_plus). Le CI passe --build-number=<run_number>, donc
//  le buildNumber augmente a chaque build → comparaison fiable.
//
//  Fail-open partout : la moindre erreur reseau/parse → on ne propose
//  rien, l'app continue normalement. Jamais de crash a cause de l'updater.
// =========================================================

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cryptography/cryptography.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../app/repair_flags.dart';
import '../blackbox/black_box.dart';
import '../app/app_platform.dart';
import 'build_flags.dart';
import 'zuno_atlas_update.dart';
import 'update_manifest.dart';
import 'update_check.dart';
import 'update_download_queue.dart';
import 'update_file_integrity.dart';
import 'update_storage.dart';

export 'update_check.dart' show UpdateCheckResult, UpdateCheckStatus;

class UpdateInfo {
  const UpdateInfo({
    required this.versionCode,
    required this.versionName,
    required this.url,
    required this.sha256,
    required this.sizeBytes,
    this.mandatory = false,
  });

  factory UpdateInfo.fromManifest(UpdateManifest manifest) => UpdateInfo(
        versionCode: manifest.versionCode,
        versionName: manifest.versionName,
        url: manifest.url,
        sha256: manifest.sha256,
        sizeBytes: manifest.sizeBytes,
        mandatory: manifest.mandatory,
      );

  final int versionCode;
  final String versionName;
  final String url;

  /// Empreinte SHA-256 hex (64 caractères) annoncée par version.json.
  final String sha256;

  /// Taille exacte du fichier, en octets.
  final int sizeBytes;
  final bool mandatory;

  /// Délai maximum d'un téléchargement. Au-delà, on abandonne
  /// plutôt que de laisser une barre immobile.
  static const Duration downloadTimeout = Duration(minutes: 3);
}

class UpdateService {
  UpdateService._();
  static final UpdateService instance = UpdateService._();

  /// `version.json` publie par le CI. Defaut = release `latest` (telephone).
  /// L'app TV (Zuno) pointe sur SA release au boot (main_tv.dart) : chaque
  /// produit ne voit que ses propres mises a jour.
  static String manifestUrl =
      'https://github.com/manzilionellm-dotcom/tvking/releases/download/latest/version.json';

  /// Manifestes EN PLUS de [manifestUrl]. Vide pour les clients. La box
  /// de test (build `test_box`) y met sa release de test : son bouton
  /// « Mise à jour » voit alors le dernier build, test OU client, le plus
  /// récent des deux (pickNewestManifest).
  static List<String> extraManifestUrls = const <String>[];

  /// Prefixe du fichier APK temporaire (pour un nom lisible dans l'installateur).
  static String apkPrefix = '7motion';

  /// PC Windows : manifeste de la release `zuno-windows` (écrit par
  /// build-zuno-windows.yml à chaque publication), installeur Zuno-Setup.exe.
  static String windowsManifestUrl =
      'https://github.com/manzilionellm-dotcom/tvking/releases/download/zuno-windows/version.json';

  /// Numéro du build PC, posé par le CI (--dart-define=ZUNO_WIN_BUILD=<run>).
  /// 0 = build local ou ancien : on ne propose aucune mise à jour.
  static const int _winBuild = int.fromEnvironment('ZUNO_WIN_BUILD');

  static bool get _isWindowsUpdater =>
      Platform.isWindows && !RepairFlags.updateLegacy && _winBuild > 0;

  /// Vrai quand le dernier essai a trouvé que Zuno n'a pas le droit
  /// d'installer une application, et que l'écran Android pour l'autoriser
  /// a été ouvert. L'écran Réglages affiche alors la marche à suivre.
  bool needsInstallPermission = false;

  static const MethodChannel _device =
      MethodChannel('com.manzilionellm.tvking/device');

  Future<UpdateCheckResult>? _checkInFlight;

  /// Compatibilité des vérifications silencieuses au démarrage.
  /// L'écran Réglages utilise [checkDetailed] pour distinguer une panne réseau
  /// d'une version réellement à jour.
  Future<UpdateInfo?> check() async {
    final UpdateManifest? manifest = (await checkDetailed()).manifest;
    return manifest == null ? null : UpdateInfo.fromManifest(manifest);
  }

  Future<UpdateCheckResult> checkDetailed() {
    final Future<UpdateCheckResult>? pending = _checkInFlight;
    if (pending != null) return pending;
    late final Future<UpdateCheckResult> work;
    work = _check().whenComplete(() {
      if (identical(_checkInFlight, work)) _checkInFlight = null;
    });
    _checkInFlight = work;
    return work;
  }

  Future<UpdateCheckResult> _check() async {
    if (kIsPlayBuild || (!Platform.isAndroid && !_isWindowsUpdater)) {
      return const UpdateCheckResult(UpdateCheckStatus.unsupported);
    }
    // Pas de repli sur la release historique si l'offre est suspendue :
    // Atlas reste l'unique source des offres pour les APK ZUNO Android.
    if (Platform.isAndroid && AppPlatform.isZuno) {
      final result = await ZunoUpdate.check();
      return UpdateCheckResult(result.status, manifest: result.manifest);
    }
    try {
      final int current = Platform.isWindows
          ? _winBuild
          : int.tryParse((await PackageInfo.fromPlatform()).buildNumber) ?? 0;
      if (current <= 0) {
        return const UpdateCheckResult(UpdateCheckStatus.unavailable);
      }
      final List<String> urls = Platform.isWindows
          ? <String>[windowsManifestUrl]
          : <String>[
              manifestUrl,
              if (!RepairFlags.updateLegacy) ...extraManifestUrls,
            ];
      final UpdateCheckResult result = await checkUpdateManifests(
        urls: urls,
        currentBuild: current,
        read: _readManifest,
      );
      BlackBox.instance.info(
          'MAJ',
          'installée $current · ${result.status.name}'
              '${result.manifest == null ? '' : ' · build ${result.manifest!.versionCode}'}'
              ' (${urls.toSet().length} source(s))');
      return result;
    } catch (e) {
      if (kDebugMode) debugPrint('[Update] check error: $e');
      BlackBox.instance.warn('MAJ', 'vérification impossible');
      return const UpdateCheckResult(UpdateCheckStatus.unavailable);
    }
  }

  /// Lit un version.json. `null` si injoignable, code HTTP ≠ 200 ou JSON
  /// cassé : pickNewestManifest l'ignore.
  Future<Object?> _readManifest(String url) async {
    try {
      final http.Response r =
          await http.get(Uri.parse(url), headers: const <String, String>{
        'Cache-Control': 'no-cache',
      }).timeout(const Duration(seconds: 8));
      if (r.statusCode != 200) return null;
      return jsonDecode(r.body);
    } catch (e) {
      BlackBox.instance.warn('MAJ', 'manifeste illisible : $e');
      return null;
    }
  }

  // ---------------------------------------------------------------
  //  PRÉ-TÉLÉCHARGEMENT (demande du propriétaire 27/09/2026) :
  //  « le client appuie sur Mise à jour et ça s'installe rapidement ».
  //  Dès qu'une nouvelle version est détectée (boot de la box ou ouverture
  //  des Paramètres), l'APK est téléchargé EN ARRIÈRE-PLAN. Quand le client
  //  appuie, le fichier est déjà là → l'installateur Android s'ouvre tout de
  //  suite, au lieu d'attendre ~50 Mo de téléchargement.
  //
  //  Sûreté :
  //   • écriture dans un « .part » puis renommage : un fichier coupé (box
  //     éteinte, réseau perdu) n'est JAMAIS pris pour un APK complet ;
  //   • taille vérifiée contre Content-Length quand le serveur la donne ;
  //   • un seul téléchargement à la fois (le bouton rejoint celui en cours
  //     et affiche sa progression au lieu d'en relancer un second) ;
  //   • les APK des versions précédentes sont supprimés (place disque).
  // ---------------------------------------------------------------

  /// Progression du téléchargement en cours (0..1), `null` si aucun.
  final ValueNotifier<double?> progress = ValueNotifier<double?>(null);

  final UpdateDownloadQueue<File?> _downloads = UpdateDownloadQueue<File?>();

  Future<File> _apkFile(int versionCode) async {
    final Directory dir = await getTemporaryDirectory();
    final bool win = Platform.isWindows;
    return File('${dir.path}/${updateFileName(
      windows: win,
      prefix: win ? 'zuno-setup' : apkPrefix,
      versionCode: versionCode,
    )}');
  }

  /// APK déjà complet pour [update] (pré-téléchargé), sinon `null`.
  Future<File?> readyApk(UpdateInfo update) async {
    try {
      final File f = await _apkFile(update.versionCode);
      if (await updateFileMatches(f,
          sizeBytes: update.sizeBytes, sha256: update.sha256)) {
        return f;
      }
      if (await f.exists()) await f.delete();
    } catch (_) {}
    return null;
  }

  /// Lance (ou rejoint) le téléchargement de l'APK de [update]. Renvoie le
  /// fichier complet, ou `null` en cas d'échec. Ne lance jamais deux
  /// téléchargements en parallèle.
  Future<File?> prefetch(UpdateInfo update,
      {Future<bool> Function()? confirmAtlas}) {
    final bool allowed =
        (Platform.isAndroid && !kIsPlayBuild) || _isWindowsUpdater;
    if (!allowed ||
        (Platform.isAndroid && AppPlatform.isZuno &&
            (!kZunoAtlasUpdates || confirmAtlas == null ||
                !ZunoUpdate.validApk(update.versionName, update.versionCode,
                    update.sha256, update.sizeBytes, update.url)))) {
      return Future<File?>.value(null);
    }
    return _downloads.run(
      '${update.versionCode}:${update.sha256}:${update.sizeBytes}:${update.url}',
      () => kZunoAtlasUpdates
          ? zunoTransfer<File>(
              download: (interrupted) => _download(update, interrupted: interrupted),
              confirm: confirmAtlas!,
            )
          : _download(update),
    );
  }

  Future<File?> _download(UpdateInfo update,
      {void Function()? interrupted}) async {
    final File? ready = await readyApk(update);
    if (ready != null) return ready;
    http.Client? client;
    IOSink? sink;
    File? part;
    try {
      final File file = await _apkFile(update.versionCode);
      part = File('${file.path}.part');
      await _purgeOld(file);
      BlackBox.instance.breadcrumb(
          'Mise a jour : telechargement build ${update.versionCode}');
      progress.value = 0;

      client = http.Client();
      final bool legacy = RepairFlags.updateLegacy;
      // Nouveau : on abandonne si rien n'arrive pendant 45 s, ou après
      // 20 min. Un débit lent mais régulier va au bout (box en Wi-Fi
      // faible). Repli : 3 minutes au total, comme avant.
      final Duration total = legacy
          ? UpdateDownloadLimits.legacyTotal
          : UpdateDownloadLimits.total;
      final Duration idle =
          legacy ? UpdateDownloadLimits.legacyTotal : UpdateDownloadLimits.idle;
      final response = kZunoAtlasUpdates
          ? ZunoUpdate.fetchApk(client, UpdateManifest(
              versionCode: update.versionCode, versionName: update.versionName,
              sha256: update.sha256, sizeBytes: update.sizeBytes,
              mandatory: update.mandatory, url: update.url))
          : client.send(http.Request('GET', Uri.parse(update.url)));
      final resp = await response.timeout(
          legacy ? total : UpdateDownloadLimits.connect);
      if (resp.statusCode != 200) {
        if (const {408, 500, 502, 503, 504}.contains(resp.statusCode)) {
          interrupted?.call();
        }
        BlackBox.instance.warn('MAJ', 'telechargement HTTP ${resp.statusCode}');
        return null;
      }
      final int? announcedLength = resp.contentLength;
      if (announcedLength != null &&
          announcedLength > 0 &&
          announcedLength != update.sizeBytes) {
        throw const FormatException('taille annoncée différente du manifeste');
      }
      int received = 0;
      sink = part.openWrite();
      // Empreinte calculée au fil de l'eau : on ne recharge pas
      // l'APK entier en mémoire (box à peu de RAM).
      final HashSink hasher = Sha256().newHashSink();
      final Stopwatch watch = Stopwatch()..start();
      await for (final List<int> chunk in resp.stream.timeout(idle)) {
        if (watch.elapsed > total) {
          throw TimeoutException('téléchargement trop long');
        }
        received += chunk.length;
        if (received > update.sizeBytes) {
          throw const FormatException('fichier plus grand que le manifeste');
        }
        sink.add(chunk);
        hasher.add(chunk);
        progress.value = received / update.sizeBytes;
      }
      await sink.flush();
      await sink.close();
      sink = null;
      hasher.close();
      if (!apkSizeMatches(
        received: received,
        expected: update.sizeBytes,
        contentLength: announcedLength,
      )) {
        BlackBox.instance.warn(
          'MAJ',
          'APK refusé ($received octets, attendu ${update.sizeBytes})',
        );
        try {
          await part.delete();
        } catch (_) {}
        return null;
      }
      final Hash hash = await hasher.hash();
      final String got =
          hash.bytes.map((int b) => b.toRadixString(16).padLeft(2, '0')).join();
      if (got != update.sha256) {
        BlackBox.instance.warn('MAJ', 'empreinte différente — fichier refusé');
        try {
          await part.delete();
        } catch (_) {}
        return null;
      }
      final File done = await part.rename(file.path);
      part = null;
      BlackBox.instance.info('MAJ',
          'APK pret (${(received / (1024 * 1024)).toStringAsFixed(1)} Mo) · build ${update.versionCode}');
      return done;
    } catch (e) {
      if (e is SocketException || e is TimeoutException ||
          e is http.ClientException || e is HttpException) {
        interrupted?.call();
      }
      // Ne pas journaliser l'adresse signée du fichier GitHub.
      if (kZunoAtlasUpdates) {
        BlackBox.instance.warn('MAJ', 'échec du téléchargement (${e.runtimeType})');
      } else {
        if (kDebugMode) debugPrint('[Update] download error: $e');
        BlackBox.instance.error('MAJ', 'echec telechargement', e);
      }
      return null;
    } finally {
      try {
        await sink?.close();
      } catch (_) {}
      client?.close();
      // Réseau coupé, réponse incorrecte ou empreinte refusée : ne conserver
      // aucun fichier partiel qui pourrait encombrer la box au redémarrage.
      try {
        if (part != null && await part.exists()) await part.delete();
      } catch (_) {}
      progress.value = null;
      BlackBox.instance.breadcrumb('');
    }
  }

  /// Supprime les anciens caches des autres versions. Un fichier récent peut
  /// encore être lu par l'installateur système : ne pas le retirer sous lui.
  Future<void> _purgeOld(File keep) async {
    try {
      final Directory dir = keep.parent;
      await for (final FileSystemEntity e in dir.list()) {
        final String name =
            e.uri.pathSegments.isEmpty ? '' : e.uri.pathSegments.last;
        if (!name.startsWith('$apkPrefix-') &&
            !name.startsWith('zuno-setup-')) {
          continue;
        }
        if (e.path == keep.path || e.path == '${keep.path}.part') continue;
        try {
          final DateTime modified = (await e.stat()).modified;
          if (DateTime.now().difference(modified) < const Duration(days: 1)) {
            continue;
          }
          await e.delete();
        } catch (_) {}
      }
    } catch (_) {}
  }

  /// Vérifie puis pré-télécharge en silence (appelé au démarrage de la box).
  /// Ne fait rien si l'app est à jour.
  Future<void> checkAndPrefetch() async {
    final UpdateInfo? u = await check();
    if (u != null) await prefetch(u);
  }

  /// Versions pour lesquelles l'installateur a déjà été ouvert tout seul.
  /// Une fois par version et par box : si le client a refusé, on ne
  /// rouvre pas la fenêtre toutes les 30 min ; Réglages → Mise à jour
  /// reste là, et le prochain démarrage réessaie.
  static const String autoPromptedKey = 'zuno.update.auto_prompted.v1';

  /// Faut-il ouvrir l'installateur tout seul ? Décision pure, testée.
  /// [off] : repli `zuno.update.auto_install_off`. [busy] : une chaîne
  /// joue (on attend l'accueil). [canInstall] : autorisation Android
  /// « applications inconnues » présente (sans elle, on n'ouvre pas les
  /// réglages dans le dos du client : l'APK reste prêt pour Réglages).
  /// [alreadyPrompted] : déjà proposé pour cette version sur cette box.
  static bool shouldAutoInstall({
    required bool off,
    required bool busy,
    required bool canInstall,
    required bool alreadyPrompted,
  }) {
    if (off) return false;
    if (busy) return false;
    if (!canInstall) return false;
    return !alreadyPrompted;
  }

  bool _autoBusy = false;

  /// Mise à jour « sans bouton » (demande du propriétaire, 05/10/2026) :
  /// vérifie, télécharge et vérifie l'APK en silence, puis, dès que la box
  /// est à l'accueil, ouvre l'installateur Android. Il reste la seule
  /// chose qu'Android impose à toute app hors Play Store : la confirmation
  /// « Installer ». (Le build Play Store, lui, se met à jour sans rien.)
  /// [busy] dit si une chaîne joue ; on attend au plus [waitIdle].
  /// Jamais d'exception : une erreur laisse l'app comme elle est.
  Future<void> autoUpdate({
    required bool Function() busy,
    Duration waitIdle = const Duration(minutes: 30),
    Duration idlePoll = const Duration(seconds: 30),
  }) async {
    // Les annonces Atlas passent par le bouton de la fiche de mise à jour.
    // Les anciens minuteurs ne lancent ni téléchargement ni installateur.
    if ((Platform.isAndroid && AppPlatform.isZuno) || _autoBusy) return;
    _autoBusy = true;
    try {
      final UpdateInfo? u = await check();
      if (u == null) return;
      final File? file = await prefetch(u);
      if (file == null) return;
      if (RepairFlags.autoInstallOff) {
        BlackBox.instance
            .info('MAJ', 'APK prêt, installation auto coupée (repli)');
        return;
      }
      // Attend l'accueil : on n'ouvre pas une fenêtre sur une chaîne.
      final DateTime deadline = DateTime.now().add(waitIdle);
      while (busy() && DateTime.now().isBefore(deadline)) {
        await Future<void>.delayed(idlePoll);
      }
      bool prompted = false;
      SharedPreferences? prefs;
      try {
        prefs = await SharedPreferences.getInstance();
        prompted = (prefs.getStringList(autoPromptedKey) ?? const <String>[])
            .contains('${u.versionCode}');
      } catch (_) {
        prompted = false;
      }
      final bool canInstall =
          Platform.isAndroid ? await _canInstallPackages() : true;
      final bool go = shouldAutoInstall(
        off: RepairFlags.autoInstallOff,
        busy: busy(),
        canInstall: canInstall,
        alreadyPrompted: prompted,
      );
      if (!go) {
        BlackBox.instance.info(
          'MAJ',
          'APK ${u.versionCode} prêt, installateur non ouvert '
              '(${busy() ? 'lecture en cours' : !canInstall ? 'autorisation absente' : 'déjà proposé'})',
        );
        return;
      }
      try {
        final List<String> done =
            prefs?.getStringList(autoPromptedKey) ?? <String>[];
        await prefs?.setStringList(
          autoPromptedKey,
          <String>[
            ...done.where((String v) => v != '${u.versionCode}'),
            '${u.versionCode}'
          ].take(5).toList(),
        );
      } catch (_) {}
      BlackBox.instance
          .info('MAJ', 'installation automatique → build ${u.versionCode}');
      await downloadAndInstall(u);
    } catch (e) {
      BlackBox.instance.warn('MAJ', 'mise à jour automatique interrompue : $e');
    } finally {
      _autoBusy = false;
    }
  }

  /// Télécharge l'APK si besoin (ou utilise celui déjà pré-téléchargé) puis
  /// lance l'installateur système Android. Retourne `true` si
  /// l'installateur a bien été lancé (le client confirme ensuite : Android
  /// l'exige pour toute app installée hors Play Store).
  Future<bool> downloadAndInstall(
    UpdateInfo update, {
    void Function(double progress)? onProgress,
    Future<bool> Function()? confirmAtlas,
  }) async {
    if (kIsPlayBuild || (Platform.isAndroid && AppPlatform.isZuno &&
        (!kZunoAtlasUpdates || confirmAtlas == null))) {
      return false;
    }
    void relay() {
      final double? v = progress.value;
      if (v != null) onProgress?.call(v);
    }

    progress.addListener(relay);
    relay(); // Un téléchargement déjà avancé doit l'afficher immédiatement.
    needsInstallPermission = false;
    try {
      final File? file = await prefetch(update, confirmAtlas: confirmAtlas);
      if (file == null) return false;
      // PC : l'installeur vérifié remplace Zuno puis le relance. Windows
      // demande la confirmation administrateur (comme Android demande
      // « Installer ? »). On ferme l'app pour libérer ses fichiers.
      if (Platform.isWindows) {
        BlackBox.instance
            .info('MAJ', 'installeur Windows → build ${update.versionCode}');
        await Process.start(
          file.path,
          kWindowsInstallerArgs,
          mode: ProcessStartMode.detached,
        );
        unawaited(
            Future<void>.delayed(const Duration(seconds: 1), () => exit(0)));
        return true;
      }
      if (kZunoAtlasUpdates) {
        // En plus du SHA-256 et de la taille, Android relit l'identité
        // réelle de l'archive et compare ses certificats à l'app installée.
        final valid = await _device.invokeMethod<bool>('verifyZunoUpdate', {
          'path': file.path,
          'versionCode': update.versionCode,
          'versionName': update.versionName,
        });
        if (valid != true || !await confirmAtlas!()) return false;
      }
      // Android 8+ : sans l'autorisation « applications inconnues » pour
      // Zuno, l'installateur refuse (et certaines box n'offrent même pas
      // le bouton Paramètres). On ouvre nous-mêmes le bon écran ; l'APK
      // déjà vérifié reste prêt pour le prochain appui.
      if ((kZunoAtlasUpdates || !RepairFlags.updateLegacy) && !await _canInstallPackages()) {
        final bool opened = await _openInstallPermission();
        needsInstallPermission = true;
        BlackBox.instance.warn('MAJ',
            'autorisation « applications inconnues » absente · réglage ${opened ? 'ouvert' : 'introuvable'}');
        return false;
      }
      // Lance l'installateur Android (necessite la permission
      // REQUEST_INSTALL_PACKAGES, ajoutee au manifest par le CI).
      BlackBox.instance
          .info('MAJ', 'installateur Android → build ${update.versionCode}');
      final OpenResult res = await OpenFilex.open(
        file.path,
        type: 'application/vnd.android.package-archive',
      );
      if (res.type != ResultType.done) {
        BlackBox.instance
            .warn('MAJ', 'installateur non lance : ${res.type} ${res.message}');
      }
      return res.type == ResultType.done;
    } catch (e) {
      if (kDebugMode) debugPrint('[Update] install error: $e');
      BlackBox.instance.error('MAJ', 'echec installation', e);
      return false;
    } finally {
      progress.removeListener(relay);
    }
  }

  /// Le cache ne réduit la place nécessaire que si le fichier est entier
  /// et vérifié. Éviter de le relire inutilement sur les box peu puissantes.
  Future<ZunoSpace?> zunoStorage(UpdateInfo update) async {
    if (!kZunoAtlasUpdates || !Platform.isAndroid) return null;
    try {
      final dir = await getTemporaryDirectory();
      final free = await _device.invokeMethod<int>('getFreeBytes', {'path': dir.path});
      if (free == null || free < 0 || free >= update.sizeBytes * 3) return null;
      return ZunoSpace.warning(
          freeBytes: free,
          sizeBytes: update.sizeBytes,
          cached: await readyApk(update) != null);
    } catch (_) {
      return null;
    }
  }

  /// Place libre en Mo si elle risque de manquer pour installer [update],
  /// sinon `null`. Sert seulement à PRÉVENIR (voir update_storage.dart).
  Future<int?> tightStorageMb(UpdateInfo update) async {
    if (!Platform.isAndroid || RepairFlags.updateLegacy) return null;
    try {
      final Directory dir = await getTemporaryDirectory();
      final int free = await _device.invokeMethod<int>(
              'getFreeBytes', <String, dynamic>{'path': dir.path}) ??
          -1;
      // Un APK déjà téléchargé ne prendra pas de place en plus.
      final bool ready = await readyApk(update) != null;
      final bool tight = updateStorageIsTight(
        freeBytes: free,
        apkBytes: ready ? update.sizeBytes * 2 ~/ 3 : update.sizeBytes,
      );
      if (!tight) return null;
      BlackBox.instance.warn(
          'MAJ', 'peu de place : ${updateFreeMegabytes(free)} Mo libres');
      return updateFreeMegabytes(free);
    } catch (_) {
      return null;
    }
  }

  Future<bool> _canInstallPackages() async {
    try {
      return await _device.invokeMethod<bool>('canInstallPackages') ?? !kZunoAtlasUpdates;
    } catch (_) {
      // Sans réponse native, le canal APK Atlas ne peut pas installer.
      return !kZunoAtlasUpdates;
    }
  }

  Future<bool> _openInstallPermission() async {
    try {
      return await _device.invokeMethod<bool>('openInstallPermission') ?? false;
    } catch (_) {
      return false;
    }
  }
}
