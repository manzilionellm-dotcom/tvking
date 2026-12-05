import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../tv/core/tv_app_tokens.dart';
import '../../tv/core/tv_dimens.dart';
import '../../tv/core/tv_field_keys.dart';
import '../../tv/core/tv_focusable.dart';
import '../../tv/core/tv_tokens.dart';
import '../data/playback_network_settings.dart';

/// Textes bornés à cette nouvelle option. Les catalogues et les libellés
/// des autres fonctions ne changent pas. L'anglais sert de repli.
String playbackNetworkText(BuildContext context, String key) {
  final french = Localizations.localeOf(context).languageCode == 'fr';
  return (french ? _fr : _en)[key] ?? _en[key] ?? key;
}

const _fr = <String, String>{
  'title': 'Connexion de lecture',
  'off': 'Relais désactivé · connexion habituelle',
  'on': 'Relais configuré · lecture et enregistrement',
  'unreadable': 'Configuration indisponible · ouvrir pour la corriger',
  'intro':
      'Utilisez votre propre relais HTTP pour la lecture. Un serveur accessible est nécessaire.',
  'enabled': 'Utiliser le relais',
  'host': 'Adresse du serveur',
  'hostHelp': 'Nom de domaine ou adresse IP, sans http:// ni numéro de port.',
  'port': 'Port',
  'auth': 'Le relais demande des identifiants',
  'username': 'Nom d’utilisateur',
  'password': 'Mot de passe',
  'keptPassword':
      'Un mot de passe est enregistré. Laissez ce champ vide pour le conserver.',
  'sources': 'Hôtes des sources concernées (facultatif)',
  'sourcesHelp':
      'Hôtes exacts séparés par une virgule. Vide : toutes les sources distantes.',
  'save': 'Enregistrer',
  'disable': 'Désactiver le relais',
  'reset': 'Effacer la configuration',
  'saved':
      'Enregistré. Le réglage prendra effet à la prochaine ouverture du flux.',
  'disabled':
      'Relais désactivé. La prochaine lecture utilisera la connexion habituelle.',
  'resetDone': 'Configuration effacée. Le relais est désactivé.',
  'saving': 'Enregistrement…',
  'loadError':
      'La configuration enregistrée ne peut pas être lue. Enregistrez un nouveau réglage ou effacez la configuration pour reprendre la lecture.',
  'saveError':
      'Le réglage n’a pas pu être enregistré. La configuration précédente est conservée.',
  'invalidHost': 'Entrez un nom de domaine ou une adresse IP valide.',
  'invalidPort': 'Le port doit être compris entre 1 et 65535.',
  'invalidCredentials': 'Vérifiez le nom d’utilisateur et le mot de passe.',
  'invalidSources': 'Entrez uniquement des hôtes exacts, sans URL ni joker.',
  'note':
      'Un message inclus dans la vidéo reste visible. Le Cast peut utiliser sa propre connexion.',
  'authNote':
      'Les identifiants sont protégés sur cet appareil. Un proxy HTTP ne chiffre pas la liaison jusqu’au relais.',
};

const _en = <String, String>{
  'title': 'Playback connection',
  'off': 'Relay off · usual connection',
  'on': 'Relay configured · playback and recording',
  'unreadable': 'Configuration unavailable · open to fix',
  'intro':
      'Use your own HTTP relay for playback. A reachable server is required.',
  'enabled': 'Use the relay',
  'host': 'Server address',
  'hostHelp': 'Domain name or IP address, without http:// or a port number.',
  'port': 'Port',
  'auth': 'The relay requires credentials',
  'username': 'Username',
  'password': 'Password',
  'keptPassword': 'A password is saved. Leave this field empty to keep it.',
  'sources': 'Source hosts to use with the relay (optional)',
  'sourcesHelp': 'Exact hosts, separated by commas. Empty: all remote sources.',
  'save': 'Save',
  'disable': 'Disable relay',
  'reset': 'Clear configuration',
  'saved': 'Saved. This setting applies the next time a stream is opened.',
  'disabled': 'Relay disabled. The next playback uses the usual connection.',
  'resetDone': 'Configuration cleared. The relay is off.',
  'saving': 'Saving…',
  'loadError':
      'The saved configuration cannot be read. Save new settings or clear the configuration to resume playback.',
  'saveError':
      'The setting could not be saved. The previous configuration is kept.',
  'invalidHost': 'Enter a valid domain name or IP address.',
  'invalidPort': 'The port must be between 1 and 65535.',
  'invalidCredentials': 'Check the username and password.',
  'invalidSources': 'Enter exact hosts only, without URLs or wildcards.',
  'note':
      'A message included in the video remains visible. Cast may use its own connection.',
  'authNote':
      'Credentials are protected on this device. An HTTP proxy does not encrypt the connection to the relay.',
};

