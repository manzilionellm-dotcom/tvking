# Emotion TV — essai Android et Android TV

Cette recette reprend le lecteur Play existant, base `37fdf3305c5de9d35e20fd6567df38008fc7a7ee`
et préparation épinglée à `8ea5a55075d8b5ad334643b780067c486a917f61`.
La branche de revue est `feature/emotion-tv-play-review`, PR brouillon #305.
Aucun merge, AAB, Play Store, panel ou domaine de production n'est publié par ce workflow.

## Identité du nouvel essai

- Nom : **Emotion TV (test 7)** ; version `0.4.0-emotion-test.7`, code 11.
- Package : `com.manzilionellm.tvking.emotionreview3` (même scope Atlas que l'essai 3),
  distinct de 7 MOTION et des essais 1/2. La signature de test change à chaque build CI :
  désinstaller l'essai précédent (3 à 6) avant d'installer l'essai 7.
- APK universel ARMv7, ARM64 et x86_64, Android 7+, lanceurs téléphone et Leanback.
- Signature de test créée dans le job CI ; aucune clé de production.
- La signature, l'identité, les trois architectures, le SHA-256 et la taille sont vérifiés dans le workflow.

## Ordre de préparation

Le workflow `.github/workflows/build-emotion-review.yml` est la recette exécutable.
Après préparation production-video, `prepare_novatube_video.py` et `free/prepare-sources.sh` :

1. `prepare-emotion-review.sh` : identité visuelle et assets locaux.
2. `emotion-startup/startup.patch`, puis `hardening.patch` : démarrage borné, réessai, reprise et verrou.
3. `tv-navigation.patch`, `cinema-remote.patch`, `catalogue-semantics.patch`, `source-form-remote.patch` : navigation, lecteur existant, saisie TV sans réouverture intempestive du clavier.
4. `import-performance.patch` : comptage EPG constant plutôt qu'un parcours complet par entrée.
5. `channels-screen.patch`, `cinema-home.patch` : Chaînes au lancement. La disposition large est séparée de la détection TV
   (`emotionChannelsWide`) : TV **et téléphone en paysage** affichent groupes / chaînes / aperçu à 22/27/51 % ;
   en portrait, sélecteur de groupe compact (bande + « Tous les groupes »), aperçu repliable et liste sur le même écran.
   Accueil cinéma secondaire sans groupes ; le dock du bas disparaît en paysage.
6. `tmdb-backdrops.patch` : client du service Atlas commun, ID/type explicites, repli local et crédits.
7. `import-background.patch` : import indépendant de la feuille de saisie et bandeau de progression ; le menu reste disponible.
   Le bandeau et Chaînes lisent la même session : pendant un import, aucun bouton n'invite à ajouter une liste,
   et le rafraîchissement d'une liste remplace ses chaînes en une seule transaction SQLite.
8. `opening-mascot.patch` : ouverture animée (≈ 2 s : apparition, clin d'œil, antennes ambre, transition vers Chaînes),
   logo fixe bref hors ligne ou en mouvement réduit, jamais rejouée au retour du plein écran. Les calques du clin d'œil
   sont dérivés de `mark.png` par `make_mascot_layers.py` (voir `assets/PROVENANCE.md`). Pendant l'ouverture, Chaînes
   se construit dessous : plus de second écran de logo (« Votre télé, vos listes ») pendant la lecture du réglage pub.
   `remote-focus.patch` : après un changement de groupe, la ligne détruite ne retire plus le nœud de focus de la ligne
   qui la remplace ; la télécommande entre de nouveau dans la liste (cas TV `07-preview-error-retry-and-change`).
   `channels-look.patch` : apparence proche de la capture de référence, en Ambre cinéma — onglets texte séparés par
   des traits, champ de recherche en largeur, lignes plates à filet fin, choix en ambre, panneaux plus transparents.
   `home-tiles.patch` : Accueil disposé comme la capture de référence — grandes tuiles carrées en une rangée (paysage,
   TV) avec Réglages et Actualiser à droite, grille de 3 colonnes en portrait ; Actualiser re-télécharge les listes
   actives via la session d'import partagée ; le bandeau garde la taille téléchargée (plus de « 0.0 Mo ») ; le bouton
   de rattrapage s'appelle « Rattraper ».
   `landscape-featured.patch` : comme IBO Pro Player (décision du propriétaire, 12/12/2026) — paysage seul sur
   téléphone (manifeste `sensorLandscape` + `app_orientations.dart`, y compris en sortant du lecteur) ; fond et fiche
   d'un film de la liste de l'utilisateur (Xtream `get_vod_info` : image, date, genre, durée, note sur 10) sur
   l'Accueil et derrière Chaînes ; RAM lue par l'activité (`getMemoryInfo`), donc plus de liste coupée à 25 000 ;
   télécommande posée sur la première tuile en revenant à l'Accueil ; toucher l'aperçu ouvre le plein écran.
   `launch-identity.patch` (essai 8, demandes du propriétaire du 12/12/2026) — nouveau logo fourni partout
   (`mark.png`, `wordmark.png`, icône du téléphone et bannière TV séparées) ; ouverture sur bleu nuit uni, logo
   exactement centré, slogan « Press Play. Feel at Home. », lueur turquoise le long du sourire jusqu'au triangle
   Lecture (une fois), fondu vers Chaînes : AUCUNE durée minimale (liste locale lue = Chaînes), 2 s au plus,
   passable au toucher et à la télécommande, logo fixe si les animations sont réduites ; connexion d'une liste
   perso sans liste utilisable : logo centré + vraie étape au plus 2 s, puis progression non bloquante (étape et
   nombre réels, barre indéterminée) ; échec : lien gardé en mémoire (« Modifier le lien ») et dernière liste
   valide conservée, « Réessayer » ; « Mes listes » / « Ajouter une liste » sur fond Chemin des lanternes (Baie
   tranquille et Petite serre au choix dans Réglages), voile, mouvement 1 → 1,015 en 14 s figé pendant la saisie,
   en arrière-plan ou animations réduites ; Chaînes sur bleu nuit fixe (#0B1220), listes opaques, numéros, logos
   et noms alignés, ▶ sur la chaîne qui joue vraiment, contour ambre épais sous la télécommande, nom complet sous
   la vidéo, « Connexion… », « Lecture indisponible » + « Réessayer », « En direct » seulement en lecture réelle.
   Le moteur de lecture et l'import ne changent pas ; l'aperçu partagé reçoit des options d'affichage dont les
   valeurs par défaut gardent le rendu de 7 MOTION.
9. `prepare-native-review.py` : correctif de préflight GPU à la demande pour le seul package review3 ; préparation du lanceur TV ;
   fond de lancement natif bleu nuit (#0E1840, même valeur que l'ouverture, sans icône système sur Android 12+) pour
   éviter tout flash ; bannière TV bitmap `tv-banner.png` ; fond de l'icône adaptative bleu nuit.
   Puis `prepare-release-rules.py` protège les JNI et modèles nécessaires au lecteur.

Les recettes s'appliquent uniquement à la copie assemblée, après contrôle des fichiers attendus.
Ne pas appliquer ces patches directement à main ou à une autre édition.

## Un seul service TMDB : Atlas #302

Le backend canonique est `android-app/cloudflare/home_cinema.js` dans la PR Atlas #302.
Emotion n'a ni second proxy TMDB, ni deuxième éditeur du carrousel.

Atlas conserve le choix des références, l'ordre, la durée et les aperçus téléphone/TV.
Le scope Emotion est isolé dans `home_cinema.v1:com.manzilionellm.tvking.emotionreview3`.
L'absence de scope conserve la configuration historique des autres éditions.

Le client utilise l'URL de lecture définie par `EMOTION_TMDB_PROXY` :

```text
/api/home-cinema?app=com.manzilionellm.tvking.emotionreview3&device=phone|tv
/api/home-cinema?app=com.manzilionellm.tvking.emotionreview3&device=phone|tv&kind=movie|tv&id=123
```

Cette variable est une URL de métadonnées, jamais une clé. Elle est vide par défaut.
Le jeton `TMDB_READ_TOKEN` reste dans l'environnement du serveur Atlas. Aucun jeton,
cookie de contournement Vercel, titre de recherche approximatif ou secret ne va dans l'APK.
Une Preview protégée qui redirige vers une connexion est traitée comme indisponible.
Le test réel avec TMDB actif nécessite donc un endpoint Preview de lecture utilisable,
une configuration par application et la configuration serveur autorisée.

Sans endpoint ou sans réponse, le fond est **neutre** (dégradé de la palette), jamais une illustration générée :
les anciennes illustrations embarquées ont été retirées de l'APK.

Les images viennent du `backdrop_path` de l'ID exact, avec URL et taille provenant de
`/configuration`. Les appels se font après le premier rendu, hors du démarrage,
de l'import et du changement de chaîne. Les requêtes de catalogue attendent un focus
stable et n'effacent jamais la vidéo. Un changement d'identité remet immédiatement
le décor local. Les transferts sont bornés (JSON 128 Ko ; image 8 Mo, avec délais).
Le titre TMDB n'est affiché qu'après décodage du fond correspondant.

La licence commerciale n'est pas confirmée. L'intégration reste désactivée en production.
Les crédits et le logo officiels sont dans À propos ; voir `assets/PROVENANCE.md`.

## Validation

Les mesures de la boucle EPG sont distinctes de celles de l'application :
le script `tool/emotion_epg_import_benchmark.dart`, injecté par le patch, mesure le
compteur sur Linux/Dart, pas un import Android complet.

Le workflow installe le témoin exact déjà livré (essai 2 code 5) et le nouvel essai
sur le même AVD. Il mesure trois démarrages et un import de 4 puis 5 000 entrées
par package, puis exerce le vrai APK téléphone et TV. Les temps incluent le coût
ADB/UIAutomator, journalisé dans le rapport. Un échec du témoin reste un échec.

Les médias QA sont des mires créées localement par FFmpeg, servies par le runner.
Elles ne sont pas incluses dans l'APK et ne sont ajoutées à aucune liste utilisateur.
Les captures du workflow doivent être inspectées avant d'annoncer un écran validé.
Aucune preuve d'émulateur ne constitue un test sur téléphone ou téléviseur physique.
