// =========================================================
//  subscription_backend.dart — Client backend côté souscription
// =========================================================
//  Pendant Dart du couple :
//
//    POST /api/heartbeat            (app → worker)
//    GET  /api/status/:mac          (app → worker)
//
//  Ces routes sont PUBLIQUES (pas d'auth admin) : l'identifiant
//  est le MAC virtuel du device, comme pour /config/:mac.
//
//  Le serveur retourne {status, paid, days_left, expired, frozen,
//  banned, trial_until}. L'app utilise ces champs pour afficher
//  un écran de blocage si le client ne doit plus pouvoir utiliser
//  l'app (gelé par l'admin, banni, ou essai expiré sans paiement).
//
//  Fallback hors-ligne : si le serveur est inaccessible, l'app
//  retombe sur le trial local 10 j de SubscriptionState. Ça
//  évite de bloquer un user légitime quand son WiFi a un creux.
// =========================================================

import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart' show AppLifecycleState, WidgetsBinding;
import 'package:http/http.dart' as http;
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/app/app_platform.dart';
import '../../../core/app/build_info.dart';
import '../../../core/network/atlas_presence.dart';
import '../../../core/notifications/notification_service.dart' show NotificationService;
import '../../../core/support/atlas_support.dart';
import '../../device/data/device_secret.dart' show kDeviceSecretHeader;
import '../../panel_board/data/panel_board_flags.dart';
import '../../profiles/data/profile_repository.dart';
import '../../security/data/parental_controls.dart';
import '../../tv/data/zuno_pairing.dart' show ZunoPairing;
import '../../device/data/device_identity.dart';
import '../../playlists/domain/source_fingerprint.dart';
import 'source_privacy.dart';
import '../../channels/data/recently_watched_repository.dart';
import '../../playlists/data/playlist_repository.dart';
import '../../playlists/domain/playlist.dart';
import 'now_playing.dart';
import 'playback_health.dart';

/// URL du Worker Cloudflare — DOIT être le MÊME backend que celui
/// utilisé par le panneau admin (admin-panel, `VITE_API_BASE`), sinon
/// l'app lit un autre serveur que celui où le panel écrit les
/// activations/sources → « l'app ne se connecte pas avec le panel ».
///
/// Le domaine de production actuel est `api.zuno8k.com`. Les anciens
/// domaines ne répondent plus correctement ; conserver une seule constante
/// évite que le statut, le thème et le Cast interrogent des serveurs différents.
///
/// Surcharge possible AU BUILD, sans toucher au code, pour viser un autre
/// Worker (staging, second panel, test) :
///     flutter build apk --dart-define=BACKEND_URL=https://mon-worker.example
/// Sans ce define, la valeur par défaut ci-dessous s'applique (production).
/// `String.fromEnvironment` est résolu à la compilation : aucune lecture
/// d'environnement à l'exécution, aucun coût, et la constante reste `const`.
const String kSubscriptionBaseUrl = String.fromEnvironment(
  'BACKEND_URL',
  defaultValue: 'https://api.zuno8k.com',
);

/// Snapshot de l'état renvoyé par le serveur. Immuable.
@immutable
class RemoteSubscriptionStatus {
  const RemoteSubscriptionStatus({
    required this.exists,
    required this.status,
    required this.paid,
    required this.plan,
    required this.paidUntil,
    required this.daysLeft,
    required this.expired,
    required this.frozen,
    required this.banned,
    required this.trialUntil,
    this.sourceRev,
    this.revoked = const <String>[],
    this.resetAt = 0,
  });

  /// Heure (ms) de la dernière remise à neuf demandée depuis le panel
  /// (bouton « Réinitialiser la box », 06/10/2026). `0` = jamais, ou Worker
  /// pas encore mis à jour. Plus récent que la dernière appliquée → la box
  /// efface listes, chaînes, favoris, historique et guide, puis relit ses
  /// listes. Lue dans le statut : une box éteinte l'applique au réveil.
  final int resetAt;

