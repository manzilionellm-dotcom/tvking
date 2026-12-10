# 4K Player 334.2 — résultat du contrôle vidéo

**10 décembre 2026 — qualité vidéo : INCERTAINE, aucune lecture mesurée.**

Le dernier essai atteint la sélection de la liste existante, mais sa connexion n’aboutit pas dans le délai testé. L’indicateur de connexion est encore visible **124,30 secondes après la sélection**, dans la dernière de dix observations. Aucun retour arrière n’a interrompu cette attente. Le journal de l’application contient **quatre réponses HTTP 513** associées à `player_api.php` pendant ce run.

Ce résultat établit un blocage de chargement dans le banc. Il ne donne aucune mesure de netteté, de couleurs, de fluidité ou de définition 4K. **Aucune note sur 10 n’est attribuée.**

## Preuve principale

- [Exécution Android finale : 48632453965](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48632453965).
- [Résultat JSON filtré de cet essai](runs/run-48632453965.json).
- Commit du banc : `e835ee83d7e66f748c0109a931dd9ff667701b6c` ; branche `qa/4kplayer-live-original-20261210`.
- Artefact : `16450871621` ; SHA-256 du ZIP vérifié : `d757bbb62e540d8e460123b98a63f067e4b6c3bab95d41d7c3752cc5bad0e605`.

Le workflow se termine volontairement en échec lorsqu’aucune lecture n’est prouvée. Ce statut ne désigne pas un échec de compilation : l’APK de référence est téléchargé, vérifié puis installé sans reconstruction.

## APK effectivement testé

