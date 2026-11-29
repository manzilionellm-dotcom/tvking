// =========================================================
//  open_source_input.dart — Saisie ouverte d'une source
// =========================================================
//  L'application ne propose PLUS de liste « Serveur 1, Serveur 2… ».
//  La personne ajoute ELLE-MÊME sa source, chez n'importe quel
//  fournisseur. Aucun domaine n'est imposé, aucune liste blanche.
//
//  Trois façons, toutes ramenées à ce que le dépôt sait déjà
//  enregistrer (M3U ou Xtream) :
//    1. une adresse M3U ou M3U8, avec ou sans identifiants dans
//       l'adresse (compte:motdepasse@hôte, ou paramètres) ;
//    2. des identifiants Xtream Codes : adresse du serveur,
//       nom d'utilisateur, mot de passe ;
//    3. une adresse de lecteur du type get.php (ou player_api.php).
//       Si elle contient le nom et le mot de passe, on en tire un
//       compte Xtream. Sinon on explique, en français simple, ce
//       qui manque.
//
//  Ce fichier ne contacte aucun réseau et n'écrit aucun secret dans
//  un journal. Il dit seulement « cette saisie est complète » ou
//  « voici la phrase à montrer ».
//
//  Un abonné déjà configuré n'est pas concerné : sa liste est déjà
//  en base, avec l'adresse complète. On ne lui redemande rien.
// =========================================================

/// Façon dont la personne a choisi de saisir sa source.
enum OpenEntryMode {
  /// Adresse du serveur + nom + mot de passe.
  xtream,

  /// Adresse d'une liste .m3u ou .m3u8.
  m3u,

  /// Adresse de lecteur (get.php, player_api.php).
  player,
}

/// Ce qu'on pourra enregistrer, une fois la saisie acceptée.
enum OpenSourceKind {
  m3u,
  xtream,
}

/// Résultat prêt à passer au dépôt de listes. Jamais affiché tel quel.
class OpenSourceDraft {
  const OpenSourceDraft.m3u(this.m3uUrl, {this.originalClipboardUrl})
      : kind = OpenSourceKind.m3u,
        serverUrl = null,
        username = null,
        password = null;

  const OpenSourceDraft.xtream({
    this.originalClipboardUrl,
    required this.serverUrl,
    required this.username,
    required this.password,
  })  : kind = OpenSourceKind.xtream,
        m3uUrl = null;

  final OpenSourceKind kind;

  /// Lien d'origine pour restaurer HTTPS si le serveur refuse HTTP.
  /// Conservé seulement en mémoire durant la connexion.
  final String? originalClipboardUrl;

  /// Adresse complète de la liste, identifiants compris s'il y en a.
  final String? m3uUrl;

  /// Origine Xtream, sans get.php et sans slash final.
  final String? serverUrl;
  final String? username;
  final String? password;
}

/// Soit une source exploitable, soit une phrase à afficher.
class OpenSourceParse {
  const OpenSourceParse._({this.draft, this.error});

  final OpenSourceDraft? draft;

  /// Phrase en français simple. Nulle quand [draft] est là.
  final String? error;

  bool get isValid => draft != null && (error == null || error!.isEmpty);
}

/// Vérifie une saisie avant tout appel réseau.
abstract final class OpenSourceInput {
  /// Adresse absente ou pas en http(s).
  static const String errNeedUrl =
      'Colle une adresse qui commence par http:// ou https://.';

  /// Les trois champs Xtream ne sont pas tous remplis.
  static const String errNeedXtream =
      'Indique l\'adresse du serveur, le nom d\'utilisateur et le mot de passe.';

  /// Lien get.php sans les deux identifiants.
  static const String errNeedPlayerCreds =
      'Ce lien de lecteur n\'a pas de nom d\'utilisateur ou de mot de passe. '
      'Colle le lien complet, ou remplis les trois champs Xtream.';

  /// Schéma autre que http / https (fichier local, javascript, etc.).
  static const String errBadScheme =
      'Cette adresse n\'est pas utilisable. Il faut un lien http ou https.';

  /// Libellé du troisième mode, le même partout (TV, téléphone, tests).
  static const String playerLabel = 'Lien lecteur';

