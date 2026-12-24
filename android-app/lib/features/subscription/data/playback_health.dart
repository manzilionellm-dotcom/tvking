// =========================================================
//  playback_health.dart — Qualité de lecture, en pourcentage
// =========================================================
//  Demande du 13/11/2026 : dans le panel, voir pour chaque client
//  « son taux de connexion en % ».
//
//  CE QU'ON MESURE (et rien d'autre) : la part du temps où l'image
//  a vraiment joué, depuis le dernier signal envoyé au serveur.
//    100 % = aucune attente ; 80 % = un cinquième du temps passé à
//    charger ou à se reconnecter.
//  Ce n'est PAS un test de débit : on ne télécharge rien en plus,
//  on regarde seulement ce que le lecteur fait déjà.
//
//  RÈGLES
//   • Une attente de moins de 3 s ne compte pas : c'est le temps
//     normal d'ouverture d'une chaîne au zap.
//   • Moins de 10 s d'observation : pas de chiffre (null). Le panel
//     affiche alors « — », jamais un pourcentage inventé.
//   • Rien ne quitte la box à part ce nombre, dans le signal déjà
//     envoyé au serveur.
// =========================================================

/// Attente trop courte pour être un problème de connexion.
const int kPlaybackGraceMs = 3000;

/// Durée minimale d'observation avant de donner un pourcentage.
const int kPlaybackMinWindowMs = 10000;

enum _Phase { idle, playing, stalled }

/// Copie immuable des durées observées au départ d'un heartbeat.
/// Seul le pourcentage est transmis, les compteurs restent dans l'app.
class PlaybackSample {
  const PlaybackSample._(this._window, this._played, this._stalled);

  final Object _window;
  final int _played;
  final int _stalled;

  int get percent => ((_played * 100) / (_played + _stalled)).round();
}

class PlaybackHealth {
  PlaybackHealth({int Function()? clock})
      : _clock = clock ?? (() => _elapsed.elapsedMilliseconds);

  // Un changement de fuseau ou une remise à l'heure ne rallonge pas un gel.
  static final Stopwatch _elapsed = Stopwatch()..start();
  static final PlaybackHealth instance = PlaybackHealth();

  final int Function() _clock;

  _Phase _phase = _Phase.idle;
  int _since = 0;
  int _playMs = 0;
  int _stallMs = 0;
  bool _confirmedStall = false;
  Object _window = Object();

  /// Faux si le lecteur est fermé, en pause ou sorti du direct local.
  bool get observing => _phase != _Phase.idle;

  /// Un événement du lecteur n'implique pas que la lecture a repris.
  void observeLive({
    required bool local,
    required bool playing,
    required bool stalled,
  }) {
    if (!local || (!playing && !stalled)) {
      stop();
      return;
    }
    mark(stalled: stalled);
  }

  /// Le lecteur dit où il en est : [stalled] vrai = il charge, il se
  /// reconnecte ou il est en erreur ; faux = l'image joue.
  void mark({required bool stalled}) {
    final _Phase next = stalled ? _Phase.stalled : _Phase.playing;
    if (next == _phase) return;
    _close();
    _confirmedStall = false;
    _phase = next;
  }

  /// Le lecteur est fermé : on arrête de compter.
  void stop() {
    if (_phase == _Phase.idle) return;
    _close();
    _phase = _Phase.idle;
    _confirmedStall = false;
  }

  /// La nouvelle chaîne ne doit pas hériter du pourcentage de la précédente.
  void resetWindow() {
    _since = _clock();
    _window = Object();
    _playMs = 0;
    _stallMs = 0;
    _confirmedStall = false;
  }

  /// Un envoi trop tôt ou une panne HTTP ne consomme pas la mesure.
  PlaybackSample? snapshot() {
    _close(observing: true);
    if (_playMs + _stallMs < kPlaybackMinWindowMs) return null;
    return PlaybackSample._(_window, _playMs, _stallMs);
  }

  /// Retirer seulement le temps effectivement envoyé. Un accusé tardif ou
  /// dupliqué ne peut effacer les observations faites ensuite.
  void confirm(PlaybackSample sample) {
    if (!identical(sample._window, _window)) return;
    _playMs -= sample._played;
    _stallMs -= sample._stalled;
    _window = Object();
  }

  /// Compatibilité des lecteurs locaux qui consomment sans attente réseau.
  int? takePercent() {
    final sample = snapshot();
    if (sample != null) confirm(sample);
    return sample?.percent;
  }

  /// Range le temps écoulé dans la bonne case et repart de maintenant.
  void _close({bool observing = false}) {
    final int now = _clock();
    final int spent = now - _since;
    if (spent > 0) {
      if (_phase == _Phase.playing) {
        _playMs += spent;
      } else if (_phase == _Phase.stalled) {
        if (!_confirmedStall && spent < kPlaybackGraceMs) {
          // Un signal pendant l'attente ne termine pas le blocage. Différer
          // sa qualification plutôt que recréer une grâce à chaque ping.
          if (observing) return;
          _playMs += spent;
        } else {
          _confirmedStall = true;
          _stallMs += spent;
        }
      }
    }
    _since = now;
  }
}
