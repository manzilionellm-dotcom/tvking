// =========================================================
//  tv_channel_guide_screen.dart — Guide d'UNE chaîne (10-foot)
// =========================================================
//  Ouvert depuis le lecteur (bouton Guide). Ce n'est PAS l'écran
//  téléphone `ChannelProgramsScreen` : là-bas les textes font 11 px,
//  le focus D-pad n'existe pas, et « Replay » ouvrait le lecteur
//  mobile (image noire sur beaucoup de box).
//
//  Ici : gros caractères, ligne dorée sous le focus, programme en
//  cours amené au milieu. Sur ZUNO, OK sur une émission à venir
//  permet de programmer son enregistrement sans ouvrir un second lecteur.
//
//  REPLAY (12/11/2026) : sur une chaîne qui déclare un catch-up, chaque
//  émission TERMINÉE porte une pastille « REPLAY ». OK dessus ferme le
//  guide en rendant le programme choisi : c'est le lecteur déjà ouvert
//  qui le rejoue depuis le début (toujours pas de second lecteur).
// =========================================================
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import 'tv_recordings_screen.dart';
import 'tv_dvr_mobile.dart';
import 'tv_localized_format.dart';
import '../../channels/domain/channel.dart';
import '../../epg/data/epg_repository.dart';
import '../../epg/domain/epg_program.dart';
import '../../epg/domain/replay_choice.dart';
import '../../recordings/data/nova_dvr.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import '../../missed_show/domain/missed_summary.dart';
import '../../missed_show/presentation/missed_guide_details.dart';
import '../core/tv_back_guard.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_tokens.dart';
import '../core/tv_app_tokens.dart';
import 'tv_shell.dart';

class TvChannelGuideScreen extends StatefulWidget {
  const TvChannelGuideScreen({
    super.key,
    required this.channel,
    this.currentSummary,
    this.loadPrograms,
    this.dvr,
  });

  final Channel channel;
  final MissedSummary? currentSummary;

  /// Source des programmes (tests). Par défaut : le guide du jour en base.
  final Future<List<EpgProgram>> Function(String channelId)? loadPrograms;
  final NovaDvr? dvr;

  @override
  State<TvChannelGuideScreen> createState() => _TvChannelGuideScreenState();
}

class _TvChannelGuideScreenState extends State<TvChannelGuideScreen> {
  /// Hauteur fixe d'une ligne : la liste reste paresseuse et le
  /// défilement D-pad ne « saute » pas.
  static const double _rowExtent = 96;

  late Future<List<EpgProgram>> _future = _load();
  final ScrollController _scroll = ScrollController();
  final FocusNode _retryNode = FocusNode();
  final Map<int, FocusNode> _nodes = <int, FocusNode>{};
  bool _didFocusLive = false;
  bool _didFocusRetry = false;
  bool _choosing = false;
  NovaDvr? get _dvr => kNovaDvrLab && widget.channel.isLive
      ? widget.dvr ?? NovaDvr.instance
      : null;

  @override
  void initState() {
    super.initState();
    _dvr?.addListener(_refreshDvr);
  }

  @override
  void didUpdateWidget(TvChannelGuideScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (kNovaDvrLab && oldWidget.channel.isLive) {
      (oldWidget.dvr ?? NovaDvr.instance).removeListener(_refreshDvr);
    }
    _dvr?.addListener(_refreshDvr);
  }

  void _refreshDvr() {
    if (mounted) setState(() {});
  }

