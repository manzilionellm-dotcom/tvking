import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart' show AppLifecycleListener;
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/blackbox/black_box_redaction.dart';
import '../../../core/curation/title_curator.dart';
import '../../channels/domain/channel.dart';
import '../../epg/domain/epg_program.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../profiles/data/profile_repository.dart';
import '../../security/data/parental_controls.dart';
import '../../subscription/data/subscription_state.dart';
import 'nova_dvr_capture.dart';
import 'nova_dvr_limits.dart';
import 'nova_dvr_runtime.dart';
import 'recording_repository.dart';
import '../../playlists/domain/playlist.dart';

enum DvrResult { saved, disabled, conflict, unavailable, past, notificationsOff }

enum DvrStatus { scheduled, starting, recording, failed, missed }

bool _safeText(String value) =>
    value.trim().isNotEmpty &&
    redactBlackBox(value) == value &&
    !RegExp(r'://|[\r\n\x00]').hasMatch(value);

@immutable
class DvrPlan {
  const DvrPlan({
    required this.id,
    required this.channelId,
    required this.channelName,
    this.playlistId,
    required this.title,
    required this.startMs,
    required this.endMs,
    this.profileId = '',
    this.status = DvrStatus.scheduled,
  });
  final String id, channelId, channelName, title, profileId;
  final int startMs, endMs;
  final int? playlistId;
  final DvrStatus status;

  bool get pending =>
      status == DvrStatus.scheduled ||
      status == DvrStatus.starting ||
      status == DvrStatus.recording;

  DvrPlan withStatus(DvrStatus value) => DvrPlan(
        id: id,
        channelId: channelId,
        channelName: channelName,
        title: title,
        playlistId: playlistId,
        startMs: startMs,
        endMs: endMs,
        profileId: profileId,
        status: value,
      );

  // L'URL et les identifiants de connexion restent dans la source d'origine.
  Map<String, Object?> toJson() => {
        'id': id,
        'channelId': channelId,
        'channelName': channelName,
        'playlistId': playlistId,
        'title': title,
        'profileId': profileId,
        'start': startMs,
        'end': endMs,
        'status': status.name,
      };

  static DvrPlan? read(Object? data) {
    try {
      final j = data as Map<String, dynamic>;
      final plan = DvrPlan(
        id: j['id'] as String,
        channelId: j['channelId'] as String,
        channelName: j['channelName'] as String,
        title: j['title'] as String,
        playlistId: j['playlistId'] as int?,
        profileId: j['profileId'] as String,
        startMs: j['start'] as int,
        endMs: j['end'] as int,
        status: DvrStatus.values.byName(j['status'] as String),
      );
      if (plan.startMs <= 0 ||
          plan.endMs <= plan.startMs ||
          plan.endMs > 8640000000000000 ||
          ![
            plan.id,
            plan.channelId,
            plan.channelName,
            plan.title,
            plan.profileId,
          ].every(_safeText)) {
        return null;
      }
      return plan;
    } catch (_) {
      return null;
    }
  }
}

/// Les flux sont réservés par créneau et compte. Le direct et une capture
/// de la même chaîne peuvent partager un seul flux via le relais local.
class NovaDvr extends ChangeNotifier {
  NovaDvr._(
    this._now,
    this._channels,
    this._allowed,
    this._profile,
    this._factory,
  );

  static final instance = NovaDvr._(
    DateTime.now,
    () => PlaylistRepository.instance.currentChannels,
    (channel) =>
        SubscriptionState.instance.canUsePlayer &&
        !(ChannelClassifier.classifyGenre(channel.name, channel.category) ==
                ChannelGenre.adult &&
            (ProfileRepository.instance.activeIsKids ||
                ParentalControls.instance.kidsMode.value)),
    () => ProfileRepository.instance.active.id,
    NovaDvrCapture.new,
  );

  @visibleForTesting
  factory NovaDvr.testing({
    required DateTime Function() now,
    required List<Channel> Function() channels,
    required NovaDvrCapture Function() factory,
    bool Function(Channel)? allowed,
    String Function()? profile,
    NovaDvrRuntime? runtime,
    RecordingRepository? recordings,
    List<Playlist> Function()? sources,
  }) =>
      NovaDvr._(
        now,
        channels,
        allowed ?? (_) => true,
        profile ?? () => '1',
        factory,
      )
        .._runtime = runtime
        .._recordings = recordings
        .._sources = sources;

