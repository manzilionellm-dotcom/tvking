# 4K Player 334.2 — audit statique du lecteur vidéo

**Résultat : trois familles de lecture sont effectivement intégrées et sélectionnables dans les réglages publics. La qualité visuelle reste INCERTAINE tant qu’une lecture n’a pas été mesurée. Aucun score d’image n’est attribué dans cet audit.**

## APK vérifié

- Fichier : `mnziuuuuu.apk` ; application **4K Player** ; package `com.manthefew`.
- Version : **334.2**, code **3342000** ; taille **112 979 961 octets**.
- SHA-256 : `3252f904c3cad76c28a0ea0099c53eeba7adb933cf155a55edfb952ab6e33165`.
- Provenance : [release apk-reference du dépôt tvking](https://github.com/manzilionellm-dotcom/tvking/releases/tag/apk-reference).
- Méthode : tables de ressources et XML par `aapt`, désassemblage DEX par l’outil Android `dexdump`, signatures de version dans les bibliothèques natives. Aucun appel réseau de l’application, aucune lecture de configuration distante, aucune modification de l’APK.

## Moteurs et choix public

Le chemin établi dans les ressources et les callbacks est **HOME → SETTINGS → Choose LIVE Player**. `SettingActivity$b.onItemSelected` sélectionne le fragment `n7/l0`. Les trois cases sauvegardent immédiatement une préférence locale ; aucun bouton Apply n’est présent dans les layouts examinés. La valeur de repli, si aucune préférence n’existe, est Exo.

| Choix affiché | Chemin de lecture établi | Version identifiable |
|---|---|---|
| **Exo Player** | ExoPlayer ; `exo_player_checkbox` | Marqueur **ExoPlayerLib/2.10.2**, utilisé par `f2/s.<init>` et `f2/k0.I` |
| **Vlc Player** | LibVLC ; `vlc_player_checkbox` | Signatures natives concordantes **VLC / LibVLC 3.0.11.1** dans les bibliothèques ARM et x86 |
| **Android Player** | Activités IJK dans les parcours M3U TV/mobile/normal ; `android_player_checkbox` | Marqueur interne **ijkplayer 2.0.0**. **INCERTAIN** : sa correspondance à une release officielle IJK n’est pas établie |

Preuve du routage : `HomeActivity.e0`, `f0` et `g0`. Exemple `g0` : `liveandroidplayer1` ouvre `M3uTvBoxIjkNormalTvPlayerActivity`, `liveexoplayer1` ouvre l’activité Exo correspondante, puis la branche restante ouvre l’activité VLC. Les callbacks `n7/l0$b/$c/$d.onClick` font le changement local. Le choix VOD est distinct : **Choose VOD Player**, fragment `n7/t6`.

Le libellé Android Player ne suffit donc pas à conclure que le moteur système Android est utilisé. Dans `IjkVideoView.b(int)`, le paramètre 1 crée `AndroidMediaPlayer` ; le chemin usuel avec paramètre 0 et une URI crée `IjkMediaPlayer`. La préférence imbriquée `pref.player`, lue par `f9/a.a`, retourne 0 si absente ou non numérique. Sa valeur réellement enregistrée reste inconnue ici.

## Réglages pouvant influencer l’image

### Cadrage

- **Exo :** `TvBoxExoNormalTvPlayerActivity.H` appelle `PlayerView.setResizeMode(3)` ; constantes et appel aux offsets DEX `0x1ba7f2` et `0x1ba7f4`. Le code officiel de cette version identifie 3 comme `RESIZE_MODE_FILL`, qui ignore le ratio de la source. Une source hors du ratio du cadre peut donc être étirée. **Aucune déformation réelle n’a été mesurée ici.** Des callbacks de menu permettent ensuite de changer ce mode.
- **VLC :** `TvBoxExoNormalTvPlayerActivity.N` appelle explicitement `setAspectRatio("16:9")`, puis configure la taille de fenêtre. Même limite : c’est un risque à tester avec une source 4:3 ou une mire de géométrie, pas un défaut visuel déjà observé.
- **Surfaces :** le `PlayerView` Exo utilise par défaut une `SurfaceView` dans les layouts examinés ; les chemins VLC disposent d’une `SurfaceView`. IJK peut utiliser `SurfaceView` ou `TextureView`, avec repli sur `SurfaceView` si aucune préférence de vue n’est activée.

Référence de signification Exo : [AspectRatioFrameLayout, tag r2.10.2](https://github.com/google/ExoPlayer/blob/r2.10.2/library/ui/src/main/java/com/google/android/exoplayer2/ui/AspectRatioFrameLayout.java), source officielle vérifiée.

### Décodage IJK et fluidité

`tv.danmaku.ijk.media.widget.IjkVideoView.b(int)` configure notamment :

| Option | Valeur | Portée de la conclusion |
|---|---:|---|
| `mediacodec` | 1 | Le lecteur demande le chemin MediaCodec ; cela ne prouve pas qu’un codec matériel a effectivement décodé la vidéo |
| `framedrop` | 1 | L’option de suppression d’images est activée ; aucun nombre d’images perdues n’est mesuré |
| `skip_loop_filter`, catégorie codec 2 | 48 | Filtrage de boucle sauté si cette option est appliquée par le décodeur logiciel concerné |
| `mediacodec-auto-rotate` | préférence, défaut false | La rotation dépend du réglage local |

Preuve exacte de l’option la plus sensible : DEX `0x312450` charge 48, `0x312454` charge `skip_loop_filter`, puis `0x312458` appelle `IjkMediaPlayer.setOption(2, "skip_loop_filter", 48)`.

FFmpeg définit `AVDISCARD_ALL = 48` et décrit `skip_loop_filter` comme le saut du filtrage de boucle. Cela peut échanger du travail de décodage contre de la fidélité si le décodeur logiciel l’utilise. **L’effet sur un chemin MediaCodec matériel, l’activation réelle de ce moteur et la dégradation éventuelle de l’image restent INCERTAINS. Ce constat ne s’applique pas à tous les moteurs de l’application.** Sources officielles vérifiées : [options codecs FFmpeg](https://ffmpeg.org/ffmpeg-codecs.html), [enum AVDISCARD](https://www.ffmpeg.org/doxygen/3.4/group__lavc__decoding.html).

Pour VLC, `Media.setDefaultMediaPlayerOptions` appelle `setHWDecoderEnabled(true, false)` dans la branche majeure 3 si la politique de codec n’a pas déjà été fixée. Le choix reste soumis aux capacités et à la politique du périphérique.

### Résolution et couleurs

Le nom **4K Player** n’est pas une preuve de résolution décodée. L’initialiseur Exo `H` construit un sélecteur et sa factory sans imposer dans cette méthode une dimension 2160p ni une option « débit maximal ». La résolution réellement sélectionnée doit être relevée pendant la lecture. L’obfuscation interdit de considérer l’absence de noms de méthodes lisibles comme une recherche négative exhaustive.

Aucun filtre de contraste, saturation ou gamma ajouté par l’application n’a été établi dans les initialisations ordinaires inspectées. Les chaînes DEX `contrast`, `saturation`, `video-filter`, `video-adjust` et `deinterlace` sont absentes. Le balayage des appels descriptifs n’établit aucun effet de ce type dans les classes `com.kkstore`. Cela ne démontre ni une colorimétrie parfaite ni l’absence de tout traitement natif.

**Non mesurés :** matrice YUV/RGB, plage limitée/complète, fidélité des noirs et blancs, HDR, netteté, artefacts de compression, cadence, images perdues, PSNR/SSIM/VMAF.

## Limite importante du banc x86

L’APK contient uniquement les ABI **armeabi-v7a** et **x86**. Les trois bibliothèques IJK (`libijkplayer.so`, `libijkffmpeg.so`, `libijksdl.so`) sont présentes seulement en **armeabi-v7a**. VLC est présent dans les deux ABI.

Sur un émulateur x86 dépourvu de traduction ARM, un échec au choix Android/IJK peut donc relever de la compatibilité des bibliothèques natives avec le banc. Il ne prouve pas une mauvaise qualité d’image. Une ABI 32 bits n’impose pas à elle seule une limite de résolution vidéo.

## Repères transmis au banc dynamique

- Parcours M3U normal : catégories `cat_list`, chaînes **`chan_list`**, vidéo `surfaceView` (`res/VD1.xml`).
- Parcours TV normal : catégories `live_tv_cat_list_view`, chaînes `live_tv_channels_list_view`, vidéo Exo `playerView` ou VLC `surface` (`res/oy.xml`).
- Titres des lignes : **`cat_name`** et **`chan_name`**, numéro `chan_number`, parent `chan_linLayout` (`res/zb.xml`, `Gv.xml`, `Pf.xml`, `Rq.xml`). Tous les IDs portent le préfixe `com.manthefew:id/`.

Dans **M3uClassicExoMobileActivity** (`res/Qy.xml`), le geste public pour agrandir l’aperçu est un **simple toucher sur `surfaceView`**. Le callback `$c.onTouch` appelle `b()`, qui met la SurfaceView à `MATCH_PARENT` en largeur et hauteur et efface les marges. La flèche `back_arrow_iv` revient à la petite vue. Le cadrage effectif reste à confirmer dans le test dynamique. Les offsets sont conservés dans `public-evidence.json`.

## Preuves conservées

Les trois fichiers destinés à la publication sont **`README.md`**, **`fourk_static_audit.json`** et **`public-evidence.json`**. Ce dernier contient uniquement les courts extraits de méthodes, constantes, signatures et IDs utiles. Les autres JSON restent des éléments intermédiaires locaux. Les livrables ont été relus : aucune URL privée de flux, aucun endpoint privé, identifiant de périphérique, token ou credential n’est inclus. Les seuls liens web des rapports sont ceux du dépôt public et des sources techniques primaires.
