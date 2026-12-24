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
import '../../device/data/installation_store.dart';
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

typedef ZunoSource = ({String url, String label, int revision});

/// Une réponse incomplète ne peut ni ouvrir ni fermer les droits d’une box.
class ZunoReply {
  const ZunoReply._(
      this.access,
      this.until,
      this.pin,
      this.lifetime,
      this.consumed,
      this.source,
      this.v2,
      this.registered,
      this.paired,
      this.sourceRevision,
      this.acknowledged,
      this.rotationRequired,
      this.paidMode,
      this.adsEnabled,
      this.dvrEnabled,
      this.serverTime);
  final ZunoAccess access;
  final DateTime? until;
  final String? pin;
  final int lifetime;
  final bool consumed;
  final ZunoSource? source;
  final bool v2, registered, paired, acknowledged, rotationRequired;
  final int sourceRevision;
  final bool paidMode, adsEnabled, dvrEnabled;
  final int? serverTime;

  static ZunoReply parse(Object? body, String mac) {
    if (body is! Map<String, dynamic> ||
        body['ok'] != true ||
        body['mac'] != mac) {
      throw const FormatException();
    }
    final v2 = body['protocol'] == 2;
    if ((body['protocol'] != null && !v2) ||
        body['pending'] is! bool ||
        (v2 &&
            (body['registered'] is! bool ||
                body['paired'] is! bool ||
                body['source_revision'] is! int ||
                (body['source_revision'] as int) < 0 ||
                body['acknowledged'] is! bool))) {
      throw const FormatException();
    }
    final access =
        ZunoAccess.values.where((v) => v.name == body['access']).firstOrNull;
    final pin = body['code'];
    final seconds = body['expires_in'] ?? 0;
    final end = body['expires_at'];
    final serverTime = body['server_time'];
    // Un ancien Worker peut omettre les champs. Un champ présent mais
    // mal typé ne doit jamais lever une suspension ni repousser la date.
    if (['paid_mode', 'ads_enabled', 'dvr_enabled']
            .any((key) => body.containsKey(key) && body[key] is! bool) ||
        (serverTime != null &&
            (serverTime is! int ||
                serverTime <= 0 ||
                serverTime > 7289654400000)) ||
        (body['paid_mode'] == true &&
            ((access == ZunoAccess.trial || access == ZunoAccess.paid) &&
                    end == null ||
                access == ZunoAccess.free ||
                access == ZunoAccess.inherit))) {
      throw const FormatException();
    }
    if (access == null ||
        seconds is! int ||
        (pin != null &&
            (pin is! String ||
                !RegExp(r'^\d{6,7}$').hasMatch(pin) ||
                body['pending'] != true ||
                (v2 && body['registered'] != true) ||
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
    if (v2 &&
        source != null &&
        (body['paired'] != true ||
            body['source_revision'] != source.revision)) {
      throw const FormatException();
    }
    return ZunoReply._(
        access,
        end == null ? null : DateTime.fromMillisecondsSinceEpoch(end as int),
        pin as String?,
        seconds,
        v2 ? body['code_consumed'] == true : body['pending'] == false,
        source,
        v2,
        v2
            ? body['registered'] == true
            : pin != null || source != null || body['pending'] == true,
        v2
            ? body['paired'] == true
            : source != null || access == ZunoAccess.paid,
        v2 ? body['source_revision'] as int : source?.revision ?? 0,
        v2 && body['acknowledged'] == true,
        v2 && body['rotation_required'] == true,
        body['paid_mode'] == true,
        body['ads_enabled'] != false,
        body['dvr_enabled'] != false,
        serverTime as int?);
  }
}

/// Un conflit n’est pas une panne réseau : ni réessai immédiat ni
/// réinitialisation de la MAC, ce qui ferait perdre la licence.
class ZunoRefusal implements Exception {
  const ZunoRefusal(this.status, this.reason, [this.retryAfter = 0]);
  final int status, retryAfter;
  final String reason;
}

/// Chaque tentative possède sa propre connexion. Un dépassement de délai
/// ferme aussi le flux du corps ; une réponse tardive ne modifie aucun état.
Future<Map<String, dynamic>> _postZuno(
  Map<String, Object> body,
  String secret, {
  http.Client? transport,
  http.Client Function()? clients,
}) async {
  final origin = Uri.parse(kSubscriptionBaseUrl);
  if (!origin.isScheme('https') ||
      origin.userInfo.isNotEmpty ||
      origin.host.isEmpty ||
      origin.hasQuery ||
      origin.hasFragment ||
      origin.path.length > 1) {
    throw const FormatException();
  }
  for (var attempt = 0;; attempt++) {
    final client = transport ?? clients?.call() ?? http.Client();
    Future<Map<String, dynamic>> read() async {
      final request = http.Request('POST', origin.resolve('/api/zuno125/state'))
        ..followRedirects = false
        ..headers.addAll({
          'Accept': 'application/json',
          'Content-Type': 'application/json',
          'X-Zuno-Code-Digits': '7',
          kDeviceSecretHeader: secret,
        })
        ..body = jsonEncode(body);
      final res = await client.send(request);
      final status = res.statusCode;
      if ([408, 500, 502, 503, 504].contains(status)) {
        throw http.ClientException('Service indisponible');
      }
      if ((res.contentLength ?? 0) > 16384) throw const FormatException();
      final bytes = <int>[];
      await for (final part in res.stream) {
        if (bytes.length + part.length > 16384) throw const FormatException();
        bytes.addAll(part);
      }
      if (status != 200) {
        String reason = '';
        int delay = int.tryParse(res.headers['retry-after'] ?? '') ?? 0;
        try {
          final data = jsonDecode(utf8.decode(bytes));
          if (data is Map && data['error'] is String) {
            reason = data['error'] as String;
          }
          if (data is Map && data['retry_after'] is int) {
            delay = data['retry_after'] as int;
          }
        } on FormatException {
          // Un proxy peut remplacer le corps d’une erreur par du HTML.
        }
        throw ZunoRefusal(status, reason, delay.clamp(0, 3600));
      }
      final data = jsonDecode(utf8.decode(bytes));
      if (data is! Map<String, dynamic> || data['ok'] != true) {
        throw const FormatException();
      }
      return data;
    }

    try {
      return await read().timeout(const Duration(seconds: 4));
    } catch (e) {
      if (attempt >= 2 ||
          !(e is TimeoutException ||
              e is IOException ||
              e is http.ClientException)) {
        rethrow;
      }
    } finally {
      if (transport == null) client.close();
    }
    await Future<void>.delayed(Duration(milliseconds: 180 << attempt));
  }
}

Future<ZunoReply> fetchZunoReply(String mac,
    {required bool issue,
    int? ack,
    int? contact,
    int? error,
    String? reason,
    bool refreshCode = false,
    http.Client? transport,
    http.Client Function()? clients,
    String? secret}) async {
  if ([if (issue) 1, ack, contact, error].whereType<int>().length > 1 ||
      refreshCode && !issue ||
      (error == null) != (reason == null)) {
    throw const FormatException();
  }
  final data = await _postZuno({
    'mac': mac,
    'issueCode': issue,
    if (refreshCode) 'refreshCode': true,
    if (ack != null) 'ackRevision': ack,
    if (contact != null) 'contactRevision': contact,
    if (error != null) 'errorRevision': error,
    if (reason != null) 'reason': reason,
  }, secret ?? await DeviceSecret.instance.getOrCreate(),
      transport: transport, clients: clients);
  return ZunoReply.parse(data, mac);
}

/// Le candidat est d’abord écrit et relu, puis confirmé avec sa propre
/// preuve. En cas d’arrêt brutal, la confirmation est rejouable sans
/// prolonger la grâce. Le secret historique des autres services reste intact.
class ZunoCredentials {
  ZunoCredentials(this.mac, {this.clients});
  final String mac;
  final http.Client Function()? clients;
  String? _current;
  Future<String> get active async {
    if (_current != null) return _current!;
    final saved = await InstallationStore.readAtlas();
    if (saved == null || saved['mac'] != mac) {
      return _current = await DeviceSecret.instance.getOrCreate();
    }
    final key = saved['key'];
    if (key is! String || !_keyPattern.hasMatch(key)) {
      throw const FormatException();
    }
    if (saved['pending'] != null) {
      await _confirm(saved['pending'] as String, key);
    }
    return _current = key;
  }

  static final _keyPattern = RegExp(r'^[a-f0-9]{64}$');
  static final _idPattern =
      RegExp(r'^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$');

  Future<void> rotate() async {
    final previous = await active;
    final candidate = await _postZuno({
      'mac': mac,
      'issueCode': false,
      'rotation': 'prepare',
    }, previous, clients: clients);
    final id = candidate['rotation_id'], key = candidate['device_key'];
    if (id is! String ||
        !_idPattern.hasMatch(id) ||
        key is! String ||
        !_keyPattern.hasMatch(key) ||
        key == previous) {
      throw const FormatException();
    }
    await InstallationStore.saveAtlas({'mac': mac, 'key': key, 'pending': id});
    _current = null;
    await _confirm(id, key);
    _current = key;
  }

  Future<void> _confirm(String id, String key) async {
    if (!_idPattern.hasMatch(id)) throw const FormatException();
    final receipt = await _postZuno({
      'mac': mac,
      'issueCode': false,
      'rotation': 'confirm',
      'rotation_id': id,
    }, key, clients: clients);
    if (receipt['rotation_id'] != id || receipt['grace_until'] is! int) {
      throw const FormatException();
    }
    await InstallationStore.saveAtlas({'mac': mac, 'key': key});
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
  ZunoPairing._()
      : _clients = null,
        _import = null;
  @visibleForTesting
  ZunoPairing.forTesting(
      {http.Client Function()? clients,
      Future<bool> Function(ZunoSource)? importer})
      : _clients = clients,
        _import = importer;
  final http.Client Function()? _clients;
  final Future<bool> Function(ZunoSource)? _import;
  ZunoCredentials? _keys;
  String _device = '';
  String _proof = '';
  bool identityConflict = false,
      unauthorized = false,
      registered = false,
      importPending = false,
      importComplete = false,
      canRequestCode = false;
  bool _fresh = false;
  int? _errorRevision, _contacted, _failed;
  String? _reason;
  int _backoff = 0;
  static final instance = ZunoPairing._();

  /// Réutiliser la preuve de cette installation, y compris après rotation.
  /// Ne pas lancer un second appairage, ni se rabattre sur la seule MAC.
  String? supportProofFor(String target) {
    if (!registered || unauthorized || identityConflict ||
        target.toUpperCase() != _device || _proof.isEmpty) return null;
    return _proof;
  }

  static const _lock = 'zuno.atlas.lock.v1';
  final access = ValueNotifier(ZunoAccess.inherit);

  // Un changement du seul droit DVR ou du renouvellement d'un essai ne
  // modifie pas nécessairement access. Prévenir aussi ces consommateurs.
  final licenseRevision = ValueNotifier<int>(0);
  bool _dvrEnabled = true, _paidMode = false, _adsEnabled = false;
  bool get dvrEnabled => _dvrEnabled;
  bool get paidMode => _paidMode;
  bool get adsEnabled =>
      _adsEnabled &&
      !_paidMode &&
      (access.value == ZunoAccess.inherit || access.value == ZunoAccess.free);
  Timer? _licenseTimer;
  int? _localEnd;
  int get trialDaysLeft {
    if (access.value != ZunoAccess.trial || _localEnd == null) return 0;
    final left = _localEnd! - DateTime.now().millisecondsSinceEpoch;
    return left <= 0 ? 0 : (left / Duration.millisecondsPerDay).ceil();
  }

  /// L'horloge d'Atlas fixe la durée à la réception. La date de fin locale
  /// sert à la réouverture, y compris au réveil autonome d'un enregistrement.
  /// Un réveil sans réseau ne crée donc jamais un nouvel essai de sept jours.
  void _setAccess(ZunoAccess state,
      {required DateTime? end,
      required int? localEnd,
      required bool paidMode,
      required bool adsEnabled,
      required bool dvrEnabled}) {
    _licenseTimer?.cancel();
    final timed = state == ZunoAccess.trial || state == ZunoAccess.paid;
    final remaining = localEnd == null
        ? null
        : localEnd - DateTime.now().millisecondsSinceEpoch;
    if (timed && remaining != null) {
      if (remaining <= 0) {
        state = ZunoAccess.expired;
      } else {
        // En vie, le Timer ne dépend pas d'un changement d'heure manuel.
        // Limiter la tranche pour les licences très longues, puis réévaluer.
        final delay = remaining.clamp(1, Duration.millisecondsPerDay * 14);
        _licenseTimer = Timer(Duration(milliseconds: delay), () {
          _setAccess(remaining == delay ? ZunoAccess.expired : state,
              end: end,
              localEnd: localEnd,
              paidMode: paidMode,
              adsEnabled: adsEnabled,
              dvrEnabled: dvrEnabled);
          if (blocked) {
            unawaited(_rememberExpiry());
            notifyListeners();
            refresh();
          }
        });
      }
    }
    final changed = access.value != state ||
        until != end ||
        _dvrEnabled != dvrEnabled ||
        _paidMode != paidMode ||
        _adsEnabled != adsEnabled;
    _dvrEnabled = dvrEnabled;
    _paidMode = paidMode;
    _adsEnabled = adsEnabled;
    _localEnd = localEnd;
    until = end;
    access.value = state;
    if (changed) licenseRevision.value++;
  }

  Future<void> _rememberExpiry() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (access.value == ZunoAccess.expired) {
        await prefs.setString(_lock, ZunoAccess.expired.name);
      }
    } catch (_) {
      // Le verrou en mémoire reste actif.
    }
  }

  ZunoAccess _resolve(SharedPreferences prefs, ZunoAccess raw) =>
      resolveZunoAccess(raw,
          playPhone: kIsPlayBuild &&
              !const bool.fromEnvironment('ZUNO_DIRECT_LAB') &&
              AppPlatform.usesZunoHandsetLayout,
          now: DateTime.now().millisecondsSinceEpoch,
          verifiedAt: prefs.getInt('zuno.handset.play.lastVerified') ?? 0);

  /// Lire uniquement les droits. Cette étape ne demande ni code ni playlist,
  /// et ne confirme jamais l'inscription de la MAC auprès du serveur.
  Future<void> loadCachedAccess() async {
    if (!zunoAtlasEnabled && _clients == null) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final device = (await DeviceIdentity.instance.mac).toUpperCase();
      if (_device.isNotEmpty) return;
      final lock = prefs.getString(_lock);
      final raw = prefs.getString('zuno.atlas.rights.$device');
      if (lock == 'expired') access.value = _resolve(prefs, ZunoAccess.expired);
      if (lock == 'paused') access.value = ZunoAccess.paused;
      if (raw == null) return;
      final data = jsonDecode(raw) as Map<String, dynamic>;
      final reply = ZunoReply.parse(data, device);
      final deadline = data['local_end'] as int?;
      final before = data['local_start'] as int?;
      final rollback = before != null &&
          DateTime.now().millisecondsSinceEpoch < before - 60000;
      final cached = lock == 'paused' || lock == 'expired'
          ? access.value
          : (rollback && deadline != null
              ? ZunoAccess.expired
              : _resolve(prefs, reply.access));
      _setAccess(cached,
          end: reply.until,
          localEnd: deadline,
          paidMode: reply.paidMode,
          adsEnabled: reply.adsEnabled,
          dvrEnabled: reply.dvrEnabled);
    } catch (_) {
      // Ne pas accorder une licence à partir d'une donnée illisible. Le
      // dernier verrou explicite continue de primer jusqu'à vérification.
      if (_device.isEmpty) access.value = ZunoAccess.expired;
    }
  }

  Future<void> _acceptAccess(SharedPreferences prefs, ZunoReply reply) async {
    final local = DateTime.now().millisecondsSinceEpoch;
    final end = reply.until?.millisecondsSinceEpoch;
    final deadline =
        end == null ? null : local + end - (reply.serverTime ?? local);
    final previous = licenseRevision.value;
    _setAccess(_resolve(prefs, reply.access),
        end: reply.until,
        localEnd: deadline,
        paidMode: reply.paidMode,
        adsEnabled: reply.adsEnabled,
        dvrEnabled: reply.dvrEnabled);
    final key = 'zuno.atlas.rights.$_device';
    // Un seul document sans URL, secret ni code. Ne pas écrire à chaque
    // interrogation lorsque la licence n'a pas changé.
    if (licenseRevision.value != previous || !prefs.containsKey(key)) {
      await prefs.setString(
          key,
          jsonEncode({
            'ok': true,
            'mac': _device,
            'pending': false,
            'access': reply.access.name,
            'paid_mode': _paidMode,
            'dvr_enabled': _dvrEnabled,
            'ads_enabled': _adsEnabled,
            'expires_at': end,
            'local_end': deadline,
            'local_start': local,
          }));
    }
    final lock = reply.access == ZunoAccess.paused
        ? 'paused'
        : (reply.access == ZunoAccess.expired ||
                access.value == ZunoAccess.expired
            ? 'expired'
            : null);
    if (lock != null && prefs.getString(_lock) != lock) {
      await prefs.setString(_lock, lock);
    } else if (lock == null && prefs.containsKey(_lock)) {
      await prefs.remove(_lock);
    }
  }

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
        !registered ||
        _clients != null ||
        _connecting ||
        _socket != null ||
        DateTime.now().isBefore(_nextConnect)) {
      return;
    }
    final origin = Uri.parse(kSubscriptionBaseUrl);
    if (!origin.isScheme('https') ||
        origin.userInfo.isNotEmpty ||
        origin.host.isEmpty ||
        origin.hasQuery ||
        origin.hasFragment ||
        origin.path.length > 1) {
      return;
    }
    final endpoint = origin.replace(scheme: 'wss', path: '/api/zuno125/ws');
    final epoch = _epoch;
    _connecting = true;
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    try {
      final headers = {
        kDeviceSecretHeader: _proof,
        'X-Zuno-Mac': _device,
        'X-Zuno-Code-Digits': '7',
      };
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
        if (isZunoWake(message, _device)) refresh();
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
  String get code => registered && !consumed && seconds > 0 ? _pin : '';

  void resume() {
    if (!zunoAtlasEnabled || _active) return;
    _active = true;
    TvActivity.addListener(_whenIdle);
    unawaited(ZunoStudio.refresh());
    refresh(issue: code.isEmpty && !consumed);
  }

  void pause() {
    _active = false;
    TvActivity.removeListener(_whenIdle);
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
    _needsPin |= issue && !consumed;
    if (_inFlight) {
      _queued = true;
    } else {
      unawaited(_poll());
    }
  }

  void _whenIdle() {
    if (!TvActivity.isBusy && importPending && !importing) refresh();
  }

  /// Une lecture avant toute émission évite le défaut de la v1 : un
  /// issueCode:true aveugle après redémarrage peut recréer un code alors
  /// qu’une liste est déjà en route. Les reçus sont isolés par MAC.
  String get _pairKey => 'zuno.atlas.paired.$_device';
  String get _pinExpiry => 'zuno.atlas.pinExpiry.$_device';
  String get _ackKey => 'zuno.atlas.pendingAck.$_device';
  String get _importKey => 'zuno.atlas.imported.$_device';

  void _forgetPin() {
    _expiry?.cancel();
    _pin = '';
    _validFor = 0;
    _valid.stop();
  }

  void _rememberPin(ZunoReply reply) {
    // Une réouverture de la carte ne prolonge jamais les dix minutes.
    _pin = reply.pin!;
    _validFor = reply.lifetime;
    _valid
      ..reset()
      ..start();
    _expiry?.cancel();
    _expiry = Timer(Duration(seconds: _validFor), () {
      _forgetPin();
      notifyListeners();
      if (_active && _observers > 0 && !consumed) refresh(issue: true);
    });
  }

  Future<ZunoReply> _read(
          {bool issue = false,
          bool fresh = false,
          int? ack,
          int? contact,
          int? error,
          String? reason}) =>
      fetchZunoReply(_device,
          issue: issue,
          refreshCode: fresh,
          ack: ack,
          contact: contact,
          error: error,
          reason: reason,
          secret: _proof,
          clients: _clients);

  @visibleForTesting
  Future<void> pollForTesting({bool issue = false}) async {
    assert(_clients != null);
    _active = true;
    _needsPin = issue;
    try {
      await _poll();
    } finally {
      _active = false;
      _timer?.cancel();
      if (_pin.isEmpty) _expiry?.cancel();
    }
  }

  Future<void> _poll() async {
    _queued = false;
    _inFlight = true;
    final requestPin = _needsPin, fresh = _fresh;
    _fresh = _needsPin = false;
    _backoff = 0;
    try {
      final prefs = await SharedPreferences.getInstance();
      if (_device.isEmpty) {
        _device = (await DeviceIdentity.instance.mac).toUpperCase();
        final lock = prefs.getString(_lock);
        if (lock == 'expired') {
          access.value = _resolve(prefs, ZunoAccess.expired);
        }
        if (lock == 'paused') access.value = ZunoAccess.paused;
        _ack = prefs.getInt(_ackKey);
        consumed = prefs.getBool(_pairKey) ?? false;
        if (_clients == null) _keys = ZunoCredentials(_device);
      }
      _proof = await (_keys?.active ?? DeviceSecret.instance.getOrCreate());
      final ack = _ack;
      final failure = _errorRevision;
      final now = DateTime.now().millisecondsSinceEpoch;
      final previousPin = (prefs.getInt(_pinExpiry) ?? 0) > now + 1000;
      // Une panne entre la réception du code et l’installation de la liste
      // n’efface ni la révision à accuser ni le motif d’un import refusé.
      ZunoReply reply;
      try {
        reply = await _read(
            ack: ack,
            error: ack == null ? failure : null,
            reason: ack == null ? _reason : null);
      } on ZunoRefusal catch (refusal) {
        if (refusal.status != 409 ||
            !{'stale_revision', 'suspended'}.contains(refusal.reason)) {
          rethrow;
        }
        // Une nouvelle liste ou suspension peut avoir remplacé celle
        // en cours d’import : ne jamais accuser la nouvelle à sa place.
        reply = await _read();
        if (refusal.reason == 'stale_revision' && ack != null && _ack == ack) {
          await prefs.remove(_ackKey);
          _ack = null;
        }
      }
      if (failure != null && ack == null && _errorRevision == failure) {
        _errorRevision = null;
        _reason = null;
      }

      bool alreadyPaired(ZunoReply r) {
        if (r.v2) return r.consumed || r.sourceRevision > 0;
        // « pending:false » en v1 signifie aussi code expiré ou MAC inconnue.
        return r.source != null ||
            consumed ||
            (r.consumed && (r.paired || previousPin || ack != null));
      }

      final explicit = fresh &&
          reply.consumed &&
          reply.sourceRevision == 0 &&
          (reply.v2
              ? reply.paired
              : consumed && !prefs.containsKey(_importKey));
      if (_active &&
          (explicit || (requestPin && !alreadyPaired(reply))) &&
          code.isEmpty &&
          ack == null &&
          failure == null &&
          !importing &&
          reply.access != ZunoAccess.paused) {
        reply = await _read(issue: true, fresh: explicit && reply.v2);
      }
      // La réception de la liste et sa sauvegarde sont deux évènements
      // distincts. Relire l’état du contact évite d’importer une révision
      // déjà remplacée par l’administrateur.
      final revision = reply.source?.revision;
      if (reply.v2 && revision != null && _contacted != revision) {
        final contact = await _read(contact: revision);
        if (!contact.v2 ||
            !contact.paired ||
            !contact.registered ||
            contact.sourceRevision != revision ||
            contact.acknowledged ||
            contact.access != reply.access) {
          reply = contact;
        } else {
          // L’accusé de contact ne renvoie pas les identifiants de la
          // source. Conserver celle reçue dans la réponse précédente.
          _contacted = revision;
        }
      }
      offline = false;
      identityConflict = unauthorized = false;
      _failures = 0;
      await _acceptAccess(prefs, reply);
      final restricted = blocked || reply.access == ZunoAccess.expired;

      consumed =
          alreadyPaired(reply) && reply.pin == null || reply.sourceRevision > 0;
      registered = reply.v2
          ? reply.registered
          : reply.registered || registered || consumed;
      mac = registered && (reply.paired || (!reply.v2 && consumed))
          ? _device
          : '';
      canRequestCode = registered &&
          (reply.v2 ? reply.paired : !prefs.containsKey(_importKey)) &&
          !importing &&
          ack == null &&
          consumed &&
          reply.sourceRevision == 0 &&
          reply.access != ZunoAccess.paused;
      if (explicit && reply.pin != null && prefs.containsKey(_pairKey)) {
        await prefs.remove(_pairKey);
      }
      if (consumed && prefs.getBool(_pairKey) != true) {
        await prefs.setBool(_pairKey, true);
      }
      if (registered &&
          !consumed &&
          reply.pin != null &&
          reply.access != ZunoAccess.paused) {
        _rememberPin(reply);
        await prefs.setInt(_pinExpiry,
            DateTime.now().millisecondsSinceEpoch + reply.lifetime * 1000);
      } else if (!registered || consumed || reply.access == ZunoAccess.paused) {
        _forgetPin();
        if (prefs.containsKey(_pinExpiry)) await prefs.remove(_pinExpiry);
      }

      if (ack != null && _ack == ack) {
        final accepted = !restricted &&
            (reply.v2
                ? reply.sourceRevision == ack && reply.acknowledged
                : reply.source == null);
        final superseded =
            reply.sourceRevision > 0 && reply.sourceRevision != ack;
        if (accepted || superseded) {
          if (accepted) await prefs.setInt(_importKey, ack);
          await prefs.remove(_ackKey);
          _ack = null;
        }
      }
      final source = reply.source;
      importComplete = !restricted &&
          registered &&
          source == null &&
          (reply.v2
              ? reply.acknowledged && reply.sourceRevision > 0
              : _ack == null && prefs.containsKey(_importKey));
      importPending = !importComplete &&
          (source != null ||
              _ack != null ||
              (reply.v2 && reply.sourceRevision > 0 && !reply.acknowledged));
      if (_failed != null &&
          (importComplete || (source != null && _failed != source.revision))) {
        _nextImport = DateTime(0);
        importFailed = false;
        _failed = null;
      }
      notifyListeners();
      if (registered && _active) unawaited(_listen());
      if (source != null &&
          !restricted &&
          registered &&
          !importing &&
          _ack == null &&
          !TvActivity.isBusy &&
          DateTime.now().isAfter(_nextImport) &&
          _active &&
          (!reply.v2 || _contacted == source.revision)) {
        final task = _apply(source, reply.v2, prefs);
        if (_clients == null) {
          unawaited(task);
        } else {
          await task;
        }
      }
      // Ne pas retarder la réception d’une liste pour une rotation.
      if (_keys != null &&
          _active &&
          reply.paired &&
          reply.rotationRequired &&
          reply.access != ZunoAccess.paused &&
          !importPending &&
          !importing) {
        await _keys!.rotate();
        _proof = await _keys!.active;
        unawaited(_socket?.close());
      }
    } catch (e) {
      if (e is ZunoRefusal) {
        identityConflict =
            e.status == 409 && e.reason == 'device_identity_conflict';
        unauthorized = e.status == 401 || e.status == 403;
        if (identityConflict || unauthorized) {
          registered = canRequestCode = importComplete = false;
          _forgetPin();
          mac = '';
          unawaited(_socket?.close());
        }
        if (e.status == 429) _backoff = e.retryAfter > 0 ? e.retryAfter : 60;
      }
      offline = !identityConflict && !unauthorized;
      _failures = (_failures + 1).clamp(1, 5);
      notifyListeners();
    } finally {
      _inFlight = false;
      if (_active && _clients == null) {
        // Le filet court reste actif pendant tout le défi, même si le
        // WebSocket a silencieusement perdu le signal de l’administrateur.
        final delay = _backoff > 0
            ? Duration(seconds: _backoff)
            : _queued || _needsPin
                ? Duration.zero
                : identityConflict || unauthorized
                    ? const Duration(seconds: 30)
                    : offline
                        ? Duration(seconds: 1 << _failures)
                        : code.isNotEmpty
                            ? Duration(
                                milliseconds: _socket != null ? 3000 : 1200)
                            : importPending || _observers > 0 || blocked
                                ? const Duration(seconds: 4)
                                : Duration(seconds: _socket != null ? 45 : 30);
        _timer = Timer(
            delay,
            () => refresh(
                issue: code.isEmpty &&
                    !consumed &&
                    (_observers > 0 || !registered) &&
                    access.value != ZunoAccess.paused));
      }
    }
  }

  Future<void> _apply(
      ZunoSource source, bool v2, SharedPreferences prefs) async {
    importing = true;
    importFailed = false;
    notifyListeners();
    var reason = 'import_failed';
    try {
      final ok = await (_import?.call(source) ??
          RemoteSourceRepository.applyZunoActivation(
              url: source.url, label: source.label, revision: source.revision));
      if (!ok) throw const FormatException();
      // _PanelRevision déduplique aussi le cas où le processus s’arrête
      // juste entre la sauvegarde de la liste et celle de ce reçu.
      reason = 'storage_error';
      if (!await prefs.setInt(_ackKey, source.revision)) {
        throw StateError('Reçu non sauvegardé.');
      }
      _ack = source.revision;
      _failed = null;
    } catch (e) {
      if (e is TimeoutException) reason = 'timeout';
      if (e is SocketException || e is http.ClientException) {
        reason = 'network_error';
      }
      importFailed = true;
      _failed = source.revision;
      _nextImport = DateTime.now().add(const Duration(seconds: 30));
      if (v2) {
        _errorRevision = source.revision;
        _reason = reason;
      }
    } finally {
      importing = false;
      notifyListeners();
      if (_clients == null) refresh();
    }
  }

  /// Cette action est réservée au cas où la licence a été achetée
  /// séparément. Un simple rafraîchissement ne peut pas émettre ce code.
  void requestCode() {
    if (!canRequestCode || !_active) return;
    _fresh = true;
    refresh();
  }

  @override
  void dispose() {
    pause();
    _licenseTimer?.cancel();
    _expiry?.cancel();
    licenseRevision.dispose();
    access.dispose();
    super.dispose();
  }

  void retry() {
    _nextImport = DateTime(0);
    refresh(issue: code.isEmpty && !consumed);
  }
}
