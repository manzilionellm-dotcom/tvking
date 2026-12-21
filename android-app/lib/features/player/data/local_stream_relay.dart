// =========================================================
//  local_stream_relay.dart — Mini-relais local "1 connexion"
// =========================================================
//  POURQUOI CE FICHIER EXISTE
//  --------------------------
//  Sur un abonnement IPTV qui n'autorise qu'UNE connexion à la fois,
//  on a deux besoins qui se contredisent en apparence :
//    1. ENREGISTRER le flux (écrire les octets dans un fichier) ;
//    2. tout en CONTINUANT à le REGARDER.
//  Si on ouvre une 2e connexion réseau pour enregistrer pendant que le
//  lecteur tire la 1ère, le serveur voit "2 connexions" = MULTI-VIEW →
//  il coupe (et l'enregistrement finit vide). C'est le bug que
//  l'utilisateur a vécu.
//
//  LE SECRET DE TIVIMATE / VLC : ne pas dédoubler la connexion, mais
//  dédoubler les OCTETS. On ouvre UNE seule connexion vers le serveur
//  IPTV (l'"upstream"), et on recopie chaque paquet reçu vers DEUX
//  destinations locales :
//    - le lecteur (mpv lit depuis http://127.0.0.1:<port>/… ) ;
//    - le fichier d'enregistrement (si REC est actif).
//  → 1 seule connexion vue par le serveur, lecture + enregistrement
//    simultanés, fichier JAMAIS vide (puisque ce sont les mêmes octets
//    qui s'affichent à l'écran).
//
//  COMMENT ÇA MARCHE
//  -----------------
//  On lance un petit serveur HTTP sur 127.0.0.1 (la boucle locale, rien
//  ne sort du téléphone). Au lieu de demander à mpv d'ouvrir l'URL IPTV
//  directement, on lui donne une URL locale `…/s?u=<url_encodée>`. Notre
//  serveur ouvre alors l'upstream une seule fois et "fan-out" les octets
//  vers tous les consommateurs (le lecteur, l'enregistreur).
//
//  Une "session" = une chaîne en cours, identifiée par son URL réelle.
//  Tant qu'au moins un consommateur (lecteur OU enregistreur) est
//  branché, l'upstream reste ouvert ; quand le dernier part, on ferme.
//  Si le serveur IPTV coupe la socket (recyclage d'edge fréquent en
//  live), on reconnecte tout seul et on continue d'alimenter les deux.
//
//  LIMITE ASSUMÉE (v1) : ce relais vit dans le process Dart de l'app. Si
//  l'app est tuée (swipe), il s'arrête. L'enregistrement tient tant que
//  l'app reste ouverte (premier plan ou arrière-plan). Le "record même
//  app fermée" via un service natif est un chantier séparé.
//
//  CE RELAIS NE SERT QUE POUR LE LIVE. La VOD / le catch-up (contenu
//  seekable à durée finie) reste joué en direct car il faut gérer les
//  requêtes Range (avance/recul), ce que ce relais live ne fait pas.
// =========================================================

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

import '../../../core/observability/structured_logger.dart';
import '../../recordings/data/nova_dvr_runtime.dart';
import 'playback_network_settings.dart';
import 'playback_proxy_client.dart';
import 'player_settings.dart';
import 'hls_segment_reader.dart';

/// Nombre d'échecs de reconnexion CONSÉCUTIFS tolérés avant d'abandonner
/// l'upstream. Tant qu'une reconnexion réussit, le compteur repart à 0,
/// donc un flux qui hoquette longtemps continue. On n'abandonne que si le
/// serveur reste injoignable plusieurs essais d'affilée.
const int _kMaxReconnectFailures = 12;
const int _kMaxEmptyStarts = 3;

// Comme dans le lecteur ZUNO Mobile 124, une clôture automatique reste
// distincte du bouton Stop et d'une défaillance de la source.
enum RelayRecordingResult { completed, stopped, sourceUnavailable, unsupported, proxyStreamUnavailable }

