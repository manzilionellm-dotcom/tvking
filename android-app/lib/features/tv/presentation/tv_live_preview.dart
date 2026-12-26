// =========================================================
//  tv_live_preview.dart — Aperçu vidéo de la chaîne focalisée (écran Direct)
// =========================================================
//  Petite fenêtre de PRÉ-VISUALISATION à droite de la liste des chaînes,
//  comme sur les lecteurs de box classiques :
//    • moteur : le plugin local `native_video_player` (ExoPlayer/Media3 sur
//      SurfaceView native) — EXACTEMENT le même que le plein écran, donc la
//      même qualité d'image ;
//    • repli : le logo de la chaîne reste affiché tant que la 1re image n'est
//      pas rendue, et si le flux échoue on reste sur le logo (jamais de cadre
//      noir vide).
//
//  RÈGLE DE FLUIDITÉ (25/09/2026, sourcée — doc Flutter « platform views ») :
//  une vue native en Hybrid Composition « fusionne les threads raster et
//  plateforme, ce qui dégrade le FPS de Flutter ». Tant qu'une SurfaceView est
//  dans l'arbre, TOUTE la liste de gauche défile moins bien. Donc :
//    • pendant le défilement, il n'y a AUCUNE vue native dans l'arbre : on
//      affiche le logo (un simple widget Flutter) ;
//    • la vue native (et son ExoPlayer) n'est CRÉÉE que lorsque le focus est
//      resté immobile [debounce] (1,5 s) ; au prochain changement de chaîne
//      elle est DÉTRUITE immédiatement (flux coupé, mémoire rendue) ;
//    • jamais deux lecteurs d'aperçu en même temps.
//  Coût : ~100-300 ms pour recréer le lecteur à chaque arrêt — invisible,
//  puisqu'on n'attend de toute façon 1,5 s. Gain : défilement à pleine
//  fluidité, et zéro décodage vidéo pendant qu'on zappe dans la liste.
// =========================================================
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:native_video_player/native_video_player.dart';
import 'package:native_video_player/playback_lease.dart';

import '../../player/data/image_prefs.dart';
import '../../channels/domain/channel.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_dimens.dart';
import 'tv_playback_quality.dart';

class TvLivePreview extends StatefulWidget {
  const TvLivePreview({
    super.key,
    required this.channel,
    this.debounce = const Duration(milliseconds: 1500),
  });

  /// Aperçu actuellement à l'écran (un seul). Le plein écran l'appelle
  /// AVANT de s'ouvrir : on rend le décodeur et la connexion IPTV, sinon
  /// la chaîne plein écran reste noire ou est refusée (1 seule connexion).
  static _TvLivePreviewState? _active;

  // La vue Flutter peut disparaître avant que le décodeur Android réponde.
  // Le prochain aperçu et le plein écran attendent le même accusé.
  static Future<void>? _nativeRelease;

  static void _releaseController(NativeVideoController controller) {
    final release = controller.releaseNative();
    _nativeRelease = release;
    unawaited(release.whenComplete(() {
      if (identical(_nativeRelease, release)) _nativeRelease = null;
    }));
  }

  static Future<void> releaseActive() async {
    final active = _active;
    if (active != null) {
      active._wanted = false;
      active._cancelPreview();
    }
    await _nativeRelease;
  }

  /// Chaîne à prévisualiser (celle qui a le focus dans la liste).
  final Channel channel;

  /// Temps d'immobilité du focus avant de créer le lecteur d'aperçu.
  final Duration debounce;

  @override
  State<TvLivePreview> createState() => _TvLivePreviewState();
}