  final DateTime Function() _now;
  final List<Channel> Function() _channels;
  final bool Function(Channel) _allowed;
  final String Function() _profile;
  final NovaDvrCapture Function() _factory;
  static const _queueKey = 'zuno_dvr.plans.v1';
  static const _accessKey = 'zuno_dvr.enabled.v1';
  final _items = <DvrPlan>[];
  int _lastPlanStamp = 0;
  bool _enabled = true, _loaded = false, _closed = false;
  bool? _received;
  Future<void>? _tail;
  Timer? _timer;
  final _running = <String, NovaDvrCapture>{};
  final _limits = NovaDvrLimits();
  List<Playlist> Function()? _sources;
  StreamSubscription<List<Playlist>>? _catalog;
  NovaDvrRuntime? _runtime;
  RecordingRepository? _recordings;
  RecordingRepository get _videos =>
      _recordings ?? RecordingRepository.instance;
  bool _exact = false, _foreground = false;
  int _revision = 0;
  Object? _viewer;
  Channel? _viewing;
  Future<bool> Function(Channel)? _share;
  Channel? _manualChannel;
  VoidCallback? _stopManual;
  bool get exact => _exact;
  bool get foreground => _foreground;
  bool get capturing => _running.isNotEmpty;
  int get limit => _limits.selected;
  DvrPlan? activeFor(Channel c) => plans
      .where((p) =>
          _running.containsKey(p.id) &&
          p.playlistId == c.playlistId &&
          p.channelId == c.id)
      .firstOrNull;

  // Le lecteur déclare sa chaîne sans persister son adresse. Il peut basculer
  // sur le relais local pour partager la connexion avec le fichier DVR.
  void watch(Object owner, Channel c, Future<bool> Function(Channel) share) {
    _viewer = owner;
    _viewing = c;
    _share = share;
  }

  void leave(Object owner) {
    if (identical(_viewer, owner)) {
      _viewer = null;
      _viewing = null;
      _share = null;
    }
  }

  bool canWatch(Channel channel) {
    if (_running.isEmpty || activeFor(channel) != null) return true;
    final sessions = _items.where((p) => _running.containsKey(p.id));
    return sessions.length < limit &&
        sessions
                .where((p) => _limits.same(p.playlistId, channel.playlistId))
                .length <
            _limits.cap(channel.playlistId);
  }

  Future<bool> setLimit(int value) => _serial(() async {
        await _load();
        if (!_loaded || value < 1 || value > NovaDvrLimits.maximum) {
          return false;
        }
        if (value < limit &&
            (_manual != null || _items.any((p) => p.pending))) {
          // Ne pas invalider des réservations existantes silencieusement.
          for (final p in _items.where((p) => p.pending)) {
            if (_items
                        .where((q) =>
                            q.pending &&
                            q.startMs <= p.startMs &&
                            q.endMs > p.startMs)
                        .length +
                    (_manual != null && (_until == null || _until! > p.startMs)
                        ? 1
                        : 0) >
                value) {
              return false;
            }
          }
        }
        try {
          final prefs = await SharedPreferences.getInstance();
          if (!await prefs.setInt(NovaDvrLimits.preference, value)) {
            return false;
          }
          _limits.selected = value;
          _notify();
          return true;
        } catch (_) {
          return false;
        }
      });

  Future<void> stopAll() => _serial(() async {
        _stopManual?.call();
        for (final id in _running.keys.toList()) {
          final ok = await _stop(id);
          final i = _items.indexWhere((p) => p.id == id);
          if (i < 0) continue;
          if (ok) {
            _items.removeAt(i);
          } else {
            _items[i] = _items[i].withStatus(DvrStatus.failed);
          }
        }
        await _save();
        _arm();
        _notify();
      });

  Object? _manual;
  int? _until;

  bool get enabled => _enabled;
  List<DvrPlan> get plans =>
      List.unmodifiable(_items.where((p) => p.profileId == _profile()));

  DvrPlan? find(Channel channel, EpgProgram program) => plans
      .where(
        (p) =>
            p.channelId == channel.id &&
            p.playlistId == channel.playlistId &&
            p.startMs == program.startTime,
      )
      .firstOrNull;

