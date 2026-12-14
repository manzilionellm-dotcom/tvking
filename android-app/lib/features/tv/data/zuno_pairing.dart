import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/app/app_platform.dart';
import '../../../core/update/build_flags.dart';
import '../../device/data/device_identity.dart';
import '../../device/data/device_secret.dart';
import '../../playlists/data/remote_source_repository.dart';
import '../../subscription/data/subscription_backend.dart'
    show kSubscriptionBaseUrl;
import '../core/tv_activity.dart';
import 'zuno_studio.dart';

enum ZunoAccess { inherit, free, paid, trial, paused, expired }

/// Le parcours téléphone 124 conserve pendant un jour la confirmation
/// du serveur Google Play. Une suspension explicite garde la priorité.
ZunoAccess resolveZunoAccess(ZunoAccess status,
    {required bool playPhone, required int now, required int verifiedAt}) {
  final age = now - verifiedAt;
  if (status == ZunoAccess.expired &&
      playPhone &&
      verifiedAt > 0 &&
      age >= 0 &&
      age < const Duration(days: 1).inMilliseconds) {
    return ZunoAccess.inherit;
  }
  return status;
}

/// Une réponse incomplète ne peut ni ouvrir ni fermer les droits d’une box.
class ZunoReply {
  const ZunoReply._(this.access, this.until, this.pin, this.lifetime,
      this.consumed, this.source);
  final ZunoAccess access;
  final DateTime? until;
  final String? pin;
  final int lifetime;
  final bool consumed;
  final ({String url, String label, int revision})? source;

  static ZunoReply parse(Object? body, String mac) {
    if (body is! Map<String, dynamic> ||
        body['ok'] != true ||
        body['mac'] != mac) {
      throw const FormatException();
    }
    final access =
        ZunoAccess.values.where((v) => v.name == body['access']).firstOrNull;
    final pin = body['code'];
    final seconds = body['expires_in'] ?? 0;
    final end = body['expires_at'];
    if (access == null ||
        seconds is! int ||
        (pin != null &&
            (pin is! String ||
                !RegExp(r'^\d{6}$').hasMatch(pin) ||
                seconds < 1 ||
                seconds > 600)) ||
        (end != null && (end is! int || end <= 0 || end > 7289654400000))) {
      throw const FormatException();
    }
    final data = body['source'];
    ({String url, String label, int revision})? source;
    if (data is Map &&
        access != ZunoAccess.paused &&
        access != ZunoAccess.expired) {
      final url = data['url'],
          revision = data['revision'],
          label = data['label'] ?? '';
      final uri =
          url is String && url.length <= 2048 ? Uri.tryParse(url) : null;
      if (uri != null &&
          ['https', 'http'].contains(uri.scheme) &&
          uri.host.isNotEmpty &&
          label is String &&
          label.length <= 120 &&
          revision is int &&
          revision > 0) {
        source = (url: url as String, label: label, revision: revision);
      }
    }
    return ZunoReply._(
        access,
        end == null ? null : DateTime.fromMillisecondsSinceEpoch(end as int),
        pin as String?,
        seconds,
        body['pending'] == false,
        source);
  }
}

/// Le secret n’est transmis qu’au point d’entrée HTTPS d’Atlas. Il ne
/// transite jamais par un lien, un code affiché ou le stockage du lecteur.
Future<ZunoReply> fetchZunoReply(String mac,
    {required bool issue, int? ack, http.Client? transport}) async {
  final origin = Uri.parse(kSubscriptionBaseUrl);
  if (!origin.isScheme('https') ||
      origin.userInfo.isNotEmpty ||
      origin.host.isEmpty ||
      origin.hasQuery ||
      origin.hasFragment ||
      origin.path.length > 1 ||
      (issue && ack != null)) {
    throw const FormatException();
  }
  final request = http.Request('POST', origin.resolve('/api/zuno125/state'))
    ..followRedirects = false
    ..headers.addAll(await DeviceSecret.instance.headers(jsonBody: true))
    ..body = jsonEncode(
        {'mac': mac, 'issueCode': issue, if (ack != null) 'ackRevision': ack});
  final client = transport ?? http.Client();
  Future<ZunoReply> read() async {
    final res = await client.send(request);
    if (res.statusCode != 200 || (res.contentLength ?? 0) > 16384) {
      throw const FormatException();
    }
    final bytes = <int>[];
    await for (final part in res.stream) {
      if (bytes.length + part.length > 16384) throw const FormatException();
      bytes.addAll(part);
    }
    return ZunoReply.parse(jsonDecode(utf8.decode(bytes)), mac);
  }

  try {
    return await read().timeout(const Duration(seconds: 6));
  } finally {
    if (transport == null) client.close();
  }
}

