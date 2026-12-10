// =========================================================
//  subscription_state.dart — État de l'essai/abonnement
// =========================================================
//  Modèle commercial The Few (demande user) :
//    - 7 jours d'essai gratuit dès le 1er lancement
//    - Ensuite 5 €/an ou 9,90 € à vie, paiement sur
//      https://7themotion.com (PAS d'in-app purchase Google Play →
//      on évite la commission 30%)
//
//  Cette classe persiste UNIQUEMENT le timestamp du 1er lancement
//  via SharedPreferences. Tout le calcul (jours restants, etc.)
//  est dérivé localement — pas de backend pour V1.
//
//  Pour la V2 (gestion centralisée), on branchera DeviceIdentity
//  + un endpoint 7themotion.com qui retourne `{trialDays, paid, expiresAt}`
//  pour permettre la révocation et la prolongation à distance.
// =========================================================

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/app/novatube_tv_edition.dart';
import '../../device/data/device_identity.dart';
import '../domain/activation_pace.dart';
import '../domain/heartbeat_coalesce.dart';
import 'novatube_atlas.dart';
import 'subscription_backend.dart';

/// Résultat d'une synchro avec le Worker.
///
/// [busy] : une lecture est déjà en cours, on n'en lance pas une
/// deuxième (sinon les timeouts de 6–8 s s'empilent).
/// [offline] : le réseau n'a pas répondu. Le dernier statut RESTE.
/// [applied] : le serveur a répondu, l'écran peut se mettre à jour.
enum RemoteSyncOutcome { applied, offline, busy }

/// Durée de l'essai gratuit en jours.
const int kTrialDurationDays = 7;

/// URL du site marchand (paiement externe, modèle TiViMate).
const String kPurchaseUrl = 'https://7themotion.com';

enum SubscriptionStatus {
  /// L'user n'a jamais lancé l'app — premier boot.
  unknown,

  /// Essai en cours, il reste des jours.
  trialActive,

  /// Essai épuisé, achat requis.
  trialExpired,

  /// User a payé son abonnement (validé côté serveur).
  paid,

  /// L'admin a gelé ce client — l'app ne doit plus fonctionner.
  frozen,

  /// L'admin a banni ce client — fiche conservée mais bloquée.
  banned,
}

class SubscriptionState extends ChangeNotifier {
  SubscriptionState._();
  static final SubscriptionState instance = SubscriptionState._();

  static const String _kFirstLaunchKey = 'subscription.first_launch_ms';
  static const String _kPaidUntilKey = 'subscription.paid_until_ms';

  // ----- Durcissement sécurité (anti-fraude essai) -----
  //  _kBlockKey       : dernier verdict de BLOCAGE admin reçu du serveur
  //                     ('banned' / 'frozen' / ''). Mémorisé pour qu'un
  //                     compte banni/gelé NE PUISSE PAS esquiver en passant
  //                     hors-ligne (mode avion) — sans ce cache, le repli
  //                     local ignorait le bannissement.
  //  _kTrialUntilKey  : échéance ABSOLUE de l'essai (ms epoch) émise par le
  //                     serveur. Insensible à une remise à zéro du compteur
  //                     local, contrairement au simple « écoulé depuis
  //                     firstLaunch ».
  //  _kHwmKey         : « high-water mark » = plus grand timestamp jamais
  //                     observé. Anti-recul d'horloge : reculer la date du
  //                     téléphone ne rallonge plus l'essai.
  static const String _kBlockKey = 'subscription.block';
  static const String _kTrialUntilKey = 'subscription.trial_until_ms';
  static const String _kHwmKey = 'subscription.hwm_ms';

  /// Millisecondes dans un jour (évite un magic number répété).
  static const int _kDayMs = 24 * 60 * 60 * 1000;

  DateTime? _firstLaunchAt;
  DateTime? _paidUntil;
  bool _loaded = false;

  /// Cache local des garde-fous serveur (cf. clés ci-dessus).
  String _blockCache = '';
  int _trialUntilCache = 0;
  int _hwmMs = 0;

