# Emotion TV essai 8 — journal de validation

Essai 8 = essai 7 (`EMOTION-TEST-7-VALIDATION` dans la PR) + `launch-identity.patch` : nouveau logo,
ouverture sans durée minimale, connexion d'une liste, fonds de « Mes listes », écran Chaînes bleu nuit.

## APK livré

| | |
|---|---|
| Fichier | `Emotion-TV-Test-8.apk` — « Emotion TV (test 8) » |
| Package | `com.manzilionellm.tvking.emotionreview3` (même scope Atlas) |
| Version | `0.4.0-emotion-test.8`, code 12 |
| Commit | `181565f518c33819b0ac3e17f3a2c5f312e4f961` |
| Build | run GitHub `48968055450`, artefact `16614831366` (archive SHA-256 `3dc62d0b…16ca`) |
| Taille | 200 356 364 octets, ARMv7 / ARM64 / x86_64 |
| SHA-256 | `c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622` |
| Signature | clé de débogage du runner (essai uniquement) |
| Tests Flutter | 118 réussis |

Livraison privée : déploiement Vercel `dpl_BDxTbRJVvRrkELZo34HPyzjoZFTt` (Preview protégé). Le build
Vercel a vérifié l'archive, l'APK, l'intégrité ZIP, les trois ABI et `build.json` ; `release.json`
relu ; variable de source temporaire vidée après la livraison. Désinstaller tout essai précédent avant.

Deux binaires intermédiaires de l'essai 8 ne sont plus à utiliser : `f2b52b9c…` (jamais livré, la
télécommande n'atteignait pas le bandeau d'import) et `41742890…` (livré à 11 h 43, remplacé : sur TV,
« Modifier le lien » laissait le formulaire sans focus).

## Ce qui change

- **Identité** : PNG fourni (télé orange, sourire turquoise finissant en Lecture), ni redessiné ni
  étiré ; icône téléphone sur carré bleu nuit, bannière du lanceur TV séparée ; slogan « Press Play.
  Feel at Home. » sous le logo au démarrage seulement, jamais dans l'icône.
- **Ouverture** : bleu nuit uni, logo exactement centré ; une lueur turquoise suit le sourire jusqu'au
  triangle, qui s'allume une fois ; fondu vers Chaînes. Durée maximale 2 s fondu compris, jamais de
  durée minimale (liste locale lue avant la première image : pas de logo), passable au toucher, OK et
  Retour, rejouée ni au retour d'arrière-plan ni en sortant du plein écran ; « Réduire les
  animations » : logo fixe. Sans son, flash, particule ni vidéo.
- **Connexion d'une liste** : logo centré + vraie étape au plus 2 s, puis bandeau non bloquant avec
  l'étape, les Ko reçus, le nombre réel de chaînes et le temps écoulé (barre indéterminée, aucun
  pourcentage). Chaînes s'ouvre dès que la liste est enregistrée. L'import reste atomique : la liste
  devient active entière (choix assumé, pas aux toutes premières chaînes). Échec : lien saisi gardé en
  mémoire, dernière liste valide conservée, « Réessayer » et « Modifier le lien ». Aucun lien ni
  identifiant journalisé.
- **Mes listes / Ajouter une liste** : « Chemin des lanternes » par défaut, « Baie tranquille » et
  « Petite serre » dans Réglages (choix local), image bord à bord, voile bleu nuit, accent chaud en bas,
  voile plus dense derrière les champs ; zoom 1 → 1,015 en 14 s, figé pendant la saisie, clavier
  ouvert, arrière-plan ou animations réduites ; décor sans focus ; image locale + dégradé de secours.
  Sous-titre « Your TV. Your Playlists. ». Sans liste : « Bienvenue. Ajoutez votre propre liste de
  lecture pour commencer. », « Ajouter une liste », « Coller un lien M3U », « Identifiants Xtream ».
- **Chaînes** : fond bleu nuit fixe `#0B1220` (dégradé discret), panneaux opaques, numéros alignés à
  droite, ▶ sur la chaîne en lecture, contour ambre de 3 px sur la ligne de la télécommande, nom complet
  sous la vidéo (une seule fois), « Connexion… », « Lecture indisponible » + « Réessayer », « En direct »
  seulement quand la vidéo joue ; trois colonnes 22/27/51 %. Moteur de lecture et import inchangés.
- **Télécommande** : sous la dernière ligne de Chaînes, Bas mène au bandeau (« Réessayer », « Fermer ») ;
  « Modifier le lien » ouvre le formulaire avant de retirer le bandeau ; focus posé sur « Ajouter une
  liste » dans Mes listes vide. Bandeau sur une ligne une fois l'import fini (aperçu 16:9 préservé).

## Atlas et choix non faits

- Atlas `/theme` ne règle que le nom, l'accent et clair/sombre par plateforme : aucun fond par écran.
  Pas de second système : choix local dans Réglages. Lien panel → app **non validé** en Preview (Worker
  Preview non déployé).
- L'app n'a pas d'action « Quitter » : pas d'effet d'extinction rétro. Arrêt système non intercepté.
- Pas d'actualisation automatique au démarrage : la liste locale s'affiche tout de suite ;
  l'actualisation périodique (24 h) et « Actualiser » de l'Accueil restent les seules.

