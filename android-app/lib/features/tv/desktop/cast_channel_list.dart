import 'package:flutter/material.dart';
import '../../../core/i18n/l10n_extension.dart';
import '../../cast/data/cast_manager.dart';
import '../../channels/domain/channel.dart';
import '../core/tv_tokens.dart';

/// Télécommande du direct. Un défilement ou un filtre ne sélectionne rien.
/// On ne crée que les lignes visibles, sans aperçu vidéo ni logo réseau.
class CastChannelList extends StatefulWidget {
  const CastChannelList(
      {super.key,
      required this.channels,
      required this.current,
      required this.status,
      required this.scale,
      required this.sending,
      required this.enabled,
      required this.onSelect,
      required this.onClose,
      required this.onHome});
  final List<Channel> channels;
  final Channel? current, sending;
  final String status;
  final double scale;
  final bool enabled;
  final ValueChanged<Channel> onSelect;
  final VoidCallback onClose, onHome;
  @override
  State<CastChannelList> createState() => _CastChannelListState();
}

class _CastChannelListState extends State<CastChannelList> {
  final _groups = <String, List<Channel>>{};
  final _all = <Channel>[];
  String? _group;

  @override
  void initState() {
    super.initState();
    _index(widget.current?.category);
  }

  @override
  void didUpdateWidget(CastChannelList oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.channels != oldWidget.channels) _index(_group);
  }

  void _index(String? initial) {
    _groups.clear();
    _all.clear();
    for (final channel in widget.channels) {
      if (!channel.isLive) continue;
      _all.add(channel);
      if (channel.category.trim().isNotEmpty) {
        (_groups[channel.category] ??= []).add(channel);
      }
    }
    _group = _groups.containsKey(initial) ? initial : null;
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.scale;
    final t = context.l10n;
    final rows = _groups[_group] ?? _all;
    final groups = <String?>[null, ..._groups.keys];
    Widget action(IconData icon, String label, VoidCallback tap) => IconButton(
        constraints: BoxConstraints.tightFor(width: 50 * s, height: 50 * s),
        tooltip: label,
        icon: Icon(icon, size: 25 * s, color: TvTokens.text),
        onPressed: tap);
    return Material(
        color: TvTokens.bg,
        child: Column(children: [
          Row(children: [
            action(
                Icons.arrow_back_rounded,
                MaterialLocalizations.of(context).backButtonTooltip,
                widget.onClose),
            Icon(Icons.cast_connected,
                size: 20 * s, color: TvTokens.accentBright),
            SizedBox(width: 10 * s),
            Expanded(
                child: Semantics(
                    liveRegion: true,
                    child: Text(widget.status,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TvTokens.ui(15 * s,
                            color: TvTokens.accentBright)))),
            action(Icons.home_rounded, t.navHome, widget.onHome),
          ]),
          if (groups.length > 2 ||
              _groups.length == 1 && _all.length != _groups.values.first.length)
            SizedBox(
                height: 48 * s,
                child: ListView.builder(
                    scrollDirection: Axis.horizontal,
                    itemCount: groups.length,
                    itemBuilder: (context, i) {
                      final name = groups[i];
                      final selected = name == _group;
                      return Padding(
                          padding: EdgeInsets.symmetric(
                              horizontal: 5 * s, vertical: 3 * s),
                          child: Semantics(
                              selected: selected,
                              child: TextButton(
                                  style: TextButton.styleFrom(
                                      backgroundColor: selected
                                          ? TvTokens.accentBright
                                          : TvTokens.surface3,
                                      padding: EdgeInsets.symmetric(
                                          horizontal: 16 * s)),
                                  onPressed: () =>
                                      setState(() => _group = name),
                                  child: Text(name ?? t.filterAll,
                                      style: TvTokens.ui(14 * s,
                                          color: selected
                                              ? TvTokens.bg
                                              : TvTokens.text)))));
                    })),
          Expanded(
              child: rows.isEmpty
                  ? Center(
                      child: Text(t.guideNoChannel, style: TvTokens.ui(16 * s)))
                  : ListView.builder(
                      key: ValueKey(_group),
                      itemExtent: 56 * s,
                      itemCount: rows.length,
                      itemBuilder: (context, i) {
                        final channel = rows[i];
                        final selected = widget.current != null &&
                            CastManager.sameCastSource(
                                channel, widget.current!);
                        final pending = identical(widget.sending, channel);
                        final color =
                            selected ? TvTokens.accentBright : TvTokens.text;
                        return Semantics(
                            selected: selected,
                            button: true,
                            child: Material(
                                color: selected ? TvTokens.sel : TvTokens.bg,
                                child: InkWell(
                                    onTap: widget.enabled
                                        ? () => widget.onSelect(channel)
                                        : null,
                                    child: Row(children: [
                                      SizedBox(
                                          width: 58 * s,
                                          child: Text('${i + 1}',
                                              textAlign: TextAlign.center,
                                              style: TvTokens.ui(14 * s,
                                                  color: TvTokens.muted))),
                                      Expanded(
                                          child: Text(channel.name,
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              style: TvTokens.ui(16 * s,
                                                  color: color,
                                                  weight: FontWeight.w600))),
                                      if (pending)
                                        SizedBox.square(
                                            dimension: 21 * s,
                                            child: CircularProgressIndicator(
                                                color: TvTokens.accentBright,
                                                strokeWidth: 2 * s))
                                      else
                                        Icon(
                                            selected
                                                ? Icons.equalizer_rounded
                                                : Icons.play_arrow_rounded,
                                            size: 24 * s,
                                            color: selected
                                                ? color
                                                : TvTokens.muted),
                                      SizedBox(width: 18 * s),
                                    ]))));
                      })),
        ]));
  }
}