  Future<void> _chooseDvr(EpgProgram program) async {
    final dvr = _dvr;
    if (dvr == null || _choosing) return;
    _choosing = true;
    try {
      final existing = dvr.find(widget.channel, program);
      if (existing != null) {
        await confirmDvrCancellation(context, dvr, existing);
        return;
      }
      final t = context.l10n;
      if (!dvr.enabled) {
        await showDvrChoice(context, title: t.dvrDisabled);
        return;
      }
      // L'heure de début ne bouge pas. La marge de fin est prise en
      // compte par le programmateur lors de sa vérification des conflits.
      final lab = kNovaDvrLab && widget.dvr == null;
      final hint = lab
          ? (dvr.exact
              ? t.dvrBackgroundHint
              : mobileDvr
                  ? t.dvrMobileAlarm
                  : t.dvrAlarmHint)
          : t.dvrOpenHint;
      final extra = await showDvrChoice(
        context,
        title: t.dvrSchedule,
        description:
            '${program.title} · ${tvTime(context, program.startDateTime)}'
            ' – ${tvTime(context, program.stopDateTime)}\n$hint'
            '${lab && !dvr.exact ? "\n${t.dvrBackgroundHint}" : ""}',
        choices: <int, String>{
          0: t.dvrOnTime,
          for (final m in [5, 10])
            m: '${t.dvrExtra}  +${tvDuration(context, Duration(minutes: m))}',
        },
      );
      if (extra == null || !mounted) return;
      final result = await dvr.schedule(
        widget.channel,
        program,
        extraMinutes: extra,
      );
      if (!mounted) return;
      if (result == DvrResult.saved) {
        if (lab && mobileDvr) {
          await showMobileScheduleSaved(context, dvr, program.startDateTime,
              program.stopDateTime.add(Duration(minutes: extra)));
        } else if (lab && !dvr.exact) {
          final allow = await showDvrChoice(context,
              title: t.dvrReady,
              description: t.dvrAlarmHint,
              choices: {1: t.dvrAlarm},
              backFirst: true);
          if (allow == 1 && !await NovaDvrRuntime.settings() && mounted) {
            await showDvrChoice(context, title: t.dvrOpenHint);
          }
        }
        return;
      }
      final message = switch (result) {
        DvrResult.notificationsOff => t.dvrNotificationRequired,
        DvrResult.conflict => t.dvrConflict,
        DvrResult.disabled => t.dvrDisabled,
        _ => t.dvrUnavailable,
      };
      await showDvrChoice(context, title: message);
    } finally {
      _choosing = false;
    }
  }

  Future<List<EpgProgram>> _load() =>
      (widget.loadPrograms ?? EpgRepository.instance.todayPrograms)(
        widget.channel.id,
      );

  /// Ferme le guide en rendant [program] au lecteur, qui le rejoue.
  void _replay(EpgProgram program) {
    TvBackGuard.markHandled();
    Navigator.of(context).pop<EpgProgram>(program);
  }

  FocusNode _nodeFor(int i) => _nodes.putIfAbsent(i, FocusNode.new);

  @override
  void dispose() {
    _dvr?.removeListener(_refreshDvr);
    _scroll.dispose();
    _retryNode.dispose();
    for (final FocusNode n in _nodes.values) {
      n.dispose();
    }
    super.dispose();
  }

  void _retry() {
    _didFocusLive = false;
    _didFocusRetry = false;
    setState(() => _future = _load());
  }

  void _close() {
    TvBackGuard.markHandled();
    Navigator.of(context).maybePop();
  }

