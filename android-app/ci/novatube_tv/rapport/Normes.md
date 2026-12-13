# Références techniques et critères d’acceptation

**NOVATUBE MAX TV · com.sevenmotion.novatube.tv · 13 décembre 2026**

Les sources ci-dessous décrivent des règles ou des capacités documentées. Le résultat de chaque essai sur NovaTube demande une preuve distincte. Un émetteur Android peut piloter un lecteur distant qui dispose d’autres décodeurs, droits réseau et fonctions que le téléphone. La consultation des sources ne démontre ni l’installation d’un SDK dans le binaire, ni la conformité du produit.

## 1. Écrans, focus et lisibilité

| Réf. | Source officielle et consultation | Portée et application |
| --- | --- | --- |
| T1 | [Android TV Design](https://developer.android.com/design/ui/tv) · 13/12/2026 | Guide. Définir des composants TV identifiables, avec des états communs aux listes, grilles et fiches. |
| T2 | [Android TV Layouts](https://developer.android.com/design/ui/tv/guides/styles/layouts) · 13/12/2026 | Recommandation. Composer sur une base 16:9 de 960 × 540 mdpi. Maintenir commandes et informations importantes à environ 5 % des bords. Laisser fonds et vidéo couvrir leur surface. |
| T3 | [Build TV layouts](https://developer.android.com/training/tv/playback/compose/layouts) · 13/12/2026 | Le guide d’implémentation confirme 48 dp à gauche et à droite, 27 dp en haut et en bas sur la référence mdpi. La page T2 contient aussi des arrondis et un exemple divergent. Retenir le calcul de 5 % et vérifier les bords réels. |
| T4 | [TV Typography](https://developer.android.com/design/ui/tv/guides/styles/typography) · 13/12/2026 | Recommandation. Réserver les grandes tailles aux titres courts. Choisir des caractères distincts pour les noms et synopsis. Roboto est le choix par défaut. Aucune taille Flutter universelle ne découle de ce guide. |
| T5 | [Design for TV](https://developer.android.com/design/ui/tv/guides/foundations/design-for-tv) · 13/12/2026 | Recommandation. Vérifier la lisibilité vers 3 m et la réponse perceptible dès la pression de la télécommande. Le contrôle complémentaire à 2 et 4 m relève de cette mission. |
| T6 | [Focus system](https://developer.android.com/design/ui/tv/guides/styles/focus-system) · 13/12/2026 | Guide. Un seul élément reçoit le focus. Distinguer visuellement focus, pression et élément en cours de lecture. Un contour qui ne modifie pas la mise en page convient aux lignes denses. |
| T7 | [TV app quality](https://developer.android.com/docs/quality-guidelines/tv-app-quality) · 13/12/2026 | Critères TV. Contrôler TV-OV pour la découpe des bords, TV-DP pour les cinq directions, TV-MT pour le tactile facultatif et TV-PC pour les commandes du lecteur. Tester Retour jusqu’à l’accueil TV. |
| T8 | [Android Accessibility](https://developer.android.com/guide/topics/ui/accessibility/apps) · 13/12/2026 | Recommandations tactiles. Cible interactive d’au moins 48 × 48 dp. Contraste du texte courant d’au moins 4,5:1, ou 3:1 à partir de 18 sp en normal ou 14 sp en gras. Pour un texte superposé, mesurer le fond composite au point le moins favorable. |
| T9 | [Android 14 et taille du texte](https://developer.android.com/about/versions/14/features) · 13/12/2026 | Android 14 permet un agrandissement non linéaire jusqu’à 200 %. Tester la valeur maximale du système. Éviter les hauteurs de texte ou marges calculées par multiplication globale. |
| T10 | [Densités Android](https://developer.android.com/training/multiscreen/screendensities) · 13/12/2026 | Conversion Android. Les pixels physiques dépendent de la densité logique configurée. Relever séparément la résolution de la dalle et la taille de rendu de l’application. |

### Calculs de contrôle, sans mesure d’appareil

Pour une surface de rendu complète, une marge de 5 % par bord donne les valeurs suivantes. Les pixels calculés ci-dessous ne décrivent pas la densité effective d’une TV.

| Surface de rendu en pixels | Marge de chaque côté | Marge en haut et en bas | Rectangle central utile |
| --- | ---: | ---: | ---: |
| 960 × 540 | 48 | 27 | 864 × 486 |
| 1 280 × 720 | 64 | 36 | 1 152 × 648 |
| 1 920 × 1 080 | 96 | 54 | 1 728 × 972 |
| 3 840 × 2 160 | 192 | 108 | 3 456 × 1 944 |

La vidéo peut occuper tout l’écran en respectant son ratio. Sur chaque bord, partir de la plus grande des deux protections utiles, celle du système et celle du surbalayage. En déduire ce que le parent a déjà consommé. Réserver le surbalayage à la TV. Sur mobile, tenir compte des encoches, des gestes et du clavier. Dans tous les cas, relever la taille du widget interactif indépendamment de celle de son icône.

Sur la base de 864 unités utiles et **avant** les séparateurs, les hypothèses du produit donnent les largeurs théoriques suivantes. Pour deux séparateurs de largeur g, multiplier chaque proportion par 864 − 2g. Mesurer ensuite les largeurs rendues et le rectangle vidéo réellement disponible.

| Option interne | Groupes | Chaînes | Aperçu et informations | Hauteur de l’image 16:9 si toute la largeur est utilisée |
| --- | ---: | ---: | ---: | ---: |
| 20 / 28 / 52 | 172,80 | 241,92 | 449,28 | 252,72 |
| 22 / 28 / 50 | 190,08 | 241,92 | 432,00 | 243,00 |
| 24 / 30 / 46 | 207,36 | 259,20 | 397,44 | 223,56 |

**Choix produit à départager.** Comparer le nombre de noms coupés, de lignes visibles, les pertes de focus et la hauteur disponible pour le programme suivant. Pour les affiches, comparer quatre, cinq et six colonnes avec le même jeu de titres. La largeur théorique d’une affiche vaut (largeur utile − total des intervalles) / nombre de colonnes. Aucun de ces ratios, aucune couleur cyan et aucune durée de transition ne sont imposés par Google.

## 2. Flutter et lecture locale

| Réf. | Source officielle et consultation | Portée et application |
| --- | --- | --- |
| F1 | [Flutter Adaptive Design](https://docs.flutter.dev/ui/adaptive-responsive) · 13/12/2026 | Guide. Distinguer l’espace disponible du mode de commande. Un téléphone en paysage peut être large tout en restant tactile. |
| F2 | [General approach](https://docs.flutter.dev/ui/adaptive-responsive/general) · 13/12/2026 | API. MediaQuery.sizeOf mesure la fenêtre. LayoutBuilder renseigne les contraintes locales après les éléments parents. Réévaluer les panneaux au redimensionnement. |
| F3 | [SafeArea et MediaQuery](https://docs.flutter.dev/ui/adaptive-responsive/safearea-mediaquery) · 13/12/2026 | API. SafeArea ajuste le MediaQuery des descendants. Conserver l’image de fond hors de la zone protégée et éviter d’ajouter manuellement deux fois les mêmes insets. |
| F4 | [FlutterView.devicePixelRatio](https://api.flutter.dev/flutter/dart-ui/FlutterView/devicePixelRatio.html) · 13/12/2026 | API. La taille logique est la taille de rendu en pixels divisée par le rapport de pixels, parfois fractionnaire. Ce rapport seul ne fournit pas la taille physique en centimètres. |
| F5 | [TextScaler](https://docs.flutter.dev/release/breaking-changes/deprecate-textscalefactor) · 13/12/2026 | API. Employer le TextScaler du contexte et mesurer chaque taille via scale(fontSize). Une simulation linéaire à 2× complète le test système Android 14 qui applique une courbe différente. |
| F6 | [Flutter Performance](https://docs.flutter.dev/perf) · 13/12/2026 | Guide. Profiler interface, temps de rendu et mémoire séparément du décodage vidéo. |
| F7 | [Performance best practices](https://docs.flutter.dev/perf/best-practices) · 13/12/2026 | Recommandations. Construire les longues listes à la demande. Limiter les calques hors écran, découpages et opacités coûteuses. |
| F8 | [UI performance](https://docs.flutter.dev/perf/ui-performance) · 13/12/2026 | Recommandation. Sur matériel, mesurer en mode profile, puis confirmer le parcours sur le binaire signé. À 60 Hz, une période vaut 16,67 ms. Relever les temps UI et raster et les images en retard. |
| F9 | [Flutter platform channels](https://docs.flutter.dev/platform-integration/platform-channels) · 13/12/2026 | API. Les canaux Dart vers Kotlin ou Java permettent d’utiliser le SDK natif. Vérifier que les événements retardés restent associés à la bonne session et au bon média. |

| Réf. | Source officielle et consultation | Portée et application |
| --- | --- | --- |
| M1 | [Android Media3](https://developer.android.com/media/media3) · 13/12/2026 | Cadre de lecture local. Auditer le lecteur effectivement inclus, les modules et la session multimédia. Les capacités du téléviseur distant se vérifient séparément. |
| M2 | [Formats d’ExoPlayer](https://developer.android.com/media/media3/exoplayer/supported-formats) · 13/12/2026 | Capacités conditionnelles. HLS avec TS est documenté. DASH avec TS ne l’est pas comme combinaison prise en charge. MKV, MP4, WebM, TS, RTSP, SubRip et WebVTT dépendent des chemins de lecture et des décodeurs présents. |
| M3 | [Événements du lecteur](https://developer.android.com/media/media3/exoplayer/listening-to-player-events) · 13/12/2026 | API. STATE_READY indique que le lecteur est prêt. isPlaying signale une progression de la lecture. Aucun de ces événements ne prouve à lui seul un mouvement visible. |
| M4 | [Player.Listener](https://developer.android.com/reference/androidx/media3/common/Player.Listener) · 13/12/2026 | API. onRenderedFirstFrame peut se reproduire après changement de surface, de flux ou réinitialisation. Associer l’événement à la requête concernée et confirmer visuellement la progression. |
| M5 | [ExoPlayer Analytics](https://developer.android.com/media/media3/exoplayer/analytics) · 13/12/2026 | API. Compter les images perdues, les attentes après démarrage et les erreurs par lecture. Distinguer le remplissage initial, les pauses de recherche et les vraies coupures. |

**Contrôle interne.** Utiliser une vidéo autorisée contenant un compteur animé différent par chaîne et une impulsion audio synchronisée à une marque visuelle. Filmer l’action et l’image dans la même prise. Valider le premier changement du compteur du bon flux, confirmé par les images suivantes. Conserver séparément le temps du premier événement de rendu. À 60 images/s, la résolution temporelle nominale d’une caméra est de 16,67 ms par image. Signaler sa cadence effective.

## 3. Google Cast et règles d’intégration

| Réf. | Source officielle et consultation | Portée et application |
| --- | --- | --- |
| C1 | [Google Cast Design Checklist](https://developers.google.com/cast/docs/design_checklist/) · 13/12/2026 | Checklist. Distinguer les états du bouton, du dialogue, de l’émetteur et du récepteur. Annoter chaque règle requise, chaque conseil et chaque écart. |
| C2 | [Cast Button](https://developers.google.com/cast/docs/design_checklist/cast-button) · 13/12/2026 | Le bouton peut regrouper plusieurs technologies. Garder les récepteurs Web dans le dialogue Cast et le bouton dans un emplacement cohérent sur les écrans où le contenu peut être lu. Distinguer déconnecté, connexion en cours et connecté. |
| C3 | [Cast Dialog](https://developers.google.com/cast/docs/design_checklist/cast-dialog) · 13/12/2026 | Checklist. Présenter les appareils disponibles, puis le nom du récepteur et la commande d’arrêt pendant la session. Si aucun appareil n’apparaît, guider l’utilisateur sans fabriquer d’entrée. |
| C4 | [Google Cast Sender](https://developers.google.com/cast/docs/design_checklist/sender) · 13/12/2026 | Exigences de l’émetteur. Synchroniser les changements distants, prévoir contrôleur complet, mini-contrôleur persistant sur les autres écrans, volume physique et logiciel, notification et commandes sur écran verrouillé. La fermeture du contrôleur complet doit préserver la session. |
| C5 | [Intégration Android](https://developers.google.com/cast/docs/android_sender/integrate) · 13/12/2026 | Le guide affiche minimum API 24 et cible 35. Vérifier les dépendances résolues, le manifeste fusionné, OptionsProvider, CastContext et l’identifiant du récepteur. La cible de l’exemple ne justifie aucune baisse du targetSdk du projet. |
| C6 | [Fonctions Android avancées](https://developers.google.com/cast/docs/android_sender/advanced) · 13/12/2026 | API. En cas de dialogue personnalisé, maintenir la route MediaRouter cohérente avec SessionManager. Ne pas lancer deux sessions pour la même sélection. |
| C7 | [Notes de version du SDK](https://developers.google.com/cast/docs/release-notes) · 13/12/2026 | Point de comparaison documentaire. La page répertorie Android Sender 23.0.0 le 19 octobre 2026. Vérifier la version résolue du projet indépendamment de cette référence. |
| C8 | [Conditions du SDK](https://developers.google.com/cast/docs/terms) · 13/12/2026 | Conditions de licence. Licence limitée sans redevance. Utiliser le SDK et les commandes officielles, garder le bouton au premier niveau, ne lancer un média que sur demande, exclure toute donnée personnelle des journaux du récepteur. La restauration d’une session existante doit rester distincte d’un nouveau lancement. |
| C9 | [Web Receiver](https://developers.google.com/cast/docs/web_receiver) · 13/12/2026 | Default Media Web Receiver fournit un lecteur hébergé sans personnalisation. Pour une logique privée, une interface dédiée ou des DRM, étudier un Custom Web Receiver hébergé et autorisé. |
| C10 | [Enregistrement Cast](https://developers.google.com/cast/docs/registration) · 13/12/2026 | Le guide distingue l’ID par défaut sans inscription spécifique du récepteur et les modes Styled et Custom à enregistrer. Il mentionne 5 USD pour le compte développeur. Contrôler les conditions du compte avant diffusion. L’URL publiée du Custom Web Receiver requiert HTTPS. |
| C11 | [Android TV Receiver](https://developers.google.com/cast/docs/android_tv_receiver) · 13/12/2026 | Intégration distincte. Cast Connect permet à une application Android TV de recevoir des commandes et publier son état via l’infrastructure Cast. Installer l’application émettrice sur une TV ne confère pas ce rôle. |
| C12 | [Réseau local Android](https://developer.android.com/privacy-and-security/local-network-permission) · 13/12/2026 | Sur Android 17, une application ciblant l’API 37 ou plus doit obtenir ACCESS_LOCAL_NETWORK pour les échanges locaux directs concernés. Pour une cible ≤ 36, le guide demande de ne pas ajouter cette permission. Vérifier séparément les sélecteurs système et les sockets utilisés par DLNA. |
| C13 | [Droits de propriété intellectuelle sur Google Play](https://support.google.com/googleplay/android-developer/answer/9888072) · 13/12/2026 | Politique. Vérifier les droits de diffusion et d’enregistrement des contenus, images et marques. Une capacité technique ne prouve pas l’autorisation. Aucune décision de publication ne découle de cette annexe. |

## 4. Médias, réseau et limites par récepteur

| Réf. | Source officielle et consultation | Portée et application |
| --- | --- | --- |
| V1 | [Google Cast Supported Media](https://developers.google.com/cast/docs/media) · 13/12/2026 | Capacités déclarées par modèle, tableaux ci-dessous. La page indique une mise à jour le 18 septembre 2024. Les modèles, variantes et micrologiciels non nommés restent à contrôler. |
| V2 | [Streaming protocols](https://developers.google.com/cast/docs/media/streaming_protocols) · 13/12/2026 | Pour HLS et DASH, vérifier le manifeste maître, les variantes, les segments et les pistes. Une liste de chaînes M3U ne doit pas être transmise au lecteur comme un flux unique. |
| V3 | [Media Tracks Android](https://developers.google.com/cast/docs/android_sender/media_tracks) · 13/12/2026 | Par cette API, les récepteurs Default et Styled ne traitent que les pistes texte. Un récepteur Custom est requis pour piloter les pistes audio ou vidéo par cette interface. Les ressources et leurs pistes doivent satisfaire CORS, même pour un MP4 accompagné de sous-titres. |
| V4 | [Découverte Google Cast](https://developers.google.com/cast/docs/discovery) · 13/12/2026 | Diagnostic. Vérifier réseau commun, isolation des clients et disponibilité de la découverte. YouTube et Netflix ont des mécanismes particuliers et ne constituent pas les témoins préconisés pour la découverte Cast standard. |
| V5 | [Codes d’erreur Web Receiver](https://developers.google.com/cast/docs/web_receiver/error_codes?hl=en) · 13/12/2026 | Distinguer échec réseau, média, manifeste et licence. Conserver le code technique anonymisé et présenter une action compréhensible à l’utilisateur. |
| V6 | [Diagnostic de lecture Cast](https://developers.google.com/cast/docs/debugging/report_issues) · 13/12/2026 | Procédure. Comparer plusieurs modèles, relever les versions de firmware et vérifier le même contenu témoin sur un récepteur de référence. |

### Enveloppes documentées par Google [V1]

Ces plafonds décrivent des profils précis. Une case « non indiqué » ne permet aucune conclusion sur les autres variantes matérielles. **Lecture physique NovaTube pour cette annexe — NON TESTÉ.**

| Récepteur | H.264 High Profile | Autres profils ou limites explicitement cités |
| --- | --- | --- |
| Chromecast 1 et 2 | Niveau 4.1, 720p60 ou 1080p30 | VP8 aux mêmes cadences |
| Chromecast 3 | Niveau 4.2, 1080p60 | VP8 jusqu’à 720p60 ou 1080p30 |
| Chromecast Ultra | Niveau 4.2, 1080p60 | HEVC Main/Main10 et VP9 profils 0/2 jusqu’à 4K60. HDR10 et Dolby Vision figurent dans la fiche. |
| Chromecast avec Google TV | Niveau 5.1, 4K30 dans la fiche générale | HEVC Main/Main10 et VP9 profil 2 jusqu’à 4K60. Confirmer la variante HD ou 4K. |
| Google TV Streamer | Niveau 5.2, 4K60 | HEVC Main/Main10, VP9 profil 2 et AV1 Main niveau 5.1 jusqu’à 4K60 |
| Nest Hub / Hub Max | Niveau 4.1, respectivement 720p60 et 720p30 | VP9 niveau 4.0 à la cadence de chaque modèle |
| TV avec Google Cast intégré | Selon le modèle | Identifier le modèle, la version de Cast et les capacités de sortie. Aucun plafond générique attribué. |

### Ordre des essais de compatibilité

1. **Lecture directe de référence.** Commencer par un MP4 H.264/AAC autorisé, puis varier la définition et une seule dimension du format par essai. Relever la piste effectivement décodée et la résolution de sortie. Ne déduire ni la 4K ni le HDR du titre.
2. **HLS et DASH.** Distinguer la playlist de catalogue du manifeste de diffusion. Tester HLS avec AVC sur segments TS, puis HEVC sur fMP4 si le matériel le permet. Google exclut HEVC dans les conteneurs Transport Stream [V1]. Tester séparément un MPEG-TS continu et des segments HLS.
3. **Conteneurs et audio.** MP2T, MP4 et WebM figurent dans la documentation Cast. L’acceptation de MKV, RTSP ou SRT en direct sur le récepteur par défaut reste INCERTAINE. Pour AC-3 et E-AC-3, vérifier la chaîne de sortie et le passage audio direct. Les capacités du décodeur Android local ne s’appliquent pas au récepteur distant.
4. **Sous-titres.** Vérifier WebVTT, TTML et CEA-608/708 selon le contenu. Mesurer l’activation et le décalage. Pour un SRT autorisé, évaluer la conversion en WebVTT avec contrôle des horodatages et accents.
5. **Réseau.** Depuis le réseau du récepteur, vérifier la résolution du nom, le certificat, les redirections, les types MIME, les requêtes partielles et CORS sur le manifeste, ses variantes, les segments et les pistes. Contrôler notamment Content-Type, Accept-Encoding et Range [V3]. Les cookies ou en-têtes du téléphone ne sont pas acquis côté récepteur.
6. **Protection.** N’utiliser que des ressources de laboratoire autorisées. Aucun secret dans les métadonnées, captures, journaux ou fichiers de mesure. Pour tout besoin d’authentification, prévoir une URL courte et révocable, limitée au média et à la session, ou un récepteur autorisé. Interrompre proprement si les droits manquent.
7. **Qualité de service.** Préférer la lecture directe si elle fonctionne. En cas d’incompatibilité de conteneur uniquement, comparer un remultiplexage autorisé sans réencodage. Pour un codec incompatible, mesurer le coût d’un transcodage autorisé. Évaluer séparément le délai et la charge de la duplication d’écran. Aucune de ces stratégies n’est présentée ici comme une fonction déjà livrée.
