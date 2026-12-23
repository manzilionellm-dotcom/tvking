// =========================================================
//  xtream_client.dart — Client API Xtream Codes
// =========================================================
//  Le protocole Xtream Codes est la 2ème façon (après M3U)
//  pour qu'une app IPTV se connecte à un serveur.
//
//  L'utilisateur donne 3 infos :
//    - URL du serveur avec port (ex : http://server.com:8080)
//    - Username
//    - Password
//
//  L'app appelle ensuite plusieurs endpoints :
//
//    /player_api.php?username=X&password=Y
//        → infos sur le compte (vérification login)
//
//    /player_api.php?username=X&password=Y&action=get_live_categories
//        → liste des catégories live (id + nom)
//
//    /player_api.php?username=X&password=Y&action=get_live_streams
//        → liste de toutes les chaînes live, chacune avec son
//          stream_id, name, stream_icon, category_id, etc.
//
//  L'URL d'un flux Xtream se construit comme :
//    http://server:port/{username}/{password}/{stream_id}.ts
//  (ou .m3u8 selon le serveur — on tente .ts qui marche partout)
//
//  Robustesse : on gère les serveurs qui répondent en HTTP plain,
//  en JSON un peu malformé, ou qui ferment la connexion brutalement.
// =========================================================

import 'dart:async';
import 'dart:convert';
import 'dart:isolate' show TransferableTypedData;
import 'dart:typed_data';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../../../core/app/box_memory_budget.dart';
import '../../../core/app/repair_flags.dart';

import '../../../core/blackbox/black_box.dart';
import '../../channels/domain/channel.dart';
import 'import_progress.dart';
import 'clipboard_import_failure.dart';
import '../../player/data/player_settings.dart';
import '../../vod/domain/vod_movie.dart';
import 'json_array_stream.dart';
import 'playlist_import_limits.dart';
import 'xtream_server_clock.dart';
import '../../recordings/data/nova_dvr_limits.dart';
import '../../recordings/data/nova_dvr_runtime.dart';

/// Exception métier pour signaler une erreur Xtream lisible
/// (login refusé, serveur HS, réponse non-JSON, etc.).
class XtreamException implements Exception {
  XtreamException(this.message);
  final String message;

  @override
  String toString() => 'XtreamException: $message';
}

/// Le serveur a répondu et a REFUSÉ les identifiants (auth ≠ 1). À
/// distinguer d'un serveur muet ou sans API : avec un lien get.php, on
/// ne retente pas le fichier M3U (mêmes identifiants, même refus).
class XtreamAuthException extends XtreamException {
  XtreamAuthException(super.message);
}

class XtreamClient {
  XtreamClient({
    required this.serverUrl,
    required this.username,
    required this.password,
    http.Client? httpClient,
    Duration timeout = const Duration(seconds: 20),
  })  : _http = httpClient ?? http.Client(),
        _timeout = timeout;

  final String serverUrl;
  final String username;
  final String password;

  /// Appariement guide rempli par [fetchLiveChannels] : identifiant de
  /// chaîne de l'app (`xtream-<stream_id>`) → `epg_channel_id` du serveur
  /// (l'identifiant utilisé par son XMLTV). Vide si le serveur n'en donne pas.
  final Map<String, String> epgChannelIds = <String, String>{};
  final http.Client _http;
  final Duration _timeout;

  /// Normalise le serveur : enlève le slash final éventuel.
  String get _baseUrl =>
      serverUrl.endsWith('/') ? serverUrl.substring(0, serverUrl.length - 1) : serverUrl;

  // ============================================================
  //  Endpoints publics
  // ============================================================

  /// Base des URLs de lecture (`…/movie/…`, `…/series/…`), sans slash final.
  /// Utilisée par le module Cinéma pour construire les URLs de films et
  /// d'épisodes (jamais d'URL en dur : tout vient du compte du client).
  String get streamBase => _baseUrl;

  // Un slash ou un dièse dans le mot de passe est une donnée du segment,
  // jamais un séparateur de chemin ou le début d'un fragment média.
  String get _credentialPath =>
      '${Uri.encodeComponent(username)}/${Uri.encodeComponent(password)}';

  /// Appel brut `player_api.php?action=…` renvoyant les OCTETS de la réponse
  /// (décodés ensuite en isolate par l'appelant). Même rotation de
  /// signatures et même plafond mémoire que l'import des chaînes.
  /// [softMax] : au-delà, renvoie `null` (l'appelant passe au mode « par
  /// catégorie »). Sert au module Cinéma (films, séries, fiches détaillées).
  Future<Uint8List?> fetchActionBytes(
    String action, {
    Map<String, String>? extra,
    int? softMax,
  }) =>
      _getBytes(_buildUri(action: action, extra: extra), softMax: softMax);

