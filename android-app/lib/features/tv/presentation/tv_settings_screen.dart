// =========================================================
//  tv_settings_screen.dart — Réglages (MAC à activer + statut)
// =========================================================
//  ESSENTIEL : la MAC de cette TV (à donner au revendeur pour l'activer) +
//  l'état de l'abonnement (lu sur le MÊME worker que le panel).
//
//  PRÉSENTATION (27/09/2026) : ANNEAU 3D — chaque rubrique est une carte
//  qui tourne (◀ ▶), OK ouvre. 1re carte « Mon appareil » : MAC + statut,
//  OK = rafraîchir le statut. Sous l'anneau, titre + description de la
//  carte au centre.
// =========================================================
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:package_info_plus/package_info_plus.dart';

import '../../ads/presentation/mobile_settings_banner.dart';
import '../../cast/data/cast_platform.dart';
import '../../../core/blackbox/black_box.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../../core/i18n/locale_repository.dart';
import '../../../core/update/build_flags.dart';
import '../../../core/update/play_store_update.dart';
import '../../../core/update/update_prompt.dart' show ZunoUpdatePrompt;
import '../../../core/update/update_service.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_comfort_schedule.dart';
import '../core/tv_ambient_director.dart';
import '../core/tv_look.dart';
import '../../device/data/device_identity.dart';
import '../../subscription/data/subscription_state.dart';
import '../../pricing/presentation/tv_pricing_card.dart';
import '../core/tv_dimens.dart';
import '../../carousel/domain/carousel_config.dart';
import '../../carousel/presentation/zuno_ring_carousel.dart';
import '../../box_extras/presentation/tv_extras_screen.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../profiles/data/profile_repository.dart';
import '../../remote/presentation/tv_remote_screen.dart';
import '../../voice/data/voice_remote_assist.dart';
import '../data/startup_preference.dart';
import 'tv_audio_diagnostic_screen.dart';
import 'tv_black_box_screen.dart';
import 'tv_profiles_screen.dart';
import 'tv_profile_label.dart';
import 'tv_legal_screen.dart';
import 'tv_parental_screen.dart';
import 'tv_recordings_screen.dart';
import 'tv_shell.dart';
import 'tv_sources_screen.dart';
import 'tv_whatsapp_support_button.dart';
import 'zuno_atlas.dart';

class TvSettingsScreen extends StatefulWidget {
  const TvSettingsScreen({super.key});

  @override
  State<TvSettingsScreen> createState() => _TvSettingsScreenState();
}

class _TvSettingsScreenState extends State<TvSettingsScreen> {
  String _mac = '…';
  bool _busy = false;

  // ----- Mise à jour in-app (bouton « qui fonctionne réellement ») -----
  // Cycle : à l'ouverture des Réglages on VÉRIFIE (silencieux) ; la ligne
  // affiche « À jour (build N) » ou « Nouvelle version N disponible — OK pour
  // installer » ; OK → téléchargement avec pourcentage → installateur
  // Android (mise à jour par-dessus, même signature). Tout est journalisé.
  _UpdState _upd = _UpdState.checking;
  UpdateInfo? _updInfo;

  /// Place libre (Mo) affichée par l'avertissement « peu de place ».
  int _updFreeMb = 0;

  /// L'avertissement n'est montré qu'une fois : le OK suivant installe.
  bool _updStorageWarned = false;
  int _updPct = 0;
  String _current = '';
  bool _remoteAi = false;

  @override
  void initState() {
    super.initState();
    // Atlas confirme l’identité dans sa propre carte d’activation.
    if (!zunoAtlasEnabled) {
      DeviceIdentity.instance.mac.then((String m) {
        if (mounted) setState(() => _mac = m);
      });
    }
    StartupPreference.instance.load().then((_) {
      if (mounted) setState(() {});
    });
    ProfileRepository.instance.addListener(_onProfile);
    SubscriptionState.instance.addListener(_onProfile);
    unawaited(
      VoiceRemoteAssist.load().then((bool on) {
        if (mounted) setState(() => _remoteAi = on);
      }),
    );
    // Atlas vérifie déjà sa propre édition au démarrage et à la demande.
    if (!ZunoUpdatePrompt.enabled) _checkUpdate();
  }

