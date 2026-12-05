import 'dart:async';
import 'dart:convert';

import 'package:cryptography/cryptography.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../playlists/data/clipboard_import_failure.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../playlists/data/remote_source_repository.dart';
import '../../playlists/domain/open_source_input.dart';
import '../../profiles/data/active_profile.dart';
import '../core/own_list.dart';

enum _Phase { checking, normal, importing, failed }

/// In-memory state for the ordinary handset form. Never persists or logs
/// clipboard contents. The same form stays mounted throughout the import.
class ClipboardSourceFields extends InheritedWidget {
  const ClipboardSourceFields({
    required this.draft, required this.errorCode, required this.submitting,
    required super.child, super.key,
  });

  final OpenSourceDraft? draft;
  final String? errorCode;
  final bool submitting;

  static ClipboardSourceFields? of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<ClipboardSourceFields>();

  @override
  bool updateShouldNotify(ClipboardSourceFields oldWidget) =>
      oldWidget.draft != draft || oldWidget.errorCode != errorCode ||
      oldWidget.submitting != submitting;
}

/// Placé à l'entrée Android de ZUNO, avant les écrans d'accueil/activation.
/// Un profil déjà configuré garde sa source sans même lire le presse-papiers.
class TvClipboardAutoImport extends StatefulWidget {
  const TvClipboardAutoImport({
    super.key,
    required this.child,
    this.manualEntry = false,
    this.inlineForm = false,
    this.onManual,
    this.onAdded,
    this.hasSource,
    this.importSource,
  });

  final Widget child;
  final bool manualEntry;
  final bool inlineForm;
  final VoidCallback? onManual;
  final VoidCallback? onAdded;
  @visibleForTesting
  final Future<bool> Function()? hasSource;
  @visibleForTesting
  final Future<void> Function(OpenSourceDraft, String)? importSource;

  @override
  State<TvClipboardAutoImport> createState() => _TvClipboardAutoImportState();
}