class PlaybackNetworkScreen extends StatefulWidget {
  const PlaybackNetworkScreen({super.key});

  @override
  State<PlaybackNetworkScreen> createState() => _PlaybackNetworkScreenState();
}

class _PlaybackNetworkScreenState extends State<PlaybackNetworkScreen> {
  final _form = GlobalKey<FormState>();
  final _host = TextEditingController();
  final _port = TextEditingController(text: '8080');
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _sources = TextEditingController();
  final _settings = PlaybackNetworkSettings.instance;
  bool _ready = false;
  bool _busy = false;
  bool _enabled = false;
  bool _authenticate = false;
  String _savedPassword = '';
  String? _message;

  String _text(String key) => playbackNetworkText(context, key);

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    await _settings.load();
    if (!mounted) return;
    _fill(_settings.config);
    setState(() => _ready = true);
  }

  void _fill(PlaybackNetworkConfig config) {
    _enabled = config.enabled;
    _host.text = config.host;
    _port.text = '${config.port}';
    _username.text = config.username;
    _authenticate = config.username.isNotEmpty;
    _savedPassword = config.password;
    // Le secret n'est jamais recopié dans le contrôle éditable ou le presse-
    // papiers. Un champ laissé vide conserve celui du stockage protégé.
    _password.clear();
    _sources.text = config.sourceHosts.join(', ');
  }

  @override
  void dispose() {
    _host.dispose();
    _port.dispose();
    _username.dispose();
    _password.dispose();
    _sources.dispose();
    _savedPassword = '';
    super.dispose();
  }

  Future<void> _save() async {
    if (_busy || !(_form.currentState?.validate() ?? false)) return;
    PlaybackNetworkConfig next;
    try {
      next = PlaybackNetworkConfig(
        enabled: _enabled,
        host: _host.text,
        port: int.parse(_port.text),
        username: _authenticate ? _username.text : '',
        password: _authenticate
            ? (_password.text.isEmpty ? _savedPassword : _password.text)
            : '',
        sourceHosts: PlaybackNetworkConfig.parseSourceHosts(_sources.text),
      );
    } on FormatException catch (error) {
      final key = switch (error.message) {
        'network_port' => 'invalidPort',
        'network_credentials' => 'invalidCredentials',
        'network_sources' => 'invalidSources',
        _ => 'invalidHost',
      };
      setState(() => _message = key);
      return;
    }
    await _write(() => _settings.save(next), 'saved');
  }

  Future<void> _write(Future<void> Function() operation, String success) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      await operation();
      if (!mounted) return;
      _fill(_settings.config);
      setState(() => _message = success);
    } catch (_) {
      if (mounted) setState(() => _message = 'saveError');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String? _hostError(String? value) {
    if (!_enabled && (value ?? '').trim().isEmpty) return null;
    try {
      PlaybackNetworkConfig.normalizeHost(value ?? '');
      return null;
    } on FormatException {
      return _text('invalidHost');
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = TvAppTokens.of(context);
    return Scaffold(
      backgroundColor: palette.bg,
      appBar: AppBar(
        backgroundColor: palette.bg,
        foregroundColor: palette.text,
        title: Text(
          _text('title'),
          style: TvTokens.ui(TvDimens.title, color: palette.text),
        ),
      ),
      body: !_ready
          ? const Center(child: CircularProgressIndicator())
          : SafeArea(
              child: FocusTraversalGroup(
                policy: WidgetOrderTraversalPolicy(),
                child: Form(
                  key: _form,
                  child: ListView(
                    padding: const EdgeInsets.symmetric(
                      horizontal: TvDimens.gutter,
                      vertical: TvDimens.safeV,
                    ),
                    children: <Widget>[
                      _paragraph('intro'),
                      if (_settings.loadError)
                        _paragraph('loadError', error: true),
                      _toggle(
                        'enabled',
                        _enabled,
                        () => setState(() => _enabled = !_enabled),
                        autofocus: true,
                      ),
                      _field(
                        keyName: 'host',
                        controller: _host,
                        helper: 'hostHelp',
                        validator: _hostError,
                      ),
                      _field(
                        keyName: 'port',
                        controller: _port,
                        keyboardType: TextInputType.number,
                        formatters: <TextInputFormatter>[
                          FilteringTextInputFormatter.digitsOnly,
                        ],
                        validator: (value) {
                          final port = int.tryParse(value ?? '');
                          return port == null || port < 1 || port > 65535
                              ? _text('invalidPort')
                              : null;
                        },
                      ),
                      _toggle(
                        'auth',
                        _authenticate,
                        () => setState(() => _authenticate = !_authenticate),
                      ),
                      if (_authenticate) ...<Widget>[
                        _field(
                          keyName: 'username',
                          controller: _username,
                          validator: (value) => value == null || value.isEmpty
                              ? _text('invalidCredentials')
                              : null,
                        ),
                        _field(
                          keyName: 'password',
                          controller: _password,
                          obscure: true,
                          helper:
                              _savedPassword.isEmpty ? null : 'keptPassword',
                        ),
                        _paragraph('authNote'),
                      ],
                      _field(
                        keyName: 'sources',
                        controller: _sources,
                        helper: 'sourcesHelp',
                        validator: (value) {
                          try {
                            final hosts =
                                PlaybackNetworkConfig.parseSourceHosts(
                              value ?? '',
                            );
                            if (hosts.length > 128) {
                              return _text('invalidSources');
                            }
                            return null;
                          } on FormatException {
                            return _text('invalidSources');
                          }
                        },
                      ),
                      _paragraph('note'),
                      if (_message != null)
                        _paragraph(
                          _message!,
                          error: _message == 'saveError' ||
                              _message!.startsWith('invalid'),
                        ),
                      if (_busy) _paragraph('saving'),
                      _action('save', _save),
                      if (_settings.config.enabled || _settings.loadError)
                        _action(
                          'disable',
                          () => _write(
                            () => _settings.save(
                              _settings.config.copyWith(enabled: false),
                            ),
                            'disabled',
                          ),
                        ),
                      _action(
                        'reset',
                        () => _write(_settings.reset, 'resetDone'),
                      ),
                    ],
                  ),
                ),
              ),
            ),
    );
  }

  Widget _paragraph(String key, {bool error = false}) {
    final palette = TvAppTokens.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: TvDimens.gutter),
      child: Text(
        _text(key),
        style: TvTokens.body(
          TvDimens.label,
          color: error ? palette.live : palette.muted,
        ),
      ),
    );
  }

  Widget _toggle(
    String label,
    bool value,
    VoidCallback onSelect, {
    bool autofocus = false,
  }) {
    final palette = TvAppTokens.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: TvDimens.gutter),
      child: Semantics(
        toggled: value,
        child: TvFocusable(
          enabled: !_busy,
          autofocus: autofocus,
          onSelect: onSelect,
          scale: TvFocusScale.none,
          baseColor: palette.card,
          child: Padding(
            padding: const EdgeInsets.all(TvDimens.gutter),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Text(
                    _text(label),
                    style: TvTokens.ui(TvDimens.body, color: palette.text),
                  ),
                ),
                Icon(
                  value ? Icons.toggle_on : Icons.toggle_off,
                  color: value ? palette.accentBright : palette.muted,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _field({
    required String keyName,
    required TextEditingController controller,
    String? helper,
    bool obscure = false,
    TextInputType keyboardType = TextInputType.text,
    List<TextInputFormatter>? formatters,
    String? Function(String?)? validator,
  }) {
    final palette = TvAppTokens.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: TvDimens.gutter),
      child: TvFieldKeys(
        child: TextFormField(
          key: ValueKey<String>('playback-network-$keyName'),
          controller: controller,
          enabled: !_busy,
          obscureText: obscure,
          autocorrect: false,
          enableSuggestions: false,
          autofillHints: null,
          keyboardType: keyboardType,
          inputFormatters: formatters,
          textInputAction: TextInputAction.next,
          validator: validator,
          style: TvTokens.ui(TvDimens.body, color: palette.text),
          cursorColor: palette.accentBright,
          decoration: InputDecoration(
            labelText: _text(keyName),
            helperText: helper == null ? null : _text(helper),
            helperMaxLines: 4,
            errorMaxLines: 3,
            labelStyle: TvTokens.ui(TvDimens.label, color: palette.muted),
            helperStyle: TvTokens.body(TvDimens.caption, color: palette.muted),
            filled: true,
            fillColor: palette.card,
            enabledBorder: OutlineInputBorder(
              borderSide: BorderSide(color: palette.line),
              borderRadius: BorderRadius.circular(TvTokens.rSmall),
            ),
            focusedBorder: OutlineInputBorder(
              borderSide: BorderSide(
                color: palette.accentBright,
                width: TvDimens.focusOutline,
              ),
              borderRadius: BorderRadius.circular(TvTokens.rSmall),
            ),
          ),
        ),
      ),
    );
  }

  Widget _action(String label, VoidCallback onSelect) {
    final palette = TvAppTokens.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: TvDimens.gutter),
      child: TvFocusable(
        enabled: !_busy,
        scale: TvFocusScale.none,
        onSelect: onSelect,
        baseColor: palette.card,
        child: Padding(
          padding: const EdgeInsets.all(TvDimens.gutter),
          child: Text(
            _text(label),
            style: TvTokens.ui(TvDimens.body, color: palette.accentBright),
          ),
        ),
      ),
    );
  }
}
