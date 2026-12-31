import '../../cast/data/cast_platform.dart';
import '../../cast/data/cast_manager.dart';
import '../../profiles/data/active_profile.dart';

// =========================================================
//  tv_player_screen.dart — Lecteur plein écran TV (SurfaceView natif)
// =========================================================
//  Moteur = Media3 / ExoPlayer sur une vraie android.view.SurfaceView, via le
//  plugin local `native_video_player` (Hybrid Composition). PAS media_kit/mpv
//  NI flutter_vlc_player : les deux rendaient la vidéo dans une TEXTURE Flutter
//  et donnaient « son OK / image NOIRE » sur certaines box (trames HEVC
//  décodées par MediaCodec mais jamais affichées). Une SurfaceView native sort
//  la vidéo du chemin texture → l'image passe, comme dans IPTV Smarters & co.
//
//  Réglages stabilité (côté natif, cf. NativeVideoView.kt) :
//    1) décodage vidéo matériel MediaCodec, repli logiciel si l'image
//       échoue, FFmpeg vidéo seulement si le .so le déclare (il ne le
//       fait pas dans cette version : le son FFmpeg, lui, reste) ;
//    2) tampon INCHANGÉ (min 5 s / max 45 s, démarrage 1 s, reprise 2 s) —
//       l'allonger a déjà laissé des chaînes sur le chargement ;
//    3) watchdog 15 s : aucune progression → reconnexion auto (ré-ouvre l'URL).
//       Les événements d'un zap précédent sont ignorés (accusé de génération).
//
//  D-pad : Haut/Bas (ou Ch+/Ch-) = zap, chiffres = n° de chaîne, OK = barre,
//  Back = quitter. Pendant le chargement on affiche le NUMÉRO et le NOM
//  (pas seulement un logo) pour que le zapping reste lisible.
//  Une touche maintenue ne rouvre le flux qu'une fois, à l'arrêt :
//  enchaîner 20 setUrl gelait la box.
// =========================================================
import 'dart:async';
import 'dart:io';

import '../../../core/update/build_flags.dart';
import '../../../core/app/app_platform.dart';
import '../../security/data/parental_controls.dart';
import '../../profiles/data/profile_repository.dart';

import '../desktop/desktop_cast_controls.dart';
import '../data/zuno_pip_service.dart';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/foundation.dart' show defaultTargetPlatform;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:native_video_player/playback_lease.dart';

import '../../player/data/clear_voice_flag.dart';
import '../../player/data/image_prefs.dart';
import '../../player/domain/image_engine.dart';
import '../../player/domain/live_bar_slots.dart';
import '../../player/domain/reconnect_plan.dart';

import '../../../core/app/repair_flags.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../player/presentation/playback_proxy_failure_text.dart';
import 'tv_localized_format.dart';
import 'tv_playback_quality.dart';
import '../../../core/blackbox/black_box.dart';
import '../core/history_policy.dart';
import '../core/tv_activity.dart';
import '../core/tv_back_guard.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_ambient_director.dart';
import '../../channels/data/recently_watched_repository.dart';
import '../../channels/domain/channel.dart';
import '../../epg/data/epg_repository.dart';
import '../../epg/data/catchup_url_builder.dart';
import '../../epg/domain/epg_program.dart';
import '../../epg/domain/replay_choice.dart';
import '../../epg/domain/timeshift_pause.dart';
import '../../followed/data/followed_flag.dart';
import '../../followed/data/followed_log.dart';
import '../../followed/domain/show_lines.dart';
import '../../missed_show/data/missed_flag.dart';
import '../../missed_show/domain/missed_summary.dart';
import '../../missed_show/presentation/missed_notice.dart';
import '../../subtitles/data/subtitle_flag.dart';
import '../../subtitles/domain/subtitle_choice.dart';
import '../../time_picks/data/time_pick_log.dart';
import '../../cinema/domain/cinema_language.dart';
import '../../cinema/data/cinema_downloads.dart';
import '../../player/data/local_stream_relay.dart';
import '../../player/domain/live_fallback.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../playlists/data/favorites_repository.dart';
import '../../recordings/data/recording_repository.dart';
import '../../recordings/domain/recording.dart';
import '../../subscription/data/now_playing.dart';
import '../../subscription/data/playback_health.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_dimens.dart';
import '../core/tv_remote_map.dart';
import '../core/tv_zap.dart';
import '../core/handset_live_recovery.dart';
import 'zuno_handset_navigation.dart';
import '../core/tv_provider_channel_name.dart';
import 'tv_channel_guide_screen.dart';
import 'tv_dvr_timer.dart';
import 'tv_dvr_mobile.dart';
import 'tv_recordings_screen.dart'
    show TvRecordingsScreen, showDvrChoice, confirmDvrCancellation;
import 'tv_shell.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import '../../recordings/data/nova_dvr_storage.dart';
import '../../recordings/data/nova_dvr.dart';
import 'tv_dvr_schedule.dart';
import 'tv_cinema_common.dart';

const _fastZapBuild = kFreeZunoPlayer && bool.fromEnvironment('ZUNO_LAB_FAST_ZAP');
bool get _fastZap => _fastZapBuild &&
    (AppPlatform.isZunoAndroidTv || usesZunoHandsetLayout);

enum _ZapPicture { normal, previous, covered }

class TvPlayerScreen extends StatefulWidget {
  const TvPlayerScreen({
    super.key,
    required this.channels,
    required this.startIndex,
    this.startAtUrl,
    this.previousPlaybackRelease,
  });

  /// Liste pour le zap (Haut/Bas) — généralement la catégorie courante.
  final List<Channel> channels;
  final int startIndex;

  /// Adresse de rattrapage, seulement quand la personne a choisi
  /// « Reprendre depuis le début ». Vide : on ouvre le direct,
  /// comme avant. Un zap revient au direct.
  final String? startAtUrl;
  final Future<void>? previousPlaybackRelease;

  @override
  State<TvPlayerScreen> createState() => _PlayerAccessState();
}

/// Le lecteur possède la liste de zap au moment de son ouverture. Si le
/// profil devient protégé, cette ancienne session doit être démontée, même
/// si Direct a déjà filtré sa propre grille derrière le lecteur.
class _PlayerAccessState extends State<TvPlayerScreen> {
  bool _closed = false;
  late List<Channel> _channels;
  late int _index;

  @override
  void initState() {
    super.initState();
    _channels = widget.channels;
    _index = widget.startIndex;
    if (!kFreeZunoPlayer) return;
    final mode = ParentalControls.instance.kidsMode;
    mode.addListener(_onKidsMode);
    if (!mode.value) return;
    final current = _channels[_index];
    if (current.genre == ChannelGenre.adult) {
      _close();
      return;
    }
    // Le Direct écarte déjà les chaînes qui attendent leur préclassement.
    // Garder la variante sélectionnée par identité évite toute substitution
    // entre deux chaînes homonymes ou partageant le même identifiant EPG.
    _channels = [
      for (final channel in widget.channels)
        if (identical(channel, current) ||
            _knownSafe(channel))
          channel,
    ];
    _index = _channels.indexOf(current);
  }

  static bool _knownSafe(Channel channel) {
    final genre = ChannelPrecompute.cachedGenre(channel);
    return genre != null && genre != ChannelGenre.adult;
  }

  void _onKidsMode() {
    if (!_closed && ParentalControls.instance.kidsMode.value) {
      setState(_close);
    }
  }

  void _close() {
    _closed = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final route = ModalRoute.of(context);
      if (route != null && route.isActive && !route.isFirst) {
        Navigator.of(context).removeRoute(route);
      }
    });
  }

  @override
  void dispose() {
    if (kFreeZunoPlayer) {
      ParentalControls.instance.kidsMode.removeListener(_onKidsMode);
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_closed) {
      return ColoredBox(color: TvAppTokens.playbackOf(context).bg);
    }
    return _TvPlayerSession(
      channels: _channels,
      startIndex: _index,
      startAtUrl: widget.startAtUrl,
      previousPlaybackRelease: widget.previousPlaybackRelease,
    );
  }
}

class _TvPlayerSession extends StatefulWidget {
  const _TvPlayerSession({
    required this.channels,
    required this.startIndex,
    this.startAtUrl,
    this.previousPlaybackRelease,
  });

  final List<Channel> channels;
  final int startIndex;
  final String? startAtUrl;
  final Future<void>? previousPlaybackRelease;

  @override
  State<_TvPlayerSession> createState() => _TvPlayerScreenState();
}

