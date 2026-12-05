// =========================================================
//  black_box.dart — BOÎTE NOIRE (enregistreur de vol de l'application)
// =========================================================
//  Décision du propriétaire (25/09/2026) : quand l'app se ferme toute seule,
//  on doit pouvoir lire EXACTEMENT pourquoi, depuis la télé, sans ordinateur.
//
//  Ce que fait cette classe (et rien d'autre que consigner) :
//    • JOURNAL SUR DISQUE, écrit de façon SYNCHRONE avec flush immédiat : une
//      mort brutale du process (kill mémoire, plantage natif) ne perd pas la
//      dernière ligne. Fichier tournant : `blackbox.log` (≤ 512 Ko) puis
//      `blackbox.1.log` (génération précédente). Jamais plus de ~1 Mo.
//    • FIL D'ARIANE (`breadcrumb`) : la « dernière action en cours », écrite
//      dans un petit fichier séparé → au redémarrage suivant on sait ce que
//      l'app faisait quand elle est morte (ex. « import Xtream S1, 31 Mo »).
//    • SESSION : marqueur « sortie propre » posé quand l'app passe en arrière-
//      plan ou se ferme normalement ; absent au boot suivant = FERMETURE BRUTALE.
//    • RAISON NATIVE (Android 11+) : `getLastExitInfo` du plugin tvking_device
//      (ActivityManager.getHistoricalProcessExitReasons) → LOW_MEMORY / ANR /
//      CRASH_NATIVE… + mémoire au moment de la mort. C'est la preuve.
//    • MÉMOIRE : échantillon toutes les 30 s (PSS du process, RAM dispo, seuil
//      « mémoire basse » d'Android) + à la demande autour des étapes lourdes.
//    • GELS DU FIL UI : chien de garde qui mesure la dérive d'un Timer 500 ms
//      → tout blocage > 700 ms est consigné avec l'action en cours. C'est
//      précisément ce qui précède un ANR (Android tue à ~5 s).
//    • ERREURS : tout ce que `CrashReporting` rattrape passe aussi ici.
//
//  Coût : négligeable (quelques écritures de 100 octets par minute en usage
//  normal). Aucune dépendance ajoutée : path_provider + dart:io + le plugin
//  local tvking_device. Aucun élément visuel : l'écran de lecture est à part
//  (features/tv/presentation/tv_black_box_screen.dart).
// =========================================================
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:path_provider/path_provider.dart';

import '../app/repair_flags.dart';
import '../crash/crash_device_label.dart';
import 'black_box_line.dart';
import 'black_box_redaction.dart';

export 'black_box_line.dart' show BbLevel;

/// Résumé de la dernière session, calculé au démarrage.
class BlackBoxLastExit {
  const BlackBoxLastExit({
    required this.brutal,
    required this.at,
    required this.lastAction,
    required this.nativeReason,
    required this.nativeDescription,
    required this.pssMb,
    required this.rssMb,
    this.deviceLabel = '',
  });

  /// Vrai si la session précédente ne s'est PAS terminée proprement.
  final bool brutal;

  /// Date approximative de la fin de la session précédente.
  final DateTime? at;

  /// Dernier fil d'Ariane écrit avant la mort.
  final String lastAction;

  /// Raison Android (API 30+), ex. « LOW_MEMORY (tuée : mémoire insuffisante) ».
  final String nativeReason;
  final String nativeDescription;
  final int pssMb;
  final int rssMb;

  /// Fabricant, modèle et API. Vide si l'OS ne les a pas donnés.
  /// Jamais une MAC ni un identifiant de flux.
  final String deviceLabel;

  String get headline {
    final String mem = pssMb > 0 ? ' · mémoire $pssMb Mo' : '';
    final String device = deviceLabel.isEmpty ? '' : ' · $deviceLabel';
    if (nativeReason.isNotEmpty) return 'SORTIE ANDROID · $nativeReason$mem$device';
    if (!brutal) return 'Dernière session passée en arrière-plan. Cause de sortie inconnue.';
    return 'Session interrompue · cause Android inconnue$device';
  }
}

