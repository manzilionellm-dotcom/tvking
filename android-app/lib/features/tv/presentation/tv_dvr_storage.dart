import 'package:flutter/material.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../recordings/data/nova_dvr_storage.dart';
import 'tv_localized_format.dart';
import 'tv_dvr_mobile.dart';
import 'tv_recordings_screen.dart';

/// Android ne propose pas toutes les clés au stockage privé. Pour les
/// autres supports, l'utilisateur peut copier une vidéo terminée via SAF.
Future<void> showDvrStorage(
  BuildContext context, {
  NovaDvrStorage? storage,
}) async {
  final api = storage ?? NovaDvrStorage.instance;
  final l = context.l10n;
  try {
    final volumes = await api.disks();
    final disks = [
      ...volumes.where((v) => v.selected),
      ...volumes.where((v) => !v.selected),
    ];
    if (!context.mounted) return;
    if (disks.isEmpty) {
      await showDvrChoice(context, title: l.dvrMissingDisk);
      return;
    }
    final internalLabel = mobileDvr ? l.dvrMobileStorage : l.dvrInternal;
    final labels = <int, String>{};
    for (final (i, disk) in disks.indexed) {
      final name = disk.internal ? internalLabel : disk.label;
      final size = tvBytes(context, disk.freeBytes);
      labels[i] = '${disk.selected ? "✓ " : ""}$name · ${l.dvrFreeSpace} $size';
    }
    final chosen = await showDvrChoice(
      context,
      title: '${l.dvrLabel} · ${l.settingsStorage}',
      description: !disks.any((d) => d.selected) ? l.dvrMissingDisk : null,
      choices: labels,
      backFirst: !disks.any((d) => d.selected),
    );
    if (chosen == null || !context.mounted) return;
    final disk = disks[chosen];
    if (!disk.ready) {
      await showDvrChoice(context, title: l.dvrLowSpace);
      return;
    }
    await api.select(disk.id);
    if (!context.mounted) return;
    final label = disk.internal ? internalLabel : disk.label;
    await showDvrChoice(context, title: '✓ $label');
  } catch (e) {
    if (context.mounted) {
      await showDvrChoice(
        context,
        title: NovaDvrStorage.issue(e) == DvrDiskIssue.lowSpace
            ? l.dvrLowSpace
            : l.dvrMissingDisk,
      );
    }
  }
}

Future<void> exportDvrToUsb(
  BuildContext context,
  String filePath, {
  NovaDvrStorage? storage,
}) async {
  final l = context.l10n;
  try {
    final copied = await (storage ?? NovaDvrStorage.instance).export(filePath);
    if (copied == null || !context.mounted) return;
    await showDvrChoice(
      context,
      title: copied ? l.dvrExportDone : l.dvrExportError,
    );
  } catch (e) {
    if (context.mounted) {
      await showDvrChoice(
        context,
        title: NovaDvrStorage.issue(e) == DvrDiskIssue.lowSpace
            ? l.dvrLowSpace
            : l.dvrExportError,
      );
    }
  }
}
