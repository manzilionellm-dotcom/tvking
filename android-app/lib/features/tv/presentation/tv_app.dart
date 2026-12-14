import '../../cast/data/cast_platform.dart';
import '../desktop/desktop_shell.dart';
import '../../../core/i18n/somali_localizations.dart';

// =========================================================
//  tv_app.dart — Racine de DeFew TV (MaterialApp 10-foot)
// =========================================================
//  Thème sombre, typo agrandie (§6-7). L'accueil pose le squelette de
//  navigation D-pad (rail gauche focusable) — les écrans Live / Guide /
//  Films / Séries / Recherche viendront se brancher dessus (BUILD_ORDER
//  5→9), en réutilisant les briques data du mobile.
// =========================================================
import 'dart:io' show Platform, exit;

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:intl/intl.dart';

import '../../../core/app/repair_flags.dart';
import '../../../core/update/build_flags.dart';
import '../../../core/app/startup_trace.dart';
import '../../theme/data/remote_theme_repository.dart';
import '../../playlists/data/import_progress.dart';
import '../../playlists/data/remote_source_repository.dart';
import '../../../core/i18n/l10n_extension.dart';
import 'tv_localized_format.dart';
import '../../../core/i18n/locale_repository.dart';
import '../../../l10n/generated/app_localizations.dart';
import '../../channels/domain/channel.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../about/data/force_update_checker.dart';
import '../../about/presentation/forced_update_screen.dart';
import '../../ads/presentation/tv_startup_ad_gate.dart';
import '../../subscription/data/signal_inbox.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_content_refresh.dart';
import '../core/tv_remote_shortcuts.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_page_transitions.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_comfort_schedule.dart';
import '../core/tv_look.dart';
import '../core/tv_type.dart';
import '../data/greeting_repository.dart';
import 'removed_list_prompt.dart';
import 'tv_activation_screen.dart';
import 'tv_components.dart';
import 'tv_clipboard_auto_import.dart';
import 'tv_add_source_screen.dart';
import '../../profiles/data/active_profile.dart';
import 'tv_hub_screen.dart';
import 'tv_light_intro.dart';
import 'tv_live_screen.dart';
import 'tv_recordings_screen.dart';
import 'tv_player_probe.dart';
import 'tv_player_screen.dart';
import 'tv_scaled_viewport.dart';
import 'zuno_handset_navigation.dart';
import '../../pricing/presentation/handset_commerce_gate.dart';
import '../../voice/presentation/voice_hotkey.dart';
import '../../voice/presentation/voice_navigation.dart';
import 'tv_search_screen.dart';
import 'tv_settings_screen.dart';
import 'tv_sports_screen.dart';
import 'tv_shell.dart';
import '../../../core/update/update_prompt.dart' show ZunoUpdatePrompt;
import '../data/zuno_pairing.dart';
import '../data/zuno_studio.dart';
import 'zuno_atlas.dart' show ZunoAtlas;

/// Largeur LOGIQUE de référence du design TV. Toute l'app est rendue comme
/// si l'écran faisait cette largeur, puis mise à l'échelle vers l'écran réel
/// (cf. `MaterialApp.builder`). 1280 = canevas 10-foot standard (720p).
const double kTvDesignWidth = 1280;

class TvApp extends StatefulWidget {
  const TvApp({super.key});

  @override
  State<TvApp> createState() => _TvAppState();
}

class _TvAppState extends State<TvApp> {
  final ZunoHandsetNavigation _handsetRoutes = ZunoHandsetNavigation();

