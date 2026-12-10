# Revue ciblée de NOVATUBE MAX 1.0.9

Source contrôlée : `a3131cc368bbe3df7a6127486e624fc82d7e7da7`, branche `fix/novatube-max-image-109`.
La revue utilise exclusivement cet objet Git.
Aucune source de l’application modifiée. Aucune compilation complète relancée.

## Résultat

Aucune régression applicative bloquante démontrée dans les correctifs plein écran et qualité automatique. Les quatre tests de sélection native passent sur la source exacte. Les limites des preuves sont décrites ci-dessous.

## Qualité automatique — vérification exécutée

Les fichiers `AdaptiveVideoPolicy.kt` et `AdaptiveVideoPolicyTest.kt` ont été extraits de l’objet Git a3131cc puis compilés seuls avec Kotlin 2.1.0, les vraies classes Media3 1.5.1 et JUnit 4.13.2. Résultat : **OK (4 tests)**, 0,077 seconde d’exécution JUnit.

Les cas vérifiés sont :

- Un écran de 1280 × 720 ne plafonne plus la sélection à 720p quand 1080p est disponible et admissible.
- À 4 Mbit/s estimés, une variante à 2,9 Mbit/s est admise avec la fraction 75 %, et ne l’est pas avec 70 %.
- À 500 kbit/s estimés, la variante la plus basse de la gamme de résolutions est retenue.
- Avec assez de bande passante, la sélection peut atteindre 2160p ; la présence de pistes que le décodeur annonce compatibles et un choix manuel 720p gardent la priorité.

Ce test utilise des capacités de décodeur et une estimation de débit contrôlées. Il exécute le vrai algorithme Media3, mais utilise trois substituts Android pour Build, SystemClock et Log. Il ne prouve ni le rendu UHD matériel, ni les transitions de qualité pendant un réseau fluctuant, ni les performances HDR.

Les trois substituts ont été vérifiés dans leur source **et leur bytecode compilé** :

- Log.w et Log.d retournent simplement 0.
- SystemClock.elapsedRealtime utilise System.nanoTime divisé par 1 000 000 ; uptimeMillis délègue à cette horloge monotone.
- Build fournit uniquement une identité locale et SDK_INT = 24.

Aucune classe ni méthode Media3 n’est remplacée. Les classes DefaultTrackSelector, AdaptiveTrackSelection, Format et TrackGroup proviennent des JAR Media3 1.5.1. Le SDK simulé et les capacités du renderer de test limitent la portée à la politique de sélection ; ils ne prétendent pas reproduire un décodeur Android physique. Détail : `adaptive-policy-shims.log`.

Provenance : `adaptive-policy-provenance.json`. Journal : `adaptive-policy-test-run.log`. Les deux fichiers Kotlin testés sont identifiés par leurs chemins dans le dépôt et leurs empreintes SHA-256.

Le précédent dossier quality-test contenait un JAR et un script, mais aucun journal conservé démontrant son exécution. Le run de construction 48593920913 n’exécutait pas ces quatre tests Android. La vérification décrite ici est une nouvelle exécution ciblée et identifiée.

## Plein écran — revue et preuve existante

Le lecteur Dart demande le plein écran uniquement quand sa route est au premier plan. Une route ouverte au-dessus rend les barres ; le retour au lecteur les masque ; la fermeture confirmée bloque une demande tardive provenant du même écran. Chaque lecteur dispose d’un identifiant propriétaire afin que sa destruction tardive ne rende pas les barres d’un autre lecteur.

Le code Android mémorise la visibilité initiale des barres et leur comportement, les masque avec réapparition transitoire au geste, puis rétablit l’état mémorisé. La fenêtre PiP est laissée au système ; le code réapplique l’état lors du retour à la fenêtre normale.