  /// Compte Xtream saisi dans trois champs.
  ///
  /// Si la personne a collé une adresse get.php dans le champ serveur,
  /// on en retire l'origine et, si les champs nom / mot de passe sont
  /// vides, les identifiants qui sont déjà dans l'adresse.
  static OpenSourceParse xtream({
    required String server,
    required String username,
    required String password,
  }) {
    final String user = username.trim();
    final String pass = password.trim();
    final String? normalized = _normalize(server);
    if (normalized == null) {
      return const OpenSourceParse._(error: errNeedXtream);
    }
    if (_badScheme(normalized)) {
      return const OpenSourceParse._(error: errBadScheme);
    }
    final Uri? uri = Uri.tryParse(normalized);
    if (uri == null || uri.host.isEmpty) {
      return const OpenSourceParse._(error: errNeedUrl);
    }

    String finalUser = user;
    String finalPass = pass;
    String base = _withoutTrailingSlash(normalized);
    if (_isPlayerPath(uri)) {
      if (finalUser.isEmpty) {
        finalUser = (uri.queryParameters['username'] ?? '').trim();
      }
      if (finalPass.isEmpty) {
        finalPass = (uri.queryParameters['password'] ?? '').trim();
      }
      base = _origin(uri);
    }
    if (base.isEmpty || finalUser.isEmpty || finalPass.isEmpty) {
      return const OpenSourceParse._(error: errNeedXtream);
    }
    return OpenSourceParse._(
      draft: OpenSourceDraft.xtream(
        serverUrl: base,
        username: finalUser,
        password: finalPass,
      ),
    );
  }

  /// Adresse de liste M3U / M3U8, ou lien get.php collé dans ce champ.
  ///
  /// Un get.php complet devient un compte Xtream (guide, films, séries).
  /// Une autre adresse http(s) reste une liste M3U, quel que soit l'hôte.
  static OpenSourceParse playlistLink(String raw) {
    return _link(raw, playerOnly: false);
  }

  /// Reconnaît seulement un lien de playlist dans le presse-papiers.
  /// La conversion demandée porte sur le schéma extérieur. Réencoder toute
  /// l'URI modifierait les paramètres signés de certains fournisseurs.
  static OpenSourceDraft? clipboardPlaylist(String? raw) {
    final String text = (raw ?? '').trim();
    if (text.isEmpty || text.length > 16384 ||
        RegExp(r'[\s\x00-\x1f\x7f\\]').hasMatch(text)) return null;
    final int schemeEnd = text.indexOf('://');
    if (schemeEnd < 0) return null;
    final String scheme = text.substring(0, schemeEnd).toLowerCase();
    if (scheme != 'http' && scheme != 'https') return null;
    final String address = 'http${text.substring(schemeEnd)}';
    try {
      final Uri uri = Uri.parse(address);
      if (uri.host.isEmpty || uri.port < 1 || uri.port > 65535) return null;
      final String last = uri.pathSegments.lastOrNull?.toLowerCase() ?? '';
      final String? type = uri.queryParameters['type']?.toLowerCase();
      // Avec un type M3U explicite, get.php est déjà le document demandé.
      // Conserver l'adresse complète, même lorsque l'accès à player_api.php
      // est fermé ou qu'un jeton remplace le couple nom/mot de passe.
      if (last.endsWith('.m3u') || last.endsWith('.m3u8') ||
          (last == 'get.php' && (_detectXtream(uri) != null ||
            (uri.queryParameters['token']?.isNotEmpty ?? false))) ||
          (last != 'player_api.php' && (type == 'm3u' || type == 'm3u_plus'))) {
        return OpenSourceDraft.m3u(address, originalClipboardUrl: text);
      }
      if (last == 'player_api.php') {
        return clipboardAccount(uri, original: text);
      }
    } on FormatException {
      // Un port ou un échappement invalide n'est pas une proposition.
    } on ArgumentError {
      // Le décodage d'un identifiant peut échouer sur un % incomplet.
    }
    return null;
  }

  /// N'ajoute un type manquant qu'à une requête d'identifiants ordinaire :
  /// les autres clés peuvent être signées, et les doublons sont ambigus.
  static String? typedClipboardUrl(String original) {
    final uri = Uri.parse(original);
    final params = uri.queryParametersAll;
    if (!(uri.pathSegments.lastOrNull?.toLowerCase() == 'get.php' && clipboardAccount(uri) != null) ||
        !params.keys.toSet().containsAll({'username', 'password'}) ||
        params.entries.any((e) =>
            !const {'username', 'password', 'output'}.contains(e.key) || e.value.length != 1)) {
      return null;
    }
    final fragment = original.indexOf('#');
    final end = fragment < 0 ? original.length : fragment;
    return '${original.substring(0, end)}&type=m3u_plus${original.substring(end)}';
  }