  bool _isBack(LogicalKeyboardKey k) =>
      k == LogicalKeyboardKey.goBack ||
      k == LogicalKeyboardKey.escape ||
      k == LogicalKeyboardKey.browserBack ||
      k == LogicalKeyboardKey.exit;

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent) return KeyEventResult.ignored;
    // Seulement Retour. OK est laissé aux lignes (fermer) et au bouton
    // Réessayer : si on le captait ici, il fermerait le guide avant eux.
    if (_isBack(event.logicalKey)) {
      _close();
      return KeyEventResult.handled;
    }
    return KeyEventResult.ignored;
  }

  /// Le focus racine est déjà pris (pour que Retour marche). On le
  /// vole explicitement : `autofocus` ne gagne pas si un parent l'a déjà.
  void _focusRetry() {
    if (_didFocusRetry) return;
    _didFocusRetry = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _retryNode.requestFocus();
    });
  }

  /// Amène le programme en cours sous le focus, une seule fois
  /// (sinon chaque rebuild volerait la ligne que l'utilisateur
  /// est en train de lire).
  void _revealLive(List<EpgProgram> programs) {
    if (_didFocusLive) return;
    final DateTime now = DateTime.now();
    int live = programs.indexWhere((EpgProgram p) => p.isLiveAt(now));
    // Un trou dans le guide ne doit pas laisser la télécommande sans
    // ligne sélectionnée lorsque le premier créneau est encore à venir.
    if (live < 0 && _dvr != null) {
      live = programs.indexWhere(
        (p) => p.startTime > now.millisecondsSinceEpoch,
      );
    }
    if (live < 0) return;
    _didFocusLive = true;
    // 1) On scrolle d'abord (la ligne n'existe pas encore si elle est
    //    loin dans la journée). 2) Au frame suivant elle est construite,
    //    on peut lui donner le focus.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      final double target = (live * _rowExtent) - _rowExtent;
      final double max = _scroll.position.maxScrollExtent;
      _scroll.jumpTo(target.clamp(0.0, max));
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _nodeFor(live).requestFocus();
      });
    });
  }

  @override
  Widget build(BuildContext context) {
    return TvShell(
      child: Focus(
        // Prend le focus tout de suite : sinon la touche Retour traverse
        // jusqu'au lecteur (et ferme la chaîne en même temps que le guide).
        autofocus: true,
        onKeyEvent: _onKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(
              context.l10n.tvGuideBtn.toUpperCase(),
              style: TvAppTokens.of(context).ui(
                TvDimens.caption,
                weight: FontWeight.w700,
                color: TvAppTokens.of(context).accentBright,
                spacing: 2,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              widget.channel.cleanName,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TvAppTokens.of(
                context,
              ).display(TvDimens.headline, color: TvAppTokens.of(context).text),
            ),
            const SizedBox(height: 4),
            Text(
              _dvr?.enabled == true
                  ? '${context.l10n.programsToday}  ·  ${mobileDvr ? context.l10n.dvrMobileGuide : context.l10n.dvrGuideHint}'
                  : context.l10n.programsToday,
              style: TvAppTokens.of(context)
                  .ui(TvDimens.body, color: TvAppTokens.of(context).muted),
            ),
            const SizedBox(height: 4),
            Text(
              ReplayChoice.declared(widget.channel)
                  ? context.l10n.tvGuideReplayHint
                  : context.l10n.tvGuideHint,
              style: TvAppTokens.of(context)
                  .ui(TvDimens.label, color: TvAppTokens.of(context).mutedDim),
            ),
            MissedGuideDetails(summary: widget.currentSummary),
            const SizedBox(height: 16),
            Expanded(
              child: FutureBuilder<List<EpgProgram>>(
                future: _future,
                builder: (
                  BuildContext context,
                  AsyncSnapshot<List<EpgProgram>> snap,
                ) {
                  if (snap.connectionState == ConnectionState.waiting) {
                    return _status(
                      icon: null,
                      title: context.l10n.tvGuideLoading,
                      spinning: true,
                    );
                  }
                  if (snap.hasError) {
                    _focusRetry();
                    return _status(
                      icon: Icons.error_outline_rounded,
                      title: context.l10n.programsNoneToday,
                      body: context.l10n.programsNoneHelp,
                      retry: true,
                    );
                  }
                  final List<EpgProgram> programs =
                      snap.data ?? const <EpgProgram>[];
                  if (programs.isEmpty) {
                    return _status(
                      icon: Icons.event_note_rounded,
                      title: context.l10n.programsNoneToday,
                      body: context.l10n.programsNoneHelp,
                    );
                  }
                  _revealLive(programs);
                  final DateTime now = DateTime.now();
                  return ListView.builder(
                    controller: _scroll,
                    padding: EdgeInsets.zero,
                    itemExtent: _rowExtent,
                    itemCount: programs.length,
                    itemBuilder: (BuildContext context, int i) {
                      final EpgProgram p = programs[i];
                      final bool live = p.isLiveAt(now);
                      final bool past =
                          !live && p.stopTime <= now.millisecondsSinceEpoch;
                      final bool replay = past &&
                          ReplayChoice.urlFor(widget.channel, p, now) != null;
                      final dvr = _dvr;
                      final bool future =
                          !past && !live && p.stopTime > p.startTime;
                      final planned = dvr?.find(widget.channel, p);
                      final allowPlan = future &&
                          dvr != null &&
                          (dvr.enabled || planned != null);
                      return _ProgramRow(
                        key: ValueKey<String>('guide-row-$i'),
                        program: p,
                        live: live,
                        past: past,
                        replay: replay,
                        allowPlan: allowPlan,
                        planned: planned != null,
                        focusNode: _nodeFor(i),
                        onSelect: replay
                            ? () => _replay(p)
                            : allowPlan
                                ? () => _chooseDvr(p)
                                : _close,
                      );
                    },
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Chargement, erreur ou « pas de guide » : même gabarit, lisible
  /// à 3 m, avec Réessayer focusable quand un nouvel essai a un sens.
  Widget _status({
    required String title,
    IconData? icon,
    String? body,
    bool spinning = false,
    bool retry = false,
  }) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          if (spinning)
            SizedBox(
              width: 42,
              height: 42,
              child: CircularProgressIndicator(
                strokeWidth: 3,
                color: TvAppTokens.of(context).accent,
              ),
            )
          else
            Icon(
              icon ?? Icons.event_note_rounded,
              size: 52,
              color: TvAppTokens.of(context).accentBright,
            ),
          const SizedBox(height: 16),
          Text(
            title,
            textAlign: TextAlign.center,
            style: TvAppTokens.of(context).ui(
              TvDimens.title,
              weight: FontWeight.w700,
              color: TvAppTokens.of(context).text,
            ),
          ),
          if (body != null) ...<Widget>[
            const SizedBox(height: 8),
            SizedBox(
              width: 640,
              child: Text(
                body,
                textAlign: TextAlign.center,
                style: TvAppTokens.of(context)
                    .ui(TvDimens.body, color: TvAppTokens.of(context).muted),
              ),
            ),
          ],
          if (retry) ...<Widget>[
            const SizedBox(height: 18),
            TvFocusable(
              focusNode: _retryNode,
              scale: TvFocusScale.none,
              onSelect: _retry,
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 22,
                  vertical: 12,
                ),
                child: Text(
                  context.l10n.tvRetry,
                  style: TvAppTokens.of(context).ui(
                    TvDimens.titleS,
                    weight: FontWeight.w700,
                    color: TvAppTokens.of(context).accentBright,
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _ProgramRow extends StatelessWidget {
  const _ProgramRow({
    super.key,
    required this.program,
    required this.live,
    required this.past,
    required this.replay,
    required this.allowPlan,
    required this.planned,
    required this.focusNode,
    required this.onSelect,
  });

  final EpgProgram program;
  final bool live;
  final bool past;

  /// Émission terminée que le fournisseur permet de revoir.
  final bool replay;
  final bool allowPlan;
  final bool planned;
  final FocusNode focusNode;
  final VoidCallback onSelect;

  @override
  Widget build(BuildContext context) {
    // Heure de début, courte, dans la pastille : on balaie le guide
    // sans lire la ligne entière. « LIVE » reste le seul mot, pour
    // repérer le programme en cours d'un coup d'œil.
    final DateTime start = program.startDateTime;
    final String hh =
        '${start.hour.toString().padLeft(2, '0')}:${start.minute.toString().padLeft(2, '0')}';
    final String badge = live ? context.l10n.badgeLive : hh;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: TvFocusBuilder(
        focusNode: focusNode,
        // Pas de zoom : dans une liste serrée, le scale rogne l'anneau
        // doré. Le fond + le contour suffisent à 3 m.
        scale: TvFocusScale.none,
        onSelect: onSelect,
        builder: (BuildContext context, bool focused) {
          final Color badgeBg = live
              ? TvAppTokens.of(context).live
              : (focused
                  ? TvAppTokens.of(context).accent
                  : TvAppTokens.of(context).sel);
          final Color badgeFg = (live || focused)
              ? TvAppTokens.of(context).onAccent
              : TvAppTokens.of(context).muted;
          return Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
            decoration: BoxDecoration(
              color: focused ? TvAppTokens.of(context).sel : Colors.transparent,
              borderRadius: BorderRadius.circular(TvTokens.rMenuItem),
              border: focused
                  ? Border.all(
                      color: TvAppTokens.of(context).accent,
                      width: TvDimens.focusOutline,
                    )
                  : null,
            ),
            child: Row(
              children: <Widget>[
                Container(
                  width: 108,
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: badgeBg,
                    borderRadius: BorderRadius.circular(TvTokens.rSmall),
                  ),
                  child: Text(
                    badge,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TvAppTokens.of(context).ui(
                      TvDimens.caption,
                      weight: FontWeight.w800,
                      color: badgeFg,
                    ),
                  ),
                ),
                const SizedBox(width: 16),
                Expanded(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        program.title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TvAppTokens.of(context).ui(
                          TvDimens.titleS,
                          weight: FontWeight.w700,
                          color: focused
                              ? TvAppTokens.of(context).accentBright
                              : (past
                                  ? TvAppTokens.of(context).muted
                                  : TvAppTokens.of(context).text),
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        '${tvTime(context, program.startDateTime)} – ${tvTime(context, program.stopDateTime)}  ·  ${tvDuration(context, program.duration)}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TvAppTokens.of(context).ui(
                          TvDimens.label,
                          color: TvAppTokens.of(context).muted,
                        ),
                      ),
                    ],
                  ),
                ),
                if (allowPlan) ...<Widget>[
                  const SizedBox(width: 12),
                  Icon(
                    planned
                        ? Icons.event_available_rounded
                        : Icons.fiber_dvr_rounded,
                    key: ValueKey<String>(
                      'dvr-${planned ? 'scheduled' : 'available'}-${program.startTime}',
                    ),
                    semanticLabel: planned
                        ? context.l10n.dvrScheduled
                        : context.l10n.dvrSchedule,
                    color: planned
                        ? TvAppTokens.of(context).live
                        : TvAppTokens.of(context).accentBright,
                    size: TvDimens.headline,
                  ),
                  if (planned) ...<Widget>[
                    const SizedBox(width: 8),
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 170),
                      child: Text(
                        context.l10n.dvrScheduled,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TvAppTokens.of(context)
                            .ui(TvDimens.label, weight: FontWeight.w700),
                      ),
                    ),
                  ],
                ],
                if (replay) ...<Widget>[
                  const SizedBox(width: 16),
                  // Pastille « REPLAY » : dit AVANT d'appuyer que OK relance
                  // cette émission. Pleine sous le focus, contour sinon.
                  Container(
                    key: const ValueKey<String>('guide-replay-pill'),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 8,
                    ),
                    decoration: BoxDecoration(
                      color: focused
                          ? TvAppTokens.of(context).accent
                          : Colors.transparent,
                      borderRadius: BorderRadius.circular(TvTokens.rSmall),
                      border: Border.all(
                        color: TvAppTokens.of(context).accent,
                        width: TvDimens.focusOutline,
                      ),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Icon(
                          Icons.replay_rounded,
                          size: TvDimens.titleS,
                          color: focused
                              ? TvAppTokens.of(context).onAccent
                              : TvAppTokens.of(context).accentBright,
                        ),
                        const SizedBox(width: 8),
                        Text(
                          context.l10n.badgeReplay,
                          maxLines: 1,
                          style: TvAppTokens.of(context).ui(
                            TvDimens.caption,
                            weight: FontWeight.w800,
                            color: focused
                                ? TvAppTokens.of(context).onAccent
                                : TvAppTokens.of(context).accentBright,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ],
            ),
          );
        },
      ),
    );
  }
}