  // Les écritures et les changements d'état sont sérialisés. L'ouverture
  // réseau reste annulable sans tenir la file pendant les délais HTTP.
  Future<T> _serial<T>(Future<T> Function() work) {
    final result = (_tail ?? Future<void>.value()).then((_) => work());
    final pending = result.then<void>((_) {}, onError: (Object _) {});
    _tail = pending;
    unawaited(pending.then((_) {
      if (identical(_tail, pending)) _tail = null;
    }));
    return result;
  }

  AppLifecycleListener? _lifecycle;

  /// Une seule écoute pour toute la durée de vie de l'application TV.
  void bindToTv() {
    if (_closed || _lifecycle != null) return;
    if (NovaDvrRuntime.supported) {
      _runtime = NovaDvrRuntime();
      _runtime!.listen(tick, stopAll);
    }
    _sources = () => PlaylistRepository.instance.currentPlaylists;
    _catalog = PlaylistRepository.instance.playlistsStream.listen((_) {
      unawaited(_serial(() async {
        if (_closed || !_loaded) return;
        await _limits.load(await SharedPreferences.getInstance(), _sources!());
        await _tick();
      }));
    });
    _lifecycle = AppLifecycleListener(onResume: () {
      unawaited(tick());
      unawaited(_videos.resumeExports());
    });
    SubscriptionState.instance.addListener(_checkActivePlans);
    ProfileRepository.instance.addListener(_checkActivePlans);
    ParentalControls.instance.kidsMode.addListener(_checkActivePlans);
    unawaited(tick());
  }

  void _checkActivePlans() {
    if (!_closed && _items.isNotEmpty) {
      unawaited(tick());
      _notify();
    }
  }

  Future<void> initialize() => _serial(_load);

  Future<void> _load() async {
    if (_loaded || _closed) return;
    final SharedPreferences prefs;
    try {
      prefs = await SharedPreferences.getInstance();
      _enabled = _received ?? prefs.getBool(_accessKey) ?? true;
      if (_sources == null && identical(this, instance)) {
        _sources = () => PlaylistRepository.instance.currentPlaylists;
      }
      await _limits.load(prefs, _sources?.call() ?? const []);
    } catch (_) {
      // Ne pas écraser un planning qu'on n'a pas pu lire. Le prochain
      // appel pourra réessayer après restauration du stockage.
      return;
    }
    final ids = <String>{};
    try {
      for (final data
          in jsonDecode(prefs.getString(_queueKey) ?? '[]') as List) {
        final plan = DvrPlan.read(data);
        if (plan == null || !ids.add(plan.id)) continue;
        // La base de vidéos a déjà récupéré un éventuel fichier interrompu.
        _items.add(
          plan.status == DvrStatus.recording ||
                  plan.status == DvrStatus.starting
              ? plan.withStatus(DvrStatus.failed)
              : plan,
        );
      }
    } catch (_) {
      // Un planning local illisible ne bloque ni le lecteur ni l'activation.
    }
    _loaded = true;
    await _tick();
    _notify();
  }

  Future<void> setEnabled(bool value) => _serial(() async {
        if (_closed || (_received == value && _enabled == value)) return;
        _enabled = value;
        _received = value;
        _notify();
        if (_loaded) await _tick();
        try {
          final prefs = await SharedPreferences.getInstance();
          if (!await prefs.setBool(_accessKey, value)) _received = null;
        } catch (_) {
          _received = null;
        }
      });

  void _notify() {
    if (!_closed) notifyListeners();
  }