  /// « Maintenant » anti-recul : on ne fait jamais confiance à une horloge
  /// revenue en arrière par rapport au plus grand instant déjà observé.
  /// Empêche le contournement « je recule la date du téléphone ».
  int get _effectiveNowMs {
    final int n = DateTime.now().millisecondsSinceEpoch;
    return n > _hwmMs ? n : _hwmMs;
  }

  /// Snapshot du serveur (heartbeat + status). Reste `unknown` tant
  /// que la première sync n'a pas eu lieu. Une coupure APRÈS une
  /// réponse ne l'efface pas : on garde ce snapshot (voir [_absorb]).
  RemoteSubscriptionStatus _remote = RemoteSubscriptionStatus.unknown;

  /// Une seule lecture réseau à la fois. La veille et le bouton
  /// « Vérifier » ne doivent pas s'empiler. Un heartbeat arrivé
  /// pendant cette lecture (changement de chaîne) est renvoyé
  /// une fois à la fin, pas jeté.
  final HeartbeatCoalesce _net = HeartbeatCoalesce();

  bool get isLoaded => _loaded;
  DateTime? get firstLaunchAt => _firstLaunchAt;
  RemoteSubscriptionStatus get remote => _remote;

  /// Dernier motif lisible après une synchro : `offline`, `expired`,
  /// `frozen`, `banned`, ou null. L'écran d'activation l'affiche au
  /// lieu d'attendre en silence.
  String? syncHint;

  /// `true` si l'abonnement est À VIE (priorité au serveur). Permet à
  /// la carte d'afficher « Abonnement à vie » plutôt qu'une date.
  bool get isLifetime {
    if (_remote.exists && _remote.paid) return _remote.plan == 'lifetime';
    return false; // fallback local : pas d'info de plan
  }

  /// Date de fin de l'abonnement payant, ou `null` si à vie (ou pas
  /// d'info). PRIORITÉ au serveur (`paid_until`), repli sur le cache
  /// local. Utilisée par la carte pour afficher « expire le … ».
  DateTime? get paidUntil {
    if (_remote.exists && _remote.paid) {
      if (_remote.plan == 'lifetime') return null; // à vie → pas de date
      if (_remote.paidUntil > 0) {
        return DateTime.fromMillisecondsSinceEpoch(_remote.paidUntil);
      }
    }
    return _paidUntil;
  }

  /// Status calculé. PRIORITÉ AU SERVEUR si on a reçu une réponse
  /// fraîche du backend ; sinon on retombe sur le calcul local.
  ///
  ///  remote.banned   → status = banned
  ///  remote.frozen   → status = frozen
  ///  remote.paid     → status = paid
  ///  remote.expired  → status = trialExpired
  ///  remote.exists   → status = trialActive (jours restants côté serveur)
  ///  (sinon)         → calcul local sur firstLaunchAt
  SubscriptionStatus get status {
    if (!_loaded) return SubscriptionStatus.unknown;

    // ----- Source de vérité côté serveur (si dispo) -----
    if (_remote.exists) {
      if (_remote.banned) return SubscriptionStatus.banned;
      if (_remote.frozen) return SubscriptionStatus.frozen;
      if (_remote.paid) return SubscriptionStatus.paid;
      if (_remote.expired) return SubscriptionStatus.trialExpired;
      // Fiche enregistrée mais aucune licence ouverte : le statut distant
      // reste exact. Le droit d'utiliser le lecteur gratuit NovaTube est
      // séparé dans canUsePlayer ; il ne transforme pas ce statut en payé.
      if (_remote.pending) return SubscriptionStatus.unknown;
      return SubscriptionStatus.trialActive;
    }

    // ----- Fallback local (offline ou 1er boot avant heartbeat) -----
    final int nowMs = _effectiveNowMs;

    // 1) Blocage admin mis en cache : un compte banni/gelé ne doit PAS
    //    pouvoir esquiver le blocage simplement en passant hors-ligne.
    if (_blockCache == 'banned') return SubscriptionStatus.banned;
    if (_blockCache == 'frozen') return SubscriptionStatus.frozen;

    // 2) Abonnement payant connu (cache local, tolérance hors-ligne).
    if (_paidUntil != null && _paidUntil!.millisecondsSinceEpoch > nowMs) {
      return SubscriptionStatus.paid;
    }

    if (_firstLaunchAt == null) return SubscriptionStatus.unknown;

    // NovaTube TV : conserver l'état commercial du serveur sans inventer
    // d'essai hors ligne. Cet état ne limite plus le lecteur gratuit ;
    // canUsePlayer conserve seulement les blocages administratifs explicites.
    if (kNovatubeTv) {
      return _trialUntilCache > nowMs
          ? SubscriptionStatus.trialActive
          : (_trialUntilCache > 0
                ? SubscriptionStatus.trialExpired
                : SubscriptionStatus.unknown);
    }

    // 3) Essai : on privilégie l'échéance ABSOLUE émise par le serveur
    //    (insensible à une remise à zéro du compteur local) ; à défaut,
    //    repli sur « firstLaunch + durée d'essai ».
    final int deadline = _trialUntilCache > 0
        ? _trialUntilCache
        : _firstLaunchAt!.millisecondsSinceEpoch + kTrialDurationDays * _kDayMs;
    return nowMs < deadline
        ? SubscriptionStatus.trialActive
        : SubscriptionStatus.trialExpired;
  }

