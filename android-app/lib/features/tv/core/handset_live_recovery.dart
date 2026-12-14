/// Rejoins le direct seulement après un véritable arrêt de la lecture.
/// Une pause volontaire conserve la position jusqu'au prochain direct.
class HandsetLiveRecovery {
  static const minRebuffer = Duration(seconds: 5);
  static const retryInterval = Duration(seconds: 30);

  Duration? _bufferingSince;
  Duration? _lastAttempt;
  bool _wasPlaying = false;
  bool _keepPosition = false;

  void reset() {
    _bufferingSince = null;
    _lastAttempt = null;
    _wasPlaying = false;
    _keepPosition = false;
  }

  void keepDelayedPosition() {
    reset();
    _keepPosition = true;
  }

  bool observe({
    required Duration now,
    required bool live,
    required bool rendered,
    required bool buffering,
    required bool playing,
  }) {
    if (_keepPosition || !live || !rendered) {
      _bufferingSince = null;
      _wasPlaying = false;
      return false;
    }
    if (buffering) {
      if (_wasPlaying) _bufferingSince ??= now;
      return false;
    }
    if (!playing) return false;
    _wasPlaying = true;
    final start = _bufferingSince;
    _bufferingSince = null;
    if (start == null || now - start < minRebuffer) return false;
    final previous = _lastAttempt;
    if (previous != null && now - previous < retryInterval) return false;
    _lastAttempt = now;
    return true;
  }
}