  /// Vérifie que les identifiants sont valides.
  /// Lance une `XtreamException` si KO.
  Future<void> verifyCredentials() async {
    ImportProgressBus.connecting();
    final Map<String, dynamic> data = await _callApi(action: null);
    final Map<String, dynamic>? userInfo =
        data['user_info'] as Map<String, dynamic>?;
    if (userInfo == null) {
      throw XtreamException(
        'Réponse serveur invalide (pas de user_info).',
      );
    }
    final String auth = (userInfo['auth']?.toString() ?? '0');
    if (auth != '1') {
      throw XtreamAuthException(
        'Identifiants refusés (auth=$auth). Vérifie ton login/mot de passe.',
      );
    }
    final String status = userInfo['status']?.toString() ?? '';
    if (status.isNotEmpty &&
        status.toLowerCase() != 'active' &&
        status != '1') {
      throw XtreamAuthException(
        'Compte non-actif côté serveur (status=$status).',
      );
    }
    // Fuseau du serveur, pour écrire l'heure du catch-up comme il l'attend.
    await XtreamServerClock.remember(serverUrl, data['server_info']);
    if (kNovaDvrLab) {
      // Un compte dupliqué dans deux listes garde un seul quota fournisseur.
      await NovaDvrLimits.remember(serverUrl, username, userInfo['max_connections']);
    }
  }

  /// Récupère la liste des catégories Live (map id → nom).
  Future<Map<String, String>> fetchLiveCategories() async {
    ImportProgressBus.categories();
    final List<dynamic> raw = await _callApiList(
      action: 'get_live_categories',
    );
    final Map<String, String> result = <String, String>{};
    for (final dynamic item in raw) {
      if (item is Map<String, dynamic>) {
        final String id = item['category_id']?.toString() ?? '';
        final String name = item['category_name']?.toString() ?? 'Sans nom';
        if (id.isNotEmpty) {
          result[id] = name;
        }
      }
    }
    return result;
  }

