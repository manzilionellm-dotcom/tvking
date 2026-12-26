import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../channels/domain/channel.dart';
import '../../epg/domain/epg_program.dart';
import '../../recordings/data/nova_dvr.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_back_guard.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_remote_map.dart';
import 'tv_localized_format.dart';
import 'tv_recordings_screen.dart' show showDvrChoice;

/// La TV n'a pas toujours de clavier ni de souris. Le pavé directionnel
/// suffit pour choisir une date, même si le fournisseur n'a livré aucun guide.
/// Aucune réservation avant l'appui sur le bouton de confirmation.
Future<void> scheduleWithRemote(
  BuildContext context,
  NovaDvr dvr,
  Channel channel,
) async {
  final program = await showDialog<EpgProgram>(
    context: context,
    builder: (_) => _RemoteSchedule(channel: channel),
  );
  if (program == null || !context.mounted) return;
  final result = await dvr.schedule(channel, program);
  if (!context.mounted) return;
  final l = context.l10n;
  if (result != DvrResult.saved) {
    await showDvrChoice(context,
        title: switch (result) {
          DvrResult.notificationsOff => l.dvrNotificationRequired,
          DvrResult.past => l.dvrMobileFuture,
          DvrResult.conflict => l.dvrConflict,
          DvrResult.disabled => l.dvrDisabled,
          _ => l.dvrUnavailable,
        });
    return;
  }
  final when =
      '${tvDateTime(context, program.startDateTime)} – ${tvDateTime(context, program.stopDateTime)}';
  final selected = await showDvrChoice(
    context,
    title: l.dvrReady,
    description: dvr.exact ? when : '$when\n${l.dvrAlarmHint}',
    choices: {if (!dvr.exact) 1: l.dvrAlarm},
  );
  if (selected == 1 &&
      context.mounted &&
      !await NovaDvrRuntime.settings() &&
      context.mounted) {
    await showDvrChoice(context, title: l.dvrOpenHint);
  }
}

class _RemoteSchedule extends StatefulWidget {
  const _RemoteSchedule({required this.channel});
  final Channel channel;

  @override
  State<_RemoteSchedule> createState() => _RemoteScheduleState();
}

class _RemoteScheduleState extends State<_RemoteSchedule> {
  static const _durations = [15, 30, 60, 90, 120];
  DateTime _day = DateTime.now().add(const Duration(minutes: 5));
  late int _hour = _day.hour;
  late int _minute = _day.minute;
  int _duration = 1;
  bool _invalid = false;

  DateTime get _start =>
      DateTime(_day.year, _day.month, _day.day, _hour, _minute);

  void _confirm() {
    if (ModalRoute.isCurrentOf(context) != true) return;
    final start = _start;
    // Un passage à l'heure d'été peut faire disparaître une heure locale.
    // Ne jamais accepter la normalisation silencieuse faite par DateTime.
    if (!start.isAfter(DateTime.now()) ||
        start.hour != _hour ||
        start.minute != _minute ||
        !DateUtils.isSameDay(start, _day)) {
      setState(() => _invalid = true);
      return;
    }
    Navigator.pop(
        context,
        EpgProgram(
          channelId: widget.channel.id,
          title: widget.channel.cleanName,
          startTime: start.millisecondsSinceEpoch,
          stopTime: start
              .add(Duration(minutes: _durations[_duration]))
              .millisecondsSinceEpoch,
        ));
  }

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final l = context.l10n;
    final material = MaterialLocalizations.of(context);
    final time = TimeOfDay(hour: _hour, minute: _minute);
    final end = _start.add(Duration(minutes: _durations[_duration]));
    Widget field(
        String id, String label, String value, ValueChanged<int> step) {
      void adjust(int delta) => setState(() {
            _invalid = false;
            step(delta);
          });
      return Focus(
        canRequestFocus: false,
        onKeyEvent: (_, event) {
          final direction = readTvRemoteKey(event.logicalKey)?.action;
          if (direction == TvRemoteAction.back) {
            if (event is KeyDownEvent) {
              TvBackGuard.markHandled();
              Navigator.pop(context);
            }
            return KeyEventResult.handled;
          }
          if (direction != TvRemoteAction.left &&
              direction != TvRemoteAction.right) {
            return KeyEventResult.ignored;
          }
          if (event is! KeyUpEvent) {
            final rtl = Directionality.of(context) == TextDirection.rtl;
            adjust((direction == TvRemoteAction.right) != rtl ? 1 : -1);
          }
          return KeyEventResult.handled;
        },
        child: TvFocusable(
          key: ValueKey('dvr-tv-$id'),
          scale: TvFocusScale.none,
          autofocus: id == 'date',
          onSelect: () => FocusManager.instance.primaryFocus?.nextFocus(),
          child: Row(children: [
            Expanded(child: Text(label, style: t.ui(TvDimens.label))),
            GestureDetector(
              onTap: () => adjust(-1),
              child: const SizedBox.square(
                  dimension: kMinInteractiveDimension,
                  child: Icon(Icons.chevron_left_rounded)),
            ),
            Expanded(
                flex: 2,
                child: Text(value,
                    textAlign: TextAlign.center, style: t.ui(TvDimens.titleS))),
            GestureDetector(
              onTap: () => adjust(1),
              child: const SizedBox.square(
                  dimension: kMinInteractiveDimension,
                  child: Icon(Icons.chevron_right_rounded)),
            ),
          ]),
        ),
      );
    }

    return Dialog(
      backgroundColor: t.panel,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: TvDimens.columnWidth * 11),
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(TvDimens.gutter),
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('${l.dvrLabel} · ${widget.channel.cleanName}',
                style: t.ui(TvDimens.title, weight: FontWeight.w700),
                maxLines: 1,
                overflow: TextOverflow.ellipsis),
            const SizedBox(height: TvDimens.cardRadius),
            Text(l.dvrBackgroundHint, style: t.ui(TvDimens.caption, color: t.muted)),
            field('date', material.dateInputLabel,
                material.formatMediumDate(_day), (step) {
              final day = DateTime(_day.year, _day.month, _day.day + step);
              if (!day.isBefore(DateUtils.dateOnly(DateTime.now()))) _day = day;
            }),
            field(
                'hour',
                material.timePickerHourLabel,
                material.formatTimeOfDay(time, alwaysUse24HourFormat: true),
                (step) => _hour = (_hour + step) % 24),
            field(
                'minute',
                material.timePickerMinuteLabel,
                material.formatMinute(time),
                (step) => _minute = (_minute + step) % 60),
            field(
                'duration',
                l.dvrTimer,
                tvDuration(context, Duration(minutes: _durations[_duration])),
                (step) => _duration = (_duration + step) % _durations.length),
            Padding(
                padding:
                    const EdgeInsets.symmetric(vertical: TvDimens.cardRadius),
                child: Text(
                    _invalid
                        ? l.dvrMobileFuture
                        : '${tvDateTime(context, _start)} – ${tvDateTime(context, end)}',
                    style: t.ui(TvDimens.label,
                        color: _invalid ? t.live : t.muted))),
            TvFocusable(
              key: const ValueKey('dvr-tv-confirm'),
              onSelect: _confirm,
              baseColor: t.card,
              scale: TvFocusScale.none,
              child: Padding(
                  padding: const EdgeInsets.all(TvDimens.cardRadius),
                  child: Text(l.dvrSchedule,
                      textAlign: TextAlign.center,
                      style: t.ui(TvDimens.titleS, color: t.accentBright))),
            ),
          ]),
        ),
      ),
    );
  }
}
