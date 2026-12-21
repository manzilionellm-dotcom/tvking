// =========================================================
//  tv_activation_screen.dart — Licence « The Few » (Maison Noir)
// =========================================================
//  Logo hero + tagline sobre + prix en pastille or + code d'activation
//  (mono) dans une carte + CTA or « J'ai payé — Vérifier ».
//  La veille de l'app lit le statut toute seule (quelques secondes) :
//  dès que le revendeur active la MAC, la TV se débloque.
// =========================================================
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../device/domain/display_mac.dart';
import '../../../core/app/repair_flags.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../device/data/device_identity.dart';
import '../../subscription/data/remote_activation_watch.dart';
import '../../subscription/data/subscription_state.dart';
import '../../pricing/presentation/tv_pricing_card.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import 'tv_components.dart';
import 'tv_source_setup.dart';
import 'zuno_atlas.dart' show zunoAtlasEnabled;

class TvActivationScreen extends StatefulWidget {
  const TvActivationScreen({super.key});

  @override
  State<TvActivationScreen> createState() => _TvActivationScreenState();
}

class _TvActivationScreenState extends State<TvActivationScreen> {
  String _mac = '…';
  bool _busy = false;
  bool _copied = false;

  @override
  void initState() {
    super.initState();
    // Atlas confirme l’identité dans sa propre carte d’activation.
    if (!zunoAtlasEnabled) {
      DeviceIdentity.instance.mac.then((String m) {
        if (mounted) setState(() => _mac = m);
      });
    }
    SubscriptionState.instance.addListener(_onSub);
    // La veille unique (RemoteActivationWatch) lit le statut.
    // Cet écran n'envoie plus de heartbeat toutes les 5 secondes.
  }

  void _onSub() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    SubscriptionState.instance.removeListener(_onSub);
    super.dispose();
  }

  Future<void> _check() async {
    setState(() => _busy = true);
    try {
      await SubscriptionState.instance.syncWithBackend();
      RemoteActivationWatch.instance.nudge();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _copy() {
    Clipboard.setData(
      ClipboardData(
        text: displayMac(_mac, showPrefix: RepairFlags.macShowPrefix),
      ),
    );
    setState(() => _copied = true);
    Future<void>.delayed(const Duration(seconds: 2), () {
      if (mounted) setState(() => _copied = false);
    });
  }

  @override
  Widget build(BuildContext context) {
    // Le formulaire est visible dès le premier lancement. Les informations
    // d'activation restent à côté ; seul TvGate décide ensuite de l'accès.
    // Aucun QR ni changement de route n'est nécessaire pour saisir sa liste.
    return TvSourceSetup(details: _activationColumn(context));
  }

  Widget _activationColumn(BuildContext context) {
    final String? hint = switch (SubscriptionState.instance.syncHint) {
      'offline' => context.l10n.tvNetworkUnavailableHelp,
      'expired' => context.l10n.tvCodeInactive,
      'frozen' => context.l10n.subFrozenMsg,
      'banned' => context.l10n.tvStatusBanned,
      _ => null,
    };
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        const TvLogo(width: 180),
        const SizedBox(height: 26),
        Text(
          context.l10n.tvActivationTagline,
          textAlign: TextAlign.center,
          style: TvAppTokens.of(context).ui(19, color: TvAppTokens.of(context).muted),
        ),
        const SizedBox(height: 22),
        // Le panel fournit les vrais tarifs. Sans configuration confirmée,
        // rien n'est affiché ; le statut serveur décide toujours de l'accès.
        TvPricingCard(
          showBlockCopy: SubscriptionState.instance.status == SubscriptionStatus.trialExpired,
        ),
        const SizedBox(height: 38),

        if (!zunoAtlasEnabled) ...<Widget>[
          // ----- Carte code d'activation -----
          TvCard(
            padding: const EdgeInsets.all(28),
            child: Column(
              children: <Widget>[
                TvSectionLabel(context.l10n.tvActivationCodeLabel),
                const SizedBox(height: 14),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: <Widget>[
                    Flexible(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          displayMac(_mac, showPrefix: RepairFlags.macShowPrefix),
                          // Une MAC reste gauche → droite, même dans une UI arabe.
                          // Sinon Unicode déplace ses premiers groupes chiffrés.
                          textDirection: TextDirection.ltr,
                          style: TvAppTokens.of(context).mono(
                            38,
                            color: TvAppTokens.of(context).accentBright,
                            spacing: 2,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 16),
                    _CopyButton(copied: _copied, onSelect: _copy),
                  ],
                ),
                const SizedBox(height: 14),
                Text(
                  context.l10n.tvActivationCodeHelp,
                  textAlign: TextAlign.center,
                  style: TvAppTokens.of(context).ui(16, color: TvAppTokens.of(context).mutedDim),
                ),
              ],
            ),
          ),
          const SizedBox(height: 26),
  
        ],
        TvCtaButton(
          label: _busy ? context.l10n.tvChecking : context.l10n.tvPaidCheck,
          onSelect: _busy ? null : _check,
        ),
        if (hint != null) ...<Widget>[
          const SizedBox(height: 14),
          Text(
            hint,
            textAlign: TextAlign.center,
            style: TvAppTokens.of(context).ui(16, color: TvAppTokens.of(context).live),
          ),
        ],
        const SizedBox(height: 18),
        Text(
          context.l10n.tvActivationFooter,
          style: TvAppTokens.of(context).ui(
            TvDimens.caption,
            color: TvAppTokens.of(context).mutedDim,
            spacing: 0.5,
          ),
        ),
        const SizedBox(height: 10),
        // Positionnement « lecteur » (bouclier juridique) visible dès le gate.
        SizedBox(
          width: 540,
          child: Text(
            // Le lien affiché migre sans modifier les catalogues de traduction.
            context.l10n.tvActivationDisclaimer.replaceFirst(
              RegExp(r'[A-Za-z0-9.-]+/terms\b'),
              'api.zuno8k.com/terms',
            ),
            textAlign: TextAlign.center,
            style: TvAppTokens.of(context).ui(12, color: TvAppTokens.of(context).mutedDim),
          ),
        ),
      ],
    );
  }
}

class _CopyButton extends StatelessWidget {
  const _CopyButton({required this.copied, required this.onSelect});
  final bool copied;
  final VoidCallback onSelect;

  @override
  Widget build(BuildContext context) {
    final BorderRadius radius = BorderRadius.circular(TvTokens.rSmall);
    return TvFocusBuilder(
      onSelect: onSelect,
      scale: TvFocusScale.small,
      borderRadius: radius,
      showGlow: false,
      builder: (BuildContext context, bool focused) => Container(
        width: 44,
        height: 44,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: TvAppTokens.of(context).card,
          border: Border.all(
            color: focused
                ? TvAppTokens.of(context).accent
                : TvAppTokens.of(context).line,
            width: focused ? TvDimens.focusOutline : 1,
          ),
          borderRadius: radius,
        ),
        child: Icon(
          copied ? Icons.check_rounded : Icons.copy_rounded,
          size: 22,
          color: copied
              ? TvAppTokens.of(context).success
              : TvAppTokens.of(context).accent,
        ),
      ),
    );
  }
}