  /// Récupère TOUTES les chaînes live et renvoie une liste de Channel
  /// déjà mappés (id, nom, catégorie, URL de flux construite, logo).
  Future<List<Channel>> fetchLiveChannels({
    required int playlistId,
    Map<String, String>? categories,
    void Function(List<Channel>)? onFirstChannels,
  }) async {
    final String host = Uri.tryParse(_baseUrl)?.host ?? _baseUrl;
    final String prefix = '$_baseUrl/$_credentialPath/';
    epgChannelIds.clear();

    // TOUT EN ISOLATE (performance, 25/09/2026) : décodage JSON directement
    // depuis les OCTETS (décodeur UTF-8+JSON fusionné de dart:convert → aucune
    // String intermédiaire) ET construction des objets Channel hors du fil UI.
    // Les octets sont TRANSFÉRÉS (pas copiés) à l'isolate.
    //
    // MÉMOIRE BORNÉE (cause n°1 de « l'app se ferme à Connexion… » sur box
    // 1 Go, cf. boîte noire) : on tente d'abord la liste ENTIÈRE, mais on
    // s'arrête net au-delà de kXtreamSingleShotBytes ; dans ce cas on
    // re-télécharge CATÉGORIE PAR CATÉGORIE (`category_id`) : chaque réponse
    // est petite, décodée, mappée, puis libérée. Le pic mémoire devient celui
    // d'une catégorie au lieu du bouquet entier (même approche que les
    // lecteurs natifs qui lisent le JSON en flux).
    BlackBox.instance.breadcrumb('Import Xtream $host : téléchargement de la liste');
    await BlackBox.instance.logMemory('avant import Xtream');
    // Les catégories et le catalogue live sont deux lectures indépendantes.
    // Les lancer ensemble retire une attente réseau entière avant la première
    // chaîne, sans multiplier les requêtes : deux au maximum, puis le repli
    // par catégorie conserve sa propre borne. Les identifiants sont toujours
    // vérifiés par l'appelant AVANT ce chargement.
    //
    // Future.wait installe les gestionnaires des DEUX réponses immédiatement :
    // si l'une échoue, l'autre ne laisse pas d'erreur asynchrone non traitée.
    // Le client propriétaire est fermé dans le finally de l'appelant ; les
    // plafonds d'octets et délais existants bornent aussi la seconde lecture.
    // fetchLiveCategories publie son étape au départ uniquement : elle ne
    // réécrit pas « catégories » après la progression du téléchargement.
    bool receivingCatalog = true;
    // Seuil du bloc unique selon la mémoire de la box (24 / 48 / 64 Mo) :
    // depuis le décodage élément par élément, un bloc coûte ~ses octets, et
    // UN téléchargement remplace les 919 requêtes de l'import par catégorie.
    final maxChannels = liveChannelLimit;
    final int singleShotMax = xtreamSingleShotBytesFor(BoxMemoryBudget.current);
    // Vrai si le bloc a été COUPÉ en route (et non refusé pour sa taille) :
    // le repli par catégorie doit alors être complet, cf. plus bas.
    bool wholeInterrupted = false;
    final Future<Map<String, String>> categoryNames = categories == null
        ? fetchLiveCategories()
        : Future<Map<String, String>>.value(categories);
    bool published = false;
    void publish(List<Channel> items) {
      if (published || items.isEmpty || onFirstChannels == null) return;
      published = true;
      onFirstChannels(List<Channel>.unmodifiable(items.take(48)));
    }

    // Un seul petit échantillon du même GET suffit à rendre le Direct utilisable.
    // Le décodeur et les noms de catégories sont les mêmes que pour la liste finale.
    Future<void> readFirst(Uint8List bytes) async {
      try {
        final names = await categoryNames;
        if (!receivingCatalog) return;
        final part = await compute(_mapLiveStreamsInIsolate, _LiveStreamsJob(
          payload: TransferableTypedData.fromList(<Uint8List>[bytes]),
          categories: names, playlistId: playlistId, streamUrlPrefix: prefix,
          maxChannels: 48, prefixOnly: true,
        ));
        if (receivingCatalog) publish(part.channels);
      } on Exception {
        // Échantillon incomplet : l'import normal reste seul juge du catalogue.
      }
    }

    List<Object?>? catalog;
    try {
      catalog = await Future.wait<Object?>(
        <Future<Object?>>[
          categoryNames,
          _getWholeCatalog(
            singleShotMax,
            onBytes: (int bytes) {
              if (receivingCatalog) ImportProgressBus.downloading(bytes);
            },
            onInterrupted: () => wholeInterrupted = true,
            onPrefix: onFirstChannels == null
                ? null : (bytes) => unawaited(readFirst(bytes)),
          ),
        ],
        eagerError: true,
      );
    } finally {
      // Une réponse tardive ne doit pas repeindre « téléchargement » après
      // l'erreur de l'autre requête, notamment avec un client HTTP injecté.
      receivingCatalog = false;
    }
    final Map<String, String> cats = catalog[0]! as Map<String, String>;
    Uint8List? whole = catalog[1] as Uint8List?;
    catalog = null; // plus aucune référence au bloc hors de `whole`

    List<Channel> channels;
    if (whole != null) {
      final int wholeBytes = whole.length;
      final String mb = (wholeBytes / (1024 * 1024)).toStringAsFixed(1);
      BlackBox.instance.info('XTREAM', '$host : $mb Mo reçus (bloc unique) → décodage en isolate');
      BlackBox.instance.breadcrumb('Import Xtream $host : décodage $mb Mo (isolate)');
      ImportProgressBus.decoding(wholeBytes);
      // Copie transférable PUIS abandon de l'original : une seule copie du
      // bloc reste en mémoire pendant tout le décodage (avant : deux).
      final TransferableTypedData payload =
          TransferableTypedData.fromList(<Uint8List>[whole]);
      whole = null;
      final _LiveStreamsResult mapped = await compute(
        _mapLiveStreamsInIsolate,
        _LiveStreamsJob(
          payload: payload,
          categories: cats,
          playlistId: playlistId,
          streamUrlPrefix: prefix,
          maxChannels: maxChannels,
        ),
      );
      channels = mapped.channels;
      epgChannelIds.addAll(mapped.epgIds);
    } else {
      BlackBox.instance.warn('XTREAM',
          '$host : liste > ${singleShotMax ~/ (1024 * 1024)} Mo ou bloc interrompu → import PAR CATÉGORIE (${cats.length} catégories)');
      channels = <Channel>[];
      final Set<String> seen = <String>{};
      final List<MapEntry<String, String>> list = cats.entries.toList(growable: false);
      // PARALLÈLE BORNÉ (06/10/2026). Mesuré sur la SHIELD : 914 catégories
      // lues une à une = 914 appels l'un après l'autre, 136 s avant la
      // première chaîne. On en lit [kXtreamCategoryConcurrency] à la fois
      // (le pic mémoire reste celui de quelques catégories, pas du bouquet),
      // et on fusionne DANS L'ORDRE des catégories : même résultat, même
      // dédoublonnage qu'en série (xtream_category_parallel_test.dart).
      // Repli `zuno.xtream.per_category_serial` : une à la fois.
      final int width = RepairFlags.xtreamPerCategorySerial ? 1 : kXtreamCategoryConcurrency;
      for (int start = 0; start < list.length; start += width) {
        if (channels.length >= maxChannels) break;
        final int end = start + width > list.length ? list.length : start + width;
        final int remaining = maxChannels - channels.length;
        BlackBox.instance.breadcrumb(
            'Import Xtream $host : catégories ${start + 1}-$end/${list.length}');
        ImportProgressBus.category(start, list.length, channels.length);
        final List<_LiveStreamsResult?> parts = await Future.wait(<Future<_LiveStreamsResult?>>[
          for (int k = start; k < end; k++)
            _fetchCategory(list[k], cats, playlistId, prefix, remaining),
        ]);
        // APRÈS UNE COUPURE du bloc, une catégorie en échec = réseau encore
        // instable : on arrête tout de suite. Sinon les catégories lues
        // pendant la panne manquaient sans bruit, et cette liste PARTIELLE
        // remplaçait la liste complète déjà sur la box (jusqu'à la prochaine
        // actualisation, 12 h). L'erreur, elle, garde l'ancienne liste —
        // comme avant le repli. Elle évite aussi d'enchaîner des centaines
        // de requêtes vers un serveur devenu muet (20 s d'attente chacune).
        // Liste trop grosse pour un bloc (pas de coupure) : inchangé, une
        // catégorie en échec reste ignorée.
        if (wholeInterrupted &&
            parts.any((_LiveStreamsResult? mapped) => mapped == null)) {
          BlackBox.instance.warn('XTREAM',
              '$host : catégorie en échec après un bloc interrompu → import abandonné, liste précédente gardée');
          throw XtreamException(
            'Connexion interrompue pendant l\'import ($host). '
            'La liste reçue est incomplète : réessaie.',
          );
        }
        for (final _LiveStreamsResult? mapped in parts) {
          if (mapped == null) continue;
          // Une chaîne peut être rangée dans deux catégories : dédup par id.
          for (final Channel c in mapped.channels) {
            if (channels.length >= maxChannels) break;
            if (seen.add(c.id)) channels.add(c);
          }
          epgChannelIds.addAll(mapped.epgIds);
        }
        if (onFirstChannels != null) publish(channels);
        ImportProgressBus.category(end, list.length, channels.length);
      }
    }

    BlackBox.instance.info('XTREAM', '$host : ${channels.length} chaînes live récupérées');
    ImportProgressBus.found(channels.length);
    await BlackBox.instance.logMemory('après import Xtream');
    BlackBox.instance.breadcrumb('');
    if (kDebugMode) {
      debugPrint('[XtreamClient] ${channels.length} chaînes live récupérées');
    }
    return channels;
  }