  /// Jours restants d'essai. Priorité serveur, fallback local.
  int get trialDaysRemaining {
    if (_remote.exists) return _remote.daysLeft;
    if (_firstLaunchAt == null) return kTrialDurationDays;
    final int nowMs = _effectiveNowMs;
    final int deadline = _trialUntilCache > 0
        ? _trialUntilCache
        : _firstLaunchAt!.millisecondsSinceEpoch + kTrialDurationDays * _kDayMs;
    final int remaining = ((deadline - nowMs) / _kDayMs).ceil();
    return remaining > 0 ? remaining : 0;
  }

  /// Vrai lorsqu'un blocage explicite interdit l'utilisation du lecteur.
  /// NovaTube est gratuit : un ancien essai expiré n'est plus un blocage.
  /// Les autres éditions conservent leur condition d'abonnement habituelle.
  bool get shouldBlockUser {
    final SubscriptionStatus s = status;
    return s == SubscriptionStatus.frozen ||
        s == SubscriptionStatus.banned ||
        (!kNovatubeTv && s == SubscriptionStatus.trialExpired);
  }

  /// Droit d'utiliser le lecteur, distinct de la licence connue par Atlas.
  /// Pour NovaTube, aucune activation ni connexion au panel n'est requise.
  /// On attend seulement les préférences locales pour ne pas ouvrir une
  /// liste avant d'avoir relu un éventuel blocage gelé/banni mémorisé.
  /// L'authentification de chaque source et sa disponibilité restent gérées
  /// par son importeur ; ce droit n'accorde aucun abonnement au fournisseur.
  bool get canUsePlayer => (!kNovatubeTv || _loaded) && !shouldBlockUser;