/// Relais singleton. Une instance pour toute l'app : un seul serveur HTTP
/// local, qui multiplexe N chaînes (sessions) si besoin.
class LocalStreamRelay {
  LocalStreamRelay._();
  static final LocalStreamRelay instance = LocalStreamRelay._();

  Future<void>? _binding;
  int _port = 0;

  /// Sessions actives, indexées par l'URL RÉELLE du flux (la clé est
  /// l'URL upstream, pas l'URL locale). Une session = une chaîne tirée
  /// une seule fois et distribuée à ses consommateurs.
  final Map<String, _RelaySession> _sessions = <String, _RelaySession>{};

  /// `true` si une chaîne donnée est en cours d'enregistrement via le relais.
  bool isRecordingFile(String path) =>
      _sessions.values.any((session) => session.recordPath == path);

  bool isRecording(String realUrl) =>
      _sessions[realUrl]?.recordSink != null;

  /// Résultat lié au fichier actif au moment de l'appel, même si REC
  /// redémarre ensuite sur la même chaîne.
  Future<RelayRecordingResult> recordingResult(String realUrl) async {
    final session = _sessions[realUrl];
    final sink = session?.recordSink;
    if (session == null || sink == null) return RelayRecordingResult.stopped;
    try {
      await sink.done;
    } catch (_) {
      return RelayRecordingResult.stopped;
    }
    return identical(session.automaticallyClosedSink, sink)
        ? session.closeResult : RelayRecordingResult.stopped;
  }

  Future<bool> recordingFinished(String realUrl) async =>
      await recordingResult(realUrl) == RelayRecordingResult.completed;

  /// Un descripteur de fichier ouvert ne suffit pas pour annoncer REC.
  /// Le premier paquet de média doit être arrivé dans le fichier de cette capture.
  Future<bool> firstRecordedData(String realUrl) {
    final session = _sessions[realUrl];
    return session?.firstRecordedData?.future ?? Future.value(false);
  }

  /// Démarre le serveur local si besoin et renvoie l'URL LOCALE que le
  /// lecteur doit ouvrir à la place de l'URL IPTV réelle. L'URL réelle
  /// est passée percent-encodée dans le paramètre `u` (Dart la décode
  /// automatiquement côté serveur via `queryParameters`).
  Future<String> playUrlFor(String realUrl) async {
    await _ensureServer();
    final String token = Uri.encodeComponent(realUrl);
    return 'http://127.0.0.1:$_port/s?u=$token';
  }

  /// Le relais du direct enregistre des octets média continus. Un manifeste
  /// demande une résolution de ses segments avant écriture.
  static bool isHlsPlaylist(String url) {
    final path = Uri.tryParse(url)?.path.toLowerCase() ?? '';
    return path.endsWith('.m3u8') || path.endsWith('.m3u');
  }

  /// Démarre l'écriture du flux EN COURS vers `filePath`, en se branchant
  /// sur la connexion DÉJÀ ouverte pour la lecture (aucune 2e connexion).
  /// Si aucune session n'existe encore pour cette URL (cas limite), on
  /// l'ouvre. Retourne `false` si l'ouverture du fichier échoue.
  Future<bool> startRecording({
    required String realUrl,
    required String filePath,
    bool dvr = false,
  }) {
    final session = _ensureSession(realUrl);
    // Un lecteur peut suivre la même URL, mais un second écrivain ne
    // doit jamais récupérer le fichier ou le résultat du premier.
    if ((dvr || session.dvr != null) &&
        (session.recordSink != null || session.openingRecording != null)) {
      return Future.value(false);
    }
    if (dvr) session.dvr = _DvrStream();
    if (session.recordSink != null) return Future.value(true);
    return session.openingRecording ??= _openRecording(session, filePath)
        .whenComplete(() {
      session.openingRecording = null;
      if (session.recordSink == null) session.dvr = null;
      _maybeCloseSession(session);
    });
  }