  @override
  void dispose() {
    ProfileRepository.instance.removeListener(_onProfile);
    SubscriptionState.instance.removeListener(_onProfile);
    super.dispose();
  }

  void _onProfile() {
    if (mounted) setState(() {});
  }

  Future<void> _toggleStartup() async {
    final bool next = !StartupPreference.instance.openLastChannel;
    BlackBox.instance.info('DEMARRAGE', next ? 'dernière chaîne' : 'accueil');
    await StartupPreference.instance.setOpenLastChannel(next);
    if (mounted) setState(() {});
  }

  Future<void> _checkUpdate() async {
    setState(() => _upd = _UpdState.checking);
    try {
      final PackageInfo p = await PackageInfo.fromPlatform();
      _current = p.version; // numéro visible (88, 89, 90…)
    } catch (_) {}
    if (!mounted) return;
    // L'updater APK est volontairement désactivé dans un AAB. Son résultat
    // null ne signifie donc PAS « à jour » : la vérification revient au Store.
    if (kIsPlayBuild) {
      setState(() => _upd = _UpdState.playStore);
      return;
    }
    final UpdateCheckResult result =
        await UpdateService.instance.checkDetailed();
    final UpdateInfo? u = result.manifest == null
        ? null
        : UpdateInfo.fromManifest(result.manifest!);
    if (!mounted) return;
    setState(() {
      _updInfo = u;
      _upd = switch (result.status) {
        UpdateCheckStatus.available => _UpdState.available,
        UpdateCheckStatus.upToDate => _UpdState.upToDate,
        UpdateCheckStatus.unavailable ||
        UpdateCheckStatus.unsupported =>
          _UpdState.failed,
      };
    });
    // Nouvelle version : on commence le téléchargement TOUT DE SUITE, en
    // arrière-plan (s'il n'est pas déjà fait au démarrage de la box). Quand
    // le client appuie, l'installateur s'ouvre sans attendre.
    if (u != null) unawaited(UpdateService.instance.prefetch(u));
  }

  Future<void> _onUpdatePressed() async {
    switch (_upd) {
      case _UpdState.playStore:
      case _UpdState.playStoreUnavailable:
        setState(() => _upd = _UpdState.checking);
        final bool opened = await openPlayStoreUpdate();
        if (mounted) {
          setState(() => _upd =
              opened ? _UpdState.playStore : _UpdState.playStoreUnavailable);
        }
        return;
      case _UpdState.checking:
      case _UpdState.downloading:
        return; // déjà en cours
      case _UpdState.upToDate:
      case _UpdState.failed:
        await _checkUpdate(); // re-vérifie à la demande
        // L'appui est une demande de mise à jour : si une nouvelle version
        // vient d'être trouvée, continuer sans exiger un deuxième appui.
        if (mounted && _upd == _UpdState.available) await _onUpdatePressed();
        return;
      // Autorisation donnée dans Android : OK relance l'installateur
      // avec l'APK déjà téléchargé et vérifié.
      case _UpdState.permission:
      case _UpdState.storage:
      case _UpdState.available:
        final UpdateInfo? u = _updInfo;
        if (u == null) return;
        // Android ne dit pas pourquoi il refuse d'installer. On prévient
        // AVANT, avec le chiffre, sans jamais bloquer la mise à jour.
        if (!_updStorageWarned) {
          final int? freeMb = await UpdateService.instance.tightStorageMb(u);
          if (!mounted) return;
          if (freeMb != null) {
            setState(() {
              _updStorageWarned = true;
              _updFreeMb = freeMb;
              _upd = _UpdState.storage;
            });
            return;
          }
        }
        BlackBox.instance.info(
          'MAJ',
          'installation demandée → build ${u.versionCode}',
        );
        setState(() {
          _upd = _UpdState.downloading;
          _updPct = 0;
        });
        final bool ok = await UpdateService.instance.downloadAndInstall(
          u,
          onProgress: (double p) {
            final int pct = (p * 100).round();
            if (mounted && pct != _updPct) setState(() => _updPct = pct);
          },
        );
        if (!mounted) return;
        // Si l'installateur s'est ouvert, Android prend la main : l'app sera
        // relancée par le système une fois la mise à jour installée.
        setState(
          () => _upd = ok
              ? _UpdState.available
              : (UpdateService.instance.needsInstallPermission
                  ? _UpdState.permission
                  : _UpdState.failed),
        );
        return;
    }
  }