class BlackBox {
  BlackBox._();
  static final BlackBox instance = BlackBox._();

  static const MethodChannel _device =
      MethodChannel('com.manzilionellm.tvking/device');

  static const int _kMaxBytes = 512 * 1024;
  static const Duration _kMemoryEvery = Duration(seconds: 30);
  static const Duration _kWatchdogTick = Duration(milliseconds: 500);
  static const Duration _kStallThreshold = Duration(milliseconds: 700);

  /// Délai max entre une ligne d'information et son fsync regroupé
  /// (voir black_box_line.dart). Les avertissements et erreurs n'attendent pas.
  static const Duration _kDeferredFlush = Duration(seconds: 1);

  Directory? _dir;
  RandomAccessFile? _file;
  int _size = 0;
  bool _ready = false;
  String _breadcrumb = '';
  BlackBoxLastExit? _lastExit;
  Timer? _memTimer;
  Timer? _watchdog;
  Timer? _flushTimer;
  DateTime _lastTick = DateTime.now();
  AppLifecycleListener? _lifecycle;
  String _appVersion = '?';

  bool get isReady => _ready;
  BlackBoxLastExit? get lastExit => _lastExit;
  String get appVersion => _appVersion;

  /// Chemin du journal courant (pour l'écran de lecture).
  File? get logFile => _dir == null ? null : File('${_dir!.path}/blackbox.log');
  File? get _prevFile => _dir == null ? null : File('${_dir!.path}/blackbox.1.log');
  File? get _crumbFile => _dir == null ? null : File('${_dir!.path}/blackbox.last_action');
  File? get _sessionFile => _dir == null ? null : File('${_dir!.path}/blackbox.session');

  // ---------------------------------------------------------------------
  //  Démarrage
  // ---------------------------------------------------------------------

  /// À appeler UNE fois, tôt au boot (après `ensureInitialized`). Ne throw
  /// jamais : sans disque, la boîte noire se tait et l'app démarre quand même.
  Future<void> initialize({required String flavor}) async {
    if (_ready) return;
    try {
      _dir = await getApplicationSupportDirectory();
      await _rotateIfNeeded();
      _file = await logFile!.open(mode: FileMode.append);
      _size = await logFile!.length();
      _ready = true;
    } catch (e) {
      debugPrint('[BlackBox] disque indisponible : $e');
      return;
    }

    // 1) Analyse de la session PRÉCÉDENTE (avant d'écrire quoi que ce soit).
    _lastExit = await _analysePreviousSession();

    // 2) Nouvelle session : marqueur « pas encore sortie proprement ».
    _breadcrumb = '';
    try {
      final PackageInfo p = await PackageInfo.fromPlatform();
      _appVersion = '${p.version}+${p.buildNumber}';
    } catch (_) {}

    _writeSession(clean: false);
    _line(BbLevel.info, 'BOOT',
        '===== démarrage $flavor v$_appVersion =====');
    if (_lastExit != null) {
      final BlackBoxLastExit x = _lastExit!;
      _line(x.brutal ? BbLevel.fatal : BbLevel.info, 'EXIT',
          'session précédente : ${x.headline}'
          '${x.lastAction.isEmpty ? '' : ' · dernière action : ${x.lastAction}'}'
          '${x.nativeDescription.isEmpty ? '' : ' · ${x.nativeDescription}'}');
    }
    await _logDevice();
    await logMemory('boot');

    // 3) Sondes continues.
    _memTimer = Timer.periodic(_kMemoryEvery, (_) => logMemory('périodique'));
    _lastTick = DateTime.now();
    _watchdog = Timer.periodic(_kWatchdogTick, _onWatchdogTick);

    // 4) Cycle de vie : sortie propre / retour.
    _lifecycle = AppLifecycleListener(
      onPause: () {
        _line(BbLevel.info, 'APP', 'arrière-plan');
        _writeSession(clean: true);
        // Dehors, Android peut tuer le processus : on synchronise maintenant.
        _flushNow();
      },
      onResume: () {
        _line(BbLevel.info, 'APP', 'premier plan');
        _writeSession(clean: false);
      },
      onDetach: () {
        _line(BbLevel.info, 'APP', 'fermeture normale');
        _writeSession(clean: true);
        _flushNow();
      },
    );
  }