  Future<bool> _openRecording(_RelaySession session, String filePath) async {
    IOSink? opening;
    try {
      final File file = File(filePath);
      await file.parent.create(recursive: true);
      final sink = file.openWrite();
      opening = sink;
      // openWrite ouvre le fichier de manière asynchrone. Attendre son
      // ouverture avant de confirmer REC et avant de tirer le flux.
      unawaited(sink.done.then<void>((_) {}, onError: (Object _, StackTrace __) {
        if (identical(session.recordSink, sink)) {
          session.recordSink = null;
          session.dvr = null;
          session.recordPath = null;
          session.signalRecordingData(false);
          _maybeCloseSession(session);
        }
      }));
      await sink.addStream(const Stream<List<int>>.empty());
      if (session.closed) {
        await sink.close();
        return false;
      }
      session.recordSink = sink;
      // Si le lecteur est déjà branché, attendre la prochaine frontière
      // de paquet TS. Le premier octet d'un chunk HTTP n'est pas forcément
      // le premier octet d'un paquet.
      session.dvr?.skip = (188 - session.tsOffset) % 188;
      session.recordPath = filePath;
      session.recordBytes = 0;
      session.firstRecordedData = Completer<bool>();
      session.closeResult = RelayRecordingResult.stopped;
      session.automaticallyClosedSink = null;
      _ensureUpstream(session);
    } catch (e) {
      try { await opening?.close(); } catch (_) {}
      if (kDebugMode) debugPrint('[Relay] fichier indisponible (${e.runtimeType})');
      return false;
    }
    StructuredLogger.instance.info(
      domain: 'rec',
      event: 'relay.record_start',
      ctx: <String, Object?>{'filePath': filePath},
    );
    return true;
  }

  /// Arrête l'enregistrement de cette chaîne et renvoie le nombre
  /// d'octets écrits. La lecture, elle, continue (la session reste
  /// vivante tant que le lecteur est branché).
  Future<int> stopRecording(String realUrl) async {
    final _RelaySession? session = _sessions[realUrl];
    if (session == null) return 0;
    await session.openingRecording;
    if (session.recordSink == null) return 0;
    final IOSink sink = session.recordSink!;
    session.signalRecordingData(false);
    final int bytes = session.recordBytes;
    session.recordSink = null;
    session.dvr = null;
    final String? path = session.recordPath;
    session.recordPath = null;
    try {
      await sink.flush();
      await sink.close();
    } catch (_) {}
    StructuredLogger.instance.info(
      domain: 'rec',
      event: 'relay.record_stop',
      ctx: <String, Object?>{'filePath': path, 'bytes': bytes},
    );
    _maybeCloseSession(session);
    return bytes;
  }

  /// Octets déjà écrits pour la chaîne en cours d'enregistrement (0 si
  /// pas d'enregistrement). Utile pour afficher la taille en temps réel.
  int recordedBytes(String realUrl) => _sessions[realUrl]?.recordBytes ?? 0;

  // ---------------------------------------------------------------
  //  Serveur HTTP local
  // ---------------------------------------------------------------

  Future<void> _ensureServer() {
    return _binding ??= _bindServer().catchError((Object error) {
      _binding = null; // Le prochain démarrage peut retenter le bind.
      throw error;
    });
  }

  Future<void> _bindServer() async {
    // Port 0 = l'OS choisit un port libre. On le mémorise pour fabriquer
    // les URLs locales. Bind sur loopback uniquement (jamais exposé).
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _port = server.port;
    if (kDebugMode) debugPrint('[Relay] serveur local prêt sur 127.0.0.1:$_port');
    server.listen(_handleRequest, onError: (Object e) {
      if (kDebugMode) debugPrint('[Relay] erreur serveur: $e');
    });
  }

