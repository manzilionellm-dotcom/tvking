# Banc CI distinct : Test 7 exact / Test 9

## Portée

Le banc se trouve dans `android-app/ci/emotion_live_benchmark/`, avec sa
configuration `ci-config.json` et le workflow
`.github/workflows/benchmark-emotion-live.yml`. Aucun fichier de média,
URL d'entrée privée ou APK n'est enregistré dans Git. Le corpus est généré
sur chaque runner ; les deux APK sont téléchargés par leurs identités figées.

Le workflow se déclenche sur un push de la branche dédiée et de ces seuls
nouveaux chemins. Il ne redéclenche pas le build existant. Les identités
`actor` et `triggering_actor` doivent toutes deux être celle du propriétaire.
Le canal reprend le modèle du workflow de vérification d'APK existant :
permissions `contents:read` et `actions:read`, aucun déploiement, signature,
release, fusion, Play Console ou changement du panel. La garde des apps
clientes reste inchangée. Aucun test n'est déguisé en opération de build.

La configuration refuse de démarrer tant que l'artifact ID et le SHA-256
du Test 9 ne sont pas explicitement renseignés. Le run et le commit
candidats proposés sont ceux du build suivi par le parent. Test 7 est
immuable dans le vérificateur : run 48946893023, artifact 16604943800,
commit 441e53b37a3d7ba71e26f814af13c2bb584003e5, SHA-256 commençant par
6a2b7367 et finissant par 131208. Le hash complet est dans la configuration.

Les métadonnées REST doivent rattacher exactement chaque artifact au run
et au commit attendus. L'action GitHub épinglée télécharge par artifact ID,
puis les octets APK, signatures, manifestes, ABI x86_64 et CRC sont vérifiés.
Le `build.json` candidat doit correspondre. Le lecteur mpv indépendant est
l'APK x86_64 officiel du 17 septembre 2026, également épinglé par SHA-256.

## Conditions identiques, puis qualification

Chaque job possède un seul AVD KVM et sa propre source synthétique locale.
La matrice mobile/TV a `max-parallel: 2` : les deux machines peuvent avancer
en parallèle, sans partager ni fournisseur ni flux. Sur chaque runner,
les lecteurs et essais restent strictement en série ; les résultats mobile
et TV sont séparés.
Mobile : Android 11/API 30, paysage, commandes tactiles. TV : image Android
TV API 36, D-pad/OK/Retour. Chaque avant/après partage le même AVD, la même
mire, le même réseau loopback et la même configuration : deux vCPU, 3072 MiB,
SwiftShader, animations de fenêtre/transition à zéro et animation Flutter à
un. Aucun résultat n'est celui d'un téléphone ou d'une télévision physique.

Le proxy local est démarré avant l'AVD. Il ne peut transférer du TCP que
vers les deux ports des fixtures sur loopback. Avant d'ouvrir une app,
un test depuis Android doit obtenir la réponse de la fixture et prouver le
refus local d'une connexion vers une adresse de documentation. Un simple
réglage DNS n'est pas accepté comme preuve. UDP n'est pas couvert par le
proxy : aucune isolation totale du réseau n'est revendiquée.

La fixture annonce `max_connections=1`. Ses 603 entrées et 13 groupes sont
synthétiques ; 600 entrées servent au défilement, pas à prétendre avoir testé
600 flux différents. Seules deux mires H264/AAC, 640×360 à 25 images/s,
existent. Aucun test HD/HEVC ni aucune validation de la playlist privée,
France 2, TF1 ou France 3 ne peut être déduit de ce corpus.

L'ordre Idle, B, A et les identifiants/URL stables sont identiques pour les
deux APK. Idle est volontairement indisponible. Il évite qu'un lancement
ouvre A avant la restauration de la sélection enregistrée. La garde du
benchmark exclut malgré tout chaque essai froid où une source vidéo s'est
ouverte avant le vrai début du chronomètre. Le dénominateur éligible reste
visible. Une fermeture FIN/RST constatée avant la requête suivante est
retirée du compteur avant de décider s'il existe un chevauchement ; un
retard du thread serveur ne doit pas devenir un faux bug applicatif.

Une qualification réelle est exécutée pour chaque APK : import avec total
603 affiché, sélection B, image animée de B dans l'aperçu, plein écran,
retour avec la même chaîne et le focus attendu. Le Test 7 peut échouer
sur son aperçu ou son plein écran : ces échecs ne suppriment pas ses essais
froids. Son import doit être vérifié et une vraie sélection observée, même
si celle-ci atteint le délai sans vidéo. Le soak plein écran qualifie sa
propre image initiale et reste non exécuté si celle-ci manque.
Le Test 9 doit réussir la séquence entière. Le contrôle indépendant demande
à mpv d'afficher la même mire B avec la même URL locale, sur le même AVD. Les
lecteurs précédents sont arrêtés et le serveur doit constater zéro flux
actif avant chaque changement de lecteur. Une qualification du candidat ou
de la sélection de référence Test 7 bloquée donne des preuves et arrête les
longues séries, sans fabriquer vingt résultats. Si seul mpv reste non qualifié,
les mesures avant/après Emotion peuvent continuer sur cette source déjà
observée animée dans Emotion. L'échec du lecteur indépendant reste explicite,
rend la conclusion avec ce lecteur incomplète et conserve une sortie CI non
nulle ; il ne devient jamais une validation du lecteur de référence.