Le journal du run 48593920913 confirme le succès du test Flutter « le plein écran rend les barres au guide puis à la liste », le 10 décembre 2026 à 17:38:04, heure de Stockholm. Ce test contrôle les messages Dart→Android, pas la visibilité physique des barres. Le même run indique 263 tests réussis, 18 ignorés, puis une seconde série de 10 réussis.

La capture Android 04-local-playback.png de la preuve galerie direct-ts montre les barres masquées en paysage. Elle contient aussi l’aide système « Viewing full screen / Got it » ; cette aide doit être fermée avant toute mesure comparative des pixels. Cette capture ne démontre pas à elle seule la restauration des barres après sortie ni un cycle PiP complet.

## Ce que prouve réellement le run galerie 109

Run : https://github.com/manzilionellm-dotcom/tvking/actions/runs/48593920913

Le run porte sur le SHA a3131cc. Les quatre formats direct TS, HLS TS, HLS fMP4 et HLS avec AAC séparé ont passé les vérifications galerie.

L’APK installé par ces tests est un **APK release de test recompilé**, x86_64, signé avec la clé debug et configuré avec `BACKEND_URL=http://127.0.0.1:8788`. L’APK universel destiné à la livraison est construit avec le backend de production et une autre signature. Ils partagent le SHA et les options fonctionnelles NOVATUBE, mais pas les mêmes octets. On ne doit pas présenter ce run comme une installation de l’APK signé final.

La preuve direct-ts identifie le SHA-256 de l’APK de test : `8367d785d3324b59dcd03e38a4b92d2526be889fb9bdff718046b1ee4800fdb7`.

La mire de ces scénarios est de 640 × 360 à 25 images/s. Le fichier direct-ts enregistré dure 24,8907 secondes et contient une vidéo H.264 ainsi qu’une piste AAC. Le contrôle vérifie notamment des images distinctes, un son à 440 Hz, une fin de fichier décodable, l’export MediaStore, la sélection dans la galerie système, l’identité du fichier sélectionné et son décodage audio par Android.

La preuve UHD 3840 × 2160 / 26,5 secondes appartient au précédent run 108, pas à ce run 109. L’émulateur n’apporte pas de preuve d’écoute sur les haut-parleurs d’un téléphone physique.

## Portée et point de maintenance

L’option qualité automatique est injectée dans les créations NativeVideoView de la variante NOVATUBE. Elle retire une contrainte de sélection sur un flux adaptatif existant ; elle n’améliore pas les pixels d’une source fixe et ne crée pas une piste 4K absente.

Un point de maintenance CI existe : le module JVM `logic-test` inclut les sources Kotlin Android via un répertoire parent sans exclure AdaptiveVideoPolicy.kt, alors que ses seules dépendances déclarées sont les tests Kotlin. Les fichiers d’enregistrement dépendant d’Android/Media3 y étaient aussi déjà inclus avant 109. Il faudra corriger ce périmètre avant de présenter le workflow générique quality-zuno comme valide. Cela n’invalide pas la compilation APK 109 ni les quatre tests ciblés exécutés ici.

Le risque précis est une erreur de compilation Kotlin du workflow générique video_logic (« unresolved reference: androidx/android »), avant l’exécution de ses tests. Ce n’est pas une régression démontrée du binaire livré. La correction recommandée est de définir positivement le périmètre JVM pur :

```kotlin
kotlin.setSrcDirs(listOf("../android/src/main/kotlin/com/manzilionellm/native_video_player/logic"))
```

Les 38 fichiers de ce répertoire n’importent ni Android, ni AndroidX, ni Flutter. Cette sélection évite que de nouveaux fichiers Android entrent silencieusement dans le module JVM. Les tests de politique Media3 doivent rester dans leur cible Android ou dans un harness dédié disposant explicitement de ces dépendances. Aucun changement de ce module ni relancement de son workflow n’a été effectué pendant cette revue.

Les résultats de la comparaison avec 4K Player et du contrôle de l’APK signé final sont consignés séparément dans le rapport de livraison et dans `verification.json`.