  Future<void> _handleRequest(HttpRequest req) async {
    // On n'accepte que /s?u=<token>. Tout le reste → 404.
    // `queryParameters` percent-décode déjà la valeur → on récupère
    // directement l'URL IPTV réelle.
    final String? realUrl = req.uri.queryParameters['u'];
    if (req.uri.path != '/s' || realUrl == null || realUrl.isEmpty) {
      req.response.statusCode = HttpStatus.notFound;
      await req.response.close();
      return;
    }

    final _RelaySession session = _ensureSession(realUrl);
    _ensureUpstream(session);

    final HttpResponse res = req.response;
    // En-têtes "live" : pas de longueur connue, pas de cache. On désactive
    // le buffering de sortie pour une latence minimale vers mpv.
    res.statusCode = HttpStatus.ok;
    res.headers.contentType = ContentType('video', 'mp2t');
    res.headers.set(HttpHeaders.cacheControlHeader, 'no-cache, no-store');
    res.bufferOutput = false;

    final _PlayerConsumer consumer = _PlayerConsumer(res);
    session.players.add(consumer);
    final segment = session.lastHlsSegment;
    if (segment != null) res.add(segment);

    // Quand mpv ferme la connexion (pause prolongée, zap, dispose), la
    // future `res.done` se résout (ou casse) → on détache le consommateur.
    res.done.then((_) => consumer.markClosed()).catchError(
        (Object _) => consumer.markClosed());

    if (kDebugMode) {
      debugPrint('[Relay] lecteur branché (${session.players.length}) '
          'sur ${_short(realUrl)}');
    }

    // On garde la requête ouverte tant que le client est là. Au départ
    // du client, on nettoie et on ferme éventuellement la session.
    try {
      await consumer.closed.future;
    } finally {
      session.players.remove(consumer);
      if (kDebugMode) {
        debugPrint('[Relay] lecteur parti (${session.players.length} restants)');
      }
      _maybeCloseSession(session);
    }
  }

  // ---------------------------------------------------------------
  //  Sessions & upstream
  // ---------------------------------------------------------------

  _RelaySession _ensureSession(String realUrl) {
    return _sessions.putIfAbsent(
      realUrl,
      () => _RelaySession(
        realUrl: realUrl,
        httpProxy: PlaybackNetworkSettings.instance.proxyForUrl(realUrl),
      ),
    );
  }

  /// Ouvre la connexion upstream de la session si elle n'est pas déjà
  /// active. Idempotent : appelé à la fois par la lecture et par REC.
  void _ensureUpstream(_RelaySession session) {
    if (session.upstreamActive) return;
    session.upstreamActive = true;
    _connectUpstream(session);
  }

  Future<void> _connectUpstream(_RelaySession session) async {
    final HttpClientResponse? resp =
        await _openUpstream(session, session.realUrl);
    if (session.closed) return;
    if (resp == null) {
      session.emptyStarts = 0;
      // Échec d'ouverture → on tente de reconnecter (avec back-off) tant
      // qu'il reste des consommateurs.
      _scheduleReconnect(session);
      return;
    }
    final redirectedTo = HlsSegmentReader.effectiveUri(Uri.parse(session.realUrl), resp);
    final type = resp.headers[HttpHeaders.contentTypeHeader]?.firstOrNull
        ?.split(';').first.trim().toLowerCase() ?? '';
    final knownHls = isHlsPlaylist(session.realUrl) || isHlsPlaylist(redirectedTo.toString()) ||
        type.endsWith('mpegurl');
    if (knownHls || (!kNovaDvrLab && session.dvr == null)) {
      _attachUpstreamListener(session, resp, body: resp, hls: knownHls);
      return;
    }
    // Une URL Xtream opaque peut servir un manifeste en text/plain ou
    // application/octet-stream. Son contenu décide, sans seconde requête.
    final input = StreamIterator<List<int>>(
      resp.timeout(Duration(seconds: session.dvr == null ? 15 : 8)),
    );
    final chunks = <List<int>>[];
    const marker = [35, 69, 88, 84, 77, 51, 85]; // #EXTM3U
    const bomMarker = [239, 187, 191, ...marker];
    List<int>? expected;
    bool? isManifest;
    int offset = 0;
    try {
      while (isManifest == null && await input.moveNext()) {
        final bytes = input.current;
        chunks.add(bytes);
        for (final byte in bytes) {
          expected ??= byte == 239 ? bomMarker : marker;
          if (byte != expected[offset]) {
            isManifest = false;
            break;
          }
          if (++offset == expected.length) {
            isManifest = true;
            break;
          }
        }
      }
    } catch (_) {
      await input.cancel();
      if (!session.closed) _scheduleReconnect(session);
      return;
    }
    if (session.closed) {
      await input.cancel();
      return;
    }
    Stream<List<int>> replay() async* {
      try {
        for (final chunk in chunks) { yield chunk; }
        while (await input.moveNext()) { yield input.current; }
      } catch (_) {
        if (!session.closed) rethrow;
      } finally {
        await input.cancel();
      }
    }
    _attachUpstreamListener(session, resp, body: replay(), hls: isManifest == true);
  }

