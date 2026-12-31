import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../cast/data/cast_platform.dart';
import '../../channels/domain/channel.dart';
import '../../epg/domain/epg_program.dart';
import '../../recordings/data/nova_dvr.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import '../../recordings/data/nova_dvr_storage.dart';
import '../../recordings/data/recording_repository.dart';
import '../../recordings/domain/recording.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_dimens.dart';
import 'tv_localized_format.dart';

/// La taille de la fenêtre ne distingue pas un téléphone d'une TV.
bool get mobileDvr => kNovaDvrLab && CastPlatform.isAndroidHandset;

/// Sans heure de fin, seul l'ancien REC lié au lecteur peut être utilisé.
/// Sans heure de début, le service autonome démarre immédiatement.
@immutable
class MobileDvrChoice {
  const MobileDvrChoice._(this.until, {this.start});

  final DateTime? start;
  final DateTime? until;
  bool get manual => until == null;

  Future<DvrResult> submit(NovaDvr dvr, Channel channel, EpgProgram? program) {
    final end = until;
    final from = start;
    if (end == null) return Future.value(DvrResult.unavailable);
    if (from != null) {
      // Même file et mêmes contrôles de droits et de chevauchement que
      // le guide, y compris pour une chaîne sans programme publié.
      return dvr.schedule(
        channel,
        EpgProgram(
          channelId: channel.id,
          title: channel.cleanName,
          startTime: from.millisecondsSinceEpoch,
          stopTime: end.millisecondsSinceEpoch,
        ),
      );
    }
    final title = program != null &&
            program.channelId == channel.id &&
            program.isLiveAt(DateTime.now())
        ? program.title
        : channel.cleanName;
    return dvr.startNow(channel, title, end);
  }
}

Future<MobileDvrChoice?> showMobileDvr(
  BuildContext context, {
  required String channelName,
  DateTime? programEnd,
  NovaDvrStorage? storage,
  WidgetBuilder? recordingsBuilder,
  bool canSchedule = true,
}) =>
    showModalBottomSheet<MobileDvrChoice>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: TvAppTokens.of(context).panel,
      constraints: const BoxConstraints(maxWidth: TvDimens.columnWidth * 11),
      builder: (_) => _MobileTimer(
        channelName: channelName,
        programEnd: programEnd?.toLocal(),
        storage: storage ?? NovaDvrStorage.instance,
        recordingsBuilder: recordingsBuilder,
        canSchedule: canSchedule,
      ),
    );

class _MobileTimer extends StatefulWidget {
  const _MobileTimer({
    required this.channelName,
    required this.storage,
    required this.recordingsBuilder,
    required this.canSchedule,
    this.programEnd,
  });
  final String channelName;
  final NovaDvrStorage storage;
  // L'entrée DVR propose seulement une date et la bibliothèque. REC garde
  // les départs immédiats et le choix manuel, indépendamment de ce menu.
  final WidgetBuilder? recordingsBuilder;
  final bool canSchedule;
  final DateTime? programEnd;

  @override
  State<_MobileTimer> createState() => _MobileTimerState();
}

class _MobileTimerState extends State<_MobileTimer> {
  late final _volumes = widget.storage.disks();
  late final Timer _minute;
  DateTime? _start;
  int _duration = 30;
  bool _invalid = false;
  bool _choosing = false;

  @override
  void initState() {
    super.initState();
    _minute = Timer.periodic(const Duration(minutes: 1), (_) {
      if (_start == null) setState(() {});
    });
  }

  @override
  void dispose() {
    _minute.cancel();
    super.dispose();
  }

  Future<void> _pickStart() async {
    if (_choosing) return;
    _choosing = true;
    try {
      final now = DateTime.now();
      final initial = _start?.isAfter(now) == true
          ? _start!
          : now.add(const Duration(minutes: 5));
      final day = await showDatePicker(
        context: context,
        initialDate: initial,
        firstDate: now,
        lastDate: DateTime(9999, 12, 31),
      );
      if (!mounted || day == null) return;
      final time = await showTimePicker(
        context: context,
        initialTime: TimeOfDay.fromDateTime(initial),
      );
      if (!mounted || time == null) return;
      final from = DateTime(
        day.year,
        day.month,
        day.day,
        time.hour,
        time.minute,
      );
      // Une heure passée ou inexistante au changement d'heure n'est jamais
      // reportée silencieusement au lendemain.
      setState(() {
        _invalid = !from.isAfter(DateTime.now()) ||
            !DateUtils.isSameDay(from, day) ||
            from.hour != time.hour ||
            from.minute != time.minute;
        _start = _invalid ? null : from;
      });
    } finally {
      _choosing = false;
    }
  }

