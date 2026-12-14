import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../profiles/data/profile_repository.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_activity.dart';
import '../core/tv_app_tokens.dart';
import '../data/zuno_pairing.dart';
import '../data/zuno_studio.dart';
import 'tv_localized_format.dart';

export '../data/zuno_studio.dart' show zunoAtlasEnabled;

Future<void> showZunoActivation(BuildContext context) => showDialog<void>(
      context: context,
      builder: (context) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520),
          child: const SingleChildScrollView(child: _ActivationCard()),
        ),
      ),
    );

/// Le code reste accessible dans les réglages, sans refaire passer par
/// l’écran d’installation. L’avis de démarrage n’absorbe ni gestes ni focus.
class ZunoAtlas extends StatefulWidget {
  const ZunoAtlas({super.key, required this.child});
  final Widget child;
  @override
  State<ZunoAtlas> createState() => _ZunoAtlasState();
}

class _ZunoAtlasState extends State<ZunoAtlas> with WidgetsBindingObserver {
  final pairing = ZunoPairing.instance;
  bool _intro = true;
  Timer? _timer;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    TvActivity.addListener(_hideOnPlayback);
    pairing.resume();
    pairing.watch(true);
    _timer = Timer(const Duration(seconds: 14), _hide);
  }

  void _hideOnPlayback() {
    if (TvActivity.isBusy) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _hide());
    }
  }

  void _hide() {
    if (!mounted || !_intro) return;
    pairing.watch(false);
    setState(() => _intro = false);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) pairing.resume();
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      pairing.pause();
      _hide();
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    if (_intro) pairing.watch(false);
    pairing.pause();
    WidgetsBinding.instance.removeObserver(this);
    TvActivity.removeListener(_hideOnPlayback);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable:
            Listenable.merge([pairing.access, SubscriptionState.instance]),
        child: widget.child,
        builder: (context, child) {
          final status = SubscriptionState.instance.status;
          final paused = pairing.access.value == ZunoAccess.paused;
          final expired = pairing.access.value == ZunoAccess.expired &&
              status != SubscriptionStatus.paid;
          // Retirer la route de lecture, y compris si un film était déjà ouvert.
          if (paused || expired) {
            return Scaffold(
                body: SafeArea(
                    child: Center(
                        child: SingleChildScrollView(
                            child: ConstrainedBox(
                                constraints:
                                    const BoxConstraints(maxWidth: 520),
                                child:
                                    const _ActivationCard(blocked: true))))));
          }
          return Stack(fit: StackFit.expand, children: [
            child!,
            if (_intro && !TvActivity.isBusy)
              SafeArea(
                  child: IgnorePointer(
                      child: Align(
                alignment: Alignment.topCenter,
                child: ListenableBuilder(
                  listenable: Listenable.merge([
                    pairing,
                    ZunoStudio.current,
                    ProfileRepository.instance
                  ]),
                  builder: (context, _) {
                    if (ProfileRepository.instance.activeIsKids ||
                        TvActivity.isBusy) {
                      return const SizedBox.shrink();
                    }
                    final t = TvAppTokens.of(context);
                    final studio = ZunoStudio.current.value;
                    final code = pairing.code;
                    if (pairing.mac.isEmpty) return const SizedBox.shrink();
                    return Padding(
                        padding: const EdgeInsets.all(12),
                        child: Material(
                            color: t.card,
                            elevation: 6,
                            borderRadius: BorderRadius.circular(20),
                            child: ConstrainedBox(
                                constraints:
                                    const BoxConstraints(maxWidth: 560),
                                child: Padding(
                                    padding: const EdgeInsets.symmetric(
                                        horizontal: 18, vertical: 12),
                                    child: Column(
                                        mainAxisSize: MainAxisSize.min,
                                        children: [
                                          if (studio.title.isNotEmpty)
                                            Text(studio.title,
                                                maxLines: 1,
                                                overflow: TextOverflow.ellipsis,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .titleMedium),
                                          if (studio.subtitle.isNotEmpty)
                                            Text(studio.subtitle,
                                                maxLines: 1,
                                                overflow:
                                                    TextOverflow.ellipsis),
                                          FittedBox(
                                              fit: BoxFit.scaleDown,
                                              child: Text(
                                                  'MAC  ${pairing.mac}   •   ${code.isNotEmpty ? code : pairing.consumed ? context.l10n.activationSuccess : pairing.offline ? context.l10n.tvNetworkUnavailable : context.l10n.tvChecking}',
                                                  textDirection:
                                                      TextDirection.ltr,
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .titleLarge
                                                      ?.copyWith(
                                                          color: t.accentBright,
                                                          fontWeight: FontWeight
                                                              .bold))),
                                          if (studio.notice.isNotEmpty)
                                            Text(studio.notice,
                                                maxLines: 2,
                                                overflow:
                                                    TextOverflow.ellipsis),
                                          if (studio.sponsor.isNotEmpty)
                                            Text(
                                                '${context.l10n.tvSponsored} · ${studio.sponsor}',
                                                maxLines: 1,
                                                overflow:
                                                    TextOverflow.ellipsis),
                                        ])))));
                  },
                ),
              ))),
          ]);
        },
      );
}