  /// Bouquet entier en UN bloc, ou `null` → import par catégorie quand :
  ///   - la liste dépasse [softMax] (comme avant) ;
  ///   - le téléchargement s'interrompt APRÈS le début des données (coupure
  ///     Wi-Fi, 20 s sans octet, durée max dépassée).
  /// Un serveur muet dès la connexion lève toujours, comme avant : on ne
  /// lance pas 919 requêtes vouées au même échec.
  Future<Uint8List?> _getWholeCatalog(
    int softMax, {
    required void Function(int received) onBytes,
    required void Function() onInterrupted,
    void Function(Uint8List)? onPrefix,
  }) async {
    int received = 0;
    try {
      return await _getBytes(
        _buildUri(action: 'get_live_streams'),
        softMax: softMax,
        onPrefix: onPrefix,
        idleTimeout: true,
        onBytes: (int bytes) {
          received = bytes;
          onBytes(bytes);
        },
      );
    } on PlaylistImportTooLarge {
      rethrow;
    } catch (e) {
      if (received == 0) rethrow;
      BlackBox.instance.warn('XTREAM',
          'bouquet entier interrompu après ${received ~/ 1024} Ko ($e) → import par catégorie');
      onInterrupted();
      return null;
    }
  }

  /// Une catégorie : téléchargement puis décodage en isolate. Une catégorie
  /// en échec n'annule pas l'import : on la note et on rend `null`.
  Future<_LiveStreamsResult?> _fetchCategory(
    MapEntry<String, String> cat,
    Map<String, String> cats,
    int playlistId,
    String prefix,
    int maxChannels,
  ) async {
    try {
      final Uint8List? part = await _getBytes(
        _buildUri(
          action: 'get_live_streams',
          extra: <String, String>{'category_id': cat.key},
        ),
      );
      if (part == null) return null;
      return await compute(
        _mapLiveStreamsInIsolate,
        _LiveStreamsJob(
          payload: TransferableTypedData.fromList(<Uint8List>[part]),
          categories: cats,
          playlistId: playlistId,
          streamUrlPrefix: prefix,
          maxChannels: maxChannels,
        ),
      );
    } catch (e) {
      BlackBox.instance.warn('XTREAM', 'catégorie « ${cat.value} » ignorée : $e');
      return null;
    }
  }