  /// `true` si le serveur connaît ce MAC (= il a déjà fait un
  /// heartbeat). `false` la 1ère fois (création en cours).
  final bool exists;

  /// `'active'` | `'frozen'` | `'banned'` | `'unknown'`
  final String status;

  /// Abonnement payant valide.
  final bool paid;

  /// Type d'abonnement pour l'affichage :
  /// `'lifetime'` (à vie) | `'paid'`/`'1y'`/`'custom'` (durée limitée) |
  /// `'trial'` | `'expired'` | `'frozen'` | `'banned'` | `'unknown'`.
  final String plan;

  /// Fin de l'abonnement payant (ms epoch). `0` = aucune date connue
  /// (essai, ou abonnement à vie → voir `plan == 'lifetime'`).
  final int paidUntil;

  /// `true` si l'abonnement est à vie.
  bool get isLifetime => plan == 'lifetime';

  /// Jours d'essai restants (0 si épuisé ou inconnu).
  final int daysLeft;

  /// Essai épuisé ET non payé.
  final bool expired;

  /// Compte gelé par l'admin.
  final bool frozen;

  /// Compte banni par l'admin.
  final bool banned;

  /// Timestamp (ms epoch) d'expiration de l'essai.
  final int trialUntil;

  /// Horodatage (ms) de la source poussée par le panel.
  ///
  /// `null` = ce Worker ne l'envoie pas encore (ancien déploiement) :
  /// l'app relit alors la source à son rythme calme. `0` = aucune
  /// source assignée. Un nombre qui change = le revendeur vient de
  /// poser ou de modifier la liste : on télécharge les codes, et
  /// seulement dans ce cas.
  final int? sourceRev;

  /// Empreintes des listes que le panel a retirées. Vide si le
  /// Worker ne le dit pas. Jamais de mot de passe dedans.
  final List<String> revoked;

  /// True si le client a le droit d'utiliser l'app.
  bool get canUse => !banned && !frozen && (paid || !expired);

  /// True si on doit afficher un écran bloquant.
  bool get shouldBlock => banned || frozen || (expired && !paid);

  factory RemoteSubscriptionStatus.fromJson(Map<String, dynamic> json) {
    return RemoteSubscriptionStatus(
      exists: json['exists'] == true,
      status: (json['status'] as String?) ?? 'unknown',
      paid: json['paid'] == true,
      plan: (json['plan'] as String?) ?? 'unknown',
      paidUntil: (json['paid_until'] as num?)?.toInt() ?? 0,
      daysLeft: (json['days_left'] as num?)?.toInt() ?? 0,
      expired: json['expired'] == true,
      frozen: json['frozen'] == true,
      banned: json['banned'] == true,
      trialUntil: (json['trial_until'] as num?)?.toInt() ?? 0,
      // Absent chez un Worker pas encore mis à jour : on le distingue
      // d'un vrai « 0 » (aucune source) pour garder l'ancien rythme.
      sourceRev: json.containsKey('source_rev')
          ? (json['source_rev'] as num?)?.toInt() ?? 0
          : null,
      revoked: SourceFingerprint.revokedFromBody(json),
      resetAt: (json['reset_at'] as num?)?.toInt() ?? 0,
    );
  }

  /// État vide utilisé quand le serveur est inaccessible — l'app
  /// retombera sur le trial local pour la durée de l'incident.
  static const RemoteSubscriptionStatus unknown = RemoteSubscriptionStatus(
    exists: false,
    status: 'unknown',
    paid: false,
    plan: 'unknown',
    paidUntil: 0,
    daysLeft: 0,
    expired: false,
    frozen: false,
    banned: false,
    trialUntil: 0,
  );
}

/// Résultat d'une lecture réseau. [reached] est faux sur timeout,
/// DNS, ou HTTP différent de 200 : l'appelant DOIT garder le dernier
/// statut, il ne le remplace pas par « inconnu ».
class RemoteStatusRead {
  const RemoteStatusRead({required this.status, required this.reached});

  final RemoteSubscriptionStatus status;
  final bool reached;

