# Emotion TV Test 9 — dossier de décision
Date : 12 décembre 2026. État de ce document : APK de test publié ; qualification Android en cours, aucun gain de lecture établi.

## Livraison vérifiée
- [Téléchargement APK direct](https://emotiontv.vercel.app/Emotion-TV-Test-9.apk)
- [Page de téléchargement](https://emotiontv.vercel.app/)
- Version : `0.4.0-emotion-test.9`, code `13`.
- Package : `com.manzilionellm.tvking.emotionreview3`.
- Taille reçue par téléchargement anonyme complet : **200 356 364 octets**.
- SHA-256 reçu : `de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b`.
- Commit de la recette APK : `009ca4098ef934e8729afa4f97b8fa02772faa99`.
- [Build vérifié](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48965435013) ; artifact `16612653674`.
- Commit de la page et du chargeur de livraison : `b6258da9269a4c6493190c2d403d98fde7a82a37`.
- [Correctifs et banc dans la PR306](https://github.com/manzilionellm-dotcom/tvking/pull/306), ciblant uniquement `feature/emotion-tv-play-review`.

La requête anonyme du fichier a répondu HTTP200 avec le type `application/vnd.android.package-archive` et le nom de téléchargement attendu. Le téléchargement intégral a restitué exactement la taille et l’empreinte ci-dessus. La page affiche Test9. L’ancienne préversion reste protégée par la connexion Vercel ; le chemin `/panel-preview.html` répond404 sur le site de livraison.

L’utilisateur a autorisé ensuite la publication Emotion. Cette livraison concerne un **APK de test**, signé avec un certificat Android Debug. Elle ne constitue pas une soumission Play Console. Aucun changement de main, de 7 MOTION déployé ou du panel Atlas de production n’a été effectué dans cette intervention.

## Installation et signatures
Android7/API24 minimum ; lanceurs mobile et Leanback TV présents ; ARMv7, ARM64 et x86_64 inclus.

| Élément | Test7 de référence | Test9 corrigé |
|---|---|---|
| Version | 0.4.0-emotion-test.7 | 0.4.0-emotion-test.9 |
| Code | 11 | 13 |
| Commit de recette | 441e53b37a3d7ba71e26f814af13c2bb584003e5 | 009ca4098ef934e8729afa4f97b8fa02772faa99 |
| SHA APK | 6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208 | de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b |
| Certificat SHA-256 | a591281f69b9b6e171f9af529e62e6607a4c1109122ce823e05b49b5039db2db | e20223135a077ce325ed808dda45b5238352b0afc0c3c79a05d532f06d4c5a85 |

Les signatures sont différentes. Android ne peut donc pas mettre Test9 directement par-dessus Test7. Une désinstallation de l’ancien test efface ses données locales : conserver la liste et les réglages nécessaires avant cette opération. La migration des favoris d’une ancienne installation n’est pas déclarée validée. Les bibliothèques Flutter sont identiques entre les deux APK pour les trois architectures.

## Défauts reproduits dans la source et corrections
La recette effective se trouve sous `android-app/ci/mobile/emotion/` ; les correctifs ne se limitent pas à une copie générée de l’app. Le workflow applique explicitement les patches correspondants.

### Aperçu sur une source limitée à une connexion
Le code initial quittait le démarrage de l’aperçu sans ouvrir de lecteur pour une ligne déclarée à une connexion. Le comportement est reproduit par les tests du composant. Le mode Emotion autorise désormais cet aperçu et attend la libération de la session précédente avant la transition. Les événements d’un ancien contrôleur ne peuvent plus valider la nouvelle sélection.

Le logo d’attente cesse de couvrir la surface après le signal de première image du moteur. L’état « En direct » exige une image rendue et une lecture active hors buffering. L’attente utilise « Connexion… » ; l’échec propose la reprise. Une image déjà rendue est conservée pendant une interruption. L’aperçu reste muet dans le réglage effectivement présent ; aucun sélecteur utilisateur de volume d’aperçu n’a été identifié dans cette version.

Ces preuves portent sur le code et ses tests. **Elles ne démontrent pas que la source privée fournie déclare une seule connexion, ni que c’était la cause précise du cas France2.**

### Identité des variantes M3U
Le test synthétique reproduit deux entrées à URL distincte partageant une identité de lecture lorsque les métadonnées EPG/nom/groupe se recoupent. Cette collision pouvait coupler sélection et favoris.

Dans Emotion, l’identité d’entrée devient un SHA-256 du tuple URL originale, nom et groupe ; l’identifiant EPG reste séparé. Les parseurs complet et progressif suivent la même règle. L’identité demeure stable si le tuple est inchangé, même après réordonnancement. Une rotation d’URL ou de jeton modifie cette identité : aucune migration ambiguë des favoris n’est inventée. L’import Xtream dispose déjà de ses identifiants de flux distincts ; le chemin réel utilisé par la liste privée reste inconnu.

### Retour depuis le plein écran
Le lecteur transmet la dernière chaîne sélectionnée pendant le zapping. Au retour, l’écran vérifie que cette entrée appartient encore à la source autorisée, la rétablit et rend le focus TV à cette chaîne. Un test a aussi reproduit le cas où une restauration de focus tardive remplaçait cette sélection ; cette restauration est invalidée.

## Travail récent préservé
La branche Emotion a avancé depuis Test7 : identité visuelle et ouverture Test8, corrections de tests, focus du bandeau d’import TV et accès « Mes listes ». Le candidat inclut l’upstream `8abb6ae28378c9e73b9a6f9b54fa85e7fba32ef0`.

Cette intervention n’a pas redessiné le logo, les fonds ni l’animation. Les changements de présentation intermédiaires font néanmoins partie de la différence globale Test7/Test9 : un éventuel écart mesuré ne pourra pas être attribué au seul patch d’aperçu.

La PR305 vise une branche 7 MOTION. Elle n’a pas été fusionnée. La PR306 cible la branche Emotion afin de préserver cette séparation.

## Validation déjà acquise
Le build de l’APK a réussi avec **140 tests Flutter unitaires et de widgets**. L’intégrité ZIP, l’identité, les trois architectures, le lanceur TV et la signature v2 ont été contrôlés. L’APK téléchargé publiquement est le même binaire.

Ces contrôles ne sont pas des mesures de première image, de premier son ou de fluidité Android. Le retest historique de Test7 et le smoke historique contre Test2 ne sont pas utilisés comme preuve de la liste privée ni comme benchmark avant/après actuel.

## Liste privée
Aucun contenu de la liste n’a été intégré à Git, à l’APK, à la CI, au site de téléchargement ou aux preuves publiques. Les contrôles locaux du contenu livré n’ont trouvé aucune occurrence des motifs secrets fournis.

Les demandes directes locales n’ont pas fourni de M3U exploitable : réponse HTTP884, sans contenu de playlist. **INCERTAIN :** il n’est pas établi si l’origine est le fournisseur, le réseau ou l’environnement de test. Il ne faut en déduire ni panne du compte, ni défaut de codec, ni blocage régional ou DRM.

France2, TF1 et France3 réelles restent donc non validées. Le nombre de variantes France2, leurs codecs, leurs groupes et le nombre total d’entrées réelles sont inconnus. Aucun autre flux n’a été présenté comme France2.

## Protocole Android préparé
Les APK Test7 et Test9 exacts sont épinglés par run, artifact, version, package et SHA. Le lecteur de référence est mpv Android officiel, également épinglé. Les trois lecteurs ne sont lancés qu’après qualification du réseau local de test.

| Condition | Mobile | TV |
|---|---|---|
| Image Android prévue | API30 google_apis x86_64 | API36 android-tv x86_64 |
| Appareil | Émulateur en paysage, commandes tactiles | Émulateur Leanback, D-pad et OK |
| Exécution | KVM,2vCPU,3072MiB, SwiftShader | KVM,2vCPU,3072MiB, SwiftShader |
| Appareil réel | Aucun disponible | Aucun disponible |
| Source de test | Mire locale H.264/AAC,640×360,25fps | Même format local |
| Playlist du banc | 603 entrées synthétiques,13 groupes prévus | Même catalogue synthétique |
| Connexions | Un lecteur à la fois sur la source locale | Un lecteur à la fois sur sa source locale |

Chaque plateforme dispose de son propre runner et de sa propre mire. Les versions avant/après d’une même plateforme sont comparées sur le même AVD. Les essais sont organisés par blocs de5, avec ordre AB puis BA ;20 départs froids et20 zaps chauds sont visés par version et plateforme.

Une vraie image exige les marqueurs de la mire attendue et du mouvement. Le logo, READY et une simple position de lecture ne comptent pas. Une sélection non confirmée dans l’interface est une erreur du banc. Un départ déjà préchauffé est exclu des latences froides. Un zap chaud sans image de l’ancre précédente est non exécuté.

Les temps externes par captures ADB sont des bornes d’observation incluant le coût de capture. Ils ne prétendent pas dater exactement la première image du moteur. Les enregistrements vidéo sont séparés des séries chronométrées. Les interruptions très courtes entre captures peuvent échapper à l’observation. Les statistiques gfxinfo de la fenêtre ne sont pas des images vidéo perdues.

Le protocole prévoit600s de lecture par version, une coupure contrôlée de20s et la reprise automatique sans action utilisateur. Le son reste non mesuré sans qualification préalable du chemin PCM. Un éventuel essai audio unique ne sera pas présenté comme20 répétitions. HD et HEVC ne sont pas couverts par cette mire.

## Échecs de préparation déjà clôturés
| Run | Mobile | TV | Lectures évaluables |
|---|---|---|---:|
| [48967156872](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967156872) | Qualification proxy refusée | Qualification proxy refusée | 0 |
| [48967766674](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967766674) | Sondes sans connexion observée au proxy | Démarrage AVD expiré après600s | 0 |

Ces arrêts sont intervenus avant les lecteurs. Ils ne sont pas comptés comme des échecs de lecture de Test7 ou Test9. Un mécanisme de fermeture prématurée de sonde a été reproduit sur l’hôte ; sa correction n’a pas suffi à qualifier Android lors de la deuxième session. La troisième session ajoute des diagnostics anonymisés et une attente réseau bornée sans ouvrir les accès externes.

[Session suivante48968629722](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48968629722), commit de banc `8ce429fa5a38cbe8840104de8fdd2c588db9e323` : en cours à la rédaction. Elle ne modifie pas le binaire APK.

## Tableau mobile — résultats des sessions clôturées
| Mesure | Test7 | Test9 |
|---|---|---|
| Départs vidéo évaluables | 0 | 0 |
| Médiane / p95 première vraie image | NON MESURÉS | NON MESURÉS |
| Premier son en plein écran | NON MESURÉ | NON MESURÉ |
| Taux de démarrages réussis | NON MESURÉ | NON MESURÉ |
| Échecs / délais dépassés vidéo | NON ÉVALUABLES | NON ÉVALUABLES |
| Interruptions et durée sur10min | NON MESURÉES | NON MESURÉES |
| Images vidéo perdues | NON MESURÉES | NON MESURÉES |
| Reprise après coupure | NON MESURÉE | NON MESURÉE |

## Tableau TV — résultats des sessions clôturées
| Mesure | Test7 | Test9 |
|---|---|---|
| Départs vidéo évaluables | 0 | 0 |
| Médiane / p95 première vraie image | NON MESURÉS | NON MESURÉS |
| Premier son en plein écran | NON MESURÉ | NON MESURÉ |
| Taux de démarrages réussis | NON MESURÉ | NON MESURÉ |
| Échecs / délais dépassés vidéo | NON ÉVALUABLES | NON ÉVALUABLES |
| Interruptions et durée sur10min | NON MESURÉES | NON MESURÉES |
| Images vidéo perdues | NON MESURÉES | NON MESURÉES |
| Reprise après coupure | NON MESURÉE | NON MESURÉE |

Les données brutes des arrêts de préparation se trouvent dans les artifacts anonymisés des runs ci-dessus. Il n’existe pas encore de série de latences validée à joindre. Les deux vidéos Android demandées ne sont pas encore obtenues ; aucune animation de remplacement n’est utilisée comme preuve.

## Régressions et angles restant à qualifier
- Import, identité des variantes, favoris et retour de chaîne : preuves unitaires/widgets disponibles ; parcours Android réel encore à qualifier.
- Import total de la liste privée et lisibilité de tous ses groupes : non testés.
- Zapping rapide, fermeture réelle des connexions lors d’une ouverture HTTP lente et retour plein écran vers aperçu : validation native nécessaire.
- Les changements de groupe/favoris comportent des parcours linéaires de catalogue ; aucun coût de latence réel n’a été mesuré. Ce constat ne suffit pas à annoncer un problème de fluidité.
- Une course possible des favoris lors de deux actions très rapprochées n’a pas été reproduite sur Android.
- Les délais programmés de sélection et de focus ne sont pas des temps de décodage mesurés.

## Décision actuelle
Le binaire corrigé est disponible publiquement comme version de test. **La réparation de France2 et un gain de fluidité ne sont pas établis.** La validation native et le benchmark demandés restent ouverts jusqu’à production de mesures et de vidéos réelles.
