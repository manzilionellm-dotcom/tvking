# Emotion TV — candidat privé issu de l'Essai 8

## État

Chantier de test privé, PR brouillon #308. Aucun verdict de correction complète
tant que l'aperçu en mouvement du binaire exact n'a pas été vérifié sur les deux
profils. Aucun appareil physique n'est disponible. France 2 non vérifiée.

## Référence réellement récupérée et exécutée

| Élément | Valeur |
|---|---|
| Dépôt / branche d'origine | manzilionellm-dotcom/tvking / feature/emotion-tv-play-review |
| Commit binaire Essai 8 | 181565f518c33819b0ac3e17f3a2c5f312e4f961 |
| Tête #305 vérifiée | 709fc9773974212ffb2f83e11524ea9773c091f0 |
| Run / artefact source | 48968055450 / 16614831366 |
| Package | com.manzilionellm.tvking.emotionreview3 |
| Version / code | 0.4.0-emotion-test.8 / 12 |
| Taille | 200 356 364 octets |
| SHA-256 APK | c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622 |
| SHA-256 certificat | 4da29d222def8e220126b11d008697b649861852a8c055ba46cd109ebe5e3964 |
| Capture initiale | Run 48982367325, téléphone API 30 et Android TV API 36 |

Les deux commits après le binaire ne modifient que le banc de tests et le
journal. La recette et les ressources visuelles restent identiques. Une copie
locale portant le nom Test 8 mais le SHA retiré 41742890… a été écartée.

Le téléchargement original a été vérifié intégralement, puis la signature, le
manifeste et les octets installés ont été vérifiés dans deux profils vierges.
Les deux vidéos montrent le démarrage puis Chaînes en paysage. Ces premières
captures utilisent une liste vide et ne prouvent aucun décodage vidéo.

Dans les images enregistrées au démarrage à froid, le fond bleu et le slogan
sont visibles, mais le PNG central et l'animation ne sont pas confirmés avant
la disparition de l'ouverture. Cette observation concerne déjà le binaire
original ; elle ne permet pas de revendiquer une animation validée.

## Reprise sélective de #306

Donneur des trois fichiers : 009ca4098ef934e8729afa4f97b8fa02772faa99.
Ce commit n'est pas la nouvelle base ; aucune fusion de PR n'est effectuée.

| Correctif | Adaptation | Test pertinent |
|---|---|---|
| live-preview.patch | Fichier donneur intact, placé après launch-identity | Aperçu autorisé avec garde une connexion ; première image distincte de playing ; erreur/réessai ; événements tardifs |
| m3u-entry-identity.patch | Fichier donneur intact, après live-preview | Identités URL/nom/groupe distinctes, EPG séparé, parsing en flux, stockage et favoris |
| fullscreen-return.patch | Fichier donneur intact, après m3u-entry-identity | Sélection A → plein écran → B → retour B et focus ; accès révoqués ignorés |
| late-preview-release.patch | Confirmation réseau attendue jusqu'à 15 s, sans nouvelle connexion après timeout | Ancien code échoue sur confirmation tardive ; nouveau code attend puis permet Réessayer |

Ordre effectivement compilé : `landscape-featured`, `launch-identity`,
`live-preview`, `m3u-entry-identity`, `fullscreen-return`, `late-preview-release`.
Chaque patch passe par `git apply --check` avant application.

`launch-identity.patch` reste inchangé : SHA-256
`df65bc64f332564c8ca9829ed8aeab92fcaee1e72a830733367869e5f3748625`.
Les onze ressources Emotion sont verrouillées par leurs octets dans le build.
Le nouveau libellé de revue est déclaré explicitement au préparateur des règles
R8 ; le package autorisé demeure exclusivement celui de revue.

## Tests de code déjà exécutés

- Assemblage exact Essai 8 + trois correctifs : 140/140 tests Flutter réussis.
- Adaptation de fermeture tardive : 21/21 tests ciblés réussis. Son nouveau test
  échoue avec le code donneur original et passe après adaptation.
- Reconnaissance des mires : dix images synthétiques A/B reconnues, mauvaise
  palette rejetée, image fixe rejetée comme preuve de mouvement.

Ces tests ne remplacent pas une vidéo Android. Les tests Flutter utilisent une
plateforme simulée et ne prouvent pas le décodage natif.

## Limites fonctionnelles conservées

- Une fermeture réseau toujours non confirmée après 15 s exige un redémarrage.
  L'attente UI est limitée à 8 s ; arrêt natif 4 s et fermeture du relais 3 s
  restent inchangés. Le réessai tardif exige une confirmation réelle.
- L'import atomique de l'Essai 8 reste conservé. Aucune optimisation d'import
  n'est introduite au risque de la dernière liste valide.
- La migration des favoris associés aux anciennes identités M3U n'est pas
  démontrée. Une installation fraîche ne constitue pas un test de migration.
- Aucune source France 2 autorisée n'a été fournie : France 2 non vérifiée.
- Aucun téléphone physique ni téléviseur physique testé.

## Méthode de qualification du binaire

Même AVD par profil, APK installés en série et données du seul package de revue
réinitialisées entre installations. Aucun appareil du propriétaire n'est
connecté ou effacé. Les mesures d'import alternent l'ordre témoin/candidat.

TS : mire infinie en temps réel. HLS : vidéo synthétique de 120 s, sans fenêtre
HLS glissante. Aucun quota réseau de fournisseur n'est simulé. Le banc exige
la bonne mire et plusieurs images différentes dans le panneau d'aperçu.

Les temps sont des bornes observées incluant ADB, la capture et UIAutomator.
La première image vidéo est séparée de la première frame Flutter. Le catalogue
visible, une sélection réellement utilisable et la fin d'import visible sont
consignés distinctement. Un marqueur UI de fin n'est pas un timestamp SQLite.
Les échecs restent séparés des percentiles. Avec cinq ou trois mesures, le P95
au rang le plus proche est le maximum observé ; ce n'est pas une garantie
statistique pour les appareils clients.

Saisie M3U TV : préparation du champ par toucher et texte ADB, explicitement
hors mesure. Les parcours lecteur et Réessayer utilisent le D-pad/OK/Retour.
Une récupération tactile de préparation ne valide pas la navigation TV.

## Distribution

Un seul candidat attendu : Emotion-TV-8-Fix-1.apk, même package de revue,
version 0.4.0-emotion-test.8-fix.1, code 12001. Signature de test uniquement.
Une signature différente impose une installation fraîche : désinstaller
supprime les listes et préférences locales. Aucune désinstallation sur
l'appareil du propriétaire n'est effectuée par ce chantier.

Résultats du binaire et mesures à compléter après qualification. Aucun AAB,
aucune release publique, aucun déploiement de production, aucun changement de
main, des autres applications ou d'Atlas en production.