  void _select(MobileDvrChoice choice) {
    if (_choosing || ModalRoute.isCurrentOf(context) != true) return;
    final now = DateTime.now();
    if (choice.start?.isAfter(now) == false ||
        choice.until?.isAfter(now) == false) {
      setState(() => _invalid = true);
      return;
    }
    Navigator.of(context).pop(choice);
  }

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final l = context.l10n;
    final from = _start;
    final programEnd = widget.programEnd;
    final now = DateTime.now();
    final base = from ?? now;
    final library = widget.recordingsBuilder;
    return SafeArea(
      top: false,
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(TvDimens.gutter),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                if (library == null)
                  Icon(Icons.fiber_manual_record_rounded, color: t.live)
                else
                  Icon(Icons.event_available_rounded, color: t.accentBright),
                const SizedBox(width: TvDimens.cardRadius),
                Expanded(
                  child: Text(
                    library == null
                        ? widget.channelName
                        : '${l.dvrLabel} · ${widget.channelName}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: t.ui(TvDimens.titleS, weight: FontWeight.w700),
                  ),
                ),
                IconButton(
                  tooltip: l.tvCancel,
                  icon: Icon(Icons.close, color: t.text),
                  onPressed: () => Navigator.pop(context),
                ),
              ],
            ),
            if (library != null)
              OutlinedButton.icon(
                key: const ValueKey('dvr-phone-library'),
                icon: const Icon(Icons.video_library_rounded),
                label: Text(l.tvMyRecordings),
                style: OutlinedButton.styleFrom(foregroundColor: t.text),
                onPressed: () => Navigator.of(context)
                    .push<void>(MaterialPageRoute<void>(builder: library)),
              ),
            if (!widget.canSchedule)
              Text(l.dvrDisabled, style: t.ui(TvDimens.label, color: t.live))
            else ...[
              const SizedBox(height: TvDimens.cardRadius),
              OutlinedButton.icon(
                key: const ValueKey('dvr-phone-date'),
                icon: const Icon(Icons.calendar_month_rounded),
                onPressed: _pickStart,
                label: Text(
                  from == null ? l.dvrSchedule : tvDateTime(context, from),
                ),
                style: OutlinedButton.styleFrom(
                  foregroundColor: t.accentBright,
                ),
              ),
              if (_invalid)
                Text(
                  l.dvrMobileFuture,
                  style: t.ui(TvDimens.label, color: t.live),
                ),
              if (library == null || from != null)
                Text(l.dvrMobileHint, style: t.ui(TvDimens.label)),
              FutureBuilder<List<DvrDisk>>(
                future: _volumes,
                builder: (_, snapshot) {
                  final disk =
                      snapshot.data?.where((v) => v.selected).firstOrNull;
                  if (disk == null) return const SizedBox.shrink();
                  final hint = !disk.ready
                      ? l.dvrLowSpace
                      : disk.internal && RecordingRepository.publishesToGallery
                          ? l.dvrMobileGallery
                          : '${l.settingsStorage} · ${disk.internal ? l.dvrMobileStorage : disk.label}';
                  return Text(
                    hint,
                    style: t.ui(TvDimens.caption, color: t.muted),
                  );
                },
              ),
              if (library == null || from != null) ...[
                const SizedBox(height: TvDimens.cardRadius),
                Text(
                  l.dvrTimer,
                  style: t.ui(TvDimens.label, weight: FontWeight.bold),
                ),
                // L'heure d'arrêt réelle est calculée au toucher, pas à l'ouverture.
                Wrap(
                  spacing: TvDimens.cardRadius,
                  children: [
                    if (from == null &&
                        programEnd != null &&
                        programEnd.isAfter(now))
                      _option(l.dvrEndProgram, programEnd, null),
                    for (final m in const [15, 30, 60, 90, 120])
                      _option(
                        tvDuration(context, Duration(minutes: m)),
                        base.add(Duration(minutes: m)),
                        m,
                      ),
                  ],
                ),
                if (from != null) ...[
                  FilledButton.icon(
                    key: const ValueKey('dvr-phone-confirm'),
                    onPressed: () => _select(
                      MobileDvrChoice._(
                        from.add(Duration(minutes: _duration)),
                        start: from,
                      ),
                    ),
                    icon: const Icon(Icons.event_available_rounded),
                    label: Text(l.dvrSchedule),
                    style: FilledButton.styleFrom(
                      backgroundColor: t.accentBright,
                      foregroundColor: t.bg,
                    ),
                  ),
                  TextButton(
                    onPressed: () => setState(() {
                      _start = null;
                      _invalid = false;
                    }),
                    child: Text(l.buttonBack, style: t.ui(TvDimens.label)),
                  ),
                ] else if (library == null)
                  TextButton(
                    key: const ValueKey('dvr-phone-manual'),
                    onPressed: () => _select(const MobileDvrChoice._(null)),
                    child: Text(
                      l.dvrMobileManual,
                      style: t.ui(TvDimens.caption, color: t.muted),
                    ),
                  ),
              ],
            ],
          ],
        ),
      ),
    );
  }

  Widget _option(String label, DateTime end, int? minutes) {
    final t = TvAppTokens.of(context);
    final selected = _start != null && minutes == _duration;
    final time = DateUtils.isSameDay(_start ?? DateTime.now(), end)
        ? tvTime(context, end)
        : tvDateTime(context, end);
    return FilledButton(
      key: ValueKey('dvr-phone-duration-${minutes ?? 0}'),
      style: FilledButton.styleFrom(
        backgroundColor: selected ? t.accentBright : t.card,
        foregroundColor: selected ? t.bg : t.text,
      ),
      onPressed: () {
        if (minutes == null) {
          _select(MobileDvrChoice._(end));
        } else if (_start == null) {
          _select(
            MobileDvrChoice._(DateTime.now().add(Duration(minutes: minutes))),
          );
        } else {
          setState(() => _duration = minutes);
        }
      },
      child: Text('$label · $time', textAlign: TextAlign.center),
    );
  }
}

