/// Le menu DVR et la vue Android doivent utiliser la même décision à la
/// compilation. Le constructeur Play adaptatif ne passe pas ZUNO_DVR.
/// Une valeur explicite, y compris false, reste prioritaire pour les essais.
const bool kNovaDvrLab = bool.fromEnvironment(
  'ZUNO_DVR',
  defaultValue: bool.fromEnvironment('PLAY_BUILD') &&
      String.fromEnvironment('ZUNO_EDITION') == 'auto',
);
