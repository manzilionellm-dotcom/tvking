import 'dart:convert';
import 'dart:io';

/// Réglage propre aux téléchargements du lecteur. Il n'installe ni VPN,
/// ni proxy global : chaque ouverture reçoit une copie de sa route.
class PlaybackNetworkConfig {
  const PlaybackNetworkConfig.disabled()
      : enabled = false,
        host = '',
        port = 8080,
        username = '',
        password = '',
        sourceHosts = const <String>[];

  PlaybackNetworkConfig._({
    required this.enabled,
    required this.host,
    required this.port,
    required this.username,
    required this.password,
    required this.sourceHosts,
  });

  /// Les mêmes validations s'appliquent à la saisie et au fichier relu.
  /// Les exceptions ne contiennent jamais le texte saisi ou un secret.
  factory PlaybackNetworkConfig({
    bool enabled = false,
    String host = '',
    int port = 8080,
    String username = '',
    String password = '',
    List<String> sourceHosts = const <String>[],
  }) {
    final normalizedHost = host.trim().isEmpty ? '' : normalizeHost(host);
    if (enabled && normalizedHost.isEmpty) {
      throw const FormatException('network_host');
    }
    if (port < 1 || port > 65535) {
      throw const FormatException('network_port');
    }
    if (username.length > 512 ||
        password.length > 4096 ||
        username.contains(RegExp(r'[:\r\n\x00]')) ||
        password.contains(RegExp(r'[\r\n\x00]')) ||
        (username.isEmpty && password.isNotEmpty)) {
      throw const FormatException('network_credentials');
    }
    if (sourceHosts.length > 128) {
      throw const FormatException('network_sources');
    }
    final normalizedSources = sourceHosts.map(normalizeHost).toSet().toList();
    return PlaybackNetworkConfig._(
      enabled: enabled,
      host: normalizedHost,
      port: port,
      username: username,
      password: password,
      sourceHosts: List<String>.unmodifiable(normalizedSources),
    );
  }

  final bool enabled;
  final String host;
  final int port;
  final String username;
  final String password;

  /// Hôtes EXACTS des URL initiales. Vide = toutes les sources distantes.
  /// Le lecteur conserve ensuite cette route pour les CDN et redirections
  /// du média, sans refaire ce filtre sur chaque segment HLS.
  final List<String> sourceHosts;

  PlaybackNetworkConfig copyWith({bool? enabled}) => PlaybackNetworkConfig(
        enabled: enabled ?? this.enabled,
        host: host,
        port: port,
        username: username,
        password: password,
        sourceHosts: sourceHosts,
      );

