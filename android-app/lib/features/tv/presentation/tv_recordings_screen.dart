// =========================================================
//  tv_recordings_screen.dart — « Mes enregistrements » (10-foot)
// =========================================================
//  Liste des vidéos enregistrées par le client (RecordingRepository). Chaque
//  ligne est focusable au D-pad : OK = LIRE EN INTERNE (lecteur dédié
//  TvRecordingPlayerScreen, moteur natif ExoPlayer — le MÊME que le direct),
//  bouton corbeille = SUPPRIMER.
//
//  IMPORTANT : on ne délègue PLUS à un lecteur externe (open_filex/intent VIEW).
//  Sur cette box, le .ts tombait sur la Galerie Android qui CRASHE (FATAL
//  EXCEPTION gallery3d) et tue l'app. La lecture interne supprime ce risque.
// =========================================================
import 'dart:io';

import 'package:flutter/material.dart';

import '../../../core/i18n/l10n_extension.dart';
import 'tv_localized_format.dart';

import '../../recordings/data/nova_dvr.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import 'tv_dvr_storage.dart';
import 'tv_dvr_mobile.dart';
import '../../recordings/data/recording_repository.dart';
import '../../recordings/domain/recording.dart';
import '../core/tv_dimens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_app_tokens.dart';
import 'tv_components.dart';
import 'tv_recording_player_screen.dart';

class TvRecordingsScreen extends StatelessWidget {
  const TvRecordingsScreen({super.key, this.dvr, this.recordings});

  final NovaDvr? dvr;
  final Stream<List<Recording>>? recordings;

  @override
  Widget build(BuildContext context) {
    return StreamBuilder<List<Recording>>(
      stream: recordings ?? RecordingRepository.instance.stream,
      initialData:
          recordings == null ? RecordingRepository.instance.current : null,
      builder: (BuildContext context, AsyncSnapshot<List<Recording>> snap) {
        final List<Recording> recs = snap.data ?? const <Recording>[];
        if (!kNovaDvrLab) return _list(context, recs);
        final recorder = dvr ?? NovaDvr.instance;
        return ListenableBuilder(
          listenable: recorder,
          builder: (_, __) {
            final list = _list(context, recs, recorder);
            if (!kNovaDvrLab || dvr != null) return list;
            final t = context.l10n;
            final tokens = TvAppTokens.of(context);
            final hint = recorder.capturing && !recorder.foreground
                ? t.dvrServiceUnavailable
                : !recorder.exact &&
                        recorder.plans
                            .any((e) => e.status == DvrStatus.scheduled)
                    ? (mobileDvr ? t.dvrMobileAlarm : t.dvrAlarmHint)
                    : null;
            return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TvFocusable(
                    baseColor: tokens.card,
                    scale: TvFocusScale.none,
                    autofocus: recorder.plans.isEmpty && recs.isEmpty,
                    onSelect: () => _options(context, recorder),
                    child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(children: [
                          Icon(Icons.settings_rounded,
                              color: tokens.accentBright),
                          const SizedBox(width: 12),
                          Expanded(
                              child: Text(
                                  '${t.dvrLabel} · ${t.settingsStorage} · ${t.dvrConnections} (${recorder.limit})',
                                  style: tokens.ui(TvDimens.titleS),
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis)),
                          Icon(Icons.chevron_right_rounded,
                              color: tokens.muted),
                        ])),
                  ),
                  if (hint != null)
                    Text(hint,
                        style: tokens.ui(TvDimens.label,
                            color: tokens.accentBright)),
                  const SizedBox(height: 12),
                  Expanded(child: list),
                ]);
          },
        );
      },
    );
  }

  Future<void> _options(BuildContext context, NovaDvr recorder) async {
    final t = context.l10n;
    final choice = await showDvrChoice(context, title: t.dvrLabel, choices: {
      0: t.settingsStorage,
      1: '${t.dvrConnections} · ${recorder.limit}',
      if (!recorder.exact) 2: t.dvrAlarm,
      if (recorder.capturing) 3: t.dvrStopAll,
    });
    if (!context.mounted) return;
    if (choice == 0) {
      await showDvrStorage(context);
    } else if (choice == 1) {
      final selected = await showDvrChoice(context,
          title: t.dvrConnections,
          description: t.dvrQuotaHint,
          choices: {
            for (int i = 1; i <= 4; i++)
              i: '${i == recorder.limit ? "✓ " : ""}$i'
          });
      if (selected != null &&
          !await recorder.setLimit(selected) &&
          context.mounted) {
        await showDvrChoice(context, title: t.dvrConflict);
      }
    } else if (choice == 2) {
      final agreed = await showDvrChoice(context,
          title: t.dvrAlarm,
          description: mobileDvr ? t.dvrMobileAlarm : t.dvrAlarmHint,
          choices: {1: t.dvrAlarm},
          backFirst: true);
      if (agreed == 1 && !await NovaDvrRuntime.settings() && context.mounted) {
        await showDvrChoice(context,
            title: mobileDvr ? t.dvrMobileAlarm : t.dvrOpenHint);
      }
    } else if (choice == 3) {
      final ok = await showDvrChoice(context,
          title: t.dvrStopAll, choices: {1: t.dvrStopAll}, backFirst: true);
      if (ok == 1) await recorder.stopAll();
    }
  }

  Widget _list(
    BuildContext context,
    List<Recording> recs, [
    NovaDvr? recorder,
  ]) {
    final t = context.l10n;
    final plans = recorder?.plans ?? const <DvrPlan>[];
    // Une capture programmée en cours dispose déjà d'une ligne avec
    // l'action d'arrêt. Le fichier ne devient lisible qu'après clôture.
    final files = plans.isEmpty
        ? recs
        : recs
            .where(
              (rec) =>
                  rec.endedAt != null ||
                  !plans.any(
                    (plan) =>
                        _isRunning(plan) && plan.channelId == rec.channelId,
                  ),
            )
            .toList();
    if (files.isEmpty && plans.isEmpty) {
      final empty = TvEmptyState(
        icon: Icons.video_library_rounded,
        title: t.tvNoRecordings,
        subtitle: recorder?.enabled == true
            ? '${t.dvrEmptyHint}\n${mobileDvr ? t.dvrMobileGuide : t.dvrGuideHint}'
            : t.tvNoRecordingsBody,
      );
      // Depuis le direct en paysage, le bandeau des réglages peut laisser
      // moins de hauteur que le texte explicatif de la bibliothèque vide.
      return mobileDvr ? SingleChildScrollView(child: empty) : empty;
    }
    final firstPlayable =
        kNovaDvrLab ? files.indexWhere((rec) => rec.endedAt != null) : 0;
    final tokens = TvAppTokens.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.fromLTRB(8, 0, 8, 14),
          child: Text(
            t.tvMyRecordings,
            style: TextStyle(
              fontSize: TvDimens.displayS,
              fontWeight: FontWeight.w800,
              color: tokens.text,
            ),
          ),
        ),
        Expanded(
          child: ListView.separated(
            padding: const EdgeInsets.only(right: 6, bottom: 8),
            itemCount: plans.length + files.length,
            separatorBuilder: (_, __) => const SizedBox(height: 10),
            itemBuilder: (BuildContext context, int i) {
              if (i < plans.length) {
                final plan = plans[i];
                return _DvrPlanRow(
                  key: ValueKey<String>('dvr-plan-${plan.id}'),
                  plan: plan,
                  dvr: recorder!,
                  first: i == 0,
                );
              }
              final index = i - plans.length;
              return _RecordingRow(
                rec: files[index],
                autofocus: plans.isEmpty && index == firstPlayable,
              );
            },
          ),
        ),
      ],
    );
  }
}

