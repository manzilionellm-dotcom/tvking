import 'dart:async';

import '../../channels/domain/channel.dart';

// =========================================================
//  tv_zap.dart — Prochain index de chaîne (Haut / Bas)
// =========================================================
//  Pur calcul, sans lecteur : testable, et le même pour un appui
//  simple ou une touche maintenue. Le modulo de Dart, quand le
//  diviseur est positif, reste dans [0, length) — y compris si
//  on part de 0 et qu'on recule (0 + -1 → dernière chaîne).
// =========================================================

/// Index après un déplacement de [delta] chaînes (−1 = précédente).
/// Liste vide ou d'une seule chaîne : on ne bouge pas.
int tvNextZapIndex(int index, int delta, int length) {
  if (length <= 1) return index;
  return (index + delta) % length;
}

/// Deux variantes peuvent partager l’identifiant EPG. Classer la variante
/// affichée évite de reprendre une image adulte à partir du cache de cet id.
bool tvMayPreviewZapChannel(Channel channel) =>
    channel.isLive &&
    ChannelClassifier.classifyGenre(channel.name, channel.category) !=
        ChannelGenre.adult;

/// Une seule ouverture en attente. Relâcher la touche d’un appui bref peut
/// l’avancer. Les répétitions et les télécommandes sans relâchement reçu
/// gardent le délai commun.
class TvZapCommit<T extends Object> {
  Timer? _timer;
  T? _releaseKey;
  void Function()? _open;

  bool get isActive => _timer?.isActive ?? false;

  void arm(Duration delay, void Function() open, {T? releaseKey, bool commitNow = false}) {
    cancel();
    if (commitNow) {
      open();
      return;
    }
    _releaseKey = releaseKey;
    _open = open;
    _timer = Timer(delay, _commit);
  }

  bool release(T key) {
    if (key != _releaseKey || !isActive) return false;
    _commit();
    return true;
  }

  void forgetRelease() {
    _releaseKey = null;
  }

  void cancel() {
    _timer?.cancel();
    _timer = null;
    _releaseKey = null;
    _open = null;
  }

  void _commit() {
    final open = _open;
    cancel();
    open?.call();
  }
}