  /// Un hôte seul, jamais une URL, une consigne PAC ou un couple hôte:port.
  /// On accepte les IP littérales et les domaines ASCII (IDN en punycode).
  static String normalizeHost(String value) {
    var host = value.trim().toLowerCase();
    if (host.startsWith('[') && host.endsWith(']')) {
      host = host.substring(1, host.length - 1);
    }
    if (host.endsWith('.') && !host.contains(':')) {
      host = host.substring(0, host.length - 1);
    }
    if (host.isEmpty ||
        host.length > 253 ||
        host.contains(RegExp(r'[\s/@?#\\;%\[\]]'))) {
      throw const FormatException('network_host');
    }
    if (!host.contains(':') && RegExp(r'^[0-9.]+$').hasMatch(host)) {
      final octets = host.split('.');
      if (octets.length != 4 ||
          octets.any(
            (part) =>
                !RegExp(r'^(0|[1-9][0-9]{0,2})$').hasMatch(part) ||
                (int.tryParse(part) ?? 256) > 255,
          )) {
        throw const FormatException('network_host');
      }
    }
    final ip = InternetAddress.tryParse(host);
    if (ip != null) {
      if (ip.type == InternetAddressType.IPv6) {
        final bytes = ip.rawAddress;
        return List<String>.generate(
          8,
          (index) => ((bytes[index * 2] << 8) | bytes[index * 2 + 1])
              .toRadixString(16),
        ).join(':');
      }
      return ip.address.toLowerCase();
    }
    if (host.contains(':') || RegExp(r'^[0-9.]+$').hasMatch(host)) {
      throw const FormatException('network_host');
    }
    final label = RegExp(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$');
    if (host.split('.').any((part) => !label.hasMatch(part))) {
      throw const FormatException('network_host');
    }
    return host;
  }

  static List<String> parseSourceHosts(String value) => value
      .split(RegExp(r'[,\s]+'))
      .where((part) => part.isNotEmpty)
      .map(normalizeHost)
      .toSet()
      .toList();

  /// Le relais REC de l'application écoute seulement sur la boucle locale.
  /// Il ne faut jamais expédier sa connexion au serveur proxy. Les adresses
  /// LAN privées restent admissibles : elles peuvent désigner un serveur
  /// personnel accessible par le relais choisi.
  static bool isRemoteHttpUrl(String value) {
    final uri = Uri.tryParse(value);
    if (uri == null ||
        (uri.scheme != 'http' && uri.scheme != 'https') ||
        uri.host.isEmpty) {
      return false;
    }
    return !isLocalHost(uri.host);
  }

  static bool isLocalHost(String value) {
    var host = value.toLowerCase();
    if (host.startsWith('[') && host.endsWith(']')) {
      host = host.substring(1, host.length - 1);
    }
    if (host.endsWith('.')) host = host.substring(0, host.length - 1);
    if (host == 'localhost' || host.endsWith('.localhost')) return true;
    // Les formes abrégées IPv4 ne sont pas acceptées comme configuration,
    // mais certains serveurs/clients les reconnaissent dans une URL.
    if (RegExp(r'^127(?:\.\d+){1,3}$').hasMatch(host) ||
        host == '127' ||
        host == '0') {
      return true;
    }
    final numeric = host.startsWith('0x')
        ? int.tryParse(host.substring(2), radix: 16)
        : (RegExp(r'^\d+$').hasMatch(host) ? int.tryParse(host) : null);
    if (numeric != null && numeric >= 0 && numeric <= 0xffffffff) {
      if (numeric == 0 || numeric >> 24 == 127) return true;
    }
    final ip = InternetAddress.tryParse(host);
    if (ip == null) return false;
    if (ip.isLoopback) return true;
    final bytes = ip.rawAddress;
    if (bytes.every((byte) => byte == 0)) return true;
    if (bytes.length == 16) {
      final leadingZero = bytes.take(10).every((byte) => byte == 0);
      final mapped = bytes[10] == 255 && bytes[11] == 255;
      final compatible = bytes[10] == 0 && bytes[11] == 0;
      if (leadingZero && (mapped || compatible)) {
        return bytes[12] == 127 || bytes.skip(12).every((byte) => byte == 0);
      }
    }
    return false;
  }

  Map<String, Object?>? proxyForUrl(String url) {
    if (!enabled || !isRemoteHttpUrl(url)) return null;
    String initialHost;
    try {
      initialHost = normalizeHost(Uri.parse(url).host);
    } on FormatException {
      return <String, Object?>{'invalid': true};
    }
    if (sourceHosts.isNotEmpty && !sourceHosts.contains(initialHost)) {
      return null;
    }
    return <String, Object?>{
      'host': host,
      'port': port,
      'username': username,
      'password': password,
    };
  }

  String toJson() => jsonEncode(<String, Object?>{
        'version': 1,
        'enabled': enabled,
        'host': host,
        'port': port,
        'username': username,
        'password': password,
        'sourceHosts': sourceHosts,
      });

  factory PlaybackNetworkConfig.fromJson(String source) {
    if (utf8.encode(source).length > 65536) {
      throw const FormatException('network_settings');
    }
    Object? decoded;
    try {
      decoded = jsonDecode(source);
    } on FormatException {
      // jsonDecode peut inclure un morceau du JSON dans son exception.
      throw const FormatException('network_settings');
    }
    if (decoded is! Map<String, dynamic> ||
        decoded['version'] != 1 ||
        decoded['enabled'] is! bool ||
        decoded['host'] is! String ||
        decoded['port'] is! int ||
        decoded['username'] is! String ||
        decoded['password'] is! String ||
        decoded['sourceHosts'] is! List ||
        (decoded['sourceHosts'] as List).any((host) => host is! String)) {
      throw const FormatException('network_settings');
    }
    return PlaybackNetworkConfig(
      enabled: decoded['enabled'] as bool,
      host: decoded['host'] as String,
      port: decoded['port'] as int,
      username: decoded['username'] as String,
      password: decoded['password'] as String,
      sourceHosts: (decoded['sourceHosts'] as List).cast<String>(),
    );
  }

  @override
  String toString() => 'PlaybackNetworkConfig(enabled: $enabled)';
}