  @override
  void dispose() {
    _handsetRoutes.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // On écoute LocaleRepository : `locale == null` => l'app SUIT la langue
    // de la TV (Android system locale). Si la télé est en espagnol, l'app
    // s'affiche en espagnol toute seule. Un changement manuel (Réglages)
    // reconstruit l'app via ce ListenableBuilder.
    return ListenableBuilder(
      listenable: Listenable.merge(<Listenable>[
        LocaleRepository.instance,
        RemoteThemeRepository.current,
        ZunoStudio.current,
        // Le moment (soir fixe, ou l'heure si la personne l'a demandé)
        // recolore les surfaces. Pas la vidéo.
        TvComfortSchedule.instance,
        TvLook.instance,
      ]),
      builder: (BuildContext context, _) {
        final settings = RemoteThemeRepository.current.value;
        final palette = TvAppTokens(
          light: settings.mode == ThemeMode.light,
          remoteAccent: ZunoStudio.current.value.accent ?? settings.accent,
          period: TvComfortSchedule.instance.period,
          ghost: TvLook.instance.ghost,
        );
        final scheme = palette.light
            ? ColorScheme.light(
                surface: palette.card,
                primary: palette.accent,
                onPrimary: palette.onAccent,
                onSurface: palette.text,
              )
            : ColorScheme.dark(surface: palette.card, primary: palette.accent);
        final base = ThemeData(
          brightness: palette.light ? Brightness.light : Brightness.dark,
          scaffoldBackgroundColor: palette.bg,
          colorScheme: palette.remoteAccent == null
              ? scheme
              : scheme.copyWith(onPrimary: palette.onAccent),
          extensions: <ThemeExtension<dynamic>>[palette],
          useMaterial3: true,
        );
        return MaterialApp(
          navigatorKey: VoiceNavigation.navigatorKey,
          navigatorObservers: usesZunoHandsetLayout
              ? <NavigatorObserver>[_handsetRoutes]
              : const <NavigatorObserver>[],
          title: settings.appName.isEmpty ? kAppName : settings.appName,
          debugShowCheckedModeBanner: false,
          // --- Internationalisation (17 langues, RTL auto pour l'arabe) ---
          locale: LocaleRepository.instance.locale, // null = langue de la TV
          supportedLocales: AppLocalizations.supportedLocales,
          localizationsDelegates: const [
            ...somaliLocalizationsDelegates,
            ...AppLocalizations.localizationsDelegates,
          ],
          // Langue de la TV → langue de l'app (toutes les préférences système,
          // code langue seul, repli anglais). Voir LocaleRepository.resolve.
          localeListResolutionCallback: LocaleRepository.resolve,
          theme: base.copyWith(
            // Échelle TV (tv_type.dart), pas le TextTheme Roboto de Material.
            textTheme: TvType.material(palette.text),
            // Coupe TOUT effet tactile (hover/splash souris) — D-pad only.
            splashFactory: usesZunoHandsetLayout
                ? InkRipple.splashFactory : NoSplash.splashFactory,
            hoverColor: Colors.transparent,
            // Retour sans « flash » : fondu court, sans capture d'écran
            // (voir tv_page_transitions.dart).
            pageTransitionsTheme: kTvPageTransitions,
          ),
          // CANEVAS TV FIXE : on rend TOUTE l'app comme un écran logique de
          // largeur `kTvDesignWidth`, puis on met à l'échelle uniforme vers
          // l'écran réel. Beaucoup de box Android TV / Fire TV rapportent une
          // résolution logique trop petite (ex. 960×540) → l'UI paraît
          // « zoomée ». Avec ce canevas fixe, l'app a TOUJOURS la même taille
          // relative, quelle que soit la TV. On neutralise aussi le textScale
          // système (certaines box le poussent à 1,3-1,5).
          builder: (BuildContext context, Widget? child) {
            if (child == null) return const SizedBox.shrink();
            final baseNavigator = kFreeZunoPlayer
                ? _TvSubscriptionBoundary(child: child) : child;
            final app = zunoAtlasEnabled && kZunoPlayerProbeUrl.isEmpty
                ? ZunoAtlas(child: baseNavigator) : baseNavigator;
            final navigator = kZunoPlayerProbeUrl.isEmpty
                ? ZunoUpdatePrompt(child: app) : app;
            final viewport = usesZunoHandsetLayout
                ? ValueListenableBuilder<bool>(
                    valueListenable: _handsetRoutes.legacyPage,
                    child: navigator,
                    builder: (context, legacy, page) =>
                        ZunoHandsetViewport(legacyPage: legacy, child: page!),
                  )
                : TvScaledViewport(
                    designWidth: kTvDesignWidth,
                    child: CastPlatform.isWindows
                        ? DesktopCastOverlay(child: navigator)
                        : navigator,
                  );
            return VoiceHotkey(child: TvRemoteShortcuts(child: viewport));
          },
          // Sonde d'image : seulement si le build passe une URL publique.
          // Les APK clients n'ont pas ce define → accueil inchangé.
          home: kZunoPlayerProbeUrl.isEmpty
              ? const RestartWidget(child: RemovedListPrompt(child: TvGate()))
              : TvPlayerScreen(
                  channels: <Channel>[
                    Channel(
                      id: 'probe',
                      name: 'Essai image',
                      category: 'Essai',
                      streamUrl: kZunoPlayerProbeUrl,
                      isLive: true,
                    ),
                  ],
                  startIndex: 0,
                ),
        );
      },
    );
  }
}

/// Permet un « redémarrage » logiciel de l'app : on change la clé du
/// sous-arbre → tout est reconstruit (initState relancés) → les chaînes /
/// la source / l'abonnement sont re-téléchargés. Réel rechargement sans
/// que le client ait à fermer puis rouvrir (qui ne rafraîchissait pas).
class RestartWidget extends StatefulWidget {
  const RestartWidget({super.key, required this.child});
  final Widget child;