  static const RemoteStatusRead offline = RemoteStatusRead(
    status: RemoteSubscriptionStatus.unknown,
    reached: false,
  );
}

abstract final class SubscriptionBackend {
  static final _sinceHeartbeat = Stopwatch()..start();

  static bool get _inApp => AppPlatform.isZuno &&
      AtlasSupport.instance.capable &&
      WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;

  static SharedPreferences? _noticePrefs;

  /// Même valeur par défaut que les annonces de service. Si le stockage
  /// est inaccessible ou sa valeur invalide, aucun message privé.
  @visibleForTesting
  static bool announcementsAllowed(SharedPreferences? prefs) {
    if (prefs == null) return false;
    final value = prefs.get(NotificationService.prefAnnouncements);
    return value == null || value == true;
  }

  static bool get _noticesAllowed => _inApp &&
      announcementsAllowed(_noticePrefs) &&
      panelNoticeFlag.value &&
      ProfileRepository.instance.isReady &&
      !ProfileRepository.instance.activeIsKids &&
      !ParentalControls.instance.kidsMode.value;

  /// Une lecture de statut habituelle devient occasionnellement un
  /// heartbeat. Un changement de chaîne vient déjà de le faire ? On attend.
  static bool get presenceDue => _inApp &&
      (AtlasPresence.instance.enabled || _noticesAllowed) &&
      _sinceHeartbeat.elapsed >= const Duration(minutes: 1);