class _ActivationCard extends StatefulWidget {
  const _ActivationCard({this.blocked = false});
  final bool blocked;
  @override
  State<_ActivationCard> createState() => _ActivationCardState();
}

class _ActivationCardState extends State<_ActivationCard> {
  final pairing = ZunoPairing.instance;
  Timer? _tick;
  String _copied = '';
  @override
  void initState() {
    super.initState();
    pairing.watch(true);
    _tick = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && pairing.code.isNotEmpty) setState(() {});
    });
  }

  @override
  void dispose() {
    _tick?.cancel();
    pairing.watch(false);
    super.dispose();
  }

  Future<void> _copy(String value) async {
    await Clipboard.setData(ClipboardData(text: value));
    if (mounted) setState(() => _copied = value);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
      listenable: pairing,
      builder: (context, _) {
        final l = context.l10n;
        final t = TvAppTokens.of(context);
        final pin = pairing.code;
        final remaining = pairing.seconds;
        final end = pairing.until;
        final status = switch (pairing.access.value) {
          ZunoAccess.paused => l.subAccountSuspended,
          ZunoAccess.expired => l.tvCodeInactive,
          ZunoAccess.free => l.zunoFreePlayer,
          ZunoAccess.paid => end == null
              ? l.subActiveTitle
              : end.year >= 2200
                  ? l.subActiveLifetime
                  : l.subActiveUntil(tvDateTime(context, end)),
          ZunoAccess.trial => end == null
              ? l.subCardSubTrial
              : '${l.subCardSubTrial} · ${tvDateTime(context, end)}',
          ZunoAccess.inherit => pairing.consumed ? l.activationSuccess : '',
        };
        return Padding(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Icon(Icons.connected_tv_rounded, color: t.accentBright, size: 40),
              const SizedBox(height: 12),
              Text(l.tvActivationCodeLabel,
                  style: Theme.of(context).textTheme.titleLarge),
              if (pin.isNotEmpty) ...[
                FittedBox(
                    child: Text(pin,
                        textDirection: TextDirection.ltr,
                        style: Theme.of(context)
                            .textTheme
                            .displayMedium
                            ?.copyWith(
                                fontWeight: FontWeight.bold,
                                letterSpacing: 6,
                                color: t.accentBright))),
                Text(
                    '${remaining ~/ 60}:${(remaining % 60).toString().padLeft(2, '0')}',
                    textDirection: TextDirection.ltr),
              ] else if (status.isEmpty && !pairing.offline)
                Text(l.tvChecking),
              const SizedBox(height: 12),
              if (pairing.mac.isNotEmpty)
                FittedBox(
                    child: Text('MAC  ${pairing.mac}',
                        textDirection: TextDirection.ltr,
                        style: Theme.of(context).textTheme.titleMedium)),
              if (status.isNotEmpty) Text(status, textAlign: TextAlign.center),
              if (pairing.offline) Text(l.tvNetworkUnavailable),
              if (pairing.importFailed)
                Text(l.activationSourceFailed, textAlign: TextAlign.center),
              if (pairing.importing) ...[
                const LinearProgressIndicator(),
                Text(l.tvChannelLoadingTitle)
              ],
              const SizedBox(height: 20),
              Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    FilledButton.icon(
                        autofocus: true,
                        onPressed: pairing.retry,
                        icon: const Icon(Icons.sync_rounded),
                        label: Text(pin.isEmpty &&
                                pairing.access.value != ZunoAccess.paused
                            ? l.tvRemoteNewCode
                            : l.tvRefreshStatus)),
                    for (final item in [
                      if (pin.isNotEmpty) pin,
                      if (pairing.mac.isNotEmpty) pairing.mac
                    ])
                      OutlinedButton.icon(
                          onPressed: () => _copy(item),
                          icon: const Icon(Icons.copy_rounded),
                          label: Text(_copied == item
                              ? l.tvCopied
                              : '${l.tvCopy} · ${item == pin ? '123' : 'MAC'}')),
                    if (!widget.blocked)
                      TextButton(
                          onPressed: () => Navigator.of(context).pop(),
                          child: Text(MaterialLocalizations.of(context)
                              .closeButtonLabel)),
                  ])
            ]));
      });
}