  Future<T?> _androidDevice<T>(String method) async {
    if (defaultTargetPlatform != TargetPlatform.android) return null;
    return _device.invokeMethod<T>(method);
  }

  Future<BlackBoxLastExit?> _analysePreviousSession() async {
    bool hadSession = false;
    int? previousPid;
    bool clean = true;
    DateTime? at;
    try {
      final File? f = _sessionFile;
      if (f != null && await f.exists()) {
        hadSession = true;
        final Map<String, dynamic> j =
            jsonDecode(await f.readAsString()) as Map<String, dynamic>;
        clean = j['clean'] == true;
        previousPid = (j['pid'] as num?)?.toInt();
        final int ts = (j['at'] as num?)?.toInt() ?? 0;
        if (ts > 0) at = DateTime.fromMillisecondsSinceEpoch(ts);
      }
    } catch (_) {}
    if (!hadSession) return null; // tout premier lancement

    String lastAction = '';
    try {
      final File? c = _crumbFile;
      if (c != null && await c.exists()) lastAction = redactBlackBox((await c.readAsString()).trim());
    } catch (_) {}

    bool? nativeFault;
    String reason = '';
    String desc = '';
    int pss = 0;
    int rss = 0;
    String deviceLabel = '';
    try {
      final Object? info = await _androidDevice<Object?>('getDeviceInfo');
      if (info is Map) {
        deviceLabel = crashDeviceLabel(
          manufacturer: '${info['manufacturer'] ?? ''}',
          model: '${info['model'] ?? ''}',
          sdk: '${info['sdk'] ?? ''}',
        );
      }
    } catch (_) {}
    try {
      final Object? raw = await _androidDevice<Object?>('getLastExitInfo');
      if (raw is List && at != null) {
        final int since = at.millisecondsSinceEpoch;
        final int now = DateTime.now().millisecondsSinceEpoch;
        // API 30+ peut renvoyer plusieurs arrêts, y compris un service du paquet.
        // Les anciennes sessions sans PID sont bornées par l'heure et le processus principal.
        for (final Object? entry in raw) {
          if (entry is! Map || entry['isMainProcess'] != true) continue;
          final int timestamp = (entry['timestamp'] as num?)?.toInt() ?? 0;
          if (timestamp < since || timestamp > now) continue;
          if (previousPid != null && entry['pid'] != previousPid) continue;
          nativeFault = entry['isFault'] as bool?;
          reason = (entry['reasonName'] ?? '').toString();
          desc = redactBlackBox((entry['description'] ?? '').toString());
          pss = (entry['pssMb'] as num?)?.toInt() ?? 0;
          rss = (entry['rssMb'] as num?)?.toInt() ?? 0;
          at = DateTime.fromMillisecondsSinceEpoch(timestamp);
          break;
        }
      }
    } catch (_) {}

    return BlackBoxLastExit(
      brutal: nativeFault ?? !clean,
      at: at,
      lastAction: lastAction,
      nativeReason: reason,
      nativeDescription: desc,
      pssMb: pss,
      rssMb: rss,
      deviceLabel: deviceLabel,
    );
  }

