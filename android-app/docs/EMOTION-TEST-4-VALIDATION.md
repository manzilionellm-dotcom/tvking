# Emotion TV essai 4 — journal de validation

Base : PR #305, tête de départ `51b79b2`. Témoin livré au départ : essai 3, commit `efc04c3`,
run `48788916760`, code 7, SHA-256 `910f3d5655b65da80b3cc82c3e02a3e63121f8568333d690057d30431a85d843`.
État du témoin : téléphone 23/24 (`07-playback-episode` en échec), TV 15/16 et trois cas non
exécutés (image Android TV sans root).

## APK livré

| | |
|---|---|
| Fichier | `Emotion-TV-Test-4.apk` — « Emotion TV (test 4) » |
| Package | `com.manzilionellm.tvking.emotionreview3` (même scope Atlas que l'essai 3) |
| Version | `0.4.0-emotion-test.4`, code 8 |
| Commit | `19c173fa8ed0b5ab50da56c6bfffa1d18147b067` |
| Build | run GitHub `48908087945`, artefact `16588195875` (archive SHA-256 `25b1df8d…4f9a`) |
| Taille | 199 188 374 octets, ARMv7 / ARM64 / x86_64 |
| SHA-256 | `afdbda83cc8fd5eb50b4a239b4a10022aac5e327488013e16fe9ca6c2dd0a9cd` |
| Signature | clé de débogage du runner (certificat `0a12f1f2…9104`), aucune clé de production |
| Tests Flutter | 90 réussis, 0 échec |

Chaque build CI signe avec une clé de débogage neuve : l'essai 4 ne s'installe pas par-dessus
l'essai 3 (même package). Désinstaller l'essai 3 d'abord ; l'essai 4 cohabite avec 7 MOTION et
l'essai 2 (`emotionreview2`).

Livraison privée : déploiement Vercel `dpl_4dZ7aUEJzUHfw8EwWhmWCvpU25w5` (projet `emotiontv`,
Preview, protégé). Le build Vercel a vérifié l'empreinte de l'archive, celle de l'APK, l'intégrité
ZIP, les trois ABI et `build.json` (commit, run, version). `release.json` et `sha256.txt` servis par
le déploiement ont été relus. Lien de partage valable 23 h. La variable de source temporaire a été
vidée après la livraison.

## Ce qui change dans l'essai 4

| Demande | Patch | Effet |
|---|---|---|
| Ouverture animée | `opening-mascot.patch` | ≈ 2 s : apparition, clin d'œil, antennes ambre, voile qui s'efface sur Chaînes construit dessous. Logo fixe bref hors ligne ou en mouvement réduit, compté en images produites. Filet à 3 s. Jamais rejouée dans le même processus. Plus de second écran de logo après l'ouverture. Fond natif sombre. |
| Chaînes en paysage | `channels-screen.patch` | `emotionChannelsWide(taille, tv)` décide du gabarit ; `isTvFor` ne sert plus qu'à la télécommande. TV et téléphone en paysage : 22/27/51 avec vrai aperçu. |
| Chaînes en portrait | `channels-screen.patch` | Bande de groupes + « Tous les groupes », aperçu repliable, liste : un seul écran. Onglets lisibles à 320 dp. |
| Télécommande | `remote-focus.patch` | Une ligne détruite ne retire plus le focus de celle qui la remplace ; Haut/Bas parcourent les groupes ; liste vide : focus sur « Ajouter une liste ». |
| Dock en paysage | `cinema-home.patch` | Dock masqué en paysage ; Accueil compact. |
| Import partagé | `import-background.patch` | Une seule session d'import pour Chaînes et le bandeau ; aucun « Ajouter une liste » pendant un import ; l'ancienne liste reste jusqu'au remplacement (transaction). |
| Fonds | `tmdb-backdrops.patch` | Repli neutre ; les deux illustrations générées sont retirées de l'APK. |

## Émulateurs (preuves copiées dans les journaux des jobs)

### Téléphone — APK livré (run `48908087945`, AVD API 30, 780 × 1688, 320 dpi)

28/28 cas réussis, dont :
- `02c` / `04d` / `04e` : vidéos de lancement (premier lancement, liste chargée, mouvement réduit) ;
- `04b` / `04c` : portrait 320 et 390 dp sur un seul écran ;
- `04f` : **rotation réelle** de l'AVD (verrou de rotation Android), les trois panneaux dans une même
  lecture UIAutomator, parts mesurées 0,22 / 0,27 / 0,51, sans dock ;
- `07-*` : lecture direct, film, épisode, sport, aperçu → plein écran → retour à la même ligne,
  erreur d'aperçu → Réessayer → autre chaîne ;
- `08` / `09` : verrou et erreur de stockage.

Mesures (même AVD, temps observés incluant ADB et UIAutomator) :

| Scénario | Essai 2 (témoin) | Essai 4 |
|---|---|---|
| Démarrage à vide (médiane de 3) | 9,97 s | 4,26 s |
| Import 4 entrées | 5,10 s | 2,22 s |
| Import 5 000 entrées | échec en 150 s | 5,91 s |
| Import 25 000 entrées | non mesuré (échoue dès 5 000) | 21,93 s |

### TV

Le job TV du build livré a atteint la limite de 45 minutes ; ses résultats n'ont pas été conservés.
Revérification de l'APK exact, sans reconstruction (workflow « vérifier un APK signé existant »,
run `48914363363`, limite 80 minutes ; « APK exact vérifié : 199188374 octets, SHA-256 afdbda83… ») :

