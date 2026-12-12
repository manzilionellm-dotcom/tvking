# Emotion TV essai 5 — journal de validation

Essai 5 = essai 4 (voir `EMOTION-TEST-4-VALIDATION.md`) + apparence de Chaînes rapprochée de la
capture de référence, après le retour du propriétaire (« la disposition correspond, pas l'apparence »).
Direction visuelle conservée : Ambre cinéma.

## APK livré

| | |
|---|---|
| Fichier | `Emotion-TV-Test-5.apk` — « Emotion TV (test 5) » |
| Package | `com.manzilionellm.tvking.emotionreview3` (même scope Atlas) |
| Version | `0.4.0-emotion-test.5`, code 9 |
| Commit | `c5477ec1bed19b4eea087879c173eba12ed81c65` |
| Build | run GitHub `48919718547`, artefact `16593286363` (archive SHA-256 `3b4c72e5…9655`) |
| Taille | 199 188 378 octets, ARMv7 / ARM64 / x86_64 |
| SHA-256 | `8f7822b8dfb530355b4a395667095d05352fed7d9416af7f983d619e27a6d570` |
| Signature | clé de débogage du runner (certificat `08536aaf…d39a`) |
| Tests Flutter | 90 réussis |

Désinstaller l'essai 4 (ou 3) avant : même package, signature de test différente.
Livraison privée : déploiement Vercel `dpl_BA15jm8yfDNKFfTCbheuSPrAbUFS` (Preview protégé) ; le build
Vercel a vérifié l'archive, l'APK, l'intégrité ZIP, les trois ABI et `build.json` ; `release.json`
relu ; variable de source temporaire vidée après la livraison.

## Ce qui change (`channels-look.patch`)

- Barre du haut : onglets texte « Accueil | Chaînes | Films | Séries » séparés par des traits,
  onglet courant en ambre, vrai champ de recherche sur écran large, mascotte à droite.
- Listes de groupes et de chaînes : lignes plates séparées par un filet fin, sans espace ; texte
  principal (corps 16 sur TV, 14 au toucher) ; groupe et chaîne choisis écrits en ambre ; focus
  télécommande ambre.
- Panneaux plus transparents (le fond d'Atlas/TMDB se verra derrière dès qu'il est branché).

## Émulateurs

- Téléphone (run `48919718547`) : **28/28**, dont la rotation réelle en paysage (verrou de rotation
  Android ; parts 0,22 / 0,27 / 0,51 dans une même lecture UIAutomator).
- TV (même run, job `150458484779`) : **22/22** + 3 non exécutables (image TV de production sans
  root : coupure réseau non prouvable, verrou et stockage non injectables). Trois panneaux
  0,22 / 0,27 / 0,51 sur 1920×1080, aperçu vidéo réel, retour du plein écran sur la même chaîne,
  lecture Direct / Film / Épisode / Sports prouvée par HTTP 200/206 et mire en mouvement.
  (Le build intermédiaire `d9f4643` avait eu un échec intermittent de preuve d'image sur
  `07-playback-episode`, réussi ici.)

## Mesures (émulateurs GitHub, pas de matériel physique)

| | Téléphone | TV |
|---|---|---|
| Démarrage à froid, médiane de 3 (référence 37fdf33) | 4,96 s (17,73 s) | 4,68 s (26,17 s) |
| Import 4 entrées (référence) | 2,27 s (5,31 s) | 3,39 s (5,95 s) |
| Import 5 000 entrées (la référence échoue) | 8,67 s | 12,75 s |
| Import 25 000 entrées | 34,06 s | 41,49 s |

La vitesse des émulateurs varie beaucoup d'un run à l'autre (la référence inchangée met 9 à 23 s à
démarrer sur téléphone selon le run). Sur l'ensemble des runs de cette PR avec le même import en
arrière-plan, 25 000 entrées prennent 18,5 à 35,2 s sur téléphone et 30,4 à 50,0 s sur TV ; l'essai 5
est dans cette plage. L'essai 5 ne touche pas au code d'import.

## Reste à faire pour coller à la capture

- Fond illustré et affiches de l'Accueil : brancher TMDB. Le service TMDB partagé est dans la PR
  Atlas #302 (non déployée). Il faut un Worker déployé avec ce code, les secrets
  `TMDB_READ_TOKEN` et `TMDB_COMMERCIAL_ENABLED` (selon l'autorisation TMDB), puis recompiler l'app
  avec `EMOTION_TMDB_PROXY` pointant vers `/api/home-cinema` de ce Worker.
