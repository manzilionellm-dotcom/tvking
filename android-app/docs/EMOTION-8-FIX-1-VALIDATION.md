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
| fullscreen-return.patch | Fichier donneur intact, après m3u-entry-identity | Test Flutter avec route simulée : A → plein écran → B → retour B et focus ; accès révoqués ignorés |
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
- Build du candidat livré, run 48983225448 : 141/141 tests Flutter réussis.
- Reconnaissance des mires : dix images synthétiques A/B reconnues, mauvaise
  palette rejetée, image fixe rejetée comme preuve de mouvement.

Ces tests ne remplacent pas une vidéo Android. Les tests Flutter utilisent une
plateforme simulée et ne prouvent pas le décodage natif.

## Limites fonctionnelles conservées

- Sans confirmation après 15 s d'attente réseau, un redémarrage reste nécessaire.
  Cette attente intervient après l'arrêt natif et la fermeture du relais, chacun
  avec sa propre limite. L'attente UI est limitée à 8 s ; arrêt natif 4 s et
  fermeture du relais 3 s restent inchangés. Le réessai tardif exige une
  confirmation réelle.
- Le mécanisme de protection de l'Essai 8 reste conservé : nouvelle source
  inactive pendant ses écritures, activation après enregistrement et suppression
  de cette seule source en cas d'échec. Il ne s'agit pas d'une transaction
  globale couvrant tous les traitements postérieurs. Aucune publication
  progressive de nouvelles chaînes n'a été introduite dans ce candidat.
- Aucune migration des favoris associés aux anciennes identités M3U n'a été
  ajoutée. Au réimport, les entrées reçoivent les nouvelles identités ; les
  anciens favoris et choix mémorisés peuvent ne plus correspondre. Une
  installation fraîche ne constitue pas un test de migration.
- Le parcours Android vérifie aperçu B → plein écran B → retour B. Le zapping
  A → B dans le véritable lecteur plein écran, suivi du retour sur B, n'est pas
  couvert par ce parcours ; sa preuve actuelle est un test Flutter simulé.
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
visible et une sélection réellement utilisable sont consignés distinctement.
Le champ brut `import_finished_upper_ms` du banc doit être lu comme
« première annonce Liste prête observée, ou catalogue complet si cette annonce
n'est pas capturée ». La recette M3U émet `ImportPhase.done` avant
`setActivePlaylist` : ce champ ne constitue donc pas une borne haute garantie
de la fin réelle d'import. Le compteur complet visible est conservé séparément
dans `catalogue_visible_upper_ms`. La fin interne d'activation n'est pas
instrumentée par ce banc ; aucun gain sur cette fin réelle ne sera revendiqué.
Les échecs restent séparés des percentiles. Avec cinq ou trois mesures, le P95
au rang le plus proche est le maximum observé ; ce n'est pas une garantie
statistique pour les appareils clients.

Saisie M3U TV : préparation du champ par toucher et texte ADB, explicitement
hors mesure. Les parcours lecteur et Réessayer utilisent le D-pad/OK/Retour.
Une récupération tactile de préparation ne valide pas la navigation TV.

## Audit du parcours d'import conservé

Ces constats proviennent du code assemblé ; ils ne constituent pas des mesures
de durée sur Android.

- La session notifie `connecting` avant d'attendre la tâche réseau. Le formulaire
  se ferme et demande Chaînes avant la fin de l'import. Aucune attente minimale
  n'a été trouvée avant cette notification ; la première image peinte après OK
  reste à mesurer.
- Les octets de progression viennent des chunks réellement reçus ; les compteurs
  d'enregistrement suivent les lots écrits. Aucun pourcentage chronométrique
  fictif n'est utilisé.
- L'import attend le téléchargement complet, le parsing en isolate et les
  écritures avant de publier le nouveau catalogue. Rendre les premières chaînes
  disponibles plus tôt exige de modifier la stratégie de publication et de
  stockage. Cette évolution reste séparée du correctif Direct.
