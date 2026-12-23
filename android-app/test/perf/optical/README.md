# ZUNO · mesurer la lecture visible

## Reprise sur téléphone ou TV

Depuis ce dossier, avec Python 3, NumPy, Pillow, FFmpeg/ffprobe (libx264, AAC), DejaVu Sans Mono et Android Platform Tools. La mire est en anglais pour garder les mêmes pixels sur tous les lecteurs. Les quatre contrôles durent six secondes chacun.

```bash
python3 calibrate.py preuves/etalonnage
python3 campaign.py > transitions.csv
adb devices -l
python3 serve.py --bind 0.0.0.0 --public http://IP_LAN_DU_BANC:18223 --root preuves/source
```

Remplacer IP_LAN_DU_BANC par l’IP privée de la machine, utiliser un réseau de laboratoire. Laisser tourner la dernière commande. Ajouter `http://IP_LAN_DU_BANC:18223/list.m3u` au lecteur, et `/xmltv.php` pour le guide. En Xtream utiliser la même origine et les valeurs synthétiques `bench` et `bench`. Sur un émulateur, le serveur par défaut et `adb reverse tcp:18223 tcp:18223` évitent le Wi-Fi. Pour les gros catalogues relancer le serveur avec `--count 5000` puis `--count 20000`. Les grandes listes sont des alias pour le test d’import. Pour les zaps utiliser les six entrées correspondant à six mires distinctes.

Une caméra fixe à 60 i/s ou plus doit voir le contact du doigt, la touche de la télécommande et la vidéo. Garder la piste sonore du haut-parleur. Cadrer l’écran de face. Utiliser un témoin lumineux de contact si la touche est cachée. Étalonner au même emplacement avec les quatre clips, y compris en aperçu. Vérifier la détection sur les images de la caméra avant la campagne. Une image illisible ou un rectangle noir donne une mesure invalide. Vérifier une seconde sortie et distinguer écran réellement noir, capture noire et zone vidéo mal recadrée.

```bash
python3 observe.py film.mp4 --target 2 --press 4.5167 --crop 1280:720:240:120 --frames essai-001.csv > essai-001.json
curl --fail -X POST http://127.0.0.1:18224/cut/5
python3 campaign.py --score zaps-un-appareil-une-version.csv
```

Les valeurs de géométrie et d’appui ci-dessus sont des exemples. Relever le premier contact sur la vidéo d’origine, dans le temps de présentation du fichier. Garder cette image, la précédente et la capture complète. Recadrer uniquement le contenu vidéo dans son rapport 16:9. En cas de perspective, rectifier les quatre coins avant décodage sans modifier les PTS. Vérifier que la chaîne affichée avant l’appui diffère de la cible. Compter la première image cible confirmée par deux numéros d’image ultérieurs. Le détecteur accepte des images répétées, exige trois numéros croissants en 200 ms et interrompt une série sans progression en 120 ms. Un faible débit de capture qui empêche cette confirmation invalide le chronométrage. La fenêtre sonore vaut 40 ms et suit la fréquence propre à la cible.

Le verdict temporel suppose un appui identifié, des PTS continus et une capture jusqu'à l'expiration ou au succès. Un fichier interrompu avant quinze secondes ne prouve aucun timeout. Un seul clip synthétique suffit pour vérifier le calcul, mais le rendu Android et le point de départ doivent être qualifiés pour chaque montage. En cas de chevauchement avec trois secondes dans l'intervalle d'incertitude, signaler le cas et fournir les deux bornes du compte.

## Protocole avant la première série

| Épreuve | Objectif par lecteur et appareil |
|---|---|
| Zap | 4 blocs de 25. Délai maximal 15 s par appui. Rejouer le même CSV. Début de bloc sur CH01. Consigner cache conservé ou réinitialisé et toutes les chaînes déjà ouvertes. Le drapeau « première du bloc » décrit l'ordre, la première ouverture à froid exige une préparation distincte. |
| Aperçu → plein écran | 30 passages si disponibles. Confirmer le nouvel emplacement plein écran et la progression. Durée totale, noir, son perdu, décalage du compteur avant/après. Délai 15 s. |
| Stabilité | 3 × 90 min sur CH01. Détecter un numéro immobilisé ≥240 ms, compter le temps au-delà de l'intervalle nominal d'une image. Ventiler trous de capture, image figée, écran noir et son seul. Conserver les fenêtres brutes autour des incidents et le flux indépendant. |
| Coupures | 5 × chacune de 5, 15, 60 s pendant la lecture. Bloquer playlists HLS et segments au même point, en interrompant les connexions actives. Préserver encodeur et guide. Attendre la stabilisation entre incidents. Classer tampon intact / récupération automatique / action manuelle / échec. Observations pendant 120 s après rétablissement. |
| Ouverture | 30 après arrêt complet avec catalogue conservé, 30 depuis arrière-plan, première installation à part. PTS du premier écran, accueil utilisable, première bonne image en mouvement. |
| Catalogue / guide | M3U et Xtream séparément, 5 000 puis 20 000 entrées. Rechercher la dernière entrée. Marquer première chaîne lançable, import complet, recherche, défilement et guide. |
| Faible mémoire | Sur box physique dédiée, enregistrer focus, blocages, relances et dumpsys meminfo avant/après le cycle. |
| Mobile, cast, enregistrement | Presse-papiers contenant la liste avant le premier lancement, ajout manuel, clavier, retour portrait. Cast jusqu'au rendu sur le récepteur, puis vrai fichier enregistré décodé jusqu'à la fin avec vidéo progressive et son. |