- **TV** (Android TV API 36, 1920 × 1080) : **22/22** cas exécutés réussis, 3 non exécutables sur
  l'image officielle sans root (hors-ligne prouvé, verrou, stockage). Mesures : démarrage 4,45 s
  (témoin 13,53 s), import 4 : 3,39 s (5,43 s), 5 000 : 9,72 s (témoin en échec), 25 000 : 30,40 s.
- **Téléphone** : de nouveau **28/28**.

Run précédent `48907816592` (commit `50d1307`, même code TV à l'exception du minutage du logo fixe) :
21 cas réussis, dont ajout de liste à la télécommande, import, trois colonnes 22/27/51, vidéos de
lancement, aperçu → plein écran → retour au même focus, erreur d'aperçu → Réessayer → autre chaîne ;
1 échec `07-playback-sports` (preuve d'image : capture sans couleur pendant la lecture, passé dans
d'autres runs) ; 3 non exécutés (image Android TV sans root : hors-ligne prouvé, verrou, stockage).
Mesures TV : démarrage 4,70 s (témoin 36,27 s), import 4 : 4,25 s (5,81 s), 5 000 : 13,21 s
(témoin en échec), 25 000 : 50,04 s.

## Limites connues

- Vidéo en mouvement réduit : sur l'émulateur (rendu logiciel), la première image met ≈ 2 s à
  s'afficher ; le logo fixe n'apparaît pas sur l'enregistrement à ≈ 2 images/s. Logique couverte par
  les tests Flutter (`opening_test.dart`), à confirmer sur un appareil réel.
- Captures faites sur des émulateurs en anglais : les textes traduits par l'app y sont en anglais,
  les libellés propres à Emotion restent en français.

## Non effectué

- Comparaison IbPro Player : aucun APK IbPro autorisé disponible ; un téléchargement depuis une source
  non vérifiée est exclu. Pas de mesure comparée de résolution, cadence, première image, zapping ni
  coupures. Aucune promesse de 4K.
- Téléphone et téléviseur physiques : aucun appareil connecté. Émulateurs uniquement.
- TMDB réel : aucun jeton ni endpoint Preview confirmé ; l'APK est compilé sans endpoint (fond neutre).
  Le fond exact de la capture 3 n'a donc pas été récupéré.
- Captures 1, 2, 5 et 6 de la mission : non reçues.
