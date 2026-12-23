import 'dart:async';
import 'dart:io';

import 'package:connectivity_plus/connectivity_plus.dart';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../../core/update/zuno_atlas_update.dart';
import '../../../core/update/update_service.dart';
import '../core/tv_app_tokens.dart';

export '../../../core/update/zuno_atlas_update.dart' show kZunoAtlasUpdates;

/// Une seule vue au-dessus du navigateur, y compris si le lecteur démarre
/// directement. Aucune attente réseau avant l'affichage du contenu local.
class TvZunoUpdateGate extends StatefulWidget {
  const TvZunoUpdateGate(
      {required this.child,
      this.poll,
      this.read = ZunoUpdate.check,
      this.storage,
      this.network,
      super.key});
  final Stream<List<ConnectivityResult>>? network;
  final Future<ZunoSpace?> Function(UpdateInfo)? storage;
  final Listenable? poll;
  final Widget child;
  final Future<ZunoUpdate> Function() read;

  static void check(BuildContext context) {
    context
        .findAncestorStateOfType<_TvZunoUpdateGateState>()
        ?._check(manual: true);
  }

  @override
  State<TvZunoUpdateGate> createState() => _TvZunoUpdateGateState();
}

class _TvZunoUpdateGateState extends State<TvZunoUpdateGate>
    with WidgetsBindingObserver {
  ZunoUpdate _offer = ZunoUpdate.current;
  bool _visible = false;
  bool _checking = false;
  bool _downloading = false;
  bool _permission = false;
  bool _failed = false;
  bool _manual = false;
  bool _offline = false;
  int _retries = 0;
  Timer? _timer;
  StreamSubscription<List<ConnectivityResult>>? _network;
  ZunoSpace? _space;
  int _progress = 0;
  bool get _mandatory => _offer.manifest?.mandatory == true;
  bool get _busy => _checking || _downloading;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.poll?.addListener(_refresh);
    final routes = widget.network ??
        (Platform.isAndroid ? Connectivity().onConnectivityChanged : null);
    _network = routes?.listen(_onNetwork, onError: (Object _) {});
    unawaited(_check());
  }

  @override
  void dispose() {
    _timer?.cancel();
    unawaited(_network?.cancel());
    widget.poll?.removeListener(_refresh);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        !_busy &&
        (_visible || _offer.status == UpdateCheckStatus.unavailable)) {
      unawaited(_check());
    }
  }

  void _onNetwork(List<ConnectivityResult> routes) {
    final offline = !routes.any((r) => r != ConnectivityResult.none);
    if (!mounted || offline == _offline) return;
    _offline = offline;
    if (_busy) return;
    if (offline) {
      // Ne pas conserver une obligation lorsque le réseau est perdu.
      _timer?.cancel();
      if (!_visible || _mandatory) {
        setState(() {
          _offer = ZunoUpdate.unavailable;
          _visible = false;
        });
      }
    } else if (_offer.status == UpdateCheckStatus.unavailable || _failed) {
      _retries = 0;
      unawaited(_check());
    }
  }

  void _schedule() {
    _timer?.cancel();
    if (_offline) return;
    // Deux essais espacés pour un incident serveur. Ensuite, attendre
    // le retour du réseau, la reprise de l'app ou une demande explicite.
    const backoff = [Duration(seconds: 5), Duration(seconds: 30)];
    if (_offer.status == UpdateCheckStatus.unavailable) {
      if (_retries >= backoff.length) return;
      _timer = Timer(backoff[_retries++], _refresh);
    } else {
      _retries = 0;
      // Retirer une obligation suspendue même si la carte reste ouverte.
      if (_visible && _mandatory) {
        _timer = Timer(const Duration(minutes: 1), _refresh);
      }
    }
  }

  void _refresh() {
    if (mounted &&
        !_busy &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
      unawaited(_check());
    }
  }

  @override
  Future<bool> didPopRoute() async {
    if (!_visible) return false;
    if (!_mandatory && !_downloading) _close();
    return true;
  }

  void _close() {
    final manifest = _offer.manifest;
    if (manifest != null && !manifest.mandatory) {
      unawaited(ZunoLater.save(manifest));
    }
    setState(() {
      _manual = false;
      _visible = false;
    });
  }

  Future<ZunoUpdate> _read() async {
    try {
      final wasOffline = _offline;
      final result = await widget.read();
      // Un résultat en ligne prévaut sur une alerte réseau antérieure.
      // Si la coupure est survenue pendant cette lecture, rester prudent.
      if (wasOffline && result.status != UpdateCheckStatus.unavailable) {
        _offline = false;
      }
      return _offline ? ZunoUpdate.unavailable : result;
    } catch (_) {
      return ZunoUpdate.unavailable;
    }
  }

  Future<void> _check({bool manual = false}) async {
    if (_downloading) return;
    if (manual) {
      _manual = true;
      _retries = 0;
      setState(() => _visible = true);
    }
    if (_checking) return;
    _timer?.cancel();
    setState(() => _checking = true);
    final result = await _read();
    final manifest = result.manifest;
    final deferred = manifest != null &&
        await ZunoLater.hidden(manifest, manual: _manual || _visible);
    if (!mounted) return;
    setState(() {
      final same = manifest != null && _offer.stillOffers(manifest);
      _checking = false;
      _offer = result;
      _failed = false;
      if (!same) _space = null;
      _permission = _permission && same;
      _visible = _manual || (manifest != null && !deferred);
      _manual = false;
    });
    _schedule();
  }

  Future<void> _install() async {
    final manifest = _offer.manifest;
    if (manifest == null || _busy) return;
    _timer?.cancel();
    setState(() {
      _downloading = true;
      _failed = false;
      _permission = false;
      _space = null;
      _progress = 0;
    });

    final service = UpdateService.instance;
    final storage = widget.storage ?? service.zunoStorage;
    final update = UpdateInfo.fromManifest(manifest);
    var fresh = await _read();
    if (!mounted) return;
    var launched = false;
    var permission = false;
    ZunoSpace? warning;
    if (fresh.stillOffers(manifest)) {
      warning = await storage(update);
      if (!mounted) return;
      if (warning == null) {
        launched = await service.downloadAndInstall(
          update,
          onProgress: (progress) {
            final pct = (progress * 100).round();
            if (mounted && _progress != pct) setState(() => _progress = pct);
          },
          confirmAtlas: () async {
            fresh = await _read();
            return mounted &&
                fresh.stillOffers(manifest) &&
                WidgetsBinding.instance.lifecycleState ==
                    AppLifecycleState.resumed;
          },
        );
        permission = !launched && service.needsInstallPermission;
        if (!launched && !permission && fresh.stillOffers(manifest)) {
          // L'espace libre a pu changer depuis le début du transfert.
          fresh = await _read();
          if (fresh.stillOffers(manifest)) warning = await storage(update);
        }
      }
    }
    if (!mounted) return;
    setState(() {
      _downloading = false;
      _offer = fresh;
      _space = warning;
      _permission = permission && fresh.stillOffers(manifest);
      _failed = !launched &&
          fresh.stillOffers(manifest) &&
          !_permission &&
          warning == null;
      // Une offre retirée libère immédiatement le lecteur. Une coupure
      // affiche « Réessayer » et « Fermer », jamais un verrou hors ligne.
      _visible = fresh.status == UpdateCheckStatus.unavailable ||
          (fresh.manifest != null && (!launched || _mandatory));
    });
    _schedule();
  }

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final l = context.l10n;
    final manifest = _offer.manifest;
    final space = _space;
    final fr = l.localeName.startsWith('fr');
    final failed = _failed ||
        _offer.status == UpdateCheckStatus.unavailable ||
        _offer.status == UpdateCheckStatus.unsupported;
    final message = _checking
        ? l.tvUpdateChecking
        : _downloading
            ? l.tvUpdateDownloading('$_progress')
            : _permission
                ? l.tvUpdateAllowInstall
                : space != null
                    ? fr
                        ? 'Espace insuffisant. ${space.freeMb} Mo libres, '
                            '${space.requiredMb} Mo nécessaires. Libérez de la place '
                            'dans les paramètres Android, puis réessayez.'
                        : l.tvCinemaNoSpace(
                            (space.freeMb / 1024).toStringAsFixed(2))
                    : failed
                        ? l.tvUpdateFailed
                        : manifest == null
                            ? l.tvUpdateUpToDateNoVersion
                            : _mandatory
                                ? l.forceUpdateBody
                                : l.tvUpdateAvailable(manifest.versionName);
    // Garder le navigateur monté, bloquer ses gestes et la télécommande
    // seulement pendant l'affichage de la carte.
    return Stack(fit: StackFit.expand, children: [
      ExcludeFocus(
          excluding: _visible,
          child: ExcludeSemantics(
              excluding: _visible,
              child: IgnorePointer(ignoring: _visible, child: widget.child))),
      if (_visible)
        Material(
          color: t.bg.withValues(alpha: _mandatory ? 1 : .92),
          child: SafeArea(
              child: Center(
                  child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 700),
              child: FocusScope(
                autofocus: true,
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Icon(Icons.system_update_alt_rounded,
                      size: 44, color: t.accentBright),
                  const SizedBox(height: 12),
                  Text(
                      manifest == null
                          ? l.tvUpdateTitle
                          : 'ZUNO  ·  ${manifest.versionName}',
                      textAlign: TextAlign.center,
                      style: t.display(28, color: t.text)),
                  const SizedBox(height: 14),
                  Text(message,
                      textAlign: TextAlign.center,
                      style: t.ui(19, color: t.text)),
                  if (manifest != null && !_busy)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        'APK · ${(manifest.sizeBytes / (1024 * 1024)).ceil()} ${fr ? 'Mo' : 'MB'}',
                        style: t.ui(16, color: t.accentBright),
                      ),
                    ),
                  if (_offer.notes.isNotEmpty &&
                      space == null &&
                      !_busy &&
                      !failed &&
                      !_permission)
                    Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: Text(_offer.notes,
                            maxLines: 5,
                            overflow: TextOverflow.ellipsis,
                            textAlign: TextAlign.center,
                            style: t.ui(17, color: t.muted))),
                  if (_downloading)
                    Padding(
                        padding: const EdgeInsets.only(top: 16),
                        child: LinearProgressIndicator(value: _progress / 100)),
                  const SizedBox(height: 22),
                  Wrap(
                      alignment: WrapAlignment.center,
                      spacing: 16,
                      runSpacing: 12,
                      children: [
                        if (!_busy)
                          FilledButton(
                            autofocus: true,
                            onPressed: manifest == null
                                ? () => _check(manual: true)
                                : _install,
                            child: Text(failed || _permission || space != null
                                ? l.buttonRetry
                                : manifest == null
                                    ? l.aboutCheckUpdates
                                    : l.forceUpdateDownloadBtn),
                          ),
                        if (_mandatory && !_busy)
                          OutlinedButton(
                              onPressed: () => _check(manual: true),
                              child: Text(l.aboutCheckUpdates)),
                        if (_mandatory)
                          OutlinedButton(
                              onPressed: () => SystemNavigator.pop(),
                              child: Text(l.tvQuit))
                        else if (!_downloading)
                          OutlinedButton(
                              onPressed: _close,
                              child: Text(manifest == null
                                  ? l.tvClose
                                  : '${l.tvLater} · 24 h')),
                      ]),
                ]),
              ),
            ),
          ))),
        ),
    ]);
  }
}