  /// Ouvre (ou rouvre) la connexion HTTP vers le flux réel. Mêmes
  /// précautions que pour un téléchargement IPTV robuste : suivre les
  /// redirects Xtream, ne PAS décompresser (sinon octets cassés),
  /// User-Agent permissif.
  Future<HttpClientResponse?> _openUpstream(
    _RelaySession session,
    String url,
  ) async {
    try {
      try {
        session.client?.close(force: true);
      } catch (_) {}
      final timeout = Duration(seconds: session.dvr == null ? 30 : 6);
      session.client = HttpClient()
        ..connectionTimeout = timeout
        ..idleTimeout = const Duration(minutes: 10)
        ..autoUncompress = false
        // User-Agent configurable : certains serveurs IPTV n'autorisent le
        // vrai flux QU'AUX signatures de lecteurs connus (sinon ils servent
        // une pub/placeholder). Modifiable dans Réglages → Lecteur.
        ..userAgent = PlayerSettings.instance.userAgent;
      // Même route pour la lecture et REC, puis pour les segments HLS et
      // les reconnexions de cette session. Le lecteur reste sur 127.0.0.1.
      configurePlaybackProxy(session.client!, session.httpProxy);

      final HttpClientRequest cReq =
          await session.client!.getUrl(Uri.parse(url));
      cReq.followRedirects = true;
      cReq.maxRedirects = 8;
      cReq.headers.set(HttpHeaders.acceptHeader, '*/*');

      // connectionTimeout couvre la connexion TCP, pas un serveur qui accepte
      // la socket et ne renvoie jamais ses en-têtes.
      final HttpClientResponse cResp =
          await cReq.close().timeout(timeout);
      if (cResp.statusCode != 200 && cResp.statusCode != 206) {
        if (session.dvr != null && isDvrAccessDenied(cResp.statusCode)) {
          _closeSession(session, result: RelayRecordingResult.unsupported);
          return null;
        }
        if (kDebugMode) {
          debugPrint('[Relay] HTTP ${cResp.statusCode} sur ${_short(url)}');
        }
        try {
          session.client?.close(force: true);
        } catch (_) {}
        return null;
      }
      return cResp;
    } catch (e) {
      session.client?.close(force: true);
      if (kDebugMode) debugPrint('[Relay] ouverture refusée (${e.runtimeType})');
      return null;
    }
  }