  // ----- Langue -----
  // `null` = Automatique : l'app suit la langue de la TV (cas normal). Chaque
  // OK passe à la langue suivante de la liste, puis revient à Automatique.
  // Le libellé de chaque langue est dans SA langue (« Deutsch », « 中文 »)
  // pour qu'un client reconnaisse la sienne même si l'app est dans une
  // langue qu'il ne lit pas.
  String _languageLabel(BuildContext context) {
    final Locale? cur = LocaleRepository.instance.locale;
    if (cur == null) return context.l10n.tvLanguageAuto;
    return LocaleRepository.localeLabels[cur.languageCode] ?? cur.languageCode;
  }

  Future<void> _nextLanguage() async {
    const List<Locale> all = LocaleRepository.supportedLocales;
    final Locale? cur = LocaleRepository.instance.locale;
    Locale? next;
    if (cur == null) {
      next = all.first;
    } else {
      final int i = all.indexWhere(
        (Locale l) => l.languageCode == cur.languageCode,
      );
      next = (i < 0 || i + 1 >= all.length) ? null : all[i + 1];
    }
    BlackBox.instance.info('LANGUE', 'choix : ${next?.languageCode ?? 'auto'}');
    await LocaleRepository.instance.setLocale(next);
    if (mounted) setState(() {});
  }

  String _ambientLabel(BuildContext context) {
    return TvAmbientDirector.instance.choice == TvAmbientChoice.auto
        ? context.l10n.tvAmbientAuto
        : context.l10n.tvAmbientOff;
  }

  String _comfortLabel(BuildContext context) {
    switch (TvComfortSchedule.instance.choice) {
      case TvComfortChoice.day:
        return context.l10n.tvComfortDay;
      case TvComfortChoice.evening:
        return context.l10n.tvComfortEvening;
      case TvComfortChoice.night:
        return context.l10n.tvComfortNight;
      case TvComfortChoice.auto:
        return context.l10n.tvComfortAuto;
    }
  }

  Future<void> _toggleRemoteAi() async {
    final bool next = !_remoteAi;
    await VoiceRemoteAssist.setEnabled(next);
    if (mounted) setState(() => _remoteAi = VoiceRemoteAssist.enabled);
  }

  String _updateLabel(BuildContext context) {
    switch (_upd) {
      case _UpdState.playStore:
        return context.l10n.updatePlayStoreHelp;
      case _UpdState.playStoreUnavailable:
        return context.l10n.updatePlayStoreUnavailable;
      case _UpdState.checking:
        return context.l10n.tvUpdateChecking;
      case _UpdState.upToDate:
        return _current.isEmpty
            ? context.l10n.tvUpdateUpToDateNoVersion
            : context.l10n.tvUpdateUpToDate(_current);
      case _UpdState.available:
        return context.l10n.tvUpdateAvailable(_updInfo?.versionName ?? '');
      case _UpdState.downloading:
        return context.l10n.tvUpdateDownloading(_updPct.toString());
      case _UpdState.failed:
        return context.l10n.tvUpdateFailed;
      case _UpdState.permission:
        return context.l10n.tvUpdateAllowInstall;
      case _UpdState.storage:
        return context.l10n.tvUpdateLowStorage(_updFreeMb.toString());
    }
  }

  Future<void> _refresh() async {
    setState(() => _busy = true);
    if (zunoAtlasEnabled) refreshZunoLicense();
    await SubscriptionState.instance.syncWithBackend();
    if (mounted) setState(() => _busy = false);
  }

