import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../core/update/build_flags.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../profiles/data/profile_repository.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_activity.dart';
import '../core/tv_app_tokens.dart';
import '../data/zuno_pairing.dart';
import '../data/zuno_studio.dart';
import 'tv_localized_format.dart';

export '../data/zuno_studio.dart' show zunoAtlasEnabled;

void refreshZunoLicense() => ZunoPairing.instance.refresh();

String zunoPlayerLabel(BuildContext context) {
  final l = context.l10n;
  final pairing = ZunoPairing.instance;
  if (pairing.access.value == ZunoAccess.paused) return l.subAccountSuspended;
  if (pairing.access.value == ZunoAccess.paid ||
      SubscriptionState.instance.status == SubscriptionStatus.paid) {
    return l.zunoPaidActive;
  }
  if (pairing.access.value == ZunoAccess.expired) return l.zunoPaidActivate;
  if (pairing.access.value == ZunoAccess.trial) {
    return pairing.until == null
        ? l.subCardSubTrial
        : l.tvStatusTrial(pairing.trialDaysLeft);
  }
  return l.zunoFreePlayer;
}

const zunoSupportQr = 'https://wa.me/447307410512';
const _supportNumber = '+44 7307 410512';

/// Le laboratoire conserve les restrictions Play sur les mises à jour.
/// Seul son identifiant séparé autorise le lien d'activation externe.
@visibleForTesting
bool showZunoSupport(
        {required bool play, required bool lab, required String package}) =>
    !play || (lab && package == 'com.sevenmotion.tv.seven_tv.atlastest');

/// Sur TV on scanne, sur téléphone on ouvre WhatsApp. Le lien ne contient
/// ni MAC ni playlist. Aucun appui ne peut valider une licence localement.
class ZunoPaidSupport extends StatefulWidget {
  const ZunoPaidSupport({super.key});

  @override
  State<ZunoPaidSupport> createState() => _ZunoPaidSupportState();
}

class _ZunoPaidSupportState extends State<ZunoPaidSupport> {
  static const lab = bool.fromEnvironment('ZUNO_DIRECT_LAB');
  bool _enabled = !kIsPlayBuild;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    if (kIsPlayBuild && lab) unawaited(_verifyPackage());
  }

  Future<void> _verifyPackage() async {
    try {
      final info = await PackageInfo.fromPlatform();
      if (mounted) {
        setState(() => _enabled = showZunoSupport(
            play: kIsPlayBuild, lab: lab, package: info.packageName));
      }
    } catch (_) {
      // En cas de doute la vérification Atlas reste accessible sans lien.
    }
  }

  Future<void> _open() async {
    try {
      if (await launchUrl(Uri.parse(zunoSupportQr),
          mode: LaunchMode.externalApplication)) {
        return;
      }
    } catch (_) {
      // Une TV sans navigateur peut toujours afficher le QR du support.
    }
    if (mounted) setState(() => _failed = true);
  }

  @override
  Widget build(BuildContext context) {
    if (!_enabled) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 18),
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        QrImageView(
          key: const ValueKey('zuno-paid-support'),
          data: zunoSupportQr,
          size: 178,
          padding: const EdgeInsets.all(18),
          backgroundColor: Colors.white,
          semanticsLabel: 'WhatsApp $_supportNumber',
        ),
        const SizedBox(height: 8),
        const FittedBox(
            child: Text('WhatsApp  $_supportNumber',
                textDirection: TextDirection.ltr)),
        const SizedBox(height: 8),
        OutlinedButton.icon(
          onPressed: _open,
          icon: const Icon(Icons.chat_outlined),
          label: Text(context.l10n.zunoPaidSupport),
        ),
        if (_failed)
          TextButton.icon(
            onPressed: () =>
                Clipboard.setData(const ClipboardData(text: _supportNumber)),
            icon: const Icon(Icons.copy_rounded),
            label: Text(context.l10n.tvCopy),
          ),
      ]),
    );
  }
}

/// L’enregistrement, la licence et l’import sont trois confirmations
/// indépendantes. En particulier, un code consommé ne prouve jamais que des
/// chaînes sont disponibles. La même priorité vaut sur chaque surface.
extension _ActivationDisplay on ZunoPairing {
  bool get refused => identityConflict || unauthorized;
  String get visibleMac => registered && !refused ? mac : '';
  String get visibleCode =>
      registered && !refused && !consumed && seconds > 0 ? code : '';

