// =========================================================
//  tv_novatube_welcome_screen.dart — « Bienvenue sur NovaTube »
// =========================================================
//  NovaTube est un lecteur gratuit : l'utilisateur ajoute directement
//  sa liste M3U ou ses identifiants Xtream dans les formulaires existants.
//  TvGate ouvre ensuite l'accueil sans licence payante ni code d'accès.
//  Les blocages explicites d'appareil restent gérés par SubscriptionState.
//
//  Le code appareil `MK:…` reste stable et permet l'association facultative
//  d'une liste à distance. Le bouton de synchronisation ne conditionne pas
//  l'ajout d'un lien personnel. Un éventuel code d'assistance sert seulement
//  à récupérer l'association d'une installation après effacement des données.
// =========================================================
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/app/app_platform.dart';
import '../../../core/app/novatube_tv_edition.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../../l10n/generated/app_localizations.dart';
import '../../device/data/device_identity.dart';
import '../../device/domain/display_mac.dart';
import '../../playlists/data/remote_source_repository.dart';
import '../../playlists/domain/open_source_input.dart';
import '../../subscription/data/novatube_atlas.dart';
import '../../subscription/data/remote_activation_watch.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_tokens.dart';
import 'tv_add_source_screen.dart';
import 'tv_components.dart';
import 'tv_novatube_pairing_card.dart';
import 'tv_shell.dart';

class TvNovatubeWelcomeScreen extends StatefulWidget {
  const TvNovatubeWelcomeScreen({this.deviceOnly = false, super.key});

  final bool deviceOnly;

  @override
  State<TvNovatubeWelcomeScreen> createState() =>
      _TvNovatubeWelcomeScreenState();
}

class _TvNovatubeWelcomeScreenState extends State<TvNovatubeWelcomeScreen> {
  String? _deviceCode;
  bool _busy = false;
  bool _legacy = false;
  static const bool _quickPairing =
      kNovatubeTv && bool.fromEnvironment('NOVATUBE_QUICK_PAIRING');

  @override
  void initState() {
    super.initState();
    DeviceIdentity.instance.mac.then((String mac) {
      if (mounted)
        setState(() => _deviceCode = displayMac(mac, showPrefix: true));
    });
    // Une seule veille réseau assure la synchronisation, y compris pendant
    // le décompte du code. La carte ne déclenche aucun import elle-même.
    SubscriptionState.instance.addListener(_onStatus);
    if (_quickPairing) {
      NovatubeAtlas.instance.recoveryCode.addListener(_onStatus);
      RemoteSourceRepository.syncing.addListener(_onStatus);
    }
  }

  void _onStatus() {
    if (mounted) setState(() {});
  }