  /// Charge l'état depuis SharedPreferences. Si c'est le 1er
  /// lancement absolu, on écrit `firstLaunchAt = now()` pour
  /// démarrer le compte à rebours de l'essai (kTrialDurationDays).
  Future<void> initialize() async {
    if (_loaded) return;
    try {
      final SharedPreferences prefs = await SharedPreferences.getInstance();
      final int? firstMs = prefs.getInt(_kFirstLaunchKey);
      if (firstMs == null) {
        // Tout premier boot → on enregistre maintenant.
        final int nowMs = DateTime.now().millisecondsSinceEpoch;
        await prefs.setInt(_kFirstLaunchKey, nowMs);
        _firstLaunchAt = DateTime.fromMillisecondsSinceEpoch(nowMs);
      } else {
        _firstLaunchAt = DateTime.fromMillisecondsSinceEpoch(firstMs);
      }
      final int? paidMs = prefs.getInt(_kPaidUntilKey);
      if (paidMs != null) {
        _paidUntil = DateTime.fromMillisecondsSinceEpoch(paidMs);
      }
      // Garde-fous serveur mis en cache au boot précédent.
      _blockCache = prefs.getString(_kBlockKey) ?? '';
      _trialUntilCache = prefs.getInt(_kTrialUntilKey) ?? 0;
      _hwmMs = prefs.getInt(_kHwmKey) ?? 0;
      // Avance le high-water mark si l'horloge a légitimement progressé.
      final int nowMs = DateTime.now().millisecondsSinceEpoch;
      if (nowMs > _hwmMs) {
        _hwmMs = nowMs;
        await prefs.setInt(_kHwmKey, nowMs);
      }
    } catch (e) {
      if (kDebugMode) debugPrint('[Subscription] init failed: $e');
    }
    _loaded = true;
    notifyListeners();
  }

  /// Marque l'abonnement comme payé jusqu'à `until`. Appelé par
  /// la V2 quand on validera la licence côté serveur 7themotion.com.
  /// Pour V1, exposé pour les tests dev uniquement.
  Future<void> markPaidUntil(DateTime until) async {
    _paidUntil = until;
    final SharedPreferences prefs = await SharedPreferences.getInstance();
    await prefs.setInt(_kPaidUntilKey, until.millisecondsSinceEpoch);
    notifyListeners();
  }