/// Une programmation validée n'est pas encore une vidéo en galerie.
/// L'autorisation d'alarme peut changer pendant l'ouverture du dialogue.
Future<void> showMobileScheduleSaved(
  BuildContext context,
  NovaDvr dvr,
  DateTime start,
  DateTime end,
) async {
  final l = context.l10n;
  final allow = await showDialog<bool>(
    context: context,
    builder: (ctx) => ListenableBuilder(
      listenable: dvr,
      builder: (_, __) => AlertDialog(
        scrollable: true,
        title: Text(l.dvrReady),
        content: Text(
          '${tvDateTime(ctx, start)} – ${tvDateTime(ctx, end)}'
          '${dvr.exact ? "" : "\n${l.dvrMobileAlarm}"}',
        ),
        actions: [
          if (!dvr.exact)
            TextButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(l.dvrAlarm),
            ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(l.buttonOk),
          ),
        ],
      ),
    ),
  );
  if (allow == true &&
      context.mounted &&
      !await NovaDvrRuntime.settings() &&
      context.mounted) {
    ScaffoldMessenger.maybeOf(context)
        ?.showSnackBar(SnackBar(content: Text(l.dvrMobileAlarm)));
  }
}

/// La lecture locale est indépendante de la publication Android. Les actions
/// se replient sous le titre pour laisser l'état lisible en mode portrait.
class MobileRecordingCard extends StatefulWidget {
  const MobileRecordingCard({
    required this.recording,
    required this.onPlay,
    required this.onDelete,
    required this.onExport,
    required this.onRetry,
    this.onCancelCopy,
    super.key,
  });
  final Recording recording;
  final VoidCallback onPlay;
  final VoidCallback onDelete;
  final VoidCallback onExport;
  final Future<void> Function() onRetry;
  final VoidCallback? onCancelCopy;