  String message(BuildContext context) {
    final l = context.l10n;
    if (identityConflict) return l.zunoMacConflict;
    if (unauthorized) return l.zunoDeviceRejected;
    if (offline) return l.tvChannelNetworkHelp;
    if (!registered) return l.tvChecking;
    if (access.value == ZunoAccess.paused) return l.subAccountSuspended;
    if (access.value == ZunoAccess.expired) return l.tvCodeInactive;
    if (importFailed) return l.tvChannelSourceFailedTitle;
    if (importing) return l.tvChannelLoadingTitle;
    if (importPending) return l.zunoListPending;
    if (importComplete) return l.zunoListImported;
    if (consumed) return l.tvChannelWaitingTitle;
    return visibleCode.isEmpty ? l.tvChecking : '';
  }
}

/// Le code de première ouverture reste lisible après la disparition du
/// bandeau. Tant que ce bouton est visible Atlas maintient son échéance.
/// Seul le libellé est reconstruit, sans effacer le formulaire du client.
class ZunoActivationButton extends StatefulWidget {
  const ZunoActivationButton({super.key, this.pairing});
  final ZunoPairing? pairing;
  @override
  State<ZunoActivationButton> createState() => _ZunoActivationButtonState();
}

class _ZunoActivationButtonState extends State<ZunoActivationButton> {
  ZunoPairing get pairing => widget.pairing ?? ZunoPairing.instance;
  @override
  void didUpdateWidget(ZunoActivationButton oldWidget) {
    super.didUpdateWidget(oldWidget);
    final old = oldWidget.pairing ?? ZunoPairing.instance;
    if (old != pairing) {
      old.watch(false);
      pairing.watch(true);
    }
  }

  @override
  void initState() {
    super.initState();
    pairing.watch(true);
  }

  @override
  void dispose() {
    pairing.watch(false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
        icon: const Icon(Icons.pin_outlined),
        onPressed: () => showZunoActivation(context, pairing: pairing),
        label: ListenableBuilder(
          listenable: pairing,
          builder: (context, _) {
            final pin = pairing.visibleCode;
            final message = pairing.message(context);
            return Column(mainAxisSize: MainAxisSize.min, children: [
              Text(context.l10n.tvActivationCodeLabel,
                  textAlign: TextAlign.center),
              if (pin.isNotEmpty)
                Text(pin,
                    textDirection: TextDirection.ltr,
                    style: Theme.of(context).textTheme.headlineSmall),
              if (message.isNotEmpty)
                Text(message, textAlign: TextAlign.center),
            ]);
          },
        ),
      );
}

Future<void> showZunoActivation(BuildContext context, {ZunoPairing? pairing}) =>
    showDialog<void>(
      context: context,
      builder: (context) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520),
          child:
              SingleChildScrollView(child: _ActivationCard(pairing: pairing)),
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
                    final code = pairing.visibleCode;
                    final message = pairing.message(context);
                    if (!pairing.registered &&
                        !pairing.refused &&
                        !pairing.offline) {
                      return const SizedBox.shrink();
                    }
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
                                          if (code.isNotEmpty)
                                            FittedBox(
                                                fit: BoxFit.scaleDown,
                                                child: Text(code,
                                                    textDirection:
                                                        TextDirection.ltr,
                                                    style: Theme.of(context)
                                                        .textTheme
                                                        .titleLarge
                                                        ?.copyWith(
                                                            color:
                                                                t.accentBright,
                                                            fontWeight:
                                                                FontWeight
                                                                    .bold))),
                                          if (message.isNotEmpty)
                                            Text(message,
                                                textAlign: TextAlign.center,
                                                maxLines: 3,
                                                overflow:
                                                    TextOverflow.ellipsis),
                                          if (studio.notice.isNotEmpty)
                                            Text(studio.notice,
                                                maxLines: 2,
                                                overflow:
                                                    TextOverflow.ellipsis),
                                          if (studio.sponsor.isNotEmpty &&
                                              SubscriptionState
                                                  .instance.allowPlayerAds)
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
  const _ActivationCard({this.blocked = false, this.pairing});
  final ZunoPairing? pairing;
  final bool blocked;
  @override
  State<_ActivationCard> createState() => _ActivationCardState();
}

