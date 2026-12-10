# NOVATUBE MAX 1.0.9 — mesure du rendu Android 11

Date de mesure : 10 décembre 2026. Package `com.sevenmotion.novatube.tv`.

## Résultat établi

Le [run 48615562544](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48615562544) s'est terminé avec succès. Il mesure **NOVATUBE seul** en deux modes. L'égalité visuelle avec 4K Player **n'est pas établie**.

| Contrôle | Source fixe | Source adaptative |
|---|---|---|
| Statut | Image mesurée | Image mesurée |
| Écran Android | 1920 × 1080 | 1920 × 1080 |
| Rectangle vidéo mesuré | (0, 0)–(1920, 1080) | (0, 0)–(1920, 1080) |
| Segments vidéo réellement demandés | 1080p | 720p au départ, puis 2160p |
| Plages RGB | 8 plages mesurées | Identiques aux 8 plages du mode fixe |

Le passage aux segments 2160p arrive 21,9 secondes après la première requête de segment 720p dans cet essai. Cette durée inclut le comportement d'adaptation et les conditions du laboratoire ; elle ne décrit pas un délai garanti sur une TV ou une connexion réelle. Le choix de segments 2160p ne signifie pas que l'écran de l'émulateur affiche 3840 × 2160 pixels : sa sortie reste 1920 × 1080.

Les captures montrent la bordure entière de la mire et le cercle de référence. Le mode fixe a encore le bouton temporaire Cast ; il ne recadre pas la vidéo. La capture adaptative ne montre plus cette commande.

## Méthode et limites

- APK d'émulateur construit depuis `a3131cc368bbe3df7a6127486e624fc82d7e7da7`, artefact `16429508975` du [build 48593920913](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48593920913), avec le backend Atlas local de test.
- Android 11, émulateur Google APIs x86_64 ; même écran et même mire générée localement pour les deux modes.
- Mire H.264 / HLS, signalée BT.709, plages de couleur et cercle géométrique. Aucun flux client ni contenu tiers.
- Les pixels du compositeur Android et les requêtes des segments HTTP sont vérifiés séparément. Un simple lancement de l'activité n'est pas compté comme une lecture.
- Ces mesures ne couvrent pas le backend de production, la signature du fichier public, le HDR, la fluidité sur TV physique ou un comparatif perceptuel avec 4K Player.
- Par rapport aux valeurs RGB du PNG avant encodage, l'écart maximal capturé vaut 25/255 ; l'écart absolu moyen sur les 24 composantes vaut 7,17. Ce n'est pas une note de qualité. Une reproduction locale avec les mêmes paramètres d'encodage (FFmpeg 7.1.6, pas les octets originaux du runner) confirme des métadonnées H.264 High, yuv420p, plage TV, BT.709 pour espace, transfert et primaires. Le décodage FFmpeg normal reste à ±3/255 du PNG. Un décodage explicitement forcé en BT.601 se rapproche à ±3/255 des captures Android, contre jusqu'à 27/255 avec le décodage BT.709 normal. Cela suggère une conversion de lecture/composition proche de BT.601 pour une source marquée BT.709. L'attribution au lecteur, au décodeur ou au compositeur de l'émulateur est **INCERTAINE**. Aucun filtre correctif n'a été ajouté à l'app sur cette seule base. Les [mesures de cette reproduction](color-check-reproduced.json) sont conservées séparément des captures Android.

## Correction du banc de test

Les anciens essais avaient échoué dans l'importation. Sous Android 11, le formulaire présente deux vrais `EditText`, mais leurs attributs texte, description et identifiant de ressource sont vides. Le mot « URL » est toutefois visible dans le champ M3U. L'association de cette position OCR au seul rectangle de champ adjacent identifie la bonne entrée, sans prendre le champ Nom.

Cette correction a été vérifiée sur la capture réelle : URL à (231, 461), centre du champ M3U à (540, 461), champ Nom exclu à (540, 767). L'importation a ensuite été prouvée par la requête `channels.m3u`, puis les segments de la mire.

L'aide Android « Got it » est fermée avant les mesures. Les deux apps de test sont arrêtées entre les scénarios pour empêcher un lecteur en arrière-plan de contaminer les requêtes de l'autre. Le banc renvoie une erreur si un mode demandé n'a pas été mesuré.

## État de la référence 4K Player

Référence installée : `mnziuuuuu.apk`, libellé **4K Player**, package `com.manthefew`, version **334.2**, code **3342000**.

Le [run de diagnostic 48614021238](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48614021238) a ouvert l'action publique **Change Server**. Elle affiche une tuile 8K indiquée en ligne, associée à un MAC générique d'émulateur. Cette tuile n'a pas été ouverte, modifiée ou supprimée, et aucun flux de cette liste n'a été testé. Aucun import de la mire n'a été accompli dans la référence.

Le dernier run réussi est volontairement limité à NOVATUBE. Il ne valide ni une supériorité ni une identité de rendu par rapport à 4K Player. Les fichiers de diagnostic contenant les identifiants synthétiques restent séparés de ces preuves publiques.

## Preuves

- [Image source fixe](novatube-fixed.png)
- [Image source adaptative](novatube-adaptive.png)
- [Mesures et requêtes HTTP synthétiques](novatube-results.json)
- [Banc de test](../../ci/qa4k/rendu.py)