  /// La preuve n'est jamais placée dans le corps ni sur une redirection.
  static Future<http.Response> postHeartbeat(
    Uri origin,
    Map<String, Object?> payload, {
    String? proof,
  }) async {
    if (proof != null && (!origin.isScheme('https') || origin.host.isEmpty ||
        origin.userInfo.isNotEmpty || origin.hasQuery || origin.hasFragment ||
        origin.path.length > 1)) {
      throw const FormatException();
    }
    final request = http.Request('POST', origin.resolve('/api/heartbeat'))
      ..followRedirects = false
      ..headers.addAll({
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        if (proof != null) kDeviceSecretHeader: proof,
      })
      ..bodyBytes = utf8.encode(jsonEncode(payload));
    final client = http.Client();
    try {
      return await client.send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 8));
    } finally {
      client.close();
    }
  }

  /// Corps JSON déjà décodé d'un heartbeat ou d'un statut réussi.
  /// La boîte noire s'en sert pour voir `blackbox_pull` (le panel
  /// demande le journal) sans ouvrir une deuxième veille.
  /// Reste null si personne n'écoute : le heartbeat ne change pas.
  static void Function(Map<String, dynamic> body)? onStatusBody;

  static void _notifyStatus(Map<String, dynamic> body) {
    try {
      // Ne transmettre le texte d'assistance à aucun autre observateur,
      // y compris si un ancien serveur l'ajoutait au statut générique.
      body.remove('support_message');
      onStatusBody?.call(body);
    } catch (_) {
      // Un auditeur ne doit jamais faire échouer le statut.
    }
  }

  /// Pingue le serveur : il crée la fiche du MAC s'il ne la connaît
  /// pas (trial 10 j auto), ou rafraîchit son `last_seen_at` sinon.
  /// Renvoie le statut courant. Timeout court (8 s) — pas question
  /// que l'app traîne au boot si le réseau est nase.
  ///
  /// Réservé au démarrage, au bouton « Vérifier » et à la présence
  /// (au plus une fois par minute pendant l'attente). La veille
  /// rapide passe par [getStatus], qui ne fait PAS d'écriture.
  static Future<RemoteStatusRead> heartbeat(
    String mac, {
    PlaybackHealth? playback,
  }) async {
    try {
      // Infos appareil → le panel recense chaque Android où l'app tourne
      // (même partagée via WhatsApp), avec son modèle + numéro de build.
      final Map<String, String> info = await DeviceIdentity.instance
          .deviceInfo();
      // ANDROID_ID brut (graine de la MAC) + version lisible de l'app : le
      // panel pro peut ainsi rechercher/vérifier par identifiant Android réel
      // et afficher la version installée.
      final String androidId = await DeviceIdentity.instance.androidId();
      final PackageInfo? app = await _packageInfo();
      final presence = AtlasPresence.instance;
      if (AtlasSupport.instance.capable) {
        try {
          await panelNoticeFlag.load();
          // La même instance reflète les changements effectués durant
          // le trajet HTTP. Revérifier les deux boutons avant le rendu.
          _noticePrefs = await SharedPreferences.getInstance();
        } catch (_) {
          _noticePrefs = null;
        }
      }
      final diagnostics = await presence.snapshot();
      final proof = _inApp ? ZunoPairing.instance.supportProofFor(mac) : null;
      final notices = proof != null && _noticesAllowed;
      final support = AtlasSupport.instance;
      final health = playback ?? PlaybackHealth.instance;
      final sample = health.snapshot();
      final Map<String, Object?> payload = <String, Object?>{
        'mac': mac,
        if (proof != null && presence.enabled) ...diagnostics,
        if (notices) ...support.requestFields,
        if (proof != null && !notices) 'support_capable': false,
        'model': info['model'] ?? '',
        'manufacturer': info['manufacturer'] ?? '',
        'android': info['release'] ?? '',
        'sdk': info['sdk'] ?? '',
        'build': info['build'] ?? '',
        // Matériel réel, indépendant du produit `platform` et de la capacité
        // Cast. Un ancien binaire sans ce champ reste explicitement inconnu.
        'deviceKind':
            const <String>{
              'android_tv',
              'fire_tv',
              'android_phone',
              'android_tablet',
            }.contains(info['deviceKind'])
            ? info['deviceKind']
            : 'unknown',
        'androidId': androidId,
        'appVersion': app?.version ?? '',
        // Seul le système connaît le paquet installé. La marque ou la
        // version ne suffisent pas à identifier une édition d'Atlas.
        if (app != null && app.packageName.isNotEmpty)
          'packageName': app.packageName,
        'appBuild': kBuildTs,
        // Chaîne en cours de visionnage (vide si rien) → panel « En ligne ».
        'channel': NowPlaying.instance.current,
        // Qualité de lecture depuis le dernier signal (0–100). Absente si
        // rien ne joue : le panel affiche « — », pas un chiffre inventé.
        if (sample != null) 'quality': sample.percent,
        // Namespace PRODUIT inchangé : mobile = 7 MOTION, tv = ZUNO.
        'platform': AppPlatform.id,
        // INVENTAIRE des sources réellement présentes sur l'appareil (celles
        // poussées par le panel ET celles que le client a ajoutées lui-même).
        // Sert au panel : « tout ce que le client a dans le ventre » pour mieux
        // l'aider. SANS mot de passe (vie privée) — serveur + identifiant
        // suffisent au diagnostic. Best-effort : ne casse jamais le heartbeat.
        'sources': _sourcesInventory(),
        // HISTORIQUE de visionnage (ids de chaînes, du + récent au + ancien) :
        // sauvegardé côté serveur → restauré sur une 2e box (cf. /api/history).
        'recent': _recentInventory(),
      };
      _sinceHeartbeat.reset();
      final elapsed = Stopwatch()..start();
      final resp = await postHeartbeat(
        Uri.parse(kSubscriptionBaseUrl), payload, proof: proof,
      );
      elapsed.stop();
      if (resp.statusCode != 200) {
        if (kDebugMode) {
          debugPrint('[Subscription] heartbeat HTTP ${resp.statusCode}');
        }
        return RemoteStatusRead.offline;
      }
      final Map<String, dynamic> body =
          jsonDecode(utf8.decode(resp.bodyBytes)) as Map<String, dynamic>;
      final status = RemoteSubscriptionStatus.fromJson(body);
      // Les anciens Workers répondent avec status sans le champ ok.
      // Ce succès confirme le heartbeat, pas la persistance analytique D1.
      if (body['ok'] != false && body['status'] is String) {
        if (sample != null) health.confirm(sample);
        presence.recordRoundTrip(diagnostics, elapsed.elapsedMilliseconds);
        if (notices && body['support_verified'] == true &&
            _noticesAllowed && ZunoPairing.instance.supportProofFor(mac) == proof) {
          support.receive(body, sentAck: payload['support_ack'] as String?);
        }
      }
      _notifyStatus(body);
      return RemoteStatusRead(
        status: status,
        reached: true,
      );
    } catch (e) {
      if (kDebugMode) debugPrint('[Subscription] heartbeat error: ${e.runtimeType}');
      return RemoteStatusRead.offline;
    }
  }

  /// Construit l'inventaire COMPACT des sources présentes sur l'appareil
  /// (max 5), pour que le panel voie « tout ce que le client a ». On NE
  /// transmet JAMAIS le mot de passe : type, nom, serveur, identifiant,
  /// nombre de chaînes et « active » suffisent à diagnostiquer. Tout est
  /// gardé dans un try/catch pour ne jamais faire échouer le heartbeat.
  static List<Map<String, Object?>> _sourcesInventory() {
    try {
      final List<Playlist> all = PlaylistRepository.instance.currentPlaylists;
      return all.take(5).map((Playlist p) {
        final bool xtream = p.type == PlaylistType.xtream;
        return <String, Object?>{
          'type': xtream ? 'xtream' : 'm3u',
          'name': p.name,
          // Hôte seulement. Une URL M3U contient souvent le mot de
          // passe dans le lien : on ne l'envoie pas.
          'server': heartbeatServerField(
            xtream: xtream,
            serverOrUrl: xtream ? (p.xtreamServer ?? '') : (p.m3uUrl ?? ''),
          ),
          'username': xtream ? (p.xtreamUsername ?? '') : '',
          'channels': p.channelCount,
          'active': p.isActive,
        };
      }).toList();
    } catch (_) {
      return const <Map<String, Object?>>[];
    }
  }

  /// Liste COMPACTE des chaînes récemment regardées (ids, max 50) à
  /// sauvegarder côté serveur pour la synchro multi-box. Best-effort.
  static List<String> _recentInventory() {
    try {
      return RecentlyWatchedRepository.instance.current.take(50).toList();
    } catch (_) {
      return const <String>[];
    }
  }

  /// Lit l'état courant du serveur sans toucher au `last_seen_at`.
  /// Utilisé par le `SubscriptionCard` pour rafraîchir l'UI sans
  /// déclencher un nouveau heartbeat (eg. après un pull-to-refresh).
  /// Lecture LÉGÈRE du statut (pas de `last_seen`, pas d'inventaire).
  /// C'est elle que la box interroge toutes les quelques secondes en
  /// attendant l'activation. Timeout 6 s. Un échec renvoie
  /// [RemoteStatusRead.offline] : l'état déjà connu reste en place.
  static Future<RemoteStatusRead> getStatus(String mac) async {
    try {
      final http.Response resp = await http
          .get(
            Uri.parse('$kSubscriptionBaseUrl/api/status/$mac'),
            headers: const <String, String>{'Accept': 'application/json'},
          )
          .timeout(const Duration(seconds: 6));
      if (resp.statusCode != 200) return RemoteStatusRead.offline;
      final Map<String, dynamic> body =
          jsonDecode(resp.body) as Map<String, dynamic>;
      _notifyStatus(body);
      return RemoteStatusRead(
        status: RemoteSubscriptionStatus.fromJson(body),
        reached: true,
      );
    } catch (e) {
      if (kDebugMode) debugPrint('[Subscription] getStatus error: ${e.runtimeType}');
      return RemoteStatusRead.offline;
    }
  }

  // Le plugin met lui-même en cache la réponse. Si le pont Android n'est
  // pas prêt, on le consultera de nouveau au prochain heartbeat.
  static Future<PackageInfo?> _packageInfo() async {
    try {
      return await PackageInfo.fromPlatform();
    } catch (_) {
      return null;
    }
  }
}