- Le bandeau peut annoncer `done` avant activation, relecture SQLite,
  préparation des métadonnées et publication vers l'écran. Ce défaut de libellé
  demeure dans le candidat. Une fin réelle d'import ne peut pas être déduite
  de cette annonce.
- L'ouverture initiale déduit le fondu de son budget de 2 s. L'overlay de
  connexion démarre son fondu après 2 s : il peut durer nominalement 2,24 s,
  ou 2,32 s avec son filet, hors retard d'ordonnancement. Il reste passable et
  peut se fermer plus tôt. Ce dépassement de budget de connexion est identifié
  mais non modifié ; aucune accélération du réseau ou du parsing n'en découlerait.
- Le scénario HTTP 503 vise l'échec avant activation, avec ancienne liste
  conservée. Il ne couvre pas une erreur d'alias EPG après publication du
  nouveau catalogue : le nettoyage peut alors laisser temporairement des lignes
  publiées dans les caches jusqu'à leur prochaine émission.
- Les exceptions réseau M3U sont réemballées ; la session peut donc montrer le
  message générique de vérification du lien au lieu d'un message réseau précis.
- Les plafonds mémoire tronquent effectivement le parsing sur les petits
  appareils. Le banc demande 3 072 Mo ; ses résultats à 25 000 entrées ne
  qualifieraient pas une TV de 1 Go. La détection et la tentative Xtream préalable
  ne sont pas couvertes par les sources M3U synthétiques.

Points de code examinés : `m3u_login_sheet.dart`,
`emotion_import_session.dart`, `emotion_opening.dart`,
`PlaylistRepository.addM3uPlaylist`, `_insertChannels`, `_emitCurrentState`,
`_replaceChannels`, `m3u_fetcher`, `m3u_parser` et `DeviceMemory.channelCap`.

## Distribution

Un seul candidat construit et téléchargé intégralement :

| Élément | Valeur |
|---|---|
| Fichier | Emotion-TV-8-Fix-1.apk |
| Package | com.manzilionellm.tvking.emotionreview3 |
| Version / code | 0.4.0-emotion-test.8-fix.1 / 12001 |
| ABI | ARMv7, ARM64, x86_64 |
| Taille | 200 356 372 octets |
| SHA-256 APK | 083161064f863598a011782268b4762758122288f6bec4b6d378e5b0aae48a03 |
| SHA-256 certificat | 104d56a13352381f53470fc2f870ff6f3359d568cdec2609e2809c8906c674ad |
| Commit de compilation | 7013f19f4cfc716cafe8ada76f9641545dc54a10 |
| Run / artefact | 48983225448 / 16620229772 |
| Run de qualification | 48984266583, sans reconstruction |

Le SHA du fichier extrait et celui du téléchargement privé intégral concordent.
La signature APK et le manifeste ont été revérifiés après téléchargement.
Les onze ressources visuelles d'origine sont identiques dans les deux APK ;
les trois bibliothèques AOT ont changé, ce n'est pas un simple renommage.

Signature de test uniquement.
Le certificat du candidat diffère de celui de l'Essai 8. Une mise à jour par-dessus
cet Essai 8 n'est donc pas compatible ; si ce package est déjà installé, une
installation fraîche est nécessaire. Désinstaller supprime les listes et
préférences locales : les sauvegarder avant toute désinstallation. Aucune
désinstallation sur l'appareil du propriétaire n'est effectuée par ce chantier.

L'accès direct privé expire le 13 décembre 2026 à 14 h 19, Europe/Stockholm
(13 h 19 UTC). Le lien privé n'est pas enregistré dans ce dépôt. L'accès sans
autorisation est redirigé vers la protection d'accès. L'alias de production
Emotion TV pointe vers le même déploiement avant et après le chantier.

Résultats du binaire et mesures à compléter après qualification. Aucun AAB,
aucune release publique, aucun déploiement de production, aucun changement de
main, des autres applications ou d'Atlas en production.