Pour quatre lecteurs, tourner l’ordre ABCD / BCDA / CDAB / DABC. Pour trois lecteurs, tourner ABC / BCA / CAB, puis contrebalancer le bloc restant lors de la répétition. Noter modèle et RAM, Android, édition, version, SHA, batterie, température, économies, réseau, décodage, préchargement et tampon. Garder les réglages par défaut pour la première passe. Ne comparer deux séries que si résolution, codec, cadence et retard réel sont documentés. Les traces Media3, réseau et SQLite sont des diagnostics supplémentaires.

Pour le retard sur le direct, placer une horloge du serveur dans le champ caméra. Filmer un changement d'horloge connu au début, au milieu et à la fin, estimer l’incertitude incluant rafraîchissement du moniteur, caméra et lecture optique. Rapprocher la trame visible du fichier live-clock.csv de sa chaîne, comparer à l'UTC caméra étalonné. Sans cet étalonnage aucun retard absolu. Pour la dérive A/V suivre l’accent aux images multiples de 25 et corriger le décalage audio/vidéo du montage mesuré avant série. Réseau local fixe d'abord. ABR, HEVC/4K, réseau géographique vérifié et série avec source personnelle constituent des jeux de résultats distincts.

CSV pour le calcul, une ligne par tentative avec `device,apk,settings,block,step,status,zap_s,evidence`. Statuts acceptés `success,timeout,wrong_channel,crash,manual,capture_invalid`. P95 par rang plafond de 0,95 × succès. Médiane sur succès, échecs et invalidations visibles. Conserver toutes les tentatives et les causes incertaines. En absence de mesure la cellule est « NON MESURÉ ».

## Diagnostic interne du dépôt

Le fichier xtream_import_bench_test.dart construit 919 catégories, de 10 000 à 100 000 chaînes, et mesure le chemin Dart/SQLite sur la machine de développement. import_retention_bench_test.dart dénombre les objets Channel encore vivants pour 50 000 entrées et un guide en attente. Le fournisseur commun de ce dossier est indépendant de la VM Dart. Les scripts AVD n'utilisent ni catalogue d'un client, ni licence Premium, ni moteur de lecture modifié.

Le pilote AVD peut également exécuter jusqu’à 100 changements **voisins** entre CH01 et CH03, dans le groupe qui ne contient que ces deux chaînes. Il s'arrête lorsque la chaîne initiale ou la progression optique ne sont plus vérifiables. Pour chaque commande, bounded-zaps.json conserve les bornes d’injection et de capture sur l’horloge monotone de l’hôte. Rapporter des intervalles, séparer cette série de la campagne mixte à quatre blocs et conserver les cas non scorables. Seule une borne haute strictement sous trois secondes permet de certifier le seuil.

## Recalcul des campagnes Android

Dans l’archive de preuves, exécuter `python3 recompute.py` pour les quatre zaps et les âges d’image du pilote, puis `python3 rollup.py evidence` pour les coupures, l’endurance, les démarrages et les zaps mixtes disponibles. Vérifier `sha256sum -c SHA256SUMS.txt` à la racine de l’archive. Chaque artefact GitHub téléchargé a sa propre empreinte d’archive.

Les échantillons de reprise sont appariés au blocage confirmé et au rétablissement du serveur. L’image doit avancer avant la coupure et trois échantillons ultérieurs doivent montrer la bonne chaîne en progression. La première observation après rétablissement fournit une borne supérieure sur son heure d’observation. Avec des captures espacées il est impossible d’exclure des gels intermédiaires. L’âge au direct au retour se calcule avec le numéro d’image sur la même horloge source. Pour l’endurance, seuls les intervalles lisibles séparés de 240 ms au maximum entrent dans la couverture. Exprimer le taux de gel par heure de couverture effective et indiquer les secondes non couvertes.

## Recalcul sur les artefacts vérifiés

À partir du dossier extrait, vérifier d’abord les sommes, puis rejouer les calculs.

```bash
sha256sum -c SHA256SUMS.txt
python3 rollup.py evidence > /tmp/zuno-observations.json
python3 adjacent_summary.py evidence 46536107519
python3 paired_summary.py evidence 46538284735
find evidence -path '*/mixed/trials.json' -exec python3 mixed_summary.py '{}' \;
find evidence -path '*/endurance/summary.json' -exec python3 endurance_details.py '{}' \;
```

Le registre `evidence/github-artifacts.json` associe chaque artefact à son run, sa révision et son empreinte. Pour les contrôles du banc dédupliqués, `evidence/calibration-by-artifact/index.json` associe les noms d’origine aux octets conservés, identifiés par SHA‑256. Les trois lecteurs ZUNO Mobile officiel, témoin LAB et candidat LAB ont des identités distinctes. Les sorties de signature, manifestes et vérifications des APK LAB sont conservés par run.
