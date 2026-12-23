import 'dart:async';
import 'dart:io';
import 'package:flutter/services.dart';

/// Le lecteur adaptatif ZUNO distribué sur Play et en APK embarque le
/// service Android. Les autres variantes gardent leur réglage explicite.
const kNovaDvrLab = bool.fromEnvironment('ZUNO_DVR',
    defaultValue: bool.fromEnvironment('PLAY_BUILD') &&
        String.fromEnvironment('ZUNO_EDITION') == 'auto');

/// Seules les échéances sortent de Dart. Pas d'adresse de flux, de nom
/// de programme ou de compte dans les extras d'alarme ou la notification.
class NovaDvrRuntime {
  static const _channel = MethodChannel('zuno/dvr');
  static bool get supported => kNovaDvrLab && Platform.isAndroid;
  String phase = 'recording';
  // Horaires uniquement. Une ancienne version du pont peut continuer
  // à utiliser nextMs sans connaître ces bornes supplémentaires.
  List<List<int>>? windows;
  static Future<void>? _request;

  bool get requiresForeground => supported;

  Future<bool> notificationsVisible() async {
    if (!supported) return true;
    try {
      return await _channel.invokeMethod<bool>('visibility')
          .timeout(const Duration(seconds: 2)) == true;
    } catch (_) {
      return false;
    }
  }

  /// Le REC manuel lié à l'écran ne démarre pas de service.
  Future<void> storagePermission() async {
    if (!supported) return;
    try {
      await _channel.invokeMethod<dynamic>('storage')
          .timeout(const Duration(seconds: 45));
    } catch (_) {
      // Un refus de la galerie n'interdit pas la copie privée.
    }
  }

  /// Une seule demande depuis un geste de l'utilisateur, jamais à l'alarme.
  /// Le refus de publier n'empêche pas la capture privée du programme.
  Future<void> permissions() {
    if (!supported) return Future<void>.value();
    return _request ??= _askPermissions().whenComplete(() => _request = null);
  }

  static Future<void> _askPermissions() async {
    try {
      await _channel
          .invokeMapMethod<String, dynamic>('permissions')
          .timeout(const Duration(seconds: 45));
    } catch (_) {
      // La publication rapportera son propre résultat, même après un refus.
    }
  }

  static Future<bool> attached() async {
    if (!supported) return true;
    try {
      return await _channel
              .invokeMethod<bool>('attached')
              .timeout(const Duration(seconds: 1)) ==
          true;
    } catch (_) {
      return false;
    }
  }

  static Future<bool> settings() async {
    if (!supported) return false;
    try {
      return await _channel.invokeMethod<bool>('settings') == true;
    } catch (_) {
      return false;
    }
  }

  void listen(Future<void> Function() tick, Future<void> Function() stop) {
    if (!supported) return;
    _channel.setMethodCallHandler((call) async {
      switch (call.method) {
        case 'tick':
          await tick();
          return true;
        case 'stopAll':
          await stop();
          return true;
        default:
          throw MissingPluginException();
      }
    });
  }

  Future<({bool exact, bool foreground})> sync(
      int? nextMs, int? untilMs) async {
    if (supported) {
      try {
        final reply = await _channel.invokeMapMethod<String, dynamic>(
          'sync',
          {
            'nextMs': nextMs,
            'untilMs': untilMs,
            'phase': phase,
            if (windows != null) 'windows': windows,
          },
        ).timeout(const Duration(seconds: 3));
        return (
          exact: reply?['exact'] == true,
          foreground: reply?['foreground'] == true
        );
      } catch (_) {
        // Les minuteries Dart restent utilisables au premier plan.
      }
    }
    return (exact: false, foreground: false);
  }
}
