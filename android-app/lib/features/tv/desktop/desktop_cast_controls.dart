// Le sélecteur, la découverte et les transports sont ceux de 7 MOTION.
// Cette petite adaptation relie leur session aux lecteurs Zuno du PC et du téléphone Android.
import 'dart:async';
import '../../cast/data/google_cast_api.dart';
import '../../channels/domain/channel.dart';
import '../../cast/data/cast_url_resolver.dart';
import 'cast_channel_list.dart';
import 'package:flutter/services.dart';
import 'package:flutter/material.dart';
import 'package:native_video_player/native_video_player.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../cast/data/cast_manager.dart';
import '../../cast/data/cast_platform.dart';
import '../../cast/presentation/cast_picker_sheet.dart';
import '../core/tv_dimens.dart';
import '../core/tv_tokens.dart';
import 'media_kit_video_backend.dart';

typedef ZunoCastPicker = Future<void> Function(BuildContext context, {
  required String streamUrl, required String title, String? imageUrl,
});

class DesktopCastControls extends StatefulWidget {
  const DesktopCastControls({super.key, required this.controller,
    required this.streamUrl, required this.title, this.imageUrl,
    this.onHandoffChanged, this.showRemote = false, this.manager, this.picker, this.live,
    this.channels = const [], this.initialChannel, this.mayCast});
  final List<Channel> channels;
  final Channel? initialChannel;
  final bool Function(Channel)? mayCast;
  final bool? live;
  final bool showRemote;
  final NativeVideoController controller;
  final String streamUrl;
  final String title;
  final String? imageUrl;
  final ValueChanged<bool>? onHandoffChanged;
  // Injection pour tester annulation / passation sans récepteur physique.
  final CastManager? manager;
  final ZunoCastPicker? picker;
  @override
  State<DesktopCastControls> createState() => DesktopCastControlsState();
}

class DesktopCastControlsState extends State<DesktopCastControls> {
  late final CastManager _manager = widget.manager ?? CastManager.instance;
  bool _owns = false;
  bool _browse = false;
  bool _failed = false;
  Channel? _sending;
  Channel? _selected;

  // Un ordre automatique au maximum par chaîne. L'identifiant natif évite
  // de rejouer une ancienne chaîne après un changement de session.
  StreamSubscription<CastNativeMediaState>? _media;
  Timer? _stall;
  bool _retried = false;

  void _cancelStall() {
    _stall?.cancel();
    _stall = null;
  }

  void _watchCast(CastNativeMediaState event) {
    if (!mounted || widget.live != true || !_owns || _busy || _retried ||
        event.loadId == null || event.isPaused ||
        event.playerState != CastNativePlayerState.buffering ||
        _manager.state != CastState.casting) {
      _cancelStall();
      return;
    }
    final channel = _selected ?? widget.initialChannel;
    if (channel == null || !_manager.matchesLive(channel) ||
        event.loadId != GoogleCastApi.instance.currentLoadId) {
      _cancelStall();
      return;
    }
    final receiver = _manager.device;
    final revision = _revision;
    _stall ??= Timer(const Duration(seconds: 15), () {
      _stall = null;
      if (!mounted || revision != _revision || _busy || !_owns ||
          _manager.device != receiver || !_manager.matchesLive(channel) ||
          event.loadId != GoogleCastApi.instance.currentLoadId ||
          _manager.state != CastState.casting || widget.live != true ||
          widget.mayCast?.call(channel) != true) {
        return;
      }
      _retried = true;
      unawaited(_sendChannel(channel, automatic: true));
    });
  }

  // La cible peut rester joignable après le refus d'un flux.
  bool get _canSend => _owns && _manager.device != null &&
      (_manager.isCasting || (_failed && _manager.state == CastState.error));