  void _attachUpstreamListener(
    _RelaySession session,
    HttpClientResponse resp, {
    required Stream<List<int>> body,
    required bool hls,
  }) {
    if (hls) {
      // Conserver ce lecteur à chaque tentative : son compteur de séquence
      // saute les segments déjà enregistrés de la fenêtre glissante.
      final reader = session.hls ??= HlsSegmentReader(
        dvrActive: () => session.dvr != null,
      );
      session.sub = reader.read(session.client!, Uri.parse(session.realUrl), resp, initialBody: body)
          .asyncMap<List<int>>((segment) async {
          // Une ouverture native tardive peut encore lire le segment courant.
          session.lastHlsSegment = segment;
          _fanout(session, segment, hls: true);
          final sink = session.recordSink;
          if (sink != null) {
            try {
              await sink.flush();
            } on IOException {
              if (identical(session.recordSink, sink)) {
                session.recordSink = null;
                session.recordPath = null;
                session.dvr = null;
              }
              _maybeCloseSession(session);
            }
          }
          return segment;
        }).listen(
        null,
        onError: (Object error, StackTrace stack) {
          session.sub = null;
          if (error is FormatException) {
            _closeSession(session, result: RelayRecordingResult.unsupported);
          } else {
            unawaited(_scheduleReconnect(session));
          }
        },
        onDone: () {
          session.closeResult = session.receivedData
              ? RelayRecordingResult.completed : RelayRecordingResult.sourceUnavailable;
          _closeSession(session);
        },
        cancelOnError: true,
      );
      return;
    }
    // idleTimeout de HttpClient concerne les connexions inactives du pool.
    // Borner aussi le silence du corps d'une réponse déjà ouverte.
    // Le flux DVR est déjà surveillé à 8 s par le détecteur de contenu.
    // Deux délais identiques pourraient annuler sa lecture deux fois.
    session.sub = body.timeout(const Duration(seconds: 30)).listen(
      (List<int> chunk) => _fanout(session, chunk),
      onError: (Object e, StackTrace s) {
        session.emptyStarts = 0;
        if (kDebugMode) debugPrint('[Relay] lecture interrompue (${e.runtimeType})');
        _scheduleReconnect(session);
      },
      onDone: () {
        if (!session.receivedData && ++session.emptyStarts >= _kMaxEmptyStarts) {
          StructuredLogger.instance.warn(
            domain: 'rec',
            event: 'relay.empty_source',
            ctx: <String, Object?>{'attempts': session.emptyStarts},
          );
          _closeSession(session, result: RelayRecordingResult.sourceUnavailable);
          return;
        }
        if (kDebugMode) {
          debugPrint('[Relay] upstream fermé par le serveur, reconnexion');
        }
        _scheduleReconnect(session);
      },
      cancelOnError: true,
    );
  }

  /// Recopie un paquet vers TOUS les consommateurs : le(s) lecteur(s) et
  /// le fichier d'enregistrement s'il est actif.
  void _fanout(_RelaySession session, List<int> chunk, {bool hls = false}) {
    if (chunk.isEmpty || session.closed) return;
    if (!hls) session.tsOffset = (session.tsOffset + chunk.length) % 188;
    final dvr = session.recordSink == null ? null : session.dvr;
    List<int> media = chunk;
    if (dvr != null) {
      try {
        media = dvr.packets(chunk, hls: hls);
      } on FormatException {
        _closeSession(session, result: RelayRecordingResult.unsupported);
        return;
      }
    }
    // Une source qui envoie un fragment puis se déconnecte à chaque
    // tentative doit épuiser le budget, même si HTTP répond 200.
    if (media.isNotEmpty) {
      session.receivedData = true;
      if (dvr == null || dvr.stable) session.reconnectFailures = 0;
    }
    // Lecteurs : on écrit, on retire ceux dont la socket est morte.
    final List<_PlayerConsumer> dead = <_PlayerConsumer>[];
    for (final _PlayerConsumer c in session.players) {
      if (c.isClosed) {
        dead.add(c);
        continue;
      }
      try {
        c.res.add(chunk);
      } catch (_) {
        c.markClosed();
        dead.add(c);
      }
    }
    for (final _PlayerConsumer c in dead) {
      session.players.remove(c);
    }

    // Enregistrement : mêmes octets, écrits dans le fichier.
    final IOSink? sink = session.recordSink;
    if (sink != null && media.isNotEmpty) {
      try {
        sink.add(media);
        session.recordBytes += media.length;
        session.signalRecordingData(true);
      } catch (e) {
        // Erreur disque (plein, carte éjectée) → on coupe l'enregistrement
        // mais on NE casse PAS la lecture.
        if (kDebugMode) debugPrint('[Relay] écriture disque KO: $e');
        session.recordSink = null;
        session.recordPath = null;
        session.dvr = null;
        try {
          unawaited(sink.close().then<void>((_) {}, onError: (Object _, StackTrace __) {}));
        } catch (_) {}
      }
    }
  }