  @override
  State<MobileRecordingCard> createState() => _MobileRecordingCardState();
}

class _MobileRecordingCardState extends State<MobileRecordingCard> {
  bool _retrying = false;

  Future<void> _retry() async {
    if (_retrying || !widget.recording.deviceCopyFailed) return;
    setState(() => _retrying = true);
    try {
      await widget.onRetry();
    } catch (_) {
      // Ne pas afficher un message technique pouvant contenir un chemin.
      if (mounted) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          SnackBar(content: Text(context.l10n.dvrMobileGalleryFailed)),
        );
      }
    } finally {
      if (mounted) setState(() => _retrying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final rec = widget.recording;
    final t = TvAppTokens.of(context);
    final l = context.l10n;
    final copying =
        rec.deviceCopyPending || (_retrying && !rec.deviceCopySaved);
    final title = rec.programTitle;
    final status = rec.deviceCopySaved
        ? l.recordingGallerySaved
        : copying
            ? l.recordingGallerySaving
            : rec.deviceCopyStatus == 'CANCELLED'
                ? l.dvrMobileLocalOnly
                : rec.deviceCopyFailed
                ? l.dvrMobileGalleryFailed
                : rec.autoStopReason != null || rec.fileSizeBytes <= 0
                    ? l.dvrFailed
                    : l.dvrMobileLocalOnly;
    return Material(
      color: t.card,
      borderRadius: BorderRadius.circular(TvDimens.cardRadius),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            onTap: widget.onPlay,
            child: Padding(
              padding: const EdgeInsets.all(TvDimens.cardRadius),
              child: Row(
                children: [
                  Icon(
                    Icons.play_circle_fill_rounded,
                    color: t.accentBright,
                    size: TvDimens.headline,
                  ),
                  const SizedBox(width: TvDimens.cardRadius),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          title != null &&
                                  title.isNotEmpty &&
                                  title != rec.channelName
                              ? '${rec.channelName} · $title'
                              : rec.channelName,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: t.ui(TvDimens.titleS, weight: FontWeight.w700),
                        ),
                        Text(
                          '${tvDateTime(context, DateTime.fromMillisecondsSinceEpoch(rec.startedAt))} · ${tvDuration(context, rec.duration)} · ${tvBytes(context, rec.fileSizeBytes)}',
                          style: t.ui(TvDimens.caption, color: t.muted),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: TvDimens.cardRadius,
            ),
            child: Semantics(
              liveRegion: true,
              child: Text(
                status,
                style: t.ui(
                  TvDimens.label,
                  color: rec.deviceCopySaved ? t.accentBright : t.text,
                ),
              ),
            ),
          ),
          if (copying) ...[
            const Padding(
              padding: EdgeInsets.all(TvDimens.cardRadius),
              child: LinearProgressIndicator(),
            ),
            if (rec.deviceCopyPending && widget.onCancelCopy != null)
              TextButton.icon(
                key: const ValueKey('dvr-phone-cancel-copy'),
                icon: const Icon(Icons.stop_circle_outlined),
                onPressed: widget.onCancelCopy,
                label: Text(l.dvrCancelCopy),
                style: TextButton.styleFrom(foregroundColor: t.accentBright),
              ),
          ] else
            Wrap(
              alignment: WrapAlignment.end,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (rec.deviceCopyFailed)
                  TextButton.icon(
                    key: const ValueKey('dvr-phone-retry'),
                    icon: const Icon(Icons.refresh_rounded),
                    label: Text(l.buttonRetry),
                    onPressed: _retry,
                    style: TextButton.styleFrom(
                      foregroundColor: t.accentBright,
                    ),
                  ),
                IconButton(
                  icon: const Icon(Icons.usb_rounded),
                  color: t.muted,
                  tooltip: l.dvrExportUsb,
                  onPressed: widget.onExport,
                ),
                IconButton(
                  icon: const Icon(Icons.delete_outline_rounded),
                  color: t.muted,
                  tooltip: l.tvDelete,
                  onPressed: widget.onDelete,
                ),
              ],
            ),
        ],
      ),
    );
  }
}
