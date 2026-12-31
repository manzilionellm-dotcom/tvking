import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_back_guard.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_remote_map.dart';
import 'tv_localized_format.dart';

/// Une réponse nulle au dialogue ne change rien. Une réponse sans échéance
/// maintient l'enregistrement jusqu'à l'arrêt manuel, sauf si [stop] est vrai.
@immutable
class DvrTimerChoice {
  const DvrTimerChoice(
      {this.stop = false, this.background = false, this.until});

  final bool stop;
  final bool background;
  final DateTime? until;
}

Future<DvrTimerChoice?> showDvrTimer(
  BuildContext context, {
  required bool recording,
  bool allowBackground = false,
  DateTime? programEnd,
  DateTime? deadline,
}) {
  // L'heure d'arrêt affichée avance si on laisse le dialogue ouvert. La
  // durée réelle part de la validation, même après plusieurs minutes.
  final minutes = Stream<int>.periodic(const Duration(minutes: 1), (i) => i);
  return showDialog<DvrTimerChoice>(
    context: context,
    builder: (_) => StreamBuilder<int>(
      stream: minutes,
      builder: (context, _) => _timerDialog(
        context,
        recording,
        programEnd?.toLocal(),
        deadline?.toLocal(),
        allowBackground,
      ),
    ),
  );
}

Widget _timerDialog(
  BuildContext context,
  bool recording,
  DateTime? programEnd,
  DateTime? deadline,
  bool allowBackground,
) {
  final l = context.l10n;
  final t = TvAppTokens.of(context);
  final now = DateTime.now();

  void close([DvrTimerChoice? choice]) {
    // Pendant l'animation de fermeture un deuxième OK ne doit pas dépiler
    // le lecteur. Une fin d'émission dépassée n'autorise jamais un REC libre.
    if (ModalRoute.isCurrentOf(context) != true) return;
    final expired = choice?.until?.isAfter(DateTime.now()) == false;
    Navigator.of(context).pop(expired ? null : choice);
  }

  DvrTimerChoice extend() {
    final current = DateTime.now();
    final start =
        deadline != null && deadline.isAfter(current) ? deadline : current;
    return DvrTimerChoice(until: start.add(const Duration(minutes: 15)));
  }

  Widget option(
    IconData icon,
    String label,
    DvrTimerChoice? Function() choose, {
    bool autofocus = false,
  }) {
    final end = choose()?.until;
    return Padding(
      key: ValueKey(label),
      padding: const EdgeInsets.symmetric(vertical: TvDimens.rowGap / 2),
      child: TvFocusable(
        autofocus: autofocus,
        scale: TvFocusScale.none,
        baseColor: t.card,
        onSelect: () => close(choose()),
        child: ConstrainedBox(
          constraints: const BoxConstraints(
            minHeight: kMinInteractiveDimension,
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: TvDimens.gutter,
              vertical: TvDimens.rowGap,
            ),
            child: Row(
              children: [
                Icon(
                  icon,
                  size: TvDimens.title,
                  color: icon == Icons.stop_rounded ? t.live : t.accentBright,
                ),
                const SizedBox(width: TvDimens.gutter),
                Expanded(child: Text(label, style: t.ui(TvDimens.body))),
                if (end != null) ...[
                  const SizedBox(width: TvDimens.gutter),
                  Text(tvTime(context, end), style: t.mono(TvDimens.label)),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  return Dialog(
    backgroundColor: t.panel,
    insetPadding: const EdgeInsets.symmetric(
      horizontal: TvDimens.safeH,
      vertical: TvDimens.safeV,
    ),
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(TvDimens.panelRadius),
    ),
    child: SizedBox(
      width: TvDimens.columnWidth * 11,
      child: Padding(
        padding: const EdgeInsets.all(TvDimens.gutter),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Icon(
                  Icons.fiber_manual_record,
                  size: TvDimens.label,
                  color: t.live,
                ),
                const SizedBox(width: TvDimens.rowGap),
                Text(
                  l.tvRec,
                  style: t.ui(
                    TvDimens.label,
                    weight: FontWeight.bold,
                    color: t.live,
                  ),
                ),
                const SizedBox(width: TvDimens.gutter),
                Expanded(
                  child: Text(
                    l.dvrTimer,
                    style: t.ui(TvDimens.title, weight: FontWeight.bold),
                  ),
                ),
              ],
            ),
            if (recording && deadline != null && deadline.isAfter(now))
              Text(
                '${l.dvrUntil} · ${tvTime(context, deadline)}',
                style: t.ui(TvDimens.body, color: t.accentBright),
              ),
            const SizedBox(height: TvDimens.rowGap),
            Text(l.dvrLiveHint, style: t.body(TvDimens.label, color: t.muted)),
            const SizedBox(height: TvDimens.gutter / 2),
            Flexible(
              child: Focus(
                canRequestFocus: false,
                onKeyEvent: (_, event) {
                  final action = readTvRemoteKey(event.logicalKey)?.action;
                  if (action == TvRemoteAction.back) {
                    if (event is KeyDownEvent) {
                      TvBackGuard.markHandled();
                      close();
                    }
                    return KeyEventResult.handled;
                  }
                  if (action != TvRemoteAction.up &&
                      action != TvRemoteAction.down) {
                    return KeyEventResult.ignored;
                  }
                  // Le parcours séquentiel rend visible la ligne suivante,
                  // même quand elle est entièrement hors cadre en 540p.
                  if (event is! KeyUpEvent) {
                    final focus = FocusManager.instance.primaryFocus;
                    if (action == TvRemoteAction.up) {
                      focus?.previousFocus();
                    } else {
                      focus?.nextFocus();
                    }
                  }
                  return KeyEventResult.handled;
                },
                child: SingleChildScrollView(
                  child: Column(
                    children: [
                      if (recording) ...[
                        option(
                          Icons.stop_rounded,
                          l.dvrStop,
                          () => const DvrTimerChoice(stop: true),
                          autofocus: true,
                        ),
                        option(Icons.more_time_rounded, l.dvrExtend, extend),
                      ],
                      if (!recording)
                        option(
                          Icons.all_inclusive_rounded,
                          l.dvrNoTimer,
                          () => const DvrTimerChoice(),
                          autofocus: true,
                        ),
                      if (allowBackground && !recording)
                        option(Icons.fiber_dvr_rounded, l.dvrBackground,
                            () => const DvrTimerChoice(background: true)),
                      if (programEnd != null && programEnd.isAfter(now))
                        option(
                          Icons.live_tv_rounded,
                          l.dvrEndProgram,
                          () => DvrTimerChoice(until: programEnd),
                        ),
                      if (recording)
                        option(
                          Icons.all_inclusive_rounded,
                          l.dvrNoTimer,
                          () => const DvrTimerChoice(),
                        )
                      else
                        for (final minutes in const [15, 30, 60, 90, 120])
                          option(
                            Icons.timer_outlined,
                            tvDuration(context, Duration(minutes: minutes)),
                            () => DvrTimerChoice(
                              until: DateTime.now().add(
                                Duration(minutes: minutes),
                              ),
                            ),
                          ),
                      option(Icons.close_rounded, l.tvCancel, () => null),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}
