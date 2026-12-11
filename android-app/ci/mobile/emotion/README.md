# Emotion TV — revue visuelle de 7 MOTION

Ce dossier ne construit, ne signe et ne publie rien automatiquement. Il prépare un
candidat de revue sur le lecteur Play existant `com.manzilionellm.tvking`, sans
réécrire le lecteur, les favoris, la base locale, les playlists, le Cast,
les profils, le contrôle parental ni les opérations Atlas.

## Repartir du lecteur Play

Utiliser la recette `ci/mobile/prepare-production-video.sh` (base
`37fdf3305c5de9d35e20fd6567df38008fc7a7ee`, recette Play vérifiée dans le dépôt
`8ea5a55075d8b5ad334643b780067c486a917f61`). Appliquer normalement
`prepare_novatube_video.py` et `free/prepare-sources.sh`. Le patch Emotion est
postérieur à ces étapes et s'interrompt si les fichiers attendus ne correspondent
pas. Il ne faut pas l'appliquer à main, ZUNO, NOVATUBE, une édition TV distincte
ou à un projet mobile sorti d'une autre recette.

```sh
bash "$RECIPE/emotion/prepare-emotion-review.sh" "$PHONE"
cd "$PHONE"
flutter pub get --enforce-lockfile
flutter gen-l10n
flutter test --no-pub --dart-define=PLAY_BUILD=true --dart-define=EMOTION_BRAND=true test/emotion/branding_test.dart
```

Le rendu Emotion est volontairement conditionné aux **deux** paramètres
`PLAY_BUILD=true` et `EMOTION_BRAND=true`. La recette Play actuelle et le package
public ne changent pas par ce brouillon. Une fois le dossier Android préparé
par la recette standard (`prepare_play.py` inclus), l'outil
`prepare-native-review.py "$PHONE"`, puis
`dart run flutter_launcher_icons -f emotion_launcher_review.yaml`, permettent de
préparer le nom et les icônes Android **sans** changer l’identifiant Play,
les permissions ni les clés. Ne pas publier ni remettre un binaire au client
avant la revue du package, de la signature, de la compatibilité upgrade et des
fonctionnements sur téléphone et télécommande. Le package existant signé par
Play ne doit pas être remplacé par un APK de test signé autrement.

## Ce qui change

- Logo Emotion TV et palette Ambre dans l’édition de revue.
- Animation d’ouverture intégrée (1,55 s au maximum), passable, sans réseau,
  non rejouée en changeant de page et omise en mode mouvement réduit.
- Accueil cinéma avec fonds d’illustration d’origine et commandes fixes.
  Les cinq raccourcis appellent les écrans existants : Direct, Films,
  Séries, Sport et Mes listes. En l’absence de liste, l’ajout de sources
  de la version Play reste disponible tel quel.
- Réglage utilisateur pour suspendre le défilement. Le carrousel Atlas est lu
  en lecture seule sur le backend déjà utilisé par cette édition ; sans réponse
  exploitable, seuls les visuels de secours intégrés sont affichés. Aucun
  contenu n'est fourni et l'import TMDB n'est pas activé.
- Le navigateur des chaînes reste celui de l’édition Play : cette première
  adaptation ne remplace pas son parcours par le Direct TV à trois colonnes.
  Les autres éditions et l’interface d’administration continuent de suivre
  leurs propres branches, notamment la PR Atlas #302.