  // Pas de _zap local : seule la session déjà ouverte reçoit le flux.
  Future<void> _sendChannel(Channel channel, {bool automatic = false}) async {
    if (_busy || !_canSend || !channel.isLive ||
        widget.mayCast?.call(channel) != true) {
      return;
    }
    // Même un récepteur très rapide ne doit pas recevoir un second
    // chargement pour le double appui qui suit une sélection réussie.
    if (!automatic && !_failed && _selected != null &&
        _manager.state == CastState.casting &&
        CastManager.sameCastSource(_selected!, channel)) {
      return;
    }
    _cancelStall();
    if (!automatic) _retried = false;
    final receiver = _manager.device;
    final ticket = ++_revision;
    setState(() {
      _busy = true;
      _sending = channel;
    });
    try {
      await _localTail;
      final url = await CastUrlResolver.resolve(channel);
      if (!mounted || ticket != _revision || !_canSend ||
          receiver != _manager.device || widget.mayCast?.call(channel) != true) {
        _failed = true;
        return;
      }
      final sent = await _manager.castChannelOnCurrentSession(
        streamUrl: url, title: channel.name, channelName: channel.cleanName,
        channelGenre: channel.category, imageUrl: channel.logoUrl, channel: channel,
      );
      if (!mounted || ticket != _revision) return;
      if (sent && _manager.isCasting && receiver == _manager.device) {
        _failed = false;
        _selected = channel;
        // Les autres surfaces ne possèdent pas le filtre parental de la
        // route. Ne pas y fournir une liste qui survivrait à ce filtre.
        _manager.setCastPlaylist([channel], channel);
      } else {
        _failed = true;
      }
    } catch (_) {
      _failed = true;
    } finally {
      if (mounted && ticket == _revision) {
        _busy = false;
        _sending = null;
        // Un échec ne doit pas faire repartir le téléphone derrière la liste.
        if (!_failed || _manager.hasActiveSession) _syncSession();
        setState(() {});
      }
    }
  }
  bool _busy = false;
  bool _dead = false;
  bool _pickerPending = false;
  bool _pickerStartedPlayback = false;
  bool _localHandoff = false;
  Future<void> _localTail = Future<void>.value();
  int _revision = 0;
  bool get ownsSession => _owns;

