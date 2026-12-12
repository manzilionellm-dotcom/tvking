# Emotion TV — qualification privée à partir de l’Essai 8

## Identités et périmètre

`run_avd.sh` refuse tout témoin différent des 200 356 364 octets de l’Essai 8,
SHA-256 `c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622`.
Le candidat doit avoir le même package de revue,
`com.manzilionellm.tvking.emotionreview3`, la version
`0.4.0-emotion-test.8-fix.1` et le code `12001`. Le témoin reste en version
`0.4.0-emotion-test.8`, code `12`.

Le lanceur vérifie les signatures, les manifestes, l’identité du fichier
effectivement installé et l’égalité octet pour octet des six ressources de
logo et de fond préservées. Les APK sont exécutés sans instrumentation.

Le garde `Device` refuse les appareils qui ne sont pas des émulateurs.
Chaque installation fraîche ne touche que les données du package de revue
dans l’AVD jetable du job. Aucun APK tiers, compte fournisseur, service Atlas
ou publication n’est utilisé par cette suite.

## Exécution

Préparer Java 21, le SDK Android, KVM, `ffmpeg`, `python3-pil` et
`python3-numpy`, puis les chemins `platform-tools`, `emulator` et
`cmdline-tools/latest/bin`. Fournir `ANDROID_HOME` et `RUNNER_TEMP`.

```bash
bash android-app/ci/emotion_mission1/run_avd.sh \
  /chemin/prive/Emotion-TV-Test-8.apk \
  /chemin/prive/Emotion-TV-8-Fix-1.apk \
  /chemin/preuves phone
```

Un second job indépendant utilise le profil `tv`. Les profils demandés sont
Android API 30 Google APIs x86_64 pour téléphone et Android TV API 36 x86_64
pour télévision. Les deux APK passent sur le même AVD dans chaque job.

`MISSION1_REPETITIONS` vaut 5 par défaut pour les sélections vidéo, et
`MISSION1_IMPORT_REPETITIONS` vaut 3 pour chaque taille d’import. Les imports
alternent l’ordre témoin/candidat. Les percentiles utilisent le rang le plus
proche : avec moins de 20 succès, P95 est le maximum observé et reste fragile.

Exporter uniquement le dossier de preuves. Le répertoire de travail
contient les champs source locaux, les fixtures et les journaux de processus ;
il n’est pas destiné aux artefacts ou à la livraison.

## Provenance des utilitaires

- `playback_observer.py` reprend les sélecteurs `Device`, le détecteur de
  quatre marqueurs et la comparaison de mouvement de
  `android-app/ci/emotion_live_benchmark/playback_benchmark.py` de la ligne
  de travaux PR #306. L’orchestration Test7/Test9 a été retirée. Le
  constructeur d’observation est minimal et l’origine monotone est rendue
  explicitement pour rattacher une image à l’instant de soumission d’import.
- `witness_server.py` conserve uniquement le générateur et les palettes A/B
  du même banc. Toute déclaration de limitation fournisseur a été retirée.
- `mission_media.py`, `run_suite.py` et `run_avd.sh` constituent le scénario
  Essai8/candidat. Le sélecteur des champs M3U TV reprend la logique de
  `emotion_review/smoke.py` Essai8, sans exporter les XML des formulaires.

## Preuves et limites

Les quatre marqueurs doivent identifier la bonne source et deux zones
différentes de cette source doivent changer. Un logo, un spinner ou un
simple état « playing » ne valide pas le test. Le parcours filmé couvre le
panneau d’aperçu, le plein écran et le retour, avec contrôle du même choix
et du même focus sur TV. Les colonnes 22/27/51 et le ratio 16:9 sont contrôlés
sur la structure sémantique du cadre observé.

Les mires TS sont diffusées indéfiniment en temps réel. Les mires HLS sont
des listes VOD synthétiques de 120 secondes : elles ne prouvent pas le
comportement d’une fenêtre HLS en direct. Le serveur ne simule pas un quota
fournisseur de connexion.

Les sélections chronométrées observent les pixels immédiatement après
l’entrée ADB, sans sondage UIAutomator dans cette fenêtre. Les résultats
restent des bornes supérieures avec le coût des captures. Les imports
distinguent le catalogue complet visible, une sélection confirmée réellement
utilisable, une première image observée après cette confirmation, et la fin
visible. Cette première image peut être apparue avant le sondage : aucune
précision native n’est revendiquée. Le premier cadre Flutter au démarrage
est identifié séparément, depuis les marqueurs déjà présents dans l’APK8.

Après les mesures Direct et d'import, un scénario séparé s'exécute pour
chaque APK : une liste valide de 3 000 chaînes est préparée, puis Accueil →
Mes listes → Ajouter une liste ouvre un second import qui répond réellement
HTTP 503. Le compteur précédent et une sélection réelle sont contrôlés.
Modifier le lien doit retrouver la saisie en mémoire, sans exporter le
formulaire ; une seconde tentative échoue encore. Le serveur est rétabli,
puis Réessayer est atteint au D-pad sur TV. Les 25 000 nouvelles entrées
appartiennent à un groupe nommé distinct pour ne pas présumer si l'app
agrège les sources. Leur transfert est ralenti uniquement dans le serveur
de test ; le test exige des quantités UI croissantes et des octets réellement
transmis croissants. Un échec de ce scénario reste indépendant des preuves
Direct déjà collectées. Aucun repli tactile n'est accepté pour son réessai TV.

Sur TV, les actions de lecture utilisent les touches. La saisie initiale du
lien synthétique utilise un toucher du champ et ADB text. Si la fermeture du
bandeau d’import échoue au D-pad, un toucher de préparation est enregistré
comme repli ; ce scénario reste partiel ou échoué, tout en permettant les
tests de lecture. Il ne valide pas l’import intégralement à la télécommande.

Les exports ne comprennent ni XML de saisie, ni URL de playlist, ni identifiant
ni clé. France 2 non vérifiée. Appareils physiques, audio, vidéo HLS à fenêtre
glissante, quota fournisseur et compteurs natifs d’images perdues non exécutés.
Un rapport terminé n’est pas, à lui seul, une validation du candidat : les
résultats individuels et les vidéos doivent être relus.