## Émulateurs, APK exact `c1f0c12c`

Deux passages sur le même binaire : le build `48968055450`, puis la revérification sans
reconstruction `48972699220` (empreinte relue par le workflow : 200 356 364 octets, `c1f0c12c…`).
Appareils : émulateur Android 11 `sdk_gphone_x86_64` (2,9 Go, 780×1688 à 320 dpi, verrouillé en
paysage) ; émulateur Android TV 16 `sdk_google_atv64_x86_64` (2,9 Go, 1920×1080, rendu logiciel).
Aucun appareil physique.

- **Téléphone, revérification : 37/37 réussis**, dont `11-nouvelle-liste-lente-video` (logo capturé à
  0,67 s, retiré à 4,75 s, liste de 3 000 chaînes utilisable après un import lent de 42,9 s vu de
  l'hôte), `11b` et `11c` (démarrage avec 3 000 chaînes enregistrées, en ligne et hors ligne),
  `07-import-echec-puis-reprise`, `08-lock-cold-background-back`, `10`/`10b` (fond de Mes listes).
  Au passage précédent, `08` avait affiché une fois « Impossible de lire le réglage de verrou » +
  « Réessayer » (comportement sûr quand les deux lectures expirent).
- **TV, revérification : 26 réussis, 4 non exécutables, 2 échecs.** Réussis notamment :
  `07-import-echec-puis-reprise` (D-pad jusqu'à « Modifier le lien », formulaire navigable,
  « Réessayer »), `07-preview-error-retry-and-change` (« Fermer » du bandeau au D-pad),
  `10-mes-listes-vide-fond` (focus sur « Ajouter une liste »). Non exécutables : image TV sans root
  (coupure réseau prouvée, injection de verrou ou de stockage). Échecs :
  - `07-preview-fullscreen-back` : la preuve d'image du plein écran n'a vu aucune couleur (lecteur
    encore en chargement) ; réussi au passage précédent sur le même APK. La vidéo montre la sélection,
    « Connexion… », « En direct », le changement de chaîne et le retour.
  - `11-nouvelle-liste-lente-video` : sur l'émulateur TV, le logo de connexion apparaît plus de 1,8 s
    après l'appui OK (rendu logiciel, page animée) ; la capture tombe encore sur le formulaire.
    L'import lui-même démarre (« Downloading playlist… 86 KB · 4 s » sur la capture d'échec) et les
    imports TV des cas 04 et 07 réussissent. Parcours lent non filmé sur TV ; `11b`/`11c` non lancés
    sur TV. À vérifier sur un vrai téléviseur : délai entre OK et réaction sur cette page.

| Mesures sur émulateur (pas une promesse) | Téléphone | TV |
|---|---|---|
| Liste enregistrée (4 entrées), en ligne : première image / Chaînes utilisable | 2,08 s / 2,22 s | 2,13 s / 2,35 s |
| Liste enregistrée (4 entrées), hors ligne | 1,99 s / 2,14 s | non exécutable |
| Liste enregistrée de 3 000 chaînes, en ligne : première image / liste lue / Chaînes | 2,18 / 4,16 / 4,16 s | non lancé |
| Liste enregistrée de 3 000 chaînes, hors ligne | 1,57 / 2,86 / 3,18 s | non lancé |
| Démarrage à froid sans liste, médiane de 3 (référence essai 2) | 4,35 s (14,79 s) | 8,13 s (31,13 s) |
| Import 4 / 5 000 / 25 000 / 30 000 entrées | 3,6 / 9,6 / 38,2 / 44,5 s | 4,0 / 14,1 / 54,0 / 66,9 s |

Les délais « liste enregistrée » sont lus sur l'horloge de l'appareil (logcat) depuis la demande de
lancement ; « première image » est le moment où Flutter confirme la première image rasterisée.
Avec 3 000 chaînes, la lecture locale prend 2,9 à 4,2 s sur cet émulateur : le logo reste jusqu'à son
plafond de 2 s, puis Chaînes affiche « Chargement de vos chaînes… » jusqu'à la liste. Les imports
incluent le coût d'UIAutomator et varient fortement d'un runner partagé à l'autre (30 000 entrées au
téléphone : 40,9 s, 69,7 s puis 44,5 s sur le même code d'import).

## Vidéos réelles (APK `c1f0c12c`, revérification `48972699220`)

- `parcours-nouvelle-liste-lente.mp4` (téléphone, 65 s) : formulaire, logo centré, progression
  43 → 334 Ko, « Playlist ready · 3,000 channels · 411 KB · 23 s », Chaînes et aperçu « En direct ».
- `parcours-demarrage-liste-enregistree.mp4` (téléphone, 12 s) : démarrage avec 3 000 chaînes
  enregistrées, logo au plus 2 s, puis Chaînes.
- `parcours-chaines-lecture.mp4` (téléphone, 81 s, bande paysage recadrée) : Chaînes, « En direct »,
  autre chaîne, retour, plein écran, retour à la même ligne.
- `parcours-chaines-lecture.mp4` (TV, 80 s) : contour ambre de la télécommande, « Connecting… » puis
  « En direct », ▶ sur la chaîne en lecture, changement de chaîne et retour (plein écran non filmé :
  échec de preuve ci-dessus).