class _TvPlayerScreenState extends State<_TvPlayerSession>
    with WidgetsBindingObserver {
  late final NativeVideoController _controller;
  late final ZunoPipPlayback _pip;

  /// Même instance pendant toute la vie du lecteur. Un zap ne fait
  /// qu'un setState pour le bandeau : reconstruire [NativeVideoView]
  /// recréait le lien de la vue plateforme à chaque touche. Flutter
  /// s'arrête sur la même instance (« same instance of the child
  /// widget »).
  final GlobalKey<_PinnedVideoState> _videoKey = GlobalKey<_PinnedVideoState>();
  late final Widget _stableVideo;
  bool _routePopped = false;
  bool _casting = false;
  final _castProfile = ActiveProfile.instance.id;
  final _castKids = ParentalControls.instance.kidsMode.value;

  // Ne pas se fier à la liste du lecteur après une suppression de chaîne,
  // une suspension ou un changement de profil. Même contrôle sur la reprise.
  bool _mayCast(Channel channel) {
    final url = Uri.tryParse(channel.streamUrl);
    return _casting && !_catchup && channel.isLive &&
        url != null && url.host.isNotEmpty &&
        (url.isScheme('http') || url.isScheme('https')) &&
        !CastManager.zunoSuspended &&
        ActiveProfile.instance.id == _castProfile &&
        ParentalControls.instance.kidsMode.value == _castKids &&
        (!(_castKids || ProfileRepository.instance.activeIsKids) ||
            _PlayerAccessState._knownSafe(channel)) &&
        PlaylistRepository.instance.currentChannels.any((entry) =>
            entry.isLive && CastManager.sameCastSource(entry, channel));
  }

  final GlobalKey<DesktopCastControlsState> _desktopCastKey =
      GlobalKey<DesktopCastControlsState>();
  final FocusNode _focus = FocusNode();

  late int _index = widget.startIndex;
  bool _overlay = true;

  // Index du bouton de la barre actuellement « surligné » au D-pad
  // (-1 = aucun). Permet à N'IMPORTE QUELLE télécommande (simple D-pad, sans
  // pointeur) d'atteindre TOUS les boutons : OK ouvre la barre, Gauche/Droite
  // déplacent le surlignage, OK active. Ordre : 0=Retour 1=Préc 2=Lecture/Pause
  // 3=Suiv 4=REC 5=Favori.
  int _btnFocus = -1;
  int _seenReopen = 0;
  String _shownEngine = 'hardware';
  String? _engineNote;
  bool _followOn = true;
  EpgProgram? _guideProgram;
  bool? _guideFollowed;
  String? get _guideTitle =>
      !_zapHolding && _guideProgram?.channelId == _current.id
          ? _guideProgram?.title
          : null;
  bool get _canFollow =>
      _followOn &&
      _guideFollowed != null &&
      (_guideTitle?.trim().isNotEmpty ?? false);
  bool get _showStart => _missed?.canRewind == true || _catchup;
  bool _canTimeshift = false;
  DateTime? _livePausedAt;
  bool get _showPause => _canTimeshift && !_catchup;
  int? get _pauseBtn => LiveBarSlots.pause(_showPause);
  int? get _followBtn =>
      LiveBarSlots.follow(_canFollow, showPause: _showPause);
  int? get _startBtn => LiveBarSlots.start(
        _showStart,
        showFollow: _canFollow,
        showPause: _showPause,
      );
  MissedSummary? _missed;
  bool _catchup = false;
  int _missedGen = 0;
  bool _subsOn = false;
  bool _subsReady = false;
  String? _textPref;

  /// null = pas encore décidé pour cette chaîne.
  /// -1 = sous-titres coupés. -2 = on n'y touche pas.
  /// >= 0 = index dans les pistes de la langue.
  int? _subsWant;
  List<NativeTrack>? _appliedTracks;
  bool _buffering = true;
  Timer? _hideTimer;
  Timer? _presenceTimer;
  Timer? _numTimer;
  Timer? _watchdog;
  Timer? _toastTimer;
  // Zap maintenu : on change le numéro À L'ÉCRAN tout de suite, et on
  // n'ouvre le flux qu'une fois la télécommande relâchée (~180 ms sans
  // nouvel appui). Un seul setUrl au lieu d'un par répétition de touche.
  final _zapSettle = TvZapCommit<PhysicalKeyboardKey>();
  _ZapPicture _zapPicture = _ZapPicture.normal;
  final _liveRecovery = HandsetLiveRecovery();
  final _playbackClock = Stopwatch()..start();

  bool get _profilePermitsPrevious =>
      ProfileRepository.instance.isReady && SubscriptionState.instance.isLoaded &&
      !ParentalControls.instance.kidsMode.value &&
      !ProfileRepository.instance.activeIsKids &&
      !SubscriptionState.instance.shouldBlockUser;

  bool get _healthyForPreview =>
      _appActive && _focus.hasFocus && !_pip.isInPipMode && !_casting &&
      !_fatal && !_catchup && !_recoverArmed && _recoverAttempts == 0 &&
      !_controller.hasError && !_controller.nativeRetrying &&
      !_controller.engineExhausted && !_controller.isEnded &&
      !_isRecording && !_startingRecording && _livePausedAt == null;

  void _coverPrevious() {
    if (mounted && _zapPicture == _ZapPicture.previous) {
      setState(() => _zapPicture = _ZapPicture.covered);
    }
  }

  void _checkPreviewPermission() {
    if (!_profilePermitsPrevious) _coverPrevious();
  }

  bool _zapHolding = false;
  String _numBuffer = ''; // saisie d'un numéro de chaîne (touches 0-9)
  // Une fois par minute, tant que l'image tourne : on note le
  // programme du guide. Pas à chaque image (ça chaufferait la box).
  Timer? _tasteTimer;

  // ----- Enregistrement -----
  // Quand on enregistre, on fait passer la lecture par le MINI-RELAIS local
  // (LocalStreamRelay) : il ouvre UNE seule connexion vers le serveur IPTV et
  // recopie les octets À LA FOIS vers le lecteur ET vers le fichier .ts. Donc
  // le fournisseur ne voit qu'1 connexion (compatible max_connections=1) et le
  // fichier capture EXACTEMENT ce qui est à l'écran. Hors enregistrement, la
  // lecture reste DIRECTE (le relais n'est pas dans le chemin).
  Recording? _activeRecording;
  Object? _manualDvr;
  Timer? _dvrTimer;
  Timer? _dvrDisk;
  bool _sharedDvr = false;
  bool _heldForDvr = false;
  DvrPlan? get _backgroundDvr => kNovaDvrLab ? NovaDvr.instance.activeFor(_current) : null;
  DateTime? _dvrDeadline;
  bool _choosingDvr = false;
  bool _abortingDvr = false;
  bool _openingNativeRecording = false;
  Future<int>? _nativeStop;
  StreamSubscription<String>? _nativeRecordingEvents;
  bool _startingRecording = false;
  String? _recordingError;
  String? _recordingErrorUrl;
  bool get _isRecording => _activeRecording != null;
  String?
  _relayPlayUrl; // URL locale 127.0.0.1 utilisée pendant l'enregistrement
  String? _toastMsg; // petit message éphémère (sauvegardé / vide / échec)

  // ----- Favoris -----
  // On suit l'ensemble des IDs favoris en direct (le ❤ du lecteur reflète
  // instantanément l'ajout/retrait, et reste à jour au zap).
  StreamSubscription<Set<String>>? _favSub;
  Set<String> _favIds = FavoritesRepository.instance.current;
  bool get _isFavorite => _favIds.contains(_current.id);

  // Anti-gel : on suit la progression réelle (position qui avance).
  DateTime _lastProgress = DateTime.now();
  Duration _lastPos = Duration.zero;
  // App au premier plan ? (Home / multitâche → lecture en pause : le chien de
  // garde ne doit PAS « réparer » une pause voulue, sinon le son repartirait
  // en arrière-plan.)
  bool _appActive = true;
  static const Duration _frozen = Duration(seconds: 15);
  static const Duration _watchEvery = Duration(seconds: 4);
  // Reconnexion BORNÉE (P1-6) : on compte les ré-ouvertures sur la MÊME chaîne.
  // Au-delà de _kMaxRecover sans reprise, on ARRÊTE la boucle (CPU/réseau/chauffe)
  // et on montre une erreur claire + bouton « Réessayer » au lieu de boucler à
  // l'infini sur un flux mort. Remis à zéro dès qu'une image revient (progression)
  // ou au changement de chaîne.
  int _recoverAttempts = 0;
  static const int _kMaxRecover = 5;
  // Délai croissant déjà armé : on n'en pose pas un second
  // (deux setUrl = deux sons, et on annulerait l'attente).
  Timer? _recoverTimer;
  bool _recoverArmed = false;
  bool _fatal = false;
  // True dès qu'une vraie image a été affichée pour la chaîne courante. Si on
  // échoue SANS jamais avoir eu d'image → source vide / bloquée par le
  // fournisseur (≠ coupure réseau d'un flux qui jouait). Remis à false à chaque
  // ouverture (_open).
  bool _everShownFrame = false;

  // SECOURS DU DIRECT (LiveFallback) : si la chaîne ne démarre pas, on essaie
  // les autres formats du même serveur puis la même chaîne dans une autre
  // source. [_playingUrl] = l'adresse réellement ouverte ; [_alts] = la liste
  // des adresses à essayer (calculée au 1er échec seulement).
  late String _playingUrl;
  LiveFallbackUrls? _alts;
  bool _altRemembered = false;

  /// Budget de reconnexion : au moins [_kMaxRecover], et assez pour essayer
  /// chaque adresse de secours une fois (+2 pour les coupures réseau).
  int get _maxRecover {
    final int n = (_alts?.length ?? 1) + 2;
    return n > _kMaxRecover ? n : _kMaxRecover;
  }

  Channel get _current => widget.channels[_index];

  @override
  void initState() {
    super.initState();
    TvActivity.enter();
    BlackBox.instance.info('SCREEN', 'Lecteur ouvert');
    final approval = PlaylistRepository.instance.provisionalXtreamResult(_current);
    if (approval != null) {
      // Une source retirée pendant son import peut déjà jouer. Fermer
      // uniquement ce lecteur, même si un autre écran est passé devant.
      unawaited(approval.then((accepted) {
        if (accepted || !mounted) return;
        final route = ModalRoute.of(context);
        if (route != null && route.isActive) route.navigator?.removeRoute(route);
      }));
    }
    // Halo autour de l'image, selon le genre de la chaîne.
    // Aucun pixel de la vidéo n'est relu ni recoloré.
    TvAmbientDirector.instance.show(_current.genre);
    // Tant que ce plein écran vit, l'aperçu ne crée pas un second lecteur.
    ForegroundPlayback.lock();
    WidgetsBinding.instance.addObserver(this);
    if (kNovaDvrLab) NovaDvr.instance.addListener(_onDvrAccess);
    // Le décodage (MediaCodec matériel + repli logiciel), le tampon réseau et
    // le User-Agent sont gérés côté natif (NativeVideoView.kt). Ici on se
    // contente de piloter l'URL et d'écouter l'état.
    final String? forced = widget.startAtUrl;
    if (forced != null && forced.isNotEmpty) {
      _playingUrl = forced;
      _catchup = true;
      _catchupShown = false;
    } else {
      _playingUrl = LiveFallback.preferred(_current.streamUrl);
    }
    final reserved = kNovaDvrLab && (!NovaDvr.instance.canWatch(_current) || _backgroundDvr != null);
    _controller = NativeVideoController(
      initialUrl: reserved ? null : _playingUrl,
      previousAndroidPlaybackRelease: widget.previousPlaybackRelease,
    );
    // Identique d'un build à l'autre : Flutter ne redessine pas la
    // SurfaceView quand le bandeau ou le numéro de chaîne change.
    _stableVideo = _PinnedVideo(key: _videoKey, controller: _controller);
    _pip = ZunoPipService.instance.acquire(
      onSuspend: _suspendOutside,
      onResume: _resumeInside,
      onModeChanged: () {
        if (_pip.isInPipMode) _coverPrevious();
        _publishVideoAspect();
        if (mounted) setState(() {});
      },
      onVisibilityChanged: (bool visible) {
        _appActive = visible;
        if (!visible) _coverPrevious();
        _lastProgress = DateTime.now();
      },
    );
    unawaited(
      ClearVoiceFlag.load().then((_) {
        if (mounted) _controller.setClearVoice(ClearVoiceFlag.value);
      }),
    );
    ClearVoiceFlag.changes.addListener(_onClearVoice);
    ImagePrefs.changes.addListener(_onImagePrefs);
    unawaited(
      ImagePrefs.load().then((_) {
        if (mounted) _onImagePrefs();
      }),
    );
    // Beaucoup d'abonnements n'autorisent qu'UNE connexion : un
    // téléchargement de film en cours ferait refuser le direct (« le cinéma
    // marche mais pas les chaînes »). On le met en pause le temps du direct,
    // il reprend tout seul en quittant le lecteur.
    unawaited(CinemaDownloads.pauseForLive());
    if (_fastZap) {
      ProfileRepository.instance.addListener(_coverPrevious);
      SubscriptionState.instance.addListener(_checkPreviewPermission);
      ParentalControls.instance.kidsMode.addListener(_checkPreviewPermission);
    }
    _controller.addListener(_onPlayer);
    // Favoris en direct (le ❤ se met à jour tout seul).
    FavoritesRepository.instance.initialize();
    _favSub = FavoritesRepository.instance.favoritesStream.listen((
      Set<String> ids,
    ) {
      if (mounted) setState(() => _favIds = ids);
    });
    _open(reuse: true); // historique / présence pour la 1re chaîne
    unawaited(_prepareSubs());
    subtitlesFlag.changes.addListener(_onSubsFlag);
    // Chien de garde : aucune progression depuis 15 s → reconnexion.
    // (Correctif 29/09/2026 : avant, `_recovering` restait vrai après une 1re
    // tentative ratée → plus AUCUNE reconnexion, roue de chargement à
    // l'infini. Désormais chaque tentative ratée en relance une autre 15 s
    // plus tard, jusqu'au budget, puis l'écran « Réessayer ».)
    _watchdog = Timer.periodic(_watchEvery, (_) {
      if (!_appActive || _casting) {
        _lastProgress = DateTime.now(); // pause voulue : pas un gel
        return;
      }
      // Pause du direct en attente de timeshift : le flux ne progresse
      // plus, ce n'est pas un gel. On ne rouvre pas le direct par-dessus.
      if (_livePausedAt != null && _canTimeshift) {
        _lastProgress = DateTime.now();
        return;
      }
      if (DateTime.now().difference(_lastProgress) > _frozen) {
        _recover();
      }
    });
    _tasteTimer = Timer.periodic(const Duration(seconds: 60), (_) {
      unawaited(_noteTaste());
    });
    unawaited(
      followedFlag.load().then((_) {
        _followOn = followedFlag.value;
        if (mounted) setState(() {});
      }),
    );
    followedFlag.changes.addListener(_onFollowFlag);
    // Garde l'app « en ligne » + chaîne à jour pendant le visionnage.
    _presenceTimer = Timer.periodic(
      const Duration(minutes: 3),
      (_) => SubscriptionState.instance.syncWithBackend(),
    );
  }

  void _onClearVoice() {
    _controller.setClearVoice(ClearVoiceFlag.value);
  }

  void _onImagePrefs() {
    _controller.setImageEngine(ImagePrefs.engine.wire);
    _controller.setFrameRateMatch(ImagePrefs.frameRateMatch);
    _controller.setLightContrast(ImagePrefs.lightContrast);
  }

  // Une mini-fenêtre est encore une image visible. Le pont Android décide
  // quand l'activité est vraiment cachée ; la TV garde son ancien cycle.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (kNovaDvrLab && state == AppLifecycleState.resumed &&
        _dvrDeadline?.isAfter(DateTime.now()) == false) {
      _endManualDvr();
    }
    unawaited(_pip.onLifecycle(state));
  }

  void _suspendOutside(bool forceStop) {
    _coverPrevious();
    _appActive = false;
    _liveRecovery.reset();
    _cancelRecover();
    _zapSettle.cancel();
    if (kNovaDvrLab && !_casting && !_isRecording && !_startingRecording &&
        (_heldForDvr || NovaDvr.instance.plans.any((plan) => plan.pending))) {
      // Le verrou natif de passation empêche onStart de rouvrir l'ancienne
      // chaîne avant le contrôle du quota. Aucun appareil Cast n'est contacté.
      if (!_heldForDvr) {
        _heldForDvr = true;
        unawaited(_holdViewer());
      }
      return;
    }
    if (NativeVideoController.backgroundPauseOnly && !forceStop) {
      _controller.pause();
    } else {
      _controller.suspendForBackground();
    }
  }

  Future<void> _holdViewer() async {
    try {
      await _controller.suspendForCast();
      // Ne rendre la place qu'après confirmation de l'arrêt du flux.
      if (mounted && _heldForDvr && !_appActive) NovaDvr.instance.leave(this);
    } catch (_) {
      if (mounted && !_appActive) _controller.suspendForBackground();
    }
  }

  void _releaseViewer() {
    if (!_heldForDvr || !_appActive || _casting || _routePopped) return;
    _heldForDvr = false;
    unawaited(_controller.resumeAfterCast().catchError((Object _) {
      if (mounted && _appActive && !_casting) _recover();
    }));
  }

  void _resumeInside() {
    _appActive = true;
    _lastProgress = DateTime.now();
    if (_zapHolding) {
      _zapHolding = false;
      _open();
      return;
    }
    if (_heldForDvr) {
      // Vérifier le nombre de connexions et choisir le relais de la capture
      // avant de libérer la vue Android. En cas de conflit, attendre la fin.
      if (!_casting) _manualRetry();
      return;
    }
    if (NativeVideoController.backgroundPauseOnly) {
      _controller.play();
    } else {
      _controller.resumeFromBackground();
    }
  }

  void _updatePip() => _pip.update(
    playing: _controller.isPlaying,
    casting: _casting,
    width: _controller.videoWidth,
    height: _controller.videoHeight,
  );

  @override
  void dispose() {
    if (kNovaDvrLab) {
      NovaDvr.instance.removeListener(_onDvrAccess);
      NovaDvr.instance.leave(this);
      _releaseDvr();
    }
    _pip.dispose();
    TvActivity.leave();
    TvAmbientDirector.instance.clear();
    WidgetsBinding.instance.removeObserver(this);
    // On quitte sur cette chaîne : si une image a été vue, elle compte
    // (même sans les 20 s), sinon rien n'est écrit.
    _historyTimer?.cancel();
    if (!_zapHolding &&
        HistoryPolicy.recordOnExit(
          frameShown: _everShownFrame,
          alreadyRecorded: _historyRecorded == _current.id,
          immediate: RepairFlags.historyOnOpen,
        )) {
      _recordHistory(_current.id);
    }
    _hideTimer?.cancel();
    _presenceTimer?.cancel();
    _numTimer?.cancel();
    _watchdog?.cancel();
    _tasteTimer?.cancel();
    _toastTimer?.cancel();
    _zapSettle.cancel();
    _cancelRecover();
    _favSub?.cancel();
    // Si on quitte le lecteur en plein enregistrement : on finalise proprement
    // (arrêt du relais + clôture en base), sans toucher au controller détruit.
    Future<int>? closingNative;
    final rec = _activeRecording;
    _activeRecording = null;
    if (rec != null) {
      final close = _stopCapture(rec);
      if (rec.filePath.endsWith('.mp4')) closingNative = close;
      unawaited(close.then<void>((bytes) async {
        await RecordingRepository.instance.finishRecording(rec, expectedBytes: bytes);
      }).catchError((Object error) {
        BlackBox.instance.warn('REC', 'clôture interrompue (${error.runtimeType})');
      }));
    } else if (_openingNativeRecording) {
      closingNative = _stopNativeCapture();
    } else {
      closingNative = _nativeStop;
    }
    if (_fastZap) {
      ProfileRepository.instance.removeListener(_coverPrevious);
      SubscriptionState.instance.removeListener(_checkPreviewPermission);
      ParentalControls.instance.kidsMode.removeListener(_checkPreviewPermission);
    }
    _controller.removeListener(_onPlayer);
    subtitlesFlag.changes.removeListener(_onSubsFlag);
    ClearVoiceFlag.changes.removeListener(_onClearVoice);
    ImagePrefs.changes.removeListener(_onImagePrefs);
    followedFlag.changes.removeListener(_onFollowFlag);
    NowPlaying.instance.clear();
    PlaybackHealth.instance.stop();
    SubscriptionState.instance.syncWithBackend(); // on ne regarde plus rien
    if (closingNative == null) {
      _controller.dispose();
    } else {
      unawaited(closingNative.then<void>((_) => _controller.dispose(),
          onError: (Object _, StackTrace __) => _controller.dispose()));
    }
    ForegroundPlayback.unlock();
    unawaited(CinemaDownloads.resumeAfterLive());
    _focus.dispose();
    super.dispose();
  }

  // Écoute l'état du lecteur natif : progression (anti-gel), buffering (logo),
  // erreurs.
  /// Le format de l'image (16:9, ou le vrai ratio en mini-fenêtre)
  /// vit dans [_PinnedVideo]. Le setState du zap ne le reconstruit pas.
  void _publishVideoAspect() {
    final double aspect =
        _pip.isInPipMode &&
            _controller.videoWidth > 0 &&
            _controller.videoHeight > 0
        ? _controller.videoWidth / _controller.videoHeight
        : 16 / 9;
    _videoKey.currentState?.setAspect(aspect);
  }

  void _onPlayer() {
    _publishVideoAspect();
    _updatePip();
    // Pendant un zap maintenu, le flux encore ouvert n'est PAS la chaîne
    // affichée. On ignore ses erreurs / sa première image, sinon l'écran
    // croirait que la mauvaise chaîne est prête et lancerait une
    // reconnexion inutile.
    if (_zapPicture != _ZapPicture.normal) {
      if (!_healthyForPreview || !_profilePermitsPrevious ||
          _controller.reopenCount != _seenReopen ||
          (_zapHolding && (_controller.isBuffering || _controller.holdFrame))) {
        _coverPrevious();
      }
      if (!_zapHolding && _controller.hasRenderedCurrentSource &&
          !_controller.holdFrame && !_controller.hasError) {
        setState(() => _zapPicture = _ZapPicture.normal);
      }
    }
    if (_zapHolding) return;
    if (usesZunoHandsetLayout && _liveRecovery.observe(
      now: _playbackClock.elapsed,
      live: _current.isLive && _appActive && !_casting && !_catchup &&
          !_fatal && !_recoverArmed && !_isRecording && !_startingRecording &&
          _livePausedAt == null && !_controller.hasError && !_controller.isEnded &&
          !_controller.nativeRetrying,
      rendered: _controller.hasRenderedCurrentSource,
      buffering: _controller.isBuffering,
      playing: _controller.isPlaying,
    )) {
      unawaited(_controller.returnToLiveDefaultIfBehind());
    }
    if (_controller.proxyNeedsUserAction) {
      if (!_fatal) _showFatal();
      return;
    }
    // Replay : l'archive n'a JAMAIS montré d'image et le lecteur est déjà
    // en échec ou en train de réessayer → elle n'existe pas chez le
    // fournisseur. Avant, on attendait la fin de tous les essais (environ
    // 50 s d'écran figé, sans un mot) avant de revenir au direct.
    if (_catchup) {
      if (_controller.firstFrame) {
        _catchupShown = true;
      } else if (!_catchupShown &&
          (_controller.hasError || _controller.nativeRetrying) &&
          _leaveCatchupForLive('archive introuvable')) {
        _flash(context.l10n.tvCatchupUnavailable);
        return;
      }
    }
    if (_controller.reopenCount != _seenReopen) {
      _seenReopen = _controller.reopenCount;
      _lastProgress = DateTime.now();
    }
    if (_controller.engineExhausted) {
      if (!_fatal && mounted) {
        setState(() {
          _fatal = true;
          _buffering = false;
        });
      }
      return;
    }
    if (_controller.imageEngineWire != _shownEngine && mounted) {
      setState(() => _shownEngine = _controller.imageEngineWire);
    }
    if (_controller.engineRejectedFfmpeg && _engineNote == null && mounted) {
      setState(() {
        _engineNote = context.l10n.tvFfmpegKeepDecoder;
      });
    }
    // Progression réelle → « pas gelé ». La lecture est repartie : on remet à
    // zéro le budget de reconnexion (et on lève un éventuel état d'erreur).
    final bool progressed = ReconnectPlan.madePlaybackProgress(
      previous: _lastPos,
      current: _controller.position,
      playing: _controller.isPlaying,
      buffering: _controller.isBuffering,
      hasError: _controller.hasError,
    );
    // On recale la mesure même après un retour à zéro, sans effacer les
    // échecs. La prochaine vraie avancée pourra alors être reconnue.
    _lastPos = _controller.position;
    if (progressed) {
      _lastProgress = DateTime.now();
      _recoverAttempts = 0;
      _cancelRecover();
      if (_fatal && mounted) setState(() => _fatal = false);
      // Une adresse de SECOURS joue : on retient le format pour ce serveur
      // (les chaînes suivantes s'ouvriront directement comme ça).
      if (!_altRemembered && _playingUrl != _current.streamUrl) {
        _altRemembered = true;
        LiveFallback.remember(_current.streamUrl, _playingUrl);
        BlackBox.instance.info(
          'PLAYER',
          'secours du direct OK (adresse ${(_alts?.index ?? 0) + 1}/${_alts?.length ?? 1})',
        );
      }
    }
    // Une vraie image a été dessinée → la source envoie bien de la vidéo.
    if (_controller.firstFrame) _everShownFrame = true;
    // Logo tant qu'on bufferise OU que la 1re trame n'est pas encore dessinée
    // (au zap, firstFrame est remis à false → logo jusqu'à l'image suivante).
    // Panneau opaque seulement s'il n'y a pas d'image à garder.
    // holdFrame = le natif montre la dernière image : un panneau
    // par-dessus ferait un écran noir le temps de revenir.
    final bool buffering =
        !_controller.holdFrame &&
        (_controller.isBuffering || !_controller.firstFrame);
    if (mounted && buffering != _buffering) {
      setState(() => _buffering = buffering);
    }
    // Qualité de lecture pour le panel : « bloqué » = chargement, erreur ou
    // reconnexion, même quand la dernière image reste affichée (holdFrame).
    PlaybackHealth.instance.mark(
      stalled: _controller.isBuffering ||
          !_controller.firstFrame ||
          _controller.holdFrame ||
          _controller.hasError ||
          _controller.nativeRetrying,
    );
    // Erreur / fin de flux live → reconnexion.
    if (_controller.hasError || _controller.isEnded) {
      if (_livePausedAt != null && _canTimeshift) return;
      // Fin d'une émission rejouée : le fichier est terminé, ce n'est pas
      // une panne. Sans ce retour, la reconnexion rouvrait la même adresse
      // et l'émission repartait du début, en boucle, sans jamais revenir
      // au direct.
      if (_controller.isEnded &&
          !_controller.hasError &&
          _leaveCatchupForLive('émission terminée')) {
        // On le dit : sinon le saut vers le direct ressemble à une panne.
        _flash(context.l10n.tvCatchupEnded);
        return;
      }
      _recover();
    }
    _offerSubtitles();
  }

  void _open({bool reuse = false, bool finishingZap = false}) {
    _liveRecovery.reset();
    if (!finishingZap) _zapPicture = _ZapPicture.normal;
    _lastProgress = DateTime.now();
    _lastPos = Duration.zero;
    _everShownFrame = false; // nouvelle ouverture → pas encore d'image
    // Nouvelle chaîne → budget de reconnexion neuf, on lève tout état d'erreur.
    _recoverAttempts = 0;
    _cancelRecover();
    _alts = null;
    _altRemembered = false;
    if (mounted)
      setState(() {
        _buffering = true;
        _fatal = false;
      });
    _livePausedAt = null;
    _canTimeshift = TimeshiftPause.supports(_current);
    if (kNovaDvrLab) {
      final dvr = NovaDvr.instance;
      if (!dvr.canWatch(_current) || (reuse && _catchup && _backgroundDvr != null)) {
        // Ne pas ouvrir un flux qui ferait dépasser le plafond déclaré.
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _flash(context.l10n.dvrLimit);
        });
        _fatal = true;
        _buffering = false;
        return;
      }
      dvr.watch(this, _current, _shareWithDvr);
      _sharedDvr = false;
    }
    if (!reuse) {
      _relayPlayUrl = null;
      // Nouvelle chaîne → on charge la nouvelle URL dans le MÊME lecteur
      // (dans le format qui a déjà marché sur ce serveur, s'il y en a un).
      _playingUrl = LiveFallback.preferred(_current.streamUrl);
      // Pas de preferredText ici : le direct ne repasse pas par setUrl
      // pour les sous-titres (ça rouvrirait le flux). On choisit la
      // piste ensuite, avec selectTrack, si le flux en a déjà une.
      _catchup = false;
      if (_backgroundDvr == null) {
        _controller.setUrl(_playingUrl);
        _releaseViewer();
      } else {
        unawaited(_shareWithDvr(_current));
      }
      _subsWant = null;
      _appliedTracks = null;
      _loadMissed();
    } else {
      if (_backgroundDvr != null) unawaited(_shareWithDvr(_current));
      _loadMissed();
    }
    // Historique (« Reprendre », dernière chaîne, « À cette heure ») :
    // après 20 s avec une image, ou en quittant le lecteur sur cette
    // chaîne. Une chaîne survolée en zappant ne compte plus.
    // Repli RepairFlags.historyOnOpen : écriture immédiate, comme avant.
    _armHistory();
    NowPlaying.instance.set(_current.cleanName);
    SubscriptionState.instance.syncWithBackend();
    _showOverlayTemporarily();
  }

  // ----- Historique : seulement une chaîne vraiment regardée -----
  Timer? _historyTimer;
  String? _historyRecorded; // chaîne déjà inscrite pour cette ouverture

  void _armHistory() {
    _historyTimer?.cancel();
    _historyRecorded = null;
    final String id = _current.id;
    if (RepairFlags.historyOnOpen) {
      _recordHistory(id);
      return;
    }
    _historyTimer = Timer(HistoryPolicy.dwell, () {
      if (!mounted) return;
      if (HistoryPolicy.recordAfterDwell(
        frameShown: _everShownFrame,
        sameChannel: _current.id == id,
        immediate: RepairFlags.historyOnOpen,
      )) {
        _recordHistory(id);
      }
    });
  }

  void _recordHistory(String id) {
    _historyRecorded = id;
    RecentlyWatchedRepository.instance.record(id);
    // Compteur local « à cette heure ». N'ouvre rien, n'attend pas.
    unawaited(TimePickLog.instance.note(id));
  }

  /// Vrai sur ordinateur, quand il y a plus d'une chaîne à parcourir.
  bool get _mouseZap =>
      widget.channels.length > 1 &&
      (defaultTargetPlatform == TargetPlatform.windows ||
          defaultTargetPlatform == TargetPlatform.macOS ||
          defaultTargetPlatform == TargetPlatform.linux);

  void _zap(int delta, {PhysicalKeyboardKey? releaseKey, bool completedSwipe = false}) {
    final int n = widget.channels.length;
    if (n <= 1) return;
    final next = tvNextZapIndex(_index, delta, n);
    if (kNovaDvrLab && !NovaDvr.instance.canWatch(widget.channels[next])) {
      _flash(context.l10n.dvrLimit);
      return;
    }
    // Tant que l’image de départ manque, une rafale de touches reste groupée.
    final handsetSwipe = usesZunoHandsetLayout && completedSwipe;
    final readyForZap = _fastZap && !_zapHolding &&
        _zapPicture == _ZapPicture.normal && _controller.hasRenderedCurrentSource &&
        !_controller.isBuffering && !_controller.holdFrame;
    final shortPress = readyForZap && (releaseKey != null || handsetSwipe) &&
        _healthyForPreview;
    if (_fastZap) {
      final preview = shortPress && _profilePermitsPrevious &&
          tvMayPreviewZapChannel(_current) && tvMayPreviewZapChannel(widget.channels[next]);
      _zapPicture = preview ? _ZapPicture.previous : _ZapPicture.covered;
    }
    // On ne peut enregistrer qu'1 chaîne à la fois (1 connexion) : changer de
    // chaîne clôt et SAUVEGARDE l'enregistrement en cours.
    if (_isRecording) _finalizeRecording(resumeDirect: false);
    _livePausedAt = null;
    setState(() {
      _index = next;
      _zapHolding = true;
      _canTimeshift = TimeshiftPause.supports(_current);
    });
    _showOverlayTemporarily();
    _cancelRecover();
    _zapSettle.arm(
      const Duration(milliseconds: ReconnectPlan.zapSettleMs),
      () {
        if (!mounted) return;
        _zapHolding = false;
        TvAmbientDirector.instance.show(_current.genre);
        _open(finishingZap: true);
      },
      releaseKey: shortPress ? releaseKey : null,
      // Le geste est déjà terminé. Une nouvelle rafale avant la première
      // image reste groupée sur la dernière chaîne demandée.
      commitNow: readyForZap && handsetSwipe && _appActive && !_casting &&
          !_pip.isInPipMode && !_startingRecording && !_isRecording,
    );
  }

  void _cancelRecover() {
    _recoverTimer?.cancel();
    _recoverTimer = null;
    _recoverArmed = false;
  }

  void _showFatal() {
    PlaybackHealth.instance.mark(stalled: true);
    _cancelRecover();
    if (!mounted) return;
    setState(() {
      _fatal = true;
      _buffering = false;
    });
  }

  bool _bgRefusalNoted = false;

  void _noteBackgroundRefusal() {
    if (_bgRefusalNoted) return;
    _bgRefusalNoted = true;
    BlackBox.instance.info('SON', NativeVideoController.reopenRefusedLine);
  }

  void _recover() {
    if (_livePausedAt != null && _canTimeshift) return;
    if (!_appActive || _casting || _fatal || _zapHolding || _recoverArmed)
      return;
    // Dehors : pas de second flux. Le natif refuse aussi, au cas où.
    if (NativeVideoController.blocksReopenInBackground) {
      _noteBackgroundRefusal();
      return;
    }
    _bgRefusalNoted = false;
    // Le natif attend déjà (1 s, 2 s, 4 s, 8 s). Un setUrl ici
    // annulerait ce délai et préparerait un second flux.
    if (ReconnectPlan.letNativeOwnRetry(_controller.nativeRetrying)) return;
    // BORNE : au-delà, écran « Réessayer ». Plus de boucle infinie.
    if (_recoverAttempts >= _maxRecover) {
      _showFatal();
      return;
    }
    final int next = _recoverAttempts + 1;
    final int delay = ReconnectPlan.delayMs(next);
    _recoverAttempts = next;
    _recoverArmed = true;
    _lastProgress = DateTime.now();
    BlackBox.instance.warn(
      'PLAYER',
      'reconnexion dans ${delay}ms (tentative $next/$_maxRecover)'
          '${_controller.hasError
              ? ' après erreur ExoPlayer'
              : _controller.isEnded
              ? ' après fin de flux'
              : ' après gel 15 s'}',
    );
    _recoverTimer = Timer(Duration(milliseconds: delay), () {
      _recoverTimer = null;
      _recoverArmed = false;
      if (!mounted || !_appActive || _fatal || _zapHolding) return;
      if (NativeVideoController.blocksReopenInBackground) {
        _noteBackgroundRefusal();
        return;
      }
      if (ReconnectPlan.letNativeOwnRetry(_controller.nativeRetrying)) return;
      _reopenAfterFailure();
    });
  }

  /// Ouvre à nouveau, après l'attente. Même adresse si l'image avait
  /// déjà été vue (on garde cette image). Sinon, adresse de secours.
  void _reopenAfterFailure() {
    if (!_appActive) return;
    if (_relayPlayUrl != null) {
      _controller.setUrl(_relayPlayUrl!, keepPicture: _everShownFrame);
      return;
    }
    if (_everShownFrame && _recoverAttempts == 1) {
      _controller.setUrl(_playingUrl, keepPicture: true);
      return;
    }
    // Replay en panne (archive absente, 404…) : les adresses de secours
    // ci-dessous sont celles du DIRECT. Les ouvrir en restant en mode replay
    // montrait le direct avec le bouton « Direct » et sans Pause, et retenait
    // ce format pour tout le serveur. On revient franchement au direct.
    if (_leaveCatchupForLive('archive indisponible')) {
      _flash(context.l10n.tvCatchupUnavailable);
      return;
    }
    final String before = _playingUrl;
    final alts = _alts ??= LiveFallbackUrls(
      _current,
      () => PlaylistRepository.instance.currentChannels,
      deferBackups: usesZunoHandsetLayout,
    );
    _playingUrl = alts.next(_playingUrl);
    if (alts.length > 1) {
      BlackBox.instance.warn(
        'PLAYER',
        'secours du direct : adresse ${alts.index + 1}/${alts.length}',
      );
    }
    final bool same = _playingUrl == before;
    _controller.setUrl(
      _playingUrl,
      keepPicture: !ReconnectPlan.coverWithLoader(
        hadFrame: _everShownFrame,
        sameUrl: same,
      ),
    );
  }

  /// « Réessayer » manuel depuis l'écran d'erreur : on repart d'un budget neuf.
  void _manualRetry() {
    _zapSettle.cancel();
    _zapHolding = false;
    _cancelRecover();
    setState(() {
      _fatal = false;
      _recoverAttempts = 0;
      _buffering = !_everShownFrame;
    });
    if (kNovaDvrLab) {
      final dvr = NovaDvr.instance;
      if (!dvr.canWatch(_current) || (_catchup && _backgroundDvr != null)) {
        _fatal = true;
        _buffering = false;
        _flash(context.l10n.dvrLimit);
        return;
      }
      dvr.watch(this, _current, _shareWithDvr);
    }
    if (_backgroundDvr != null && _relayPlayUrl == null) {
      unawaited(_shareWithDvr(_current));
    } else {
      _controller.setUrl(
        _relayPlayUrl ?? _playingUrl,
        keepPicture: _everShownFrame,
      );
      _releaseViewer();
    }
    _showOverlayTemporarily();
  }

  // ----- Enregistrement (bouton REC / touche média) -----

  Future<bool> _shareWithDvr(Channel channel) async {
    bool current() => mounted && !_routePopped && !_catchup && !_casting &&
        _current.id == channel.id && _current.playlistId == channel.playlistId &&
        _backgroundDvr != null;
    if (!current()) return false;
    final relay = await LocalStreamRelay.instance.playUrlFor(channel.streamUrl.trim());
    if (!current()) return false;
    if (_relayPlayUrl != relay) {
      _relayPlayUrl = relay;
      _sharedDvr = true;
      _controller.setUrl(relay, keepPicture: _everShownFrame);
    }
    _releaseViewer();
    return true;
  }

  void _monitorDisk(Recording rec) {
    if (!kNovaDvrLab) return;
    _dvrDisk?.cancel();
    Future<void> stop(bool removed) async {
      if (!mounted || !identical(rec, _activeRecording)) return;
      await _finalizeRecording(resumeDirect: true, publish: false);
      if (mounted) _flash(removed ? context.l10n.dvrMissingDisk : context.l10n.dvrLowSpace);
    }
    _dvrDisk = NovaDvrStorage.instance.monitor(rec.filePath, () => stop(false),
        onMissing: () => stop(true));
  }

  void _releaseDvr() {
    _dvrDisk?.cancel();
    _dvrDisk = null;
    _dvrTimer?.cancel();
    _dvrTimer = null;
    _dvrDeadline = null;
    final owner = _manualDvr;
    _manualDvr = null;
    if (owner != null) NovaDvr.instance.releaseManual(owner);
  }

  void _onDvrAccess() {
    if (mounted && kNovaDvrLab) {
      if (_heldForDvr && _appActive && !_casting && !_routePopped &&
          !_zapHolding && _fatal && NovaDvr.instance.canWatch(_current) &&
          !(_catchup && _backgroundDvr != null)) {
        _manualRetry();
      }
      if (_sharedDvr && _backgroundDvr == null) {
        _sharedDvr = false;
        _relayPlayUrl = null;
        if (_appActive && !_zapHolding && !_catchup && !_casting && !_routePopped) {
          _controller.setUrl(_playingUrl, keepPicture: _everShownFrame);
        }
      }
      setState(() {});
    }
    if (mounted && _manualDvr != null && !NovaDvr.instance.enabled) {
      _endManualDvr();
    }
  }

  void _endManualDvr() {
    if (_isRecording) {
      unawaited(_finalizeRecording(resumeDirect: true));
    } else if (_startingRecording) {
      _abortingDvr = true;
      if (_openingNativeRecording) unawaited(_stopNativeCapture());
    }
  }

  void _setDvrDeadline(Object owner, DateTime? deadline) {
    _dvrTimer?.cancel();
    _manualDvr = owner;
    _dvrDeadline = deadline;
    if (deadline == null) return;
    _dvrTimer = Timer(deadline.difference(DateTime.now()), () {
      if (mounted && identical(owner, _manualDvr)) _endManualDvr();
    });
  }

  Future<void> _toggleRecording({
    bool immediate = false,
    bool planner = false,
  }) async {
    // Le bouton DVR du téléphone ne doit jamais basculer en REC ni
    // arrêter la capture en cours, même pendant un changement de chaîne.
    if (planner && (!mobileDvr || _catchup || _casting || !_current.isLive)) return;
    if (_startingRecording || _choosingDvr || _zapHolding || _routePopped) return;
    if (!kNovaDvrLab) {
      if (_isRecording) {
        await _finalizeRecording(resumeDirect: true);
      } else {
        await _startRecording();
      }
      if (mounted) _showOverlayTemporarily();
      return;
    }
    final dvr = NovaDvr.instance;
    final channel = _current;
    final url = _playingUrl;
    final before = _activeRecording;
    final program = _guideProgram;
    bool unchanged() => mounted && !_routePopped && !_zapHolding && identical(_activeRecording, before) &&
        _current.id == channel.id && _playingUrl == url;
    _choosingDvr = true;
    _hideTimer?.cancel();
    try {
      if (!planner && !dvr.enabled && before == null) {
        _flash(context.l10n.dvrDisabled);
        return;
      }
      final running = _backgroundDvr;
      if (!planner && running != null) {
        await confirmDvrCancellation(context,dvr,running);
        return;
      }
      final autonomous = kNovaDvrLab && !_catchup && !_casting && channel.isLive;
      final programEnd = !_catchup && program != null &&
          program.channelId == channel.id && program.isLiveAt(DateTime.now())
          ? program.stopDateTime : null;
      final DvrTimerChoice? choice;
      if (mobileDvr && autonomous && (planner || before == null)) {
        // Au toucher, toutes les durées vont au service autonome. Seule
        // l'option explicitement manuelle reste liée à la vie du lecteur.
        final selected = await showMobileDvr(
          context,
          channelName: channel.cleanName,
          programEnd: programEnd,
          recordingsBuilder: planner
              ? (_) => const TvShell(child: TvRecordingsScreen())
              : null,
          canSchedule: dvr.enabled,
        );
        if (!mounted || selected == null || !unchanged() || _casting || _catchup) return;
        // Seule une programmation datée et confirmée peut sortir de ce menu.
        if (planner && (selected.manual || selected.start == null)) return;
        if (!selected.manual) {
          await RecordingRepository.instance.getRecordingsDir();
          if (!mounted || !unchanged() || _casting || _catchup) return;
          final result = await selected.submit(dvr, channel, program);
          if (!mounted || !unchanged()) return;
          final t = context.l10n;
          if (result == DvrResult.saved && selected.start != null) {
            await showMobileScheduleSaved(context, dvr, selected.start!, selected.until!);
          } else {
            _flash(switch(result) {
              DvrResult.saved => '${t.dvrStarting} · ${t.dvrUntil} ${tvTime(context, selected.until!)}',
              DvrResult.notificationsOff => t.dvrNotificationRequired,
              DvrResult.past => t.dvrMobileFuture,
              DvrResult.conflict => selected.start == null ? t.dvrLimit : t.dvrConflict,
              DvrResult.disabled => t.dvrDisabled,
              DvrResult.unavailable => t.dvrUnavailable,
            });
          }
          return;
        }
        choice = const DvrTimerChoice();
      } else {
        if (!mobileDvr && autonomous && before == null && !immediate) {
          final t = context.l10n;
          final action = await showDvrChoice(
            context, title: '${t.dvrLabel} · ${channel.cleanName}', choices: {
              0: t.dvrSchedule,
              1: t.tvGuideBtn,
              2: t.tvMyRecordings,
              3: t.dvrBackground,
              4: '${t.tvRec} · ${t.dvrTimer}',
            });
          if (action == null || !mounted || !unchanged()) return;
          if (action == 0) {
            await scheduleWithRemote(context, dvr, channel);
            return;
          }
          if (action == 1) {
            _openGuide();
            return;
          }
          if (action == 2) {
            await Navigator.of(context).push<void>(
              MaterialPageRoute<void>(
                builder: (_) => const TvShell(child: TvRecordingsScreen()),
              ),
            );
            return;
          }
          choice = action == 3
              ? const DvrTimerChoice(background: true)
              : await showDvrTimer(context, recording: false, programEnd: programEnd);
        } else {
          choice = immediate
            ? DvrTimerChoice(stop: before != null)
            : await showDvrTimer(context, recording: before != null,
                allowBackground: autonomous, deadline: _dvrDeadline, programEnd: programEnd);
        }
      }
      if (choice == null || !unchanged()) return;
      if (choice.stop) {
        await _finalizeRecording(resumeDirect: true);
        return;
      }
      if (choice.background && mounted) {
        final t = context.l10n;
        final end = program != null && program.channelId == channel.id &&
            program.isLiveAt(DateTime.now()) ? program.stopDateTime : null;
        final minutes = await showDvrChoice(context, title:t.dvrBackground,
          description:t.dvrBackgroundHint, choices:{
            if (end != null) 0:t.dvrEndProgram,
            for (final m in [15,30,60,90,120]) m:tvDuration(context,Duration(minutes:m)),
          });
        if (minutes == null || !unchanged()) return;
        final until = minutes == 0 ? end! : DateTime.now().add(Duration(minutes:minutes));
        await RecordingRepository.instance.getRecordingsDir();
        if (!unchanged()) return;
        final result = await dvr.startNow(channel, end != null ? program!.title : channel.cleanName, until);
        if (!mounted) return;
        _flash(switch(result) {
          DvrResult.saved => t.dvrStarting,
          DvrResult.notificationsOff => t.dvrNotificationRequired,
          DvrResult.disabled => t.dvrDisabled,
          DvrResult.conflict => t.dvrLimit,
          _ => t.dvrUnavailable,
        });
        return;
      }
      final owner = _manualDvr ?? Object();
      final result = await dvr.reserveManual(owner, channel, choice.until, onStop: _endManualDvr);
      if (!mounted || !unchanged() || !dvr.enabled) {
        if (result == DvrResult.saved) dvr.releaseManual(owner);
        return;
      }
      if (result != DvrResult.saved) {
        _flash(switch (result) {
          DvrResult.disabled => context.l10n.dvrDisabled,
          DvrResult.conflict => context.l10n.dvrConflict,
          _ => context.l10n.dvrUnavailable,
        });
        return;
      }
      _abortingDvr = false;
      _setDvrDeadline(owner, choice.until);
      if (before == null) {
        try {
          await _startRecording();
        } finally {
          if (!_isRecording && identical(_manualDvr, owner)) _releaseDvr();
        }
      } else {
        setState(() {});
      }
    } catch (error) {
      if (mounted) _flash(_diskMessage(error,context.l10n.dvrUnavailable));
    } finally {
      _choosingDvr = false;
      if (mounted) _showOverlayTemporarily();
    }
  }

  String _diskMessage(Object error, String fallback) => switch (NovaDvrStorage.issue(error)) {
    DvrDiskIssue.lowSpace => context.l10n.dvrLowSpace,
    DvrDiskIssue.missing => context.l10n.dvrMissingDisk,
    null => fallback,
  };

  Future<int> _stopNativeCapture() {
    final events = _nativeRecordingEvents;
    _nativeRecordingEvents = null;
    unawaited(events?.cancel());
    return _nativeStop ??= _controller.stopRecording().catchError((Object _) => 0);
  }

  Future<int> _stopCapture(Recording rec) => rec.filePath.endsWith('.mp4')
      ? _stopNativeCapture()
      : LocalStreamRelay.instance.stopRecording(rec.streamUrl ?? _playingUrl);

  /// Utilise les échantillons de la chaîne déjà ouverte. Une source protégée
  /// ou un échec d'écriture ne doit jamais rouvrir le flux avec un autre moteur.
  Future<String> _startNativeCapture(Channel channel, String realUrl,
      bool Function() current) async {
    final repo = RecordingRepository.instance;
    await _nativeStop;
    if (!current()) return 'failed';
    _nativeStop = null;
    final path = await repo.createFilePath(channelName: channel.cleanName, mp4: true);
    if (!current()) return 'failed';
    final ended = Completer<String>();
    final events = _controller.recordingEnded.listen((reason) {
      if (!ended.isCompleted) ended.complete(reason);
    });
    _nativeRecordingEvents = events;
    _openingNativeRecording = true;
    bool retained = false;
    bool started = false;
    try {
      final result = await _controller.startRecording(path);
      if (result != 'started') return result;
      started = true;
      final rec = await repo.startRecording(channelId: channel.id,
          channelName: channel.cleanName, filePath: path,
          channelLogoUrl: channel.logoUrl, streamUrl: realUrl);
      if (!current()) {
        final bytes = await _stopNativeCapture();
        await repo.finishRecording(rec, expectedBytes: bytes);
        return 'started';
      }
      retained = true;
      setState(() => _activeRecording = rec);
      _monitorDisk(rec);
      _flash(context.l10n.tvRecordingStarted);
      unawaited(ended.future.then((reason) async {
        if (mounted && identical(_activeRecording, rec)) {
          if (reason == 'audio-format-changed') {
            _reportRecordingError(context.l10n.dvrAudioFormatChanged);
            _showOverlayTemporarily();
          }
          await _finalizeRecording(resumeDirect: false,
              publish: reason != 'protected' && reason != 'error');
        }
      }));
      return result;
    } catch (_) {
      if (started) await _stopNativeCapture();
      rethrow;
    } finally {
      _openingNativeRecording = false;
      if (!retained && identical(_nativeRecordingEvents, events)) {
        _nativeRecordingEvents = null;
        await events.cancel();
      }
    }
  }

  void _reportRecordingError(String message) {
    if (!mounted) return;
    setState(() {
      _recordingError = message;
      _recordingErrorUrl = _playingUrl;
      _overlay = true;
    });
  }

  Future<void> _startRecording() async {
    if (_isRecording || _startingRecording) return;
    _hideTimer?.cancel();
    setState(() {
      _startingRecording = true;
      _recordingError = null;
      _recordingErrorUrl = null;
      _overlay = true;
    });
    final channel = _current;
    final realUrl = _playingUrl;
    final relay = LocalStreamRelay.instance;
    final repo = RecordingRepository.instance;
    String? localUrl;
    bool attached = false;
    bool sameSource() => mounted && !_routePopped && channel.id == _current.id && _playingUrl == realUrl;
    bool current() => sameSource() && (!kNovaDvrLab ||
        (!_abortingDvr && NovaDvr.instance.enabled));
    try {
      if (RecordingRepository.publishesToGallery) {
        final result = await _startNativeCapture(channel, realUrl, current);
        if (result == 'started' || !current()) return;
        if (result != 'unsupported') {
          _reportRecordingError(switch (result) {
            'protected' => context.l10n.recordingSourceProtected,
            'no_data' => context.l10n.recordingNoMedia,
            _ => context.l10n.recordingStartUnavailable,
          });
          return;
        }
      }
      final path = await repo.createFilePath(channelName: channel.cleanName);
      localUrl = await relay.playUrlFor(realUrl);
      if (!current()) return;
      _relayPlayUrl = localUrl;
      _controller.setUrl(localUrl);
      attached = await relay.startRecording(realUrl: realUrl, filePath: path);
      if (!attached) {
        if (mounted && sameSource() && _relayPlayUrl == localUrl) {
          _relayPlayUrl = null;
          _controller.setUrl(realUrl);
          _reportRecordingError(context.l10n.recordingStartUnavailable);
        }
        return;
      }
      final closed = relay.recordingResult(realUrl);
      if (RecordingRepository.publishesToGallery) {
        final ready = await relay.firstRecordedData(realUrl).timeout(
            const Duration(seconds: 20), onTimeout: () => relay.recordedBytes(realUrl) > 0);
        if (!ready || !current()) {
          await relay.stopRecording(realUrl);
          if (sameSource() && _relayPlayUrl == localUrl) {
            _relayPlayUrl = null;
            _controller.setUrl(realUrl);
            _reportRecordingError(context.l10n.recordingNoMedia);
          }
          final discarded = File(path);
          if (await discarded.exists() && await discarded.length() == 0) await discarded.delete();
          return;
        }
      }
      final rec = await repo.startRecording(
        channelId: channel.id,
        channelName: channel.cleanName,
        filePath: path,
        channelLogoUrl: channel.logoUrl,
        streamUrl: realUrl,
      );
      if (!mounted || !current() || _relayPlayUrl != localUrl) {
        await relay.stopRecording(realUrl);
        await repo.finishRecording(rec, publish: false);
        if (sameSource() && _relayPlayUrl == localUrl) {
          _relayPlayUrl = null;
          _controller.setUrl(realUrl);
        }
        return;
      }
      setState(() => _activeRecording = rec);
      _monitorDisk(rec);
      _flash(context.l10n.tvRecordingStarted);
      // Un arrêt automatique de la source ou du disque clôt aussi la fiche.
      // Un stop manuel a déjà détaché la fiche avant de fermer le fichier.
      unawaited(closed.then((result) async {
        final completed = result == RelayRecordingResult.completed;
        if (!mounted || !identical(_activeRecording, rec)) return;
        _releaseDvr();
        setState(() => _activeRecording = null);
        if (_relayPlayUrl == localUrl) {
          _relayPlayUrl = null;
          if (current() && _appActive && !_casting && !_zapHolding &&
              !(_livePausedAt != null && _canTimeshift)) {
            _controller.setUrl(realUrl);
          }
        }
        if (completed && current() && RecordingRepository.publishesToGallery) {
          _flash(context.l10n.recordingGallerySaving);
        }
        final saved = await repo.finishRecording(rec,
            publish: completed, waitForGallery: completed);
        if (current() && !_isRecording) {
          if (completed) {
            final size = await File(rec.filePath).length();
            if (current() && !_isRecording) _showRecordingResult(rec, size, saved);
          } else {
            _reportRecordingError(result == RelayRecordingResult.proxyStreamUnavailable
              ? context.l10n.recordingProxyStreamError
              : context.l10n.recordingNoMedia);
          }
        }
      }).catchError((Object error) {
        BlackBox.instance.warn('REC', 'clôture interrompue (${error.runtimeType})');
      }));
    } catch (error) {
      if (attached) await relay.stopRecording(realUrl);
      if (sameSource() && localUrl != null && _relayPlayUrl == localUrl) {
        _relayPlayUrl = null;
        _controller.setUrl(realUrl);
      }
      if (current() && mounted) _reportRecordingError(_diskMessage(error,context.l10n.recordingStartUnavailable));
    } finally {
      if (mounted) setState(() => _startingRecording = false);
    }
  }

  /// Clôt l'enregistrement en cours. [resumeDirect] = on rebascule la lecture
  /// en direct (bouton stop) ; à false quand l'appelant va lui-même rouvrir
  /// une autre source (zap).
  Future<void> _finalizeRecording({required bool resumeDirect, bool publish = true}) async {
    final Recording? rec = _activeRecording;
    if (rec == null) return;
    _releaseDvr();
    // UI immédiate : on n'est plus « en train d'enregistrer ».
    if (mounted) {
      setState(() => _activeRecording = null);
    } else {
      _activeRecording = null;
    }
    _relayPlayUrl = null;
    final String realUrl = rec.streamUrl ?? _playingUrl;
    int bytes = 0;
    bool saved = false;
    bool sameChannel() => mounted && _current.id == rec.channelId && _playingUrl == realUrl && !_isRecording;
    try {
      try {
        bytes = await _stopCapture(rec);
      } finally {
        if (resumeDirect && !rec.filePath.endsWith('.mp4') && sameChannel()) _controller.setUrl(realUrl);
      }
      if (publish && bytes > 0 && sameChannel() && RecordingRepository.publishesToGallery) {
        _flash(context.l10n.recordingGallerySaving);
      }
      saved = await RecordingRepository.instance.finishRecording(rec,
          expectedBytes: bytes, publish: publish, waitForGallery: publish);
      if (!publish) saved = false;
    } catch (_) {
      saved = false;
    }
    if (sameChannel()) _showRecordingResult(rec, bytes, saved);
  }

  void _showRecordingResult(Recording rec, int bytes, bool saved) {
    if (!saved) {
      final status = RecordingRepository.instance.current
          .where((r) => r.id == rec.id).firstOrNull;
      _flash(status?.deviceCopyFailed == true
          ? (kNovaDvrLab ? context.l10n.dvrMobileGalleryFailed
              : context.l10n.recordingExportFailed(status!.deviceCopyStatus!))
          : context.l10n.tvRecordingCloseFailed);
    } else if (bytes == 0) {
      _flash(context.l10n.tvRecordingEmpty);
    } else {
      final row = RecordingRepository.instance.current.where((r) => r.id == rec.id).firstOrNull;
      if (mobileDvr && row?.deviceCopyPending == true) {
        _flash(context.l10n.recordingGallerySaving);
        return;
      }
      _flash(RecordingRepository.publishesToGallery && (!kNovaDvrLab || row?.deviceCopySaved == true)
          ? context.l10n.recordingGallerySaved
          : context.l10n.tvRecordingSaved(_humanSize(bytes)));
    }
  }

  // Petit message éphémère en bas de l'écran (~3 s).
  void _flash(String msg) {
    setState(() => _toastMsg = msg);
    _toastTimer?.cancel();
    _toastTimer = Timer(const Duration(seconds: 3), () {
      if (mounted) setState(() => _toastMsg = null);
    });
  }

  String _humanSize(int bytes) => tvBytes(context, bytes);

  void _showOverlayTemporarily() {
    setState(() => _overlay = true);
    _hideTimer?.cancel();
    if (_startingRecording) return;
    final seconds = _recordingErrorUrl == _playingUrl ? 12 : 6;
    _hideTimer = Timer(Duration(seconds: seconds), () {
      if (mounted)
        setState(() {
          _overlay = false;
          _btnFocus = -1; // on oublie le surlignage quand la barre se masque
        });
    });
  }

  // Affiche/masque la barre (tap sur l'écran tactile). Au masquage on retire
  // le surlignage D-pad.
  void _toggleOverlay() {
    setState(() {
      _overlay = !_overlay;
      if (!_overlay) _btnFocus = -1;
    });
    if (_overlay) _showOverlayTemporarily();
  }

  // OK / centre du D-pad : ouvre la barre (et surligne Lecture/Pause), ou
  // active le bouton surligné si la barre est déjà ouverte.
  void _okPressed() {
    if (!_overlay || _btnFocus < 0) {
      setState(() {
        _overlay = true;
        if (_btnFocus < 0) _btnFocus = _defaultBtn;
      });
      _showOverlayTemporarily();
      return;
    }
    _activateBtn(_btnFocus);
  }

  /// Bouton surligné à l'ouverture de la barre : REC (bouton central) en
  /// direct ; en replay, le bouton « Direct ». L'aide affichée au lancement
  /// d'un replay dit « Droite, puis OK : retour au direct » : avec REC par
  /// défaut, ces deux touches lançaient un enregistrement.
  int get _defaultBtn => _catchup ? (_startBtn ?? 1) : 1;

  /// Entrée en replay : la barre se referme pour que l'aide soit vraie
  /// (Droite la rouvre sur « Direct », OK revient au direct).
  void _closeBarForReplay() {
    _hideTimer?.cancel();
    if (!mounted) return;
    setState(() {
      _overlay = false;
      _btnFocus = -1;
    });
  }

  // Déplace le surlignage Gauche/Droite. Si la barre est masquée, on l'ouvre.
  void _navBtn(int delta) {
    if (!_overlay) {
      setState(() {
        _overlay = true;
        if (_btnFocus < 0) _btnFocus = _defaultBtn;
      });
      _showOverlayTemporarily();
      return;
    }
    setState(() {
      _btnFocus = (_btnFocus < 0 ? _defaultBtn : _btnFocus + delta).clamp(
        0,
        _btnCount(context) - 1,
      );
    });
    _showOverlayTemporarily();
  }

  // Exécute l'action du bouton surligné.
  void _activateBtn(int i) {
    if (_pauseBtn != null && i == _pauseBtn) {
      _togglePlayPause();
      return;
    }
    if (_followBtn != null && i == _followBtn) {
      unawaited(_toggleFollow());
      return;
    }
    if (i == _startBtn) {
      if (_catchup) {
        _backToLive();
      } else {
        _rewindMissed();
      }
      return;
    }
    final int? subs = _subsBtn(context);
    if (subs != null && i == subs) {
      _cycleSubtitles();
      return;
    }
    if (i == _engineBtn(context)) {
      _cycleEngine();
      return;
    }
    switch (i) {
      case 0:
        _openGuide();
        break;
      case 1:
        _toggleRecording();
        break;
      case 2:
        _toggleFavorite();
        break;
    }
  }

  int _engineBtn(BuildContext context) => LiveBarSlots.engine(
        showStart: _showStart,
        showSubs: _subsBtn(context) != null,
        showFollow: _canFollow,
        showPause: _showPause,
      );

  int _btnCount(BuildContext context) => LiveBarSlots.count(
        showStart: _showStart,
        showSubs: _subsBtn(context) != null,
        showFollow: _canFollow,
        showPause: _showPause,
      );

  int? _subsBtn(BuildContext context) {
    if (!_subsOn || !_subsReady) return null;
    if (_userTextTracks(context).isEmpty) return null;
    return LiveBarSlots.subs(
      showStart: _showStart,
      showSubs: true,
      showFollow: _canFollow,
      showPause: _showPause,
    );
  }

  void _cycleEngine() {
    final ImageEngine current = ImageEngine.fromWire(
      _controller.imageEngineWire,
    );
    final EngineStep step = EngineStep.next(
      current,
      ffmpegVideo: _controller.ffmpegVideoReady,
    );
    unawaited(ImagePrefs.setEngine(step.engine));
    _controller.setImageEngine(step.engine.wire);
    setState(() {
      _engineNote = step.ffmpegMissing ? context.l10n.tvFfmpegBoxDecoder : null;
    });
    _showOverlayTemporarily();
  }

  String _engineLabel() {
    switch (ImageEngine.fromWire(_controller.imageEngineWire)) {
      case ImageEngine.software:
        return context.l10n.tvSoftware;
      case ImageEngine.ffmpeg:
        return 'FFmpeg';
      case ImageEngine.hardware:
        return context.l10n.tvHardware;
    }
  }

  List<NativeTrack> _userTextTracks(BuildContext context) {
    final String user = Localizations.localeOf(context).languageCode;
    final List<SubtitleCue> cues = <SubtitleCue>[
      for (final NativeTrack track in _controller.tracks)
        if (!track.isAudio)
          SubtitleCue(
            group: track.group,
            index: track.index,
            language: track.language,
            selected: track.selected,
          ),
    ];
    final List<SubtitleCue> mine = tracksInLanguage(cues, user);
    final List<NativeTrack> out = <NativeTrack>[];
    for (final SubtitleCue cue in mine) {
      for (final NativeTrack track in _controller.tracks) {
        if (!track.isAudio &&
            track.group == cue.group &&
            track.index == cue.index) {
          out.add(track);
          break;
        }
      }
    }
    return out;
  }

  void _onSubsFlag() {
    _subsOn = subtitlesFlag.value;
    if (mounted) setState(() {});
  }

  Future<void> _prepareSubs() async {
    try {
      await subtitlesFlag.load();
      _subsOn = subtitlesFlag.value;
    } catch (_) {
      _subsOn = true;
    }
    try {
      _textPref = await CinemaTrackPrefs.text();
    } catch (_) {
      _textPref = null;
    }
    _subsReady = true;
    if (!mounted) return;
    _offerSubtitles();
    setState(() {});
  }

  /// Choisit une piste DÉJÀ dans le flux. Jamais [setUrl].
  /// On ne le refait pas à chaque image : seulement quand la
  /// liste de pistes change.
  void _offerSubtitles() {
    if (!_subsReady || !_subsOn || !mounted) return;
    final List<NativeTrack> tracks = _controller.tracks;
    if (identical(_appliedTracks, tracks)) return;
    final List<NativeTrack> texts = tracks
        .where((NativeTrack t) => !t.isAudio)
        .toList();
    if (texts.isEmpty) return;
    final List<NativeTrack> mine = _userTextTracks(context);
    if (_subsWant == null) {
      if (_textPref == 'off') {
        _subsWant = -1;
      } else {
        final List<SubtitleCue> cues = <SubtitleCue>[
          for (final NativeTrack track in texts)
            SubtitleCue(
              group: track.group,
              index: track.index,
              language: track.language,
              selected: track.selected,
            ),
        ];
        final SubtitleCue? pick = autoSubtitle(
          tracks: cues,
          userLanguage: Localizations.localeOf(context).languageCode,
          textPref: _textPref,
          enabled: true,
        );
        if (pick == null) {
          _subsWant = -2;
        } else {
          final int at = mine.indexWhere(
            (NativeTrack t) => t.group == pick.group && t.index == pick.index,
          );
          _subsWant = at < 0 ? -2 : at;
        }
      }
    }
    _appliedTracks = tracks;
    final int? want = _subsWant;
    if (want == null || want == -2) return;
    try {
      if (want < 0) {
        if (texts.any((NativeTrack t) => t.selected)) {
          _controller.disableSubtitles();
        }
      } else if (want < mine.length && !mine[want].selected) {
        _controller.selectTrack(mine[want]);
      }
    } catch (_) {
      // Une piste refusée ne doit pas rouvrir la chaîne.
    }
  }

  void _cycleSubtitles() {
    if (!_subsOn) return;
    final List<NativeTrack> mine = _userTextTracks(context);
    if (mine.isEmpty) return;
    final int current = mine.indexWhere((NativeTrack t) => t.selected);
    final int next = nextSubtitleStep(current, mine.length);
    _subsWant = next;
    try {
      if (next < 0) {
        _controller.disableSubtitles();
      } else {
        _controller.selectTrack(mine[next]);
      }
    } catch (_) {}
    _showOverlayTemporarily();
  }

  bool _isCaption(LogicalKeyboardKey k) {
    if (k == LogicalKeyboardKey.keyC) return true;
    // KEYCODE_CAPTIONS (175), plan Android de Flutter.
    const int androidPlane = 0x01100000000;
    const int planeMask = 0x0FF00000000;
    const int captions = 175;
    return (k.keyId & planeMask) == androidPlane &&
        (k.keyId & 0xFFFFFFFF) == captions;
  }

  String _subsLabel(BuildContext context) {
    for (final NativeTrack track in _userTextTracks(context)) {
      if (!track.selected) continue;
      return CinemaLanguage.labelFor(track.language) ??
          context.l10n.tracksSubtitles;
    }
    return context.l10n.tracksSubtitles;
  }

  /// Le guide dit si on arrive en retard. Une erreur de guide
  /// ne change pas l'image : on cache simplement la carte.
  void _loadMissed() {
    final int gen = ++_missedGen;
    final String id = _current.id;
    final Channel channel = _current;
    setState(() {
      _missed = null;
      _guideProgram = null;
      _guideFollowed = null;
    });
    unawaited(() async {
      try {
        final EpgProgram? program = await EpgRepository.instance.currentProgram(
          id,
        );
        if (!mounted || gen != _missedGen || _current.id != id) return;
        // Le bandeau et les commandes utilisent la même lecture du guide.
        setState(() => _guideProgram = program);
        TvAmbientDirector.instance.noteEpg(program?.category);
        final String title = program?.title.trim() ?? '';
        bool followed = false;
        try {
          await followedFlag.load();
          _followOn = followedFlag.value;
          if (title.isNotEmpty && _followOn) {
            await FollowedLog.instance.reload();
            followed = FollowedLog.instance.isFollowing(title, _favIds);
          }
        } catch (_) {}
        if (!mounted || gen != _missedGen || _current.id != id) return;
        MissedSummary? summary;
        try {
          await missedShowFlag.load();
          if (missedShowFlag.value && !_catchup && gen == _missedGen) {
            final bool declared =
                channel.catchupSupported ||
                (channel.catchupSource != null &&
                    channel.catchupSource!.isNotEmpty);
            final String? url = declared && program != null
                ? CatchupUrlBuilder.build(channel: channel, program: program)
                : null;
            summary = missedFromGuide(
              program: program,
              now: DateTime.now(),
              catchupDeclared: declared,
              rewindUrl: url,
            );
          }
        } catch (_) {}
        if (!mounted || gen != _missedGen || _current.id != id) return;
        setState(() {
          _guideFollowed = followed;
          _missed = summary;
        });
      } catch (_) {
        if (mounted && gen == _missedGen) {
          setState(() {
            _missed = null;
            _guideFollowed = null;
          });
        }
      }
    }());
  }

  void _rewindMissed() {
    if (kNovaDvrLab && (_backgroundDvr != null || !NovaDvr.instance.canWatch(_current))) {
      _flash(context.l10n.dvrLimit);
      return;
    }
    final String? url = _missed?.rewindUrl;
    if (url == null || url.isEmpty) return;
    // Une seule connexion par compte : comme au zap, l'enregistrement en
    // cours est clos et SAUVEGARDÉ avant d'ouvrir l'archive. Sinon le relais
    // gardait le direct pendant que le lecteur ouvrait le replay (deux
    // connexions, refusées par les comptes à une seule).
    if (_isRecording) _finalizeRecording(resumeDirect: false);
    try {
      _catchup = true;
      _catchupShown = false;
      _playingUrl = url;
      _controller.setUrl(url);
      _closeBarForReplay();
      _flash(_missedFlash(context));
    } catch (_) {
      _catchup = false;
    }
  }

  /// Rejoue [program] depuis le début dans CE lecteur (choix fait dans le
  /// guide). Même chemin que « depuis le début » : `_catchup` affiche le
  /// bouton de retour au direct.
  void _replayProgram(EpgProgram program) {
    if (kNovaDvrLab && (_backgroundDvr != null || !NovaDvr.instance.canWatch(_current))) {
      _flash(context.l10n.dvrLimit);
      return;
    }
    final String? url =
        ReplayChoice.urlFor(_current, program, DateTime.now());
    if (url == null) return;
    // Même règle qu'au zap : on clôt et on sauvegarde l'enregistrement en
    // cours avant d'ouvrir l'archive (une seule connexion par compte).
    if (_isRecording) _finalizeRecording(resumeDirect: false);
    try {
      _livePausedAt = null;
      _catchup = true;
      _catchupShown = false;
      _playingUrl = url;
      _controller.setUrl(url);
      _closeBarForReplay();
      _flash(_missedFlash(context));
    } catch (_) {
      _catchup = false;
    }
  }

  /// Quitte le replay pour le direct quand l'émission rejouée est finie ou
  /// que son archive ne s'ouvre pas. Rend `false` si on n'était pas en replay
  /// ou si le lecteur ne doit rien rouvrir maintenant (mêmes garde-fous que
  /// [_recover] : arrière-plan, Cast, zap en cours, écran « Réessayer »).
  /// Vrai dès que le replay en cours a montré une image. Tant que c'est
  /// faux, une erreur veut dire « archive introuvable », pas « coupure ».
  bool _catchupShown = false;

  bool _leaveCatchupForLive(String why) {
    if (!_catchup) return false;
    if (!mounted || !_appActive || _casting || _fatal || _zapHolding) {
      return false;
    }
    if (NativeVideoController.blocksReopenInBackground) return false;
    BlackBox.instance.info('PLAYER', 'replay : $why → retour au direct');
    // Budget de reconnexion neuf pour le direct, aucune relance en attente.
    _cancelRecover();
    _recoverAttempts = 0;
    _backToLive();
    return true;
  }

  void _backToLive() {
    _livePausedAt = null;
    _catchup = false;
    _liveRecovery.reset();
    _playingUrl = LiveFallback.preferred(_current.streamUrl);
    _controller.setUrl(_playingUrl);
    _showOverlayTemporarily();
  }

  String _missedFlash(BuildContext context) {
    return context.l10n.tvCatchupHelp;
  }

  // Ouvre le GUIDE de la chaîne en cours : émission actuelle + « à suivre »,
  // avec possibilité de poser une ALARME (rappel) sur un programme.
  void _openGuide() {
    // Si l'utilisateur tient encore Haut/Bas, on ouvre d'abord la chaîne
    // affichée : le guide et l'image doivent parler de la même chaîne.
    if (_zapSettle.isActive) {
      _zapSettle.cancel();
      _zapHolding = false;
      _open();
    }
    unawaited(
      Navigator.of(context)
          .push(
            MaterialPageRoute<EpgProgram>(
              builder: (_) => TvChannelGuideScreen(
                channel: _current,
                currentSummary: _missed,
              ),
            ),
          )
          .then((EpgProgram? chosen) {
            // Au retour, le focus clavier était parti avec la route du guide.
            if (!mounted) return;
            _focus.requestFocus();
            // Émission passée choisie dans le guide (pastille REPLAY).
            if (chosen != null) _replayProgram(chosen);
          }),
    );
    _showOverlayTemporarily();
  }

  // Lecture/pause (touche média OU bouton tactile). setState pour rafraîchir
  // l'icône ▶/⏸ des contrôles tactiles.
  void _togglePlayPause() {
    if (_desktopCastKey.currentState?.ownsSession == true) {
      unawaited(_desktopCastKey.currentState!.togglePause());
      return;
    }
    if (_controller.isPlaying) {
      // On retient l'heure murale. Tant que le tampon (45 s) suffit,
      // Lecture reprend ce flux. Plus longtemps, et seulement si le
      // fournisseur a un catch-up, on ouvrira le timeshift.
      _liveRecovery.keepDelayedPosition();
      _livePausedAt = DateTime.now();
      _lastProgress = _livePausedAt!;
      _controller.pause();
    } else {
      final DateTime? pausedAt = _livePausedAt;
      _livePausedAt = null;
      // Pendant un enregistrement, on ne passe PAS par le timeshift : il
      // ouvrirait une deuxième connexion (refusée par les comptes à une
      // seule) ou couperait l'enregistrement. Lecture reprend le flux en
      // cours ; l'enregistrement continue.
      final String? shift = pausedAt == null || _isRecording || _backgroundDvr != null
          ? null
          : TimeshiftPause.resumeUrl(
              channel: _current,
              pausedAt: pausedAt,
              resumedAt: DateTime.now(),
              live: _current.isLive,
              alreadyTimeshift: _catchup,
            );
      if (shift != null) {
        _catchup = true;
      _catchupShown = false;
        _playingUrl = shift;
        _controller.setUrl(shift);
        _flash(context.l10n.tvCatchupHelp);
      } else {
        _controller.play();
        if (_controller.hasError || _controller.isEnded) _recover();
      }
    }
    _showOverlayTemporarily();
    setState(() {});
  }

  // Ajoute / retire la chaîne courante des favoris (bouton ❤ / touche F).
  void _toggleFavorite() {
    final bool wasFav = _isFavorite;
    FavoritesRepository.instance.toggle(_current.id);
    _flash(
      wasFav
          ? context.l10n.tvRemovedFromFavorites
          : context.l10n.tvAddedToFavorites,
    );
    _showOverlayTemporarily();
  }

  void _onFollowFlag() {
    _followOn = followedFlag.value;
    if (mounted) setState(() {});
  }

  /// Une minute d'image, pas plus souvent. On ne compte pas
  /// un rattrapage (le guide dirait le programme du DIRECT,
  /// qui n'est pas celui qu'on regarde).
  Future<void> _noteTaste() async {
    if (!mounted || !_appActive || !_everShownFrame || _fatal || _zapHolding) {
      return;
    }
    if (_catchup || !_controller.isPlaying) return;
    final String id = _current.id;
    final bool fav = _favIds.contains(id);
    try {
      await followedFlag.load();
      if (!followedFlag.value || !mounted || _current.id != id) return;
      final EpgProgram? program = await EpgRepository.instance.currentProgram(
        id,
      );
      if (!mounted || _current.id != id || program == null) return;
      final String title = program.title.trim();
      if (title.isEmpty) return;
      await FollowedLog.instance.note(
        title: title,
        channelId: id,
        addMs: 60000,
        channelFavorite: fav,
      );
    } catch (_) {}
  }

  Future<void> _toggleFollow() async {
    final String? title = _guideTitle?.trim();
    if (!_canFollow || title == null || title.isEmpty) return;
    final int gen = _missedGen;
    final bool now = await FollowedLog.instance.togglePin(
      title: title,
      channelId: _current.id,
    );
    if (!mounted || gen != _missedGen || _zapHolding) return;
    final String code = Localizations.localeOf(context).languageCode;
    setState(() => _guideFollowed = now);
    _flash(
      now ? followedWord(code, 'flashOn') : followedWord(code, 'flashOff'),
    );
    _showOverlayTemporarily();
  }

  // ----- Saisie d'un numéro de chaîne (0-9) → zap après ~1,5 s -----
  void _onDigit(int d) {
    if (_numBuffer.length < 4) _numBuffer += '$d';
    _numTimer?.cancel();
    _numTimer = Timer(const Duration(milliseconds: 1500), _jumpNumber);
    setState(() {});
  }

  void _jumpNumber() {
    _zapSettle.cancel();
    _zapHolding = false;
    final int? n = int.tryParse(_numBuffer);
    _numBuffer = '';
    if (n == null || n <= 0) {
      setState(() {});
      return;
    }
    if (!mounted || _routePopped || !_appActive) return;
    final next = (n - 1).clamp(0, widget.channels.length - 1);
    if (kNovaDvrLab && !NovaDvr.instance.canWatch(widget.channels[next])) {
      _flash(context.l10n.dvrLimit);
      return;
    }
    if (_isRecording) unawaited(_finalizeRecording(resumeDirect: false));
    setState(() => _index = next);
    _open();
  }

  /// Retour / avance de 30 s, seulement en rattrapage : le direct
  /// ne garde pas les images déjà jouées.
  void _seekMedia(int seconds) {
    if (!_catchup) {
      _showOverlayTemporarily();
      return;
    }
    final Duration next = _controller.position + Duration(seconds: seconds);
    _controller.seekTo(next < Duration.zero ? Duration.zero : next);
    _showOverlayTemporarily();
  }

  // Télécommandes universelles : toutes les variantes mènent à l'action.
  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is KeyUpEvent && !event.synthesized && _appActive && node.hasFocus &&
        _zapSettle.release(event.physicalKey)) {
      return KeyEventResult.handled;
    }
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    final LogicalKeyboardKey k = event.logicalKey;
    final TvRemoteEvent? remote = readTvRemoteKey(k);

    if (_casting && CastPlatform.isAndroidHandset &&
        remote?.action != TvRemoteAction.back) {
      // Ne pas ouvrir un flux sur le téléphone avec le clavier ni les
      // commandes multimédia Bluetooth pendant le pilotage du téléviseur.
      final cast = _desktopCastKey.currentState;
      if (event is KeyDownEvent) {
        if (remote?.action == TvRemoteAction.playPause) {
          unawaited(cast?.togglePause());
        } else if (remote?.action == TvRemoteAction.play) {
          unawaited(cast?.resume());
        } else if (remote?.action == TvRemoteAction.pause) {
          unawaited(cast?.pause());
        } else if (remote?.action == TvRemoteAction.stop) {
          unawaited(cast?.stop());
        } else {
          return KeyEventResult.ignored;
        }
      }
      return KeyEventResult.handled;
    }

    // ÉCRAN D'ERREUR : OK = Réessayer. Le Retour quitte le lecteur.
    if (_fatal && !_zapHolding && remote?.action == TvRemoteAction.select) {
      _manualRetry();
      return KeyEventResult.handled;
    }

    // BACK, Échap, BUTTON_B, Stop : quitter. markHandled évite que le
    // retour système du même appui ferme aussi l'écran du dessous.
    // Une touche maintenue ne dépile qu'une fois.
    if (remote?.action == TvRemoteAction.back ||
        remote?.action == TvRemoteAction.stop) {
      if (event is KeyDownEvent) {
        TvBackGuard.markHandled();
        Navigator.of(context).maybePop();
      }
      return KeyEventResult.handled;
    }

    if (remote?.action == TvRemoteAction.digit && remote!.digit != null) {
      _onDigit(remote.digit!);
      return KeyEventResult.handled;
    }

    if (remote?.action == TvRemoteAction.up ||
        remote?.action == TvRemoteAction.channelUp ||
        remote?.action == TvRemoteAction.pageUp) {
      _zap(-1, releaseKey: event is KeyDownEvent ? event.physicalKey : null);
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.down ||
        remote?.action == TvRemoteAction.channelDown ||
        remote?.action == TvRemoteAction.pageDown) {
      _zap(1, releaseKey: event is KeyDownEvent ? event.physicalKey : null);
      return KeyEventResult.handled;
    }

    // Un autre bouton doit rendre la barre visible dès son premier appui.
    _coverPrevious();
    if (remote?.action == TvRemoteAction.left) {
      _navBtn(-1);
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.right) {
      _navBtn(1);
      return KeyEventResult.handled;
    }

    if (remote?.action == TvRemoteAction.playPause) {
      _togglePlayPause();
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.play) {
      if (!_controller.isPlaying) _togglePlayPause();
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.pause) {
      if (_controller.isPlaying) _togglePlayPause();
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.rewind) {
      _seekMedia(-30);
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.fastForward) {
      _seekMedia(30);
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.guide) {
      if (event is KeyDownEvent) _openGuide();
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.info ||
        remote?.action == TvRemoteAction.menu) {
      if (event is KeyDownEvent) _toggleOverlay();
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.mediaRecord || k == LogicalKeyboardKey.keyR) {
      if (event is KeyDownEvent) _toggleRecording(immediate: true);
      return KeyEventResult.handled;
    }
    if (k == LogicalKeyboardKey.keyF) {
      _toggleFavorite();
      return KeyEventResult.handled;
    }
    if (event is KeyDownEvent && _isCaption(k)) {
      _cycleSubtitles();
      return KeyEventResult.handled;
    }
    if (remote?.action == TvRemoteAction.select) {
      _okPressed();
      return KeyEventResult.handled;
    }
    _showOverlayTemporarily();
    return KeyEventResult.ignored;
  }

  @override
  Widget build(BuildContext context) {
    final remote = _casting && CastPlatform.isAndroidHandset;
    final previous = _zapPicture == _ZapPicture.previous &&
        (_zapHolding || _controller.holdFrame);
    final awaitingZapImage = _zapPicture != _ZapPicture.normal &&
        (_zapHolding || _controller.holdFrame || !_controller.firstFrame);
    // Material TRANSPARENT obligatoire : le lecteur est poussé comme route
    // SÉPARÉE (hors de TvShell). Sans Material ancêtre, Flutter dessine tout
    // texte avec son style d'ERREUR (police machine à écrire + double
    // soulignement jaune) — c'était le rendu vu sur la box pour « Guide /
    // REC / Favori » et le bandeau de chaîne. Aucun autre changement visuel :
    // les styles TvTokens prévus s'appliquent enfin.
    return Material(
      type: MaterialType.transparency,
      child: PopScope(
        canPop: true,
        onPopInvokedWithResult: (bool didPop, Object? result) {
          if (!didPop) return;
          _routePopped = true;
          _numTimer?.cancel();
          _zapSettle.cancel();
          _cancelRecover();
        },
        child: Focus(
          focusNode: _focus,
          autofocus: true,
          onKeyEvent: _onKey,
          onFocusChange: (focused) {
            if (!focused) {
              _zapSettle.forgetRelease();
              _coverPrevious();
            }
          },
          // TACTILE (TV/tablette à écran tactile) : tap = affiche/masque la
          // barre ; glissé vertical = zap. Les boutons de la barre captent leur
          // propre tap (ils gagnent l'arène des gestes) avant ce fond.
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: remote ? null : _toggleOverlay,
            onVerticalDragEnd: remote ? null : (DragEndDetails d) {
              // Même un geste commencé juste avant le transfert ne zappe pas.
              if (_casting && CastPlatform.isAndroidHandset) return;
              final double v = d.primaryVelocity ?? 0;
              if (v < -250) {
                _zap(1, completedSwipe: true); // glissé vers le HAUT → chaîne suivante
              } else if (v > 250) {
                _zap(-1, completedSwipe: true); // glissé vers le BAS → chaîne précédente
              }
            },
            child: ColoredBox(
              color: Colors.black,
              child: Stack(
                fit: StackFit.expand,
                children: <Widget>[
                  // Vidéo SurfaceView. Même instance à chaque zap : le
                  // setState de la barre ne recrée pas la vue native.
                  _stableVideo,
                  // Le temps que l'image arrive (ou qu'on lâche Haut/Bas), on dit
                  // QUELLE chaîne est visée. Un logo seul ne permettait pas de
                  // zapper « à l'aveugle » sans se perdre.
                  // Carton opaque SEULEMENT tant qu'aucune image de CETTE
                  // chaîne n'a été vue (ou pendant un zap, pour lire le
                  // nom). Le remettre à chaque tampon recouvrait l'image
                  // déjà à l'écran : écran noir, le son continuait.
                  if (!_pip.isInPipMode &&
                      !_casting &&
                      (_zapHolding || (!_fatal &&
                          (awaitingZapImage || (_buffering && !_everShownFrame)))))
                    if (previous) _compactZapNotice() else _loadingCard(),
                  if (!_pip.isInPipMode && _missed != null)
                    Align(
                      alignment: Alignment.topCenter,
                      child: MissedNotice(
                        key: ValueKey<int>(_missedGen),
                        summary: _missed!,
                        suppressed: _catchup || _zapHolding,
                      ),
                    ),
                  // Écran d'ERREUR : la reconnexion automatique a été épuisée.
                  // On ARRÊTE de boucler. OK réessaie, Haut/Bas change de chaîne,
                  // Retour quitte. Masqué pendant un zap : la personne est déjà
                  // en train d'en choisir une autre. Le texte (chaîne coupée ou
                  // chaîne vide) reste celui des traductions, lisible à 3 m.
                  if (!_pip.isInPipMode && !_casting && _fatal && !_zapHolding)
                    _errorCard(),
                  // Panneau de lecture (façon YouTube / Netflix) : glisse depuis le
                  // bas + fondu, masqué automatiquement après 5 s. Contient l'info
                  // chaîne + tous les contrôles (dont REC et ❤ en bas).
                  if (!previous) Align(
                    alignment: Alignment.bottomCenter,
                    // L'opacité de la barre appelle saveLayer. On isole
                    // ce calque pour qu'il ne repeigne pas le reste.
                    // https://docs.flutter.dev/perf/best-practices
                    child: RepaintBoundary(
                      child: AnimatedSlide(
                        offset: _overlay && !_pip.isInPipMode
                            ? Offset.zero
                            : const Offset(0, 0.28),
                        duration: TvDimens.focusAnim,
                        curve: Curves.easeOutCubic,
                        child: AnimatedOpacity(
                          opacity: _overlay && !_pip.isInPipMode ? 1 : 0,
                          duration: TvDimens.focusAnim,
                          child: IgnorePointer(
                            ignoring: !_overlay || _pip.isInPipMode,
                            child: _ControlsBar(
                              channel: _current,
                              guideTitle: _guideTitle,
                              qualityController: _casting ? null : _controller,
                              index: _index,
                              total: widget.channels.length,
                              isRecording: _isRecording || _backgroundDvr != null,
                              startingRecording: _startingRecording,
                              recordingError: _recordingErrorUrl == _playingUrl ? _recordingError : null,
                              isFavorite: _isFavorite,
                              focusedIndex: _btnFocus,
                              onGuide: _openGuide,
                              onRecord: _toggleRecording,
                              onDvr: mobileDvr && _current.isLive && !_catchup && !_casting
                                  ? () => _toggleRecording(planner: true)
                                  : null,
                              onFavorite: _toggleFavorite,
                              onPause: _showPause ? _togglePlayPause : null,
                              pauseIndex: _pauseBtn,
                              onFollow: _canFollow
                                  ? () => unawaited(_toggleFollow())
                                  : null,
                              followLabel: followedWord(
                                Localizations.localeOf(context).languageCode,
                                _guideFollowed == true ? 'following' : 'follow',
                              ),
                              followOn: _guideFollowed == true,
                              followIndex: _followBtn,
                              onStart: _showStart
                                  ? () => _activateBtn(_startBtn ?? 3)
                                  : null,
                              startIndex: _startBtn,
                              startLabel: _catchup
                                  ? context.l10n.tvNavLive
                                  : context.l10n.tvFromStart,
                              onSubtitles: _subsBtn(context) == null
                                  ? null
                                  : _cycleSubtitles,
                              subsIndex: _subsBtn(context),
                              subtitlesLabel: _subsLabel(context),
                              subtitlesOn: _userTextTracks(context)
                                  .any((NativeTrack t) => t.selected),
                              onEngine: _cycleEngine,
                              engineLabel: _engineLabel(),
                              engineFocused: _btnFocus == _engineBtn(context),
                              engineNote: _engineNote,
                              // Ordinateur : tout le monde n'a pas un écran
                              // tactile ni l'habitude des flèches du clavier.
                              onPrevChannel: _mouseZap ? () => _zap(-1) : null,
                              onNextChannel: _mouseZap ? () => _zap(1) : null,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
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
                          live: _current.isLive && !_catchup,
                          channels: widget.channels,
                          initialChannel: _current,
                          mayCast: _mayCast,
                          controller: _controller,
                          streamUrl: _playingUrl,
                          title: _current.name,
                          imageUrl: _current.logoUrl,
                          onHandoffChanged: (bool active) {
                            if (!mounted) return;
                            _cancelRecover();
                            _lastProgress = DateTime.now();
                            if (active) {
                              _coverPrevious();
                              if (CastPlatform.isAndroidHandset) {
                                _numTimer?.cancel();
                                _numBuffer = '';
                                _zapSettle.cancel();
                                _zapHolding = false;
                              }
                            }
                            setState(() => _casting = active);
                            _updatePip();
                          },
                        ),
                      ),
                    ),
                  // Numéro saisi à la télécommande (coin haut-droit).
                  if (!_pip.isInPipMode && _numBuffer.isNotEmpty)
                    Positioned(
                      top: TvDimens.safeV + 8,
                      right: TvDimens.safeH,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 20,
                          vertical: 10,
                        ),
                        decoration: BoxDecoration(
                          color: Colors.black.withValues(alpha: 0.7),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: Colors.white24),
                        ),
                        child: Text(
                          _numBuffer,
                          style: const TextStyle(
                            fontSize: 44,
                            fontWeight: FontWeight.w800,
                            color: Colors.white,
                            letterSpacing: 4,
                          ),
                        ),
                      ),
                    ),
                  // Pastille « ● REC » visible en permanence pendant l'enregistrement
                  // (même quand la barre est masquée).
                  if (!_pip.isInPipMode && (_isRecording || _backgroundDvr != null))
                    Positioned(
                      top: TvDimens.safeV + 8,
                      left: TvDimens.safeH,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 7,
                        ),
                        decoration: BoxDecoration(
                          color: Colors.black.withValues(alpha: 0.6),
                          borderRadius: BorderRadius.circular(100),
                          border: Border.all(
                            color: TvAppTokens.playbackOf(context).live,
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Icon(
                              Icons.fiber_manual_record_rounded,
                              color: TvAppTokens.playbackOf(context).live,
                              size: 16,
                            ),
                            const SizedBox(width: 8),
                            Text(
                              _backgroundDvr != null
                                  ? (_backgroundDvr!.status == DvrStatus.starting ? context.l10n.dvrStarting :
                                    '${context.l10n.tvRec} · ${tvTime(context, DateTime.fromMillisecondsSinceEpoch(_backgroundDvr!.endMs))}')
                                  : _dvrDeadline == null ? context.l10n.tvRec
                                  : '${context.l10n.tvRec} · ${tvTime(context, _dvrDeadline!)}',
                              style: TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w800,
                                letterSpacing: 2,
                                color: TvAppTokens.playbackOf(context).text,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  // Message éphémère (sauvegardé / vide / échec).
                  if (!_pip.isInPipMode && _toastMsg != null)
                    Positioned(
                      left: 0,
                      right: 0,
                      bottom: TvDimens.safeV + 120,
                      child: Center(
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 22,
                            vertical: 12,
                          ),
                          decoration: BoxDecoration(
                            color: Colors.black.withValues(alpha: 0.78),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: Colors.white24),
                          ),
                          child: Text(
                            _toastMsg!,
                            style: TextStyle(
                              fontSize: 18,
                              fontWeight: FontWeight.w700,
                              color: TvAppTokens.playbackOf(context).text,
                            ),
                          ),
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

  Widget _compactZapNotice() {
    final tokens = TvAppTokens.playbackOf(context);
    final name = tvProviderChannelName(_current, context.l10n.tvVoiceKindChannel);
    return PositionedDirectional(
      top: TvDimens.safeV,
      start: TvDimens.safeH,
      child: IgnorePointer(
        child: Container(
          key: const ValueKey('zuno-zap-previous'),
          constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .45),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
          decoration: BoxDecoration(color: tokens.bg, borderRadius: BorderRadius.circular(8)),
          child: Text(
            '${context.l10n.tvPlayerLoading} ${_index + 1} · $name',
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: tokens.ui(TvDimens.label, color: tokens.text),
          ),
        ),
      ),
    );
  }

  /// Carte de chargement : numéro géant + nom + consigne de zap.
  /// Lisible à 3 m, et elle suit la chaîne AFFICHÉE même si le flux
  /// n'est pas encore ouvert (zap maintenu).
  Widget _loadingCard() {
    final Channel c = _current;
    return ColoredBox(
      color: TvAppTokens.playbackOf(context).bg,
      child: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 48),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(
                '${_index + 1}',
                style: TvAppTokens.playbackOf(context).display(
                  TvDimens.displayL,
                  color: TvAppTokens.playbackOf(context).accentBright,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                c.cleanName,
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TvAppTokens.playbackOf(context).display(
                  TvDimens.headline,
                  color: TvAppTokens.playbackOf(context).text,
                ),
              ),
              if (_isFavorite) ...<Widget>[
                const SizedBox(height: 8),
                Icon(
                  Icons.favorite_rounded,
                  color: TvAppTokens.playbackOf(context).accent,
                  size: 22,
                ),
              ],
              const SizedBox(height: 22),
              SizedBox(
                width: 36,
                height: 36,
                child: CircularProgressIndicator(
                  strokeWidth: 3,
                  color: TvAppTokens.playbackOf(context).accent,
                ),
              ),
              const SizedBox(height: 16),
              Text(
                context.l10n.tvPlayerLoading,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.body,
                  color: TvAppTokens.playbackOf(context).muted,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                context.l10n.tvZapHint,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.label,
                  color: TvAppTokens.playbackOf(context).mutedDim,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  /// Erreur claire : ce qui s'est passé, et les trois touches utiles.
  Widget _errorCard() {
    return ColoredBox(
      color: TvAppTokens.playbackOf(context).bg,
      child: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 48),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Icon(
                Icons.error_outline_rounded,
                color: TvAppTokens.playbackOf(context).accentBright,
                size: 56,
              ),
              const SizedBox(height: 12),
              Text(
                '${_index + 1}',
                style: TvAppTokens.playbackOf(context).display(
                  TvDimens.displayM,
                  color: TvAppTokens.playbackOf(context).accentBright,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                _current.cleanName,
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TvAppTokens.playbackOf(context).display(
                  TvDimens.title,
                  color: TvAppTokens.playbackOf(context).text,
                ),
              ),
              const SizedBox(height: 10),
              Text(
                playbackProxyFailureText(context.l10n, _controller.proxyFailure) ??
                    (_everShownFrame
                    ? context.l10n.tvPlayerFatalDown
                    : context.l10n.tvPlayerFatalEmpty),
                textAlign: TextAlign.center,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.body,
                  color: TvAppTokens.playbackOf(context).muted,
                ),
              ),
              const SizedBox(height: 20),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 22,
                  vertical: 12,
                ),
                decoration: BoxDecoration(
                  color: TvAppTokens.playbackOf(context).sel,
                  borderRadius: BorderRadius.circular(TvTokens.rButton),
                  border: Border.all(
                    color: TvAppTokens.playbackOf(context).accent,
                    width: TvDimens.focusOutline,
                  ),
                ),
                child: Text(
                  context.l10n.tvPlayerFatalHint,
                  style: TvAppTokens.playbackOf(context).ui(
                    TvDimens.titleS,
                    weight: FontWeight.w700,
                    color: TvAppTokens.playbackOf(context).accentBright,
                  ),
                ),
              ),
              const SizedBox(height: 10),
              Text(
                context.l10n.tvPlayerFatalNav,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.label,
                  color: TvAppTokens.playbackOf(context).muted,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// SurfaceView tenue hors du setState du zap.
///
/// Le parent garde cette instance dans un champ. Quand il se
/// reconstruit, Flutter compare l'identité du widget et ne
/// descend pas : la vue native n'est pas recréée.
/// https://docs.flutter.dev/perf/best-practices
class _PinnedVideo extends StatefulWidget {
  const _PinnedVideo({super.key, required this.controller});

  final NativeVideoController controller;

  @override
  State<_PinnedVideo> createState() => _PinnedVideoState();
}

class _PinnedVideoState extends State<_PinnedVideo> {
  double _aspect = 16 / 9;

  void setAspect(double aspect) {
    if (!mounted || aspect == _aspect) return;
    setState(() => _aspect = aspect);
  }

  @override
  Widget build(BuildContext context) {
    return RepaintBoundary(
      child: Center(
        child: AspectRatio(
          aspectRatio: _aspect,
          child: NativeVideoView(controller: widget.controller),
        ),
      ),
    );
  }
}

/// Panneau de lecture moderne (façon YouTube / Netflix) : dégradé sombre en
/// bas, infos chaîne (logo + nom + DIRECT + n° de chaîne) puis une rangée de
/// commandes « verre » animées. À droite (« en bas ») : REC et ❤ favori.
/// Boutons NON focusables → le D-pad zappe directement (Haut/Bas) ; ils
/// servent au doigt (tablette / TV tactile) et de repères visuels.
class _ControlsBar extends StatelessWidget {
  const _ControlsBar({
    required this.channel,
    required this.guideTitle,
    this.qualityController,
    required this.index,
    required this.total,
    required this.isRecording,
    required this.startingRecording,
    required this.recordingError,
    required this.isFavorite,
    required this.focusedIndex,
    required this.onGuide,
    required this.onRecord,
    this.onDvr,
    required this.onFavorite,
    this.onPause,
    this.pauseIndex,
    this.onFollow,
    this.followLabel,
    this.followOn = false,
    this.followIndex,
    this.onStart,
    this.startLabel,
    this.startIndex,
    this.onSubtitles,
    this.subtitlesLabel,
    this.subsIndex,
    this.subtitlesOn = false,
    this.onEngine,
    this.engineLabel,
    this.engineFocused = false,
    this.engineNote,
    this.onPrevChannel,
    this.onNextChannel,
  });

  final Channel channel;
  final String? guideTitle;
  final NativeVideoController? qualityController;
  final int index;
  final int total;
  final bool isRecording;
  final bool startingRecording;
  final String? recordingError;
  final bool isFavorite;

  /// Index du bouton surligné au D-pad (-1 = aucun). 0=Guide 1=REC 2=Favori.
  final int focusedIndex;
  final VoidCallback onGuide;
  final VoidCallback onRecord;
  final VoidCallback? onDvr;
  final VoidCallback onFavorite;

  /// Pause du direct, seulement si le fournisseur a un timeshift.
  final VoidCallback? onPause;
  final int? pauseIndex;

  /// Bouton « Suivre », seulement si le guide a un titre.
  final VoidCallback? onFollow;
  final String? followLabel;
  final bool followOn;
  final int? followIndex;

  /// Bouton début / retour au direct, seulement si le guide a une vidéo.
  final VoidCallback? onStart;
  final String? startLabel;
  final int? startIndex;

  /// Sous-titres déjà dans le flux, dans la langue de l'app.
  final VoidCallback? onSubtitles;
  final String? subtitlesLabel;
  final int? subsIndex;
  final bool subtitlesOn;

  /// Dernier bouton : moteur d'image (matériel / logiciel / FFmpeg).
  final VoidCallback? onEngine;
  final String? engineLabel;
  final bool engineFocused;
  final String? engineNote;

  /// Chaîne précédente / suivante À LA SOURIS (ordinateur). Sur une TV,
  /// c'est Haut/Bas de la télécommande : ces deux boutons n'y sont pas, et
  /// ils ne comptent pas dans le surlignage au D-pad (focusedIndex).
  final VoidCallback? onPrevChannel;
  final VoidCallback? onNextChannel;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: EdgeInsets.fromLTRB(
        TvDimens.safeH,
        44,
        TvDimens.safeH,
        TvDimens.safeV + 14,
      ),
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.bottomCenter,
          end: Alignment.topCenter,
          colors: <Color>[Color(0xF2000000), Color(0x00000000)],
        ),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          // ---- Ligne info chaîne ----
          Row(
            children: <Widget>[
              _logo(context),
              const SizedBox(width: 16),
              Expanded(child: _info(context)),
              const SizedBox(width: 12),
              _channelNumber(context),
            ],
          ),
          if (qualityController != null) ...<Widget>[
            const SizedBox(height: TvDimens.rowGap),
            Align(
              alignment: AlignmentDirectional.centerStart,
              // Le direct ne reconstruit pas toute sa barre sur chaque
              // événement : seules ces mesures suivent le notifier.
              child: ListenableBuilder(
                listenable: qualityController!,
                builder: (context, _) =>
                    TvPlaybackQuality(quality: qualityController!.videoQuality),
              ),
            ),
          ],
          if (engineNote != null && engineNote!.isNotEmpty) ...<Widget>[
            const SizedBox(height: 10),
            Text(
              engineNote!,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: TvDimens.label,
                color: TvAppTokens.playbackOf(context).accentBright,
              ),
            ),
          ],
          const SizedBox(height: 18),
          // ---- Commandes du direct : Guide, REC, Favori ----
          // Pause n'est là que si le fournisseur a un timeshift : sinon
          // une pause ne fait que figer le tampon, puis le direct reprend
          // au bord. Pas d'avance/retour image (tampon arrière à 0).
          _touchControls(Row(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              if (onPrevChannel != null) ...<Widget>[
                _CtrlButton(
                  icon: Icons.skip_previous_rounded,
                  label: context.l10n.tvPrevChannel,
                  onTap: onPrevChannel!,
                  focused: false,
                ),
                const SizedBox(width: 34),
              ],
              // Sur téléphone, les trois actions tiennent dès 320 dp,
              // avant les commandes que l'on peut faire défiler au doigt.
              SizedBox(
                width: onDvr == null ? null : 62,
                child: _CtrlButton(
                  icon: Icons.calendar_month_rounded,
                  label: context.l10n.tvGuideBtn,
                  singleLineLabel: onDvr != null,
                  onTap: onGuide,
                  focused: focusedIndex == 0,
                ),
              ),
              SizedBox(width: onDvr == null ? 34 : TvDimens.cardRadius),
              TvRecordingButton(
                active: isRecording,
                starting: startingRecording,
                failed: recordingError != null,
                focused: focusedIndex == 1,
                onPressed: onRecord,
                planner: kNovaDvrLab && !mobileDvr && channel.isLive,
              ),
              if (onDvr != null) ...[
                const SizedBox(width: TvDimens.cardRadius),
                _plannerButton(context, onDvr!),
              ],
              const SizedBox(width: 34),
              _CtrlButton(
                icon: isFavorite
                    ? Icons.favorite_rounded
                    : Icons.favorite_border_rounded,
                label: context.l10n.tvFavoriteBtn,
                onTap: onFavorite,
                accent: TvAppTokens.playbackOf(context).accent,
                active: isFavorite,
                focused: focusedIndex == 2,
              ),
              if (onPause != null && qualityController != null) ...<Widget>[
                const SizedBox(width: 34),
                ListenableBuilder(
                  listenable: qualityController!,
                  builder: (BuildContext context, Widget? _) {
                    final bool playing = qualityController!.isPlaying;
                    return _CtrlButton(
                      icon: playing
                          ? Icons.pause_rounded
                          : Icons.play_arrow_rounded,
                      label: playing
                          ? context.l10n.playerPause
                          : context.l10n.playerPlay,
                      onTap: onPause!,
                      focused: focusedIndex == pauseIndex,
                    );
                  },
                ),
              ],
              if (onFollow != null) ...<Widget>[
                const SizedBox(width: 34),
                _CtrlButton(
                  icon: followOn
                      ? Icons.bookmark_added_rounded
                      : Icons.bookmark_border_rounded,
                  label: followLabel ?? context.l10n.tvFollow,
                  onTap: onFollow!,
                  accent: TvAppTokens.playbackOf(context).accent,
                  active: followOn,
                  focused: focusedIndex == followIndex,
                ),
              ],
              if (onStart != null) ...<Widget>[
                const SizedBox(width: 34),
                _CtrlButton(
                  icon: Icons.skip_previous_rounded,
                  label: startLabel ?? context.l10n.tvFromStart,
                  onTap: onStart!,
                  focused: focusedIndex == startIndex,
                ),
              ],
              if (onSubtitles != null) ...<Widget>[
                const SizedBox(width: 34),
                _CtrlButton(
                  icon: Icons.subtitles_rounded,
                  label: subtitlesLabel ?? context.l10n.tracksSubtitles,
                  onTap: onSubtitles!,
                  active: subtitlesOn,
                  focused: focusedIndex == subsIndex,
                ),
              ],
              if (onEngine != null) ...<Widget>[
                const SizedBox(width: 34),
                _CtrlButton(
                  icon: Icons.memory_rounded,
                  label: engineLabel ?? context.l10n.tvPictureEngine,
                  onTap: onEngine!,
                  focused: engineFocused,
                ),
              ],
              if (onNextChannel != null) ...<Widget>[
                const SizedBox(width: 34),
                _CtrlButton(
                  icon: Icons.skip_next_rounded,
                  label: context.l10n.tvNextChannel,
                  onTap: onNextChannel!,
                  focused: false,
                ),
              ],
            ],
          )),
          if (recordingError != null)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Semantics(
                liveRegion: true,
                child: Text(recordingError!,
                    textAlign: TextAlign.center,
                    style: TvAppTokens.playbackOf(context).ui(TvDimens.label)),
              ),
            ),
        ],
      ),
    );
  }

  Widget _plannerButton(BuildContext context, VoidCallback open) {
    // Le canevas TV de 1280 unités peut être réduit de moitié sur mobile.
    // Conserver au moins la cible tactile Material de 48 dp après réduction.
    final view = View.of(context);
    final width = view.physicalSize.width / view.devicePixelRatio;
    final scale = width > 0 ? MediaQuery.sizeOf(context).width / width : 1.0;
    final target = (kMinInteractiveDimension * scale).clamp(62.0, double.infinity);
    return Semantics(
      key: const ValueKey('dvr-phone-planner'),
      label: '${context.l10n.dvrLabel} · ${context.l10n.dvrSchedule}',
      button: true,
      excludeSemantics: true,
      onTap: open,
      child: SizedBox(
        width: target.toDouble(),
        child: FittedBox(
          fit: BoxFit.fitWidth,
          child: SizedBox(
            width: 62,
            child: _CtrlButton(
              icon: Icons.event_available_rounded,
              label: context.l10n.dvrLabel,
              singleLineLabel: true,
              onTap: open,
              active: true,
            ),
          ),
        ),
      ),
    );
  }

  // Sur téléphone, même une barre riche en commandes reste atteignable
  // au doigt sans comprimer le bouton REC ni déborder de l'écran.
  Widget _touchControls(Widget controls) {
    if (!CastPlatform.isAndroidHandset) return controls;
    return LayoutBuilder(builder: (context, constraints) =>
        SingleChildScrollView(scrollDirection: Axis.horizontal,
            child: ConstrainedBox(
                constraints: BoxConstraints(minWidth: constraints.maxWidth),
                child: controls)));
  }

  Widget _logo(BuildContext context) => SizedBox(
    width: 56,
    height: 56,
    child: (channel.logoUrl != null && channel.logoUrl!.isNotEmpty)
        ? CachedNetworkImage(
            imageUrl: channel.logoUrl!,
            fit: BoxFit.contain,
            memCacheWidth: 160,
            fadeInDuration: const Duration(milliseconds: 150),
            placeholder: (_, __) => _initials(context),
            errorWidget: (_, __, ___) => _initials(context),
          )
        : _initials(context),
  );

  Widget _initials(BuildContext context) => Center(
    child: Text(
      channel.initials,
      style: TextStyle(
        fontSize: TvDimens.title,
        fontWeight: FontWeight.w800,
        color: TvAppTokens.playbackOf(context).muted,
      ),
    ),
  );

  Widget _info(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Text(
            channel.cleanName,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TvAppTokens.playbackOf(context).display(
              TvDimens.headline,
              color: TvAppTokens.playbackOf(context).text,
            ),
          ),
          // Programme en cours, sous le nom : le guide sans quitter l'image.
          if (guideTitle?.trim().isNotEmpty ?? false)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                '${context.l10n.tvEpgNow}  ·  $guideTitle',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.label,
                  color: TvAppTokens.playbackOf(context).accentBright,
                ),
              ),
            ),
          const SizedBox(height: 6),
          Row(
            children: <Widget>[
              if (channel.isLive) ...<Widget>[
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
                  decoration: BoxDecoration(
                    color: TvAppTokens.playbackOf(context).live,
                    borderRadius: BorderRadius.circular(5),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      Icon(
                        Icons.fiber_manual_record_rounded,
                        color: TvAppTokens.playbackOf(context).onLive,
                        size: 12,
                      ),
                      const SizedBox(width: 5),
                      Text(
                        context.l10n.tvLiveBadge,
                        style: TvAppTokens.playbackOf(context).ui(
                          TvDimens.caption,
                          weight: FontWeight.w700,
                          height: 1,
                          spacing: 0.5,
                          color: TvAppTokens.playbackOf(context).onLive,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
              ],
              Flexible(
                child: Text(
                  channel.category.trim().isEmpty
                      ? context.l10n.tvOthers
                      : channel.category.trim(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: TvDimens.label,
                    color: TvAppTokens.playbackOf(context).muted,
                  ),
                ),
              ),
            ],
          ),
        ],
      );

  Widget _channelNumber(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: Colors.white24),
        ),
        child: Text(
          '${index + 1} / $total',
          style: TvAppTokens.playbackOf(context).figure(
            TvDimens.label,
            color: TvAppTokens.playbackOf(context).text,
          ),
        ),
      );
}

/// Bouton de commande « verre » avec animation d'appui (scale), façon lecteur
/// moderne. Non focusable : répond au doigt ; le D-pad zappe directement.
/// La commande garde sa cible tactile pendant toute l'acquisition des premières pistes.
class TvRecordingButton extends StatelessWidget {
  const TvRecordingButton({super.key, required this.active, required this.starting,
      required this.failed, required this.focused, required this.onPressed, this.planner = false});

  final bool planner;

  final bool active;
  final bool starting;
  final bool failed;
  final bool focused;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final busy = starting && !active;
    final l = context.l10n;
    final label = active
        ? l.tvStop
        : busy
            ? l.tvRemoteStarting
            : failed
                ? l.buttonRetry
                : planner
                    ? l.dvrLabel
                    : l.tvRec;
    final icon = active ? Icons.stop_rounded : busy ? Icons.hourglass_top_rounded
        : failed ? Icons.refresh_rounded : planner ? Icons.fiber_dvr_rounded : Icons.fiber_manual_record_rounded;
    return Semantics(
      button: true, enabled: !busy, liveRegion: busy, label: label, excludeSemantics: true,
      onTap: busy ? null : onPressed,
      child: SizedBox(
        width: 62,
        child: _CtrlButton(
          icon: icon, label: label, singleLineLabel: true,
          // Absorber les doubles appuis évite aussi de masquer les commandes via le fond.
          onTap: busy ? () {} : onPressed,
          accent: TvAppTokens.playbackOf(context).live, active: active || busy, focused: focused,
        ),
      ),
    );
  }
}

