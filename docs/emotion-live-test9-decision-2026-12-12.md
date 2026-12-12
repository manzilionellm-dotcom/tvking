# Emotion TV Test 9 — dossier de décision

**DOSSIER DE TEST — benchmark QA4 mobile et TV contre-vérifié ; résultats, échecs et limites conservés.**

Date : 12 décembre 2026. Les données QA4 mobiles et TV ont été lues et recalculées depuis les fichiers extraits. Les contrôles indépendants ont comparé 311 valeurs ou structures pour le mobile et 402 pour la TV, sans désaccord. Les sources brutes, les essais non exécutés et les limites sont conservés.

## Résultat et périmètre

**L’APK Test9 est disponible et son intégrité a été vérifiée. Trois défauts de source ont été corrigés : aperçu neutralisé sur une ligne à une connexion, collision d’identité entre variantes M3U et retour à une ancienne chaîne après un zap en plein écran. Le build a passé 140 tests Flutter.**

**Sur chaque émulateur, mobile et TV, avec une mire locale, Test9 a réussi 20/20 départs d’aperçu à froid et 20/20 zaps chauds. Test7 a dépassé le délai de 20 s dans ses 20 départs d’aperçu à froid par plateforme ; aucun zap chaud Test7 n’a été exécuté faute d’ancre vidéo qualifiée.** Test9 a aussi réussi le parcours avec zap plein écran puis retour à la dernière chaîne, ainsi que l’indépendance de deux variantes/favoris neufs. Le premier son reste non mesuré et la reprise après coupure non chronométrable. Aucun gain chiffré de latence ou de fluidité n’est établi. Le retour après zap est également validé sur TV, où le mauvais retour de Test7 a été reproduit. Les compléments de rafales et de diagnostic audio sont rapportés séparément.