  static void restart(BuildContext context) {
    context.findAncestorStateOfType<_RestartWidgetState>()?._restart();
  }

  @override
  State<RestartWidget> createState() => _RestartWidgetState();
}

class _RestartWidgetState extends State<RestartWidget> {
  Key _key = UniqueKey();

  void _restart() {
    // Re-synchronise explicitement (au cas où les écrans étaient déjà montés).
    SubscriptionState.instance.syncWithBackend();
    // VRAIE mise à jour : nouvelle source du panel + RE-TÉLÉCHARGEMENT des
    // chaînes de chaque source + nouveaux films / séries. Avant, Redémarrer
    // ne relisait que le cache → « le client redémarre et rien n'entre ».
    unawaited(TvContentRefresh.run(clearCinema: true));
    setState(() => _key = UniqueKey());
  }

  @override
  Widget build(BuildContext context) => Stack(
    children: <Widget>[
      KeyedSubtree(key: _key, child: widget.child),
      // Mise à jour forcée : le panel l'envoie sur le canal.
      // Tant que la box n'est pas assez récente, cet écran
      // couvre le reste. Un build local (pas de numéro) ne
      // se bloque pas.
      ListenableBuilder(
        listenable: SignalInbox.instance,
        builder: (BuildContext context, _) {
          if (!SignalInbox.instance.forceBlocked) {
            return const SizedBox.shrink();
          }
          return ForcedUpdateScreen(
            onRetry: () {
              unawaited(() async {
                final bool still = await ForceUpdateChecker.instance
                    .mustUpdate();
                SignalInbox.instance.setForceBlocked(still);
              }());
            },
          );
        },
      ),
      // Pastille « Mise à jour… » pendant une passe ou un import du
      // panel. CACHÉE par défaut depuis le 05/10/2026 (demande du
      // propriétaire : rien ne doit se voir, l'import est silencieux ;
      // la mesure est dans la boîte noire). `zuno.sync.pill_show`
      // la réaffiche pour un diagnostic sur une box.
      if (RepairFlags.updatingPillShown)
        Positioned(
          top: TvDimens.safeV,
          right: TvDimens.safeH,
          child: IgnorePointer(
            child: ListenableBuilder(
              listenable: Listenable.merge(<Listenable>[
                TvContentRefresh.running,
                RemoteSourceRepository.importing,
              ]),
              builder: (BuildContext context, _) => AnimatedOpacity(
                opacity:
                    (TvContentRefresh.running.value ||
                        (RemoteSourceRepository.importing.value &&
                            !RepairFlags.syncPillOff))
                    ? 1
                    : 0,
                duration: const Duration(milliseconds: 250),
                child: const _UpdatingPill(),
              ),
            ),
          ),
        ),
    ],
  );
}

/// Détail chiffré de l'import en cours, sans mot à traduire : « 12,4 Mo »
/// pendant le téléchargement, « 18 000 » chaînes trouvées, « 12 000 / 18 000 »
/// pendant l'enregistrement. Vide hors import. Pur, testé sans écran.
String updatingPillDetail(
  ImportProgress? p, {
  String Function(int)? formatSize,
}) {
  if (p == null) return '';
  switch (p.stage) {
    case ImportStage.downloading:
    case ImportStage.decoding:
      return p.bytes > 0 ? (formatSize?.call(p.bytes) ?? '${p.mb} MB') : '';
    case ImportStage.category:
      return p.total > 0 ? '${p.index} / ${p.total}' : '';
    case ImportStage.found:
    case ImportStage.done:
      return p.count > 0 ? ImportProgressBus.n(p.count) : '';
    case ImportStage.saving:
      return p.total > 0
          ? '${ImportProgressBus.n(p.index)} / ${ImportProgressBus.n(p.total)}'
          : '';
    case ImportStage.connecting:
    case ImportStage.categories:
      return '';
  }
}

/// « Mise à jour… » : pastille sombre, liseré or, petit indicateur.
/// Depuis le 05/10/2026 elle dit aussi OÙ en est l'import (Mo reçus,
/// chaînes trouvées, chaînes enregistrées) : « Mise à jour… » muet
/// pendant 10 minutes faisait croire que la liste du panel n'arrivait pas.
class _UpdatingPill extends StatelessWidget {
  const _UpdatingPill();

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      decoration: BoxDecoration(
        color: TvAppTokens.of(context).surface3,
        borderRadius: BorderRadius.circular(TvTokens.rButton),
        border: Border.all(
          color: TvAppTokens.of(context).accent.withValues(alpha: 0.5),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          SizedBox(
            width: 14,
            height: 14,
            child: CircularProgressIndicator(
              strokeWidth: 2,
              color: TvAppTokens.of(context).accentBright,
            ),
          ),
          const SizedBox(width: 10),
          ValueListenableBuilder<ImportProgress?>(
            valueListenable: ImportProgressBus.current,
            builder: (BuildContext context, ImportProgress? p, _) {
              final String detail = updatingPillDetail(
                p,
                formatSize: (bytes) => tvBytes(context, bytes),
              );
              return Text(
                detail.isEmpty
                    ? context.l10n.tvUpdatingContent
                    : '${context.l10n.tvUpdatingContent} · $detail',
                style: TvAppTokens.of(context).ui(
                  TvDimens.caption,
                  weight: FontWeight.w600,
                  color: TvAppTokens.of(context).text,
                ),
              );
            },
          ),
        ],
      ),
    );
  }
}

