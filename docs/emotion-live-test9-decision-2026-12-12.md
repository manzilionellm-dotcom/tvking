# Emotion TV Test 9 — dossier de décision

Date : 12 décembre 2026. Brouillon actualisé après la troisième session Android.

**L’APK de test est publié et vérifié. Le parcours aperçu animé → plein écran animé → retour à la même chaîne animée a réussi une fois sur émulateur mobile et une fois sur émulateur Android TV avec une mire synthétique. France 2 réelle, les séries avant/après, le son, les dix minutes de lecture et les vidéos demandées restent non validés. Aucun gain chiffré n’est établi.**

Ce document actualise le [dossier au commit d745eddd37f3903668f784eb99df7b6ee43de9cb](https://github.com/manzilionellm-dotcom/tvking/blob/d745eddd37f3903668f784eb99df7b6ee43de9cb/docs/emotion-live-test9-decision-2026-12-12.md). Le commit du banc et le commit de construction de l’APK sont distincts.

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

Android 7/API 24 minimum ; lanceurs mobile et Leanback TV présents ; ARMv7, ARM64 et x86_64 inclus.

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

Sources épinglées au commit de l’APK : [aperçu et fermeture](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/live-preview.patch), [identité des entrées M3U](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/m3u-entry-identity.patch), [retour depuis le plein écran](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/fullscreen-return.patch).

### Aperçu sur une source limitée à une connexion

Le code initial quittait le démarrage de l’aperçu sans ouvrir de lecteur pour une ligne déclarée à une connexion. Le comportement est reproduit par les tests du composant. Le mode Emotion autorise désormais cet aperçu et attend la libération de la session précédente avant la transition. Les événements d’un ancien contrôleur ne peuvent plus valider la nouvelle sélection.

Le logo d’attente cesse de couvrir la surface après le signal de première image du moteur. L’état « En direct » exige une image rendue et une lecture active hors buffering. L’attente utilise « Connexion… » ; l’échec propose la reprise. Une image déjà rendue est conservée pendant une interruption. L’aperçu reste muet dans le réglage effectivement présent ; aucun sélecteur utilisateur de volume d’aperçu n’a été identifié dans cette version.

Les tests du composant prouvent ce défaut et sa correction. Le parcours Android synthétique décrit plus bas apporte une première observation du candidat en fonctionnement. **Ces éléments ne démontrent pas que la source privée fournie déclare une seule connexion, ni que ce défaut était la cause précise du cas France 2.** La fermeture réseau est renforcée sur le chemin d’aperçu et de passage au plein écran inspecté ; elle n’est pas déclarée universellement garantie pour tous les lecteurs historiques, toutes les réponses HTTP lentes ou tous les formats de source.

### Identité des variantes M3U

Le test synthétique reproduit deux entrées à URL distincte partageant une identité de lecture lorsque les métadonnées EPG/nom/groupe se recoupent. Cette collision pouvait coupler sélection et favoris.

Dans Emotion, l’identité d’entrée devient un SHA-256 du tuple URL originale, nom et groupe ; l’identifiant EPG reste séparé. Les parseurs complet et progressif suivent la même règle. L’identité demeure stable si le tuple est inchangé, même après réordonnancement. Une rotation d’URL ou de jeton modifie cette identité : aucune migration ambiguë des favoris n’est inventée. L’import Xtream dispose déjà de ses identifiants de flux distincts ; le chemin réel utilisé par la liste privée reste inconnu.

### Retour depuis le plein écran

Le lecteur transmet la dernière chaîne sélectionnée pendant le zapping. Au retour, l’écran vérifie que cette entrée appartient encore à la source autorisée, la rétablit et rend le focus TV à cette chaîne. Un test a aussi reproduit le cas où une restauration de focus tardive remplaçait cette sélection ; cette restauration est invalidée. Il s’agit de restituer la dernière sélection, même si sa lecture a échoué, sans la présenter comme une image rendue. La qualification Android ci-dessous vérifie le retour à la même chaîne ; le parcours complet avec changement de chaîne dans le plein écran reste à exécuter sur Android.

## Travail récent préservé et évolution ultérieure

La branche Emotion a avancé depuis Test7 : identité visuelle et ouverture Test8, corrections de tests, focus du bandeau d’import TV et accès « Mes listes ». Le candidat inclut le travail amont jusqu’à `8abb6ae28378c9e73b9a6f9b54fa85e7fba32ef0`.

**Limite chronologique : l’APK livré ne contient pas le travail ajouté ultérieurement à cette base.** La lecture de la PR305 a identifié un nouveau commit, `181565f518c33819b0ac3e17f3a2c5f312e4f961`, dont le parent direct est `8abb6ae2`. Il modifie seulement `android-app/ci/mobile/emotion/launch-identity.patch` et `android-app/ci/emotion_review/smoke.py`. Il change l’ordre d’ouverture de « Modifier le lien » et de disparition du bandeau, rétablit le focus TV dans « Ajouter une liste », et adapte la vérification d’import lent dans son banc. Il ne modifie pas les correctifs de lecteur, d’identité M3U ou de retour de chaîne de Test9. [Différence amont vérifiée](https://github.com/manzilionellm-dotcom/tvking/compare/8abb6ae28378c9e73b9a6f9b54fa85e7fba32ef0...181565f518c33819b0ac3e17f3a2c5f312e4f961).

La PR306 reste ouverte en brouillon, avec `d745eddd` comme tête lors de cette lecture, et cible la branche Emotion désormais à `181565f5`. GitHub indiquait une fusion textuelle possible (`mergeable=true`, état `clean`). Cela ne valide pas l’assemblage applicatif de ces changements ensemble : aucun rebase, aucune intégration ni nouvelle compilation de ce commit amont n’a été effectué pour ce dossier. Le binaire Test9 reste épinglé à `009ca409`.

Cette intervention n’a pas redessiné le logo, les fonds ni l’animation. Les changements de présentation intermédiaires font néanmoins partie de la différence globale Test7/Test9 : un éventuel écart mesuré ne pourra pas être attribué au seul patch d’aperçu.

La PR305 vise une branche 7 MOTION. Elle n’a pas été fusionnée. La PR306 cible la branche Emotion afin de préserver cette séparation.

## Validation déjà acquise

Le build de l’APK a réussi avec **140 tests Flutter unitaires et de widgets**. L’intégrité ZIP, l’identité, les trois architectures, le lanceur TV et la signature v2 ont été contrôlés. L’APK téléchargé publiquement est le même binaire.

Ces contrôles ne sont pas des mesures de première image, de premier son ou de fluidité Android. Le retest historique de Test7 et le smoke historique contre Test2 ne sont pas utilisés comme preuve de la liste privée ni comme benchmark avant/après actuel.

## Liste privée

Aucun contenu de la liste n’a été intégré à Git, à l’APK, à la CI, au site de téléchargement ou aux preuves publiques. Les contrôles locaux du contenu livré n’ont trouvé aucune occurrence des motifs secrets fournis.

Les demandes directes locales n’ont pas fourni de M3U exploitable : réponse HTTP884, sans contenu de playlist. **INCERTAIN :** il n’est pas établi si l’origine est le fournisseur, le réseau ou l’environnement de test. Il ne faut en déduire ni panne du compte, ni défaut de codec, ni blocage régional ou DRM.

France 2, TF1 et France 3 réelles restent donc non validées. Le nombre de variantes France 2, leurs codecs, leurs groupes et le nombre total d’entrées réelles sont inconnus. Aucun autre flux n’a été présenté comme France 2.

## Session Android effectivement observée

La [troisième session, run 48968629722](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48968629722), a utilisé le banc au commit `8ce429fa5a38cbe8840104de8fdd2c588db9e323`. Ce commit ne change pas l’APK construit à `009ca409`. Les preuves ci-dessous proviennent des JSON exportés de cette session ; les six liens de qualification et de référence ont répondu HTTP 200 lors de la rédaction.

| Condition réellement utilisée | Mobile | Android TV |
|---|---|---|
| Android | API 30, image google_apis x86_64 | API 36, image android-tv x86_64 |
| Appareil et commandes | Émulateur en paysage, actions tactiles via ADB | Émulateur Leanback, D-pad et OK via ADB |
| Exécution | KVM, 2 vCPU, 3 072 MiB, SwiftShader | KVM, 2 vCPU, 3 072 MiB, SwiftShader |
| Version de l’émulateur | 37.3.10.0, build 16970787 | 37.3.10.0, build 16970787 |
| Source | Mire locale FFmpeg H.264/AAC, 640 × 360, 25 images/s | Mire indépendante, même format |
| Catalogue | 603 entrées synthétiques dans 13 groupes | Même structure synthétique |
| Réseau | Proxy TCP limité aux sources locales du banc | Proxy TCP limité aux sources locales du banc |
| Lecture concurrente | Lecteurs successifs sur la source de ce runner | Lecteurs successifs sur la source de ce runner |
| Appareil physique | Aucun | Aucun |
| Son de l’aperçu | Muet | Muet |

Les deux plateformes disposent de runners et de mires distincts. Les versions Test7, Test9 et le lecteur de référence d’une même plateforme ont utilisé le même AVD et la même mire autorisée. Ces conditions locales ne reproduisent pas les contraintes du fournisseur privé, le débit Internet réel ou le matériel d’un téléviseur.

Le catalogue synthétique contient des entrées destinées à l’épreuve d’import et de navigation. **603 entrées importées ne signifient pas 603 chaînes lues.** Le témoin de lecture observé ici est `witness_B` ; aucune chaîne commerciale ne lui est substituée.

## Tableau mobile — qualification observée, une seule répétition

Une qualification consiste en un parcours avec plusieurs étapes successives. Ses trois étapes ne constituent pas trois essais de démarrage indépendants.

| Vérification | Test7, code 11 | Test9, code 13 | Limite de l’observation |
|---|---|---|---|
| Qualifications lancées | 1 | 1 | Aucune série statistique |
| Import du catalogue | 603/603 confirmées par le banc | 603/603 confirmées par le banc | Catalogue synthétique uniquement |
| Sélection du témoin B | Sélection confirmée | Sélection confirmée | Vérification de l’interface après observation |
| Vidéo dans l’aperçu | 0 réussite, 1 délai dépassé à 20 s | 1 réussite sur 1 observation | Marqueurs et mouvement exigés |
| Passage volontaire au plein écran | Vidéo animée observée | Vidéo animée observée | Observation commencée après l’action ; latence d’ouverture non mesurée |
| Retour | Même sélection conservée ; aperçu sans vidéo confirmée avant 20 s | Même sélection conservée ; vidéo animée dans l’aperçu | Aucun zap dans le plein écran dans cette qualification |
| Statut du parcours | `partial` | `pass` | Ne vaut pas validation des autres scénarios |
| Essais des séries froides / chaudes | 0 / 0 | 0 / 0 | Séries non exécutées |
| Médiane / p95 | NON CALCULÉS | NON CALCULÉS | Une observation ne permet pas la comparaison demandée |
| Premier son | NON MESURÉ | NON MESURÉ | Chemin audio hôte non qualifié |
| Interruptions et durée sur 10 min | NON MESURÉES | NON MESURÉES | Lecture longue non exécutée |
| Images vidéo perdues | NON MESURÉES | NON MESURÉES | Aucun compteur de décodeur exploité |
| Reprise après coupure | NON MESURÉE | NON MESURÉE | Coupure contrôlée non exécutée |

Preuves : [qualification mobile Test7](https://emotiontv.vercel.app/evidence/phone/baseline-qualification/qualification.json), [qualification mobile Test9](https://emotiontv.vercel.app/evidence/phone/candidate-qualification/qualification.json).

**Interprétation établie :** sur le témoin local de ce seul parcours mobile, Test7 obtient une vidéo dans le plein écran mais aucune vidéo confirmée dans l’aperçu pendant les deux fenêtres de 20 s. Test9 obtient la vidéo dans les trois étapes. Cela circonscrit l’échec Test7 observé au chemin d’aperçu dans ce scénario. Cela n’établit ni la cause du cas France 2 privé, ni un taux de fiabilité, ni un gain de démarrage.

Le lecteur indépendant mpv Android `2026-09-17-release`, épinglé par SHA-256 `347cef5d0c2fe76ec95e19685597ad5d208e5309cc0642d51ae656b125ce1d07`, n’a pas montré la mire animée avant 30 s sur mobile. Une ouverture de source a été enregistrée, sans refus pour chevauchement. Le champ global `completed` indique la fin de la procédure ; le résultat vidéo est bien `timeout`. **INCERTAIN :** la raison de l’image noire reste en diagnostic. Une ouverture HTTP ne prouve pas le décodage. La série comparative mobile s’est arrêtée à cette qualification de référence. [Résultat mpv mobile](https://emotiontv.vercel.app/evidence/phone/reference/reference-result.json).

## Tableau Android TV — qualification observée, une seule répétition

| Vérification | Test7, code 11 | Test9, code 13 | Limite de l’observation |
|---|---|---|---|
| Qualifications lancées | 1, bloquée avant la lecture | 1 | Aucune série statistique |
| Import du catalogue | 603 entrées visibles dans la capture ; qualification interrompue | 603/603 confirmées par le banc | Le JSON Test7 n’a pas atteint son contrôle final d’import |
| Navigation avant sélection | Le banc ne parvient pas à atteindre « Close » au D-pad | Sélection B et focus B confirmés | Blocage du parcours de banc Test7 |
| Vidéo dans l’aperçu | NON ÉVALUÉE ; aucune sélection chronométrée | 1 réussite sur 1 observation | Ne pas compter Test7 comme un délai vidéo dépassé |
| Passage volontaire au plein écran | NON EXÉCUTÉ | Vidéo animée observée | Observation après l’action ; latence non mesurée |
| Retour | NON EXÉCUTÉ | Même sélection et même focus ; aperçu animé | Aucun zap dans le plein écran dans cette qualification |
| Statut du parcours | `blocked`, `dpad_target_unreachable` | `pass` | Qualification Test7 incomplète |
| Essais des séries froides / chaudes | 0 / 0 | 0 / 0 | Séries non exécutées |
| Médiane / p95 | NON CALCULÉS | NON CALCULÉS | Aucune comparaison avant/après TV recevable |
| Premier son | NON MESURÉ | NON MESURÉ | Chemin audio hôte non qualifié |
| Interruptions et durée sur 10 min | NON MESURÉES | NON MESURÉES | Lecture longue non exécutée |
| Images vidéo perdues | NON MESURÉES | NON MESURÉES | Aucun compteur de décodeur exploité |
| Reprise après coupure | NON MESURÉE | NON MESURÉE | Coupure contrôlée non exécutée |

Preuves : [qualification TV Test7](https://emotiontv.vercel.app/evidence/tv/baseline-qualification/qualification.json), [qualification TV Test9](https://emotiontv.vercel.app/evidence/tv/candidate-qualification/qualification.json). La capture `tv/baseline-qualification/blocked-ui.png` de l’export du run montre « Chaînes · 603 », « Playlist ready », « 603 channels » et le bouton « Close ». Elle confirme l’import visible ; elle ne démontre pas à elle seule qu’aucun utilisateur ne pourrait atteindre ce bouton.

mpv Android a rendu la même mire animée sur cet AVD TV : une qualification, une ouverture de source, aucun refus pour chevauchement. La validation de référence TV est donc acquise pour ce témoin, dans ce seul essai. La série TV s’est arrêtée car le parcours Test7 n’avait pas atteint une sélection qualifiée. [Résultat mpv TV](https://emotiontv.vercel.app/evidence/tv/reference/reference-result.json).

**La fluidité d’un émulateur n’est pas celle d’une vraie TV.** Aucun résultat de cette session ne valide un téléviseur physique, un flux HD/HEVC ou les chaînes de la liste privée.

## Valeurs brutes d’observation anonymisées

Les nombres ci-dessous recopient les champs JSON. `ttff_observed_upper_ms` est une borne d’observation par captures ADB de l’image témoin, ensuite confirmée par mouvement. `motion_confirmed_ms` indique le moment de cette confirmation. Ils incluent les coûts et intervalles de capture ; ils ne sont pas un horodatage natif exact du premier pixel affiché.

Pour l’aperçu initial seulement, l’origine est la commande de sélection. Pour le plein écran et le retour, l’observateur a démarré **après** l’action : ces nombres ne mesurent donc pas « action → première image ». Le JSON indique explicitement `fullscreen_startup_latency_measured=false` et `return_startup_latency_measured=false`. Une valeur `null` signifie « absente », jamais zéro.

### Mobile — données du parcours unique

| Version / étape | Statut | Origine | Borne image, ms | Mouvement confirmé, ms | Fenêtre maximale |
|---|---|---|---:|---:|---|
| Test7, aperçu B | timeout | Commande de sélection | null | null | 20 s |
| Test7, plein écran | success | Observateur après action | 781.406 | 1999.111 | — |
| Test7, retour aperçu | timeout | Observateur après action | null | null | 20 s |
| Test9, aperçu B | success | Commande de sélection | 2082.614 | 2589.705 | — |
| Test9, plein écran | success | Observateur après action | 816.082 | 1869.004 | — |
| Test9, retour aperçu | success | Observateur après action | 470.050 | 1476.589 | — |
| mpv, témoin B | timeout | Commande de sélection | null | null | 30 s |

### Android TV — données du parcours unique

| Version / étape | Statut | Origine | Borne image, ms | Mouvement confirmé, ms | Fenêtre maximale |
|---|---|---|---:|---:|---|
| Test7, toutes étapes vidéo | Non exécutées | — | null | null | — |
| Test9, aperçu B | success | Commande de sélection | 3173.663 | 4090.878 | — |
| Test9, plein écran | success | Observateur après action | 1221.612 | 2644.982 | — |
| Test9, retour aperçu | success | Observateur après action | 739.888 | 1714.902 | — |
| mpv, témoin B | success | Commande de sélection | 2565.193 | 3304.718 | — |

**Aucun pourcentage de gain, aucune médiane et aucun p95 ne sont calculés à partir de ces valeurs.** L’ordre de cette qualification préalable était Test7, Test9, référence ; ce parcours n’est pas une série alternée ABBA. Il ne démontre pas séparément un démarrage à froid et un zapping à chaud.

## Ce qui reste du protocole avant/après

Le protocole préparé vise 20 départs froids et 20 zaps chauds par version et plateforme, par blocs de cinq en alternant AB puis BA. Il exclut des latences froides tout essai où la source s’est ouverte avant la sélection. Un zap chaud nécessite une image animée de la chaîne précédente ; sinon le démarrage de l’ancre est un échec de préparation, pas un zap exécuté.

Ces séries n’ont pas commencé lors de la troisième session. Le taux de démarrages de la série, ses échecs, ses délais dépassés, sa médiane et son p95 restent donc **NON MESURÉS**. Les deux délais de l’aperçu mobile Test7 sont visibles dans la qualification ci-dessus ; ils ne sont pas convertis en vingt échecs, ni omis pour rendre le résultat favorable.

Le protocole prévoit aussi 600 s de lecture par version, une coupure contrôlée de 20 s et une reprise automatique sans action utilisateur. Ces étapes restent non exécutées. Les interruptions très courtes entre captures pourraient échapper à l’observation ; les statistiques `gfxinfo` de la fenêtre ne remplacent pas un compteur d’images vidéo perdues.

Le serveur audio hôte PulseAudio est disponible, mais sa capture n’est pas qualifiée. Aucun premier son n’a été mesuré. L’aperçu est muet ; un futur essai audio doit partir d’une ouverture volontaire du plein écran avec son actif et distinguer le signal PCM hôte d’un haut-parleur physique.

Les deux courtes vidéos Android demandées ne sont pas obtenues. Les captures ayant permis la qualification ne les remplacent pas. Les enregistrements de démonstration sont prévus dans une phase distincte des mesures pour ne pas en allonger les temps.

## Arrêts du banc et portée du verdict

| Session | Mobile | TV | Conséquence |
|---|---|---|---|
| [48967156872](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967156872) | Qualification proxy refusée | Qualification proxy refusée | Aucun lecteur lancé |
| [48967766674](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967766674) | Sondes sans connexion observée au proxy | Démarrage AVD expiré après 600 s | Aucun lecteur lancé |
| [48968629722](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48968629722) | Test9 qualifié ; référence vidéo non qualifiée | Test9 et référence qualifiés ; parcours Test7 bloqué | Séries, lecture longue, audio et clips non exécutés |

Les deux premières sessions représentent quatre jobs arrêtés, répartis en trois catégories de blocage d’infrastructure. Aucun de ces arrêts ne compte dans un taux de démarrage vidéo de l’app. Dans la troisième session, les résultats positifs du candidat restent disponibles même si le run global est bloqué.

Les contrôles candidats supplémentaires `candidate_demo`, `candidate_fullscreen_return` avec zap et `variants` portent encore le statut `not_executed`. Le `pass` des deux qualifications Test9 ne doit pas être présenté comme un `pass` de l’ensemble de cette grille.

## Régressions vérifiées et angles restant ouverts

| Sujet | Preuve acquise | Limite ou action restante |
|---|---|---|
| Aperçu → plein écran → retour | Tests du composant ; une qualification Android animée par plateforme | Répétitions, zapping rapide et source privée |
| Retour à la dernière chaîne après zap plein écran | Tests Flutter tactiles/TV, gardes de source et de focus | Parcours natif avec un changement A → B pas encore exécuté |
| Import | 603 entrées synthétiques visibles sur les quatre installations ; contrôle du banc terminé sur les deux Test9 et le Test7 mobile | Pas d’import de la liste privée, pas d’inspection exhaustive des groupes |
| Variantes M3U distinctes et EPG | Tests de parseur complet/progressif et de sélection | Pas de variantes France 2 réelles identifiées |
| Favoris indépendants | Tests de stockage et de sélection synthétiques | Parcours Android dédié non exécuté ; migration ancienne installation non incluse |
| Connexions sérielles | Barrières et tests sur le chemin corrigé ; lecteur de référence lancé en série | Réponses HTTP lentes, tous formats et chemins historiques non couverts par ce seul essai |
| Grandes listes | Listes virtualisées ; parcours linéaires de catalogue lors des changements de groupe/favoris identifiés dans le code | Coût et fluidité non mesurés ; ne pas convertir ce constat en défaut observé |
| Actions de favoris très rapprochées | Course possible identifiée à la lecture du code | Hypothèse non reproduite sur Android |
| Délais de sélection et de reprise | Anti-rebond prévu : 250 ms mobile, 800 ms TV ; attente de retour de 1,8 s | Délais programmés, pas mesures du décodeur ; peuvent être étendus selon le mode de l’app |
| Rotation d’URL M3U | Identité stable pour un tuple URL/nom/groupe inchangé | Changement d’URL, de jeton, de nom ou de groupe : nouvelle identité, reprise des favoris non garantie |
| Focus « Modifier le lien » | Correction amont nouvelle identifiée à `181565f5` | Non incluse dans l’APK Test9 épinglé ; ne pas la déclarer validée avec ce binaire |

## Décision actuelle

Le binaire corrigé est disponible publiquement comme version de test. L’observation Android acquise est précise : **un parcours animé aperçu → plein écran → retour réussi sur chacune des deux plateformes, avec une mire locale autorisée**.

**La réparation de France 2, TF1 ou France 3 et un gain de performance ne sont pas établis.** La liste privée reste inaccessible dans cet environnement, la comparaison indépendante mobile demeure bloquée, le parcours Test7 TV doit être qualifié, et les répétitions, lectures de dix minutes, coupures, mesures audio et deux clips restent à fournir. Les statistiques absentes restent absentes ; elles ne sont ni remplacées par les tests Flutter ni par les captures de qualification.

La publication autorisée concerne l’APK de test Emotion. Aucune soumission Play Console n’est établie, aucune fusion n’a été effectuée dans cette intervention et aucun changement de production 7 MOTION ou Atlas n’est inclus.