  ({String label, Color color}) _statusOf(BuildContext context) {
    if (kFreeZunoPlayer &&
        SubscriptionState.instance.status != SubscriptionStatus.banned &&
        SubscriptionState.instance.status != SubscriptionStatus.frozen) {
      return (label: zunoPlayerLabel(context), color: TvAppTokens.of(context).success);
    }
    switch (SubscriptionState.instance.status) {
      // Mêmes teintes que la barre d'accueil (_license) : le thème
      // clair du panel les recolore, un vert/bleu/ambre en dur non.
      case SubscriptionStatus.paid:
        return (
          label: context.l10n.tvStatusPaid,
          color: TvAppTokens.of(context).success,
        );
      case SubscriptionStatus.trialActive:
        final int d = SubscriptionState.instance.trialDaysRemaining;
        return (
          label: context.l10n.tvStatusTrial(d),
          color: TvAppTokens.of(context).accentBright,
        );
      case SubscriptionStatus.trialExpired:
        return (
          label: context.l10n.tvStatusTrialExpired,
          color: TvAppTokens.of(context).live,
        );
      case SubscriptionStatus.frozen:
        return (
          label: context.l10n.tvStatusFrozen,
          color: TvAppTokens.of(context).live,
        );
      case SubscriptionStatus.banned:
        return (
          label: context.l10n.tvStatusBanned,
          color: TvAppTokens.of(context).live,
        );
      case SubscriptionStatus.unknown:
        return (
          label: context.l10n.tvStatusUnknown,
          color: TvAppTokens.of(context).mutedDim
        );
    }
  }

  // ----- Anneau 3D (demande du propriétaire 27/09/2026) -----
  // Les Réglages ne sont plus une liste : chaque rubrique est une CARTE sur
  // l'anneau 3D de Zuno (ZunoRingCarousel). ◀ ▶ fait tourner, OK ouvre.
  // Sous l'anneau, le titre et la description de la carte au centre.
  static const CarouselConfig _ringConfig = CarouselConfig(
    cardWidth: 210,
    cardAspect: 0.78, // carte « portrait » courte : icône + titre + valeur
  );
  int _focusIndex = 0;