/// Dialogue Back/Exit : Continuer / Redémarrer / Quitter. Renvoie
/// 'restart', 'quit', ou null (continuer). Navigable à la télécommande.
Future<String?> showExitDialog(BuildContext context) async {
  final String? action = await showDialog<String>(
    context: context,
    barrierColor: Colors.black.withValues(alpha: 0.86),
    builder: (BuildContext ctx) => const _ExitDialog(),
  );
  // Trois valeurs fixes seulement : aucune donnée de l'utilisateur.
  final String outcome = switch (action) {
    'quit' => 'quit',
    'restart' => 'restart',
    _ => 'stay',
  };
  StartupTrace.mark('exitDialog.$outcome');
  return action;
}

class _ExitDialog extends StatelessWidget {
  const _ExitDialog();

  @override
  Widget build(BuildContext context) {
    if (usesZunoHandsetLayout && MediaQuery.orientationOf(context) == Orientation.portrait) {
      return AlertDialog(
        scrollable: true,
        title: Text(context.l10n.tvQuitTitle),
        content: Text(context.l10n.tvQuitMessage),
        actions: <Widget>[
          TextButton(onPressed: () => Navigator.of(context).pop(), child: Text(context.l10n.tvStay)),
          TextButton(onPressed: () => Navigator.of(context).pop('restart'), child: Text(context.l10n.tvRestart)),
          TextButton(onPressed: () => Navigator.of(context).pop('quit'), child: Text(context.l10n.tvQuit)),
        ],
      );
    }
    // Material TRANSPARENT obligatoire : un showDialog pousse une route
    // SÉPARÉE, hors de TvShell. Sans Material ancêtre, Flutter dessine tout
    // le texte avec son style d'erreur (double soulignement jaune) — c'était
    // le bug visible sur la box (« Quitter … » souligné en jaune).
    return Material(type: MaterialType.transparency, child: _content(context));
  }

  Widget _content(BuildContext context) {
    return Center(
      child: Container(
        width: 560,
        padding: const EdgeInsets.all(32),
        decoration: BoxDecoration(
          color: TvAppTokens.of(context).card,
          borderRadius: BorderRadius.circular(TvTokens.rCard),
          border: Border.all(color: TvAppTokens.of(context).line),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(
              context.l10n.tvQuitTitle,
              textAlign: TextAlign.center,
              style: TvAppTokens.of(context)
                  .display(28, color: TvAppTokens.of(context).text),
            ),
            const SizedBox(height: 10),
            Text(
              context.l10n.tvQuitMessage,
              textAlign: TextAlign.center,
              style: TvAppTokens.of(context)
                  .ui(15, color: TvAppTokens.of(context).mutedDim),
            ),
            const SizedBox(height: 26),
            _DialogBtn(
              icon: Icons.play_arrow_rounded,
              label: context.l10n.tvStay,
              autofocus: true,
              primary: true,
              onSelect: () => Navigator.of(context).pop(),
            ),
            const SizedBox(height: 10),
            _DialogBtn(
              icon: Icons.refresh_rounded,
              label: context.l10n.tvRestart,
              onSelect: () => Navigator.of(context).pop('restart'),
            ),
            const SizedBox(height: 10),
            _DialogBtn(
              icon: Icons.power_settings_new_rounded,
              label: context.l10n.tvQuit,
              onSelect: () => Navigator.of(context).pop('quit'),
            ),
          ],
        ),
      ),
    );
  }
}

class _DialogBtn extends StatelessWidget {
  const _DialogBtn({
    required this.icon,
    required this.label,
    required this.onSelect,
    this.autofocus = false,
    this.primary = false,
  });
  final IconData icon;
  final String label;
  final VoidCallback onSelect;
  final bool autofocus;
  final bool primary;