  // ============================================================
  //  VOD (films à la demande)
  // ============================================================

  /// Catégories VOD (map id → nom).
  Future<Map<String, String>> fetchVodCategories() async {
    final List<dynamic> raw =
        await _callApiList(action: 'get_vod_categories');
    final Map<String, String> result = <String, String>{};
    for (final dynamic item in raw) {
      if (item is Map<String, dynamic>) {
        final String id = item['category_id']?.toString() ?? '';
        final String name = item['category_name']?.toString() ?? 'Sans nom';
        if (id.isNotEmpty) result[id] = name;
      }
    }
    return result;
  }

  /// Récupère tous les films VOD et les mappe en [VodMovie] (URL de
  /// fichier construite, poster, catégorie). Renvoie une liste vide si
  /// le serveur ne propose pas de VOD.
  Future<List<VodMovie>> fetchVodMovies({Map<String, String>? categories}) async {
    final Map<String, String> cats =
        categories ?? await fetchVodCategories();
    final List<dynamic> raw = await _callApiList(action: 'get_vod_streams');

    final List<VodMovie> movies = <VodMovie>[];
    for (final dynamic item in raw) {
      if (movies.length >= kMaxChannelsPerImport) break; // plafond mémoire (anti-OOM)
      if (item is! Map<String, dynamic>) continue;
      final String streamId = item['stream_id']?.toString() ?? '';
      if (streamId.isEmpty) continue;
      final String name = item['name']?.toString() ?? '(Sans nom)';
      final String categoryId = item['category_id']?.toString() ?? '';
      final String category = cats[categoryId] ?? 'Autres';
      // Extension du conteneur : mp4 par défaut si non fournie.
      String ext = (item['container_extension']?.toString() ?? 'mp4').trim();
      if (ext.isEmpty) ext = 'mp4';
      final String? poster = item['stream_icon']?.toString();
      final String? rating = item['rating']?.toString();

      movies.add(
        VodMovie(
          id: 'vod-$streamId',
          name: name,
          category: category.isEmpty ? 'Autres' : category,
          streamUrl: _buildVodStreamUrl(streamId, ext),
          containerExt: ext,
          posterUrl: (poster == null || poster.isEmpty) ? null : poster,
          rating: (rating == null || rating.isEmpty || rating == '0')
              ? null
              : rating,
        ),
      );
    }
    if (kDebugMode) {
      debugPrint('[XtreamClient] ${movies.length} films VOD récupérés');
    }
    return movies;
  }

  /// URL d'un film VOD au format standard Xtream.
  String _buildVodStreamUrl(String streamId, String ext) {
    return '$_baseUrl/movie/$_credentialPath/$streamId.$ext';
  }

  /// Ferme proprement le client HTTP. À appeler en fin de cycle.
  void dispose() => _http.close();

  // ============================================================
  //  Helpers internes
  // ============================================================

  /// URL de stream live au format standard Xtream.
  /// `.ts` est le format brut MPEG-TS reconnu par 100% des serveurs.
  /// (On essaiera `.m3u8` plus tard si on rencontre un fournisseur
  /// qui ne sert que du HLS.)

  /// Signature (User-Agent) qui a fonctionné pour ce serveur. Mémorisée
  /// au 1er appel réussi pour ne pas re-tester toute la liste à chaque
  /// endpoint (catégories, chaînes, VOD…).
  String? _workingUserAgent;

  /// Liste ORDONNÉE des signatures de lecteur à essayer (sans doublon).
  /// Beaucoup de serveurs Xtream ne répondent (player_api.php) QU'aux UA
  /// de lecteurs connus et renvoient 403/401/code maison aux autres. On
  /// les essaie en cascade, exactement comme pour le M3U.
  List<String> _candidateUserAgents() {
    final List<String> list = <String>[];
    void add(String? ua) {
      if (ua == null) return;
      final String v = ua.trim();
      if (v.isEmpty || list.contains(v)) return;
      list.add(v);
    }

    add(_workingUserAgent);
    add(PlayerSettings.instance.userAgent);
    for (final String v in PlayerSettings.userAgentPresets.values) {
      add(v);
    }
    add('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36');
    return list;
  }

  /// GET avec rotation de signatures, renvoyant le CORPS décodé (String) lu en
  /// STREAMING et BORNÉ à [kMaxXtreamJsonBytes] : on ne télécharge JAMAIS un
  /// JSON Xtream géant d'un bloc en RAM (cause racine OOM box faibles). Mémorise
  /// la signature gagnante. Lève une [XtreamException] si aucune signature n'a
  /// 200, ou [PlaylistImportTooLarge] si la réponse dépasse le plafond.
  Future<String> _getBody(Uri uri) async {
    final Uint8List bytes = (await _getBytes(uri))!; // null impossible sans softMax
    // Xtream sert du JSON (UTF-8). allowMalformed pour ne jamais planter
    // sur un octet douteux d'un backend exotique.
    return utf8.decode(bytes, allowMalformed: true);
  }

