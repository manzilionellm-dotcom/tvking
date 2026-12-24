import 'dart:async';

import 'package:flutter/material.dart';

/// Cette boîte de réception écoute exclusivement la réponse privée dont
/// l'identité a été vérifiée par le client de l'application. Aucun texte ne
/// transite par les annonces publiques, les journaux ou les préférences.
class AtlasSupport with WidgetsBindingObserver {
  AtlasSupport();

  static final AtlasSupport instance = AtlasSupport();

  GlobalKey<NavigatorState>? _navigator;
  OverlayEntry? _entry;
  Timer? _timer;
  String? _ack;
  final Set<String> _displayed = <String>{};

  static final _id = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
    caseSensitive: false,
  );
  static final _control = RegExp(
    r'[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]',
  );

  void bind(GlobalKey<NavigatorState> navigator) {
    if (_navigator == navigator) return;
    dispose();
    _navigator = navigator;
    WidgetsBinding.instance.addObserver(this);
  }

  bool get capable => _navigator != null;

  Map<String, Object?> get requestFields => <String, Object?>{
        if (capable) 'support_capable': true,
        if (capable && _ack != null) 'support_ack': _ack,
      };

  bool get _foreground =>
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;

  /// Un seul avis à la fois. Si l'écran est indisponible, Atlas pourra
  /// présenter de nouveau l'avis tant que son délai n'est pas écoulé.
  void receive(Map<String, dynamic> body, {String? sentAck}) {
    if (!capable) return;
    if (sentAck != null && sentAck == _ack) _ack = null;
    final message = body['support_message'];
    if (message is! Map<String, dynamic> || !_foreground || _entry != null) {
      return;
    }
    final id = message['id'];
    final text = message['text'];
    final expires = message['expires_at'];
    final server = body['server_now'];
    final now = server is int && server > 0
        ? server
        : DateTime.now().millisecondsSinceEpoch;
    if (id is! String || id.length != 36 || !_id.hasMatch(id) ||
        text is! String || text.length > 240 || text.trim().isEmpty ||
        _control.hasMatch(text) || expires is! int || expires <= now) {
      return;
    }
    if (_displayed.contains(id)) {
      _ack ??= id;
      return;
    }
    final overlay = _navigator?.currentState?.overlay;
    if (overlay == null || !overlay.mounted) return;
    final visibleMs = (expires - now).clamp(1, 20000).toInt();
    late final OverlayEntry entry;
    entry = OverlayEntry(builder: (context) {
      // L'accusé signifie « rendu à l'écran ». La lecture par la personne
      // reste inconnue. Une réponse HTTP seule ne suffit pas.
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_entry != entry || !entry.mounted || !_foreground) return;
        if (_displayed.add(id)) {
          if (_displayed.length > 16) _displayed.remove(_displayed.first);
          _ack = id;
        }
      });
      return _SupportNotice(text: text.trim());
    });
    try {
      overlay.insert(entry);
      _entry = entry;
      _timer = Timer(Duration(milliseconds: visibleMs), _remove);
    } catch (_) {
      // Un changement de route ne doit jamais interrompre le lecteur.
      if (_entry == entry) _remove();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) _remove();
  }

  void _remove() {
    _timer?.cancel();
    _timer = null;
    final entry = _entry;
    _entry = null;
    if (entry == null) return;
    entry.remove();
    entry.dispose();
  }

  void dispose() {
    if (_navigator != null) WidgetsBinding.instance.removeObserver(this);
    _navigator = null;
    _remove();
    _ack = null;
    _displayed.clear();
  }
}

class _SupportNotice extends StatelessWidget {
  const _SupportNotice({required this.text});
  final String text;

  @override
  Widget build(BuildContext context) {
    final compact = MediaQuery.sizeOf(context).width < 700;
    final colors = Theme.of(context).colorScheme;
    return Positioned.fill(
      child: IgnorePointer(
        child: SafeArea(
          minimum: EdgeInsets.all(compact ? 12 : 28),
          child: Align(
            alignment: Alignment.topCenter,
            child: Semantics(
              liveRegion: true,
              child: Material(
                color: colors.inverseSurface,
                elevation: 8,
                borderRadius: BorderRadius.circular(14),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 760),
                  child: Padding(
                    padding: EdgeInsets.all(compact ? 12 : 18),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Icon(Icons.support_agent_rounded,
                            color: colors.inversePrimary,
                            size: compact ? 22 : 30),
                        const SizedBox(width: 12),
                        Flexible(
                          child: Text(
                            text,
                            style: TextStyle(
                              fontSize: compact ? 15 : 21,
                              height: 1.3,
                              color: colors.onInverseSurface,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
