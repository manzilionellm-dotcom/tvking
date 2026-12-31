import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../domain/playback_network_config.dart';

export '../domain/playback_network_config.dart';

/// Préférence isolée du lecteur. Le natif chiffre le JSON avec Android
/// Keystore dans noBackupFilesDir ; aucune copie dans SharedPreferences,
/// dans le panel, dans les journaux ou dans les sauvegardes Android.
class PlaybackNetworkSettings extends ChangeNotifier {
  PlaybackNetworkSettings._();

  static final PlaybackNetworkSettings instance = PlaybackNetworkSettings._();
  static const MethodChannel _channel = MethodChannel('zuno/playback_network');

  @visibleForTesting
  PlaybackNetworkSettings.forTesting();

  PlaybackNetworkConfig _config = const PlaybackNetworkConfig.disabled();
  bool _loaded = false;
  bool _loadError = false;
  Future<void>? _loading;
  Future<void> _mutations = Future<void>.value();
  int _revision = 0;

  static bool get isSupported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  PlaybackNetworkConfig get config => _config;
  bool get loadError => _loadError;
  int get revision => _revision;

  Future<void> load() {
    if (_loaded) return Future<void>.value();
    return _loading ??= _read();
  }

  Future<void> _read() async {
    try {
      if (isSupported) {
        final json = await _channel.invokeMethod<String>('readSettings');
        _config = json == null
            ? const PlaybackNetworkConfig.disabled()
            : PlaybackNetworkConfig.fromJson(json);
      }
      _loadError = false;
    } catch (_) {
      // Un fichier existant illisible n'est pas un choix de connexion directe.
      // Le démarrage continue, mais la prochaine lecture distante demandera
      // une erreur de configuration jusqu'à sa correction/réinitialisation.
      _loadError = true;
    } finally {
      _loaded = true;
      notifyListeners();
    }
  }

  /// Les écritures sont ordonnées. La nouvelle route ne devient visible
  /// qu'après confirmation de l'écriture chiffrée : un échec garde la route
  /// précédente et l'écran peut afficher un message sans exposer le secret.
  Future<void> save(PlaybackNetworkConfig config) => _enqueue(() async {
        if (!isSupported) {
          throw PlatformException(code: 'network_unavailable');
        }
        await load();
        await _channel.invokeMethod<void>('writeSettings', <String, Object?>{
          'json': config.toJson(),
        });
        _config = config;
        _loadError = false;
        _loaded = true;
        _revision++;
        notifyListeners();
      });

  Future<void> reset() => _enqueue(() async {
        if (!isSupported) return;
        await load();
        await _channel.invokeMethod<void>('clearSettings');
        _config = const PlaybackNetworkConfig.disabled();
        _loadError = false;
        _loaded = true;
        _revision++;
        notifyListeners();
      });

  Future<void> _enqueue(Future<void> Function() operation) {
    final result = _mutations.then((_) => operation());
    // Conserver une chaîne utilisable même après une écriture refusée.
    _mutations = result.then<void>(
      (_) {},
      onError: (Object _, StackTrace __) {},
    );
    return result;
  }

  Map<String, Object?>? proxyForUrl(String url) {
    if (!isSupported || !PlaybackNetworkConfig.isRemoteHttpUrl(url)) {
      return null;
    }
    if (_loadError) return <String, Object?>{'invalid': true};
    return _config.proxyForUrl(url);
  }
}