class _ActivationCardState extends State<_ActivationCard> {
  late final pairing = widget.pairing ?? ZunoPairing.instance;
  Timer? _tick;
  String _copied = '';
  bool _checking = false;
  bool _checked = false;

  void _verify() {
    if (_checking) return;
    setState(() {
      _checking = true;
      _checked = false;
    });
    pairing.addListener(_verified);
    pairing.refresh();
  }

  void _verified() {
    pairing.removeListener(_verified);
    if (!mounted) return;
    setState(() {
      _checking = false;
      _checked = true;
    });
  }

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
    pairing.removeListener(_verified);
    pairing.watch(false);
    super.dispose();
  }

  Future<void> _copy(String value) async {
    // Une expiration peut précéder d’une frame la reconstruction du bouton.
    if (value != pairing.visibleCode && value != pairing.visibleMac) return;
    await Clipboard.setData(ClipboardData(text: value));
    if (mounted) setState(() => _copied = value);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
      listenable: pairing,
      builder: (context, _) {
        final l = context.l10n;
        final t = TvAppTokens.of(context);
        final pin = pairing.visibleCode;
        final mac = pairing.visibleMac;
        final message = pairing.message(context);
        final remaining = pairing.seconds;
        final end = pairing.until;
        final paywall =
            widget.blocked && pairing.access.value == ZunoAccess.expired;
        final showContact = !pairing.refused &&
            (paywall ||
                pairing.access.value == ZunoAccess.trial &&
                    SubscriptionState.instance.status !=
                        SubscriptionStatus.paid);
        // Lors d’un refus, ne pas afficher une ancienne licence comme actuelle.
        final status = !pairing.registered || pairing.refused
            ? ''
            : switch (pairing.access.value) {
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
                ZunoAccess.inherit => '',
              };
        return Padding(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Icon(Icons.connected_tv_rounded, color: t.accentBright, size: 40),
              const SizedBox(height: 12),
              Text(paywall ? l.zunoPaidActivate : l.tvActivationCodeLabel,
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.titleLarge),
              if (paywall) ...[
                const SizedBox(height: 12),
                Text(l.zunoPaidBody, textAlign: TextAlign.center),
                const SizedBox(height: 12),
              ],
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
              ],
              const SizedBox(height: 12),
              if (mac.isNotEmpty)
                FittedBox(
                    child: Text('MAC  $mac',
                        textDirection: TextDirection.ltr,
                        style: Theme.of(context).textTheme.titleMedium)),
              if (!paywall && status.isNotEmpty && status != message)
                Text(status, textAlign: TextAlign.center),
              if (pairing.importing && !pairing.refused)
                const LinearProgressIndicator(),
              if (paywall && !pairing.refused && (pairing.offline || _checked))
                Semantics(
                    liveRegion: true,
                    child: Text(
                        pairing.offline ? l.zunoPaidOffline : l.zunoPaidPending,
                        textAlign: TextAlign.center))
              else if (message.isNotEmpty && (!paywall || pairing.refused))
                Semantics(
                    liveRegion: true,
                    child: Text(message, textAlign: TextAlign.center)),
              if (pairing.importFailed && !pairing.refused && !pairing.offline)
                Text(l.tvChannelSourceFailedHelp, textAlign: TextAlign.center),
              const SizedBox(height: 20),
              Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    FilledButton.icon(
                        autofocus: true,
                        onPressed: pairing.importing || _checking
                            ? null
                            : paywall
                                ? _verify
                                : pairing.retry,
                        icon: const Icon(Icons.sync_rounded),
                        label: Text(paywall
                            ? (_checking ? l.tvChecking : l.zunoPaidVerify)
                            : pairing.importFailed ||
                                    pairing.offline ||
                                    pairing.refused
                                ? l.tvRetry
                                : l.tvRefreshStatus)),
                    // Uniquement après une licence seule, sur demande du client.
                    // Une vérification ordinaire ne remplace jamais un code.
                    if (pairing.canRequestCode &&
                        !pairing.refused &&
                        !pairing.offline)
                      OutlinedButton.icon(
                          onPressed: pairing.requestCode,
                          icon: const Icon(Icons.pin_outlined),
                          label: Text(l.tvRemoteNewCode)),
                    for (final item in [
                      if (pin.isNotEmpty) pin,
                      if (mac.isNotEmpty) mac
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
                  ]),
              if (showContact) const ZunoPaidSupport(),
            ]));
      });
}