bool _isRunning(DvrPlan plan) =>
    plan.status == DvrStatus.starting || plan.status == DvrStatus.recording;

String _planAction(BuildContext context, DvrPlan plan) => switch (plan.status) {
      DvrStatus.scheduled => context.l10n.dvrCancel,
      DvrStatus.starting || DvrStatus.recording => context.l10n.dvrStop,
      DvrStatus.failed || DvrStatus.missed => context.l10n.tvDelete,
    };

class _DvrPlanRow extends StatelessWidget {
  const _DvrPlanRow({
    super.key,
    required this.plan,
    required this.dvr,
    required this.first,
  });
  final DvrPlan plan;
  final NovaDvr dvr;
  final bool first;

  @override
  Widget build(BuildContext context) {
    final t = context.l10n;
    final tokens = TvAppTokens.of(context);
    final start = DateTime.fromMillisecondsSinceEpoch(plan.startMs);
    final end = DateTime.fromMillisecondsSinceEpoch(plan.endMs);
    final status = switch (plan.status) {
      DvrStatus.scheduled => t.dvrScheduled,
      DvrStatus.starting => t.dvrStarting,
      DvrStatus.recording => t.tvRecordingStarted,
      DvrStatus.failed => t.dvrFailed,
      DvrStatus.missed => t.dvrMissed,
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (first)
          Padding(
            padding: const EdgeInsets.fromLTRB(8, 0, 8, 8),
            child: Text(
              t.dvrScheduledTitle,
              style: tokens.ui(TvDimens.titleS, color: tokens.muted),
            ),
          ),
        TvFocusable(
          autofocus: first,
          scale: TvFocusScale.none,
          baseColor: tokens.card,
          onSelect: () => confirmDvrCancellation(context, dvr, plan),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Row(
              children: [
                Icon(
                  _isRunning(plan)
                      ? Icons.stop_circle_rounded
                      : Icons.event_rounded,
                  color: _isRunning(plan) ? tokens.live : tokens.accent,
                  size: TvDimens.headline,
                ),
                const SizedBox(width: 16),
                Expanded(
                  flex: 3,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        mobileDvr && plan.channelName == plan.title
                            ? plan.channelName
                            : '${plan.channelName} · ${plan.title}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: tokens.ui(
                          TvDimens.titleS,
                          weight: FontWeight.w700,
                        ),
                      ),
                      Text(
                        '${tvDateTime(context, start)} – ${tvTime(context, end)} · $status',
                        style: tokens.ui(TvDimens.label, color: tokens.muted),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 12),
                Flexible(
                  child: Text(
                    _planAction(context, plan),
                    style: tokens.ui(TvDimens.body, color: tokens.accentBright),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// Le guide et la liste confirment l'action avec Retour présélectionné.
/// Une programmation devenue active pendant le dialogue doit être relue.
Future<void> confirmDvrCancellation(
  BuildContext context,
  NovaDvr dvr,
  DvrPlan plan,
) async {
  final t = context.l10n;
  final action = _planAction(context, plan);
  final ok = await showDvrChoice(
    context,
    title: switch (plan.status) {
      DvrStatus.scheduled => t.dvrCancelConfirm,
      DvrStatus.starting || DvrStatus.recording => t.dvrStop,
      DvrStatus.failed || DvrStatus.missed => t.tvDeleteQuestion,
    },
    description: '${plan.channelName} · ${plan.title}',
    choices: {1: action},
    backFirst: true,
  );
  if (ok != 1 || !context.mounted) return;
  if (!dvr.plans.any(
    (p) =>
        p.id == plan.id &&
        (p.status == plan.status || _isRunning(p) && _isRunning(plan)),
  )) {
    return;
  }
  final removed = await dvr.cancel(plan.id);
  if (!removed && context.mounted) {
    await showDvrChoice(context, title: t.dvrUnavailable);
  }
}

/// Même navigation verticale que dans le guide, même sur une petite TV.
Future<int?> showDvrChoice(
  BuildContext context, {
  required String title,
  String? description,
  Map<int, String> choices = const {},
  bool backFirst = false,
}) =>
    showDialog<int>(
      context: context,
      builder: (ctx) {
        final tokens = TvAppTokens.of(ctx);
        return Dialog(
          backgroundColor: tokens.card,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(20),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    title,
                    style: tokens.ui(TvDimens.title, weight: FontWeight.w700),
                  ),
                  if (description != null) ...[
                    const SizedBox(height: 8),
                    Text(
                      description,
                      style: tokens.ui(TvDimens.body, color: tokens.muted),
                    ),
                  ],
                  const SizedBox(height: 12),
                  for (final choice in <int?, String>{
                    ...choices,
                    null: ctx.l10n.buttonBack,
                  }.entries)
                    TvFocusable(
                      key: ValueKey<String>('dvr-choice-${choice.key}'),
                      autofocus: backFirst || choices.isEmpty
                          ? choice.key == null
                          : choice.key == choices.keys.first,
                      scale: TvFocusScale.none,
                      onSelect: () => Navigator.pop(ctx, choice.key),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Text(
                          choice.value,
                          style: tokens.ui(
                            TvDimens.titleS,
                            color: tokens.accentBright,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );

class _RecordingRow extends StatelessWidget {
  const _RecordingRow({required this.rec, this.autofocus = false});
  final Recording rec;
  final bool autofocus;

  // LECTURE EN INTERNE (plus de lecteur externe qui crashait la box) : on
  // pousse le lecteur d'enregistrement dédié, qui rejoue le .ts via le MÊME
  // moteur natif (ExoPlayer/Media3) que le direct. Voir
  // tv_recording_player_screen.dart pour le « pourquoi » détaillé.
  void _play(BuildContext context) {
    Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => TvRecordingPlayerScreen(recording: rec),
      ),
    );
  }

  Future<void> _delete(BuildContext context) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        backgroundColor: TvAppTokens.of(context).card,
        title: Text(
          context.l10n.tvDeleteQuestion,
          style: TextStyle(color: TvAppTokens.of(context).text),
        ),
        content: Text(
          rec.deviceCopySaved
              ? context.l10n.tvDeleteRecordingAppCopy(rec.channelName)
              : context.l10n.tvDeleteRecordingConfirm(rec.channelName),
          style: TextStyle(color: TvAppTokens.of(context).muted),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(
              context.l10n.tvCancel,
              style: TextStyle(color: TvAppTokens.of(context).muted),
            ),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(
              context.l10n.tvDelete,
              style: TextStyle(color: TvAppTokens.of(context).live),
            ),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      final File f = File(rec.filePath);
      if (await f.exists()) await f.delete();
    } catch (_) {}
    try {
      await RecordingRepository.instance.delete(rec);
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    final String title =
        (rec.programTitle != null && rec.programTitle!.isNotEmpty)
            ? '${rec.channelName} · ${rec.programTitle}'
            : rec.channelName;
    if (kNovaDvrLab && rec.endedAt == null) {
      final tokens = TvAppTokens.of(context);
      return Padding(
        padding: const EdgeInsets.all(14),
        child: Text(
          '$title · ${context.l10n.tvRecordingStarted}',
          style: tokens.ui(TvDimens.titleS, color: tokens.live),
        ),
      );
    }
    if (mobileDvr) {
      return MobileRecordingCard(
        key: ValueKey(rec.id),
        recording: rec,
        onPlay: () => _play(context),
        onDelete: () => _delete(context),
        onExport: () => exportDvrToUsb(context, rec.filePath),
        onRetry: () => RecordingRepository.instance.retryDeviceCopy(rec),
        onCancelCopy: () => RecordingRepository.instance.cancelDeviceCopy(rec),
      );
    }
    return Row(
      children: <Widget>[
        Expanded(
          child: TvFocusable(
            autofocus: autofocus,
            scale: TvFocusScale.medium,
            baseColor: TvAppTokens.of(context).card,
            onSelect: () => _play(context),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Row(
                children: <Widget>[
                  Icon(
                    Icons.play_circle_fill_rounded,
                    color: TvAppTokens.of(context).accent,
                    size: 38,
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Text(
                          title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: TvDimens.title,
                            fontWeight: FontWeight.w700,
                            color: TvAppTokens.of(context).text,
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '${tvDateTime(context, DateTime.fromMillisecondsSinceEpoch(rec.startedAt))}  ·  ${tvDuration(context, rec.duration)}  ·  ${tvBytes(context, rec.fileSizeBytes)}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: TvDimens.label,
                            color: TvAppTokens.of(context).muted,
                          ),
                        ),
                        if (kNovaDvrLab && rec.deviceCopyPending)
                          const LinearProgressIndicator(),
                        if (rec.deviceCopyStatus != null)
                          Text(
                            rec.deviceCopyStatus == 'CANCELLED'
                                ? context.l10n.dvrMobileLocalOnly
                                : rec.deviceCopyFailed
                                ? (kNovaDvrLab
                                    ? context.l10n.dvrMobileGalleryFailed
                                    : context.l10n.recordingExportFailed(
                                        rec.deviceCopyStatus!))
                                : rec.deviceCopyPending
                                    ? context.l10n.recordingGallerySaving
                                    : context.l10n.recordingGallerySaved,
                            style: TextStyle(
                              fontSize: TvDimens.label,
                              color: TvAppTokens.of(context).muted,
                            ),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        const SizedBox(width: 12),
        if (kNovaDvrLab && rec.endedAt != null && !rec.deviceCopyPending) ...[
          TvFocusable(
            scale: TvFocusScale.small,
            baseColor: TvAppTokens.of(context).card,
            onSelect: () => exportDvrToUsb(context, rec.filePath),
            child: Padding(
                padding: const EdgeInsets.all(16),
                child: Icon(Icons.usb_rounded,
                    semanticLabel: context.l10n.dvrExportUsb,
                    color: TvAppTokens.of(context).accentBright)),
          ),
          const SizedBox(width: 12),
        ],
        if (kNovaDvrLab && rec.deviceCopyPending) ...[
          TvFocusable(
            key: ValueKey('dvr-tv-cancel-copy-${rec.id}'),
            scale: TvFocusScale.small,
            baseColor: TvAppTokens.of(context).card,
            onSelect: () => RecordingRepository.instance.cancelDeviceCopy(rec),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(context.l10n.dvrCancelCopy,
                  style: TvAppTokens.of(context).ui(TvDimens.label)),
            ),
          ),
          const SizedBox(width: 12),
        ],
        if (rec.deviceCopyFailed) ...[
          TvFocusable(
            scale: TvFocusScale.small,
            baseColor: TvAppTokens.of(context).card,
            onSelect: () => RecordingRepository.instance.retryDeviceCopy(rec),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Text(context.l10n.buttonRetry),
            ),
          ),
          const SizedBox(width: 12),
        ],
        TvFocusable(
          scale: TvFocusScale.small,
          enabled: !rec.deviceCopyPending,
          baseColor: TvAppTokens.of(context).card,
          onSelect: () => _delete(context),
          child: Padding(
            padding: EdgeInsets.all(16),
            child: Icon(
              Icons.delete_outline_rounded,
              color: TvAppTokens.of(context).muted,
              size: 28,
            ),
          ),
        ),
      ],
    );
  }
}
