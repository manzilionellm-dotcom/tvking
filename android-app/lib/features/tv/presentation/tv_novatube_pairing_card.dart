import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../subscription/data/novatube_atlas.dart';
import '../../subscription/data/remote_activation_watch.dart';
import '../core/tv_app_tokens.dart';
import '../core/tv_focusable.dart';
import '../core/tv_tokens.dart';

/// Carte unique pour le tactile et la télécommande. Le premier affichage
/// demande le code. Toute la carte permet ensuite de copier les six chiffres.
class TvNovatubePairingCard extends StatefulWidget {
  const TvNovatubePairingCard({required this.onLegacy, super.key});

  final VoidCallback onLegacy;

  @override
  State<TvNovatubePairingCard> createState() => _TvNovatubePairingCardState();
}

class _TvNovatubePairingCardState extends State<TvNovatubePairingCard> {
  Timer? _timer;
  Timer? _feedback;
  late final AppLifecycleListener _lifecycle;
  NovatubePairing? _pending;
  DateTime? _deadline;
  int _remaining = 0;
  bool _busy = false;
  bool _expired = false;
  bool _copied = false;

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(onResume: _tick);
    unawaited(_request());
  }

  @override
  void dispose() {
    _timer?.cancel();
    _feedback?.cancel();
    _lifecycle.dispose();
    super.dispose();
  }

  Future<void> _request() async {
    if (_busy || _pending?.code != null) return;
    setState(() {
      _busy = true;
      _expired = false;
      _pending = null;
    });
    final result = await NovatubeAtlas.instance.issuePairingCode();
    if (!mounted) return;
    // Un ancien serveur continue d'accepter l'association par identifiant.
    // Un conflit d'installation conserve le parcours d'assistance existant.
    if (result.status == NovatubePairingStatus.unsupported ||
        result.status == NovatubePairingStatus.conflict) {
      widget.onLegacy();
      RemoteActivationWatch.instance.nudge();
      return;
    }
    setState(() {
      _busy = false;
      _pending = result;
      _remaining = result.seconds;
    });
    if (result.code == null) return;
    _deadline = DateTime.now().add(Duration(seconds: result.seconds));
    _timer = Timer.periodic(const Duration(seconds: 1), (_) => _tick());
  }

  void _tick() {
    final deadline = _deadline;
    if (!mounted || deadline == null) return;
    // L'heure absolue couvre la veille. Le compteur indépendant évite de
    // prolonger un code si l'utilisateur recule l'horloge de l'appareil.
    final seconds = math.min(
      (deadline.difference(DateTime.now()).inMilliseconds / 1000).ceil(),
      _pending!.seconds - (_timer?.tick ?? 0),
    );
    if (seconds <= 0) {
      _timer?.cancel();
      _feedback?.cancel();
      _deadline = null;
      setState(() {
        _pending = null;
        _remaining = 0;
        _expired = true;
        _copied = false;
      });
      return;
    }
    if (_remaining == seconds) return;
    setState(() => _remaining = seconds);
    // Le canal instantané reste prioritaire. Sur un serveur sans canal
    // /wait, réveiller la veille unique qui sérialise déjà ses lectures.
    if (seconds % 3 == 0 &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed &&
        ModalRoute.of(context)?.isCurrent != false) {
      RemoteActivationWatch.instance.nudge();
    }
  }

  Future<void> _select() async {
    if (_busy) return;
    final code = _pending?.code;
    if (code == null) return _request();
    if (!_deadline!.isAfter(DateTime.now())) {
      _tick();
      return;
    }
    try {
      await Clipboard.setData(ClipboardData(text: code));
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          SnackBar(content: Text(context.l10n.novatubeCopyCodeFailed)),
        );
      }
      return;
    }
    if (!mounted || code != _pending?.code) return;
    _feedback?.cancel();
    setState(() => _copied = true);
    _feedback = Timer(const Duration(seconds: 2), () {
      if (mounted) setState(() => _copied = false);
    });
  }

  // Formulation propre au code éphémère. Le texte de la MAC historique
  // annonce une validité permanente et ne doit pas servir pour ce parcours.
  String _help(BuildContext context) =>
      switch (Localizations.localeOf(context).languageCode) {
        'fr' => 'Communiquez ce code à votre fournisseur. Votre liste s’ouvrira automatiquement.',
        'ar' => 'أرسل هذا الرمز إلى مزود الخدمة. ستفتح قائمتك تلقائيًا.',
        'da' => 'Giv din udbyder koden. Din liste åbnes automatisk.',
        'de' => 'Gib den Code an deinen Anbieter weiter. Deine Liste öffnet sich automatisch.',
        'es' => 'Comparte el código con tu proveedor. Tu lista se abrirá automáticamente.',
        'hi' => 'अपने प्रदाता को यह कोड दें। आपकी सूची अपने आप खुल जाएगी।',
        'it' => 'Comunica il codice al tuo fornitore. La lista si aprirà automaticamente.',
        'nb' => 'Gi koden til leverandøren din. Listen åpnes automatisk.',
        'nl' => 'Geef de code aan je aanbieder. Je lijst opent automatisch.',
        'pt' => 'Envie o código ao seu fornecedor. A lista abrirá automaticamente.',
        'ru' => 'Сообщите код своему поставщику. Список откроется автоматически.',
        'so' => 'Koodhkan sii adeeg bixiyahaaga. Liiskaagu si toos ah ayuu u furmi doonaa.',
        'sv' => 'Ge koden till din leverantör. Din lista öppnas automatiskt.',
        'sw' => 'Mpe mtoa huduma wako msimbo huu. Orodha yako itafunguka kiotomatiki.',
        'tr' => 'Kodu sağlayıcınıza iletin. Listeniz otomatik olarak açılacak.',
        'zh' => '将此代码告知服务提供商。播放列表将自动打开。',
        _ => 'Give this code to your provider. Your playlist will open automatically.',
      };

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final l10n = context.l10n;
    final code = _pending?.code;
    final time = '${(_remaining ~/ 60).toString().padLeft(2, '0')}:'
        '${(_remaining % 60).toString().padLeft(2, '0')}';
    final action = _busy
        ? l10n.tvRemoteStarting
        : _expired
            ? l10n.tvRemoteNewCode
            : code == null
                ? l10n.buttonRetry
                : _copied
                    ? l10n.tvCopied
                    : l10n.novatubeCopyCode;
    final hint = _busy
        ? l10n.tvChecking
        : _expired
            ? l10n.tvRemoteExpired
            : code != null
                ? _help(context)
                : _pending?.status == NovatubePairingStatus.rateLimited
                    ? l10n.novatubeCodeRateLimited
                    : l10n.novatubeCodeUnavailable;
    final radius = BorderRadius.circular(TvTokens.rCard);
    return Semantics(
      button: true,
      enabled: !_busy,
      child: TvFocusBuilder(
        key: const ValueKey<String>('novatube-pairing'),
        autofocus: true,
        scale: TvFocusScale.small,
        onSelect: _busy ? null : _select,
        borderRadius: radius,
        builder: (_, focused) => AnimatedContainer(
          duration: const Duration(milliseconds: 140),
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
          decoration: BoxDecoration(
            color: focused ? t.sel : t.card,
            borderRadius: radius,
            border: Border.all(
              color: focused ? t.accentBright : t.line,
              width: 2,
            ),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Wrap(
                alignment: WrapAlignment.center,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 16,
                children: [
                  Text(l10n.tvActivationCodeLabel,
                      textAlign: TextAlign.center,
                      style: t.ui(17, weight: FontWeight.w700)),
                  if (code != null)
                    Text(l10n.tvRemoteLeft(time),
                        style: t.ui(15, color: t.muted)),
                ],
              ),
              const SizedBox(height: 10),
              Wrap(
                alignment: WrapAlignment.center,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 24,
                runSpacing: 8,
                children: [
                  if (code != null)
                    FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        code,
                        key: const ValueKey<String>('novatube-pairing-digits'),
                        textDirection: TextDirection.ltr,
                        semanticsLabel: code.split('').join(' '),
                        style: t.mono(46, color: t.text, spacing: 5),
                      ),
                    ),
                  Container(
                    constraints: const BoxConstraints(minHeight: 48),
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    decoration: BoxDecoration(
                      color: t.accentBright,
                      borderRadius: BorderRadius.circular(TvTokens.rButton),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          _busy
                              ? Icons.hourglass_top_rounded
                              : code == null
                                  ? Icons.refresh_rounded
                                  : _copied
                                      ? Icons.check_rounded
                                      : Icons.copy_rounded,
                          color: t.onAccent,
                          size: 21,
                        ),
                        const SizedBox(width: 8),
                        Flexible(
                          child: Text(action, textAlign: TextAlign.center,
                              style: t.ui(16, color: t.onAccent,
                                  weight: FontWeight.w700)),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Text(hint, textAlign: TextAlign.center,
                  style: t.ui(15, color: t.muted)),
              if (code != null) ...[
                const SizedBox(height: 12),
                LinearProgressIndicator(
                  value: _remaining / _pending!.seconds,
                  backgroundColor: t.line,
                  color: t.accentBright,
                  minHeight: 3,
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
