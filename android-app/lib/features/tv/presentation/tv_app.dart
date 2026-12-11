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
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/intl.dart';

import '../../../core/app/novatube_play_policy.dart';
import '../../../core/app/repair_flags.dart';
import '../../../core/app/zuno_edition.dart';
import '../../cast/data/cast_platform.dart';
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
import '../../subscription/data/signal_inbox.dart';
import '../../subscription/data/subscription_state.dart';
import '../core/tv_content_refresh.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_page_transitions.dart';
import '../core/tv_tokens.dart';
import '../data/greeting_repository.dart';
import 'removed_list_prompt.dart';
import 'tv_activation_screen.dart';
import 'tv_components.dart';
import 'tv_diagnostic_screen.dart';
import 'tv_hub_screen.dart';
import 'tv_live_screen.dart';
import 'tv_recordings_screen.dart';
import '../../voice/presentation/voice_hotkey.dart';
import '../../voice/presentation/voice_navigation.dart';
import 'tv_search_screen.dart';
import 'tv_settings_screen.dart';
import 'tv_sports_screen.dart';
import 'tv_shell.dart';
import 'home_cinema.dart';

/// Largeur LOGIQUE de référence du design TV. Toute l'app est rendue comme
/// si l'écran faisait cette largeur, puis mise à l'échelle vers l'écran réel
/// (cf. `MaterialApp.builder`). 1280 = canevas 10-foot standard (720p).
const double kTvDesignWidth = 1280;

class TvApp extends StatelessWidget {
  const TvApp({super.key});

