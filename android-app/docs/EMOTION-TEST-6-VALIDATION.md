# Emotion TV essai 6 — journal de validation

Essai 6 = essai 5 (voir `EMOTION-TEST-5-VALIDATION.md`) + `home-tiles.patch`, après la capture du
propriétaire sur son vrai téléphone (25 000 chaînes importées en 12 s, bandeau « 0.0 Mo ») comparée
aux captures de référence.

## APK livré

| | |
|---|---|
| Fichier | `Emotion-TV-Test-6.apk` — « Emotion TV (test 6) » |
| Package | `com.manzilionellm.tvking.emotionreview3` (même scope Atlas) |
| Version | `0.4.0-emotion-test.6`, code 10 |
| Commit | `4c66a9ef61627393046794e8211d26b00de384e5` |
| Build | run GitHub `48925574704`, artefact `16595029588` (archive SHA-256 `c60ac946…65e5`) |
| Taille | 199 335 830 octets, ARMv7 / ARM64 / x86_64 |
| SHA-256 | `32fca72c2fa775a476b247feca40e28caab0f0c79cbcd28f2cb9f3e3002332eb` |
| Signature | clé de débogage du runner (certificat `ec820629…0855`) |
| Tests Flutter | 94 réussis (90 + 4 nouveaux) |

Désinstaller l'essai 5 (ou un essai précédent) avant : même package, signature de test différente.
Livraison privée : déploiement Vercel `dpl_c8uwTMCW5i4qLxs9nam1wt22MXRv` (Preview protégé) ; le
build Vercel a vérifié l'archive, l'APK, l'intégrité ZIP, les trois ABI et `build.json` ;
`release.json` relu ; variable de source temporaire vidée après la livraison.

## Ce qui change (`home-tiles.patch`)

- Accueil disposé comme la capture 3 : cinq grandes tuiles carrées en une rangée (téléphone en
  paysage, TV), Réglages et Actualiser empilés à droite, titre aligné à droite ; en portrait, grille
  de trois colonnes dont Actualiser est la sixième tuile (Réglages reste en haut à droite).
- Actualiser re-télécharge les listes actives par la session d'import partagée (même bandeau, même
  « Réessayer ») ; chaque liste est remplacée en une transaction, l'ancienne reste jouable jusque-là.
  Sans liste active, le bouton ouvre l'ajout d'une liste.
- Bandeau d'import : la taille téléchargée n'est plus remise à zéro par les étapes d'analyse et
  d'enregistrement (cause du « 0.0 Mo ») ; nombres à la française, Ko sous 1 Mo, aucune taille quand
  l'import ne l'a pas mesurée.
- Bouton de rattrapage renommé « Rattraper » (affiché seulement si la chaîne déclare un catch-up).

## Émulateurs (run `48925574704`)

- Téléphone : **29/29**, dont le nouveau cas `04g-home-refresh` (2e réponse HTTP 200 de la source
  locale, bandeau « Liste prête », 2 chaînes directes après relance) et la rotation réelle.
- TV : **23/23** + 3 non exécutables (image TV sans root). `04g-home-refresh` passé au D-pad + OK.

| Mesures | Téléphone | TV |
|---|---|---|
| Démarrage à froid, médiane de 3 (référence 37fdf33) | 4,01 s (10,42 s) | 4,32 s (21,36 s) |
| Import 4 entrées (référence) | 2,00 s (4,68 s) | 3,52 s (5,75 s) |
| Import 5 000 entrées (la référence échoue) | 4,93 s | 10,32 s |
| Import 25 000 entrées | 20,61 s | 35,99 s |

Mesure sur matériel réel fournie par le propriétaire : 25 000 chaînes importées en 12 s sur son
téléphone (essai 5, même code d'import).

## Reste à faire

- Fond illustré et affiches de l'Accueil : TMDB via le service Atlas (PR #302), non déployé.
- TV : en revenant sur l'Accueil depuis l'onglet de Chaînes, aucune tuile ne prend le focus avant la
  première flèche (comportement déjà présent à l'essai 5). À corriger au prochain build : focus sur la
  première tuile à l'affichage de l'Accueil, sur TV seulement.