  List<_SettingEntry> _entries(BuildContext context) {
    final ({String label, Color color}) st = _statusOf(context);
    final int channels = PlaylistRepository.instance.currentChannels.length;
    void open(Widget page) => Navigator.of(context)
            .push(MaterialPageRoute<void>(builder: (_) => TvShell(child: page)))
            .then((_) {
          if (mounted) setState(() {}); // compteurs à jour au retour
        });
    return <_SettingEntry>[
      if (zunoAtlasEnabled && !ProfileRepository.instance.activeIsKids)
        _SettingEntry(
          icon: Icons.pin_outlined,
          title: context.l10n.tvActivationCodeLabel,
          value: 'ZUNO',
          description: context.l10n.tvRefreshStatus,
          onSelect: () => showZunoActivation(context),
        ),
      _SettingEntry(
        icon: Icons.tv_rounded,
        title: context.l10n.tvDeviceCard,
        value: zunoAtlasEnabled ? null : _mac,
        mono: true,
        value2: _busy ? context.l10n.tvChecking : st.label,
        value2Color: _busy ? TvAppTokens.of(context).muted : st.color,
        description: zunoAtlasEnabled ? context.l10n.tvRefreshStatus :
            '${context.l10n.tvDeviceAddressHelp}  ·  OK = ${context.l10n.tvRefreshStatus}',
        onSelect: _busy ? () {} : _refresh,
      ),
      if (ZunoUpdatePrompt.enabled)
        _SettingEntry(
          icon: Icons.system_update_alt_rounded,
          title: context.l10n.tvUpdateTitle,
          description: context.l10n.aboutCheckUpdates,
          onSelect: () => ZunoUpdatePrompt.check(context),
        ),
      if (!kIsPlayBuild)
        _SettingEntry(
          icon: Icons.local_offer_outlined,
          title: context.l10n.pricingOffersTitle,
          description: context.l10n.pricingOffersTitle,
          onSelect: () => open(const TvPricingScreen()),
        ),
      _SettingEntry(
        icon: Icons.settings_remote_rounded,
        title: context.l10n.tvRemoteTitle,
        description: context.l10n.tvSettingsRemote,
        onSelect: () => open(const TvRemoteScreen()),
      ),
      _SettingEntry(
        icon: Icons.auto_awesome_rounded,
        title: context.l10n.tvExtras,
        description: context.l10n.tvExtrasHelp,
        onSelect: () => open(const TvExtrasScreen()),
      ),
      _SettingEntry(
        icon: Icons.play_circle_outline_rounded,
        title: context.l10n.tvStartupTitle,
        value: StartupPreference.instance.openLastChannel
            ? context.l10n.tvStartupLast
            : context.l10n.tvStartupHome,
        description: StartupPreference.instance.openLastChannel
            ? context.l10n.tvStartupHelpLast
            : context.l10n.tvStartupHelpHome,
        onSelect: _toggleStartup,
      ),
      _SettingEntry(
        icon: Icons.dns_rounded,
        title: context.l10n.tvMySources,
        value: context.l10n.tvSourceChannels(channels),
        description: context.l10n.tvSettingsSources,
        onSelect: () => open(const TvSourcesScreen()),
      ),
      _SettingEntry(
        icon: Icons.video_library_rounded,
        title: context.l10n.tvMyRecordings,
        description: context.l10n.tvSettingsRecordingsHint,
        onSelect: () => open(const TvRecordingsScreen()),
      ),
      _SettingEntry(
        icon: Icons.switch_account_rounded,
        title: context.l10n.tvProfiles,
        value: tvProfileLabel(context, ProfileRepository.instance.active),
        description: context.l10n.tvProfilesSettingsHelp,
        onSelect: () => open(const TvProfilesScreen()),
      ),
      _SettingEntry(
        icon: Icons.child_care_rounded,
        title: context.l10n.tvParentalTitle,
        description: context.l10n.tvSettingsParental,
        onSelect: () => open(const TvParentalScreen()),
      ),
      if (!ZunoUpdatePrompt.enabled)
        _SettingEntry(
          icon: _upd == _UpdState.available
              ? Icons.system_update_rounded
              : Icons.update_rounded,
          title: kIsPlayBuild
              ? context.l10n.updateOpenPlayStore
              : context.l10n.tvUpdateTitle,
          value: _updateShort(),
          value2Color: _upd == _UpdState.available
              ? TvAppTokens.of(context).accentBright
              : null,
          description: _updateLabel(context),
          onSelect: _onUpdatePressed,
        ),
      _SettingEntry(
        icon: Icons.auto_awesome_outlined,
        title: context.l10n.tvLookTitle,
        value: TvLook.instance.ghost
            ? context.l10n.tvLookGhost
            : context.l10n.tvLookComfort,
        description: context.l10n.tvLookHelp,
        onSelect: () {
          unawaited(TvLook.instance.toggle());
        },
      ),
      _SettingEntry(
        icon: Icons.wb_twilight_rounded,
        title: context.l10n.tvAmbientTitle,
        value: _ambientLabel(context),
        description: context.l10n.tvAmbientHelp,
        onSelect: () {
          unawaited(TvAmbientDirector.instance.cycle().then((_) {
            if (mounted) setState(() {});
          }));
        },
      ),
      _SettingEntry(
        icon: Icons.bedtime_outlined,
        title: context.l10n.tvComfortTitle,
        value: _comfortLabel(context),
        description: context.l10n.tvComfortHelp,
        onSelect: () {
          unawaited(TvComfortSchedule.instance.cycle());
        },
      ),
      _SettingEntry(
        icon: Icons.language_rounded,
        title: context.l10n.tvLanguage,
        value: _languageLabel(context),
        description: context.l10n.tvSettingsLanguage(_languageLabel(context)),
        onSelect: _nextLanguage,
      ),
      _SettingEntry(
        icon: Icons.mic_none_rounded,
        title: context.l10n.tvVoiceRemoteAi,
        value: _remoteAi
            ? context.l10n.tvVoiceRemoteAiOn
            : context.l10n.tvVoiceRemoteAiOff,
        value2Color: _remoteAi
            ? TvAppTokens.of(context).accentBright
            : TvAppTokens.of(context).mutedDim,
        description: context.l10n.tvVoiceRemoteAiHelp,
        onSelect: _toggleRemoteAi,
      ),
      _SettingEntry(
        icon: Icons.flight_takeoff_rounded,
        title: context.l10n.tvBlackBoxTitle,
        description: context.l10n.tvSettingsBlackBox,
        onSelect: () => open(const TvBlackBoxScreen()),
      ),
      _SettingEntry(
        icon: Icons.graphic_eq_rounded,
        title: context.l10n.tvAudioDiagnostic,
        description: context.l10n.tvAudioDiagnosticHelp,
        onSelect: () => open(const TvAudioDiagnosticScreen()),
      ),
      _SettingEntry(
        icon: Icons.gavel_rounded,
        title: context.l10n.tvLegalTitle,
        description: context.l10n.tvSettingsLegal,
        onSelect: () => open(const TvLegalScreen()),
      ),
    ];
  }

