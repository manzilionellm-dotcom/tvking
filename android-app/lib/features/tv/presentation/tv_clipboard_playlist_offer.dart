import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../playlists/domain/open_source_input.dart';
import '../../playlists/domain/playlist.dart';

/// N'accède au presse-papiers que lorsque l'accueil passe au premier plan.
/// La proposition ne montre aucun identifiant et ne fait aucun appel réseau.
class TvClipboardPlaylistOffer extends StatefulWidget {
  const TvClipboardPlaylistOffer({super.key, required this.onPaste});

  final ValueChanged<OpenSourceDraft> onPaste;

  @override
  State<TvClipboardPlaylistOffer> createState() => _TvClipboardPlaylistOfferState();
}

class _TvClipboardPlaylistOfferState extends State<TvClipboardPlaylistOffer>
    with WidgetsBindingObserver {
  OpenSourceDraft? _draft;
  int? _shownLink;
  int? _dismissed;
  int _readGeneration = 0;
  bool _needsRead = true;
  bool _current = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _current = ModalRoute.isCurrentOf(context) ?? false;
    _scheduleRead();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _needsRead = true;
      _scheduleRead();
    } else {
      ++_readGeneration;
      if (_draft != null) setState(() => _draft = null);
    }
  }

  bool get _foreground =>
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;

  void _scheduleRead() {
    if (!_needsRead || !_current || !_foreground) return;
    _needsRead = false;
    final int generation = ++_readGeneration;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || generation != _readGeneration) return;
      if (!_current || !_foreground) {
        _needsRead = true;
        return;
      }
      unawaited(_read(generation));
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  Future<void> _read(int generation) async {
    String? text;
    try {
      text = (await Clipboard.getData(Clipboard.kTextPlain))?.text;
    } on PlatformException {
      // Android peut refuser la lecture lorsque la fenêtre perd le focus.
    } on MissingPluginException {
      // Certains boîtiers n'exposent pas de presse-papiers texte.
    }
    if (!mounted || generation != _readGeneration || !_current || !_foreground) {
      if (mounted && generation == _readGeneration) _needsRead = true;
      return;
    }
    final OpenSourceDraft? draft = OpenSourceInput.clipboardPlaylist(text);
    final int? key = draft == null ? null : text!.trim().hashCode;
    if (key != _dismissed) _dismissed = null;
    _shownLink = key;
    setState(() {
      _draft = draft != null && key != _dismissed && !_alreadyAdded(draft)
          ? draft
          : null;
    });
  }

  bool _alreadyAdded(OpenSourceDraft draft) {
    return PlaylistRepository.instance.currentPlaylists.any((Playlist p) =>
        draft.kind == OpenSourceKind.xtream
            ? p.type == PlaylistType.xtream &&
                p.xtreamServer == draft.serverUrl &&
                p.xtreamUsername == draft.username &&
                p.xtreamPassword == draft.password
            : p.type == PlaylistType.m3u && p.m3uUrl == draft.m3uUrl);
  }

  void _dismiss() {
    _dismissed = _shownLink;
    setState(() => _draft = null);
  }

  void _paste() {
    final OpenSourceDraft? draft = _draft;
    if (draft == null || !_current || !_foreground) return;
    _dismiss();
    if (!_alreadyAdded(draft)) widget.onPaste(draft);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_draft == null || !_current) return const SizedBox.shrink();
    final l10n = context.l10n;
    return Material(
      color: Theme.of(context).colorScheme.surface,
      child: SafeArea(
        bottom: false,
        child: Row(children: <Widget>[
          const SizedBox(width: 12),
          Expanded(child: Text(l10n.tvClipboardM3uDetected)),
          FilledButton(
            key: const ValueKey('clipboard-playlist-paste'),
            onPressed: _paste,
            child: Text(l10n.tvPasteClipboard),
          ),
          IconButton(
            tooltip: l10n.buttonCancel,
            onPressed: _dismiss,
            icon: const Icon(Icons.close),
          ),
        ]),
      ),
    );
  }
}