  @override
  Widget build(BuildContext context) {
    final ThemeData base = ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: TvTokens.bg,
      colorScheme: const ColorScheme.dark(
        surface: TvTokens.card,
        primary: TvTokens.accent,
      ),
      useMaterial3: true,
    );
    // On écoute LocaleRepository : `locale == null` => l'app SUIT la langue
    // de la TV (Android system locale). Si la télé est en espagnol, l'app
    // s'affiche en espagnol toute seule. Un changement manuel (Réglages)
    // reconstruit l'app via ce ListenableBuilder.
    return ListenableBuilder(
      listenable: LocaleRepository.instance,
      builder: (BuildContext context, _) => MaterialApp(
        navigatorKey: VoiceNavigation.navigatorKey,
        title: kAppName,
        debugShowCheckedModeBanner: false,
        // --- Internationalisation (16 langues, RTL auto pour l'arabe) ---
        locale: LocaleRepository.instance.locale, // null = langue de la TV
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        // Langue de la TV → langue de l'app (toutes les préférences système,
        // code langue seul, repli anglais). Voir LocaleRepository.resolve.
        localeListResolutionCallback: LocaleRepository.resolve,
        theme: base.copyWith(
          // Police par défaut = Inter (Maison Noir) sur TOUT le texte.
          textTheme: GoogleFonts.interTextTheme(base.textTheme)
              .apply(bodyColor: TvTokens.text, displayColor: TvTokens.text),
          // Le téléphone garde le retour tactile Material ; la télévision
          // conserve ses animations de focus à la télécommande.
          splashFactory: CastPlatform.zunoEdition == ZunoEdition.touch
              ? InkRipple.splashFactory
              : NoSplash.splashFactory,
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
          final MediaQueryData mq = MediaQuery.of(context);
          final Size screen = mq.size;
          if (child == null || screen.width <= 0 || screen.height <= 0) {
            return child ?? const SizedBox.shrink();
          }
          // Une édition tactile utilise la largeur du téléphone/tablette et
          // son agrandissement de texte. Lui imposer 1280 dp réduisait toute
          // l'interface à moins d'un tiers de sa taille sur un téléphone.
          // Conserver aussi les insets réels (encoche, gestes et clavier).
          if (CastPlatform.zunoEdition == ZunoEdition.touch) {
            return VoiceHotkey(child: child);
          }
          const double designW = kTvDesignWidth;
          final double designH = designW * screen.height / screen.width;
          return VoiceHotkey(
            child: MediaQuery(
              data: mq.copyWith(
                size: Size(designW, designH),
                textScaler: TextScaler.noScaling,
              ),
              child: FittedBox(
                fit: BoxFit.fill,
                child: SizedBox(width: designW, height: designH, child: child),
              ),
            ),
          );
        },
        home: const RestartWidget(child: RemovedListPrompt(child: TvGate())),
      ),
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
    if (NovatubePlayPolicy.allowPanelSources) {
      SubscriptionState.instance.syncWithBackend();
    }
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
              if (!NovatubePlayPolicy.allowSelfUpdate ||
                  !SignalInbox.instance.forceBlocked) {
                return const SizedBox.shrink();
              }
              return ForcedUpdateScreen(
                onRetry: () {
                  unawaited(() async {
                    final bool still =
                        await ForceUpdateChecker.instance.mustUpdate();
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
                    opacity: (TvContentRefresh.running.value ||
                            RemoteSourceRepository.importing.value)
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
        color: TvTokens.surface3,
        borderRadius: BorderRadius.circular(TvTokens.rButton),
        border: Border.all(color: TvTokens.accent.withValues(alpha: 0.5)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          const SizedBox(
            width: 14,
            height: 14,
            child: CircularProgressIndicator(
              strokeWidth: 2,
              color: TvTokens.accentBright,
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
                style: TvTokens.ui(
                  TvDimens.caption,
                  weight: FontWeight.w600,
                  color: TvTokens.text,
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
Future<String?> showExitDialog(BuildContext context) {
  return showDialog<String>(
    context: context,
    barrierColor: Colors.black.withValues(alpha: 0.86),
    builder: (BuildContext ctx) => const _ExitDialog(),
  );
}

class _ExitDialog extends StatelessWidget {
  const _ExitDialog();

  @override
  Widget build(BuildContext context) {
    if (CastPlatform.zunoEdition == ZunoEdition.touch) {
      // AlertDialog sait défiler et empiler ses actions quand la largeur ou
      // l'accessibilité ne permet pas de garder les trois boutons en ligne.
      return AlertDialog(
        scrollable: true,
        backgroundColor: TvTokens.card,
        title: Text(context.l10n.tvQuitTitle),
        content: Text(context.l10n.tvQuitMessage),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(context.l10n.tvStay),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop('restart'),
            child: Text(context.l10n.tvRestart),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop('quit'),
            child: Text(context.l10n.tvQuit),
          ),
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
          color: TvTokens.card,
          borderRadius: BorderRadius.circular(TvTokens.rCard),
          border: Border.all(color: TvTokens.line),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(
              context.l10n.tvQuitTitle,
              textAlign: TextAlign.center,
              style: TvTokens.display(28, color: TvTokens.text),
            ),
            const SizedBox(height: 10),
            Text(
              context.l10n.tvQuitMessage,
              textAlign: TextAlign.center,
              style: TvTokens.ui(15, color: TvTokens.mutedDim),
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
    return TvFocusBuilder(
      autofocus: autofocus,
      scale: TvFocusScale.large,
      onSelect: onSelect,
      builder: (BuildContext context, bool focused) {
        final Color fg = focused
            ? TvTokens.onAccent
            : (primary ? TvTokens.accentBright : TvTokens.text);
        return Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
          decoration: BoxDecoration(
            color: focused
                ? TvTokens.accent
                : (primary ? TvTokens.sel : Colors.transparent),
            borderRadius: BorderRadius.circular(TvTokens.rButton),
            border: Border.all(
              color: focused ? TvTokens.accent : TvTokens.line,
            ),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: <Widget>[
              Icon(icon, size: 22, color: fg),
              const SizedBox(width: 10),
              Text(
                label,
                style: TvTokens.ui(18, weight: FontWeight.w700, color: fg),
              ),
            ],
          ),
        );
      },
    );
  }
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
    _sub = PlaylistRepository.instance.channelsStream.listen(
      (_) => _onChange(),
    );
  }

  @override
  void dispose() {
    SubscriptionState.instance.removeListener(_onChange);
    _sub?.cancel();
    super.dispose();
  }

  void _onChange() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    // NOVATUBE ouvre le lecteur local dès le premier lancement. Aucun
    // statut commercial distant ne conditionne l’import ou la lecture.
    if (NovatubePlayPolicy.isPlay) return const TvHubScreen();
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
    final bool mustBlock = s == SubscriptionStatus.trialExpired ||
        s == SubscriptionStatus.frozen ||
        s == SubscriptionStatus.banned;
    final bool hasOwnList =
        PlaylistRepository.instance.currentChannels.isNotEmpty;
    // `hasOwnList` n'ouvre l'accueil QUE si le statut n'est PAS bloquant. Cas
    // d'usage : statut INCONNU (serveur injoignable) → on ne verrouille pas un
    // client légitime sur une coupure réseau ; le verrou serveur reprend la
    // main dès que la connexion revient (et device-source ne livre plus la
    // source une fois l'essai expiré).
    final bool showHome = active || (hasOwnList && !mustBlock);
    final Widget home = showHome
        ? const TvHubScreen()
        : const TvShell(child: TvActivationScreen());
    // Retour : sur l'ACCUEIL, c'est TvHomeScreen qui gère (contenu → menu →
    // boîte Quitter au dernier niveau). Ce PopScope racine (même route) ne
    // garde donc la boîte QUE pour l'écran d'activation ; sinon il laisse
    // faire l'accueil (sans ça, la boîte s'afficherait à chaque Retour).
    return PopScope(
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
      child: home,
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

  // Accès CACHÉ au diagnostic on-device : séquence D-pad HAUT-HAUT-BAS-BAS sur
  // l'accueil. Le Focus englobant ci-dessous OBSERVE les touches (il renvoie
  // toujours `ignored`) → la navigation directionnelle normale n'est jamais
  // perturbée. On garde seulement les 4 dernières flèches haut/bas.
  static const List<bool> _diagSeq = <bool>[
    true,
    true,
    false,
    false,
  ]; // H H B B
  final List<bool> _diagBuf = <bool>[];
  bool _diagOpen = false;

  @override
  void dispose() {
    _railFocus.dispose();
    super.dispose();
  }

  /// Observateur passif de touches (ne consomme RIEN). Détecte la séquence
  /// cachée et ouvre l'écran de diagnostic. Renvoie toujours `ignored`.
  KeyEventResult _onHomeKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent) return KeyEventResult.ignored;
    final LogicalKeyboardKey k = event.logicalKey;
    final bool up =
        k == LogicalKeyboardKey.arrowUp || k == LogicalKeyboardKey.channelUp;
    final bool down = k == LogicalKeyboardKey.arrowDown ||
        k == LogicalKeyboardKey.channelDown;
    if (!up && !down) {
      if (_diagBuf.isNotEmpty) _diagBuf.clear();
      return KeyEventResult.ignored;
    }
    _diagBuf.add(up);
    if (_diagBuf.length > _diagSeq.length) {
      _diagBuf.removeAt(0);
    }
    bool match = _diagBuf.length == _diagSeq.length;
    for (int i = 0; match && i < _diagSeq.length; i++) {
      if (_diagBuf[i] != _diagSeq[i]) match = false;
    }
    if (match) {
      _diagBuf.clear();
      _openDiagnostic();
    }
    return KeyEventResult.ignored;
  }

  Future<void> _openDiagnostic() async {
    if (_diagOpen) return;
    _diagOpen = true;
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(builder: (_) => const TvDiagnosticScreen()),
    );
    _diagOpen = false;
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
        // OBSERVATEUR de touches uniquement : non focusable, hors traversée,
        // renvoie toujours `ignored` (cf. _onHomeKey). Sert seulement à capter
        // la séquence cachée HAUT-HAUT-BAS-BAS sans gêner la navigation.
        canRequestFocus: false,
        skipTraversal: true,
        onKeyEvent: _onHomeKey,
        child: TvShell(
          child: HomeCinema(
            builder: (context, cinema) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                const _HomeHeader(),
                if (cinema != null) ...[const SizedBox(height: 12), cinema],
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
    final String temp =
        (g != null && g.tempC != null) ? '${g.tempC!.round()}° ${g.emoji}' : '';
    final String dayTime = '$weekday · $_time';
    // ÉPURÉ (réf. design) : plus de « Bonjour 👋 ». Un simple cluster
    // ville · météo · jour · heure, DISCRET, aligné EN HAUT À DROITE.
    return Align(
      alignment: Alignment.centerRight,
      child: Text.rich(
        TextSpan(
          style: TvTokens.ui(18, color: TvTokens.mutedDim),
          children: <InlineSpan>[
            if (g != null && g.city.isNotEmpty) ...<InlineSpan>[
              TextSpan(
                text: g.city,
                style: TvTokens.ui(
                  18,
                  weight: FontWeight.w600,
                  color: TvTokens.muted,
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
            decoration: const BoxDecoration(gradient: TvTokens.brandGlow),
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
        final Color fg = hl ? TvTokens.accentBright : TvTokens.muted;
        return Container(
          height: 54,
          decoration: BoxDecoration(
            color: hl ? TvTokens.sel : Colors.transparent,
            borderRadius: BorderRadius.circular(TvTokens.rMenuItem),
          ),
          child: Row(
            children: <Widget>[
              // Barre or à gauche (item actif).
              Container(
                width: 3,
                margin: const EdgeInsets.symmetric(vertical: 14),
                decoration: BoxDecoration(
                  color: selected ? TvTokens.accent : Colors.transparent,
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
                    style: TvTokens.ui(
                      19,
                      weight: selected ? FontWeight.w600 : FontWeight.w500,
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