  /// Reconnexion upstream avec back-off, tant qu'il reste des
  /// consommateurs et qu'on n'a pas trop échoué d'affilée.
  Future<void> _scheduleReconnect(_RelaySession session) async {
    if (session.closed || session.retryTimer != null) return;
    // Plus personne n'écoute → inutile de reconnecter.
    if (!session.hasConsumers) {
      _maybeCloseSession(session);
      return;
    }
    session.client?.close(force: true);
    try {
      await session.sub?.cancel();
    } catch (_) {}
    session.sub = null;
    if (session.closed) return;

    session.tsOffset = 0;
    final dvr = session.dvr;
    dvr?.disconnected();
    session.reconnectFailures++;
    if (session.reconnectFailures > (dvr == null ? _kMaxReconnectFailures : 3)) {
      if (kDebugMode) {
        debugPrint('[Relay] serveur injoignable, abandon ${_short(session.realUrl)}');
      }
      StructuredLogger.instance.warn(
        domain: 'rec',
        event: 'relay.upstream_dead',
        ctx: <String, Object?>{'failures': session.reconnectFailures},
      );
      _closeSession(session, result: RelayRecordingResult.sourceUnavailable);
      return;
    }

    // Trois reprises DVR au maximum, après 0,5 s, 1 s puis 2 s.
    final wait = dvr == null
        ? Duration(seconds: (2 * session.reconnectFailures).clamp(2, 16))
        : Duration(milliseconds: 500 << (session.reconnectFailures - 1));
    session.retryTimer = Timer(wait, () {
      session.retryTimer = null;
      if (!session.closed) unawaited(_connectUpstream(session));
    });
  }

  /// Ferme la session si plus aucun consommateur (ni lecteur ni REC).
  void _maybeCloseSession(_RelaySession session) {
    if (session.hasConsumers) return;
    _closeSession(session);
  }

  void _closeSession(_RelaySession session, {RelayRecordingResult? result}) {
    // Une ancienne réponse locale peut se terminer après le démarrage
    // d'une nouvelle session sur la même URL.
    if (session.closed) return;
    session.closed = true;
    if (result != null) session.closeResult = result;
    // Conserver le motif ZUNO quand la route configurée est indisponible.
    // Ne jamais réessayer hors du proxy, même au réveil.
    if (session.httpProxy != null &&
        session.closeResult == RelayRecordingResult.sourceUnavailable) {
      session.closeResult = RelayRecordingResult.proxyStreamUnavailable;
    }
    session.signalRecordingData(false);
    session.hls?.close();
    session.lastHlsSegment = null;
    session.retryTimer?.cancel();
    session.retryTimer = null;
    try {
      unawaited(session.sub?.cancel().catchError((Object _) {}));
    } catch (_) {}
    session.sub = null;
    try {
      session.client?.close(force: true);
    } catch (_) {}
    session.client = null;
    // On ferme les réponses des lecteurs encore branchés : mpv reçoit
    // une fin de flux (EOF) et peut afficher une erreur au lieu de
    // rester figé indéfiniment sur une session morte.
    for (final _PlayerConsumer c in List<_PlayerConsumer>.from(session.players)) {
      try {
        unawaited(c.res.close().then<void>((_) {}, onError: (Object _, StackTrace __) {}));
      } catch (_) {}
      c.markClosed();
    }
    session.players.clear();
    // Si un enregistrement traînait encore, on le ferme proprement.
    final IOSink? sink = session.recordSink;
    session.recordSink = null;
    session.automaticallyClosedSink = sink;
    if (sink != null) {
      try {
        unawaited(sink.close().then<void>((_) {}, onError: (Object _, StackTrace __) {}));
      } catch (_) {}
    }
    session.upstreamActive = false;
    _sessions.remove(session.realUrl);
    if (kDebugMode) {
      debugPrint('[Relay] session fermée ${_short(session.realUrl)} '
          '(${_sessions.length} restantes)');
    }
  }