class _TvClipboardAutoImportState extends State<TvClipboardAutoImport>
    with WidgetsBindingObserver {
  _Phase _phase = _Phase.checking;
  ClipboardImportReason _reason = ClipboardImportReason.unavailable;
  bool _running = false;
  bool _needsRead = true;
  bool _atEntry = false;
  int _generation = 0;
  String? _manualDigest;
  OpenSourceDraft? _clipboardDraft;

  bool get _visible => mounted && _atEntry &&
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
  bool _current(int generation) => _visible && generation == _generation;

  Future<bool> _hasSource() async {
    final hasSource = widget.hasSource;
    if (hasSource != null) return hasSource();
    final repo = PlaylistRepository.instance;
    return repo.currentPlaylists.isNotEmpty || await repo.getActivePlaylist() != null;
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (widget.manualEntry) _needsRead = false;
    if (widget.manualEntry || PlaylistRepository.instance.currentPlaylists.isNotEmpty) {
      _phase = _Phase.normal;
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final current = ModalRoute.isCurrentOf(context) ?? false;
    if (_atEntry && !current) {
      ++_generation;
      _needsRead = true;
    }
    _atEntry = current;
    _schedule();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _needsRead = true;
      if (widget.manualEntry && _atEntry && !_running && _phase == _Phase.normal &&
          PlaylistRepository.instance.currentPlaylists.isEmpty) {
        _show(_Phase.checking);
      }
      _schedule();
    } else {
      ++_generation;
    }
  }

  void _schedule() {
    if (!_needsRead || _running || !_visible) return;
    _needsRead = false;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_visible) {
        unawaited(_check());
      } else {
        _needsRead = true;
      }
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  void _show(_Phase phase, [ClipboardImportReason? reason]) {
    if (!mounted) return;
    setState(() {
      _phase = phase;
      if (reason != null) _reason = reason;
    });
  }

  Future<void> _check({bool retry = false}) async {
    if (_running || !_visible) return;
    _running = true;
    final int generation = _generation;
    final String owner = ActiveProfile.instance.id;
    final String key = 'zuno.clipboard.import.v1.$owner';
    String? digest;
    SharedPreferences? prefs;
    try {
      // Le cache de démarrage peut encore être vide : vérifier SQLite avant
      // toute lecture du presse-papiers, puis de nouveau dans la file des imports.
      if (await _hasSource()) {
        _show(_Phase.normal);
        return;
      }
      if (!_current(generation)) return;
      final String? text = (await Clipboard.getData(Clipboard.kTextPlain))?.text;
      if (!_current(generation)) return;
      final draft = OpenSourceInput.clipboardPlaylist(text);
      if (draft == null) {
        _clipboardDraft = null;
        _manualDigest = null;
        _show(_Phase.normal);
        return;
      }
      _clipboardDraft = draft;
      final Hash hash = await Sha256().hash(utf8.encode(text!.trim()));
      digest = base64Url.encode(hash.bytes);
      prefs = await SharedPreferences.getInstance();
      if (!_current(generation)) return;
      // Seule l'empreinte et l'issue locale sont conservées. Après un arrêt
      // du processus, un essai interrompu attend le bouton Réessayer.
      final previous = prefs.getString(key);
      if (!retry && (_manualDigest == digest || previous == '$digest/done')) {
        _show(_Phase.normal);
        return;
      }
      if (!retry && previous != null && previous.startsWith('$digest/')) {
        final name = previous.substring(digest.length + 1);
        final reason = ClipboardImportReason.values.where((r) => r.name == name)
            .firstOrNull ?? ClipboardImportReason.unavailable;
        // A foreground retry covers an interrupted process and transient
        // failures, even if an older release cached the result indefinitely.
        final lastAttempt = prefs.getInt('$key.lastAttempt') ?? 0;
        final canRetry = widget.inlineForm &&
            (name == 'attempting' || reason == ClipboardImportReason.unreachable ||
             reason == ClipboardImportReason.unavailable) &&
            name != 'blocked' &&
            DateTime.now().millisecondsSinceEpoch - lastAttempt >=
                const Duration(minutes: 1).inMilliseconds;
        if (!canRetry) {
          _show(_Phase.failed, reason);
          return;
        }
      }
      final String name = context.l10n.tvMyListHint;
      final submit = widget.importSource;
      final onAdded = widget.onAdded;
      var openedEarly = false;
      void firstChannels() {
        if (!_visible || ActiveProfile.instance.id != owner) return;
        openedEarly = true;
        onAdded?.call();
      }
      // Si l'on revient d'une autre app avec l'éditeur manuel ouvert,
      // fermer aussi son clavier avant de montrer le statut de connexion.
      FocusScope.of(context).unfocus();
      _show(_Phase.importing);
      final store = prefs;
      final fingerprint = digest;
      await RemoteSourceRepository.runUserImport<void>(() async {
        if (!_current(generation) || ActiveProfile.instance.id != owner) return;
        if (await _hasSource()) {
          _show(_Phase.normal);
          return;
        }
        if (!_current(generation) || ActiveProfile.instance.id != owner) return;
        if (!retry && store.getString(key) != previous) {
          // Une autre porte (retour du formulaire manuel) a traité le lien
          // pendant l'attente de la file. Relire son résultat sans le rejouer.
          _needsRead = true;
          return;
        }
        if (!await store.setString(key, '$fingerprint/attempting')) {
          _show(_Phase.failed, ClipboardImportReason.unavailable);
          return;
        }
        if (widget.inlineForm) {
          await store.setInt('$key.lastAttempt', DateTime.now().millisecondsSinceEpoch);
        }
        if (!_current(generation) || ActiveProfile.instance.id != owner) return;
        if (submit != null) {
          await submit(draft, name);
        } else {
          await ownedByActiveProfile(PlaylistRepository.instance.importClipboardPlaylist(
            draft, name, onFirstChannels: widget.inlineForm ? firstChannels : null,
          ));
        }
        // La liste est déjà validée en base : un échec secondaire de
        // préférences ne doit pas transformer cet import en refus apparent.
        try {
          await store.setString(key, '$fingerprint/done');
        } catch (_) {}
        _show(_Phase.normal);
        if (!openedEarly && _visible && ActiveProfile.instance.id == owner) onAdded?.call();
      });
    } on ClipboardImportFailure catch (failure) {
      _show(_Phase.failed, failure.reason);
      if (prefs != null && digest != null) {
        try {
          final outcome = failure.allowRetry ? failure.reason.name : 'blocked';
          await prefs.setString(key, '$digest/$outcome');
        } catch (_) {}
      }
    } catch (_) {
      // Avant d'avoir un lien, une lecture OS refusée laisse l'ajout manuel
      // disponible. Après détection, aucune exception réseau brute n'est affichée.
      _show(digest == null ? _Phase.normal : _Phase.failed, ClipboardImportReason.unavailable);
    } finally {
      _running = false;
      if (mounted) _schedule();
    }
  }

  void _manual() async {
    final int generation = _generation;
    final prefs = await SharedPreferences.getInstance();
    if (!_current(generation) || _running || _phase != _Phase.failed) return;
    final previous = prefs.getString('zuno.clipboard.import.v1.${ActiveProfile.instance.id}');
    _manualDigest = previous?.split('/').first;
    _show(_Phase.normal);
    widget.onManual?.call();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.inlineForm) {
      return ClipboardSourceFields(
        draft: _clipboardDraft,
        errorCode: _phase == _Phase.failed ? 'clipboard_${_reason.name}' : null,
        submitting: _phase == _Phase.importing,
        child: widget.child,
      );
    }
    final hidden = _phase != _Phase.normal;
    final l = context.l10n;
    final message = switch (_reason) {
      ClipboardImportReason.accessDenied => l.tvListRejected,
      ClipboardImportReason.unreachable => l.zunoSourceUnreachable,
      ClipboardImportReason.invalidPlaylist => l.tvChannelSourceFailedTitle,
      ClipboardImportReason.tooLarge => l.zunoListTooLarge,
      ClipboardImportReason.unavailable => l.tvChannelSourceFailedTitle,
    };
    // Garder le hub monté : il reçoit les premières chaînes et peut entrer
    // dans le Direct. Offstage et ExcludeFocus cachent entièrement le formulaire.
    return Stack(fit: StackFit.expand, children: [
      Offstage(offstage: hidden, child: ExcludeFocus(excluding: hidden, child: widget.child)),
      if (hidden)
        Material(
          color: Theme.of(context).scaffoldBackgroundColor,
          child: Center(child: SingleChildScrollView(child: Padding(
            padding: const EdgeInsets.all(24),
            child: Semantics(liveRegion: true, child: Column(mainAxisSize: MainAxisSize.min, children: [
              if (_phase == _Phase.failed) ...[
                Text(message, textAlign: TextAlign.center),
                const SizedBox(height: 12),
                Wrap(alignment: WrapAlignment.center, spacing: 12, children: [
                  FilledButton(autofocus: true, onPressed: () => _check(retry: true), child: Text(l.buttonRetry)),
                  TextButton(onPressed: _manual, child: Text(l.zunoOtherMethod)),
                ]),
              ] else if (_phase == _Phase.importing) ...[
                const CircularProgressIndicator(),
                const SizedBox(height: 12),
                Text(l.tvConnecting),
              ] else const CircularProgressIndicator(),
            ])),
          ))),
        ),
    ]);
  }
}