  /// Valeur courte de la carte « Mise à jour » : chiffres et symboles
  /// seulement (rien à traduire) — le texte complet est sous l'anneau.
  String _updateShort() {
    switch (_upd) {
      case _UpdState.playStore:
      case _UpdState.playStoreUnavailable:
        return _current.isEmpty ? 'Google Play' : 'v$_current';
      case _UpdState.checking:
        return '…';
      case _UpdState.upToDate:
        return _current.isEmpty ? '✓' : 'v$_current  ✓';
      case _UpdState.available:
        return '→ v${_updInfo?.versionName ?? ''}';
      case _UpdState.downloading:
        return '$_updPct %';
      case _UpdState.failed:
        return '⚠';
      case _UpdState.storage:
        return '⚠';
      case _UpdState.permission:
        return '🔒';
    }
  }

  @override
  Widget build(BuildContext context) {
    final List<_SettingEntry> entries = _entries(context);
    final _SettingEntry cur = entries[_focusIndex.clamp(0, entries.length - 1)];
    const CarouselConfig cfg = _ringConfig;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: <Widget>[
            Text(
              context.l10n.tvNavSettings,
              style: TextStyle(
                fontSize: TvDimens.displayM,
                fontWeight: FontWeight.w800,
                color: TvAppTokens.of(context).text,
              ),
            ),
            const Spacer(),
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                context.l10n.tvRingHint,
                style: TvAppTokens.of(context).ui(
                  TvDimens.caption,
                  color: TvAppTokens.of(context).mutedDim,
                  spacing: 0.6,
                ),
              ),
            ),
          ],
        ),
        Expanded(
          child: Center(
            child: ZunoRingCarousel.builder(
              itemCount: entries.length,
              config: cfg,
              autofocus: true,
              initialIndex: _focusIndex,
              semanticLabel: (int i) => entries[i].title,
              cardKey: (int i) => 'settings-$i',
              onFocusIndex: (int i) => setState(() => _focusIndex = i),
              onSelectedIndex: (int i) => entries[i].onSelect(),
              cardBuilder: (BuildContext c, int i, bool selected) =>
                  _SettingCard(
                entry: entries[i],
                width: cfg.cardWidth,
                height: cfg.cardHeight,
                elevated: selected,
              ),
            ),
          ),
        ),
        // ----- Texte de la carte au centre (fondu à chaque changement) -----
        SizedBox(
          height: 92,
          child: AnimatedSwitcher(
            duration: const Duration(milliseconds: 220),
            child: Column(
              key: ValueKey<int>(_focusIndex),
              children: <Widget>[
                Text(
                  cur.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TvAppTokens.of(context).display(
                    TvDimens.headline,
                    weight: FontWeight.w500,
                    spacing: 0.4,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  cur.description,
                  textAlign: TextAlign.center,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TvAppTokens.of(context)
                      .ui(
                        TvDimens.body,
                        color: TvAppTokens.of(context).muted,
                      )
                      .copyWith(height: 1.35),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 8),
        // Le contact reste accessible après activation, sans ouvrir un
        // diagnostic ni recopier les identifiants de la liste du client.
        const TvWhatsAppSupportButton(),
        if (kFreeZunoPlayer && CastPlatform.isAndroidHandset &&
            SubscriptionState.instance.allowPlayerAds)
          const SevenMotionAdsBanner(),
        // ----- Avertissement « lecteur » toujours visible (bas de page) -----
        Text(
          context.l10n.tvPlayerDisclaimer,
          textAlign: TextAlign.center,
          maxLines: 2,
          style: TvAppTokens.of(context)
              .ui(
                TvDimens.caption,
                color: TvAppTokens.of(context).mutedDim,
              )
              .copyWith(height: 1.4),
        ),
      ],
    );
  }
}

/// Une rubrique des Réglages = une carte de l'anneau.
class _SettingEntry {
  const _SettingEntry({
    required this.icon,
    required this.title,
    required this.description,
    required this.onSelect,
    this.value,
    this.value2,
    this.value2Color,
    this.mono = false,
  });

  final IconData icon;
  final String title;
  final String description;
  final VoidCallback onSelect;

  /// Valeur affichée sur la carte (MAC, nombre de chaînes, langue…).
  final String? value;

  /// 2e ligne optionnelle (ex. statut de l'abonnement, en couleur).
  final String? value2;
  final Color? value2Color;

  /// Valeur en police à chasse fixe (MAC : chaque caractère lisible).
  final bool mono;
}

/// Carte d'une rubrique — même charte que les affiches du carrousel :
/// dégradé noir → or très sourd, filet or, titre en capitales.
class _SettingCard extends StatelessWidget {
  const _SettingCard({
    required this.entry,
    required this.width,
    required this.height,
    required this.elevated,
  });

  final _SettingEntry entry;
  final double width;
  final double height;
  final bool elevated;

  static const BorderRadius _radius = BorderRadius.all(
    Radius.circular(TvDimens.cardRadius),
  );

  @override
  Widget build(BuildContext context) {
    final Color top = Color.lerp(TvAppTokens.of(context).card,
        TvAppTokens.of(context).accentDeep, 0.12)!;
    final String? value = entry.value;
    final String? value2 = entry.value2;
    return Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        borderRadius: _radius,
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: <Color>[top, TvAppTokens.of(context).bg],
        ),
        border: Border.all(color: TvAppTokens.of(context).tileBorder),
        boxShadow: elevated
            ? <BoxShadow>[
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.6),
                  blurRadius: TvDimens.focusElevBlur,
                  offset: const Offset(0, TvDimens.focusElevDy),
                ),
              ]
            : null,
      ),
      child: DecoratedBox(
        decoration: BoxDecoration(
          borderRadius: _radius,
          gradient: TvAppTokens.of(context).brandGlow,
        ),
        child: Padding(
          padding: const EdgeInsets.all(TvDimens.gutter),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              // Pastille d'icône : cercle or très léger, liseré or.
              Container(
                width: 52,
                height: 52,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: TvAppTokens.of(context).accent.withValues(alpha: 0.12),
                  border: Border.all(
                    color:
                        TvAppTokens.of(context).accent.withValues(alpha: 0.35),
                  ),
                ),
                child: Icon(entry.icon,
                    size: 26, color: TvAppTokens.of(context).accentBright),
              ),
              const Spacer(),
              SizedBox(
                width: 28,
                height: 2,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: TvAppTokens.of(context).accent,
                    borderRadius: const BorderRadius.all(Radius.circular(1)),
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Text(
                entry.title.toUpperCase(),
                // 19 px sur 3 lignes : les mots longs (« ENREGISTREMENTS »,
                // « MENTIONS LÉGALES & CONDITIONS ») tiennent en entier.
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
                style: TvAppTokens.of(context)
                    .display(
                      TvDimens.titleS,
                      weight: FontWeight.w500,
                      spacing: 0.6,
                    )
                    .copyWith(height: 1.12),
              ),
              if (value != null) ...<Widget>[
                const SizedBox(height: 8),
                Text(
                  value,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  // La valeur monospace est la MAC : son ordre est invariant.
                  textDirection: entry.mono ? TextDirection.ltr : null,
                  style: entry.mono
                      ? TvAppTokens.of(context).mono(
                          TvDimens.caption,
                          color: TvAppTokens.of(context).text,
                          spacing: 0.5,
                        )
                      : TvAppTokens.of(context).ui(
                          TvDimens.caption,
                          weight: FontWeight.w500,
                          color:
                              entry.value2 == null && entry.value2Color != null
                                  ? entry.value2Color!
                                  : TvAppTokens.of(context).muted,
                          spacing: 0.4,
                        ),
                ),
              ],
              if (value2 != null) ...<Widget>[
                const SizedBox(height: 4),
                Text(
                  value2,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TvAppTokens.of(context).ui(
                    TvDimens.caption,
                    weight: FontWeight.w600,
                    color: entry.value2Color ?? TvAppTokens.of(context).muted,
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

/// États du bouton de mise à jour des Réglages.
enum _UpdState {
  playStore,
  playStoreUnavailable,
  checking,
  upToDate,
  available,
  downloading,
  failed,
  permission,

  /// Peu de place sur la box : on prévient, un deuxième OK continue.
  storage,
}