| Élément | Valeur vérifiée |
|---|---|
| Fichier | `mnziuuuuu.apk` |
| Nom Android | **4K Player** |
| Package | `com.manthefew` |
| Version / code | **334.2 / 3342000** |
| Taille | 112 979 961 octets |
| SHA-256 | `3252f904c3cad76c28a0ea0099c53eeba7adb933cf155a55edfb952ab6e33165` |
| Provenance | [Release apk-reference](https://github.com/manzilionellm-dotcom/tvking/releases/tag/apk-reference) |

Il s’agit de l’APK original étiqueté 4K Player. Le fichier NovaTube 334.2.6 portant le même package est distinct et n’est pas utilisé dans ce banc.

## Ce qui a réellement été observé

Le test utilise Android 11/API 30 sur un émulateur Pixel 2, affichage 1920 × 1080, rendu SwiftShader. Les ABI annoncées incluent x86, x86_64 et ARM. Ce contexte ne remplace pas un test sur une télévision physique.

Le parcours final passe uniquement par l’interface publique : accueil, recentrage puis ouverture de **CHANGE SERVER**, sélection de l’unique liste visible marquée **Currently Online**, puis attente de fin de connexion.

| Vérification | Résultat du dernier essai |
|---|---|
| Installation et ouverture | Réussies ; version installée confirmée |
| Sélection de la liste | Une seule liste visible et sélectionnée |
| Fin du chargement | Non observée ; indicateur présent aux dix relevés, de 15,28 à 124,30 s après la sélection |
| Annulation par le banc | Aucune touche Retour pendant cette attente |
| Processus | Toujours vivant dans `SettingsActivity` |
| Réponses réseau relevées | 4 × HTTP 513 sur `player_api.php`, et 1 × HTTP 404 sur une autre ressource non classée |
| Décodage vidéo | Aucun format de sortie, codec ou tag de moteur vidéo actif relevé |
| Lecture et comparaison des moteurs | Non commencées, faute de premier flux lisible |
| Crash fatal / erreur de bibliothèque | Aucun `FATAL EXCEPTION` ni `UnsatisfiedLinkError` détecté dans le journal attribué à l’application |

Les captures de l’attente ont été déchiffrées et examinées. Les résultats publiés ne contiennent ni adresse de flux, ni identifiant de compte, ni clé d’appareil. Les diagnostics bruts restent dans l’artefact chiffré.

**INCERTAIN :** la signification précise du code 513 pour ce service. Aucun résultat ne permet de l’attribuer avec certitude à un compte, à une licence, à la localisation du banc ou à une défaillance du fournisseur. Aucune requête manuelle n’a été envoyée à cette API.

Deux exceptions de démarrage, `FileNotFoundException` et `NullPointerException` dans `com.kkstore.fourkplayer.j.doInBackground`, ont été séparées de ce diagnostic : l’analyse du code établit que cette tâche charge **la météo de l’accueil**. Elles ne prouvent pas un échec du catalogue.

## Moteurs et réglages identifiés dans l’APK

L’[audit statique détaillé](static/README.md), son [JSON](static/fourk_static_audit.json) et les [extraits de preuve](static/public-evidence.json) documentent les points suivants. Ces constats décrivent le code ; ils ne constituent pas une mesure de lecture.

| Moteur / choix prévu dans les réglages | Fait établi | Lecture mesurée |
|---|---|---|
| Exo Player | Marqueur ExoPlayer **2.10.2** ; choix de repli sans préférence enregistrée | Non |
| Vlc Player | Signatures natives LibVLC **3.0.11.1** | Non |
| Android Player / IJK | Routage vers IJK dans les parcours inspectés ; marqueur interne de version non authentifié comme release amont | Non |

Trois points devront être contrôlés sur une source commune lorsque la connexion sera disponible :

1. **Proportions.** Un chemin Exo initialise le mode `FILL`, qui ignore le ratio demandé par la source. Un chemin VLC impose `16:9`. Une déformation éventuelle doit être vérifiée sur une mire ou une vidéo dont les proportions sont connues ; aucune déformation n’est démontrée par les essais présents.
2. **Décodage IJK.** Le code active `framedrop=1` et configure `skip_loop_filter=48`. Cette dernière option peut sauter le filtrage de boucle d’un décodeur logiciel qui l’applique. Son effet sur une lecture effective reste inconnu.
3. **Couleurs.** Aucun filtre applicatif de contraste, saturation ou gamma n’a été établi dans les initialisations inspectées. Cela ne valide pas les conversions colorimétriques, la plage vidéo ou le HDR.

Les bibliothèques IJK n’existent dans cet APK qu’en ARMv7, mais l’émulateur annonce aussi une compatibilité ARM. **Aucune incompatibilité IJK n’est démontrée**, puisque ce moteur n’a pas été mis en lecture.

## Ce qui reste à mesurer

| Critère demandé | État |
|---|---|
| Résolution réellement décodée, dont 2160p | Non mesurée |
| Netteté et artefacts de compression | Non mesurés |
| Fidélité des couleurs et niveaux de noir/blanc | Non mesurée |
| Cadence et images perdues | Non mesurées |
| Remplissage, étirement ou recadrage pendant la vidéo | Non mesurés |
| Stabilité d’une lecture continue | Non mesurée |
| HDR et rendu sur TV physique | Non testés |
| Supériorité ou équivalence avec NOVATUBE | Non établie |

Les 1920 × 1080 pixels des captures désignent l’affichage du banc. Le nom commercial « 4K Player » ne constitue pas davantage une preuve de résolution vidéo.

## Élément nécessaire pour poursuivre

Il faut une source de démonstration effectivement accessible dans ce lecteur, associée par sa procédure normale. La documentation du dépôt distingue ce binaire du lecteur NOVATUBE développé dans le projet et indique qu’il utilise le serveur de son fournisseur : [NOVATUBE-TV.md](https://github.com/manzilionellm-dotcom/tvking/blob/e835ee83d7e66f748c0109a931dd9ff667701b6c/android-app/docs/NOVATUBE-TV.md) et [zuno-tv.md](https://github.com/manzilionellm-dotcom/tvking/blob/e835ee83d7e66f748c0109a931dd9ff667701b6c/android-app/docs/zuno-tv.md).

Aucune procédure d’import ni aucun portail fournisseur authentifié pour cette famille exacte n’a été retrouvé dans la recherche publique et les documents examinés. L’adresse du portail réellement utilisé pour ce 4K Player permettrait de préparer l’association d’une source de test, puis de reprendre les mesures. Une appellation similaire sur un autre site ne suffit pas à établir ce rattachement.

## Traçabilité des essais préparatoires

Ces essais expliquent les corrections du banc ; ils ne doivent pas remplacer la preuve finale.

| Run | Résultat et limite |
|---|---|
| [48628830016](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48628830016) | Ouverture directe de Live TV : Favoris/Récents et aucune chaîne visible, avant sélection explicite d’une liste. [JSON](runs/run-48628830016.json). |
| [48629953189](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48629953189) | Premier appui sur Change Server : la tuile est seulement recentrée par le carrousel. Le banc a ensuite été corrigé pour relire sa nouvelle position. [JSON](runs/run-48629953189.json). |
| [48630788958](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48630788958) | Liste sélectionnée, mais Retour envoyé alors que le chargement était encore visible. Cet essai ne démontre pas une liste source vide. [JSON](runs/run-48630788958.json). |
| [48632453965](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48632453965) | Attente corrigée, sans Retour ; connexion toujours en cours au relevé de 124,30 s. C’est le résultat retenu. [JSON](runs/run-48632453965.json). |

Le workflow, le script de test et les preuves sont conservés sur la branche QA. Le binaire de référence et les configurations distantes n’ont pas été modifiés.