  /// Variante OCTETS de [_getBody] : même rotation de signatures, même
  /// plafond, mais sans décodage — pour confier le décodage à un isolate
  /// (cf. [fetchLiveChannels]).
  ///
  /// [softMax] : plafond SOUPLE — au-delà, on coupe le téléchargement et on
  /// renvoie `null` (l'appelant bascule sur un import par catégorie). Sans
  /// [softMax], seul le plafond dur [kMaxXtreamJsonBytes] s'applique (erreur).
  Future<Uint8List?> _getBytes(Uri uri,
      {int? softMax,
      void Function(int received)? onBytes,
      void Function(Uint8List)? onPrefix,
      bool idleTimeout = false}) async {
    Object? lastError;
    for (final String ua in _candidateUserAgents()) {
      try {
        final http.Request req = http.Request('GET', uri)
          ..followRedirects = true
          ..headers.addAll(<String, String>{
            'Accept': 'application/json',
            'User-Agent': ua,
            // En-têtes « complets » façon navigateur — certains fronts
            // CDN bloquent les requêtes trop nues (cf. m3u_fetcher).
            'Accept-Language': 'fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7',
            'Connection': 'keep-alive',
          });
        final http.StreamedResponse resp =
            await _http.send(req).timeout(_timeout);
        if (resp.statusCode == 200) {
          _workingUserAgent = ua;
          // [idleTimeout] (bouquet entier) : délai d'INACTIVITÉ — tant que
          // des octets arrivent, on continue (24 Mo à 5 Mbit/s ≈ 40 s) —
          // borné par une durée max. Sinon (petites réponses) : délai total.
          final Stream<List<int>> body =
              idleTimeout ? resp.stream.timeout(_timeout) : resp.stream;
          final Future<Uint8List?> read = _readCapped(
            body,
            kMaxXtreamJsonBytes,
            softMax: softMax,
            onBytes: onBytes,
            onPrefix: onPrefix,
            // Le `.timeout` ci-dessous abandonne l'attente, pas la lecture :
            // sans cette borne, un bloc lent mais continu continuait de se
            // télécharger en mémoire PENDANT le repli par catégorie.
            maxDuration: idleTimeout ? kXtreamSingleShotMaxDuration : null,
          );
          return await read
              .timeout(idleTimeout ? kXtreamSingleShotMaxDuration : _timeout);
        }
        lastError = XtreamException(
          'Erreur HTTP ${resp.statusCode} sur ${uri.host}',
        );
      } on ClipboardImportFailure {
        rethrow;
      } on PlaylistImportTooLarge {
        // Taille indépendante de la signature → on remonte l'erreur claire.
        rethrow;
      } on TimeoutException catch (e) {
        // Serveur injoignable/trop lent : pas un souci d'UA → on arrête
        // pour ne pas cumuler les timeouts sur chaque signature.
        lastError = e;
        break;
      } on Exception catch (e) {
        lastError = e;
      }
    }
    throw lastError ??
        XtreamException('Serveur Xtream injoignable (${uri.host}).');
  }

  /// Lit [stream] en bornant à [maxBytes] (anti-OOM) : dépassement →
  /// [PlaylistImportTooLarge], le flux est interrompu et l'abonnement annulé.
  static Future<Uint8List?> _readCapped(
      Stream<List<int>> stream, int maxBytes,
      {int? softMax,
      void Function(int received)? onBytes,
      void Function(Uint8List)? onPrefix,
      Duration? maxDuration}) async {
    // Un seul échantillon borné, pris sur la réponse qui remplit déjà le catalogue.
    final BytesBuilder? prefix = onPrefix == null ? null : BytesBuilder();
    bool sent = false;
    final BytesBuilder builder = BytesBuilder(copy: false);
    final Stopwatch clock = Stopwatch()..start();
    int total = 0;
    await for (final List<int> chunk in stream) {
      // Durée max dépassée : l'exception sort de la boucle, ce qui annule
      // l'abonnement et ferme la connexion (comme le plafond souple).
      if (maxDuration != null && clock.elapsed > maxDuration) {
        throw TimeoutException('bouquet entier trop long', maxDuration);
      }
      total += chunk.length;
      onBytes?.call(total); // progression « Téléchargement… x Mo » (limitée côté bus)
      // Plafond souple : on arrête de lire (le `return` annule l'abonnement →
      // la connexion est fermée) et on signale « trop gros pour un bloc ».
      if (softMax != null && total > softMax) return null;
      if (total > maxBytes) {
        throw PlaylistImportTooLarge(
          'Source Xtream trop volumineuse (> ${maxBytes ~/ (1024 * 1024)} Mo). '
          'Filtre les catégories côté fournisseur.',
        );
      }
      if (!sent && prefix != null) {
        final int remaining = 16384 - prefix.length;
        prefix.add(chunk.length <= remaining ? chunk : chunk.sublist(0, remaining));
        if (prefix.length >= 4096) {
          sent = true;
          onPrefix!(prefix.takeBytes());
        }
      }
      builder.add(chunk);
    }
    return builder.takeBytes();
  }

