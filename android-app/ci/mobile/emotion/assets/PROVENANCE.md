# Provenance des visuels Emotion

- `mark.png`, `wordmark.png`, `launcher.png`, `coast.webp`, `mountain.webp` : ressources déjà présentes dans la recette Emotion du dépôt ; conservées.
- `mark-eye-right.png`, `mark-eye-cover.png`, `mark-eye-closed.png` : calques dérivés de `mark.png` pour le clin d’œil de l’ouverture, même repère 512 × 512. Le premier est l’œil droit d’origine extrait tel quel ; le deuxième repeint l’écran de la mascotte sous cet œil avec son propre dégradé, ajusté sur les pixels voisins ; le troisième trace l’œil fermé avec l’encre de la mascotte (couleur de sa pupille). Recette reproductible : `make_mascot_layers.py mark.png assets/`.
- Fonds : les anciennes illustrations `emotion-lighthouse.webp` et `emotion-night-background.webp` (créées pour la revue précédente) sont retirées. Sans vrai fond TMDB, l’application affiche un fond neutre (dégradé de la palette), jamais une image générée ni reprise d’une autre application.
- `tmdb-logo.svg`, `tmdb-logo.png` : logo officiel TMDB bleu, SVG téléchargé le 11 décembre 2026 à l’adresse ci-dessous ; PNG converti sans retouche pour le rendu Android. Présent dans À propos avec la mention d’attribution officielle.

Source du logo : https://www.themoviedb.org/assets/2/v4/logos/v2/blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg

Documentation TMDB : https://developer.themoviedb.org/docs/image-basics ; https://developer.themoviedb.org/docs/faq

Les véritables fonds TMDB sont chargés à l’exécution via le service partagé Atlas, par type et ID, avec base et tailles issues de `/configuration`. Aucun fond de film n’est inclus dans Git ou l’APK. La licence commerciale n’est pas confirmée ; aucune activation de production n’est autorisée par cette recette.