  /// Garde le préfixe du fournisseur (p. ex. /panel), le port et les deux
  /// valeurs décodées une seule fois. Le client Xtream les encode pour son API.
  static OpenSourceDraft? clipboardAccount(Uri uri, {String? original}) {
    final query = uri.queryParameters;
    var user = query['username'];
    var pass = query['password'];
    if (user == null || user.isEmpty || pass == null || pass.isEmpty) {
      final colon = uri.userInfo.indexOf(':');
      if (colon <= 0 || colon == uri.userInfo.length - 1) return null;
      user = Uri.decodeComponent(uri.userInfo.substring(0, colon));
      pass = Uri.decodeComponent(uri.userInfo.substring(colon + 1));
    }
    final directory = uri.path.substring(0, uri.path.lastIndexOf('/'));
    return OpenSourceDraft.xtream(
      serverUrl: '${uri.origin}$directory', username: user, password: pass,
      originalClipboardUrl: original,
    );
  }

  /// Adresse de lecteur. Un get.php sans identifiants est refusé avec
  /// une phrase claire. Une liste .m3u collée ici est quand même acceptée :
  /// on ne bloque pas la personne parce qu'elle a choisi le mauvais onglet.
  static OpenSourceParse playerLink(String raw) {
    return _link(raw, playerOnly: true);
  }

  static OpenSourceParse _link(String raw, {required bool playerOnly}) {
    final String? normalized = _normalize(raw);
    if (normalized == null) {
      return const OpenSourceParse._(error: errNeedUrl);
    }
    if (_badScheme(normalized)) {
      return const OpenSourceParse._(error: errBadScheme);
    }
    final Uri? uri = Uri.tryParse(normalized);
    if (uri == null || uri.host.isEmpty) {
      return const OpenSourceParse._(error: errNeedUrl);
    }
    final OpenSourceDraft? detected = _detectXtream(uri);
    if (detected != null) return OpenSourceParse._(draft: detected);
    if (_isPlayerPath(uri)) {
      return const OpenSourceParse._(error: errNeedPlayerCreds);
    }
    if (playerOnly) {
      // Pas un get.php : on accepte quand même une liste http(s).
      // Le système est ouvert, le mauvais onglet ne doit pas bloquer.
    }
    return OpenSourceParse._(draft: OpenSourceDraft.m3u(normalized));
  }

  /// Ajoute http:// si la personne a oublié le schéma. Ne touche pas
  /// à un schéma déjà présent (même s'il est refusé plus loin).
  static String? _normalize(String raw) {
    final String s = raw.trim();
    if (s.isEmpty) return null;
    final String lower = s.toLowerCase();
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      return s;
    }
    if (s.contains('://')) return s;
    return 'http://$s';
  }

  static bool _badScheme(String value) {
    final String lower = value.toLowerCase();
    return !lower.startsWith('http://') && !lower.startsWith('https://');
  }

  /// get.php, player_api.php, identifiants dans la requête, ou
  /// `compte:mot@hôte` sans fichier .m3u. Une liste .m3u qui
  /// contient déjà un compte dans l'adresse reste une liste M3U.
  static OpenSourceDraft? _detectXtream(Uri uri) {
    final String user = (uri.queryParameters['username'] ?? '').trim();
    final String pass = (uri.queryParameters['password'] ?? '').trim();
    if (user.isNotEmpty && pass.isNotEmpty) {
      return OpenSourceDraft.xtream(
        serverUrl: _origin(uri),
        username: user,
        password: pass,
      );
    }
    final String info = uri.userInfo;
    final int colon = info.indexOf(':');
    if (colon <= 0 || colon >= info.length - 1) return null;
    final String path = uri.path.toLowerCase();
    if (path.endsWith('.m3u') || path.endsWith('.m3u8')) return null;
    return OpenSourceDraft.xtream(
      serverUrl: _origin(uri),
      username: Uri.decodeComponent(info.substring(0, colon)),
      password: Uri.decodeComponent(info.substring(colon + 1)),
    );
  }

  static bool _isPlayerPath(Uri uri) {
    final String path = uri.path.toLowerCase();
    return path.endsWith('get.php') || path.endsWith('player_api.php');
  }

  static String _origin(Uri uri) {
    final String port = uri.hasPort ? ':${uri.port}' : '';
    return '${uri.scheme}://${uri.host}$port';
  }

  static String _withoutTrailingSlash(String value) {
    if (value.endsWith('/')) {
      return value.substring(0, value.length - 1);
    }
    return value;
  }
}
