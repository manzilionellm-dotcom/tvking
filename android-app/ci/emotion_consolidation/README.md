# Emotion TV — consolidation unique, validation interne

La recette part de la PR 305 au SHA `543e1aa483c528f6837bb50272f222bfe0b90ba7`.
Le dernier changement applicatif est `181565f518c33819b0ac3e17f3a2c5f312e4f961` ;
543e1aa4 ne change que les contrôles d'émulateur et leur demande de reprise.
Elle reprend uniquement les trois correctifs Direct du SHA
`009ca4098ef934e8729afa4f97b8fa02772faa99` et les deltas propres à Emotion.
Le patch `launch-identity.patch` reste celui du SHA récent 181565f5.

## Assemblage

`../mobile/emotion/consolidation/recipe.json` contient les bases immuables et
l'ordre unique des patches. `assemble.sh` refuse un arbre déjà modifié ou une
base différente. Les fichiers d'applications générés restent dans une copie
isolée ; les sources 7 MOTION, ZUNO et NOVATUBE ne sont pas modifiées.

Le workflow `build-emotion-consolidated.yml` compile un APK universel avec les
deux lanceurs, minSdk 24, targetSdk 36, ARMv7, ARM64 et x86_64. C'est uniquement
un candidat de recette `0.4.0-consolidation.1`, code 14, package de revue déjà
existant. Son libellé est Emotion TV ; il ne constitue pas l'application Play.
Aucune clé de production, configuration Play, donnée ou DNS de production
n'est utilisé. Aucun déploiement ne fait partie de ce workflow.

## Preuves

`verify_apk.py` vérifie les octets, les deux lanceurs, les ABI, le niveau Android,
la signature interne, l'alignement ZIP, les segments ELF 64 bits LOAD/RELRO
et l'absence de formats de clé privée
ou marqueurs synthétiques connus. Il conserve le SHA du commit, les SHA des
patches et le SHA-256 de l'APK dans `build.json`.

Le rapport `native-16k-alignment.json` conserve les empreintes des bibliothèques
et leurs segments. Une conformité statique ne remplace pas l'exécution sur un
système à pages de 16 Ko ; `runtime16kPageSizeTested` reste explicitement faux.

La matrice téléphone API 30 / TV API 36 utilise KVM et des mires originales
FFmpeg, avec un serveur limité à une connexion. La référence Test 7 est
contrôlée par son SHA-256. Les séries de 20 sélections et 20 zappings sont
séparées des vidéos MP4. Une image doit contenir la bonne mire et montrer du
mouvement entre deux observations. Les médianes et p95 sont calculés sur les
succès ; les échecs et les séries non exécutées sont conservés séparément.
La latence inclut ADB et les captures : c'est une borne observée, pas un
événement décodeur précis. Le zapping de référence n'est pas mesuré si aucun
aperçu en mouvement ne permet de constituer un point de départ valide.

Le témoin Test 7 immuable peut nécessiter un appui tactile pour fermer son
ancien bandeau d'import sur TV : cette limite de préparation est enregistrée.
Ce secours est interdit au candidat et aux sélections chronométrées.
La saisie de l'URL de mire utilise ADB ; elle ne prouve pas une saisie complète
de texte à la télécommande. Les clips et les résultats restent explicitement
étiquetés **AVD**, **synthétiques**, **sans France 2**, **hors installation Play**.

Les modules de mesure de `qa/` proviennent du travail Direct au SHA
`d745eddd37f3903668f784eb99df7b6ee43de9cb`, avec la correction de préparation
TV de `playback_benchmark.py` au SHA `4bc5fb9aebb74a57ce700d3826fc2a08fe03259f`
et un nouvel orchestrateur `consolidation_proof.py`. Aucun script de
distribution publique n'est repris. Le contenu MP4 lui-même est contrôlé :
un enregistrement noir ne devient pas une preuve par la seule présence
de captures PNG en mouvement ou d'une durée vidéo non nulle.

Le contrôle de Réessayer rétablit la même source temporairement indisponible,
sans sélectionner une autre chaîne. Les refus de connexion simultanée sont
comptés séparément pour le candidat et bloquent son résultat positif ; la seule
limite serveur `maxActive=1` ne peut pas prouver l'exclusivité du lecteur.

Après l'aperçu, `application_checks.py` utilise la même installation vérifiée
par son SHA-256 : favoris, recherche, Accueil cinéma, états vides Films/Séries,
listes et favori après arrêt forcé/relance. Il conserve ses erreurs et ses
captures même si le protocole d'aperçu a échoué. Ces contrôles sur trois chaînes
ne prouvent ni un gros import, ni une lecture VOD, ni une mise à jour Play.

Le refresh M3U migre les favoris dans la même transaction que les chaînes,
par source et tuple URL/nom/groupe exact. Les correspondances incertaines
restent en base sans affectation arbitraire. Le secours natif de lecture du
verrou est enregistré pour le package réellement assemblé, après contrôle
strict du garde historique. Aucun autre package n'est modifié.

## Atlas et Cast

Le client Atlas est intégré sélectivement. Sans URL de Preview confirmée il
affiche une configuration indisponible. Le delta serveur/panel est conservé
dans `atlas-preview-delta.patch`, applicable seulement à la PR 302 au SHA
`0610d5c82e043fdb63d1ad1652f52809115f2f43`. Il n'est ni appliqué au panel commun,
ni déployé. Les tests de serveurs locaux et les tests HTTP simulés ne prouvent
pas une connexion distante réelle entre Atlas et un appareil Android.

Les transports Cast non validés sont indisponibles dans cette édition. Les
gardes Dart refusent les appels avant tout réseau et le bridge natif historique
est remplacé dans l'assemblage Emotion par une réponse d'indisponibilité qui
ne lit aucun argument média et ne journalise rien. Aucun protocole compatible
ni essai physique n'est revendiqué.

## Sortie officielle

`../mobile/emotion/consolidation/official-release.json` décrit les preuves
manquantes. La fiche, le package et les certificats officiels doivent être lus
dans Play Console avant de préparer l'AAB. Une signature debug, un build vert
ou un numéro de test plus élevé ne suffisent jamais. Les essais du canal interne
Play doivent porter sur le même AAB signé et sur les deux formats, avec
conservation des listes, favoris et paramètres à la mise à jour.

La publication reste bloquée tant que ces identités, preuves d'appareils,
politique de confidentialité et déclarations Play ne sont pas établies.