  Future<void> _logDevice() async {
    try {
      final Object? d = await _androidDevice<Object?>('getDeviceInfo');
      final Object? m = await _androidDevice<Object?>('getMemoryInfo');
      if (d is Map) {
        _line(BbLevel.info, 'DEVICE',
            '${d['manufacturer']} ${d['model']} · Android ${d['release']} (API ${d['sdk']})'
            '${m is Map ? ' · RAM ${m['totalMb']} Mo${m['lowRam'] == true ? ' (low RAM)' : ''}' : ''}');
      }
    } catch (_) {}
  }

  // ---------------------------------------------------------------------
  //  API publique de consignation
  // ---------------------------------------------------------------------

  /// Ligne d'information (écran ouvert, import terminé, zap…).
  void info(String tag, String message) => _line(BbLevel.info, tag, message);

  void warn(String tag, String message) => _line(BbLevel.warn, tag, message);

  void error(String tag, String message, [Object? err]) =>
      _line(BbLevel.error, tag, err == null ? message : '$message : $err');

  /// « Action en cours » : écrite aussi dans un fichier séparé pour survivre
  /// à une mort brutale. Passer une chaîne vide quand l'action est finie.
  void breadcrumb(String action) {
    // Même expurgation que le journal : ce fichier est relu au boot suivant.
    _breadcrumb = RepairFlags.blackBoxRaw ? action : redactBlackBox(action);
    try {
      // Écriture SYNCHRONE (dans le noyau avant de rendre la main : survit à
      // une mort du processus, c'est tout son rôle), mais SANS fsync : pendant
      // un import, ce fichier est réécrit à chaque lot de catégories (~230
      // fois pour 919 catégories) et chaque fsync sur le fil UI pouvait
      // attendre derrière les écritures SQLite. Repli : blackBoxFsyncAll.
      _crumbFile?.writeAsStringSync(
        _breadcrumb,
        flush: RepairFlags.blackBoxFsyncAll,
      );
    } catch (_) {}
    if (action.isNotEmpty) _line(BbLevel.info, 'ACTION', action);
  }

  /// Échantillon mémoire (PSS process, RAM dispo, seuil système).
  Future<void> logMemory(String context) async {
    if (!_ready) return;
    try {
      final Object? raw = await _androidDevice<Object?>('getProcessMemory');
      final int rss = ProcessInfo.currentRss ~/ (1024 * 1024);
      if (raw is Map) {
        final bool low = raw['lowMemory'] == true;
        _line(low ? BbLevel.warn : BbLevel.info, 'MEM',
            '[$context] process ${raw['pssMb']} Mo (rss $rss, natif ${raw['nativeHeapMb']}) · '
            'dispo ${raw['availMb']}/${raw['totalMb']} Mo · seuil ${raw['thresholdMb']} Mo'
            '${low ? ' · MÉMOIRE BASSE (Android va tuer des apps)' : ''}');
      } else {
        _line(BbLevel.info, 'MEM', '[$context] rss $rss Mo');
      }
    } catch (_) {}
  }

  /// Chien de garde : un Timer de 500 ms qui arrive avec > 700 ms de retard
  /// signifie que le fil UI a été BLOQUÉ pendant ce temps.
  void _onWatchdogTick(Timer _) {
    final DateTime now = DateTime.now();
    final Duration late = now.difference(_lastTick) - _kWatchdogTick;
    _lastTick = now;
    if (late > _kStallThreshold) {
      _line(late.inMilliseconds >= 3000 ? BbLevel.error : BbLevel.warn, 'GEL',
          'fil UI bloqué ~${late.inMilliseconds} ms'
          '${_breadcrumb.isEmpty ? '' : ' pendant : $_breadcrumb'}');
    }
  }

  // ---------------------------------------------------------------------
  //  Lecture (écran Boîte noire)
  // ---------------------------------------------------------------------

