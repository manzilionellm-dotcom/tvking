import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../../core/update/zuno_play_update.dart';
import '../core/tv_app_tokens.dart';

export '../../../core/update/zuno_play_update.dart' show zunoPlayUpdates;

/// Contrôle au-dessus du navigateur pour couvrir aussi le démarrage direct
/// du lecteur. Aucune attente réseau avant l'affichage du contenu local.
class TvZunoPlayUpdate extends StatefulWidget {
  const TvZunoPlayUpdate(
      {required this.child,
      this.poll,
      this.read = ZunoPlayUpdate.check,
      this.open = ZunoPlayUpdate.openListing,
      super.key});
  final Listenable? poll;
  final Widget child;
  final Future<ZunoPlayUpdate> Function() read;
  final Future<bool> Function() open;

  static void check(BuildContext context) => context
      .findAncestorStateOfType<_TvZunoPlayUpdateState>()
      ?._check(manual: true);

  @override
  State<TvZunoPlayUpdate> createState() => _TvZunoPlayUpdateState();
}

class _TvZunoPlayUpdateState extends State<TvZunoPlayUpdate>
    with WidgetsBindingObserver {
  ZunoPlayUpdate _offer = ZunoPlayUpdate.current;
  bool _visible = false;
  bool _busy = false;
  bool _manual = false;
  bool _storeError = false;
  int _epoch = 0;
  final _listingFocus = FocusNode(debugLabel: 'ZUNO Google Play');

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.poll?.addListener(_refresh);
    unawaited(_check());
  }

  @override
  void dispose() {
    widget.poll?.removeListener(_refresh);
    WidgetsBinding.instance.removeObserver(this);
    _listingFocus.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        !_busy &&
        (_visible || _offer.offline)) {
      unawaited(_check());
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
    _close(later: true);
    return true;
  }

  void _close({bool later = false}) {
    if (later) unawaited(_offer.remindLater());
    // Fermer annule aussi l'ouverture éventuelle du Store après relecture.
    _epoch++;
    setState(() {
      _visible = false;
      _manual = false;
      _busy = false;
      _storeError = false;
      _offer = ZunoPlayUpdate.current;
    });
  }

  // Sans annonce Atlas, l'utilisateur garde un accès indépendant à la
  // fiche officielle. Cette voie exige un appui distinct et explicite.
  Future<void> _openListing() async {
    if (_busy || !_visible) return;
    if (_offer.newer) {
      await _check(manual: true, open: true);
      return;
    }
    if (!_manual) return;
    final token = ++_epoch;
    setState(() => _busy = true);
    final opened = await widget.open();
    if (!mounted || token != _epoch) return;
    if (opened) {
      _close();
    } else {
      setState(() {
        _storeError = true;
        _busy = false;
      });
      _focusAfterCheck();
    }
  }

  void _focusAfterCheck() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _visible && !_busy && _listingFocus.canRequestFocus) {
        _listingFocus.requestFocus();
      }
    });
  }

  Future<void> _check({bool manual = false, bool open = false}) async {
    if (manual) {
      _manual = true;
      setState(() => _visible = true);
    }
    if (_busy) return;
    final token = ++_epoch;
    setState(() => _busy = true);
    ZunoPlayUpdate fresh;
    try {
      fresh = await widget.read();
    } catch (_) {
      fresh = ZunoPlayUpdate.unavailable;
    }
    if (!mounted || token != _epoch) return;
    final notify = await fresh.shouldNotify(manual: _manual || open);
    if (!mounted || token != _epoch) return;

    // Un retrait, une suspension ou une nouvelle version entre l'affichage
    // et l'appui interdisent de lancer le Store sur l'ancienne annonce.
    var storeError = false;
    if (open &&
        fresh.newer &&
        fresh.versionCode == _offer.versionCode &&
        fresh.versionName == _offer.versionName &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
      final opened = await widget.open();
      if (!mounted || token != _epoch) return;
      if (opened) {
        _close();
        return;
      }
      storeError = true;
    }
    setState(() {
      _busy = false;
      _storeError = storeError;
      _offer = fresh;
      _visible = notify || _manual || open;
    });
    if (_visible) _focusAfterCheck();
  }

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final l = context.l10n;
    final urgent = _offer.priority;
    final french = Localizations.localeOf(context).languageCode == 'fr';
    final message = _busy
        ? l.tvUpdateChecking
        : _storeError
            ? l.updatePlayStoreUnavailable
            : _offer.offline
                ? l.aboutUpdateError
                : !_offer.newer
                    ? (french
                        ? 'Aucune nouvelle version annoncée.'
                        : l.tvUpdateUpToDateNoVersion)
                    : french
                        ? 'Google Play vérifiera si cette mise à jour est proposée sur cet appareil.'
                        : l.updatePlayStoreHelp;
    final title =
        urgent && french ? 'Mise à jour prioritaire' : l.tvUpdateTitle;
    return Stack(fit: StackFit.expand, children: [
      ExcludeFocus(
          excluding: _visible,
          child: ExcludeSemantics(
              excluding: _visible,
              child: IgnorePointer(ignoring: _visible, child: widget.child))),
      if (_visible)
        Material(
          color: t.bg.withValues(alpha: .93),
          child: SafeArea(
              child: Center(
                  child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 700),
              child: FocusScope(
                autofocus: true,
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  Icon(
                      urgent
                          ? Icons.priority_high_rounded
                          : Icons.system_update_alt_rounded,
                      size: 44,
                      color: urgent ? t.live : t.accentBright),
                  const SizedBox(height: 12),
                  Text(title,
                      textAlign: TextAlign.center,
                      style: t.display(28, color: t.text)),
                  if (_offer.newer)
                    Text('ZUNO  ·  ${_offer.versionName}',
                        textAlign: TextAlign.center,
                        style: t.ui(19, color: t.accentBright)),
                  const SizedBox(height: 14),
                  Text(message,
                      textAlign: TextAlign.center,
                      style: t.ui(19, color: t.text)),
                  if (_offer.notes.isNotEmpty && !_busy)
                    Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: Text(_offer.notes,
                            maxLines: 6,
                            overflow: TextOverflow.ellipsis,
                            textAlign: TextAlign.center,
                            style: t.ui(17, color: t.muted))),
                  const SizedBox(height: 22),
                  Wrap(
                      alignment: WrapAlignment.center,
                      spacing: 16,
                      runSpacing: 12,
                      children: [
                        if (!_busy && (_offer.newer || _manual))
                          FilledButton(
                            focusNode: _listingFocus,
                            autofocus: true,
                            onPressed: _openListing,
                            child: Text(l.updateOpenPlayStore),
                          ),
                        if (!_busy && !_offer.newer && _manual)
                          OutlinedButton(
                            onPressed: () => _check(manual: true),
                            child: Text(_offer.offline
                                ? l.buttonRetry
                                : l.aboutCheckUpdates),
                          ),
                        // Même une annonce prioritaire reste révocable : seule
                        // l'application Play Store peut confirmer l'éligibilité.
                        if (!_busy && _offer.newer && !urgent)
                          OutlinedButton(
                              onPressed: () => _close(later: true),
                              child: Text('${l.tvLater} · 24 h'))
                        else
                          OutlinedButton(
                              onPressed: _close, child: Text(l.tvClose)),
                      ]),
                ]),
              ),
            ),
          ))),
        ),
    ]);
  }
}