class _CtrlButton extends StatefulWidget {
  const _CtrlButton({
    required this.icon,
    required this.onTap,
    this.label,
    this.singleLineLabel = false,
    this.primary = false,
    this.accent,
    this.active = false,
    this.focused = false,
  });
  final IconData icon;
  final VoidCallback onTap;
  final String? label; // libellé sous le bouton (Guide / REC / Favori)
  final bool singleLineLabel;
  final bool primary;
  final Color? accent; // teinte quand actif (rouge REC / or favori)
  final bool active;
  final bool focused; // surligné au D-pad (n'importe quelle télécommande)

  @override
  State<_CtrlButton> createState() => _CtrlButtonState();
}

class _CtrlButtonState extends State<_CtrlButton> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final double d = widget.primary ? 76 : 62;
    final Color accent =
        widget.accent ?? TvAppTokens.playbackOf(context).accent;
    // Surlignage D-pad = anneau OR épais + halo : visible sur N'IMPORTE quelle
    // télécommande (le repère « où je suis »).
    final Color borderColor = widget.focused
        ? TvAppTokens.playbackOf(context).accent
        : (widget.active ? accent : Colors.white24);
    final Color bg = widget.focused
        ? TvAppTokens.playbackOf(context).accent.withValues(alpha: 0.28)
        : (widget.active
              ? accent.withValues(alpha: 0.22)
              : Colors.black.withValues(alpha: 0.42));
    final Color iconColor = widget.focused
        ? TvAppTokens.playbackOf(context).accent
        : (widget.active ? accent : TvAppTokens.playbackOf(context).text);
    final Color labelColor = widget.focused
        ? TvAppTokens.playbackOf(context).accent
        : (widget.active ? accent : TvAppTokens.playbackOf(context).muted);

    final double scale = _down ? 0.9 : (widget.focused ? 1.12 : 1.0);

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTapDown: (_) => setState(() => _down = true),
      onTapUp: (_) => setState(() => _down = false),
      onTapCancel: () => setState(() => _down = false),
      onTap: widget.onTap,
      child: AnimatedScale(
        scale: scale,
        duration: const Duration(milliseconds: 120),
        curve: Curves.easeOut,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Container(
              width: d,
              height: d,
              decoration: BoxDecoration(
                color: bg,
                shape: BoxShape.circle,
                border: Border.all(
                  color: borderColor,
                  width: widget.focused ? 2 : 1,
                ),
                boxShadow: widget.focused
                    ? <BoxShadow>[
                        BoxShadow(
                          color: TvAppTokens.playbackOf(context).accent
                              .withValues(alpha: 0.45),
                          blurRadius: 24,
                          spreadRadius: -2,
                        ),
                      ]
                    : null,
              ),
              child: Icon(
                widget.icon,
                color: iconColor,
                size: widget.primary ? 42 : 30,
              ),
            ),
            if (widget.label != null) ...<Widget>[
              const SizedBox(height: 7),
              if (widget.singleLineLabel)
                FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(widget.label!, maxLines: 1,
                      style: TvAppTokens.playbackOf(context).ui(TvDimens.caption,
                          weight: FontWeight.w500, color: labelColor)),
                )
              else
              Text(
                widget.label!,
                style: TvAppTokens.playbackOf(context).ui(
                  TvDimens.caption,
                  weight: FontWeight.w500,
                  color: labelColor,
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
