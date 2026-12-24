import 'dart:async';
import 'dart:math';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../blackbox/black_box_upload_flag.dart';

/// Mesures jointes aux requêtes existantes. Aucune sonde extérieure. Les
/// secondes concernent l'application au premier plan, pas le temps vidéo.
class AtlasPresence with WidgetsBindingObserver {
  AtlasPresence({int Function()? clock}) : _clock = clock ?? _monotonic;

  static final instance = AtlasPresence();
  static const _channel = MethodChannel('com.manzilionellm.tvking/device');
  static const _storageKey = 'atlas.foreground.v1';
  static const _links = {'wifi', 'ethernet', 'mobile', 'vpn', 'other'};
  static final _watch = Stopwatch()..start();
  static int _monotonic() => _watch.elapsedMilliseconds;

  final int Function() _clock;
  SharedPreferences? _prefs;
  String? _epoch;
  int _totalMs = 0;
  int? _startedAt, _savedMs;
  bool _resumed = false;
  ({int at, int ms, Object? vpn, Object? link})? _last;

  /// En cas de disque illisible, n'envoyer aucune donnée de diagnostic.
  bool get enabled {
    final prefs = _prefs;
    if (prefs == null || !blackBoxUploadFlag.value) return false;
    final value = prefs.get(blackBoxUploadFlag.key);
    return value == null || value == true;
  }

  /// À lancer uniquement depuis l'activité, jamais depuis une alarme DVR.
  Future<void> start() async {
    try {
      await blackBoxUploadFlag.load();
      final prefs = await SharedPreferences.getInstance();
      if (_prefs != null) return;
      _prefs = prefs;
      WidgetsBinding.instance.addObserver(this);
      blackBoxUploadFlag.changes.addListener(_sync);
      _resumed = WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
      _sync();
    } catch (_) {
      dispose();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _resumed = state == AppLifecycleState.resumed;
    _sync();
  }

  void _sync() {
    if (enabled && _resumed) {
      _startedAt ??= _clock();
      return;
    }
    final start = _startedAt;
    _startedAt = null;
    _last = null;
    if (start != null) {
      _totalMs += max(0, _clock() - start);
      unawaited(_checkpoint());
    }
  }

  int get _elapsedMs {
    final start = _startedAt;
    return _totalMs + (start == null ? 0 : max(0, _clock() - start));
  }

  // Un seul enregistrement pour ne jamais associer un ancien cumul à une
  // nouvelle installation. On conserve les fractions de seconde à la pause.
  Future<void> _checkpoint() async {
    final prefs = _prefs;
    if (prefs == null) return;
    try {
      if (_epoch == null) {
        final saved = prefs.getString(_storageKey) ?? '';
        final parts = RegExp(r'^([0-9a-f]{32}):([0-9]{1,13})$').firstMatch(saved);
        if (parts == null) {
          final random = Random.secure();
          _epoch = List.generate(16, (_) =>
              random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
        } else {
          _epoch = parts[1]!;
          _totalMs += int.parse(parts[2]!);
        }
      }
      final elapsed = _elapsedMs;
      if (_savedMs == elapsed ||
          (_startedAt != null && _savedMs != null && elapsed - _savedMs! < 15000)) {
        return;
      }
      _savedMs = elapsed;
      if (!await prefs.setString(_storageKey, '$_epoch:$elapsed')) _savedMs = null;
    } catch (_) {
      _savedMs = null;
    }
  }

  /// Durée HTTP Atlas, y compris le traitement serveur. Ne mesure ni le
  /// débit du flux, ni le ping ICMP. Ne pas réutiliser après changement
  /// de transport, de VPN, passage en arrière-plan ou après deux minutes.
  void recordRoundTrip(Map<String, Object?> fields, int ms) {
    if (!enabled || _startedAt == null || ms < 1 || ms > 10000 ||
        fields['networkType'] == null) {
      _last = null;
      return;
    }
    _last = (at: _clock(), ms: ms, vpn: fields['vpnActive'], link: fields['networkType']);
  }

  Future<Map<String, Object>> snapshot({int? atlasRttMs}) async {
    // La préférence peut avoir été écrite après la notification du bouton.
    _sync();
    if (!enabled || _startedAt == null) return const {};
    unawaited(_checkpoint());
    Map<Object?, Object?>? network;
    try {
      network = await _channel.invokeMapMethod<Object?, Object?>('getAtlasNetwork')
          .timeout(const Duration(milliseconds: 150));
    } catch (_) {
      // Plugin absent ou trop lent. Le cumul peut rester exploitable.
    }
    if (!enabled || _startedAt == null) return const {};
    final vpn = network?['vpnActive'];
    final link = network?['networkType'];
    final previous = _last;
    if (previous != null && (previous.vpn != vpn || previous.link != link ||
        _clock() - previous.at > 120000)) {
      _last = null;
    }
    final ms = atlasRttMs ?? _last?.ms;
    return {
      if (vpn is bool) 'vpnActive': vpn,
      if (link is String && _links.contains(link)) 'networkType': link,
      if (ms != null && ms >= 1 && ms <= 10000) 'atlasRttMs': ms,
      if (_epoch != null && _savedMs != null) ...{
        'usageSeconds': _elapsedMs ~/ 1000,
        'usageEpoch': _epoch!,
      },
    };
  }

  void dispose() {
    if (_prefs == null) return;
    WidgetsBinding.instance.removeObserver(this);
    blackBoxUploadFlag.changes.removeListener(_sync);
    _resumed = false;
    _sync();
    _prefs = null;
    _savedMs = null;
    _epoch = null;
    _totalMs = 0;
  }
}
