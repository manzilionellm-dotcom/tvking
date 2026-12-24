# Vérifier la télémétrie de lecture NovaTube MAX TV

La base de validation est `release/novatube-max-tv-1.0.12-1795880018`
(`01fbb08`). Les tests exercent les sources Dart. L'archive DVR 1.0.15
contient un APK et un correctif de calendrier qui dépend de sources
intermédiaires absentes de cette recette. Ces tests ne certifient ni la
composition de cet APK ni les appareils installés.

## Contrat de mesure

- Le signal authentifié existant `/api/novatube4k/panel` reste limité à un
  envoi toutes les cinq minutes. Il exige un état Atlas accessible.
- Après au moins dix secondes observées en direct local, `quality` est le
  pourcentage arrondi des durées en lecture, selon la règle historique de
  grâce de trois secondes pour une attente courte. Un blocage observé sur
  toute la période donne réellement 0. Le libellé `channel` et le pourcentage
  sont transmis ensemble. Un libellé vide, trop long, évoquant un identifiant
  ou une adresse empêche l'envoi de la paire.
- Pause, arrière-plan et Cast suspendent le comptage. Le zap et la sortie
  du lecteur abandonnent la fenêtre en mémoire. Il n'y a ni conservation du
  titre sur disque par ce compteur, ni nouveau minuteur, ni rejeu hors ligne.
- Une réponse HTTP 200 doit confirmer `ok` et `telemetry_ok` pour la même
  application et le même appareil. Un échec conserve la mesure pour le
  prochain signal de la même fenêtre. Un accusé tardif ne peut effacer les
  nouvelles observations.
- Une chaîne regardée brièvement ou une session terminée avant le prochain
  signal peut rester sans mesure. Les réécritures de la présence côté serveur
  doivent aussi être évaluées pour mesurer la couverture. Aucun de ces tests
  ne prouve une couverture de parc.

## Tests sans service distant

Depuis `android-app`, avec Flutter 3.47.7 et les dépendances en cache, lancer

```sh
flutter pub get --offline
flutter test --no-pub --dart-define=NOVATUBE_TV=true -r expanded \
  test/novatube_tv/novatube_atlas_test.dart \
  test/novatube_tv/max_pairing_test.dart \
  test/features/subscription/playback_health_test.dart \
  test/novatube_tv/novatube_telemetry_test.dart
```

Le test HTTP remplace le client par un double local. Pour valider
l'assemblage, appliquer dans une copie jetable les correctifs de la première
étape de préparation de `novatube-max-tv-release-112.yml` et contrôler
`ci/novatube_tv/max-aab-ui.sha256` à l'étape indiquée dans cette recette.

Sur TV de test, utiliser exclusivement un environnement isolé et un
flux autorisé. Vérifier la pause, la veille, le Cast, le changement de
chaîne et la reprise réseau. Contrôler que la présence est confirmée,
puis qu'une relecture de l'état ne supprime pas la mesure côté Atlas.
Ne consigner que les durées, intervalles, résultats et effectifs agrégés.

## Retour arrière

Annuler ce commit sur une branche de test puis rejouer les contrôles de la
version de référence. Aucun changement de schéma, de licence, de liste ou de
préférence n'est nécessaire.