class _TvLivePreviewState extends State<TvLivePreview>
    with WidgetsBindingObserver {
  /// Non-null ⇔ la vue native est dans l'arbre (lecteur vivant).
  NativeVideoController? _ctrl;
  Timer? _timer;
  bool _wanted = true;
  bool _hidden = false;

  @override
  void initState() {
    super.initState();
    TvLivePreview._active = this;
    final binding = WidgetsBinding.instance;
    binding.addObserver(this);
    _hidden = _isHidden(binding.lifecycleState);
    _schedule();
  }

  static bool _isHidden(AppLifecycleState? state) =>
      state == AppLifecycleState.hidden ||
      state == AppLifecycleState.paused ||
      state == AppLifecycleState.detached;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Un aperçu n'est ni un lecteur PiP, ni une capture. Sur Home, libérer
    // aussi la connexion en attente, même avec le repli audio Flutter.
    if (_isHidden(state)) {
      _hidden = true;
      _cancelPreview();
    } else if (state == AppLifecycleState.resumed && _hidden) {
      _hidden = false;
      if (identical(TvLivePreview._active, this)) _schedule();
    }
  }

  @override
  void didUpdateWidget(covariant TvLivePreview old) {
    super.didUpdateWidget(old);
    if (old.channel.id != widget.channel.id) {
      _wanted = true;
      _stop(); // coupe et DÉTRUIT le lecteur tout de suite (défilement)
      _schedule();
    }
  }

  void _schedule() {
    _timer?.cancel();
    if (_hidden || !_wanted) return;
    _timer = Timer(widget.debounce, _start);
  }

  void _cancelPreview() {
    _timer?.cancel();
    _timer = null;
    _stop();
  }

  /// Retire la vue native de l'arbre ET rend le décodeur tout de suite.
  /// (Attendre que Flutter détruise la PlatformView laissait le codec
  /// occupé : l'image suivante était noire ou verte.)
  void _stop() {
    final NativeVideoController? c = _ctrl;
    if (c == null) return;
    _ctrl = null;
    TvLivePreview._releaseController(c);
    if (mounted) setState(() {});
    // Le notifier est disposé APRÈS la frame : ListenableBuilder retire
    // son écouteur avant. Le faire avant lève en debug.
    WidgetsBinding.instance.addPostFrameCallback((_) => c.dispose());
  }

  /// Focus immobile depuis [debounce] : on crée UN lecteur pour cette chaîne.
  /// Pas pendant un plein écran : ce second lecteur est la cause du
  /// double son (l'ancien n'était pas encore libéré).
  Future<void> _start() async {
    if (!mounted || _hidden || !_wanted || ForegroundPlayback.locked) return;
    final timer = _timer;
    _stop();
    final release = TvLivePreview._nativeRelease;
    if (release != null) await release;
    // Pendant l'attente, OK, Retour ou un nouveau focus peuvent avoir
    // annulé cette demande. Une seule connexion au bouquet doit rester active.
    if (!mounted ||
        _hidden ||
        !_wanted ||
        !identical(TvLivePreview._active, this) ||
        timer != _timer ||
        ForegroundPlayback.locked) {
      return;
    }
    final String url = widget.channel.streamUrl;
    if (url.isEmpty) return;
    final NativeVideoController created = NativeVideoController(
      initialUrl: url,
    );
    setState(() => _ctrl = created);
    unawaited(
      ImagePrefs.load().then((_) {
        if (!mounted || !identical(_ctrl, created)) return;
        created.setImageEngine(ImagePrefs.engine.wire);
        created.setFrameRateMatch(ImagePrefs.frameRateMatch);
        created.setLightContrast(ImagePrefs.lightContrast);
      }),
    );
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    if (identical(TvLivePreview._active, this)) TvLivePreview._active = null;
    // Enfants déjà démontés (écouteur retiré) : on peut disposer le notifier.
    final c = _ctrl;
    if (c != null) {
      TvLivePreview._releaseController(c);
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final NativeVideoController? c = _ctrl;
    // Rien ne se pilote dans l'aperçu. Sans ça, la vue native (le
    // PlatformViewLink porte un Focus) devenait une cible du D-pad : focus
    // invisible, et Haut/Bas n'en sortaient plus.
    return ExcludeFocus(
      child: ClipRRect(
        borderRadius: BorderRadius.circular(TvTokens.rCard),
        child: ColoredBox(
          color: TvAppTokens.playbackOf(context).bg,
          child: c == null
              // Défilement / attente : AUCUNE vue native, juste le logo.
              ? _LogoFallback(channel: widget.channel)
              : Stack(
                  fit: StackFit.expand,
                  children: <Widget>[
                    // Après Home, Flutter peut n'avoir dessiné aucune frame
                    // entre la libération Android et le nouvel aperçu.
                    NativeVideoView(key: ObjectKey(c), controller: c),
                    // Logo par-dessus tant qu'aucune image n'est rendue (ou en erreur).
                    ListenableBuilder(
                      listenable: c,
                      builder: (BuildContext context, Widget? _) {
                        final bool showLogo = !c.firstFrame || c.hasError;
                        return showLogo
                            ? _LogoFallback(channel: widget.channel)
                            : Align(
                                alignment: AlignmentDirectional.bottomStart,
                                child: Container(
                                  padding: const EdgeInsets.all(
                                    TvDimens.rowGap,
                                  ),
                                  color: TvAppTokens.playbackOf(
                                    context,
                                  ).bg.withValues(alpha: 0.85),
                                  child: TvPlaybackQuality(
                                    quality: c.videoQuality,
                                    compact: true,
                                  ),
                                ),
                              );
                      },
                    ),
                  ],
                ),
        ),
      ),
    );
  }
}

/// Logo centré sur fond sombre (repli visuel de l'aperçu).
class _LogoFallback extends StatelessWidget {
  const _LogoFallback({required this.channel});
  final Channel channel;

  @override
  Widget build(BuildContext context) {
    final String? url = channel.logoUrl;
    return ColoredBox(
      color: TvAppTokens.playbackOf(context).tile,
      child: Center(
        child: (url == null || url.isEmpty)
            ? Icon(
                Icons.live_tv_rounded,
                size: 56,
                color: TvAppTokens.playbackOf(context).mutedDim,
              )
            : Padding(
                padding: const EdgeInsets.all(28),
                child: Image.network(
                  url,
                  fit: BoxFit.contain,
                  // Décodage borné (l'aperçu fait ~470×265 px à l'écran) :
                  // un logo 2000×2000 ne coûte plus 16 Mo de RAM.
                  cacheWidth: 480,
                  errorBuilder: (_, __, ___) => Icon(
                    Icons.live_tv_rounded,
                    size: 56,
                    color: TvAppTokens.playbackOf(context).mutedDim,
                  ),
                ),
              ),
      ),
    );
  }
}