  /// Reset pour debug (ne pas appeler en prod).
  @visibleForTesting
  Future<void> resetForTesting() async {
    final SharedPreferences prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kFirstLaunchKey);
    await prefs.remove(_kPaidUntilKey);
    _firstLaunchAt = null;
    _paidUntil = null;
    _remote = RemoteSubscriptionStatus.unknown;
    _blockCache = '';
    _trialUntilCache = 0;
    _hwmMs = 0;
    syncHint = null;
    _loaded = false;
    notifyListeners();
  }

  /// Synchronise avec le backend Cloudflare (HEARTBEAT : écriture).
  ///
  /// Étapes :
  ///   1. POST /api/heartbeat — déclare au serveur "je suis là".
  ///      Si nouveau, le serveur crée la fiche avec trial 7 j.
  ///      Sinon il met juste à jour last_seen_at.
  ///   2. Le résultat du heartbeat contient déjà le statut courant,
  ///      pas besoin d'un GET séparé.
  ///   3. On stocke en `_remote` et on notifie pour rebuild les UI.
  ///
  /// À appeler au boot, au bouton « Vérifier », à chaque chaîne
  /// ouverte, et au plus une fois par minute pendant l'attente
  /// d'activation. La veille rapide (1 s puis 2 s) passe par
  /// [refreshRemote] : lecture seule.
  ///
  /// Si le réseau est down, `_remote` N'EST PAS remplacé : le calcul
  /// garde le dernier statut (ou le trial local au tout premier boot).
  /// L'app reste utilisable hors-ligne, une chaîne en cours continue.
  Future<RemoteSyncOutcome> syncWithBackend() async {
    if (!_net.start()) return RemoteSyncOutcome.busy;
    try {
      final String mac = await DeviceIdentity.instance.mac;
      final RemoteStatusRead read = await SubscriptionBackend.heartbeat(mac);
      return await _absorb(read);
    } catch (e) {
      syncHint = 'offline';
      if (kDebugMode) debugPrint('[Subscription] syncWithBackend error: $e');
      notifyListeners();
      return RemoteSyncOutcome.offline;
    } finally {
      // La chaîne a pu changer pendant ce POST. Un seul renvoi,
      // qui lira NowPlaying au moment de partir.
      if (_net.finish()) unawaited(syncWithBackend());
    }
  }

  /// Relit le statut SANS heartbeat (le `last_seen_at` ne bouge pas).
  /// C'est la veille « le panel vient-il d'activer ? ». Même règle
  /// qu'au-dessus : un échec réseau ne change pas l'accès déjà ouvert.
  Future<RemoteSyncOutcome> refreshRemote() async {
    if (!_net.start(resend: false)) return RemoteSyncOutcome.busy;
    try {
      final String mac = await DeviceIdentity.instance.mac;
      final RemoteStatusRead read = await SubscriptionBackend.getStatus(mac);
      return await _absorb(read);
    } catch (e) {
      syncHint = 'offline';
      if (kDebugMode) debugPrint('[Subscription] refreshRemote error: $e');
      notifyListeners();
      return RemoteSyncOutcome.offline;
    } finally {
      // Un zap pendant la lecture de statut veut un heartbeat
      // (la réponse heartbeat contient aussi le statut).
      if (_net.finish()) unawaited(syncWithBackend());
    }
  }

  /// Applique une réponse. Si le serveur n'a pas été joint, on garde
  /// [_remote] tel quel (voir [keepLastStatusOnFailure]).
  Future<RemoteSyncOutcome> _absorb(RemoteStatusRead read) async {
    if (keepLastStatusOnFailure(reached: read.reached)) {
      if (syncHint != 'offline') {
        syncHint = 'offline';
        notifyListeners();
      }
      return RemoteSyncOutcome.offline;
    }
    final RemoteSubscriptionStatus snap = read.status;
    // Un conflit de clé ne confirme aucun changement de droit. NovaTube
    // reste gratuit, mais cette réponse non authentifiée ne peut pas lever
    // un blocage explicite déjà connu. Un vrai état authentifié efface le
    // code d'assistance dans readStatus et suit ensuite le chemin normal.
    if (kNovatubeTv &&
        snap.pending &&
        NovatubeAtlas.instance.recoveryCode.value != null &&
        shouldBlockUser) {
      syncHint = status == SubscriptionStatus.banned ? 'banned' : 'frozen';
      notifyListeners();
      return RemoteSyncOutcome.applied;
    }
    _remote = snap;
    if (!snap.exists && snap.status == 'unknown') {
      syncHint = 'offline';
    } else if (snap.banned) {
      syncHint = 'banned';
    } else if (snap.frozen) {
      syncHint = 'frozen';
    } else if (snap.expired) {
      syncHint = 'expired';
    } else {
      syncHint = null;
    }
    // Mémorise les garde-fous serveur pour le mode hors-ligne :
    //  - le verdict de blocage (banni/gelé) → ne pourra plus être esquivé
    //    en passant en mode avion ;
    //  - l'échéance absolue de l'essai → insensible à un effacement du
    //    compteur local ;
    //  - avance le high-water mark anti-recul d'horloge.
    if (snap.exists) {
      try {
        final SharedPreferences prefs = await SharedPreferences.getInstance();
        _blockCache = snap.banned ? 'banned' : (snap.frozen ? 'frozen' : '');
        await prefs.setString(_kBlockKey, _blockCache);
        if (snap.trialUntil > 0) {
          _trialUntilCache = snap.trialUntil;
          await prefs.setInt(_kTrialUntilKey, snap.trialUntil);
        }
        final int nowMs = DateTime.now().millisecondsSinceEpoch;
        if (nowMs > _hwmMs) {
          _hwmMs = nowMs;
          await prefs.setInt(_kHwmKey, nowMs);
        }
      } catch (e) {
        if (kDebugMode) debugPrint('[Subscription] cache local: $e');
      }
    }
    // Si le serveur dit 'paid', on persiste un fallback local
    // pour 7 jours (au cas où l'app passe offline ensuite, on
    // ne bloquera pas le user qui a déjà payé).
    if (snap.paid) {
      final DateTime fallback = DateTime.now().add(const Duration(days: 7));
      if (_paidUntil == null || fallback.isAfter(_paidUntil!)) {
        await markPaidUntil(fallback);
        return RemoteSyncOutcome.applied;
      }
    }
    notifyListeners();
    return RemoteSyncOutcome.applied;
  }
}
