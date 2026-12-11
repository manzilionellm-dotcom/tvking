# Emotion TV essai 4 — journal de validation

Base : PR #305, tête `51b79b2`. Témoin livré : essai 3, commit `efc04c3`, run `48788916760`,
code 7, SHA-256 `910f3d5655b65da80b3cc82c3e02a3e63121f8568333d690057d30431a85d843`.
État du témoin au départ : téléphone 23/24 cas (`07-playback-episode` en échec), TV 15/16 et
trois cas non exécutés (image Android TV sans root).

## Ce qui change dans l'essai 4

| Demande | Patch | Effet |
|---|---|---|
| Ouverture animée | `opening-mascot.patch` | ≈ 2 s : apparition, clin d'œil, antennes ambre, voile qui s'efface sur Chaînes construit dessous. Logo fixe 450 ms hors ligne ou en mouvement réduit. Filet à 3 s. Jamais rejouée dans le même processus. Fond natif sombre (pas de flash blanc). |
| Chaînes en paysage | `channels-screen.patch` | `emotionChannelsWide(taille, tv)` décide du gabarit ; `isTvFor` ne sert plus qu'à la télécommande. Téléphone en paysage = trois panneaux 22/27/51 avec vrai aperçu. |
| Chaînes en portrait | `channels-screen.patch` | Bande de groupes + « Tous les groupes », aperçu repliable, liste : un seul écran, plus d'étapes ni de Retour interne. |
| Barre compacte, lignes serrées | `channels-screen.patch` | Une rangée de menu dès que l'écran est large ; lignes 52 dp TV, 40 dp au toucher. |
| Dock en paysage | `cinema-home.patch` | Dock masqué en paysage (comme la référence) ; Accueil compact sans débordement. |
| Import partagé | `import-background.patch` | Chaînes et bandeau lisent la même session ; aucun « Ajouter une liste » pendant un import ; formulaire non rouvrable pendant l'import ; rafraîchissement atomique (transaction). |
| Fonds | `tmdb-backdrops.patch` | Repli neutre (dégradé de la palette). Les deux illustrations générées sont retirées de l'APK. |

## Vérifications locales (sans Flutter dans cette session)

- Recette rejouée depuis la base épinglée `37fdf33` : tous les patchs s'appliquent ; l'arbre
  obtenu est identique à l'arbre de travail, aux deux illustrations retirées près.
- Prototype image par image de l'ouverture (même chronologie que le widget) relu avant écriture.
- Calques du clin d'œil : superposer l'œil extrait au logo donne un écart de 0 sur tous les pixels.
- Syntaxe Python/Bash des scripts de revue vérifiée.

## À compléter par la CI

Compilation, tests Flutter (`test/emotion`, `test/free_play`), APK, parcours émulateur
téléphone et TV, vidéos de lancement, mesure 25 000 entrées. Les résultats exacts (run,
SHA-256, cas réussis/échoués) sont ajoutés ci-dessous après exécution ; aucun résultat n'est
annoncé avant.

## Non effectué ici

- Comparaison IbPro Player : aucun APK IbPro autorisé disponible dans la CI ; un téléchargement
  depuis une source non vérifiée est exclu. Pas de mesure de résolution, cadence, première image,
  zapping ni coupures contre IbPro.
- Téléphone et téléviseur physiques : aucun appareil connecté. Émulateurs uniquement.
- TMDB réel : aucun jeton ni endpoint Preview confirmé ; l'APK est compilé sans endpoint (fond neutre).
