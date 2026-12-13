import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/i18n/l10n_extension.dart';
import '../../subscription/data/novatube_atlas.dart';
import '../../subscription/data/remote_activation_watch.dart';
import '../core/tv_app_tokens.dart';
import 'tv_components.dart';

/// Gère le code temporaire à l’intérieur de la carte appareil existante.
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
    return TvNovatubeCode(
      key: const ValueKey<String>('novatube-pairing'),
      code: code,
      expires: code == null ? null : l10n.tvRemoteLeft(time),
      action: action,
      icon: _busy
          ? Icons.hourglass_top_rounded
          : code == null
              ? Icons.refresh_rounded
              : _copied
                  ? Icons.check_rounded
                  : Icons.copy_rounded,
      // Garder la sélection TV pendant le renouvellement. _select ignore
      // les pressions supplémentaires tant que la demande est en cours.
      onPressed: _select,
      help: hint,
    );
  }
}

/// Une seule présentation pour les deux modes d’association.
class TvNovatubeCode extends StatelessWidget {
  const TvNovatubeCode({
    required this.code,
    required this.help,
    required this.action,
    required this.onPressed,
    this.icon = Icons.copy_rounded,
    this.expires,
    super.key,
  });

  final String? code;
  final String help;
  final String? action;
  final VoidCallback? onPressed;
  final IconData icon;
  final String? expires;

  @override
  Widget build(BuildContext context) {
    final t = TvAppTokens.of(context);
    final title = TvSectionLabel(context.l10n.novatubeDeviceCodeLabel);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        if (expires == null)
          title
        else
          Wrap(
            alignment: WrapAlignment.center,
            spacing: 12,
            children: [title, TvSectionLabel(expires!)],
          ),
        const SizedBox(height: 10),
        Wrap(
          alignment: WrapAlignment.center,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 12,
          children: <Widget>[
            FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(
                code ?? '…',
                key: expires == null
                    ? null
                    : const ValueKey<String>('novatube-pairing-digits'),
                semanticsLabel: expires == null ? null : code?.split('').join(' '),
                textDirection: TextDirection.ltr,
                style: t.mono(34, color: t.accentBright, spacing: 2),
              ),
            ),
            if (action != null)
              OutlinedButton.icon(
                key: const ValueKey<String>('novatube-welcome-copy-code'),
                onPressed: onPressed,
                style: OutlinedButton.styleFrom(
                  foregroundColor: t.accentBright,
                  minimumSize: const Size(48, 48),
                ),
                icon: Icon(icon),
                label: Text(action!),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Text(
          help,
          textAlign: TextAlign.center,
          style: t.ui(15, color: t.mutedDim),
        ),
      ],
    );
  }
}