  Future<bool> _save() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      return await prefs.setString(_queueKey, jsonEncode(_items));
    } catch (_) {
      return false;
    }
  }

  // L'occupation ne change qu'aux bornes. Deux créneaux contigus ne se
  // chevauchent pas, même si le programme proposé recouvre les deux.
  bool _conflict(Channel c, int start, int? end, {bool manual = false}) {
    final overlaps = _items
        .where((p) =>
            p.pending && start < p.endMs && (end == null || p.startMs < end))
        .toList();
    if (overlaps
        .any((p) => p.playlistId == c.playlistId && p.channelId == c.id)) {
      return true;
    }
    final other = manual ? null : _manualChannel;
    for (final at in {
      start,
      for (final p in overlaps)
        if (p.startMs > start) p.startMs
    }) {
      final active = overlaps.where((p) => p.startMs <= at && at < p.endMs);
      final live = other != null && (_until == null || _until! > at);
      if (live && other.playlistId == c.playlistId && other.id == c.id) {
        return true;
      }
      if (active.length + (live ? 1 : 0) >= limit) return true;
      final same =
          active.where((p) => _limits.same(p.playlistId, c.playlistId)).length;
      if (same +
              (live && _limits.same(other.playlistId, c.playlistId) ? 1 : 0) >=
          _limits.cap(c.playlistId)) {
        return true;
      }
    }
    return false;
  }

  // Ne pas tenir le verrou du planning pendant un dialogue Android.
  Future<DvrResult> _fromUser(Future<DvrResult> Function() work, {bool manual = false}) {
    final runtime = _runtime;
    // Au démarrage, le catalogue peut être disponible avant le pont Android.
    // Le manuel reste lié au lecteur et ne lance aucun service.
    if (!manual && _androidRuntimeMissing) {
      return Future.value(DvrResult.unavailable);
    }
    if (!kNovaDvrLab || runtime == null || _closed || !_enabled) {
      return _serial(work);
    }
    if (manual) return runtime.storagePermission().then((_) => _serial(work));
    return runtime.permissions().then((_) async {
      if (!await runtime.notificationsVisible()) return DvrResult.notificationsOff;
      return _serial(work);
    });
  }

  Future<DvrResult> schedule(Channel channel, EpgProgram program,
          {int extraMinutes = 0}) =>
      _savePlan(channel, program, extraMinutes, false);

  Future<DvrResult> startNow(Channel channel, String title, DateTime until) =>
      _savePlan(
          channel,
          EpgProgram(
              channelId: channel.id,
              title: title,
              startTime: _now().millisecondsSinceEpoch,
              stopTime: until.millisecondsSinceEpoch),
          0,
          true);

  // Plusieurs chaînes peuvent démarrer à la même heure et l'horloge peut
  // renvoyer deux fois la même valeur. Conserver le format des anciens ID.
  // Les réservations sont sérialisées et le planning est déjà chargé ici.
  String _nextPlanId(int startMs) {
    final stamp = _now().microsecondsSinceEpoch;
    _lastPlanStamp = stamp > _lastPlanStamp ? stamp : _lastPlanStamp + 1;
    final ids = _items.map((plan) => plan.id).toSet();
    while (ids.contains('$startMs-$_lastPlanStamp')) {
      _lastPlanStamp++;
    }
    return '$startMs-$_lastPlanStamp';
  }

  Future<DvrResult> _savePlan(Channel channel, EpgProgram program,
          int extraMinutes, bool immediate) =>
      _fromUser(() async {
        await _load();
        if (!_loaded) return DvrResult.unavailable;
        if (!_enabled) return DvrResult.disabled;
        final now = _now().millisecondsSinceEpoch;
        if (immediate ? program.stopTime <= now : program.startTime <= now) {
          return DvrResult.past;
        }
        final uri = Uri.tryParse(channel.streamUrl.trim());
        if (_closed ||
            !_allowed(channel) ||
            !channel.isLive ||
            uri == null ||
            !{'http', 'https'}.contains(uri.scheme) ||
            uri.host.isEmpty ||
            ![
              channel.id,
              channel.name,
              TitleCurator.curate(channel.name),
              program.title,
              _profile(),
            ].every(_safeText) ||
            program.channelId != channel.id ||
            program.stopTime <= program.startTime ||
            !{0, 5, 10}.contains(extraMinutes)) {
          return DvrResult.unavailable;
        }
        final end =
            program.stopTime + Duration(minutes: extraMinutes).inMilliseconds;
        if (end > 8640000000000000) return DvrResult.unavailable;
        if (_conflict(channel, program.startTime, end)) {
          return DvrResult.conflict;
        }
        final plan = DvrPlan(
          id: _nextPlanId(program.startTime),
          channelId: channel.id,
          channelName: TitleCurator.curate(channel.name),
          playlistId: channel.playlistId,
          title: program.title,
          profileId: _profile(),
          startMs: program.startTime,
          endMs: end,
        );
        _items.add(plan);
        _items.sort((a, b) => a.startMs.compareTo(b.startMs));
        if (!await _save()) {
          _items.remove(plan);
          return DvrResult.unavailable;
        }
        if (immediate) {
          await _tick();
          if (!_running.containsKey(plan.id)) return DvrResult.unavailable;
        } else {
          _arm();
        }
        _notify();
        return DvrResult.saved;
      });

  Future<DvrResult> reserveManual(
    Object owner,
    Channel channel,
    DateTime? until, {
    VoidCallback? onStop,
  }) =>
      _fromUser(() async {
        await _load();
        if (!_loaded) return DvrResult.unavailable;
        if (!_enabled) return DvrResult.disabled;
        final now = _now().millisecondsSinceEpoch;
        final end = until?.millisecondsSinceEpoch;
        if (_closed || !_allowed(channel) || (end != null && end <= now)) {
          return DvrResult.unavailable;
        }
        if ((_manual != null && !identical(_manual, owner)) ||
            _conflict(channel, now, end, manual: true)) {
          return DvrResult.conflict;
        }
        _manual = owner;
        _manualChannel = channel;
        _stopManual = onStop;
        _until = end;
        return DvrResult.saved;
      }, manual: true);

  void releaseManual(Object owner) {
    if (!identical(owner, _manual)) return;
    _manual = null;
    _manualChannel = null;
    _stopManual = null;
    _until = null;
    if (!_closed) unawaited(tick());
  }

  Future<bool> cancel(String id) => _serial(() async {
        await _load();
        final index = _items.indexWhere(
          (p) => p.id == id && p.profileId == _profile(),
        );
        if (index < 0) return false;
        final plan = _items.removeAt(index);
        if (!await _save()) {
          _items.insert(index, plan);
          return false;
        }
        if (_running.containsKey(id)) await _stop(id);
        _arm();
        _notify();
        return true;
      });

  Future<void> tick() => _serial(() => _loaded ? _tick() : _load());

  Channel? _resolve(DvrPlan plan) {
    if (_profile() != plan.profileId) return null;
    final matches = _channels()
        .where(
          (c) =>
              c.id == plan.channelId &&
              c.playlistId == plan.playlistId &&
              c.isLive &&
              _safeText(c.name) &&
              TitleCurator.curate(c.name) == plan.channelName,
        )
        .take(2)
        .toList();
    return matches.length == 1 && _allowed(matches.single)
        ? matches.single
        : null;
  }

  Future<void> _tick() async {
    if (_closed) return;
    var changed = false;
    // Fermer d'abord les anciennes captures, indépendamment de l'ordre des dates.
    for (final plan in [
      ..._items.where((p) => _running.containsKey(p.id)),
      ..._items.where((p) => !_running.containsKey(p.id))
    ]) {
      if (!plan.pending) continue;
      final now = _now().millisecondsSinceEpoch;
      final index = _items.indexOf(plan);
      if (_running.containsKey(plan.id)) {
        if (_enabled && now < plan.endMs && _resolve(plan) != null) continue;
        final ok = await _stop(plan.id);
        if (ok) {
          _items.removeAt(index);
        } else {
          _items[index] = plan.withStatus(DvrStatus.failed);
        }
      } else if (now >= plan.endMs) {
        _items[index] = plan.withStatus(DvrStatus.missed);
      } else if (now < plan.startMs) {
        continue;
      } else {
        // À la jonction de deux créneaux, laisser au lecteur le temps
        // d'exécuter son propre minuteur et de détacher son fichier.
        if (_manual != null && _until != null && _until! <= now) continue;
        final c = _enabled ? _resolve(plan) : null;
        if (c == null || !canWatch(c)) {
          _items[index] = plan.withStatus(DvrStatus.failed);
        } else {
          _items[index] = plan.withStatus(DvrStatus.starting);
          if (await _save() && !_closed) {
            final capture = _running[plan.id] = _factory();
            // Attendre la confirmation native avant toute connexion réseau.
            // Un refus, une révocation ou un quota épuisé interdisent le REC.
            if (_androidRuntimeMissing ||
                (_runtime?.requiresForeground == true && !await _arm())) {
              _running.remove(plan.id);
              await capture.stop();
              _items[index] = plan.withStatus(DvrStatus.failed);
            } else if (!_closed && _running[plan.id] == capture) {
              unawaited(_open(plan, c, capture));
            }
          } else {
            _items[index] = plan.withStatus(DvrStatus.failed);
          }
        }
      }
      changed = true;
    }
    _arm();
    if (changed) {
      await _save();
      _notify();
    }
  }

  Future<void> _open(
    DvrPlan plan,
    Channel channel,
    NovaDvrCapture capture,
  ) async {
    bool ok = false;
    try {
      final viewer = _viewing ?? _manualChannel;
      final same = viewer != null &&
          viewer.playlistId == channel.playlistId &&
          viewer.id == channel.id;
      final sessions = _items.where((p) => _running.containsKey(p.id));
      final count = sessions
          .where((p) => _limits.same(p.playlistId, channel.playlistId))
          .length;
      final occupied = viewer != null &&
          !same &&
          !(sessions.any((p) =>
              p.playlistId == viewer.playlistId && p.channelId == viewer.id));
      final exceeds = occupied &&
          (sessions.length >= limit ||
              (_limits.same(viewer.playlistId, channel.playlistId) &&
                  count >= _limits.cap(channel.playlistId)));
      final permitted = !exceeds &&
          (!same ||
              (_manualChannel == null && await _share?.call(channel) == true));
      if (permitted &&
          identical(_running[plan.id], capture) &&
          await capture.start(channel, plan.title)) {
        await _serial(() async {
          if (!identical(_running[plan.id], capture) || _closed) return;
          final i = _items.indexWhere((p) => p.id == plan.id);
          _items[i] = plan.withStatus(DvrStatus.recording);
          if (kNovaDvrLab && _runtime != null) _arm();
          await _save();
          _notify();
        });
        ok = await capture.done;
      } else {
        await capture.stop();
      }
    } catch (_) {
      try {
        await capture.stop();
      } catch (_) {}
    }
    await _serial(() async {
      if (_closed || !identical(capture, _running[plan.id])) return;
      _running.remove(plan.id);
      final i = _items.indexWhere((p) => p.id == plan.id);
      if (ok) {
        _items.removeAt(i);
      } else {
        _items[i] = plan.withStatus(DvrStatus.failed);
      }
      _arm();
      await _save();
      _notify();
    });
  }

  Future<bool> _stop(String id) async {
    final capture = _running.remove(id)!;
    try {
      await capture.stop();
      return await capture.done;
    } catch (_) {
      return false;
    }
  }

  bool get _androidRuntimeMissing =>
      _runtime == null && identical(this, instance) && NovaDvrRuntime.supported;

  Future<bool> _arm() {
    _timer?.cancel();
    if (_closed) return Future.value(false);
    Future<bool>? ready;
    int? next, alarm, end;
    final now = _now().millisecondsSinceEpoch;
    for (final p in _items.where((p) => p.pending)) {
      final running = _running.containsKey(p.id);
      if (running && (end == null || p.endMs > end)) end = p.endMs;
      if (!running && p.startMs > now && (alarm == null || p.startMs < alarm)) {
        alarm = p.startMs;
      }
      final at = running ? p.endMs : p.startMs;
      if (next == null || at < next) next = at;
    }
    if (_runtime != null) {
      // Dès que Dart prend en charge une capture, Android peut retirer
      // son réveil de secours sans perdre les créneaux suivants.
      _runtime!.windows = [
        if (_enabled)
          for (final p in _items)
            if (p.status == DvrStatus.scheduled && p.endMs > now)
              [p.startMs, p.endMs],
      ];
      if (kNovaDvrLab) {
        // Un export en attente ne doit jamais prolonger le service.
        _runtime!.phase = _running.isNotEmpty &&
                !_items.any((p) => _running.containsKey(p.id) &&
                    p.status == DvrStatus.recording)
            ? 'starting' : 'recording';
      }
      final rev = ++_revision;
      ready = _runtime!.sync(_enabled ? alarm : null, end).then((status) {
        if (_closed || rev != _revision) return false;
        if (_exact != status.exact || _foreground != status.foreground) {
          _exact = status.exact;
          _foreground = status.foreground;
          _notify();
        }
        return status.foreground;
      });
    }
    if (next != null) {
      final delay = (next - _now().millisecondsSinceEpoch).clamp(100, 60000);
      _timer = Timer(Duration(milliseconds: delay), () => unawaited(tick()));
    }
    return ready ?? Future.value(false);
  }

  @override
  void dispose() {
    _closed = true;
    if (_lifecycle != null) {
      _lifecycle!.dispose();
      SubscriptionState.instance.removeListener(_checkActivePlans);
      ProfileRepository.instance.removeListener(_checkActivePlans);
      ParentalControls.instance.kidsMode.removeListener(_checkActivePlans);
    }
    _timer?.cancel();
    unawaited(_catalog?.cancel());
    for (final id in _running.keys.toList()) {
      unawaited(_stop(id));
    }
    super.dispose();
  }
}
