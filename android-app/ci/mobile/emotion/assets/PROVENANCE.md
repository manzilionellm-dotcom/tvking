# Provenance des visuels Emotion

- Logo Emotion TV (essai 8) : PNG fourni par le propriétaire le 12 décembre 2026 (télé rétro orange, sourire turquoise qui finit en bouton Lecture), fond déjà transparent. Il n'est ni redessiné ni étiré. Seules corrections : l'intérieur, laissé à 99 % d'opacité par le détourage, est rendu opaque ; les poussières invisibles (alpha ≤ 3 %) autour du dessin sont retirées. Recette reproductible : `make_logo_assets.py <png fourni> <anciens assets> <sortie>`.
  - `mark.png` : ce logo dans le repère 512 × 512 de l'ancien logo (même emprise), pour l'icône adaptative, les en-têtes et l'ouverture.
  - `logo-pulse.png` : la ligne turquoise seule, découpée dans le même PNG et dans le même repère ; elle sert de masque à la lueur de l'ouverture (aucun dessin ajouté). Le chemin suivi par la lueur est mesuré sur ce calque par `make_pulse_path.py`.
  - `wordmark.png` : le logo à la place de l'ancienne mascotte, à côté du texte « Emotion TV » d'origine, inchangé.
  - `launcher.png` (icône du téléphone) et `tv-banner.png` (bannière du lanceur Android TV, 320 × 180 px) : préparés séparément, sur bleu nuit, sans slogan.
- `coast.webp`, `mountain.webp` : ressources déjà présentes dans la recette Emotion du dépôt ; conservées.
- Fonds de « Mes listes » et « Ajouter une liste » : trois illustrations fournies par le propriétaire le 12 décembre 2026, sans texte, numéro, adresse MAC ni clé d'appareil (coins vérifiés), converties en WebP qualité 90 sans métadonnées : `decor-chemin-des-lanternes.webp` (par défaut), `decor-baie-tranquille.webp` et `decor-petite-serre.webp` (thèmes alternatifs, choix local dans Réglages).
- Les calques du clin d'œil de l'ancienne mascotte (`mark-eye-*.png`) sont retirés : le nouveau logo n'a pas de visage.
- Fonds : les anciennes illustrations `emotion-lighthouse.webp` et `emotion-night-background.webp` (créées pour la revue précédente) sont retirées. Sans vrai fond TMDB, l’application affiche un fond neutre (dégradé de la palette), jamais une image générée ni reprise d’une autre application.
- `tmdb-logo.svg`, `tmdb-logo.png` : logo officiel TMDB bleu, SVG téléchargé le 11 décembre 2026 à l’adresse ci-dessous ; PNG converti sans retouche pour le rendu Android. Présent dans À propos avec la mention d’attribution officielle.

Source du logo : https://www.themoviedb.org/assets/2/v4/logos/v2/blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg

Documentation TMDB : https://developer.themoviedb.org/docs/image-basics ; https://developer.themoviedb.org/docs/faq

Les véritables fonds TMDB sont chargés à l’exécution via le service partagé Atlas, par type et ID, avec base et tailles issues de `/configuration`. Aucun fond de film n’est inclus dans Git ou l’APK. La licence commerciale n’est pas confirmée ; aucune activation de production n’est autorisée par cette recette.