  /// Les [max] dernières lignes (journal précédent + courant), plus récentes
  /// en fin de liste.
  Future<List<String>> tail({int max = 400}) async {
    if (!_ready) return const <String>['(boîte noire indisponible : disque)'];
    final List<String> out = <String>[];
    try {
      final File? prev = _prevFile;
      if (prev != null && await prev.exists()) {
        out.addAll(const LineSplitter().convert(await prev.readAsString()));
      }
      final File? cur = logFile;
      if (cur != null && await cur.exists()) {
        out.addAll(const LineSplitter().convert(await cur.readAsString()));
      }
    } catch (e) {
      out.add('(lecture impossible : $e)');
    }
    return out.length > max ? out.sublist(out.length - max) : out;
  }

  /// Vide le journal (garde la session courante ouverte).
  Future<void> clear() async {
    if (!_ready) return;
    try {
      await _file?.close();
      final File? prev = _prevFile;
      if (prev != null && await prev.exists()) await prev.delete();
      await logFile?.writeAsString('');
      _file = await logFile!.open(mode: FileMode.append);
      _size = 0;
      _line(BbLevel.info, 'BOX', 'journal effacé par l\'utilisateur');
    } catch (_) {}
  }

  // ---------------------------------------------------------------------
  //  Internes
  // ---------------------------------------------------------------------

  void _line(BbLevel level, String tag, String message) {
    // Expurgée à l'écriture (sauf repli « brut ») : le journal local ne
    // garde ni adresse de flux ni identifiant. Voir black_box_line.dart.
    final String text = formatBlackBoxLine(
      DateTime.now(),
      level,
      tag,
      message,
      redact: !RepairFlags.blackBoxRaw,
    );
    if (kDebugMode) debugPrint('[BlackBox] $text');
    if (!_ready || _file == null) return;
    try {
      // SYNCHRONE : la ligne est dans le noyau avant de rendre la main,
      // elle survit à une mort du processus. Le fsync (coupure de
      // courant) est immédiat pour un avertissement ou une erreur, et
      // regroupé (≤ 1 s) pour l'information : avant, chaque ligne [SON]
      // du zap bloquait le fil UI le temps d'un fsync.
      _file!.writeStringSync(text);
      if (blackBoxFlushNow(level, fsyncAll: RepairFlags.blackBoxFsyncAll)) {
        _flushNow();
      } else {
        _scheduleFlush();
      }
      _size += text.length;
      if (_size > _kMaxBytes) {
        _flushTimer?.cancel();
        _flushTimer = null;
        _file!.closeSync();
        _file = null;
        _rotateNow();
        _file = logFile!.openSync(mode: FileMode.append);
        _size = 0;
      }
    } catch (_) {}
  }

  /// fsync tout de suite (ligne importante, mise en arrière-plan).
  void _flushNow() {
    _flushTimer?.cancel();
    _flushTimer = null;
    try {
      _file?.flushSync();
    } catch (_) {}
  }

  /// fsync regroupé : un seul pour toutes les lignes de la seconde.
  void _scheduleFlush() {
    if (_flushTimer != null) return;
    _flushTimer = Timer(_kDeferredFlush, () {
      _flushTimer = null;
      try {
        _file?.flushSync();
      } catch (_) {}
    });
  }

  void _writeSession({required bool clean}) {
    try {
      _sessionFile?.writeAsStringSync(
        jsonEncode(<String, Object>{
          'clean': clean,
          'at': DateTime.now().millisecondsSinceEpoch,
          if (_appVersion != '?') 'version': _appVersion,
          'pid': pid,
        }),
        flush: true,
      );
    } catch (_) {}
  }

  Future<void> _rotateIfNeeded() async {
    final File f = logFile!;
    if (await f.exists() && await f.length() > _kMaxBytes) _rotateNow();
  }

  void _rotateNow() {
    try {
      final File cur = logFile!;
      final File prev = _prevFile!;
      if (prev.existsSync()) prev.deleteSync();
      if (cur.existsSync()) cur.renameSync(prev.path);
    } catch (_) {}
  }
}