  String _short(String url) => Uri.tryParse(url)?.host ?? '?';
}

/// État lié au fichier, jamais partagé entre deux enregistrements.
class _DvrStream {
  final _continuity = Stopwatch();
  List<int> _tail = const [];
  int skip = 0;
  bool? _hls;

  // Un paquet isolé ne constitue pas une reprise durable.
  bool get stable => _continuity.elapsed >= const Duration(seconds: 8);

  void disconnected() {
    // Le début de la nouvelle réponse ne complète pas le paquet interrompu.
    _tail = const [];
    skip = 0;
    _continuity
      ..stop()
      ..reset();
  }

  List<int> packets(List<int> chunk, {required bool hls}) {
    if ((_hls ??= hls) != hls) {
      throw const FormatException('Le type du flux a changé');
    }
    if (skip > 0) {
      if (skip >= chunk.length) {
        skip -= chunk.length;
        return const [];
      }
      chunk = chunk.sublist(skip);
      skip = 0;
    }
    if (_tail.isNotEmpty) {
      final joined = Uint8List(_tail.length + chunk.length)
        ..setAll(0, _tail)
        ..setAll(_tail.length, chunk);
      chunk = joined;
    }
    final length = chunk.length - chunk.length % 188;
    for (int i = 0; i < length; i += 188) {
      if (chunk[i] != 0x47 || (chunk[i + 3] & 0xc0) != 0) {
        throw const FormatException('TS incompatible ou protégé');
      }
    }
    if (length > 0 && !_continuity.isRunning) _continuity.start();
    if (length == chunk.length) {
      _tail = const [];
      return chunk;
    }
    if (hls) throw const FormatException('Segment incomplet');
    _tail = chunk.sublist(length);
    return chunk is Uint8List
        ? Uint8List.sublistView(chunk, 0, length)
        : chunk.sublist(0, length);
  }
}

/// Un lecteur branché sur une session (la réponse HTTP locale vers mpv).
class _PlayerConsumer {
  _PlayerConsumer(this.res);
  final HttpResponse res;
  final Completer<void> closed = Completer<void>();
  bool isClosed = false;

  void markClosed() {
    if (isClosed) return;
    isClosed = true;
    if (!closed.isCompleted) closed.complete();
  }
}

/// État d'une chaîne tirée une seule fois et distribuée.
class _RelaySession {
  _RelaySession({required this.realUrl, Map<String, Object?>? httpProxy})
      : httpProxy = httpProxy == null
            ? null
            : Map<String, Object?>.unmodifiable(httpProxy);
  final String realUrl;
  final Map<String, Object?>? httpProxy;

  HttpClient? client;
  StreamSubscription<List<int>>? sub;
  bool upstreamActive = false;
  bool closed = false;
  Timer? retryTimer;
  Future<bool>? openingRecording;
  int reconnectFailures = 0;
  int emptyStarts = 0;
  int tsOffset = 0;
  _DvrStream? dvr;
  bool receivedData = false;
  HlsSegmentReader? hls;
  List<int>? lastHlsSegment;
  RelayRecordingResult closeResult = RelayRecordingResult.stopped;
  IOSink? automaticallyClosedSink;
  Completer<bool>? firstRecordedData;

  void signalRecordingData(bool received) {
    final signal = firstRecordedData;
    if (signal != null && !signal.isCompleted) signal.complete(received);
  }

  /// Lecteurs branchés (mpv). En pratique 0 ou 1, mais on supporte
  /// plusieurs (mpv ouvre parfois une connexion de sonde + une de
  /// lecture). Tous reçoivent les mêmes octets.
  final List<_PlayerConsumer> players = <_PlayerConsumer>[];

  /// Destination d'enregistrement (null = pas d'enregistrement en cours).
  IOSink? recordSink;
  String? recordPath;
  int recordBytes = 0;

  /// Vrai tant qu'au moins un consommateur (lecteur ou enregistrement)
  /// a besoin de l'upstream.
  bool get hasConsumers =>
      players.isNotEmpty || recordSink != null || openingRecording != null;
}
