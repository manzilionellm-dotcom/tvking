import '../../cast/data/cast_platform.dart';

// =========================================================
//  tv_vod_player_screen.dart — Lecteur Films / Épisodes (télécommande)
// =========================================================
//  Même moteur que le Direct (SurfaceView + ExoPlayer, décodage matériel),
//  en MODE FILM : reprise à la seconde, avance/retour, audio, sous-titres.
//
//  TÉLÉCOMMANDE (pensée pour qu'un enfant s'y retrouve) :
//    OK / ⏯          Lecture ⇄ Pause
//    ◀ / ▶ , ⏪ / ⏩   Recule / avance de 10 s (maintenu : 30 s puis 60 s) ;
//                    les appuis s'additionnent, le saut se fait à la pause.
//    ▼               Boutons : Audio et sous-titres · Recommencer · Suivant
//    ▲               Retour à la barre de temps
//    Retour          Ferme ce qui est ouvert, sinon quitte (position gardée)
//
//  NETFLIX-LIKE :
//    • reprise automatique (5 s avant l'endroit quitté) ;
//    • position enregistrée toutes les 10 s + à la pause + en quittant ;
//    • fin de l'épisode : carte « Épisode suivant dans N s » (OK = tout de
//      suite, Retour = rester) et enchaînement automatique ;
//    • épisode fini + téléchargé → effacé, et le suivant se télécharge
//      tout seul en Wi-Fi (« Téléchargement intelligent ») ;
//    • choix audio / sous-titres retenu pour les films suivants.
// =========================================================
import 'dart:async';

import '../desktop/desktop_cast_controls.dart';
import '../data/zuno_pip_service.dart';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:native_video_player/playback_lease.dart';

import '../../player/data/clear_voice_flag.dart';
import '../../player/data/image_prefs.dart';
import '../../player/domain/image_engine.dart';
import '../../player/domain/reconnect_plan.dart';

import '../../../core/blackbox/black_box.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../player/presentation/playback_proxy_failure_text.dart';
import '../../cinema/data/cinema_downloads.dart';
import '../../cinema/data/watch_progress.dart';
import '../../cinema/domain/cinema_language.dart';
import '../../cinema/domain/cinema_models.dart';
import '../core/tv_activity.dart';
import '../core/tv_remote_map.dart';
import '../core/tv_back_guard.dart';
import '../core/tv_dimens.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import 'tv_cinema_common.dart';
import 'tv_playback_quality.dart';
import 'zuno_handset_navigation.dart';

class TvVodPlayerScreen extends StatefulWidget {
  const TvVodPlayerScreen({
    super.key,
    required this.item,
    this.startAt = Duration.zero,
    this.localPath,
    this.series,
    this.seriesTitle,
  });

  final VodPlayItem item;
  final Duration startAt;

  /// Fichier téléchargé (lecture hors ligne) — prioritaire sur le flux.
  final String? localPath;

  /// Contexte série (épisode suivant, téléchargement intelligent).
  final SeriesDetails? series;
  final CinemaTitle? seriesTitle;

  @override
  State<TvVodPlayerScreen> createState() => _TvVodPlayerScreenState();
}

enum _Zone { timeline, buttons }