/// Le canal est un simple réveil. Seule la relecture HTTPS authentifiée
/// peut modifier une licence ou transmettre une liste.
bool isZunoWake(Object? message, String mac) {
  if (message is! String || message.length > 512) return false;
  try {
    final event = jsonDecode(message);
    return event is Map &&
        event['v'] == 1 &&
        (event['type'] == 'hello' || event['type'] == 'license') &&
        (!event.containsKey('mac') || event['mac'] == mac);
  } catch (_) {
    return false;
  }
}

class ZunoPairing extends ChangeNotifier {
  ZunoPairing._();
  static final instance = ZunoPairing._();
  static const _lock = 'zuno.atlas.lock.v1';
  final access = ValueNotifier(ZunoAccess.inherit);
  String mac = '';
  String _pin = '';
  DateTime? until;
  final _valid = Stopwatch();
  int _validFor = 0;
  bool offline = false,
      consumed = false,
      importing = false,
      importFailed = false;
  bool _active = false, _inFlight = false, _needsPin = false;
  int _observers = 0, _failures = 0;
  int? _ack;
  bool _queued = false;
  WebSocket? _socket;
  int _epoch = 0;
  bool _connecting = false;
  DateTime _nextConnect = DateTime(0);

  Future<void> _listen() async {
    if (!_active ||
        _connecting ||
        _socket != null ||
        DateTime.now().isBefore(_nextConnect)) return;
    final origin = Uri.parse(kSubscriptionBaseUrl);
    if (!origin.isScheme('https') ||
        origin.userInfo.isNotEmpty ||
        origin.host.isEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        origin.path.length > 1) return;
    final endpoint = origin.replace(scheme: 'wss', path: '/api/zuno125/ws');
    final epoch = _epoch;
    _connecting = true;
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    try {
      final headers = await DeviceSecret.instance.headers();
      headers['X-Zuno-Mac'] = mac;
      final socket = await WebSocket.connect(endpoint.toString(),
              headers: headers, customClient: client)
          .timeout(const Duration(seconds: 8));
      if (epoch != _epoch || !_active) {
        unawaited(socket.close());
        return;
      }
      _socket = socket;
      socket.pingInterval = const Duration(seconds: 28);
      await for (final message in socket) {
        if (epoch != _epoch || !_active) break;
        // « hello » ferme la fenêtre entre le premier état et la connexion.
        if (isZunoWake(message, mac)) refresh();
      }
    } catch (_) {
      // La vérification périodique HTTPS reste disponible sans WebSocket.
    } finally {
      client.close(force: true);
      if (epoch == _epoch) {
        _socket = null;
        _connecting = false;
        _nextConnect = DateTime.now().add(const Duration(seconds: 25));
        if (_active) refresh();
      }
    }
  }

  Timer? _timer;
  Timer? _expiry;
  DateTime _nextImport = DateTime(0);
  bool get blocked =>
      access.value == ZunoAccess.paused || access.value == ZunoAccess.expired;
  bool get granted => const {ZunoAccess.trial, ZunoAccess.free, ZunoAccess.paid}
      .contains(access.value);
  int get seconds => (_validFor - _valid.elapsed.inSeconds).clamp(0, 600);
  String get code => seconds > 0 ? _pin : '';

  void resume() {
    if (!zunoAtlasEnabled || _active) return;
    _active = true;
    unawaited(ZunoStudio.refresh());
    refresh(issue: code.isEmpty && !consumed);
  }

  void pause() {
    _active = false;
    _epoch++;
    _connecting = false;
    unawaited(_socket?.close());
    _socket = null;
    _timer?.cancel();
  }