  @override
  void initState() {
    super.initState();
    _manager.addListener(_changed);
    if (CastPlatform.isAndroidHandset && widget.live == true) {
      _media = GoogleCastApi.instance.mediaStateStream.listen(_watchCast);
    }
    if (_manager.hasActiveSession) {
      // Le Cast appartient au moteur partagé, pas à cette route. Un lecteur
      // ouvert pendant sa session ferme son flux local, sans envoyer une
      // nouvelle URL au récepteur. Le natif mémorise ce verrou avant attach.
      _owns = true;
      _localHandoff = true;
      _localTail = _suspendLocal(widget.controller).catchError((Object _) {});
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _localHandoff) widget.onHandoffChanged?.call(true);
      });
    }
  }
  @override
  void didUpdateWidget(DesktopCastControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller && _localHandoff) {
      _localTail = _suspendLocal(widget.controller).catchError((Object _) {});
    }
    if (_owns && !CastPlatform.isAndroidHandset &&
        oldWidget.streamUrl != widget.streamUrl) {
      unawaited(_changeStream());
    }
  }
  void _changed() {
    if (_dead || !mounted) return;
    if (_manager.state != CastState.casting) _cancelStall();
    if (_pickerPending && _manager.isCasting) _pickerStartedPlayback = true;
    if (!_busy && !(_failed && _manager.state == CastState.error)) _syncSession();
    setState(() {});
  }

  void _syncSession() {
    _owns = _manager.hasActiveSession;
    if (!_owns) {
      _retried = false;
      _browse = false;
      _selected = null;
      _failed = false;
    }
    unawaited(_setLocalHandoff(_owns).catchError((Object _) {}));
  }

  Future<void> _setLocalHandoff(bool active) {
    if (_localHandoff == active) return _localTail;
    _localHandoff = active;
    widget.onHandoffChanged?.call(active);
    final NativeVideoController controller = widget.controller;
    // Une reprise devenue périmée ne doit pas rouvrir le téléphone après
    // une reconnexion du récepteur. Les commandes natives gardent leur ordre.
    final Future<void> operation = _localTail.then((_) async {
      if (_dead || !identical(controller, widget.controller)) return;
      if (_localHandoff) {
        await _suspendLocal(controller);
      } else if (_manager.mayResumeLocalAfterCast) {
        await _resumeLocal(controller);
      }
    });
    _localTail = operation.catchError((Object _) {});
    return operation;
  }

  Future<void> _changeStream() async {
    final device = _manager.device;
    if (device == null) return;
    final int ticket = ++_revision;
    _busy = true;
    try {
      await _localTail;
      if (!mounted || ticket != _revision) return;
      await _manager.castTo(device, live:widget.live, streamUrl: widget.streamUrl,
          title: widget.title, imageUrl: widget.imageUrl);
    } catch (_) {
      // Le moteur partagé expose l'issue ; le finally réconcilie le local.
    } finally {
      if (mounted && ticket == _revision) {
        _busy = false;
        _syncSession();
        setState(() {});
      }
    }
  }
  Future<void> _pick() async {
    if (_busy) return;
    final int ticket = ++_revision;
    final String requestedUrl = widget.streamUrl;
    setState(() => _busy = true);
    _pickerPending = true;
    _pickerStartedPlayback = false;
    // Fermer le flux local avant le Cast évite de consommer deux connexions
    // chez les fournisseurs qui n’en autorisent qu’une. Le film garde sa position.
    try {
      await _setLocalHandoff(true);
      if (!mounted || ticket != _revision) return;
      final customPicker = widget.picker;
      if (customPicker == null) {
        await showCastPicker(context, live:widget.live, streamUrl: widget.streamUrl,
            title: widget.title, imageUrl: widget.imageUrl);
      } else {
        await customPicker(context, streamUrl: widget.streamUrl,
            title: widget.title, imageUrl: widget.imageUrl);
      }
      if (!mounted || ticket != _revision) return;
      _owns = _manager.hasActiveSession &&
          (_manager.isCasting || _pickerStartedPlayback);
      if (!_owns) {
        // Fermer le sélecteur pendant une connexion annule aussi celle-ci :
        // une réponse tardive ne doit pas démarrer la TV après le retour au PC.
        await _manager.disconnect();
      } else if (requestedUrl != widget.streamUrl && _manager.device != null) {
        await _manager.castTo(_manager.device!, live:widget.live, streamUrl: widget.streamUrl,
            title: widget.title, imageUrl: widget.imageUrl);
        if (mounted && ticket == _revision) _owns = _manager.hasActiveSession;
      }
    } catch (_) {
      if (mounted && ticket == _revision &&
          !_manager.isCasting && !_pickerStartedPlayback) {
        await _manager.disconnect();
      }
    } finally {
      if (mounted && ticket == _revision) {
        _pickerPending = false;
        _busy = false;
        _syncSession();
        setState(() {});
      }
    }
  }

  Future<void> _suspendLocal(NativeVideoController controller) => CastPlatform.isWindows
      ? MediaKitVideoBackend.suspendForCast(controller)
      : controller.suspendForCast();

  Future<void> _resumeLocal(NativeVideoController controller) async {
    if (CastPlatform.isWindows) {
      MediaKitVideoBackend.resumeAfterCast(controller);
    } else {
      await controller.resumeAfterCast();
    }
  }

  Future<void> togglePause() async {
    _cancelStall();
    if (!_owns || _busy || !_manager.isCasting) return;
    setState(() => _busy = true);
    try {
      if (_manager.state == CastState.paused) { await _manager.resume(); }
      else { await _manager.pause(); }
    } finally {
      if (mounted) {
        _busy = false;
        _syncSession();
        setState(() {});
      }
    }
  }
  Future<void> pause() async {
    _cancelStall();
    if (_owns && !_busy && _manager.state == CastState.casting) await _manager.pause();
  }
  Future<void> resume() async { if (_owns && !_busy && _manager.state == CastState.paused) await _manager.resume(); }
  Future<void> stop() async {
    _cancelStall();
    if (_busy) return;
    ++_revision;
    setState(() => _busy = true);
    try {
      await _manager.disconnect();
    } finally {
      if (mounted) {
        _busy = false;
        _syncSession();
        setState(() {});
      }
    }
  }
  @override
  void dispose() {
    _dead = true; ++_revision;
    _cancelStall();
    unawaited(_media?.cancel());
    _manager.removeListener(_changed);
    // Comme dans 7 MOTION, une session établie survit à la route. Seul un
    // choix encore en attente est annulé : il ne doit pas démarrer plus tard
    // après la fermeture de son sélecteur. Le moteur possède ses relais.
    final bool established = _manager.hasActiveSession &&
        (_manager.isCasting || _pickerStartedPlayback || _owns);
    if (_pickerPending && !established) unawaited(_manager.disconnect());
    super.dispose();
  }
  // La vue native reste montée sous une surface opaque. Ni vignette réseau
  // (second flux), ni capture de la dernière image du programme.
  Future<void> _home() async {
    try {
      await const MethodChannel('com.sevenmotion.zuno/pip').invokeMethod<bool>('castHome');
    } on PlatformException {
      // Ne jamais arrêter le Cast si Android refuse le changement de tâche.
    } on MissingPluginException {
      // Version native trop ancienne.
    }
  }

  Widget _remotePanel(BuildContext context) {
    final t = context.l10n;
    final playing = _manager.isCasting;
    final paused = _manager.state == CastState.paused;
    final device = _manager.device?.displayName;
    final name = _manager.currentTitle?.trim();
    final title = name == null || name.isEmpty
        ? (playing ? t.castInProgressTitle : widget.title) : name;
    final status = _failed ? t.castFailedRetry : playing
        ? (device == null ? t.castInProgressTitle : t.castToDevice(device))
        : (_manager.state == CastState.error ? t.castFailedRetry :
           device == null ? t.castConnecting : t.castSendingTo(device));
    final local = switch (Localizations.localeOf(context).languageCode) {
      'fr' => 'Lecture en pause sur cet appareil',
      'sv' => 'Uppspelningen är pausad på den här enheten',
      'es' => 'Reproducción en pausa en este dispositivo',
      'it' => 'Riproduzione in pausa su questo dispositivo',
      'de' => 'Wiedergabe auf diesem Gerät pausiert',
      'pt' => 'Reprodução pausada neste dispositivo',
      'tr' => 'Bu cihazda oynatma duraklatıldı',
      'ar' => 'تم إيقاف التشغيل مؤقتًا على هذا الجهاز',
      'pl' => 'Odtwarzanie wstrzymane na tym urządzeniu',
      _ => 'Playback paused on this device',
    };
    // Le canevas TV est réduit sur téléphone. Rétablir les dp réels pour
    // le texte et les cibles tactiles, y compris en écran partagé.
    final view = View.of(context);
    final width = view.physicalSize.width / view.devicePixelRatio;
    final scale = width > 0 ? (MediaQuery.sizeOf(context).width / width).clamp(1.0, 6.0) : 1.0;
    Widget button(String text, IconData icon, VoidCallback? action, bool primary) {
      final color = primary ? TvTokens.bg : TvTokens.text;
      return Flexible(child: Tooltip(message: text, child: FilledButton(
        key: ValueKey(primary ? 'cast-remote-play' : 'cast-remote-stop'),
        style: FilledButton.styleFrom(
          backgroundColor: primary ? TvTokens.accentBright : TvTokens.surface3,
          foregroundColor: color,
          disabledBackgroundColor: TvTokens.tile,
          padding: EdgeInsets.symmetric(horizontal: 20 * scale, vertical: 10 * scale),
          minimumSize: Size(64 * scale, 54 * scale),
        ),
        onPressed: action,
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(icon, size: 25 * scale),
          SizedBox(width: 8 * scale),
          Flexible(child: Text(text, maxLines: 1, overflow: TextOverflow.ellipsis,
            style: TvTokens.ui(15 * scale, weight: FontWeight.w700,
              color: action == null ? TvTokens.muted : color))),
        ]),
      )));
    }
    return GestureDetector(
      key: const ValueKey('zuno-cast-remote'),
      behavior: HitTestBehavior.opaque,
      // Un contact hors des commandes ne doit pas mettre le téléviseur en pause.
      onTap: () {},
      child: DecoratedBox(
        decoration: const BoxDecoration(gradient: RadialGradient(
          center: Alignment(0, -0.75), radius: 1.28,
          colors: [TvTokens.sel, TvTokens.panel, TvTokens.bg],
        )),
        child: SafeArea(child: LayoutBuilder(builder: (context, box) {
          final canBrowse = widget.live == true && widget.channels.isNotEmpty;
          if (_browse && canBrowse) {
            return CastChannelList(
              scale: scale, channels: widget.channels,
              current: _failed ? _selected : _manager.currentCastChannel ?? _selected ?? widget.initialChannel,
              status: _sending != null ? t.castConnecting : _failed ? t.castFailedRetry : status,
              sending: _sending, enabled: !_busy && _canSend,
              onSelect: _sendChannel, onHome: _home,
              onClose: () => setState(() => _browse = false),
            );
          }
          final compact = box.maxHeight < (canBrowse ? 345 : 280) * scale;
          return Center(child: SingleChildScrollView(
            padding: EdgeInsets.symmetric(horizontal: 16 * scale, vertical: 8 * scale),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Container(
                constraints: BoxConstraints(maxWidth: 480 * scale),
                padding: EdgeInsets.symmetric(horizontal: 16 * scale, vertical: 8 * scale),
                decoration: BoxDecoration(color: TvTokens.badgeBg,
                  borderRadius: BorderRadius.circular(30 * scale),
                  border: Border.all(color: TvTokens.accent.withValues(alpha: .38))),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  Icon(playing ? Icons.cast_connected : Icons.cast,
                      size: 20 * scale, color: TvTokens.accentBright),
                  SizedBox(width: 9 * scale),
                  Flexible(child: Semantics(liveRegion: true, child: Text(status,
                    overflow: TextOverflow.ellipsis, maxLines: 1,
                    style: TvTokens.ui(15 * scale, weight: FontWeight.w600,
                        color: TvTokens.accentBright)))),
                ]),
              ),
              SizedBox(height: (compact ? 10 : 22) * scale),
              Text(title, maxLines: compact ? 1 : 2, overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
                style: TvTokens.ui((compact ? 22 : 29) * scale, weight: FontWeight.w700)),
              SizedBox(height: 7 * scale),
              Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.phonelink_off_rounded, color: TvTokens.muted, size: 16 * scale),
                SizedBox(width: 7 * scale),
                Flexible(child: Text(local, maxLines: 2, textAlign: TextAlign.center,
                    overflow: TextOverflow.ellipsis,
                    style: TvTokens.ui(14 * scale, color: TvTokens.muted))),
              ]),
              if (_owns) ...[
                if (_manager.relayForegroundOnly)
                  Semantics(liveRegion: true, child: Text(
                    switch (Localizations.localeOf(context).languageCode) {
                      'fr' => 'Garde ZUNO à l’écran. Sans notification, la diffusion s’arrête si tu quittes l’application.',
                      'en' => 'Keep ZUNO on screen. Without notifications, casting stops when you leave the app.',
                      _ => t.dvrServiceUnavailable,
                    },
                    textAlign: TextAlign.center,
                    style: TvTokens.ui(14 * scale, color: TvTokens.accentBright),
                  )),
                SizedBox(height: (compact ? 14 : 26) * scale),
                Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                  IconButton.filledTonal(
                    key: const ValueKey('cast-remote-home'),
                    tooltip: t.navHome,
                    style: IconButton.styleFrom(
                      minimumSize: Size.square(54 * scale),
                      backgroundColor: TvTokens.surface3,
                      foregroundColor: TvTokens.text,
                    ),
                    icon: Icon(Icons.home_rounded, size: 27 * scale),
                    onPressed: _home,
                  ),
                  SizedBox(width: 10 * scale),
                  if (playing) ...[
                    button(paused ? t.buttonResume : t.playerPause,
                      paused ? Icons.play_arrow : Icons.pause, _busy ? null : togglePause, true),
                    SizedBox(width: 12 * scale),
                  ],
                  button(t.castStopTooltip, Icons.stop_circle_outlined, _busy ? null : stop, false),
                ]),
                if (canBrowse) ...[
                  SizedBox(height: 8 * scale),
                  TextButton.icon(
                    key: const ValueKey('cast-channels'),
                    style: TextButton.styleFrom(
                      foregroundColor: TvTokens.accentBright,
                      minimumSize: Size(0, 48 * scale),
                      textStyle: TvTokens.ui(15 * scale, weight: FontWeight.w600),
                    ),
                    icon: Icon(Icons.list_alt_rounded, size: 23 * scale),
                    label: Text(t.channelCount(widget.channels.length)),
                    onPressed: () => setState(() => _browse = true),
                  ),
                ],
              ],
            ]),
          ));
        })),
      ),
    );
  }
  @override
  Widget build(BuildContext context) {
    if (widget.showRemote && CastPlatform.isAndroidHandset) {
      return _remotePanel(context);
    }
    if (!CastPlatform.canSendFromZuno || !widget.streamUrl.startsWith(RegExp(r'https?://'))) return const SizedBox.shrink();
    return Container(
      decoration: BoxDecoration(color: TvTokens.panel,
        borderRadius: BorderRadius.circular(TvTokens.rButton),
        border: Border.all(color: _owns ? TvTokens.accent : TvTokens.line)),
      padding: const EdgeInsets.symmetric(horizontal: TvDimens.caption, vertical: TvDimens.rowGap),
      child: Row(mainAxisSize: MainAxisSize.min, children: <Widget>[
        if (_owns) ...<Widget>[
          const Icon(Icons.cast_connected, color: TvTokens.accent),
          const SizedBox(width: TvDimens.caption),
          ConstrainedBox(constraints: const BoxConstraints(maxWidth: TvDimens.posterW * 2),
            child: Text(_manager.device?.displayName ?? context.l10n.castInProgressTitle,
              maxLines: 1, overflow: TextOverflow.ellipsis, style: TvTokens.ui(TvDimens.caption))),
          IconButton(tooltip: _manager.state == CastState.paused ? context.l10n.buttonResume : context.l10n.playerPause,
            onPressed: _busy ? null : togglePause,
            icon: Icon(_manager.state == CastState.paused ? Icons.play_arrow : Icons.pause, color: TvTokens.text)),
          IconButton(tooltip: context.l10n.castStopTooltip, onPressed: _busy ? null : stop,
            icon: const Icon(Icons.stop_circle_outlined, color: TvTokens.accent)),
        ] else TextButton.icon(onPressed: _busy ? null : _pick,
          icon: const Icon(Icons.cast, color: TvTokens.accent),
          label: Text(_busy ? context.l10n.castConnecting : context.l10n.castIdle,
            style: TvTokens.ui(TvDimens.caption, color: TvTokens.text))),
      ]),
    );
  }
}