class _TvVodPlayerScreenState extends State<TvVodPlayerScreen>
    with WidgetsBindingObserver {
  late NativeVideoController _c;
  late final ZunoPipPlayback _pip;
  bool _closeAfterPip = false;
  bool _appActive = true;
  int _startRevision = 0;
  Future<void> Function()? _pendingStart;
  final GlobalKey<DesktopCastControlsState> _desktopCastKey =
      GlobalKey<DesktopCastControlsState>();
  bool _desktopCasting = false;
  String? _playingUrl;
  late VodPlayItem _item;
  final FocusNode _focus = FocusNode();

  bool _overlay = true;
  Timer? _hideTimer;
  _Zone _zone = _Zone.timeline;
  int _btn = 0;

  // Avance / retour cumulés.
  Duration? _seekTarget;
  Timer? _seekTimer;
  int _repeat = 0;
  Duration? _movieScrubPosition;
  bool get _touchMovie => usesZunoHandsetLayout && !_item.isEpisode;
  // Sur PC, la souris contrôle aussi les épisodes. L’attente d’une SurfaceView
  // concerne uniquement le décodeur des films sur les téléphones Android.
  bool get _pointerTimeline => CastPlatform.isWindows || _touchMovie;
  bool get _canSeekMovie => _pointerTimeline && _appActive && !_desktopCasting &&
      !_pip.isInPipMode && !_fatal && !_tracksOpen && _c.duration > Duration.zero;

  // Panneau audio / sous-titres.
  bool _tracksOpen = false;
  int _trackIdx = 0;

  // Carte « Épisode suivant ».
  CinemaEpisode? _next;
  bool _nextCard = false;
  bool _nextDismissed = false;
  int _countdown = 0;
  Timer? _countdownTimer;

  // Reprise affichée brièvement (« Reprise à 42:10 »).
  String? _toast;
  Timer? _toastTimer;

  Timer? _saveTimer;
  // Dernier état « joue » vu : détecte le départ réel de la lecture.
  bool _wasPlaying = false;
  bool _finishHandled = false;
  bool _endHandled = false;
  bool _fatal = false;
  DateTime _lastBack = DateTime.fromMillisecondsSinceEpoch(0);

  // Coupure réseau d'un film : on ré-ouvre à la même seconde, avec
  // une attente croissante. Pas d'écran d'erreur au premier hoquet.
  Timer? _vodTimer;
  bool _vodArmed = false;
  int _vodAttempts = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    TvActivity.enter();
    ForegroundPlayback.lock();
    _item = widget.item;
    _c = NativeVideoController()..addListener(_onPlayer);
    _pip = ZunoPipService.instance.acquire(
      onSuspend: (bool forceStop) {
        _appActive = false;
        _movieScrubPosition = null;
        _vodTimer?.cancel();
        _vodTimer = null;
        _vodArmed = false;
        _seekTimer?.cancel();
        if (NativeVideoController.backgroundPauseOnly && !forceStop) {
          _c.pause();
        } else {
          _c.suspendForBackground();
        }
        _saveProgress(flush: true);
      },
      onResume: () {
        // Écran éteint puis rallumé sur la mini-fenêtre : reprendre dedans.
        // Hors PiP, on conserve la reprise manuelle historique du cinéma.
        _appActive = true;
        if (_pip.isInPipMode) {
          if (!_resumePendingStart()) _c.resumeFromBackground();
        }
      },
      onModeChanged: _onPipState,
      onVisibilityChanged: (bool visible) {
        _appActive = visible;
        _finishAfterPip();
      },
    );
    unawaited(
      ClearVoiceFlag.load().then((_) {
        if (mounted) _c.setClearVoice(ClearVoiceFlag.value);
      }),
    );
    ClearVoiceFlag.changes.addListener(_onClearVoice);
    ImagePrefs.changes.addListener(_onImagePrefs);
    unawaited(
      ImagePrefs.load().then((_) {
        if (mounted) _onImagePrefs();
      }),
    );
    _next = _computeNext();
    unawaited(_start(_item, widget.startAt, local: widget.localPath));
    _saveTimer = Timer.periodic(
      const Duration(seconds: 10),
      (_) => _saveProgress(),
    );
    _armHide();
  }

  void _onClearVoice() {
    _c.setClearVoice(ClearVoiceFlag.value);
  }

  void _onImagePrefs() {
    _c.setImageEngine(ImagePrefs.engine.wire);
    _c.setFrameRateMatch(ImagePrefs.frameRateMatch);
    _c.setLightContrast(ImagePrefs.lightContrast);
  }

  void _cycleEngine() {
    final EngineStep step = EngineStep.next(
      ImageEngine.fromWire(_c.imageEngineWire),
      ffmpegVideo: _c.ffmpegVideoReady,
    );
    unawaited(ImagePrefs.setEngine(step.engine));
    _c.setImageEngine(step.engine.wire);
    _showToast(
      step.ffmpegMissing
          ? context.l10n.tvFfmpegUnavailable
          : context.l10n.tvEngineSelected(_engineLabel()),
    );
    _showOverlay();
  }

  String _engineLabel() {
    switch (ImageEngine.fromWire(_c.imageEngineWire)) {
      case ImageEngine.software:
        return context.l10n.tvSoftware;
      case ImageEngine.ffmpeg:
        return 'FFmpeg';
      case ImageEngine.hardware:
        return context.l10n.tvHardware;
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    unawaited(_pip.onLifecycle(state));
  }

  void _onPipState() {
    if (_pip.isInPipMode) _movieScrubPosition = null;
    if (mounted) setState(() {});
    _finishAfterPip();
  }

  void _finishAfterPip() {
    if (!_closeAfterPip || _pip.isInPipMode || !_pip.isVisible) return;
    _closeAfterPip = false;
    Future<void>.microtask(() {
      if (!mounted) return;
      if (_pip.isInPipMode || !_appActive || !_pip.isVisible) {
        _closeAfterPip = true;
        return;
      }
      Navigator.of(context).pop();
    });
  }

  bool _resumePendingStart() {
    final Future<void> Function()? pending = _pendingStart;
    if (pending == null || !_appActive) return false;
    _pendingStart = null;
    unawaited(pending());
    return true;
  }

  void _updatePip() => _pip.update(
    playing: _c.isPlaying,
    casting: _desktopCasting,
    width: _c.videoWidth,
    height: _c.videoHeight,
  );

  @override
  void dispose() {
    _pip.dispose();
    _saveProgress(flush: true);
    WidgetsBinding.instance.removeObserver(this);
    TvActivity.leave();
    _hideTimer?.cancel();
    _seekTimer?.cancel();
    _countdownTimer?.cancel();
    _toastTimer?.cancel();
    _saveTimer?.cancel();
    _vodTimer?.cancel();
    _c.removeListener(_onPlayer);
    ClearVoiceFlag.changes.removeListener(_onClearVoice);
    ImagePrefs.changes.removeListener(_onImagePrefs);
    _c.dispose();
    ForegroundPlayback.unlock();
    _focus.dispose();
    super.dispose();
  }

  // ---------------------------------------------------------
  //  Démarrage / enchaînement
  // ---------------------------------------------------------

  Future<void> _start(
    VodPlayItem item,
    Duration startAt, {
    String? local,
    bool keepPicture = false,
  }) async {
    final int revision = ++_startRevision;
    final String? audioPref = await CinemaTrackPrefs.audio();
    final String? textPref = await CinemaTrackPrefs.text();
    if (!mounted || revision != _startRevision) return;
    if (!_appActive) {
      // Préférences lues trop tard après Home : reprendre seulement sur
      // demande visible, jamais ouvrir une nouvelle connexion hors écran.
      _pendingStart = () =>
          _start(item, startAt, local: local, keepPicture: keepPicture);
      return;
    }
    _pendingStart = null;
    final String appLang = Localizations.localeOf(context).languageCode;
    BlackBox.instance.breadcrumb(
      'Cinéma : lecture ${item.title} ${item.subtitle ?? ''}',
    );
    BlackBox.instance.info(
      'CINEMA',
      'lecture ${item.id} ${local != null ? '(hors ligne)' : ''} à ${startAt.inSeconds}s',
    );
    setState(() => _playingUrl = local ?? item.url);
    _c.setUrl(
      _playingUrl!,
      vod: true,
      startAt: startAt,
      preferredAudio: audioPref ?? appLang,
      preferredText: (textPref == null || textPref == 'off') ? null : textPref,
      keepPicture: keepPicture,
      waitForSurface: _touchMovie,
    );
    if (startAt > const Duration(seconds: 10)) {
      _showToast(context.l10n.tvCinemaResumedAt(formatClock(startAt)));
    }
  }

  CinemaEpisode? _computeNext() {
    final SeriesDetails? s = widget.series;
    if (s == null || !_item.isEpisode) return null;
    for (final CinemaEpisode e in s.allInOrder) {
      if (e.id == _item.id) return s.nextAfter(e);
    }
    return null;
  }

  Future<void> _playNext() async {
    if (!_appActive) return;
    final CinemaEpisode? n = _next;
    final CinemaTitle? st = widget.seriesTitle;
    if (n == null || st == null) return;
    _saveProgress(flush: true);
    _countdownTimer?.cancel();
    _vodTimer?.cancel();
    _vodTimer = null;
    _vodArmed = false;
    final VodPlayItem ni = VodPlayItem.episode(n, st);
    final WatchEntry? prev = WatchProgressRepository.instance.get(ni.id);
    final String? local = await offlinePathFor(ni.id);
    if (!mounted) return;
    if (!_appActive) {
      _pendingStart = _playNext;
      return;
    }
    setState(() {
      _item = ni;
      _next = _computeNext();
      _nextCard = false;
      _nextDismissed = false;
      _finishHandled = false;
      _endHandled = false;
      _fatal = false;
      _vodAttempts = 0;
      _vodArmed = false;
      _zone = _Zone.timeline;
      _tracksOpen = false;
    });
    await _start(ni, prev?.resumeAt ?? Duration.zero, local: local);
    _showOverlay();
  }

  // ---------------------------------------------------------
  //  État du lecteur
  // ---------------------------------------------------------

  void _onPlayer() {
    if (!mounted) return;
    _updatePip();
    if (_c.proxyNeedsUserAction) {
      _vodTimer?.cancel();
      _vodArmed = false;
      _fatal = true;
      _overlay = true;
    }
    // Moteur épuisé (matériel, logiciel, FFmpeg) : plus de tentative.
    // Une erreur de flux, elle, attend 1 s, 2 s, 4 s, 8 s et garde
    // l'image. Le message « lecture impossible » part quand ce budget
    // est fini, dans [_armVodRetry].
    if (_c.engineExhausted && !_fatal) {
      BlackBox.instance.warn('CINEMA', 'lecture impossible ${_item.id}');
      _fatal = true;
      _overlay = true;
    }
    if (_c.isPlaying && _c.firstFrame && !_c.hasError) {
      _vodAttempts = 0;
      if (_vodArmed) {
        _vodTimer?.cancel();
        _vodTimer = null;
        _vodArmed = false;
      }
    }
    // La lecture vient de (re)partir : la barre se masque d'elle-même
    // 5 s plus tard. Le minuteur armé pendant le chargement s'était tu
    // (rien ne jouait encore) ; sans ce ré-armement, la barre restait
    // affichée sur l'image jusqu'au prochain appui.
    if (_c.isPlaying && !_wasPlaying && _overlay && !_tracksOpen) _armHide();
    _wasPlaying = _c.isPlaying;
    if (_c.hasError &&
        !_fatal &&
        !_vodArmed &&
        !ReconnectPlan.letNativeOwnRetry(_c.nativeRetrying)) {
      _armVodRetry();
    }
    final Duration d = _c.duration;
    final Duration p = _c.position;
    if (d > Duration.zero &&
        _item.isEpisode &&
        _next != null &&
        !_nextDismissed) {
      final Duration left = d - p;
      if (!_nextCard &&
          (left <= const Duration(seconds: 20) || _c.isEnded) &&
          d > const Duration(minutes: 5)) {
        _openNextCard(left);
      }
    }
    if (_c.isEnded && !_endHandled) {
      _endHandled = true;
      _saveProgress(flush: true, ended: true);
      if (_next == null || _nextDismissed) {
        // Fin d'un film (ou de la série) : on sort proprement.
        _closeAfterPip = true;
        _finishAfterPip();
      }
    }
    setState(() {});
  }

  /// Même seconde, attente 1 s puis 2 s, 4 s, 8 s. L'image reste.
  void _armVodRetry() {
    if (!_appActive) return;
    if (_vodAttempts >= ReconnectPlan.maxSilent) {
      BlackBox.instance.warn('CINEMA', 'lecture impossible ${_item.id}');
      _fatal = true;
      _overlay = true;
      return;
    }
    _vodAttempts++;
    final int delay = ReconnectPlan.delayMs(_vodAttempts);
    final Duration at = _c.position > const Duration(seconds: 1)
        ? _c.position
        : widget.startAt;
    _vodArmed = true;
    _saveProgress();
    BlackBox.instance.warn(
      'CINEMA',
      'reconnexion dans ${delay}ms (tentative $_vodAttempts) ${_item.id}',
    );
    _vodTimer = Timer(Duration(milliseconds: delay), () {
      _vodTimer = null;
      _vodArmed = false;
      if (!mounted || !_appActive || _fatal) return;
      if (ReconnectPlan.letNativeOwnRetry(_c.nativeRetrying)) return;
      unawaited(
        _start(
          _item,
          at,
          local: widget.localPath,
          keepPicture: _c.firstFrame || _c.holdFrame,
        ),
      );
    });
  }

  void _openNextCard(Duration left) {
    _nextCard = true;
    _countdown = left.inSeconds.clamp(8, 20);
    _countdownTimer?.cancel();
    _countdownTimer = Timer.periodic(const Duration(seconds: 1), (Timer t) {
      if (!mounted) return t.cancel();
      if (!_appActive) return; // le décompte reprend avec l'image visible
      if (_c.isPlaying || _c.isEnded) {
        setState(() => _countdown--);
      }
      if (_countdown <= 0) {
        t.cancel();
        unawaited(_playNext());
      }
    });
  }

  /// Enregistre la position ; gère la fin (suivant proposé, téléchargement
  /// intelligent) une seule fois par épisode.
  void _saveProgress({bool flush = false, bool ended = false}) {
    final int dur = _c.duration.inMilliseconds;
    int pos = _c.position.inMilliseconds;
    if (ended && dur > 0) pos = dur;
    if (pos <= 0 || dur <= 0) return;
    final WatchEntry stored = WatchProgressRepository.instance.record(
      _item.toEntry(posMs: pos, durMs: dur),
      flushNow: flush,
    );
    if (stored.finished && !_finishHandled) {
      _finishHandled = true;
      _onFinished();
    }
  }

  void _onFinished() {
    final CinemaEpisode? n = _next;
    final CinemaTitle? st = widget.seriesTitle;
    VodPlayItem? ni;
    if (n != null && st != null) {
      ni = VodPlayItem.episode(n, st);
      WatchProgressRepository.instance.proposeNext(
        ni.toEntry(posMs: 0, durMs: n.durationSec * 1000),
      );
    }
    if (_item.isEpisode) {
      unawaited(
        CinemaDownloads.onEpisodeFinished(
          finishedId: _item.id,
          next: ni?.toVodMovie(),
        ),
      );
    }
  }

  // ---------------------------------------------------------
  //  Barre / toasts
  // ---------------------------------------------------------

  void _showOverlay() {
    if (!_overlay) setState(() => _overlay = true);
    _armHide();
  }

  void _armHide() {
    _hideTimer?.cancel();
    _hideTimer = Timer(const Duration(seconds: 5), () {
      if (!mounted || _tracksOpen || _fatal || !_c.isPlaying ||
          _movieScrubPosition != null) return;
      setState(() {
        _overlay = false;
        _zone = _Zone.timeline;
      });
    });
  }

  void _showToast(String msg) {
    _toastTimer?.cancel();
    setState(() => _toast = msg);
    _toastTimer = Timer(const Duration(seconds: 4), () {
      if (mounted) setState(() => _toast = null);
    });
  }

  // ---------------------------------------------------------
  //  Avance / retour
  // ---------------------------------------------------------

  void _seekBy(int direction, {bool repeat = false}) {
    if (_desktopCasting) return;
    _repeat = repeat ? _repeat + 1 : 0;
    final int step = _repeat > 15 ? 60 : (_repeat > 5 ? 30 : 10);
    final Duration base = _seekTarget ?? _c.position;
    Duration t = base + Duration(seconds: step * direction);
    final Duration d = _c.duration;
    if (t < Duration.zero) t = Duration.zero;
    if (d > Duration.zero && t > d - const Duration(seconds: 2)) {
      t = d - const Duration(seconds: 2);
    }
    setState(() => _seekTarget = t);
    _showOverlay();
    _seekTimer?.cancel();
    _seekTimer = Timer(const Duration(milliseconds: 650), () {
      final Duration? target = _seekTarget;
      if (target == null || !mounted) return;
      // Daté dans la boîte noire : un défaut d'image qui suit un saut se
      // lit alors d'un coup d'œil (signalement du 14/11/2026).
      BlackBox.instance.info('CINEMA', 'saut à ${formatClock(target)}');
      _c.seekTo(target);
      setState(() => _seekTarget = null);
      _saveProgress();
    });
  }

  // Le curseur affiche le temps sous le doigt. Seul le relâchement
  // demande un saut au décodeur, même après un long déplacement.
  void _seekMovie(Duration position) {
    if (!_canSeekMovie) return;
    _seekTimer?.cancel();
    final target = Duration(milliseconds:
        position.inMilliseconds.clamp(0, _c.duration.inMilliseconds));
    setState(() {
      _seekTarget = null;
      _movieScrubPosition = null;
    });
    _c.seekTo(target);
    _saveProgress();
    _showOverlay();
  }

  void _togglePlay() {
    if (!_appActive) return;
    if (_resumePendingStart()) return;
    if (_desktopCasting && _desktopCastKey.currentState?.ownsSession != true)
      return;
    if (_desktopCastKey.currentState?.ownsSession == true) {
      unawaited(_desktopCastKey.currentState!.togglePause());
      return;
    }
    if (_c.isPlaying) {
      _c.pause();
      _saveProgress(flush: true);
    } else {
      _c.play();
    }
    _showOverlay();
  }

  // ---------------------------------------------------------
  //  Boutons (zone du bas)
  // ---------------------------------------------------------

  List<({IconData icon, String label, VoidCallback run})> _buttons(
    BuildContext context,
  ) => <({IconData icon, String label, VoidCallback run})>[
    (
      icon: Icons.subtitles_rounded,
      label: context.l10n.tvCinemaAudioSubs,
      run: _openTracks,
    ),
    (
      icon: Icons.replay_rounded,
      label: context.l10n.tvCinemaRestart,
      run: () {
        _c.seekTo(Duration.zero);
        _c.play();
        _showOverlay();
      },
    ),
    if (_next != null)
      (
        icon: Icons.skip_next_rounded,
        label: context.l10n.tvCinemaNextEpisode,
        run: () => unawaited(_playNext()),
      ),
    (icon: Icons.memory_rounded, label: _engineLabel(), run: _cycleEngine),
  ];

  // ---------------------------------------------------------
  //  Audio / sous-titres
  // ---------------------------------------------------------

  List<NativeTrack> get _audio =>
      _c.tracks.where((NativeTrack t) => t.isAudio).toList();
  List<NativeTrack> get _texts =>
      _c.tracks.where((NativeTrack t) => !t.isAudio).toList();

  /// Entrées du panneau : audio…, « Sous-titres désactivés », sous-titres…
  int get _trackCount => _audio.length + 1 + _texts.length;

  void _openTracks() {
    setState(() {
      _tracksOpen = true;
      final int sel = _audio.indexWhere((NativeTrack t) => t.selected);
      _trackIdx = sel < 0 ? 0 : sel;
    });
    _revealTrack();
    _hideTimer?.cancel();
  }

  void _chooseTrack(int i) {
    final List<NativeTrack> a = _audio;
    final List<NativeTrack> t = _texts;
    if (i < a.length) {
      _c.selectTrack(a[i]);
      unawaited(
        CinemaTrackPrefs.setAudio(
          a[i].language == null
              ? null
              : CinemaLanguage.normalizeCode(a[i].language!),
        ),
      );
    } else if (i == a.length) {
      _c.disableSubtitles();
      unawaited(CinemaTrackPrefs.setText(null));
    } else {
      final NativeTrack tr = t[i - a.length - 1];
      _c.selectTrack(tr);
      unawaited(
        CinemaTrackPrefs.setText(
          tr.language == null
              ? null
              : CinemaLanguage.normalizeCode(tr.language!),
        ),
      );
    }
    setState(() => _tracksOpen = false);
    _showOverlay();
  }

  String _trackLabel(BuildContext context, NativeTrack t, int n) {
    final String? lang = CinemaLanguage.labelFor(t.language);
    final List<String> parts = <String>[
      lang ?? context.l10n.tvCinemaTrackUnknown(n.toString()),
      if (t.label != null && t.label!.trim().isNotEmpty && t.label != lang)
        t.label!.trim(),
      if (t.isAudio && t.channels >= 6) '5.1',
    ];
    return parts.join(' · ');
  }

  /// Libellés d'une liste de pistes, SANS doublon visible : deux pistes qui
  /// donneraient le même texte (ex. « Español » d'Espagne et d'Amérique
  /// latine) reçoivent leur région (« Español · Latinoamérica ») ou, à
  /// défaut, un numéro (« Español · 2 »).
  List<String> _trackLabels(BuildContext context, List<NativeTrack> list) {
    final List<String> base = <String>[
      for (int i = 0; i < list.length; i++)
        _trackLabel(context, list[i], i + 1),
    ];
    final Map<String, int> total = <String, int>{};
    for (final String s in base) {
      total[s] = (total[s] ?? 0) + 1;
    }
    final Map<String, int> seen = <String, int>{};
    final List<String> out = <String>[];
    for (int i = 0; i < list.length; i++) {
      final String s = base[i];
      if ((total[s] ?? 0) < 2) {
        out.add(s);
        continue;
      }
      final int n = (seen[s] ?? 0) + 1;
      seen[s] = n;
      final String? region = CinemaLanguage.regionLabel(list[i].language);
      out.add('$s · ${region ?? n}');
    }
    return out;
  }

  // Panneau audio / sous-titres : une clé par ligne pour faire DÉFILER la
  // liste jusqu'à la ligne sélectionnée (avant, la sélection sortait de
  // l'écran et la fin de la liste restait inaccessible).
  final Map<int, GlobalKey> _trackRowKeys = <int, GlobalKey>{};

  GlobalKey _trackKey(int i) => _trackRowKeys.putIfAbsent(i, GlobalKey.new);

  /// Amène la ligne sélectionnée au milieu du panneau (après le rendu).
  void _revealTrack() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_tracksOpen) return;
      final BuildContext? ctx = _trackRowKeys[_trackIdx]?.currentContext;
      if (ctx == null) return;
      unawaited(
        Scrollable.ensureVisible(
          ctx,
          alignment: 0.5,
          duration: TvDimens.focusAnim,
          curve: Curves.easeOutCubic,
        ),
      );
    });
  }

  // ---------------------------------------------------------
  //  Télécommande
  // ---------------------------------------------------------

  static bool _isOk(LogicalKeyboardKey k) =>
      readTvRemoteKey(k)?.action == TvRemoteAction.select;

  static bool _isBack(LogicalKeyboardKey k) =>
      readTvRemoteKey(k)?.action == TvRemoteAction.back;

  void _handleBack() {
    final DateTime now = DateTime.now();
    if (now.difference(_lastBack) < const Duration(milliseconds: 300)) return;
    _lastBack = now;
    if (_tracksOpen) {
      setState(() => _tracksOpen = false);
      _armHide();
    } else if (_nextCard && !_c.isEnded) {
      _countdownTimer?.cancel();
      setState(() {
        _nextCard = false;
        _nextDismissed = true;
      });
    } else if (_zone == _Zone.buttons) {
      setState(() => _zone = _Zone.timeline);
    } else if (_overlay && _c.isPlaying && !_fatal) {
      setState(() => _overlay = false);
    } else {
      _saveProgress(flush: true);
      Navigator.of(context).pop();
    }
  }

  /// Relance explicite après un échec : même chemin pour OK sur la TV et
  /// Réessayer sur le film tactile. Un second appui ne duplique pas l'ouverture.
  void _retryFailedPlayback() {
    if (!_fatal) return;
    setState(() {
      _fatal = false;
      _endHandled = false;
    });
    _vodAttempts = 0;
    final Duration at = _c.position > const Duration(seconds: 1)
        ? _c.position
        : widget.startAt;
    unawaited(
      _start(
        _item,
        at,
        local: widget.localPath,
        keepPicture: _c.firstFrame || _c.holdFrame,
      ),
    );
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    final bool repeat = event is KeyRepeatEvent;
    final LogicalKeyboardKey k = event.logicalKey;

    if (_isBack(k)) {
      if (!repeat) {
        // Même appui = un seul pas en arrière (cf. tv_back_guard.dart).
        TvBackGuard.markHandled();
        _handleBack();
      }
      return KeyEventResult.handled;
    }

    // Les pistes et la barre de temps locales ne commandent pas la TV.
    // Pause/reprise passent par le transport ; les autres réglages restent
    // sur la télécommande du récepteur jusqu'au retour au PC.
    if (_desktopCasting) {
      final DesktopCastControlsState? cast = _desktopCastKey.currentState;
      if (!repeat) {
        if (_isOk(k) || k == LogicalKeyboardKey.mediaPlayPause) {
          unawaited(cast?.togglePause());
        } else if (k == LogicalKeyboardKey.mediaPlay) {
          unawaited(cast?.resume());
        } else if (k == LogicalKeyboardKey.mediaPause ||
            k == LogicalKeyboardKey.mediaStop) {
          unawaited(cast?.pause());
        }
      }
      return KeyEventResult.ignored;
    }

    if (_fatal) {
      if (_isOk(k) && !repeat) {
        _retryFailedPlayback();
      }
      return KeyEventResult.handled;
    }

    // ----- Panneau audio / sous-titres -----
    if (_tracksOpen) {
      if (k == LogicalKeyboardKey.arrowDown) {
        setState(() => _trackIdx = (_trackIdx + 1).clamp(0, _trackCount - 1));
        _revealTrack();
      } else if (k == LogicalKeyboardKey.arrowUp) {
        setState(() => _trackIdx = (_trackIdx - 1).clamp(0, _trackCount - 1));
        _revealTrack();
      } else if (_isOk(k) && !repeat) {
        _chooseTrack(_trackIdx);
      } else if (k == LogicalKeyboardKey.arrowLeft) {
        setState(() => _tracksOpen = false);
      }
      return KeyEventResult.handled;
    }

    // ----- Carte « Épisode suivant » -----
    if (_nextCard && _zone == _Zone.timeline && _isOk(k) && !repeat) {
      unawaited(_playNext());
      return KeyEventResult.handled;
    }

    // ----- Touches média -----
    if (k == LogicalKeyboardKey.mediaPlayPause) {
      if (!repeat) _togglePlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaPlay) {
      _c.play();
      _showOverlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaPause ||
        k == LogicalKeyboardKey.mediaStop) {
      _c.pause();
      _saveProgress(flush: true);
      _showOverlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaRewind) {
      _seekBy(-1, repeat: repeat);
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaFastForward) {
      _seekBy(1, repeat: repeat);
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaTrackNext && _next != null) {
      unawaited(_playNext());
      return KeyEventResult.handled;
    }

    // ----- Zone des boutons -----
    if (_zone == _Zone.buttons) {
      final int n = _buttons(context).length;
      if (k == LogicalKeyboardKey.arrowLeft) {
        setState(() => _btn = (_btn - 1).clamp(0, n - 1));
      } else if (k == LogicalKeyboardKey.arrowRight) {
        setState(() => _btn = (_btn + 1).clamp(0, n - 1));
      } else if (k == LogicalKeyboardKey.arrowUp) {
        setState(() => _zone = _Zone.timeline);
      } else if (_isOk(k) && !repeat) {
        _buttons(context)[_btn.clamp(0, n - 1)].run();
      }
      _armHide();
      return KeyEventResult.handled;
    }

    // ----- Barre de temps -----
    if (k == LogicalKeyboardKey.arrowLeft) {
      _seekBy(-1, repeat: repeat);
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.arrowRight) {
      _seekBy(1, repeat: repeat);
      return KeyEventResult.handled;
    }
    if (_isOk(k)) {
      if (!repeat) _togglePlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.arrowDown) {
      if (_overlay) {
        setState(() {
          _zone = _Zone.buttons;
          _btn = 0;
        });
      }
      _showOverlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.arrowUp) {
      _showOverlay();
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  // ---------------------------------------------------------
  //  Rendu
  // ---------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    final remote = _desktopCasting && CastPlatform.isAndroidHandset;
    // Material transparent : route séparée hors TvShell (sinon texte en
    // style d'erreur jaune souligné — cf. lecteur du Direct).
    return Material(
      type: MaterialType.transparency,
      child: PopScope(
        canPop: false,
        onPopInvokedWithResult: (bool didPop, Object? _) {
          if (!didPop) _handleBack();
        },
        child: Focus(
          focusNode: _focus,
          autofocus: true,
          onKeyEvent: _onKey,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: _pointerTimeline && !_overlay && !_desktopCasting &&
                    !_pip.isInPipMode ? _showOverlay : _togglePlay,
            child: ColoredBox(
              color: Colors.black,
              child: Stack(
                fit: StackFit.expand,
                children: <Widget>[
                  Center(
                    child: AspectRatio(
                      aspectRatio:
                          _pip.isInPipMode &&
                              _c.videoWidth > 0 &&
                              _c.videoHeight > 0
                          ? _c.videoWidth / _c.videoHeight
                          : 16 / 9,
                      child: NativeVideoView(controller: _c),
                    ),
                  ),
                  if (!_pip.isInPipMode &&
                      !_desktopCasting &&
                      !_c.firstFrame &&
                      !_fatal &&
                      !_c.holdFrame)
                    _buildLoading(),
                  if (!_desktopCasting && _c.cues.isNotEmpty) _buildSubtitles(),
                  if (!_pip.isInPipMode &&
                      !_desktopCasting &&
                      (_overlay || _fatal))
                    _buildOverlay(context),
                  if (!_pip.isInPipMode && _toast != null) _buildToast(),
                  if (!_pip.isInPipMode &&
                      !_desktopCasting &&
                      _nextCard &&
                      _next != null)
                    _buildNextCard(context),
                  if (!_pip.isInPipMode && !_desktopCasting && _tracksOpen)
                    _buildTracks(context),
                  if (!_pip.isInPipMode && !_desktopCasting && _fatal)
                    _buildError(context),
                  if (CastPlatform.canSendFromZuno)
                    Positioned(
                      top: remote ? 0 : TvDimens.safeV,
                      right: remote ? 0 : TvDimens.safeH,
                      left: remote ? 0 : null,
                      bottom: remote ? 0 : null,
                      child: Offstage(
                        offstage: _pip.isInPipMode,
                        child: DesktopCastControls(
                          key: _desktopCastKey,
                          showRemote: remote,
                          live: false,
                          controller: _c,
                          streamUrl: _playingUrl ?? _item.url,
                          title: _item.title,
                          imageUrl: null,
                          onHandoffChanged: (bool active) {
                            if (!mounted) return;
                            _seekTimer?.cancel();
                            setState(() {
                              _desktopCasting = active;
                              _movieScrubPosition = null;
                              _seekTarget = null;
                              _tracksOpen = false;
                            });
                            _updatePip();
                          },
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildLoading() => Center(
    child: SizedBox(
      width: 46,
      height: 46,
      child: CircularProgressIndicator(
        strokeWidth: 3,
        color: TvAppTokens.playbackOf(context).accent,
      ),
    ),
  );

  Widget _buildSubtitles() => Positioned(
    left: 120,
    right: 120,
    bottom: _overlay ? 170 : 60,
    child: Text(
      _c.cues,
      textAlign: TextAlign.center,
      style: TvAppTokens.playbackOf(context)
          .ui(30, weight: FontWeight.w600, color: TvAppTokens.playbackOf(context).text)
          .copyWith(
            shadows: const <Shadow>[
              Shadow(blurRadius: 6, color: Colors.black),
              Shadow(offset: Offset(0, 2), blurRadius: 3, color: Colors.black),
            ],
          ),
    ),
  );

  Widget _movieTimeline(BuildContext context, Duration position, Duration duration) {
    final palette = TvAppTokens.playbackOf(context);
    final view = View.of(context);
    // Le lecteur de cinéma est posé sur le canevas TV de 1280 unités.
    // Convertir la cible tactile de 48 dp dans les unités de ce canevas.
    final scale = MediaQuery.sizeOf(context).width /
        (view.physicalSize.width / view.devicePixelRatio);
    final touch = kMinInteractiveDimension * scale;
    final ready = _canSeekMovie;
    final end = duration.inMilliseconds;
    final max = end > 0 ? end.toDouble() : 1.0;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () {}, // Un bouton désactivé ne met pas le film en pause.
      child: Row(children: <Widget>[
      for (final direction in const [-1, 0, 1])
        IconButton(
          constraints: BoxConstraints.tightFor(width: touch, height: touch),
          padding: EdgeInsets.zero,
          tooltip: switch (direction) {
            -1 => '−10 s',
            1 => '+10 s',
            _ => _c.isPlaying ? context.l10n.playerPause : context.l10n.tvCinemaPlay,
          },
          color: palette.accentBright,
          iconSize: touch * 0.58,
          icon: Icon(switch (direction) {
            -1 => Icons.replay_10_rounded,
            1 => Icons.forward_10_rounded,
            _ => _c.isPlaying ? Icons.pause_rounded : Icons.play_arrow_rounded,
          }),
          onPressed: direction == 0 ? _togglePlay : ready
              ? () => _seekMovie((_seekTarget ?? _c.position) +
                    Duration(seconds: 10 * direction))
              : null,
        ),
      Expanded(
        child: SizedBox(
          height: touch,
          child: Slider(
            key: const ValueKey<String>('movie-seek-slider'),
            value: position.inMilliseconds.toDouble().clamp(0.0, max),
            max: max,
            activeColor: palette.accentBright,
            semanticFormatterCallback: (value) =>
                formatClock(Duration(milliseconds: value.round())),
            onChangeStart: ready ? (value) {
              _seekTimer?.cancel();
              _hideTimer?.cancel();
              setState(() {
                _seekTarget = null;
                _movieScrubPosition = Duration(milliseconds: value.round());
              });
            } : null,
            onChanged: ready ? (value) => setState(() {
              _movieScrubPosition = Duration(milliseconds: value.round());
            }) : null,
            onChangeEnd: ready ? (value) =>
                _seekMovie(Duration(milliseconds: value.round())) : null,
          ),
        ),
      ),
      Text(duration > Duration.zero
          ? '${formatClock(position)} / ${formatClock(duration)}'
          : formatClock(position),
        style: palette.figure(18, color: palette.text)),
    ]));
  }

  Widget _buildOverlay(BuildContext context) {
    final Duration d = _c.duration;
    final Duration p = _movieScrubPosition ?? _seekTarget ?? _c.position;
    final double frac = d > Duration.zero
        ? (p.inMilliseconds / d.inMilliseconds).clamp(0.0, 1.0)
        : 0;
    final List<({IconData icon, String label, VoidCallback run})> btns =
        _buttons(context);
    return Stack(
      fit: StackFit.expand,
      children: <Widget>[
        // Voile haut + titre.
        Positioned(
          left: 0,
          right: 0,
          top: 0,
          child: Container(
            padding: const EdgeInsets.fromLTRB(60, 34, 60, 50),
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: <Color>[
                  Colors.black.withValues(alpha: 0.75),
                  Colors.transparent,
                ],
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  _item.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TvAppTokens.playbackOf(context)
                      .display(34, color: TvAppTokens.playbackOf(context).text),
                ),
                if (_item.subtitle != null)
                  Text(
                    _item.subtitle!,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TvAppTokens.playbackOf(
                      context,
                    ).ui(TvDimens.title, color: TvAppTokens.playbackOf(context).muted),
                  ),
                if (!_desktopCasting) ...<Widget>[
                  const SizedBox(height: TvDimens.rowGap),
                  TvPlaybackQuality(quality: _c.videoQuality),
                ],
              ],
            ),
          ),
        ),
        // Voile bas + temps + barre + boutons.
        Positioned(
          left: 0,
          right: 0,
          bottom: 0,
          child: Container(
            padding: const EdgeInsets.fromLTRB(60, 60, 60, 34),
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.bottomCenter,
                end: Alignment.topCenter,
                colors: <Color>[
                  Colors.black.withValues(alpha: 0.85),
                  Colors.transparent,
                ],
              ),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                if (_pointerTimeline)
                  _movieTimeline(context, p, d)
                else Row(
                  children: <Widget>[
                    Icon(
                      _c.isPlaying
                          ? Icons.pause_rounded
                          : Icons.play_arrow_rounded,
                      color: _zone == _Zone.timeline
                          ? TvAppTokens.playbackOf(context).accentBright
                          : TvAppTokens.playbackOf(context).muted,
                      size: 34,
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Container(
                        height: _zone == _Zone.timeline ? 8 : 5,
                        decoration: BoxDecoration(
                          color: TvAppTokens.playbackOf(context).line,
                          borderRadius: BorderRadius.circular(4),
                        ),
                        alignment: Alignment.centerLeft,
                        child: FractionallySizedBox(
                          widthFactor: frac,
                          child: Container(
                            decoration: BoxDecoration(
                              color: TvAppTokens.playbackOf(context).accent,
                              borderRadius: BorderRadius.circular(4),
                            ),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 16),
                    Text(
                      d > Duration.zero
                          ? '${formatClock(p)} / ${formatClock(d)}'
                          : formatClock(p),
                      style: TvAppTokens.playbackOf(context).figure(
                        18,
                        color: _seekTarget != null
                            ? TvAppTokens.playbackOf(context).accentBright
                            : TvAppTokens.playbackOf(context).text,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 18),
                Row(
                  children: <Widget>[
                    for (int i = 0; i < btns.length; i++) ...<Widget>[
                      _PlayerButton(
                        icon: btns[i].icon,
                        label: btns[i].label,
                        focused: _zone == _Zone.buttons && _btn == i,
                      ),
                      const SizedBox(width: 14),
                    ],
                  ],
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildToast() => Positioned(
    top: 120,
    left: 0,
    right: 0,
    child: Center(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 12),
        decoration: BoxDecoration(
          color: TvAppTokens.playbackOf(context).surface3.withValues(alpha: 0.92),
          borderRadius: BorderRadius.circular(TvTokens.rButton),
        ),
        child: Text(
          _toast!,
          style: TvAppTokens.playbackOf(context).ui(
            TvDimens.titleS,
            weight: FontWeight.w600,
            color: TvAppTokens.playbackOf(context).text,
          ),
        ),
      ),
    ),
  );

  Widget _buildNextCard(BuildContext context) {
    final CinemaEpisode n = _next!;
    return Positioned(
      right: 60,
      bottom: _overlay ? 170 : 60,
      child: Container(
        width: 360,
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          color: TvAppTokens.playbackOf(context).surface3.withValues(alpha: 0.96),
          borderRadius: BorderRadius.circular(TvTokens.rCard),
          border: Border.all(
            color: TvAppTokens.playbackOf(context).accent,
            width: TvDimens.focusOutline,
          ),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              context.l10n.tvCinemaNextIn(_countdown.clamp(0, 99).toString()),
              style: TvAppTokens.playbackOf(context).ui(
                TvDimens.label,
                weight: FontWeight.w700,
                color: TvAppTokens.playbackOf(context).accentBright,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              episodeLabel(n),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: TvAppTokens.playbackOf(context).ui(
                TvDimens.titleS,
                weight: FontWeight.w700,
                color: TvAppTokens.playbackOf(context).text,
              ),
            ),
            const SizedBox(height: 10),
            Text(
              context.l10n.tvCinemaNextHint,
              style: TvAppTokens.playbackOf(
                context,
              ).ui(TvDimens.caption, color: TvAppTokens.playbackOf(context).mutedDim),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildTracks(BuildContext context) {
    final List<NativeTrack> a = _audio;
    final List<NativeTrack> t = _texts;
    final bool textOn = t.any((NativeTrack x) => x.selected);
    final List<Widget> rows = <Widget>[];
    int idx = 0;
    Widget row(String label, bool selected, int i) => Container(
      key: _trackKey(i),
      margin: const EdgeInsets.only(bottom: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: _trackIdx == i
            ? TvAppTokens.playbackOf(context).sel
            : Colors.transparent,
        borderRadius: BorderRadius.circular(TvTokens.rMenuItem),
        border: _trackIdx == i
            ? Border.all(
                color: TvAppTokens.playbackOf(context).accent,
                width: TvDimens.focusOutline,
              )
            : null,
      ),
      child: Row(
        children: <Widget>[
          SizedBox(
            width: 28,
            child: selected
                ? Icon(
                    Icons.check_rounded,
                    color: TvAppTokens.playbackOf(context).accentBright,
                    size: 22,
                  )
                : null,
          ),
          Expanded(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TvAppTokens.playbackOf(context).ui(
                TvDimens.body,
                weight: FontWeight.w600,
                color: _trackIdx == i
                    ? TvAppTokens.playbackOf(context).accentBright
                    : TvAppTokens.playbackOf(context).text,
              ),
            ),
          ),
        ],
      ),
    );
    Widget header(String s) => Padding(
      padding: const EdgeInsets.fromLTRB(6, 14, 6, 8),
      child: Text(
        s,
        style: TvAppTokens.playbackOf(context).ui(
          TvDimens.caption,
          weight: FontWeight.w500,
          color: TvAppTokens.playbackOf(context).mutedDim,
          spacing: 0.5,
        ),
      ),
    );

    final List<String> aLabels = _trackLabels(context, a);
    final List<String> tLabels = _trackLabels(context, t);
    rows.add(header(context.l10n.tvCinemaAudio));
    for (int i = 0; i < a.length; i++) {
      rows.add(row(aLabels[i], a[i].selected, idx++));
    }
    rows.add(header(context.l10n.tvCinemaSubtitles));
    rows.add(row(context.l10n.tvCinemaSubtitlesOff, !textOn, idx++));
    for (int i = 0; i < t.length; i++) {
      rows.add(row(tLabels[i], t[i].selected, idx++));
    }
    return Positioned(
      right: 0,
      top: 0,
      bottom: 0,
      child: Container(
        width: 420,
        padding: const EdgeInsets.fromLTRB(22, 40, 22, 30),
        color: TvAppTokens.playbackOf(context).panel.withValues(alpha: 0.97),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Text(
                context.l10n.tvCinemaAudioSubs,
                style: TvAppTokens.playbackOf(context)
                    .display(28, color: TvAppTokens.playbackOf(context).text),
              ),
              ...rows,
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildError(BuildContext context) => Center(
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 34, vertical: 26),
      decoration: BoxDecoration(
        color: TvAppTokens.playbackOf(context).surface3.withValues(alpha: 0.96),
        borderRadius: BorderRadius.circular(TvTokens.rCard),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Icon(
            Icons.error_outline_rounded,
            color: TvAppTokens.playbackOf(context).live,
            size: 44,
          ),
          const SizedBox(height: 12),
          Text(
            playbackProxyFailureText(context.l10n, _c.proxyFailure) ??
                context.l10n.tvPlaybackImpossible,
            style: TvAppTokens.playbackOf(context)
                .display(28, color: TvAppTokens.playbackOf(context).text),
          ),
          const SizedBox(height: 14),
          if (_pointerTimeline && _fatal)
            TextButton.icon(
              key: const ValueKey<String>('movie-retry-button'),
              onPressed: _retryFailedPlayback,
              icon: const Icon(Icons.refresh_rounded),
              label: Text(context.l10n.buttonRetry),
              style: TextButton.styleFrom(
                foregroundColor: TvAppTokens.playbackOf(context).accentBright,
              ),
            )
          else
            Text(
              context.l10n.tvPlayerFatalHint,
              style: TvAppTokens.playbackOf(context).ui(
                TvDimens.titleS,
                weight: FontWeight.w700,
                color: TvAppTokens.playbackOf(context).accentBright,
              ),
            ),
        ],
      ),
    ),
  );
}

class _PlayerButton extends StatelessWidget {
  const _PlayerButton({
    required this.icon,
    required this.label,
    required this.focused,
  });
  final IconData icon;
  final String label;
  final bool focused;

  @override
  Widget build(BuildContext context) {
    final Color fg = focused
        ? TvAppTokens.playbackOf(context).onAccent
        : TvAppTokens.playbackOf(context).text;
    return AnimatedContainer(
      duration: TvDimens.focusAnim,
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 11),
      decoration: BoxDecoration(
        color: focused
            ? TvAppTokens.playbackOf(context).accent
            : TvAppTokens.playbackOf(context).sel.withValues(alpha: 0.85),
        borderRadius: BorderRadius.circular(TvTokens.rButton),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Icon(icon, size: 22, color: fg),
          const SizedBox(width: 8),
          Text(
            label,
            style: TvAppTokens.playbackOf(context)
                .ui(TvDimens.label, weight: FontWeight.w700, color: fg),
          ),
        ],
      ),
    );
  }
}