  @override
  Widget build(BuildContext context) {
    final BorderRadius radius = BorderRadius.circular(TvTokens.rButton);
    return TvFocusBuilder(
      autofocus: autofocus,
      scale: TvFocusScale.large,
      borderRadius: radius,
      showGlow: false,
      onSelect: onSelect,
      builder: (BuildContext context, bool focused) {
        final Color fg = focused
            ? TvAppTokens.of(context).onAccent
            : (primary
                  ? TvAppTokens.of(context).accentBright
                  : TvAppTokens.of(context).text);
        return Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
          decoration: BoxDecoration(
            color: focused
                ? TvAppTokens.of(context).accent
                : (primary ? TvAppTokens.of(context).sel : Colors.transparent),
            borderRadius: radius,
            border: Border.all(
              color: focused
                  ? TvAppTokens.of(context).accent
                  : TvAppTokens.of(context).line,
            ),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: <Widget>[
              Icon(icon, size: 22, color: fg),
              const SizedBox(width: 10),
              Text(
                label,
                style: TvAppTokens.of(context)
                    .ui(18, weight: FontWeight.w700, color: fg),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// Une suspension confirmée démonte le navigateur de lecture, y compris une
/// route déjà poussée. Son propre navigateur garde les actions d’activation.
class _TvSubscriptionBoundary extends StatelessWidget {
  const _TvSubscriptionBoundary({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: Listenable.merge([SubscriptionState.instance, ZunoPairing.instance.access]),
    child: child,
    builder: (context, navigator) {
      final status = SubscriptionState.instance.status;
      if (status != SubscriptionStatus.frozen &&
          status != SubscriptionStatus.banned) {
        if (usesZunoHandsetLayout && status != SubscriptionStatus.paid &&
            !ZunoPairing.instance.granted) {
          return HandsetCommerceGate(child: navigator!);
        }
        return navigator!;
      }
      return Navigator(
        key: const ValueKey<String>('zuno-suspension'),
        onGenerateRoute: (_) => MaterialPageRoute<void>(
          builder: (_) => usesZunoHandsetLayout
              ? const ZunoHandsetViewport(legacyPage: true, child: TvShell(child: TvActivationScreen()))
              : const TvShell(child: TvActivationScreen()),
        ),
      );
    },
  );
}

/// Porte d'entrée. L'app s'ouvre si :
///   • l'appareil est PAYÉ (activé par le revendeur), OU
///   • le client a ajouté SA PROPRE liste (The Few ne vend pas de liste →
///     on lui donne le droit d'apporter sa playlist) → des chaînes locales.
/// Sinon → écran d'activation (prix + MAC + « J'ajoute ma propre liste »).
class TvGate extends StatefulWidget {
  const TvGate({super.key});
  @override
  State<TvGate> createState() => _TvGateState();
}

class _TvGateState extends State<TvGate> {
  StreamSubscription<List<Channel>>? _sub;

  @override
  void initState() {
    super.initState();
    SubscriptionState.instance.addListener(_onChange);
    ZunoPairing.instance.access.addListener(_onChange);
    _sub = PlaylistRepository.instance.channelsStream.listen(
      (_) => _onChange(),
    );
  }

  @override
  void dispose() {
    SubscriptionState.instance.removeListener(_onChange);
    ZunoPairing.instance.access.removeListener(_onChange);
    _sub?.cancel();
    super.dispose();
  }

  void _onChange() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final SubscriptionStatus s = SubscriptionState.instance.status;
    // L'app s'ouvre dès que l'appareil a un ACCÈS valide : abonnement PAYÉ
    // OU ESSAI EN COURS. Le revendeur peut activer un essai gratuit (Test
    // 24 h / 48 h / 7 j) depuis le panel → la TV doit se débloquer pareil,
    // pas seulement pour un abonnement payant. Ou si le client a apporté sa
    // propre liste (Xtream).
    final bool active =
        s == SubscriptionStatus.paid || s == SubscriptionStatus.trialActive;
    // VERROU « après 7 jours, paiement obligatoire » : si le SERVEUR a tranché
    // que l'accès est fini (essai expiré) ou coupé (gelé / banni), on BLOQUE —
    // MÊME si des chaînes sont déjà en cache. Sans ça, un client ayant chargé
    // sa source pendant l'essai continuerait à regarder GRATUITEMENT après les
    // 7 jours (les chaînes restaient en base locale). C'est la fuite à fermer.
    final bool mustBlock =
        s == SubscriptionStatus.trialExpired ||
        s == SubscriptionStatus.frozen ||
        s == SubscriptionStatus.banned;
    final bool hasOwnList =
        PlaylistRepository.instance.currentChannels.isNotEmpty;
    // `hasOwnList` n'ouvre l'accueil QUE si le statut n'est PAS bloquant. Cas
    // d'usage : statut INCONNU (serveur injoignable) → on ne verrouille pas un
    // client légitime sur une coupure réseau ; le verrou serveur reprend la
    // main dès que la connexion revient (et device-source ne livre plus la
    // source une fois l'essai expiré).
    // Un client Play peut importer sa liste dès la première ouverture ou
    // après son ancien essai. Les sanctions explicites du panel restent appliquées.
    final bool suspended =
        s == SubscriptionStatus.banned || s == SubscriptionStatus.frozen;
    final atlasOpen = zunoAtlasEnabled && ZunoPairing.instance.granted;
    final bool showHome = ((kFreeZunoPlayer || atlasOpen) && !suspended) ||
        active || (hasOwnList && !mustBlock);
    final Widget home = showHome
        ? const TvStartupAdGate(child: TvHubScreen())
        : const TvShell(child: TvActivationScreen());
    // Retour : sur l'ACCUEIL, c'est TvHomeScreen qui gère (contenu → menu →
    // boîte Quitter au dernier niveau). Ce PopScope racine (même route) ne
    // garde donc la boîte QUE pour l'écran d'activation ; sinon il laisse
    // faire l'accueil (sans ça, la boîte s'afficherait à chaque Retour).
    return TvLightIntro(
      child: PopScope(
        canPop: false,
        onPopInvokedWithResult: (bool didPop, Object? _) async {
          if (didPop) return;
          if (showHome) return; // géré par TvHomeScreen
          final String? action = await showExitDialog(context);
          if (!context.mounted) return;
          if (action == 'restart') {
            RestartWidget.restart(context);
          } else if (action == 'quit') {
            if (!Platform.isAndroid) exit(0); // PC : fermer la fenêtre
            await SystemNavigator.pop();
          }
        },
        child: Platform.isAndroid && !suspended && (kFreeZunoPlayer || atlasOpen || !mustBlock)
            ? ValueListenableBuilder<String>(
                valueListenable: ActiveProfile.instance.listenable,
                child: home,
                builder: (_, id, child) => TvClipboardAutoImport(
                  key: ValueKey(id),
                  inlineForm: usesZunoHandsetLayout,
                  onManual: () => Navigator.of(context).push<void>(
                    MaterialPageRoute<void>(builder: (_) => const TvShell(child: TvAddSourceScreen())),
                  ),
                  child: child!,
                ),
              )
            : home,
      ),
    );
  }
}

/// Destinations de la navigation principale (buckets §8 home).
enum TvDest { live, news, films, series, guide, recordings, search, settings }

extension on TvDest {
  // Libellé traduit selon la langue active (context.l10n).
  String label(BuildContext context) {
    switch (this) {
      case TvDest.live:
        return context.l10n.tvNavLive;
      case TvDest.news:
        return context.l10n.tvNewsTicker;
      case TvDest.films:
        return context.l10n.tvNavFilms;
      case TvDest.series:
        return context.l10n.tvNavSeries;
      case TvDest.guide:
        return context.l10n.tvNavGuide;
      case TvDest.recordings:
        return context.l10n.settingsRecordings;
      case TvDest.search:
        return context.l10n.tvNavSearch;
      case TvDest.settings:
        return context.l10n.tvNavSettings;
    }
  }

  IconData get icon {
    switch (this) {
      case TvDest.live:
        return Icons.live_tv_rounded;
      case TvDest.news:
        return Icons.sports_soccer_rounded;
      case TvDest.films:
        return Icons.movie_rounded;
      case TvDest.series:
        return Icons.video_library_rounded;
      case TvDest.guide:
        return Icons.grid_view_rounded;
      case TvDest.recordings:
        return Icons.fiber_dvr_rounded;
      case TvDest.search:
        return Icons.search_rounded;
      case TvDest.settings:
        return Icons.settings_rounded;
    }
  }
}

class TvHomeScreen extends StatefulWidget {
  const TvHomeScreen({super.key});

  @override
  State<TvHomeScreen> createState() => _TvHomeScreenState();
}

class _TvHomeScreenState extends State<TvHomeScreen> {
  TvDest _selected = TvDest.live;

  // Cible « Retour » : node posé sur l'item de menu sélectionné, pour y
  // ramener le focus depuis le contenu. `_railHasFocus` dit si le focus est
  // ACTUELLEMENT quelque part sur le menu de gauche.
  final FocusNode _railFocus = FocusNode(debugLabel: 'navRailSelected');
  bool _railHasFocus = false;

  @override
  void dispose() {
    _railFocus.dispose();
    super.dispose();
  }

  // RETOUR (n'importe quelle télécommande) :
  //   - depuis le CONTENU  → on ramène le focus au menu de gauche (vraie
  //     navigation arrière), PAS de pop-up.
  //   - déjà sur le MENU   → c'est le dernier niveau : on propose Quitter /
  //     Redémarrer (la boîte n'apparaît donc qu'au bout, pas à chaque Retour).
  Future<void> _onBack() async {
    if (!_railHasFocus) {
      _railFocus.requestFocus();
      return;
    }
    final String? action = await showExitDialog(context);
    if (!mounted) return;
    if (action == 'restart') {
      RestartWidget.restart(context);
    } else if (action == 'quit') {
      await SystemNavigator.pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (bool didPop, Object? _) {
        if (didPop) return;
        _onBack();
      },
      child: Focus(
        // Les flèches servent uniquement à naviguer. Les tests client
        // sont demandés depuis le panel, jamais par un raccourci télécommande.
        canRequestFocus: false,
        skipTraversal: true,
        child: TvShell(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              const _HomeHeader(),
              const SizedBox(height: 14),
              Expanded(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    // ----- Rail de navigation (gauche) -----
                    // Le Focus englobant (non focusable lui-même) sert juste à
                    // SAVOIR si le focus est sur le menu, sans piéger la
                    // navigation directionnelle (ce n'est pas un FocusScope).
                    // RAIL REPLIABLE (réf. design) : icônes seules au repos
                    // (96 px) → se DÉPLOIE à 300 px quand le focus y entre (labels
                    // apparaissent). On réutilise `_railHasFocus` déjà suivi par le
                    // Focus englobant. Largeur animée (décélérée) ; le contenu à
                    // droite (grille virtualisée) se ré-agence à coût négligeable.
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 220),
                      curve: const Cubic(0.2, 0.0, 0.0, 1.0),
                      width: _railHasFocus ? 300 : 96,
                      child: Focus(
                        canRequestFocus: false,
                        skipTraversal: true,
                        onFocusChange: (bool f) {
                          if (f != _railHasFocus) {
                            setState(() => _railHasFocus = f);
                          }
                        },
                        child: _NavRail(
                          selected: _selected,
                          expanded: _railHasFocus,
                          selectedFocusNode: _railFocus,
                          onSelect: (TvDest d) => setState(() => _selected = d),
                        ),
                      ),
                    ),
                    const SizedBox(width: TvDimens.gutter),
                    // ----- Panneau de contenu -----
                    Expanded(child: _ContentPanel(dest: _selected)),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// En-tête personnalisé : Bonjour + ville • météo + heure locale en direct.
class _HomeHeader extends StatefulWidget {
  const _HomeHeader();
  @override
  State<_HomeHeader> createState() => _HomeHeaderState();
}

class _HomeHeaderState extends State<_HomeHeader> {
  Greeting? _g;
  Timer? _clock;
  DateTime _now = DateTime.now();

  @override
  void initState() {
    super.initState();
    GreetingRepository.instance.fetch().then((Greeting? g) {
      if (mounted) setState(() => _g = g);
    });
    _clock = Timer.periodic(const Duration(seconds: 20), (_) {
      if (mounted) setState(() => _now = DateTime.now());
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    super.dispose();
  }

  String get _time =>
      '${_now.hour.toString().padLeft(2, '0')}:${_now.minute.toString().padLeft(2, '0')}';

  @override
  Widget build(BuildContext context) {
    final Greeting? g = _g;
    // Jour de la semaine traduit dans la langue active (intl), p. ex.
    // « Lunes » en espagnol, « måndag » en suédois, « الاثنين » en arabe.
    final String localeName = Localizations.localeOf(context).toString();
    final String weekday =
        toBeginningOfSentenceCase(DateFormat.EEEE(localeName).format(_now)) ??
        '';
    // UN SEUL bloc contexte en haut à gauche : salut + (ville · temp météo ·
    // jour · heure) sur 2 lignes. L'heure isolée en haut à droite est retirée.
    final String temp = (g != null && g.tempC != null)
        ? '${g.tempC!.round()}° ${g.emoji}'
        : '';
    final String dayTime = '$weekday · $_time';
    // ÉPURÉ (réf. design) : plus de « Bonjour 👋 ». Un simple cluster
    // ville · météo · jour · heure, DISCRET, aligné EN HAUT À DROITE.
    return Align(
      alignment: Alignment.centerRight,
      child: Text.rich(
        TextSpan(
          style: TvAppTokens.of(context)
              .ui(18, color: TvAppTokens.of(context).mutedDim),
          children: <InlineSpan>[
            if (g != null && g.city.isNotEmpty) ...<InlineSpan>[
              TextSpan(
                text: g.city,
                style: TvAppTokens.of(context).ui(
                  18,
                  weight: FontWeight.w600,
                  color: TvAppTokens.of(context).muted,
                ),
              ),
              const TextSpan(text: '   ·   '),
            ],
            if (temp.isNotEmpty) TextSpan(text: '$temp   ·   '),
            TextSpan(text: dayTime),
          ],
        ),
      ),
    );
  }
}

class _NavRail extends StatelessWidget {
  const _NavRail({
    required this.selected,
    required this.onSelect,
    this.expanded = true,
    this.selectedFocusNode,
  });

  final TvDest selected;
  final ValueChanged<TvDest> onSelect;

  /// Rail déployé (labels visibles) vs replié (icônes seules).
  final bool expanded;

  /// FocusNode posé sur l'item SÉLECTIONNÉ → permet de ramener le focus au
  /// menu quand on appuie sur Retour depuis le contenu.
  final FocusNode? selectedFocusNode;

  @override
  Widget build(BuildContext context) {
    return ClipRect(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          // Branding : logo réduit en mode replié (rentre dans 96 px).
          Container(
            padding: const EdgeInsets.fromLTRB(10, 2, 10, 10),
            decoration: BoxDecoration(
              gradient: TvAppTokens.of(context).brandGlow,
            ),
            child: Align(
              alignment: Alignment.centerLeft,
              child: TvLogo(width: expanded ? 140 : 60),
            ),
          ),
          Expanded(
            child: ListView(
              children: <Widget>[
                for (int i = 0; i < TvDest.values.length; i++)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: _NavItem(
                      dest: TvDest.values[i],
                      selected: TvDest.values[i] == selected,
                      expanded: expanded,
                      // Focus initial sur le 1er item (Direct).
                      autofocus: i == 0,
                      // Le node de l'item sélectionné sert de cible « Retour ».
                      focusNode: TvDest.values[i] == selected
                          ? selectedFocusNode
                          : null,
                      onSelect: () => onSelect(TvDest.values[i]),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({
    required this.dest,
    required this.selected,
    required this.onSelect,
    this.expanded = true,
    this.autofocus = false,
    this.focusNode,
  });

  final TvDest dest;
  final bool selected;
  final VoidCallback onSelect;
  final bool expanded;
  final bool autofocus;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    return TvFocusBuilder(
      autofocus: autofocus,
      focusNode: focusNode,
      scale: TvFocusScale.large,
      onSelect: onSelect,
      builder: (BuildContext context, bool focused) {
        // Maison Noir : fond `--sel` au focus/actif, barre OR à gauche si
        // actif, texte or. JAMAIS de bloc blanc plein.
        final bool hl = focused || selected;
        final Color fg = hl
            ? TvAppTokens.of(context).accentBright
            : TvAppTokens.of(context).muted;
        return Container(
          height: 54,
          decoration: BoxDecoration(
            color: hl ? TvAppTokens.of(context).sel : Colors.transparent,
            borderRadius: BorderRadius.circular(TvTokens.rMenuItem),
          ),
          child: Row(
            children: <Widget>[
              // Barre or à gauche (item actif).
              Container(
                width: 3,
                margin: const EdgeInsets.symmetric(vertical: 14),
                decoration: BoxDecoration(
                  color: selected
                      ? TvAppTokens.of(context).accent
                      : Colors.transparent,
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
              const SizedBox(width: 13),
              Icon(dest.icon, color: fg, size: 22),
              const SizedBox(width: 14),
              // Label : fond dans un Flexible (clip) + fondu → ne déborde JAMAIS
              // pendant l'animation de largeur du rail (96 → 300). Invisible et
              // sans place quand le rail est replié.
              Flexible(
                child: AnimatedOpacity(
                  opacity: expanded ? 1.0 : 0.0,
                  duration: const Duration(milliseconds: 160),
                  child: Text(
                    dest.label(context),
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.fade,
                    style: TvAppTokens.of(context).ui(
                      19,
                      // 700 / 500 : les deux graisses lisibles qui restent
                      // distinctes une fois ramenées à l'échelle 400-500-700.
                      weight: selected ? FontWeight.w700 : FontWeight.w500,
                      color: fg,
                    ),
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

class _ContentPanel extends StatelessWidget {
  const _ContentPanel({required this.dest});

  final TvDest dest;

  @override
  Widget build(BuildContext context) {
    // « Direct » et « Réglages » sont branchés ; les autres buckets
    // arrivent (BUILD_ORDER 6-9).
    if (dest == TvDest.live) return const TvLiveScreen();
    if (dest == TvDest.news) return const TvSportsScreen();
    if (dest == TvDest.recordings) return const TvRecordingsScreen();
    if (dest == TvDest.search) return const TvSearchScreen();
    if (dest == TvDest.settings) return const TvSettingsScreen();
    return TvEmptyState(
      icon: dest.icon,
      title: dest.label(context),
      subtitle: context.l10n.tvComingSoon,
    );
  }
}
