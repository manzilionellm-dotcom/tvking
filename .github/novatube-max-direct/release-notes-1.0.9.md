## NOVATUBE MAX 1.0.9 — Android et Android TV

Version **1.0.9 (1795880004)**, compatible Android 7.0 et versions ultérieures.

[Télécharger l’APK](https://novatube.zuno8k.com/max.apk)

### Changements

- Plein écran dans le lecteur en direct, avec restauration des barres Android en revenant au guide ou à la liste.
- Sélection automatique de la qualité adaptée aux pistes disponibles, au débit estimé et au décodeur ; le choix manuel reste prioritaire.
- Conservation du parcours REC → Stop et de l’enregistrement automatique dans la galerie, avec le son du flux.

L’APK conserve le certificat de la 1.0.8 pour permettre une installation en mise à jour. La 1.0.8 reste disponible dans les fichiers de cette release.

La comparaison visuelle avec 4K Player ne permet pas, à ce stade, d’affirmer que les deux lecteurs ont un rendu identique.

### Vérification technique

- Source : [a3131cc](https://github.com/manzilionellm-dotcom/tvking/commit/a3131cc368bbe3df7a6127486e624fc82d7e7da7).
- [Build et contrôles galerie](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48593920913). Les contrôles galerie utilisent une variante de test du même code ; le contrôle de mise à jour utilise l’APK signé final.
- [Mise à jour de la 1.0.8 vers la 1.0.9](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48614804077) : installation conservée, code appareil conservé, lancement sans crash. Ce contrôle ne teste ni un flux IPTV ni l’import M3U.
- [Mesure du rendu sur émulateur](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48615562544) : plein écran 1920 × 1080, sélection de segments 2160p sur la mire adaptative. Variante de test avec backend local ; aucune équivalence visuelle avec 4K Player revendiquée.
- [Import M3U et lecture sur l’APK signé final](https://github.com/manzilionellm-dotcom/tvking/actions/runs/48617727820) : fichier installé contrôlé par son empreinte, mire 1080p lue en plein écran sur Android 11 émulé, backend de production inchangé.
- SHA-256 de l’APK : `846698f00ca56dc4238403e52abdf32847aa22a0ca29ff13eb3a8d008a74cf8a`.
