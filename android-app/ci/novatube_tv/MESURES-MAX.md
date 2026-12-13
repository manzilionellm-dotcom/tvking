# NovaTube MAX TV · protocole optique

Le package est `com.sevenmotion.novatube.tv`. Les preuves de l’émulateur et les acquisitions physiques doivent rester séparées. Les mires A et B de `regional_live_source.py` portent un compteur sur 20 bits avec parité. Elles ont le même profil HLS 1080p25 AVC et une tonalité distincte chacune.

## Lecture des résultats de CI

Extraire `lab.json` de chaque bilan. Utiliser Python 3.10 ou plus récent depuis ce répertoire.

```sh
python3 test_score_novatube_tv.py
python3 score_novatube_tv.py emulator lab.json
```

Le contrôle recalcule chaque intervalle depuis les observations horodatées, puis le compare au résultat enregistré. Les temps de capture ADB sont des bornes hautes. Dans `panel`, `ack_s` est le premier constat de l’accusé de réception après le PUT de la liste. `grid_s` est le premier constat des libellés, via reconnaissance optique ou accessibilité. Le banc ne crédite `usable_s` que si OK ouvre la mire en mouvement. Un appui sur Direct depuis l’accueil est consigné dans `home_action`. Le média peut avoir été demandé pour l’aperçu avant OK. Le temps `process_to_motion_s` part du lancement du processus et inclut la navigation du banc.

## Sur une Android TV physique de test

1. Conserver le même appareil, la même télécommande, le même réseau et les mêmes flux. Documenter modèle, firmware, écran, audio, version, SHA-256 et certificat de chaque variante. Séparer les sessions et conserver tous les essais. Les variantes isolées de la CI appellent le serveur local sur le port 8788 et les mires sur le port 18471 via ADB reverse. N’utiliser que des appareils et des comptes dédiés. Ne pas effacer de données client.
2. Enregistrer ensemble le geste de la télécommande, l’horloge du panel de test et la dalle. Conserver le son. Une capture auxiliaire 16:9 des mires, synchronisée et cadrée exactement, sert au décodage. Vérifier la parité, la cadence et l’alignement des horloges. Conserver la vidéo d’ensemble comme preuve indépendante.
3. Vérifier le service des deux mires avant chaque série. Isoler les indisponibilités de source avec le journal HTTP. Tester l’activation puis l’affectation de la liste sur un panel à base de données vierge. Distinguer validation, accusé de réception, apparition de la grille, déplacement du focus et ouverture réussie. Refaire l’essai sur cache autorisé, puis vérifier un refus explicite d’accès.
4. Faire au moins 20 arrêts complets du processus suivis d’une ouverture à froid, puis 20 changements de chaîne par variante. Vérifier que le processus a disparu avant chaque relance. Noter si une prévisualisation a déjà obtenu des segments. Commencer les mesures sur le geste OK ou le changement de chaîne, en conservant séparément le temps de démarrage de l’app. Vérifier également une rafale, une veille et une coupure réseau, avec preuve de livraison de nouveaux segments après le retour du réseau.
5. Lire chaque variante sans interruption pendant 30 minutes. Vérifier les trous de capture, les images fixes ou noires, les inversions A/B, la perte audio et le recouvrement des deux tonalités. Une observation toutes les trois secondes ne certifie pas les intervalles ni le son.

## Fichier des gestes physiques

Créer un CSV par version et par prise avec ces colonnes, sur la même échelle de temps en secondes que les images. Pour chaque série de vingt essais, conserver une prise continue ou rassembler les observations individuelles avant de calculer les statistiques.

```csv
id,kind,start_s,end_s,channel,validated_s,ack_s,grid_s,without_refresh
```

- `kind` vaut `cold`, `zap`, `wake`, `reconnect` ou `panel`. Un événement par geste, sans chevauchement.
- `start_s` est le geste physique, ou le retour du réseau pour `reconnect`. Pour `panel`, il désigne OK après navigation vérifiée. `end_s` est l’échéance fixée avant l’essai. `channel` vaut A ou B. Prévoir une demi-seconde de vidéo avant chaque geste.
- Pour `panel`, renseigner l’instant de validation du serveur, l’accusé si reçu, la première liste visible et `without_refresh=1` uniquement après vérification de la navigation sans relance ni rafraîchissement. Si la grille reste absente, laisser `grid_s` vide et donner à `start_s` la valeur de `validated_s`. Le geste OK manquant sera classé en échec.

```sh
python3 read_display_capture.py dalle.mkv trames.csv
python3 score_novatube_tv.py tv gestes.csv trames.csv > resultat.json
```

`first_s` est la première apparition de la bonne mire validée par une seconde lecture de compteur en progression. `confirmed_s` date cette confirmation. La médiane porte sur les réussites. Le p95 utilise le rang supérieur de 95 % de toutes les tentatives, les échecs étant placés en queue. Il reste indéterminé lorsque ce rang tombe sur un échec. Contrôler les fenêtres rejetées dans `issue`. Le script ne certifie ni la nature du matériel ni la qualité sonore.