La saisie de la source est une préparation par champ tactile et injection
ADB, déjà distincte du scénario TV mesuré. Sur Test 7 TV, le parcours D-pad
de fermeture du bandeau d'import peut rester piégé dans les groupes. Après
une tentative bornée, le banc peut fermer uniquement ce bandeau par un tap
de préparation ; il conserve alors le code d'échec et le contournement dans
les preuves. Ce résultat ne valide pas un import entièrement à la télécommande.
Le focus TV est réacquis avant les essais. Les sélections de chaîne, l'action
plein écran et le retour du scénario TV restent au D-pad/OK/Retour, sans tap.

## Mesures et régressions

Le démarrage est observé par le même programme externe pour les APK non
instrumentés. L'origine est la commande de sélection ; l'arrivée est la
première vraie image portant les quatre marqueurs de la bonne mire,
confirmée en mouvement dans deux zones éloignées du spinner. Les captures
d'écran et l'injection ADB ajoutent un coût mesuré : ce sont des bornes
supérieures observées, pas des timestamps natifs exacts. Aucun état READY,
logo, spinner ou simple changement de luminosité ne valide une image.

Les 20 essais froids et 20 zaps chauds visés utilisent des blocs alternés
AB puis BA de cinq répétitions. Une ancre A sans vidéo empêche un vrai zap
chaud : le premier échec de préparation est conservé, les répétitions
restantes sont marquées non exécutées dans un registre séparé. Elles ne
deviennent pas des zaps chronométrés ni des échecs de démarrage. Médiane,
p95 nearest-rank et n portent sur les démarrages réussis éligibles ;
timeouts, préparations ratées, froids préchauffés et erreurs de banc sont
comptés séparément. Les données brutes JSONL et CSV sont anonymes.

Une lecture plein écran de douze minutes par APK commence par dix minutes
sans coupure imposée. Ensuite, le serveur témoin est coupé vingt secondes,
puis rétabli pour observer la reprise dans le temps restant. Le rapport
sépare les 600 premières secondes de cette épreuve de reprise. Chaque
seconde environ, plus le coût de capture, une capture vérifie
la présence et le mouvement. Les interruptions très courtes peuvent être
manquées ; leur durée n'est pas un événement du moteur. Une reprise n'est
chiffrée que si l'interruption correspond à cette coupure, était absente
avant elle et restait ouverte à la restauration. Les pertes d'images du
décodeur ne sont pas extraites par ce banc des APK inchangés. Cette absence
de mesure ne signifie pas que tout appareil Android est incapable de les exposer.

Le contrôle UI mesure séparément les changements visibles de sélection,
le défilement de groupes/chaînes, le maintien du focus et les compteurs
`gfxinfo` disponibles. Ces compteurs ne deviennent jamais des pertes vidéo.
La durée formulaire + import inclut les saisies et sondages UI ; elle ne
devient pas artificiellement un temps de parsing. Le retour après zapping
plein écran B→A doit ramener A, réellement animée. Une seconde fixture
vérifie la sélection et les favoris distincts de deux entrées M3U ayant le
même nom et le même tvg-id. Elle n'est utilisée qu'après arrêt du premier
lecteur. Les scénarios TS/HLS à en-têtes retardés préparés localement restent
hors de ce wrapper minimal et doivent être déclarés non exécutés.

Une courte vidéo par plateforme est enregistrée après la qualification du
candidat, avant les longues séries. Elle utilise uniquement la mire diffusable :
sélection → aperçu → plein écran → retour. Elle ne contient pas le son et
ne prouve pas sa lecture. Le banc ne passe pas `-no-audio` à l'émulateur.
Après les séries, PulseAudio est calibré avec un signal connu et un contrôle
de fréquence. Sans couverture PCM antérieure à la commande, le premier son
reste non mesuré. Si la calibration passe, un essai par version vérifie le
silence de l'aperçu et le premier 440 Hz réellement reçu par le sink hôte
après l'action volontaire de plein écran. Ce n'est pas un haut-parleur
physique, ni un benchmark audio n=20 ; aucun gain audio n'est annoncé.

## Export et interprétation

Seuls les fichiers d'evidence produits par ces fixtures sont exportés.
Entrées source, plans avec chemins de travail, APK, XML UI, logcat et logs
bruts de l'émulateur restent hors du dossier d'artifact. Un contrôle de
contenu et un manifeste SHA-256 précèdent l'upload. Ce contrôle n'autorise
pas l'introduction d'une source privée : le runner n'a aucune option pour
en recevoir une. L'artifact est conservé sept jours ; dans un dépôt public
les preuves synthétiques sont publiques.

Test 9 hérite aussi des changements upstream entre les versions. Une
différence mesurée compare donc deux builds complets ; elle ne permet pas
d'attribuer chaque milliseconde au seul correctif d'aperçu. Une qualification
ou une série n'ayant pas eu lieu reste explicitement absente. Seules les
données effectivement produites par un run identifié peuvent servir de
résultat ; la validation syntaxique du banc ne prouve aucune lecture.

Après chaque sélection chronométrée, un contrôle hors de la fenêtre de
mesure vérifie réellement la sélection de B et le focus TV. Sans cette
preuve, une absence d'image est une observation non qualifiée, exclue des
timeouts vidéo et du dénominateur des départs éligibles. Chaque réimport de
bloc attend le total 603 réellement affiché avant les essais. Le soak porte
explicitement `recovery_mode=automatic_no_user_action`.

Les contrôles candidat démo, retour après zap et variantes/favoris doivent
tous porter `pass` pour que le job réussisse. Leur échec conserve les preuves
et entraîne une sortie non nulle ; les échecs attendus de Test 7 restent
mesurés séparément. Ce gate ne remplace pas l'examen des nombres d'essais,
timeouts, mesures UI, soak et limites audio. Le runner s'arrête au plus tard
après un budget interne de 145 minutes, pour laisser nettoyage et export
avant la limite de 180 minutes du job.