  Future<void> _copyDeviceCode(String code) async {
    final AppLocalizations l10n = context.l10n;
    String message;
    try {
      await Clipboard.setData(ClipboardData(text: code));
      message = l10n.idCopied(code);
    } on PlatformException {
      message = l10n.novatubeCopyCodeFailed;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..removeCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  void dispose() {
    SubscriptionState.instance.removeListener(_onStatus);
    if (_quickPairing) {
      NovatubeAtlas.instance.recoveryCode.removeListener(_onStatus);
      RemoteSourceRepository.syncing.removeListener(_onStatus);
    }
    super.dispose();
  }

  /// Une seule vérification à la demande. Le bouton est désactivé pendant
  /// l'appel : appuyer dix fois ne lance pas dix requêtes.
  Future<void> _syncPlaylists() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await SubscriptionState.instance.syncWithBackend();
      RemoteActivationWatch.instance.nudge();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Ouvre l'écran d'ajout existant, directement sur le bon formulaire.
  /// Au retour, TvGate réévalue tout seul (il écoute les chaînes).
  void _openEntry(OpenEntryMode mode) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => TvShell(child: TvAddSourceScreen(initialMode: mode)),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final TvAppTokens t = TvAppTokens.of(context);
    final AppLocalizations l10n = context.l10n;
    final _AccessLine access = _AccessLine.of(l10n);
    final String? code = _deviceCode;
    // Un seul identifiant sur l'accueil. Les installations à récupérer,
    // les blocages et la rubrique « Mon appareil » gardent leur accès dédié.
    final bool eligible = _quickPairing && !widget.deviceOnly && access.ok &&
        NovatubeAtlas.instance.recoveryCode.value == null;
    final bool linked = eligible && NovatubeAtlas.instance.hasPanelList;
    final bool receiving = linked && RemoteSourceRepository.syncing.value;
    final bool quick = eligible && !_legacy && !linked;
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        // Deux boutons côte à côte sur une TV, l'un sous l'autre sur un
        // écran étroit (téléphone en portrait, fenêtre réduite).
        final bool wide = constraints.maxWidth >= 720;
        final List<Widget> entries = <Widget>[
          _BigEntryButton(
            key: const ValueKey<String>('novatube-welcome-m3u'),
            icon: Icons.playlist_add_rounded,
            label: l10n.novatubeAddM3u,
            // Le premier bouton reçoit le focus : la télécommande est
            // immédiatement utilisable, sans chercher où l'on se trouve.
            autofocus: !quick,
            onSelect: () => _openEntry(OpenEntryMode.m3u),
          ),
          _BigEntryButton(
            key: const ValueKey<String>('novatube-welcome-xtream'),
            icon: Icons.vpn_key_rounded,
            label: l10n.novatubeXtreamLogin,
            onSelect: () => _openEntry(OpenEntryMode.xtream),
          ),
        ];
        return SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 28),
          child: ConstrainedBox(
            constraints: BoxConstraints(
              minHeight: constraints.hasBoundedHeight
                  ? constraints.maxHeight - 56
                  : 0,
            ),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 820),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    const TvLogo(width: 300),
                    const SizedBox(height: 22),
                    Text(
                      widget.deviceOnly
                          ? l10n.tvDeviceCard
                          : l10n.novatubeWelcomeTitle,
                      textAlign: TextAlign.center,
                      style: t.display(34, color: t.text),
                    ),
                    if (!widget.deviceOnly) ...[
                      const SizedBox(height: 10),
                      if (quick)
                        TvNovatubePairingCard(
                          onLegacy: () => setState(() => _legacy = true),
                        )
                      else
                        Text(
                          receiving
                              ? l10n.tvChannelLoadingTitle
                              : l10n.novatubeWelcomeSubtitle,
                          textAlign: TextAlign.center,
                          style: t.ui(18, color: t.muted),
                        ),
                      const SizedBox(height: 28),
                      if (wide)
                        Row(
                          children: <Widget>[
                            Expanded(child: entries[0]),
                            const SizedBox(width: 20),
                            Expanded(child: entries[1]),
                          ],
                        )
                      else ...<Widget>[
                        entries[0],
                        const SizedBox(height: 16),
                        entries[1],
                      ],
                    ],
                    const SizedBox(height: 30),
                    if (quick || receiving)
                      _AccessStatus(line: access)
                    else ...[
                      TvCard(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 28,
                          vertical: 22,
                        ),
                        child: Column(
                          children: <Widget>[
                            TvSectionLabel(l10n.novatubeDeviceCodeLabel),
                            const SizedBox(height: 10),
                            Wrap(
                              alignment: WrapAlignment.center,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              spacing: 12,
                              children: <Widget>[
                                FittedBox(
                                  fit: BoxFit.scaleDown,
                                  child: Text(
                                    code ?? '…',
                                    // Un code reste gauche → droite, même en arabe.
                                    textDirection: TextDirection.ltr,
                                    style: t.mono(
                                      34,
                                      color: t.accentBright,
                                      spacing: 2,
                                    ),
                                  ),
                                ),
                                // Sur téléphone, le bouton peut passer sous le code en portrait.
                                if (!AppPlatform.isTv)
                                  OutlinedButton.icon(
                                    key: const ValueKey<String>(
                                      'novatube-welcome-copy-code',
                                    ),
                                    onPressed: code == null
                                        ? null
                                        : () => _copyDeviceCode(code),
                                    style: OutlinedButton.styleFrom(
                                      foregroundColor: t.accentBright,
                                      minimumSize: const Size(48, 48),
                                    ),
                                    icon: const Icon(Icons.copy_rounded),
                                    label: Text(l10n.novatubeCopyCode),
                                  ),
                              ],
                            ),
                            const SizedBox(height: 10),
                            Text(
                              l10n.novatubeDeviceCodeHelp,
                              textAlign: TextAlign.center,
                              style: t.ui(15, color: t.mutedDim),
                            ),
                            const SizedBox(height: 16),
                            _AccessStatus(line: access),
                            // Données de l'app effacées : la fiche Atlas est
                            // protégée. Ce code temporaire permet au revendeur
                            // de la réassocier en conservant les listes.
                            ValueListenableBuilder<String?>(
                              valueListenable:
                                  NovatubeAtlas.instance.recoveryCode,
                              builder: (BuildContext context, String? code, _) =>
                                  code == null
                                  ? const SizedBox.shrink()
                                  : Padding(
                                      padding: const EdgeInsets.only(top: 12),
                                      child: Text(
                                        l10n.novatubeRecoveryCode(code),
                                        textAlign: TextAlign.center,
                                        style: t.mono(18, color: t.accentBright),
                                      ),
                                    ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 22),
                      SizedBox(
                        width: 360,
                        child: TvCtaButton(
                          key: const ValueKey<String>('novatube-welcome-sync'),
                          autofocus: widget.deviceOnly,
                          label: _busy
                              ? l10n.tvChecking
                              : l10n.novatubeSyncPlaylists,
                          onSelect: _busy ? null : _syncPlaylists,
                        ),
                      ),
                    ],
                    const SizedBox(height: 22),
                    Text(
                      l10n.novatubePlayerNotice,
                      textAlign: TextAlign.center,
                      style: t.ui(13, color: t.mutedDim),
                    ),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}

/// Grand bouton d'entrée (M3U ou Xtream). Focus télécommande net : fond
/// relevé + bordure turquoise vive, comme la ligne sélectionnée de la
/// capture de référence. Hauteur généreuse : lisible à 3 m.
class _BigEntryButton extends StatelessWidget {
  const _BigEntryButton({
    super.key,
    required this.icon,
    required this.label,
    required this.onSelect,
    this.autofocus = false,
  });

  final IconData icon;
  final String label;
  final VoidCallback onSelect;
  final bool autofocus;

  @override
  Widget build(BuildContext context) {
    final BorderRadius radius = BorderRadius.circular(TvTokens.rCard);
    return TvFocusBuilder(
      onSelect: onSelect,
      autofocus: autofocus,
      scale: TvFocusScale.small,
      borderRadius: radius,
      builder: (BuildContext context, bool focused) {
        final TvAppTokens t = TvAppTokens.of(context);
        return AnimatedContainer(
          duration: const Duration(milliseconds: 140),
          height: 118,
          padding: const EdgeInsets.symmetric(horizontal: 22),
          decoration: BoxDecoration(
            color: focused ? t.sel : t.card,
            borderRadius: radius,
            border: Border.all(
              color: focused ? t.accentBright : t.line,
              width: focused ? 2.5 : 1,
            ),
          ),
          child: Row(
            children: <Widget>[
              Icon(icon, size: 40, color: focused ? t.accentBright : t.accent),
              const SizedBox(width: 18),
              Expanded(
                child: Text(
                  label,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: t.ui(
                    21,
                    weight: FontWeight.w700,
                    color: focused ? t.text : t.muted,
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// Gratuité du lecteur, indépendante de l'ancienne licence commerciale.
/// Une indisponibilité du panel n'oblige pas à activer le lecteur ; seules
/// les suspensions explicites d'appareil remplacent le libellé gratuit.
class _AccessLine {
  const _AccessLine(this.text, this.ok);
  final String text;

  /// `true` = accès ouvert (pastille turquoise), `false` = action requise.
  final bool ok;

  static _AccessLine of(AppLocalizations l10n) {
    final SubscriptionState s = SubscriptionState.instance;
    return switch (s.status) {
      SubscriptionStatus.frozen => _AccessLine(l10n.tvStatusFrozen, false),
      SubscriptionStatus.banned => _AccessLine(l10n.tvStatusBanned, false),
      _ => _AccessLine(l10n.novatubeStatusFree, true),
    };
  }
}

class _AccessStatus extends StatelessWidget {
  const _AccessStatus({required this.line});
  final _AccessLine line;

  @override
  Widget build(BuildContext context) {
    final TvAppTokens t = TvAppTokens.of(context);
    final Color dot = line.ok ? t.accentBright : t.live;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Container(
          width: 12,
          height: 12,
          decoration: BoxDecoration(color: dot, shape: BoxShape.circle),
        ),
        const SizedBox(width: 10),
        Flexible(
          child: Text(
            line.text,
            textAlign: TextAlign.center,
            style: t.ui(17, weight: FontWeight.w600, color: t.text),
          ),
        ),
      ],
    );
  }
}