  /// Appel API qui retourne une Map JSON (cas verifyCredentials).
  Future<Map<String, dynamic>> _callApi({required String? action}) async {
    final Uri uri = _buildUri(action: action);
    final String body = await _getBody(uri);
    try {
      final dynamic decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) return decoded;
      throw XtreamException(
        'Réponse JSON non attendue (Map attendue) sur action=$action.',
      );
    } on FormatException catch (e) {
      throw XtreamException(
        'Réponse non-JSON sur action=$action : ${e.message}',
      );
    }
  }

  /// Appel API qui retourne une List JSON (cas get_live_streams, etc.).
  Future<List<dynamic>> _callApiList({required String action}) async {
    final Uri uri = _buildUri(action: action);
    final String body = await _getBody(uri);
    try {
      // Décodage dans un ISOLATE (compute) : sur un gros bouquet la réponse
      // pèse plusieurs Mo et un jsonDecode synchrone gèlerait l'UI (ANR).
      final dynamic decoded = await compute(_decodeJsonInIsolate, body);
      if (decoded is List<dynamic>) return decoded;
      // Certains serveurs encapsulent dans `{data: [...]}` ; on tolère.
      if (decoded is Map<String, dynamic> && decoded['data'] is List) {
        return decoded['data'] as List<dynamic>;
      }
      throw XtreamException(
        'Réponse JSON non attendue (List attendue) sur action=$action.',
      );
    } on FormatException catch (e) {
      throw XtreamException(
        'Réponse non-JSON sur action=$action : ${e.message}',
      );
    }
  }

  // Point d'entrée de l'isolate pour le décodage JSON (cf. _callApiList).
  // Doit rester top-level/statique pour être envoyable à `compute`.

  Uri _buildUri({required String? action, Map<String, String>? extra}) {
    final Uri base = Uri.parse('$_baseUrl/player_api.php');
    final Map<String, String> queryParameters = <String, String>{
      ...base.queryParameters,
      'username': username,
      'password': password,
      if (action != null) 'action': action,
      ...?extra,
    };
    return base.replace(queryParameters: queryParameters);
  }
}

/// Décode du JSON dans un isolate (`compute`). Top-level = requis pour être
/// envoyable à un isolate. Sert à ne pas geler l'UI sur les grosses réponses
/// Xtream (get_live_streams / VOD / séries de plusieurs Mo).
dynamic _decodeJsonInIsolate(String source) => jsonDecode(source);

/// Paramètres du mapping `get_live_streams` exécuté en isolate. Uniquement des
/// types envoyables (TransferableTypedData, Map, int, String).
class _LiveStreamsJob {
  const _LiveStreamsJob({
    required this.payload,
    required this.categories,
    required this.playlistId,
    required this.streamUrlPrefix,
    required this.maxChannels,
    this.prefixOnly = false,
  });
  final bool prefixOnly;
  final TransferableTypedData payload;
  final Map<String, String> categories;
  final int playlistId;
  final String streamUrlPrefix;
  final int maxChannels;
}

/// Décode + mappe la réponse `get_live_streams` en objets [Channel], HORS du
/// fil UI (cf. [XtreamClient.fetchLiveChannels]). Top-level = requis par
/// `compute`. La logique est celle de l'ancienne boucle synchrone, inchangée.
/// Chaînes mappées + appariement guide (chaîne → `epg_channel_id`).
class _LiveStreamsResult {
  const _LiveStreamsResult(this.channels, this.epgIds);
  final List<Channel> channels;
  final Map<String, String> epgIds;
}

/// Champs `get_live_streams` réellement utilisés par le mapping.
const Set<String> _kLiveStreamKeys = <String>{
  'stream_id',
  'name',
  'category_id',
  'stream_icon',
  'tv_archive',
  'tv_archive_duration',
  'epg_channel_id',
};

