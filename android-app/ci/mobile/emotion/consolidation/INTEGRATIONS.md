# Intégrations isolées du candidat Emotion

Ce répertoire s'applique exclusivement à l'arbre Emotion assemblé. Aucun
fichier natif partagé, package, clé ni configuration d'une autre application
n'est changé dans le dépôt. Le candidat reste un package de revue tant que la
fiche et la signature Play officielles ne sont pas établies.

## Ordre client

1. Préparer l'arbre Emotion depuis les sources épinglées et appliquer tous
   les correctifs récents Direct, identité, navigation et `official-readiness.patch`.
2. Appliquer `consolidation/device-atlas.patch`.
3. Appliquer `consolidation/cast-guard.patch`.
4. Effectuer les préparations Android historiques, y compris le bridge Cast,
   puis les règles Emotion et la préparation de configuration consolidée.
5. Exécuter `prepare-native-consolidation.py <arbre Android préparé>` en dernier.
   Ce script exige `com.manzilionellm.tvking.emotionreview3`, préserve Gradle,
   le libellé et la signature, et refuse d'inventer une identité Play.

Le patch appareil est repris du commit `09c323eb3637dd80669624004466c94d08529488`.
Il s'applique sans copier l'ancien `launch-identity.patch` et sans utiliser la
recette distincte Emotion Atlas test 1. La nouvelle préparation native réutilise
le canal Keystore du travail Atlas, sans ses changements de package/libellé.

## Atlas

Définitions de recette : `PLAY_BUILD=true`, `EMOTION_BRAND=true`,
`EMOTION_ATLAS_TEST=true`. `EMOTION_ATLAS_BASE_URL` doit désigner une instance
de test explicitement isolée. Avec une URL absente/invalide, l'app reste en
« Configuration indisponible » et ses listes personnelles restent utilisables.
Les tests Flutter emploient un transport simulé ; ils ne changent pas le
transport HTTP réel utilisé dans l'application.

Le thème reste isolé par endpoint et identité, avec cache hors ligne,
révisions monotones, contrôle du contraste et dissociation durable. Aucune
activation commerciale, expiration, source, notification, DNS ni mise à jour
à distance n'est reliée à cette extension.

### Delta serveur / panel séparé

`atlas-preview-delta.patch` cible exclusivement
`0610d5c82e043fdb63d1ad1652f52809115f2f43` (PR302). **Il n'est pas appliqué au
backend de production ni par le build Android.** Il contient seulement :

- module/routage appareil Emotion et droits admin dans l'API Atlas ;
- fonctions cryptographiques nécessaires, absentes de cette ancienne base ;
- écran Appareils Emotion, client API et utilitaires ciblés ;
- tests et serveur local de contrôle avec SQLite fictive.

Activation explicite du serveur : `EMOTION_DEVICE_TEST=true`. Activation du
parcours panel : `VITE_EMOTION_DEVICE_TEST=true`. Le serveur local n'écoute
que `127.0.0.1`. Aucun secret serveur/admin n'est destiné à l'APK. Ne pas
appliquer ce delta à une autre base sans comparer ses gardes existantes.

La PR302 ne possède pas `/api/device-proof` : son absence (404) est préservée.
Le delta ne copie pas cette route depuis une autre branche et ne modifie
pas les règles des identités non Emotion.

## Cast

Aucun récepteur réel n'a été validé. Le candidat Emotion désactive donc
Google Cast, DLNA, Roku et l'ancien partage navigateur. Les boutons globaux
sont masqués ; un ancien accès affiche une indisponibilité explicite et les
réglages indiquent que la lecture locale reste disponible.

La politique est compilée dans cette seule édition ; aucune préférence ni
variable distante ne permet de la réactiver. Le manager refuse avant son
prévol média, la factory n'instancie aucun transport historique, les
transports directs refusent eux aussi, et la signature du proxy distant est
interdite. Le bridge natif final ne lit pas les arguments médias, n'initialise
pas le SDK, n'ouvre aucun réseau et n'écrit aucun log. Il répond
`CAST_UNAVAILABLE` ou `false` aux anciennes demandes.

Cela supprime les trajets identifiés de divulgation pour cette édition.
Cela **ne constitue pas un correctif de compatibilité Cast validé**. Toute
réactivation exige un nouveau lot vérifié : récepteur identifié, HLS/TS
synthétiques, confidentialité, exclusivité de session, reconnection et tenue
30 à 60 minutes. Aucune marque n'est déclarée compatible par ce candidat.

## Vérifications

Exécutées localement le 12 décembre 2026 sur le delta isolé exact :

- Backend réel Worker + SQLite : **26/26** tests réussis.
- Panel, tests ciblés : **10/10** réussis ; compilation TypeScript réussie.
- Client Atlas, tests Flutter sur le candidat assemblé : **23/23** réussis.
- Confidentialité/refus Cast et anciennes surfaces, tests Flutter : **6/6** réussis.
- Préparation native sur une copie minimale d'un vrai arbre Android :
  Gradle et libellés identiques, deux bridges sans argument média/log/SDK,
  marqueurs HLS/TS fictifs éliminés, canal Keystore présent. Le secours natif
  de lecture du verrou est raccordé au package `emotionreview3` dans les deux
  activités, au lieu du garde `emotionreview2` hérité. Un garde inattendu fait
  échouer la préparation avant toute écriture ; ce refus est aussi testé.

Le job Test 8 téléphone `150615390439`, au SHA
`181565f518c33819b0ac3e17f3a2c5f312e4f961`, avait affiché l'erreur de lecture
du verrou pendant le cas `08-lock-cold-background-back`. Le garde natif
inadapté rendait effectivement le secours indisponible sur ce package.
Le déclencheur initial de l'échec/délai de la lecture primaire reste inconnu.
La vérification de préparation prouve le raccordement source corrigé ; elle
ne remplace pas un nouvel essai du démarrage sur Android.

Les six tests `test/emotion/cast_consolidation_privacy_test.dart` exercent
les vrais points d'entrée Dart avec URL HLS et TS fictives, identifiant/mot
de passe/marqueur, piège HTTP et compteur de canal natif. Ils attendent zéro
probe, transport, client HTTP, appel natif ou marqueur dans les logs. Ils
valident un **refus confidentiel**, pas la lecture d'un flux.

Une première exécution Flutter locale a été bloquée automatiquement car la
détection de plateforme Flutter tentait le service de métadonnées cloud.
La reprise autorisée utilise `CI=true` après vérification du court-circuit
dans `bot_detector.dart`, plus `--no-version-check`, `--no-pub` et les options
de télémétrie désactivée. La reprise a exécuté les 23 tests Atlas avec succès. Après correction
du périmètre de capture `debugPrint` du seul harnais de tests, les six tests
Cast passent. Aucun accès au service de métadonnées n'a été requis par cette reprise.

Ces preuves ne valident ni Atlas distant, ni un Android physique, ni une TV
physique, ni un récepteur Cast. Aucune publication n'est effectuée ici.
