# Emotion TV essai 3 — journal de validation

## État avant compilation

Sources reprises de la PR #305 au commit `41d7a6188ba562dc277d750bbb1a23abb8b0a6f4`.
Le témoin Android livré est l'essai 2 code 5, run `48766509138`, SHA-256 APK :
`88230d1368cafc9f0321b3e4e086456b4d5c6fb5cf5e67ad48caf3d1b492372a`.
Aucun accès ADB au téléphone du propriétaire ; l'identité réellement installée sur ce
matériel reste non vérifiée. Le téléchargement de ce témoin sur Vercel avait été
vérifié par taille et empreinte ; ce n'est pas le nouveau livrable.

Le candidat essai 3 utilise le package distinct
`com.manzilionellm.tvking.emotionreview3`. Ne pas annoncer sa validation ou une URL
nouvelle avant compilation, essais Android et vérification du fichier téléchargé.

## Vérifications locales déjà exécutées

- Assemblage propre de la recette sur la base épinglée ; toutes les nouvelles
  étapes s'appliquent et correspondent octet pour octet aux sources corrigées.
- 12 tests ciblés de composants Flutter : formats 320/390/1280, actions de l'accueil,
  identités TMDB exactes, indisponibilité, transfert borné, import non modal et réessai,
  compteur EPG. Cette sonde utilise les composants sources réels, mais ne remplace
  pas le build complet ni les parcours Android.
- Atlas : 13 tests Node du service/routes, 3 tests React du panneau et build
  TypeScript/Vite. TMDB simulé ; aucun jeton réel et aucun appel distant validé.
- Serveur de mires lent : blocage limité au M3U smoke, autre fichier servi en
  parallèle, libération sans modification des octets. Syntaxe des harnais valide.

## Mesure ciblée EPG — pas un import complet

Même processus Dart 3.13.5 sous Linux, un échauffement de 1 000 correspondances,
puis trois répétitions par taille, résultat vérifié. Médianes en millisecondes :

| Correspondances | Avant | Après |
|---:|---:|---:|
| 5 000 | 55,765 | 2,983 |
| 20 000 | 1 091,005 | 8,768 |
| 50 000 | 7 333,050 | 38,023 |

Le gain vient de l'élimination du recomptage de toutes les correspondances à chaque
insertion. Aucun chiffre de cette table ne doit être présenté comme un temps de
lancement ou d'import mesuré sur téléphone.

## Contrôles Android prévus, encore non validés à cette étape

Démarrage à froid sans/avec liste, hors ligne, reprise, verrou et Réessayer ;
menu accessible pendant import lent ; chaînes TV 22/27/51 ; télécommande ; aperçu,
plein écran et retour à la même ligne ; Films, Séries, Sports et Mes listes ;
captures réelles aux largeurs 320/390 dp et en 16:9 ; avant/après sur le même AVD.

## Limite TMDB

Service mutualisé avec Atlas #302. La clé reste côté serveur. Configuration
commerciale non confirmée et endpoint Preview actif non confirmé : le candidat
est compilé sans endpoint TMDB par défaut et conserve ses fonds locaux.
Un succès sur les fixtures ne prouve pas une connexion réelle à TMDB. Aucun
réglage, déploiement ou visuel de production n'a été changé.

Les AVD de comparaison utilisent un DNS local sans résolution publique. Le réseau
« en ligne » du test est celui des mires HTTP du runner via adb reverse (127.0.0.1) ; le panel de
production est inaccessible. Cela ne valide pas une connexion réelle au panel.

### Première exécution complète des tests

Run `48782340373` : 55 tests réussis, sept échecs dans les nouveaux tests Chaînes.
Deux nettoyages Semantics tardifs et quatre initialisations SQLite absentes des
fixtures ont été corrigés dans le harnais de composants. Le test de flèches a
également révélé un focus différé : une ligne déjà montée reçoit maintenant
immédiatement le focus ; un scroll hors champ force une nouvelle image.
Le test conserve son exigence ligne 1 → 2 → 3 et aperçu de la troisième chaîne.
Ces corrections nécessitent une nouvelle exécution avant validation.

### Deuxième exécution complète et préparation de l’aperçu en erreur

Run `48783484290` : 61 tests réussis, un échec. Les flèches 1 → 2 → 3 et
l’aperçu différé passent. L’assertion restante cherchait un aperçu désactivé
alors que l’écran inactif le retire complètement ; elle exige désormais cette
absence et aucune nouvelle résolution. Ce résultat porte sur des tests Flutter,
pas sur le nouvel APK Android.

Le panneau vidéo TV garde maintenant ses actions fixes en bas, avec le bouton
plein écran dans l’en-tête. Le nouveau parcours Emotion expose Réessayer et
Choisir une autre chaîne après erreur ou après 12 secondes sans première image.
Le chargement s’adapte aux petites vignettes ; les boutons restent à leur taille
normale. Onze tests supplémentaires couvrent erreurs, délai, annulation, reprise
explicite et contraintes de taille ; exécution complète encore nécessaire.

Run `48787913327` : 72 tests réussis, un échec. Les onze tests du nouvel aperçu
en erreur passent. Le seul échec vient d’une fixture ajoutée qui supposait que
le nom d’une chaîne détermine son classement adulte. Cette hypothèse contredisait
le contrat historique, qui s’appuie sur les catégories explicites du fournisseur
et évite les faux positifs (« Adult Swim », « xXx », etc.). La fixture incorrecte
est retirée et le cache par catégorie de `7e85eb4` est conservé. Aucun changement
du classificateur historique, du PIN, du mode Enfants ni des groupes masqués. Les
assertions de protection existantes restent intactes.