_LiveStreamsResult _mapLiveStreamsInIsolate(_LiveStreamsJob job) {
  final Uint8List bytes = job.payload.materialize().asUint8List();
  final List<Channel> channels = <Channel>[];
  // Appariement guide : `epg_channel_id` du serveur = identifiant du
  // XMLTV (xmltv.php). Gardé à part : la chaîne reste `xtream-<id>`.
  final Map<String, String> epgIds = <String, String>{};

  // Mapping d'UN élément (logique inchangée depuis la boucle d'origine).
  void addItem(Map<String, Object?> item) {
    final String streamId = item['stream_id']?.toString() ?? '';
    if (streamId.isEmpty) return;

    final String name = item['name']?.toString() ?? '(Sans nom)';
    final String categoryId = item['category_id']?.toString() ?? '';
    final String category = job.categories[categoryId] ?? 'Autres';
    final String? streamIcon = item['stream_icon']?.toString();
    final dynamic tvArchiveRaw = item['tv_archive'];
    final int tvArchive = tvArchiveRaw is int
        ? tvArchiveRaw
        : int.tryParse(tvArchiveRaw?.toString() ?? '') ?? 0;
    final dynamic tvArchiveDurationRaw = item['tv_archive_duration'];
    final int tvArchiveDuration = tvArchiveDurationRaw is int
        ? tvArchiveDurationRaw
        : int.tryParse(tvArchiveDurationRaw?.toString() ?? '') ?? 0;

    final String epgId = (item['epg_channel_id']?.toString() ?? '').trim();
    if (epgId.isNotEmpty) epgIds['xtream-$streamId'] = epgId;
    channels.add(
      Channel(
        id: 'xtream-$streamId',
        playlistId: job.playlistId,
        name: name,
        category: category.isEmpty ? 'Autres' : category,
        streamUrl: '${job.streamUrlPrefix}$streamId.ts',
        isLive: true,
        logoUrl:
            (streamIcon == null || streamIcon.isEmpty) ? null : streamIcon,
        catchupSupported: tvArchive == 1,
        catchupDays: tvArchive == 1 ? tvArchiveDuration : null,
      ),
    );
  }

  try {
    if (JsonArrayStream.isTopLevelArray(bytes)) {
      // MÉMOIRE (11/11/2026, Fire TV AFTSS 899 Mo) : élément par élément au
      // lieu de l'arbre JSON complet. Chaque Map ne vit que le temps de son
      // mapping ; le pic n'est plus « toute la catégorie décodée ». On
      // s'arrête net au plafond d'import, sans décoder le reste.
      // Seuls les 7 champs utiles sont lus : les ~8 autres (num, added,
      // custom_sid…) sont sautés sans créer ni Map complète ni chaînes, ce
      // qui évite aussi les collectes fréquentes (elles suspendent un instant
      // tous les isolates, fil UI compris).
      for (final (int start, int end) in JsonArrayStream.spans(bytes)) {
        // PLAFOND MÉMOIRE (anti-OOM) : on arrête de matérialiser au-delà du
        // plafond d'import — le reste reste sur le serveur, la source est
        // juste tronquée à une taille tenable sur box faible.
        if (channels.length >= job.maxChannels) break;
        if (JsonArrayStream.isObject(bytes, start)) {
          addItem(JsonArrayStream.fields(bytes, start, end, _kLiveStreamKeys));
        } else {
          // Élément non-objet : ignoré comme avant, mais toujours validé
          // (un JSON invalide était refusé par le décodage complet).
          JsonArrayStream.decode(bytes, start, end);
        }
      }
      return _LiveStreamsResult(channels, epgIds);
    }

    if (job.prefixOnly) return _LiveStreamsResult(channels, epgIds);
    // Forme rare `{"data": [...]}` : ancien chemin (décodage complet).
    // Décodeur UTF-8 → JSON FUSIONNÉ de dart:convert : parse le JSON
    // directement depuis les octets, sans String intermédiaire.
    final dynamic decoded = const Utf8Decoder(allowMalformed: true)
        .fuse(const JsonDecoder())
        .convert(bytes);
    List<dynamic> raw;
    if (decoded is List<dynamic>) {
      raw = decoded;
    } else if (decoded is Map<String, dynamic> && decoded['data'] is List) {
      raw = decoded['data'] as List<dynamic>; // certains serveurs encapsulent
    } else {
      throw XtreamException(
        'Réponse JSON non attendue (List attendue) sur action=get_live_streams.',
      );
    }
    for (final dynamic item in raw) {
      if (channels.length >= job.maxChannels) break;
      if (item is Map<String, dynamic>) addItem(item);
    }
    return _LiveStreamsResult(channels, epgIds);
  } on FormatException catch (e) {
    // Une coupure au milieu du dernier objet est normale pour l'échantillon.
    // La réponse entière passe toujours par la validation stricte ci-dessous.
    if (job.prefixOnly) return _LiveStreamsResult(channels, epgIds);
    throw XtreamException(
      'Réponse non-JSON sur action=get_live_streams : ${e.message}',
    );
  }
}
