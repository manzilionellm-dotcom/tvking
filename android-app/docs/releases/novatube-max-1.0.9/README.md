# NOVATUBE MAX 1.0.9 — dossier de livraison

Application : `com.sevenmotion.novatube.tv` · version `1.0.9` · code `1795880004`.

**APK publié et téléchargement vérifié le 10 décembre 2026 à 20:03, heure de Stockholm.**

[Télécharger la version 1.0.9](https://github.com/manzilionellm-dotcom/tvking/releases/download/novatube-max-direct/NOVATUBE-MAX-1.0.9.apk) · [Lien court Downloader](https://novatube.zuno8k.com/max.apk) · [Publication réussie](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48623201616).

Source construite : [`a3131cc368bbe3df7a6127486e624fc82d7e7da7`](https://github.com/manzilionellm-dotcom/tvking/commit/a3131cc368bbe3df7a6127486e624fc82d7e7da7), branche `fix/novatube-max-image-109`.

## Correctifs et portée

- Le lecteur en direct demande le plein écran pendant sa présence au premier plan. Les barres système sont rétablies à la sortie et lors de l'ouverture du guide.
- La qualité automatique ne plafonne plus la résolution d'un flux adaptatif à la taille de l'écran. Elle reste soumise au débit estimé, aux pistes disponibles et aux capacités annoncées du décodeur. Un choix manuel reste prioritaire.
- Le parcours REC → Stop continue de produire un fichier dans la galerie avec la piste audio du flux, dans les scénarios contrôlés décrits ci-dessous.

Ces changements ne créent pas une source 4K absente et ne permettent pas, à eux seuls, de garantir le même rendu que 4K Player sur tous les appareils.

## Fichiers signés

| Fichier | Taille | SHA-256 |
|---|---:|---|
| `NOVATUBE-MAX-TV-1.0.9.apk` | 123 780 300 octets | `846698f00ca56dc4238403e52abdf32847aa22a0ca29ff13eb3a8d008a74cf8a` |
| `NOVATUBE-MAX-TV-1.0.9-1795880004.aab` | 97 056 998 octets | `7828dc4e14bfda434f83d06fdfc5ebe52d80ae217dc9f73610b20fc7b042413d` |

Certificat SHA-256 : `569c8fd1f14c29e8b8b4f931abaaada994a0613a258c315c3ea486d10fff526f`.

L'APK conserve le certificat de la 1.0.8. Son contenu utile a été comparé aux 1 241 entrées du fichier universel dérivé du bundle signé. Les 1 259 entrées signées de l'AAB ont été vérifiées. Android minimal : API 24 ; cible : API 36 ; architectures : ARM 32 bits, ARM 64 bits, x86_64.

## Vérifications accomplies

| Contrôle | Résultat et limite |
|---|---|
| Construction du code 109 | [Run 48593920913, tentative 2](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48593920913) réussi. |
| Tests Flutter | 263 réussis, 18 ignorés, puis une seconde série de 10 réussis. Les séries ne sont pas présentées comme des cas uniques cumulés. |
| Politique de sélection Media3 | 4 tests Kotlin/JVM réussis sur la source exacte et Media3 1.5.1. Capacités de décodeur simulées ; aucune preuve de décodage matériel fournie par ces tests. |
| REC → Stop → galerie | Quatre cas réussis : TS direct, HLS TS, HLS fMP4 et HLS avec AAC séparé. Vidéo, audio, MediaStore et relecture depuis le sélecteur Android contrôlés. |
| Rendu et sélection de qualité | [Run 48615562544](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48615562544) réussi sur Android 11 émulé : rectangle vidéo 1920 × 1080 sur écran 1920 × 1080 dans les deux modes ; demandes de segments 720p puis 2160p sur la mire adaptative. |
| Import et lecture de l'APK signé final | [Run 48617727820](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48617727820) réussi : empreinte du fichier réellement installé contrôlée, formulaire M3U utilisé, liste synthétique téléchargée et mire lue sur tout l'écran, sans crash observé. |
| Installation de l'APK signé final | [Run 48614804077](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48614804077) réussi : mise à jour réelle depuis la 1.0.8 publique, même installation, code appareil conservé, activité principale lancée, aucun crash du package observé. |

Les tests de galerie emploient une variante release x86_64 du même code, avec certificat de test et backend local. Les vidéos de ces scénarios sont en **640 × 360**. La preuve précédente en 3840 × 2160 / 26,5 secondes concerne la **1.0.8**, pas ce run 1.0.9.

Le test de mise à jour emploie, lui, les octets exacts de l'APK signé destiné au téléchargement, avec sa configuration de production. Il ne valide ni une lecture IPTV, ni REC, ni l'import M3U. L'ouverture exploratoire du formulaire n'a pas été mesurée ; un message de serveur inaccessible est apparu pendant cette exploration. Le [diagnostic ciblé](backend-diagnostic.json) ne démontre ni une panne générale du backend ni une régression 109 : un GET public du thème répond 200, le parcours d'ouverture du formulaire ne dépend pas du réseau et le banc journalise une erreur de buffer graphique. La cause exacte demeure INCERTAINE. Le contrôle ciblé suivant sur Android 11 a **levé l'incertitude du parcours d'import** : [résultat du binaire officiel](official-playback-smoke.json), [capture de lecture](rendu/official-apk-fixed.png). Il emploie les octets signés destinés au téléchargement et le backend de production inchangé, avec activation par l'usage normal de l'application. Le flux vidéo est une mire synthétique locale 1080p. Ce succès ne constitue pas un diagnostic rétrospectif de l'incident graphique Android 14 et ne valide pas tous les appareils physiques.

## Mesure du rendu de NOVATUBE

La mire fixe 1080p et la mire adaptative occupent toutes deux le rectangle `[0, 0, 1920, 1080]` sur un écran 1920 × 1080. Les barres système n'occupent plus de pixels dans la capture du lecteur. Sur la mire adaptative, le premier segment 2160p est demandé 21,9 secondes après le premier segment 720p. Cette durée décrit ce banc local ; elle ne constitue pas un délai garanti sur Internet.

Les huit plages de couleur mesurées sont identiques entre les deux modes de NOVATUBE. Cela ne démontre ni l'égalité avec 4K Player ni la fidélité colorimétrique absolue. Le banc utilise le même APK de test que les contrôles galerie, Android 11 émulé et SwiftShader. Il ne valide pas les décodeurs matériels, le HDR ni la fluidité sur une télévision physique.

Une reproduction locale de la mire avec FFmpeg 7.1.6 révèle un écart de couleurs : les captures Android sont plus proches d'un décodage forcé BT.601 que du décodage normal BT.709 annoncé par le flux. L'écart maximal mesuré est de 3/255 contre 27/255. **INCERTAIN : l'origine applicative, décodeur ou compositeur de l'émulateur n'est pas établie.** La reproduction utilise la même recette mais pas les octets encodés originaux du runner ; aucun filtre compensatoire n'a été ajouté à l'application. [Détail de cette analyse](rendu/color-check.json). La revue du chemin effectivement utilisé confirme une préférence de contraste à `false`, transmise avant l'URL au lecteur, et une sortie Media3 / MediaCodec → SurfaceView sans installation d'effet GL propre à l'app. Les filtres HDR ne concernent pas cette mire H.264 SDR sous API 30. Aucun correctif de couleur applicatif n'est justifié par cette seule mesure.

[Mesures brutes](rendu/results.json) · [Capture fixe](rendu/fixed.png) · [Capture adaptative](rendu/adaptive.png).

## Comparaison avec 4K Player

Référence : APK `com.manthefew`, version `334.2`. À ce stade, le même flux de test n'a pas été ouvert par le parcours public des deux applications. L'écran des listes de la référence montre une liste existante ; elle n'a pas été modifiée. La [lecture du callback d'appui long](4k-import-observation.json) confirme qu'il retourne immédiatement `false` sans menu d'import. Les trois présentations de cet écran ne comportent pas de bouton Ajouter/Importer ni de champ URL éditable. Les ressources App Instructions décrivent un téléversement externe de playlist ; l'élément playlist_url est un texte informatif et loginurl est vide dans les ressources. Aucun chemin utilisable vers un ajout M3U n'a été établi. La présence de modèles Portal Address / Connect to server ne démontre pas à elle seule une voie publique accessible. Cette vérification n'exclut pas tous les autres parcours normaux de configuration.

**INCERTAIN : l'équivalence visuelle avec 4K Player n'est pas démontrée.** Un écran plein, un codec annoncé ou une résolution sélectionnée ne suffisent pas à certifier une image identique. Il faut une même source, les mêmes réglages et des captures comparables, puis un contrôle sur le matériel cible.

## Pièces de preuve

- [Manifeste des contrôles](verification.json).
- [Revue détaillée de la source](revue.md).
- [Résultat de mise à jour de l'APK signé](upgrade-smoke.json).
- [Provenance du test de politique vidéo](adaptive-policy-provenance.json).
- [Journal du test de politique vidéo](adaptive-policy-test-run.log).
- [Vérification des substituts Android du test](adaptive-policy-shims.log).
- [Extraits des tests Flutter](flutter-tests.log).

Le lien court [novatube.zuno8k.com/max.apk](https://novatube.zuno8k.com/max.apk) a été contrôlé avant promotion : redirection HTTP 302 vers l'alias GitHub `NOVATUBE-MAX.apk`, avec `Cache-Control: no-store`. Le workflow a vérifié les octets téléchargés à cette adresse après promotion ; ils portent exactement le SHA-256 de l’APK signé testé.

La publication effectuée concerne le téléchargement direct de cet APK. Ce dossier ne prétend pas à une nouvelle validation ou publication dans Google Play.

## Contrôle de publication

La [première tentative](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48619216129) a vérifié et mis à disposition le fichier versionné 1.0.9, puis restauré la 1.0.8 après l’échec du contrôle de l’alias générique. Le SHA reçu et les en-têtes n’étaient pas conservés dans cette première tentative ; sa cause exacte ne peut donc pas être attribuée rétrospectivement au cache.

La révision du contrôleur reconstruit les URL attendues, vérifie les octets par des GET ordinaires, borne l’attente de propagation et conserve des diagnostics filtrés. Elle vérifie l’alias GitHub, le lien court Downloader, puis à nouveau l’alias avant de supprimer la sauvegarde temporaire. Les délais API et téléchargements laissent une réserve de restauration calculée depuis le début réel du job GitHub. Les onze scénarios simulés de ce contrôleur passent ; la relance a ensuite effectué la vérification publique réelle avec succès.

La relance a observé quatre réponses complètes correspondant encore à la 1.0.8 après le renommage. La cinquième lecture canonique a fourni la 1.0.9 après 57,615 secondes. Le lien Downloader, puis une nouvelle lecture canonique, ont ensuite fourni exactement le même APK 1.0.9. Cela confirme une désynchronisation temporaire du lien de téléchargement pendant cette promotion ; les en-têtes sont conservés sans URL signée. La 1.0.8 numérotée reste disponible.

[Reçu de publication](publication-receipt.json) · [Diagnostics publics filtrés](download-diagnostics.jsonl).