**France 2, TF1 et France 3 réelles restent non validées.** Le dernier contrôle, le 12 décembre à **14 h 09 min 46 s CET**, consiste en une seule nouvelle requête locale, sans lecteur ni suivi de redirection : HTTP884, **zéro octet**, aucune M3U récupérée. Un en-tête `envoy` a été observé ; il ne suffit pas à attribuer la réponse au fournisseur. **INCERTAIN :** l’origine — fournisseur, réseau ou environnement — n’a pas été établie. Aucun résultat synthétique ci-dessous ne démontre la réparation de ces chaînes. [Reçu du contrôle local, expurgé](https://emotiontv.vercel.app/source-access-check.json). Aucune nouvelle tentative fournisseur n’est prévue dans cette intervention ; aucune donnée de la liste n’a été transférée au banc partagé.

La publication ultérieurement autorisée concerne l’APK de test Emotion. Il ne s’agit pas d’une soumission Play Console. Aucun changement de production 7 MOTION ou Atlas n’est inclus dans cette livraison.

## APK livré et référence

[Télécharger Emotion TV Test9 — APK direct](https://emotiontv.vercel.app/Emotion-TV-Test-9.apk) · [Page du benchmark Test9](https://emotiontv.vercel.app/live-test9/)

| Élément | Référence Test7 | Candidat Test9 |
|---|---|---|
| Version | 0.4.0-emotion-test.7 | 0.4.0-emotion-test.9 |
| Code | 11 | 13 |
| Package | com.manzilionellm.tvking.emotionreview3 | Identique |
| Build | [48946893023](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48946893023) | [48965435013](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48965435013) |
| Artifact d’origine | 16604943800 | 16612653674 |
| Taille vérifiée du candidat | — | 200 356 364 octets |

Commit applicatif/recette Test7 : `441e53b37a3d7ba71e26f814af13c2bb584003e5`.

SHA-256 APK Test7 : `6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208`.

Commit de la recette APK Test9 : `009ca4098ef934e8729afa4f97b8fa02772faa99`.

SHA-256 APK Test9 : `de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b`.

Certificat Test7, SHA-256 : `a591281f69b9b6e171f9af529e62e6607a4c1109122ce823e05b49b5039db2db`.

Certificat Android Debug Test9, SHA-256 : `e20223135a077ce325ed808dda45b5238352b0afc0c3c79a05d532f06d4c5a85`.

Les signatures différentes empêchent une mise à jour ordinaire de Test7 par Test9. Les essais utilisent une installation propre ; désinstaller l’ancien test efface ses données locales. **Des favoris créés et relus dans une installation neuve ne valident pas la migration des favoris existants.** Cette migration n’est pas incluse.

Le candidat accepte Android 7/API24 et versions suivantes ; les lanceurs mobile et Leanback TV ainsi que les architectures ARMv7, ARM64 et x86_64 ont été contrôlés. Le téléchargement public intégral a restitué exactement la taille et l’empreinte ci-dessus. La signature v2 est vérifiée. Les trois bibliothèques Flutter natives comparées sont identiques à celles de Test7 ; cela ne signifie pas que les deux applications sont identiques.

## Causes prouvées et changements

Les corrections sont appliquées par la recette effective sous `android-app/ci/mobile/emotion/`, dans le commit qui a construit l’APK.

| Défaut établi par la source et les tests | Comportement corrigé | Portée de la preuve |
|---|---|---|
| L’aperçu quittait son démarrage sur une ligne déclarée à une connexion, sans lecteur ni échéance d’échec | Le mode Emotion ouvre l’aperçu après libération de la session précédente ; les événements obsolètes sont écartés | Test de reproduction et tests du composant ; validation Android à détailler ci-dessous |
| Des variantes M3U partageant le même identifiant EPG pouvaient partager l’identité de lecture | Identité Emotion dérivée du SHA-256 du tuple URL originale, nom et groupe ; identifiant EPG conservé séparément | Parseurs complet/progressif, réordre, sélection et favoris synthétiques |
| Le retour du plein écran pouvait rétablir une ancienne chaîne après un zap | Transmission de la dernière chaîne sélectionnée, contrôle de sa source et restauration du focus TV, même si sa lecture a échoué | Tests tactiles/TV ; parcours Test9 B → A → retour A réussi une fois par plateforme ; mauvais retour Test7 reproduit sur TV |

Sources épinglées : [aperçu et fermeture](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/live-preview.patch), [identité M3U](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/m3u-entry-identity.patch), [retour plein écran](https://github.com/manzilionellm-dotcom/tvking/blob/009ca4098ef934e8729afa4f97b8fa02772faa99/android-app/ci/mobile/emotion/fullscreen-return.patch).

Le logo est retiré après la première image signalée par le moteur. « En direct » exige aussi une lecture active sans buffering. L’attente affiche « Connexion… », y compris pendant l’anti-rebond ; l’échec permet de réessayer. L’aperçu est configuré muet dans la source de cette version ; le silence réel doit être qualifié par une chaîne audio validée. Le son doit donc être qualifié séparément après ouverture volontaire du plein écran. Les AVD utilisent une locale système anglaise : les captures natives montrent notamment « Connecting… » et « Playback unavailable ». Les traductions françaises « Connexion… » et « Lecture indisponible » sont présentes dans la source ; leur affichage natif en locale française n’a pas fait l’objet d’un parcours séparé.

La fermeture est renforcée sur le chemin aperçu/plein écran inspecté. Elle n’est pas déclarée universellement garantie pour tous les lecteurs historiques, formats ou réponses réseau lentes. L’identité M3U reste stable au réordre si son tuple est inchangé ; une rotation d’URL ou de jeton, ou un changement de nom/groupe, produit une nouvelle identité. Deux tuples strictement identiques représentent la même entrée. Aucun choix arbitraire de variante ni migration ambiguë des favoris n’est ajouté. Le chemin Xtream possède déjà ses identifiants de flux ; le chemin réel de la playlist privée n’a pas été déterminé.

## Travail amont conservé et limite chronologique

Test9 contient le travail Emotion amont jusqu’à `8abb6ae28378c9e73b9a6f9b54fa85e7fba32ef0`, notamment l’identité et l’ouverture Test8 ainsi que les corrections de focus du bandeau et de « Mes listes ». Cette intervention n’a pas refait les visuels. **Test9 inclut donc des changements amont Test8 : la comparaison globale Test7/Test9 ne peut pas attribuer un éventuel écart au seul correctif d’aperçu.**

L’APK livré **ne contient pas** les commits `181565f518c33819b0ac3e17f3a2c5f312e4f961`, `543e1aa483c528f6837bb50272f222bfe0b90ba7` ou `709fc9773974212ffb2f83e11524ea9773c091f0`, ajoutés ensuite sur la branche Emotion :

- `181565` modifie l’ordre d’ouverture de « Modifier le lien », le focus TV dans l’ajout de liste et son scénario d’import lent. [Différence depuis 8abb](https://github.com/manzilionellm-dotcom/tvking/compare/8abb6ae28378c9e73b9a6f9b54fa85e7fba32ef0...181565f518c33819b0ac3e17f3a2c5f312e4f961).
- `543e1aa` modifie seulement `android-app/ci/emotion_review/smoke.py` et `android-app/docs/emotion-qa-request.json` : meilleure capture du logo pendant au plus 1,8 s et demande de retest de l’APK Test8 exact. Il ne change ni Dart/Kotlin ni nos trois patches. [Différence depuis 181565](https://github.com/manzilionellm-dotcom/tvking/compare/181565f518c33819b0ac3e17f3a2c5f312e4f961...543e1aa483c528f6837bb50272f222bfe0b90ba7).

Le commit `709fc977` ajoute seulement 121 lignes dans `android-app/docs/EMOTION-TEST-8-VALIDATION.md`, le journal de validation de Test8. Il ne modifie aucun code applicatif, workflow ou correctif de cette livraison. Les chiffres et vidéos de Test8 ne sont pas ajoutés aux effectifs Test7/Test9. [Comparaison du dernier avancement](https://github.com/manzilionellm-dotcom/tvking/compare/543e1aa483c528f6837bb50272f222bfe0b90ba7...709fc9773974212ffb2f83e11524ea9773c091f0).

À la dernière vérification, la PR305 était toujours ouverte, en brouillon et non fusionnée, à `709fc977`, avec une base 7 MOTION. La [PR306](https://github.com/manzilionellm-dotcom/tvking/pull/306) cible la branche Emotion. Aucun rebase, aucune fusion ni reconstruction de Test9 avec ces trois commits ultérieurs n’est affirmé ici. Les commits du banc QA sont distincts du commit de l’APK.

### Version consolidée 14 publiée pendant le benchmark

Une autre intervention a publié `0.4.0-consolidation.1`, code14, pendant l’exécution des mesures. Son [APK consolidé14](https://emotiontv.vercel.app/Emotion-TV-Consolidee-14.apk), sa [page d’accueil](https://emotiontv.vercel.app/) et ses [métadonnées](https://emotiontv.vercel.app/release.json) sont conservés. Cette livraison ajoute Test9 et son dossier à côté ; elle ne remplace pas le binaire14.

L’APK14 vient du commit `febec32ecc20beed9a5aeb7636ef496b377aa333`, run `48975126655`, artifact `16617323376`. Il mesure 198233185 octets et porte le SHA-256 `b3e214efd2733b9ee1328cb3576c2e8198d2fd6848bcbe1a8382b0a559d69599`. Ses trois patches d’aperçu, d’identité M3U et de retour sont identiques à ceux de Test9. Sa [recette](https://github.com/manzilionellm-dotcom/tvking/blob/febec32ecc20beed9a5aeb7636ef496b377aa333/android-app/ci/mobile/emotion/consolidation/recipe.json) ajoute ensuite d’autres modifications, notamment de fermeture et de migration de favoris. **Les mesures, vidéos, 140 tests et limites d’implémentation décrits pour Test9 ne constituent donc pas une validation du binaire14.** Aucun de ses propres tests n’est ajouté aux effectifs ci-dessous. Le dossier conservé est consultable sous `/live-test9/` et les métadonnées Test9 sous `/live-test9/release.json`.

Test9 n’est pas présenté comme la version au numéro le plus élevé : c’est exactement le candidat corrigé comparé ici à Test7. Les signatures des builds de test diffèrent ; une installation propre doit préserver au préalable les listes et réglages que l’utilisateur souhaite réimporter.


## Conditions et méthode de mesure

| Condition | Mobile | Android TV |
|---|---|---|
| Configuration | Mesurée : sdk_gphone_x86_64, Android 11/API30, google_apis x86_64, paysage | Mesurée : sdk_google_atv64_x86_64, Android 16/API36, android-tv x86_64, 1920 × 1080 |
| Commandes | Toucher via ADB | D-pad et bouton OK via ADB |
| Appareil réel | Aucun | Aucun |
| Source de test | Mire locale générée, H.264/AAC, 640 × 360, 25 images/s | Mire indépendante de même format |
| Catalogue synthétique importé | 603 entrées, 13 groupes | 603 entrées, 13 groupes |
| Paramètres de QA4 | KVM, SwiftShader, 2 vCPU, 3 072 MiB ; émulateur 37.3.10.0, build 16970787 | KVM, SwiftShader, 2 vCPU, 3 072 MiB ; même version d’émulateur |

Une même plateforme compare les deux APK sur le même AVD, la même source locale et les mêmes paramètres, par blocs de cinq en alternant AB puis BA. Les deux runners utilisent des sources distinctes ; les lecteurs d’une même source sont arrêtés successivement. **Ce réseau local ne représente pas le réseau du fournisseur ni la fluidité d’un téléphone ou téléviseur physique.** Aucun codec HD/HEVC privé n’est qualifié.

Le protocole vise **20 départs froids et 20 zaps chauds par version et plateforme**. Un départ précédé d’une ouverture de source n’entre pas dans la population froide admissible. Un zap chaud exige une image animée de l’ancre précédente ; une ancre en échec ne devient pas un zap exécuté. Une mauvaise sélection ou un échec du banc reste distinct d’un délai vidéo dépassé. La sélection est vérifiée ; sur TV, le focus attendu l’est aussi.

La preuve vidéo exige les quatre marqueurs colorés de la mire, puis du mouvement dans deux zones protégées, hors spinner et commandes. Le seuil de mouvement est **0,02 dans chacune des deux zones**, après normalisation des changements uniformes ; un pixel est compté comme changé au-delà d’un écart de 16 niveaux. Un logo, un état « prêt », un spinner ou un fondu ne suffisent pas. Une variation réelle mais inférieure au seuil peut produire une alerte : cette limite compte pour la lecture longue ci-dessous. **Les temps tirés des captures sont des bornes supérieures d’observation incluant ADB et la capture, pas des événements natifs exacts de première image.** Une observation démarrée après une action ne mesure pas la latence complète de cette action. Les APK ne portent aucune instrumentation ou profileur ajouté ; la capture PNG externe a néanmoins un coût significatif, mesuré ci-dessous. Les clips sont enregistrés dans une phase distincte des séries.

Les médianes et p95 portent uniquement sur les démarrages réussis admissibles ; le p95 suit le rang supérieur `ceil(0,95 × n)`. Les délais dépassés et échecs sont présentés séparément. Le taux de réussite utilise le nombre d’essais admissibles comme dénominateur, jamais les 20 essais prévus lorsque certains n’ont pas été exécutés. La contre-vérification ne fournit aucun gain de latence ou de fluidité comparable à annoncer.

## Résultats mobile — QA4

Session [48971736812](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48971736812), job `150623874829` terminé avec succès ; résultat exporté `execution_complete`. **337 fichiers extraits ont des tailles et SHA conformes au manifeste.** La relecture indépendante a effectué 311 comparaisons numériques/de schéma, sans désaccord ; un tri direct du JSONL confirme les statistiques de démarrage. Le succès du job ne transforme pas les mesures audio ou de reprise absentes en réussites.

### Démarrages et zapping chaud

| Version / mode | Actions / admissibles | Succès admissibles | Timeouts admissibles / tous | Médiane borne (ms) | p95 borne (ms) |
|---|---:|---:|---:|---:|---:|
| Test7 — froid | 20 / 20 | 0/20, soit 0 % observé | 20 / 20 | NON CALCULABLE | NON CALCULABLE |
| Test9 — froid | 20 / 20 | 20/20, soit 100 % observé | 0 / 0 | 2201,425 | 2351,117 |
| Test7 — zap chaud | 0 / 0 | NON MESURÉ | Aucun zap chronométré | NON CALCULABLE | NON CALCULABLE |
| Test9 — zap chaud | 20 / 20 | 20/20, soit 100 % observé | 0 / 0 | 2270,336 | 2488,292 |

**Test7 chaud : une préparation en échec, puis 19 cas déclarés non exécutés.** Ces 20 cas ne deviennent pas 20 zaps échoués. Le JSONL contient 61 observations : 60 actions chronométrées et une préparation en échec ; les 19 cas non exécutés complètent les 80 cas prévus. Aucun départ froid préchauffé, aucune erreur du banc ni de vérification de sélection n’affecte ces séries. Les 40 départs froids ont un compteur d’ouverture avant sélection égal à zéro. Les huit blocs d’import et l’alternance AB puis BA sont vérifiés.

L’effectif de chaque médiane/p95 Test9 est 20 ; celui des latences réussies Test7 est zéro. **Aucune différence de médiane ni amélioration en pourcentage ne peut être calculée avec une référence sans réussite.** L’observation établie est le passage de 0/20 à 20/20 départs d’aperçu réussis sur cette mire et cet émulateur, avec les limites d’effectif et de méthode annoncées.

Preuves immuables : [JSONL brut des 61 observations](https://emotiontv.vercel.app/evidence/run-48971736812/phone/startup/raw-results.jsonl), [résumé et 19 cas non exécutés](https://emotiontv.vercel.app/evidence/run-48971736812/phone/startup/summary.json), [imports par bloc](https://emotiontv.vercel.app/evidence/run-48971736812/phone/startup/imports.jsonl), [environnement mobile](https://emotiontv.vercel.app/evidence/run-48971736812/phone/startup/environment.json).

### Parcours, import, variantes et favoris

| Vérification mobile | Test7 | Test9 | Portée |
|---|---|---|---|
| Import du catalogue | 603/603 confirmées | 603/603 confirmées | Catalogue synthétique ; pas 603 flux lus |
| Qualification aperçu → plein écran → retour, n = 1 | Aperçu et retour : timeout de 20 s ; plein écran B animé | Trois étapes animées ; même chaîne sélectionnée au retour | Hors série statistique ; les observations plein écran/retour commencent après l’action |
| Zap plein écran B → A → retour A, n = 1 | Scénario de zap/retour non abouti | B puis A animées ; retour sur A sélectionnée et aperçu animé | Le retour Test7 n’a pas été évalué dans ce parcours |
| Deux variantes, même nom/tvg-id et URL distinctes | Parcours dédié non exécuté | Deux lignes, une sélection par ligne, mire A puis mire B correctes | M3U synthétique brut, pas variantes France 2 réelles |
| Favoris indépendants | Parcours dédié non exécuté | Ajout A : 1 ; ajout B : 2 ; retrait A : 1, B seule restante et lisible | Installation neuve ; migration ancienne installation non incluse |

**Précision Test7 :** B joue en plein écran, mais le geste de zap ne fait pas observer A dans les 20 s. Aucun PNG final n’a été conservé pour ce timeout. Les observations ne valident pas la mire A ; les événements serveur de cette séquence gardent B ouverte et ne montrent aucune requête A. Cela ne démontre ni une erreur de décodage d’A ni un défaut de retour sur cet essai. Le défaut de retour est établi par la source et les tests, puis reproduit sur TV ; le parcours complet Test9 réussit une fois par plateforme. La comparaison globale inclut les changements amont Test8.

Les événements détaillés sont conservés dans le [journal de la source mobile](https://emotiontv.vercel.app/evidence/run-48971736812/phone/fixture-stats.json).

Preuves : [qualification Test7](https://emotiontv.vercel.app/evidence/run-48971736812/phone/baseline-qualification/qualification.json), [qualification Test9](https://emotiontv.vercel.app/evidence/run-48971736812/phone/candidate-qualification/qualification.json), [zap plein écran et retour](https://emotiontv.vercel.app/evidence/run-48971736812/phone/fullscreen-return/fullscreen-return-summary.json), [variantes et favoris](https://emotiontv.vercel.app/evidence/run-48971736812/phone/variants/variants-result.json).

### Lecteur de référence

mpv Android `2026-09-17-release`, SHA `347cef5d0c2fe76ec95e19685597ad5d208e5309cc0642d51ae656b125ce1d07`, utilise la même mire B locale, le même émulateur et le même réseau. **Le mode par défaut échoue à montrer la mire animée avant 30 s.** Un seul repli demandant le décodage logiciel réussit : première mire observée au plus à 1807,517 ms depuis la commande de lancement, mouvement confirmé à 2429,861 ms, **n = 1**. Le lecteur est arrêté et la source libérée entre les deux tentatives ; une ouverture par tentative, zéro refus de chevauchement.

Le succès logiciel confirme la lisibilité de la source synthétique dans cette configuration de référence. Il ne prouve pas la cause du défaut du mode par défaut ; absence de code d’erreur et absence de vidéo ne constituent pas un diagnostic complet. Ces temps de lancement mpv ne sont pas directement comparables aux sélections dans Emotion, et ne concernent pas la liste privée. [Résultat de référence, deux tentatives conservées](https://emotiontv.vercel.app/evidence/run-48971736812/phone/reference/reference-result.json).

### Interface et coût de l’observation

| Contrôle mobile | Test7 | Test9 | Interprétation |
|---|---:|---:|---|
| Sélections visibles et confirmées | 20/20 | 20/20 | Actions tactiles, pas événements natifs de latence |
| Borne de réponse UI : médiane / p95 | 672,582 / 689,034 ms | 1400,073 / 1525,318 ms | Inclut injection ADB et capture |
| Capture de ces sélections : médiane / p95 | 148,549 / 152,336 ms | 816,745 / 952,701 ms | Surcoût nettement différent ; aucune soustraction ne reconstitue un événement natif |
| Formulaire et import observés ensemble | 29,460 s | 30,192 s | Saisie et attente UIAutomator incluses ; pas temps du parseur |
| 40 commandes entre deux chaînes voisines | 20,657 s | 40,869 s | Sélection finale correcte ; zéro refus de chevauchement ; pas 40 décodages validés |
| Défilement groupes / chaînes | 24 / 24 commandes, processus vivant | 24 / 24 commandes, processus vivant | Libellés synthétiques échantillonnés ; pas inspection exhaustive de chaque entrée |

Les bornes UI Test9 sont plus longues dans ce banc ; le coût de capture l’est aussi. **INCERTAIN :** leur part respective dans la réactivité réelle de l’application ne peut pas être isolée ici. Il serait injustifié d’annoncer un gain UI ou de transformer ces bornes en une régression native chiffrée.

Pour les départs Test9, la médiane des durées de commande est 566,706 ms à froid et 811,122 ms à chaud ; la médiane des médianes de capture par essai est 577,170 ms et 582,362 ms. Ces coûts montrent pourquoi les 2,2–2,5 s observées ne doivent pas être présentées comme des mesures natives précises au millième de seconde. La médiane de la largeur de l’intervalle d’observation de première image est 1635,918 ms à froid et 1432,918 ms à chaud.

Les statistiques de fenêtre Android portent sur 120 images par version : médiane/p95 de 20,586/71,465 ms avant et 31,178/67,066 ms après. Leur couverture Flutter/vidéo peut être partielle ; aucun événement exploitable entrée → fin d’image n’est disponible. **Ce ne sont pas des images vidéo perdues du décodeur.** Les 40 commandes UI ci-dessus restent distinctes du complément de rafales vidéo. [Observations UI et statistiques de fenêtre](https://emotiontv.vercel.app/evidence/run-48971736812/phone/ui/ui-summary.json).

### Lecture longue et reprise

Une lecture plein écran par version a été demandée sur 720 s ; la fenêtre de **600 s avant la coupure programmée est complète**. Test7 fournit 239 observations de capture, Test9 en fournit 233.

| Observation dans les 600 s avant coupure | Test7 | Test9 |
|---|---:|---:|
| Alertes du détecteur de mouvement | 0 | 1 |
| Durée cumulée d’alerte observée | 0 s | 2,586844 s |
| Interruptions réelles de décodage prouvées | NON MESURÉES | NON MESURÉES |
| Compteur d’images vidéo perdues | NON MESURÉ | NON MESURÉ |

L’alerte Test9 couvre environ 212,658–215,245 s. La fraction de mouvement est **0,01361**, sous le seuil **0,02** ; elle n’est pas nulle. L’image examinée conserve la mire B et montre le début de la boucle synthétique de 12 s. Les captures précédentes nécessaires à une nouvelle comparaison ne sont pas conservées. **Interruption réelle INCERTAINE : pause ou ressemblance cyclique des images.** Il ne faut pas présenter cette alerte comme un gel prouvé du décodeur. [Observations détaillées](https://emotiontv.vercel.app/evidence/run-48971736812/phone/soak/after-soak-observations.json) et [capture de l’alerte](https://emotiontv.vercel.app/evidence/run-48971736812/phone/soak/after-soak-interruption-1.png). Des événements très courts entre captures peuvent également échapper au banc.

La coupure de 20 s demandée a une durée observée de 21,959 s sur Test7 et 21,818 s sur Test9. Une interruption détectée se referme avant la restauration de la source dans les deux cas. Il n’existe donc plus d’interruption correspondante ouverte à cet instant : `no_matching_interruption_open_at_restore`. **Le délai de reprise est NON MESURÉ, pas zéro.** Le mode prévu était automatique, sans action utilisateur ; aucune reprise chronométrée qualifiée n’est déclarée. [Lecture longue et coupure](https://emotiontv.vercel.app/evidence/run-48971736812/phone/soak/soak-summary.json).

### Audio

**Le premier son reste NON MESURÉ.** Une capture PCM hôte a été tentée par version, soit n = 1 avant et n = 1 après ; les deux sont `captured_unqualified`, avec `tone_not_detected` et aucune borne de premier son. La calibration du dispositif hôte a réussi, mais ne valide pas toute la chaîne audio émulateur/lecteur.

Le booléen relatif au silence de l’aperçu ne suffit pas à confirmer son réglage : aucune tonalité n’est davantage détectée dans la capture plein écran. **INCERTAIN :** l’origine de cette absence n’est pas établie. Ne conclure ni à un son validé, ni à une panne audio de l’application. Aucun haut-parleur physique n’a été mesuré. Le complément diagnostique audio est présenté dans sa propre section ; il ne requalifie pas rétroactivement ces captures. [Qualification audio mobile](https://emotiontv.vercel.app/evidence/run-48971736812/phone/audio/audio-summary.json).

### Vidéo mobile livrée

[Vidéo mobile — fichier livré](https://emotiontv.vercel.app/evidence/run-48971736812/phone/demo/demo-phone.mp4). Le fichier a été inspecté : sélection → mire animée dans l’aperçu → plein écran volontaire → retour. Il s’agit d’un **émulateur**, avec une mire synthétique diffusable, **sans audio enregistré**. Durée 49,519589 s ; résolution 1688 × 780 ; taille 2 860 026 octets. L’enregistrement est distinct des séries ; ses durées ne sont pas utilisées pour annoncer un gain.

SHA-256 du clip : `94d81dcf781fce52992211f72e09b3b842c077ad61490f9bbded0f3834a7a5b4`.

Chemin public immuable : [demo/demo-phone.mp4](https://emotiontv.vercel.app/evidence/run-48971736812/phone/demo/demo-phone.mp4). [Preuve du parcours enregistré](https://emotiontv.vercel.app/evidence/run-48971736812/phone/demo/demo-proof.json).

## Résultats Android TV — QA4

**Le correctif rétablit l’aperçu animé dans les 20 démarrages à froid exécutés sur cet émulateur TV, puis dans les 20 zappings à chaud. Test7 échoue dans les 20 sélections à froid comparables, alors que le même flux joue en plein écran et dans mpv.** Cela établit le défaut d’aperçu pour cette source synthétique et ce compte limité à une connexion. France 2, TF1, France 3 et la playlist privée restent **NON VALIDÉS** par ces essais.

Le [run QA4 48971736812](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48971736812), commit de banc `4bc5fb9aebb74a57ce700d3826fc2a08fe03259f`, a terminé avec succès sur TV. Son statut vert couvre l’exécution du protocole et les contrôles candidat explicitement définis ; il ne valide pas à lui seul le son, la fluidité ou une vraie télévision. Les chiffres ci-dessous sont recalculés à partir des données brutes de l’[artifact TV 16620806423](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48971736812/artifacts/16620806423). Les liens ci-dessous conservent le numéro de session pour identifier les preuves.

Les conditions communes figurent plus haut. La TV utilise Android 16/API36, un écran 1920 × 1080, KVM et SwiftShader. Les sélections de lecture utilisent le D-pad, OK et Retour ; sélection et focus sont vérifiés après chaque observation chronométrée. Le serveur synthétique est limité à une connexion : maximum observé 1 et aucun refus de chevauchement. Le réseau local et les mires sont identiques avant/après sur cet AVD.

### Sélection → première vraie image dans l’aperçu

| Version et scénario | Sélections chronométrées éligibles | Images animées confirmées | Timeouts vidéo à 20 s | Médiane de la borne haute observée | p95, rang le plus proche |
|---|---:|---:|---:|---:|---:|
| Test7, démarrage à froid | 20 | 0/20 | 20 | Non calculable | Non calculable |
| Test9, démarrage à froid | 20 | 20/20 | 0 | 3,256 s | 3,790 s |
| Test7, zapping à chaud | 0 | Non mesuré | 0 | Non calculable | Non calculable |
| Test9, zapping à chaud | 20 | 20/20 | 0 | 3,405 s | 3,810 s |

Pour Test7 à chaud, la première préparation n’a pas obtenu de vidéo sur l’ancre A. Aucune sélection B chronométrée n’a donc eu lieu ; les 19 autres cas prévus ont été explicitement sautés. Ce résultat représente **une préparation échouée et 19 cas non exécutés**, jamais 20 zappings vidéo échoués. Les 20 timeouts Test7 à froid correspondent au contraire à de vraies sélections B vérifiées, avec le focus correct, et aucune ouverture du flux par l’application.

Il n’y a ni cas froid préchauffé exclu, ni erreur de banc, ni échec de vérification de sélection dans les séries chronométrées. Les 61 observations brutes comprennent 20 timeouts froids Test7, 1 préparation chaude Test7 échouée et 40 démarrages Test9 réussis ; les 19 skips sont conservés séparément. Les 8 imports des blocs A/B affichent chacun effectivement 603 entrées avant les mesures. Sources : [startup/raw-results.jsonl](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/raw-results.jsonl), [startup/summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/summary.json), [startup/imports.jsonl](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/imports.jsonl).

**Précision limitée :** la première image est reconnue par la mire puis confirmée par du mouvement dans une capture ultérieure. Un logo ou un état « prêt » ne satisfait pas ce contrôle. La mesure externe inclut toutefois l’injection ADB et la capture PNG. Pour Test9, la largeur médiane de l’intervalle d’observation est de 2,238 s à froid et 2,233 s à chaud ; les captures elles-mêmes ont des durées médianes de 890 ms et 931 ms. Ces résultats prouvent les démarrages, mais ne constituent pas une mesure native de première image à la milliseconde. **Aucun gain de vitesse chiffré n’est annoncé**, puisque Test7 n’a aucun départ d’aperçu réussi dans la population comparable. Source : mêmes lignes brutes, champs `observation_interval_width_ms` et `capture_median_ms`.

### Référence indépendante, import, favoris et retour

| Contrôle | Constat TV |
|---|---|
| Lecteur de référence | mpv-android officiel `2026-09-17-release`, même mire B, même émulateur et source ; image animée obtenue en mode par défaut, 1 ouverture, 0 chevauchement, arrêt confirmé après l’essai. Aucun fallback logiciel nécessaire sur TV. Le journal moteur n’a fourni aucun compteur exploitable ; le succès repose sur l’image réellement observée |
| Test7 : aperçu / plein écran | Aperçu B en timeout ; plein écran B animé ; retour sur B sélectionné et focalisé, mais aperçu encore en timeout. Sur ce témoin, le blocage de l’aperçu ne signifie donc pas que le flux est indisponible |
| Test9 : parcours standard | Sélection B → aperçu animé → plein écran volontaire → retour sur B sélectionné et focalisé avec aperçu animé : réussi |
| Retour après un zap plein écran | Test7 lit réellement B puis A, mais Retour ne restitue ni la sélection ni le focus sur A. Test9 lit B puis A, puis revient sur A sélectionné, focalisé et animé dans l’aperçu. Il s’agit d’un contrôle fonctionnel avant/après, n=1 par version |
| Variantes d’une même chaîne | Deux lignes M3U synthétiques de même nom et même identifiant EPG (`tvg-id`) restent distinctes. La première produit A, la deuxième B, avec une seule ligne sélectionnée à chaque fois |
| Favoris | Ajout des deux variantes : compte 1 puis 2. Suppression de la première : 1 favori reste et il lit réellement B. Contrôle réussi sur installation neuve Test9 ; aucune migration de favoris entre versions n’est validée |
| Défilement | 24 commandes vers le bas puis retour pour chacun des panneaux groupes et chaînes ; application vivante et focus visible après l’action. Les groupes jusqu’à `QA Group 012` sont présents. Les lignes visibles après défilement attestent un échantillonnage, jamais la lecture des 603 entrées |

Sources : [reference/reference-result.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/reference/reference-result.json), [baseline-qualification/qualification.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/baseline-qualification/qualification.json), [candidate-qualification/qualification.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/candidate-qualification/qualification.json), [fullscreen-return/fullscreen-return-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/fullscreen-return/fullscreen-return-summary.json), [variants/variants-result.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/variants/variants-result.json), [ui/ui-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/ui/ui-summary.json).

**Limite de préparation TV à conserver :** Test7 ne permet pas au banc d’atteindre le bouton Close du bandeau d’import par son chemin D-pad borné. L’échec est capturé et journalisé ; un tap ferme uniquement ce bandeau de préparation, puis le focus est réacquis au D-pad avant les mesures. Les réimports suivants du même APK réutilisent ce contournement déclaré. Test9 ferme le bandeau au D-pad dans les quatre imports de blocs. La saisie initiale de la source utilise elle aussi l’injection ADB ; on ne revendique donc pas un import intégralement réalisé à la télécommande. Aucun tap de secours n’est utilisé pour les sélections vidéo, le plein écran ou le retour mesurés. Sources : [startup/import-preparation-events.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/import-preparation-events.json), [startup/imports.jsonl](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/imports.jsonl), [baseline-qualification/import-close-dpad-blocked-001.png](https://emotiontv.vercel.app/evidence/run-48971736812/tv/baseline-qualification/import-close-dpad-blocked-001.png).

### Réactivité de l’interface

| Indicateur | Test7 | Test9 | Interprétation |
|---|---:|---:|---|
| Sélections avec changement visuel, sélection et focus corrects | 20/20 | 20/20 | Vérification fonctionnelle réussie |
| Médiane sélection → changement visuel, borne haute | 363 ms | 808 ms | Inclut capture PNG et commande ADB |
| p95 de cette borne haute | 594 ms | 941 ms | Aucun gain UI démontré |
| Durée médiane de la capture dans ces essais | 323 ms | 779 ms | Le coût de capture diffère fortement ; latence native non isolée |
| 40 commandes de navigation rapide | 1,487 s | 2,085 s | Sélection B et focus attendus retrouvés, 0 chevauchement ; la vidéo finale de cette rafale n’est pas qualifiée par ce contrôle QA4 |
| Saisie de source + import + préparation observés | 121,939 s | 67,411 s | Inclut formulaire, polling et fermeture du bandeau ; ne mesure pas le parseur ni une latence pure d’import |
| Échantillons exploitables `gfxinfo framestats` | 0 | 0 | Aucune statistique de cadence de fenêtre TV à en déduire |

L’application répond aux commandes vérifiées, mais **ces données ne prouvent pas que Test9 est plus fluide ou plus rapide**. Les captures n’ont pas un coût négligeable. La différence de borne haute UI ne suffit pas non plus à conclure que la latence intrinsèque de l’interface a doublé. Le complément dédié au zapping rapide constitue un autre run et doit être présenté séparément. Source : [ui/ui-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/ui/ui-summary.json) et les observations UI brutes.

### Dix minutes de lecture, puis coupure contrôlée

Les deux lectures de maintien ont lieu **en plein écran**, où Test7 et Test9 affichent réellement la mire B. Chaque observation dure environ 12 minutes ; les 600 premières secondes utilisent une source stable, puis une coupure d’environ 20 secondes est provoquée. Le protocole de reprise ne déclenche aucune action Réessayer ni action utilisateur.

| Fenêtre de 0 à 600 s | Test7 | Test9 |
|---|---:|---:|
| Fenêtre complète | Oui | Oui |
| Captures | 273 | 274 |
| Mire absente | 0 capture | 0 capture |
| Alertes de faible mouvement du détecteur | 8 | 8 |
| Somme des durées observées de ces alertes | 26,131 s | 19,723 s |
| Intervalle médian entre captures | 2,190 s | 2,180 s |
| p95 de l’intervalle entre captures | 2,421 s | 2,386 s |
| Images perdues du décodeur | Non extraites | Non extraites |

**INCERTAIN : ces huit alertes par version ne prouvent pas huit gels vidéo.** Dans toutes les alertes précédant la coupure, la fraction de pixels modifiés reste non nulle, mais passe sous le seuil du détecteur de 0,02. Les captures témoins montrent la mire sans logo ni message d’erreur. La mire est cyclique et la cadence d’observation est limitée ; aucune suite vidéo complète du soak ni aucun compteur du décodeur n’est disponible pour départager un bref arrêt réel d’une similitude visuelle. Les alertes restent dans les données brutes, mais leur différence de durée ne permet pas d’annoncer un gain de fluidité. Les interruptions plus courtes que l’intervalle de capture peuvent également être manquées. Sources : [soak/soak-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/soak/soak-summary.json), [soak/before-soak-observations.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/soak/before-soak-observations.json), [soak/after-soak-observations.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/soak/after-soak-observations.json), captures `soak/*-soak-interruption-*.png`.

| Coupure et reprise | Test7 | Test9 |
|---|---:|---:|
| Début de coupure, depuis le début du soak | 601,912 s | 601,659 s |
| Rétablissement commandé | 623,295 s | 622,555 s |
| Durée commandée effectivement observée | 21,383 s | 20,896 s |
| Alerte de mouvement nul pendant la coupure | 608,546–620,143 s | 608,225–619,377 s |
| Interruption encore ouverte au rétablissement | Non | Non |
| Latence de reprise qualifiée | **Non mesurée** | **Non mesurée** |

Le serveur confirme une fermeture puis une nouvelle ouverture séparées d’environ 21,935 s avant et 22,513 s après : la coupure a bien atteint la source. Cependant, le détecteur retrouve du mouvement **avant** le rétablissement commandé, ce qui empêche d’attribuer une latence de reprise à ce rétablissement. On ne remplace pas ce résultat par zéro seconde. Après restauration, Test9 présente deux autres alertes de faible mouvement, d’environ 3,665 s et 2,167 s ; elles sont séparées de la fenêtre stable de dix minutes. Sources : [soak/soak-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/soak/soak-summary.json), [fixture-stats.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/fixture-stats.json).

### Son et vidéo de démonstration

Le premier son TV est **NON MESURÉ dans QA4**. Le contrôle hôte détecte la tonalité injectée de 440 Hz et rejette le témoin de mauvaise fréquence à 330 Hz, mais ne dispose d’aucune couverture audio exploitable avant l’origine temporelle ; `timing_qualified=false`. Le protocole saute donc la mesure sonore dans l’application. Cela ne prouve ni une panne audio de Test9 ni la bonne transmission du son Android vers la capture hôte. L’aperçu est configuré muet ; son respect n’est pas qualifié auditivement ici. Les éventuels résultats du complément audio restent distincts de ce run. Sources : [audio-calibration/host-calibration.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/audio-calibration/host-calibration.json), [audio/audio-summary.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/audio/audio-summary.json).

Le fichier [demo/demo-tv.mp4](https://emotiontv.vercel.app/evidence/run-48971736812/tv/demo/demo-tv.mp4) est une capture réelle de 39,871 s, H.264, 1 920 × 1 080, sans piste audio. Il accompagne une preuve réussie : aperçu B animé, plein écran volontaire, puis retour avec même chaîne sélectionnée et focalisée et aperçu animé. Sa cadence de capture n’est pas une mesure de la cadence de lecture du flux. Source : [demo/demo-proof.json](https://emotiontv.vercel.app/evidence/run-48971736812/tv/demo/demo-proof.json) et métadonnées du MP4.

### Intégrité et portée

L’archive TV contient 46 290 691 octets et porte le SHA-256 `29357d06093a7ce45d9d159d7fdd78e240d290fded07baf1db26f1fc602f76ff`. Son CRC ZIP et les tailles/SHA des **352 fichiers du manifeste** ont été vérifiés après téléchargement ; le manifeste lui-même constitue le 353e fichier extrait. La somme non compressée est de 49 477 036 octets.

Les résultats concernent les deux mires et le catalogue synthétique. Ils ne valident ni la playlist privée, ni toutes ses chaînes et variantes, ni HD/HEVC/HLS, ni les conditions d’un réseau fournisseur, ni un appareil physique. Les compteurs de pertes vidéo et les interruptions sonores restent non extraits. Les données natives de décodage ne sont pas remplacées par `gfxinfo`. Le relevé du serveur principal finit avec 0 connexion active, maximum 1 et 0 chevauchement ; le relevé variantes a été copié avant le nettoyage final et porte encore `active=1`, sans chevauchement, donc ce seul fichier ne sert pas de preuve de libération finale de cette dernière session.

SHA-256 du clip TV livré : `9297b8ceea358da7c5028ccce6dee4deed650b74e83236d09b1a2a311c4da087`.

## Compléments natifs : zapping rapide et trajet audio

**Résultat : la vidéo finale après trois rafales D-pad est qualifiée sur l’émulateur TV. Le complément téléphone n’a exécuté aucune rafale à cause de son contrôle réseau préalable. Le trajet audio Android→capture n’est qualifié sur aucune plateforme ; aucun essai audio Emotion n’a donc été exécuté.** Les deux runs sont terminés ; leurs conclusions GitHub globales sont `failure`, ce qui conserve les contrôles incomplets malgré le succès du seul job rapid TV. État final confirmé le 12 décembre 2026 à 14:12:58 UTC (15:12:58 à Stockholm).

Aucun nouveau banc n’a été relancé après ces observations. Ces compléments utilisent les APK immuables et des sources synthétiques locales indépendantes ; leurs observations restent séparées des séries QA4.

Les compléments utilisent les mêmes APK épinglés et types d’AVD que QA4, avec des mires synthétiques locales indépendantes. Les configurations et identités sont vérifiées avant lecture. Aucun nouveau build n’a été produit.

### Exécutions et intégrité des exports

| Complément / plateforme | Run / job | Artifact | ZIP en octets / fichiers vérifiés |
|---|---|---|---|
| Rapid mobile | 48974202183 / 150660273528 | 16619894103 | 7995 / 10 |
| Rapid TV | 48974202183 / 150660273820 | 16620139504 | 4576029 / 48 |
| Audio mobile | 48983130592 / 150660386984 | 16620985748 | 23410 / 14 |
| Audio TV | 48983130592 / 150660387249 | 16619974739 | 706087 / 18 |

| Archive | SHA-256 |
|---|---|
| Rapid mobile | 5ef42dd94cc9cdd740eb9933a6f634b39674b7f09961f10a279e8d2d33bb88c2 |
| Rapid TV | 94acd764cbfcb8310a8af23faef175e9348290c033b8af543fa92eb49f4f3295 |
| Audio mobile | 8f0907c8095efef7dbdb4a9db4a880fab4bab59ce10865832a54a20c117f6e13 |
| Audio TV | ef351e765cf510c0758211227c6cf7083e611d1d4a1e063cbb63c6e1b8141557 |

Rapid utilise le commit de banc `8a8183a3f14049a1fb7999944f915a8bf893fa51` ; audio utilise `b40842548062e96758824fb00905b0a61b245640`. Les archives disponibles ont été téléchargées une seule fois, puis vérifiées contre leur taille et leur digest GitHub. Les CRC ZIP, chemins d’extraction, ensembles de fichiers et tous les SHA-256 internes ont été contrôlés. Les exports originaux n’ont pas été modifiés ; les reçus de téléchargement restent à côté des dossiers extraits.

Exécutions consultables : [rapid, run 48974202183](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48974202183) ; [audio, run 48983130592](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48983130592). Les manifests internes totalisent 90 fichiers de preuve vérifiés, hors les quatre fichiers de manifeste.

### Rapid téléphone : aucune rafale exécutée

Le job s’arrête au contrôle réseau préalable, avant l’installation ou le lancement d’Emotion. Le proxy est obligatoire : son échec n’est pas transformé en test applicatif.

- Démarrage de l’émulateur observé en `21,482 s`.
- Quatorze sondes durant `58,002 s` échouent à obtenir une route vers l’alias local de l’hôte : commande de route, code `2`, catégorie `route_unavailable` ; commande TCP locale, code `1`, même catégorie.
- Aucune réponse HTTP locale ; aucune connexion locale admise par le proxy ; aucun refus du probe de documentation observé. `netd` est déclaré `running`.
- L’interface et sa configuration ne sont pas présentes dans l’export : **INCERTAIN**, la cause exacte de l’absence de route ne peut pas être déterminée avec ces preuves. Le délai n’a pas été élargi et aucune nouvelle tentative n’a été lancée.
- Compteurs de la source média : `opens=0`, `maxActive=0`, `rejectedOverlap=0`, `active=0` en fin de job.

**Effectif réel : 0/3 rafales ; 0 sélection mesurée ; 0 preuve de vidéo après rafale.** Ce résultat ne démontre ni une régression de l’application ni une correction du zapping rapide sur téléphone. Il laisse cette qualification native additionnelle incomplète.

Preuves : [statut mobile](https://emotiontv.vercel.app/evidence/run-48974202183/phone/run-status.json), [contrôle réseau](https://emotiontv.vercel.app/evidence/run-48974202183/phone/tcp-proxy.json) et [compteurs de source](https://emotiontv.vercel.app/evidence/run-48974202183/phone/fixture-stats.json).

### Rapid TV : 3/3 rafales qualifiées sur le témoin

Le candidat Test 9 est le seul APK exécuté dans ce complément. La fermeture de la bannière d’import et le parcours vidéo utilisent le D-pad, sans repli tactile enregistré pour ces actions. La saisie initiale de source utilise des taps dans les champs et une injection de texte ADB ; l’import complet n’est donc pas revendiqué comme un parcours entièrement à la télécommande. Le catalogue synthétique affiche bien les 603 entrées attendues. La lecture a ensuite été limitée aux deux mires A et B.

Chaque rafale part d’une mire réellement animée et se termine sur l’autre mire. Dix-neuf commandes D-pad alternées sont injectées sans requête UIAutomator entre les commandes. Après la rafale, le banc vérifie séparément l’identité et le mouvement de la vidéo, puis la sélection et le focus. Il observe ensuite l’identité de l’image pendant au moins huit secondes et exige une autre paire d’images en mouvement à la fin.

| Rafale | Départ → cible / commandes | Durée d’injection | Rétention | Vidéo / sélection / focus / arrêt |
|---|---|---:|---|---|
| 1 | A → B / 19 | 1165,065 ms | 7 captures / 8,235 s | Tous confirmés |
| 2 | B → A / 19 | 1051,534 ms | 7 captures / 8,863 s | Tous confirmés |
| 3 | A → B / 19 | 1333,897 ms | 7 captures / 8,466 s | Tous confirmés |

Aucune absence de la cible ni réapparition de l’ancienne mire n’a été observée dans ces 21 captures. Les durées moyennes d’injection par commande sont 61,319, 55,344 et 70,205 ms ; elles ne mesurent pas la réponse de l’application.

**Effectif réel : 3 rafales réussies sur 3, 57 commandes injectées, 9 paires d’images animées validées et 21 captures de rétention.** Le recalcul indépendant des 18 PNG conservés confirme les marqueurs de la bonne mire, rejette ceux de l’autre mire et retrouve un mouvement supérieur au seuil pour les neuf paires. Les écrans finaux montrent B, A et B, avec la bonne ligne sélectionnée et le focus visible.

La source a refusé zéro chevauchement. Elle n’a jamais compté plus d’une connexion média active. Chaque rafale a entraîné une seule nouvelle ouverture de flux observée après son point de départ ; neuf ouvertures sont comptées dans l’ensemble du job, préparation comprise. Après chaque essai, la source reste à zéro connexion pendant une seconde et le processus principal de l’application est absent. Le dernier arrêt est également confirmé.

**Limites :** la durée d’injection divisée par 19 n’est pas une latence de l’interface par touche. Les 57 commandes ne prouvent pas que les 57 sélections intermédiaires ont rendu une vidéo : le test valide la dernière chaîne demandée. Les fenêtres d’image commencent après la rafale ; elles ne mesurent pas le temps sélection→première image. Les sept captures de chaque rétention vérifient l’identité et l’absence d’écran perdu, avec une preuve de mouvement avant/après ; elles ne démontrent pas un mouvement continu durant toutes les huit secondes et peuvent manquer un incident plus court qu’un intervalle de capture. Ce complément ne compare pas Test 7 à Test 9 et ne produit aucun gain de vitesse.

Preuves : [résumé des trois rafales TV](https://emotiontv.vercel.app/evidence/run-48974202183/tv/rapid-video/rapid-video-summary.json), [index des résultats, rétentions et PNG](https://emotiontv.vercel.app/evidence/run-48974202183/index.json) et [recalcul indépendant](https://emotiontv.vercel.app/benchmark/rapid-independent-audit.json).

### Audio : trajet Android vers la capture non qualifié

La calibration hôte détecte la tonalité injectée et rejette la fréquence témoin incorrecte. Elle vérifie la capture sur l’hôte ; elle ne prouve pas qu’un son provenant d’Android arrive dans ce même enregistrement. Le complément exige donc une vraie vidéo B animée dans mpv Android et le signal AAC de 440 Hz dans la capture hôte avant tout essai Emotion.

| Contrôle réellement observé | Téléphone | TV |
|---|---|---|
| Proxy local qualifié avant app | Oui | Oui |
| Calibration audio depuis l’hôte | Qualifiée | Qualifiée |
| Contrôle positif mpv Android exécuté | Non | Oui, une lecture |
| Vraie vidéo B animée dans mpv | Non exécutée | Oui |
| AudioTrack mpv active exposée par Android | Non exécutée | 1 piste, état `started` |
| Index STREAM_MUSIC avant réglage | GET non reconnu ; index par périphérique 5 | 3, plage 0–15 |
| Index demandé puis effectivement observé | Aucun réglage exécuté | 15 demandé ; 3 observé après réglage et pendant lecture |
| Mute / mute interne observés | false / false | false / false |
| Entrée audio d’émulateur dans Pulse | Aucune au contrôle initial | Aucune, y compris pendant mpv |
| PCM mpv Android capturé | Non exécuté | 6,27 s, tous les échantillons nuls |
| Contrôle Android→PCM qualifié | Non | Non |
| Essais Emotion Test 7 réellement exécutés | 0 | 0 |
| Essais Emotion Test 9 réellement exécutés | 0 | 0 |

#### Téléphone : contrôle de volume incomplet

Le job a passé le proxy et la calibration hôte. Il s’est arrêté avant mpv et Emotion avec `stream_music_volume_range_unavailable` : la commande de lecture de volume n’a pas fourni un index et des bornes reconnus (`null`). Le dump audio a pourtant fourni les deux indicateurs mute à `false` et un index 5 pour le périphérique courant. Le retour brut, le code et stderr de cette commande de volume n’ayant pas été exportés, l’origine précise de cette lecture manquante est **INCERTAINE**.

Aucun parseur ni APK n’a été modifié après cet échec ; la sortie manquante ne peut pas être reconstruite rétroactivement.

Source média : `opens=0`, `maxActive=0`, `rejectedOverlap=0`, `active=0`. Arrêt contrôlé et absence de réouverture confirmés pendant une seconde.

#### TV : l’échec est reproduit avec le lecteur indépendant

mpv a rendu B en mouvement. La relecture indépendante des deux PNG confirme les marqueurs B et rejette les marqueurs A ; la fraction de pixels variant entre ces deux captures est d’environ `13,15 %`. Android expose une AudioTrack du lecteur en état `started`.

En revanche, le volume demandé à 15 reste à 3 et la capture ne reçoit pas de signal d’Android. La liste des entrées Pulse ne contient que le générateur hôte de silence ; elle ne contient aucune entrée d’émulateur ni autre entrée audio susceptible de porter la lecture. Le décodage indépendant du fichier PCM stéréo confirme `301 440` échantillons par canal, `0` échantillon non nul sur chaque canal, pics `[0, 0]` et RMS `[0, 0]`. La fréquence 440 Hz n’est pas détectée ; 330 Hz non plus.

**Fait établi : le trajet Android→capture du banc n’est pas qualifié, même avec le lecteur témoin. INCERTAIN : la cause précise dans le réglage de volume, le backend audio de l’émulateur ou son raccordement à Pulse.** Ces données ne démontrent pas que Test 7 ou Test 9 sont muets. Les essais Emotion ont été correctement empêchés par le contrôle préalable.

Source média : `opens=1`, `maxActive=1`, `rejectedOverlap=0`, `active=0` après arrêt ; absence de réouverture confirmée pendant une seconde. Les enregistrements et images conservés proviennent uniquement des mires synthétiques.

Preuves audio : [résumé mobile](https://emotiontv.vercel.app/evidence/run-48983130592/phone/audio-path/audio-path-summary.json), [résumé TV](https://emotiontv.vercel.app/evidence/run-48983130592/tv/audio-path/audio-path-summary.json), [index des captures, PCM et calibrations](https://emotiontv.vercel.app/evidence/run-48983130592/index.json) et [recalcul indépendant](https://emotiontv.vercel.app/benchmark/audio-independent-audit.json).

### Conséquences pour la décision

- Aucun temps de premier son, médiane, p95 ou gain audio n’est établi par ces compléments.
- Le zapping rapide final est qualifié sur les trois rafales synthétiques TV ; son complément téléphone demeure non exécuté. Ce succès limité ne remplace ni les séries QA4 ni un essai sur appareil physique.
- Le silence d’un aperçu ne qualifie pas son réglage mute sans contrôle Android positif et son positif en plein écran sur le même essai. Ces prérequis ne sont pas réunis.
- Les anciennes captures QA4 silencieuses demeurent non qualifiées ; aucun contrôle ultérieur ne les transformerait rétroactivement en preuve de son ou de mute correct.
- Ces essais ne portent ni sur une TV physique ni sur la playlist privée. Ils ne valident pas France 2, TF1 ou France 3, les variantes HD/HEVC, les DRM ou le réseau du fournisseur.
- Les échecs du banc sont conservés dans le dossier. Aucune correction audio de l’application, aucune reconstruction d’APK et aucune relance automatique ne découlent de ces résultats.


## Régressions, limites et antécédents

| Sujet | État établi | Limite |
|---|---|---|
| Tests de source | 140 tests Flutter passés dans le build Test9 | Ce n’est pas un taux de réussite Android |
| Catalogue privé | Aucun contenu exploitable obtenu ; aucune donnée fournisseur dans les preuves publiques | France 2/TF1/France 3, doublons, groupes, HD/HEVC et taille réelle inconnus |
| Grandes listes | Listes virtualisées ; parcours de catalogue identifiés lors de changements de groupe/favoris | Coût non mesuré : ne pas annoncer un ralentissement établi |
| Favoris activés très rapidement | Course possible à la lecture du code | Hypothèse non reproduite sur Android ; ne pas la déclarer corrigée |
| Anti-rebond | 250 ms mobile, 800 ms TV ; attente de retour de 1,8 s | Délais programmés, pas mesures du décodeur ; peuvent être étendus selon le mode |
| Référence indépendante | Mobile : échec par défaut, succès logiciel ; TV : succès par défaut | Mires locales seulement ; aucun comparatif de vitesse entre lecteurs |
| Vidéos demandées | Deux clips natifs inspectés : mobile 49,519589 s ; TV 39,870711 s | Émulateur et mire synthétique ; pas d’audio enregistré ; enregistrement hors séries |

Historique distinct : QA3 avait qualifié un parcours Test9 animé par plateforme, **n = 1**. Test7 mobile avait dépassé 20 s dans l’aperçu mais joué en plein écran ; Test7 TV était bloqué par le bandeau avant l’essai de lecture. La référence mpv était qualifiée sur TV et non sur mobile. Les [deux premières](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967156872) [sessions](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48967766674) avaient quatre arrêts d’infrastructure avant lecture. Ces observations historiques ne sont ni ajoutées aux effectifs QA4 ni recyclées en séries avant/après. Le retest Test7 historique et le smoke Test2 ne valident pas la playlist privée. [Session QA3](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48968629722).

## Fichiers et preuves livrés

| Livrable | Fichier |
|---|---|
| APK direct | [Emotion-TV-Test-9.apk](https://emotiontv.vercel.app/Emotion-TV-Test-9.apk) |
| Dossier de décision | [PDF](https://emotiontv.vercel.app/Emotion-TV-Test-9-benchmark.pdf) · [Markdown](https://emotiontv.vercel.app/decision.md) |
| Démarrages mobile | [CSV anonymisé](https://emotiontv.vercel.app/benchmark/phone-trials-anonymized.csv) · [JSONL original](https://emotiontv.vercel.app/evidence/run-48971736812/phone/startup/raw-results.jsonl) |
| Démarrages Android TV | [CSV anonymisé](https://emotiontv.vercel.app/benchmark/tv-trials-anonymized.csv) · [JSONL original](https://emotiontv.vercel.app/evidence/run-48971736812/tv/startup/raw-results.jsonl) |
| Recalcul indépendant | [benchmark-recomputed.json](https://emotiontv.vercel.app/benchmark/benchmark-recomputed.json) |
| Clip mobile | [MP4 de 49,5 s](https://emotiontv.vercel.app/evidence/run-48971736812/phone/demo/demo-phone.mp4) |
| Clip Android TV | [MP4 de 39,9 s](https://emotiontv.vercel.app/evidence/run-48971736812/tv/demo/demo-tv.mp4) |
| Preuves QA4 | [Index de la session 48971736812](https://emotiontv.vercel.app/evidence/run-48971736812/index.json) |
| Zapping rapide complémentaire | [Index de la session 48974202183](https://emotiontv.vercel.app/evidence/run-48974202183/index.json) |
| Contrôle audio complémentaire | [Index de la session 48983130592](https://emotiontv.vercel.app/evidence/run-48983130592/index.json) |
| Historique QA3 | [Index de la session 48968629722](https://emotiontv.vercel.app/evidence/run-48968629722/index.json) |

Chaque CSV contient 80 lignes de cas prévus, **dont 61 observations et 19 cas explicitement non exécutés**, avec version, appareil, codec, réseau, origine du chronomètre et référence à la ligne brute. Les valeurs absentes restent vides ou nulles. Les JSONL originaux sont conservés sans modification. Les effectifs de sessions différentes ne sont pas cumulés.

Les liens de preuves incluent le numéro du run ; les anciennes adresses QA3 restent dirigées vers QA3. Les sources et médias sont synthétiques. Aucun identifiant, URL, jeton ou redirection de la playlist privée n’est inclus dans les livrables.

| Empreinte de provenance | SHA-256 |
|---|---|
| Archive QA4 mobile | eb94a9c5734479ed550e7497a55a1333f014631b8b7982f43782ae5269e2fc2e |
| Archive QA4 TV | 29357d06093a7ce45d9d159d7fdd78e240d290fded07baf1db26f1fc602f76ff |
| JSONL mobile | f9555dd282d7829e8e4f39c59ead5679456bbf1fa99bf0632291188d7b18ac58 |
| Script de recalcul | a6f5552b9b5beded77045207ac5b7a5bfee661c8e4c727e0e4b532b3101ca0ec |
| CSV mobile | edd762daa5587c06c7ccc7b959f517a0c788858e0be42cadc644fdfb78c673b6 |
| CSV TV | 29b26d5289df76185c69bf839a6f4aac6278aafa139eb50c2200bb2c63a39b9d |
| JSON de recalcul | cff1ca6e664f03cdd159fa726c79f4491f29895c1afafe01f6d16ca22543135f |

Le banc QA4 correspond à `4bc5fb9aebb74a57ce700d3826fc2a08fe03259f`, le complément rapide à `8a8183a3f14049a1fb7999944f915a8bf893fa51`, le contrôle audio à `b40842548062e96758824fb00905b0a61b245640`. Ces commits ne sont pas le commit applicatif Test9. Le recalcul n’a modifié aucune observation ni reclassé les images ou le PCM.

## Décision de livraison et points encore non validés

**Le correctif d’aperçu est validé sur les mires locales et les deux émulateurs dans les populations décrites.** La panne Test7 se situe sur l’aperçu de la ligne à une connexion : la même source joue en plein écran et dans la référence compatible. Le retour après un zap plein écran est corrigé et contrôlé sur les deux plateformes ; sa panne Test7 est reproduite nativement sur TV. Les variantes et les favoris neufs passent les parcours dédiés.

**La validation complète de la playlist réelle n’est pas acquise.** France 2, TF1, France 3, leurs éventuelles variantes, la taille et les groupes réels, HD/HEVC/HLS et les conditions du fournisseur restent à confirmer dans un environnement privé capable d’accéder à la source. Il faut reprendre la même entrée autorisée en série dans Emotion et un lecteur de référence, puis comparer les événements moteur, pistes et vraie première image. Aucun remplacement de France 2 par la mire n’a été effectué dans la liste privée : celle-ci n’a pas été récupérée.

**Le son, la latence de reprise et la fluidité réelle ne sont pas qualifiés par ce dossier.** Les captures externes donnent des bornes de première image ; elles ne permettent pas une promesse native de vitesse. Aucun gain de latence, de fluidité, de cadence de TV physique ou de stabilité audio n’est annoncé. La migration des favoris entre signatures différentes reste également non validée.

La livraison publique de cette intervention porte sur cet **APK Test9 et ses preuves expurgées**, avec conservation de la version14 publiée séparément. La branche de test et la PR306 restent séparées de la branche Emotion principale. Aucune fusion, soumission Play Console, modification de main, de 7 MOTION ou du panel Atlas de production n’a été effectuée dans cette intervention.