  void watch(bool visible) {
    _observers = (_observers + (visible ? 1 : -1)).clamp(0, 100);
    if (visible) refresh(issue: code.isEmpty && !consumed);
  }

  void refresh({bool issue = false}) {
    if (!_active) return;
    _timer?.cancel();
    _needsPin |= issue;
    if (_inFlight) {
      _queued = true;
    } else {
      unawaited(_poll());
    }
  }

  Future<void> _poll() async {
    _queued = false;
    _inFlight = true;
    final issue = _needsPin && code.isEmpty;
    _needsPin = false;
    try {
      final prefs = await SharedPreferences.getInstance();
      ZunoAccess resolve(ZunoAccess access) => resolveZunoAccess(access,
          playPhone: kIsPlayBuild && AppPlatform.usesZunoHandsetLayout,
          now: DateTime.now().millisecondsSinceEpoch,
          verifiedAt: prefs.getInt('zuno.handset.play.lastVerified') ?? 0);
      if (mac.isEmpty) {
        mac = await DeviceIdentity.instance.mac;
        final lock = prefs.getString(_lock);
        if (lock == 'expired') access.value = resolve(ZunoAccess.expired);
        if (lock == 'paused') access.value = ZunoAccess.paused;
        notifyListeners();
      }
      final reply =
          await fetchZunoReply(mac, issue: issue, ack: issue ? null : _ack);
      if (!issue && !_queued) _ack = null;
      unawaited(_listen());
      offline = false;
      _failures = 0;
      until = reply.until;
      access.value = resolve(reply.access);
      final restricted = reply.access == ZunoAccess.paused ||
          reply.access == ZunoAccess.expired;
      if (restricted && prefs.getString(_lock) != reply.access.name) {
        await prefs.setString(_lock, reply.access.name);
      } else if (!restricted && prefs.containsKey(_lock)) {
        await prefs.remove(_lock);
      }
      if (reply.pin != null) {
        consumed = false;
        _pin = reply.pin!;
        _valid
          ..reset()
          ..start();
        _validFor = reply.lifetime;
        _expiry?.cancel();
        _expiry = Timer(Duration(seconds: _validFor), () {
          _pin = '';
          notifyListeners();
          if (_observers > 0 && _active) refresh(issue: true);
        });
      } else if (reply.consumed || reply.access == ZunoAccess.paused) {
        consumed = !issue &&
            (consumed || code.isNotEmpty) &&
            reply.access != ZunoAccess.paused;
        _expiry?.cancel();
        _pin = '';
      }
      notifyListeners();
      final source = reply.source;
      if (source != null &&
          !importing &&
          !TvActivity.isBusy &&
          DateTime.now().isAfter(_nextImport) &&
          _active) {
        unawaited(_apply(source));
      }
    } catch (_) {
      offline = true;
      _failures = (_failures + 1).clamp(1, 5);
      notifyListeners();
    } finally {
      _inFlight = false;
      if (_active) {
        final delay = _queued || _needsPin
            ? Duration.zero
            : offline
                ? Duration(seconds: 1 << _failures)
                : _socket != null && !blocked
                    ? const Duration(seconds: 45)
                    : _observers > 0 && code.isNotEmpty
                        ? const Duration(milliseconds: 900)
                        : _observers > 0 || blocked
                            ? const Duration(seconds: 4)
                            : const Duration(seconds: 30);
        _timer = Timer(
            delay,
            () => refresh(
                issue: code.isEmpty &&
                    !consumed &&
                    _observers > 0 &&
                    access.value != ZunoAccess.paused));
      }
    }
  }

  Future<void> _apply(({String url, String label, int revision}) source) async {
    importing = true;
    importFailed = false;
    notifyListeners();
    try {
      final ok = await RemoteSourceRepository.applyZunoActivation(
          url: source.url, label: source.label, revision: source.revision);
      if (!ok) throw const FormatException();
      _ack = source.revision;
      refresh();
    } catch (_) {
      importFailed = true;
      _nextImport = DateTime.now().add(const Duration(minutes: 2));
    } finally {
      importing = false;
      notifyListeners();
    }
  }

  void retry() {
    _nextImport = DateTime(0);
    refresh(issue: code.isEmpty);
  }
}
