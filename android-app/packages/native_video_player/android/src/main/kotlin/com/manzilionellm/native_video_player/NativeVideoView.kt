package com.manzilionellm.native_video_player

import android.app.Activity
import android.app.ActivityManager
import android.content.Context
import android.content.ContextWrapper
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.graphics.Point
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.AudioPlaybackConfiguration
import android.media.MediaFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.os.SystemClock
import android.view.PixelCopy
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import androidx.media3.common.AudioAttributes
import androidx.media3.common.Format
import androidx.media3.common.C
import androidx.media3.common.ColorInfo
import androidx.media3.common.MediaItem
import androidx.media3.common.Timeline
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.VideoSize
import androidx.media3.common.text.CueGroup
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.decoder.ffmpeg.ExperimentalFfmpegVideoRenderer
import androidx.media3.decoder.ffmpeg.FfmpegAudioRenderer
import androidx.media3.decoder.ffmpeg.FfmpegLibrary
import androidx.media3.exoplayer.DecoderReuseEvaluation
import androidx.media3.exoplayer.DefaultLivePlaybackSpeedControl
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlaybackException
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.audio.AudioRendererEventListener
import androidx.media3.exoplayer.audio.AudioCapabilities
import androidx.media3.exoplayer.audio.AudioSink
import androidx.media3.exoplayer.audio.DefaultAudioSink
import androidx.media3.exoplayer.mediacodec.MediaCodecAdapter
import androidx.media3.exoplayer.mediacodec.MediaCodecInfo
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.trackselection.AdaptiveTrackSelection
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.video.MediaCodecVideoRenderer
import androidx.media3.exoplayer.video.VideoFrameMetadataListener
import androidx.media3.exoplayer.video.VideoRendererEventListener
import com.manzilionellm.native_video_player.ai.AiPictureEngine
import com.manzilionellm.native_video_player.network.PlaybackProxyMedia
import com.manzilionellm.native_video_player.network.PlaybackProxyRoute
import com.manzilionellm.native_video_player.logic.AppForeground
import com.manzilionellm.native_video_player.logic.AudioDiagnosis
import com.manzilionellm.native_video_player.logic.BackgroundGate
import com.manzilionellm.native_video_player.logic.AudioGate
import com.manzilionellm.native_video_player.logic.AudioHandoff
import com.manzilionellm.native_video_player.logic.AudioFocusPolicy
import com.manzilionellm.native_video_player.logic.AudioFixes
import com.manzilionellm.native_video_player.logic.AudioRouteState
import com.manzilionellm.native_video_player.logic.AudioSnapshot
import com.manzilionellm.native_video_player.logic.AudioSpectrum
import com.manzilionellm.native_video_player.logic.AudioStages
import com.manzilionellm.native_video_player.logic.AudioTrackBuffer
import com.manzilionellm.native_video_player.logic.LowRamBuffer
import com.manzilionellm.native_video_player.logic.AacRoute
import com.manzilionellm.native_video_player.logic.CodecOrder
import com.manzilionellm.native_video_player.logic.DecoderFallback
import com.manzilionellm.native_video_player.logic.DisplayModeOption
import com.manzilionellm.native_video_player.logic.ExclusiveAudio
import com.manzilionellm.native_video_player.logic.FrameCopyGate
import com.manzilionellm.native_video_player.logic.FrameRateMatch
import com.manzilionellm.native_video_player.logic.GlSurfaceGate
import com.manzilionellm.native_video_player.logic.HdrToneMap
import com.manzilionellm.native_video_player.logic.HeldFrame
import com.manzilionellm.native_video_player.logic.HybridHdr
import com.manzilionellm.native_video_player.logic.HybridHdrFilter
import com.manzilionellm.native_video_player.logic.HybridHdrReport
import com.manzilionellm.native_video_player.logic.HybridHdrScope
import com.manzilionellm.native_video_player.logic.NamedCodec
import com.manzilionellm.native_video_player.logic.PictureHealth
import com.manzilionellm.native_video_player.logic.PictureSignal
import com.manzilionellm.native_video_player.logic.PictureTune
import com.manzilionellm.native_video_player.logic.PlaybackSession
import com.manzilionellm.native_video_player.logic.PlayerCensus
import com.manzilionellm.native_video_player.logic.ProbeAttach
import com.manzilionellm.native_video_player.logic.VolumeTrace
import com.manzilionellm.native_video_player.logic.ReconnectGate
import com.manzilionellm.native_video_player.logic.ReconnectPlan
import com.manzilionellm.native_video_player.logic.SpokenCandidate
import com.manzilionellm.native_video_player.logic.SpokenTrackChoice
import com.manzilionellm.native_video_player.logic.SurfacePrepareGate
import com.manzilionellm.native_video_player.logic.VideoCandidate
import com.manzilionellm.native_video_player.logic.VideoCadenceWindow
import com.manzilionellm.native_video_player.logic.VideoEngine
import com.manzilionellm.native_video_player.logic.VideoRelease
import com.manzilionellm.native_video_player.logic.MeasuredVideoSize
import com.manzilionellm.native_video_player.logic.VideoOutputMeasurement
import com.manzilionellm.native_video_player.logic.VideoTrackChoice
import com.manzilionellm.native_video_player.logic.VideoSurfaceBuffer
import com.manzilionellm.native_video_player.logic.VideoSurfaceSize
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.platform.PlatformView
import kotlin.math.roundToInt

/**
 * LE cœur du correctif « son OK / image noire » + le moteur « qui ne s'arrête
 * jamais » (façon YouTube / Netflix).
 *
 * RENDU : la vidéo est dessinée dans une vraie [SurfaceView] Android pilotée
 * par Media3 (ExoPlayer). Par défaut, MediaCodec écrit DIRECTEMENT dans la
 * SurfaceView : aucune passe OpenGL, aucune retouche des pixels. Le processeur
 * GL de Media3 (contraste SDR + traitement IA) n'est installé que si la
 * personne a allumé le contraste. HDR, DRM et replis gardent la sortie
 * directe. La trame ne passe jamais par une texture Flutter (le chemin qui
 * restait noir avec mpv et libVLC sur cette box).
 *
 * Avec le contraste allumé, Flutter crée souvent la SurfaceView sans surface
 * (0×0) au moment où le lecteur est prêt. On n'installe les effets que sur
 * une surface valide et non nulle ; si elle n'arrive pas, on prépare SANS
 * effet : MediaCodec dessine dès que la surface existe. (La Javadoc Media3
 * de setVideoEffects indique que la taille d'une SurfaceView est ensuite
 * transmise automatiquement au graphe.)
 *
 * DÉMARRAGE RAPIDE : tampon de lecture court (≈1 s) + priorité au temps plutôt
 * qu'à la taille → la 1re image arrive le plus vite possible. Ces durées ne
 * sont PAS modifiées : les allonger (reprise à 5 s, v99) a laissé des chaînes
 * sur le logo de chargement.
 *
 * IMAGE (box bas de gamme) : décodeur vidéo matériel uniquement, surface
 * opaque, pas de changement de fréquence HDMI, pas de « jointure » de
 * résolution qui fige l'image, qualité HLS qui change sans jeter les images
 * déjà reçues, et libération du codec AVANT la chaîne suivante (sinon image
 * verte / noire / figée, ou chaîne refusée si une seule connexion est permise).
 * Le décodeur VIDÉO FFmpeg n'est construit QUE si la bibliothèque native
 * déclare un décodeur vidéo (H.264, HEVC ou MPEG-2). Le binaire audio
 * Jellyfin de la v104 n'en a pas : on ne le construit donc pas, le chemin
 * qui avait bloqué des chaînes sur le logo (v99–v101) reste fermé.
 * Si MediaCodec échoue ou reste noir, on passe au décodeur logiciel
 * Android, puis à FFmpeg seulement s'il est vraiment là.
 *
 * AUTO-RECONNEXION SILENCIEUSE : si le serveur coupe / le réseau hoquette,
 * ExoPlayer ré-essaie d'abord seul (LoadErrorHandlingPolicy), et en cas
 * d'erreur fatale on RE-PREPARE avec un back-off (1→2→4→8 s, plafond 8 s,
 * 8 essais). Un second essai n'est pas programmé tant que le premier
 * attend (deux prepare = deux sons). Le volume reste à 0 jusqu'à la
 * nouvelle image ou le nouveau « je joue ». Si une image a déjà été
 * vue, on la garde (petite copie) au lieu d'un panneau opaque : stop()
 * vide souvent la surface, et le panneau Flutter par-dessus faisait
 * un écran noir. Sans copie (coupure dans les premières secondes),
 * on montre le panneau avec le nom de la chaîne. On ne remonte une
 * vraie erreur à Dart qu'après les 8 essais. Un direct « en retard »
 * (hors fenêtre) rejoint le direct tout de suite : ce n'est pas une
 * panne, et ça ne compte pas dans le budget d'échecs.
 *
 * MODE FILM / ÉPISODE (« vod », 26/09/2026) : pour un fichier fini on
 * ajoute ce qu'un lecteur façon Netflix exige — démarrage à une position
 * (reprise), avance/retour (seekTo), durée totale, pistes AUDIO et
 * SOUS-TITRES (liste + choix), texte des sous-titres envoyé à Dart (affiché
 * par Flutter par-dessus la vidéo, la SurfaceView ne dessine pas le texte),
 * et une reconnexion qui REPREND À LA MÊME SECONDE au lieu de repartir du
 * début. Le direct (vod = false) garde EXACTEMENT son comportement.
 *
 * UN SEUL SON (30/09/2026, v104). Cause du « deux chaînes en même temps » :
 *  1. handleAudioFocus était false : l'aperçu et le plein écran (deux
 *     ExoPlayer) parlaient ensemble, Android ne coupait ni l'un ni l'autre ;
 *  2. un zap appelait stop() puis prepare() sans mettre le volume à 0 :
 *     le tampon AudioTrack (surtout en passthrough AC-3) continuait
 *     l'ancienne chaîne pendant que la nouvelle démarrait ;
 *  3. des callbacks tardifs (reconnexion, repli FFmpeg) rappelaient
 *     prepare()/play() sans jeton : une session déjà quittée repartait.
 *  Avant de démarrer, on prend le bail [owners] (tous les autres lecteurs
 *  passent volume 0 + stop), on invalide l'ancienne [sessions], et seulement
 *  ensuite on prépare. Le focus audio Android est demandé (true).
 *
 * SON « QUALITÉ CINÉMA » (30/09/2026) — correctif du son « vieille radio »,
 * avec filet de sécurité pour ne JAMAIS laisser une chaîne sur la roue :
 *  1. HE-AAC complet : le décodeur AAC de nombreuses box ignore le SBR (les
 *     aigus) et la stéréo paramétrique → son étouffé et mono. L'AAC passe donc
 *     par FFmpeg (décodage de référence), le reste garde le décodeur de la box.
 *  2. AC-3 / E-AC-3 / DTS : envoyés TELS QUELS (passthrough) à la barre de son /
 *     l'ampli quand l'HDMI l'accepte ; sinon décodés par la box ou, à défaut,
 *     par FFmpeg (avant : piste ignorée ou muette).
 *  3. Vitesse du direct figée à 1,0 : Media3 accélère / ralentit un direct HLS
 *     de ±3 % pour tenir la latence, ce qui « étire » le son (effet métallique).
 *  4. Son déclaré « film » au système (post-traitement TV adapté au cinéma).
 *  5. REPLI (leçon v99–v101) : si le moteur FFmpeg échoue, ou s'il est le
 *     décodeur audio actif et que la lecture n'est toujours pas prête 8 s
 *     après l'ouverture, on revient au décodeur de la box pour TOUTE la
 *     session et on re-prépare le flux tout de suite. Mieux vaut un son
 *     « radio » qu'une chaîne bloquée. Ce repli ne touche PAS la vidéo.
 *
 * Communication avec Dart via un MethodChannel dédié (`native_video_player/<id>`).
 */
@UnstableApi
class NativeVideoView(
    context: Context,
    messenger: BinaryMessenger,
    id: Int,
    recordingEnabled: Boolean = false,
) : PlatformView, MethodChannel.MethodCallHandler, AnalyticsListener {

    private val appContext: Context = context
    private val surfaceView = SurfaceView(context)
    private var contrastSurfaceBuffer: VideoSurfaceBuffer? = null

    /**
     * Dernière image, posée PAR-DESSUS la surface pendant une coupure.
     * stop() vide souvent la surface (écran noir). Cette copie, prise
     * pendant que ça jouait, reste visible jusqu'à la nouvelle trame.
     * Une seule image, petite (au plus 1280×720, RGB 565) : pas une
     * file d'images, la box a peu de mémoire.
     */
    private val holdView = ImageView(context).apply {
        visibility = View.GONE
        // La vue de maintien recouvre exactement la SurfaceView du même conteneur.
        scaleType = ImageView.ScaleType.FIT_XY
        isFocusable = false
        isFocusableInTouchMode = false
    }
    private val root = FrameLayout(context).apply {
        val fill = FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT,
        )
        addView(surfaceView, fill)
        addView(
            holdView,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ),
        )
    }
    private val channel = MethodChannel(messenger, "native_video_player/$id")
    private lateinit var player: ExoPlayer
    private val handler = Handler(Looper.getMainLooper())
    // Un gestionnaire séparé permet de terminer les écritures et leurs
    // réponses même si le lecteur retire ses propres délais à la fermeture.
    private val recordingTap = if (recordingEnabled) {
        PlaybackRecordingTap(appContext.applicationContext, Handler(Looper.getMainLooper())) {
            emit("recordingEnded", it)
        }
    } else null

    private fun forRecording(source: MediaSource): MediaSource =
        recordingTap?.let { tap -> RecordingMediaSource(source, tap, tap.newSource()) } ?: source

    // Le bail reste pris du premier prepare jusqu'à release : stop() est
    // asynchrone et ne prouve pas que le GPU du décodeur est déjà libre.
    // Les aperçus et le plein écran possèdent chacun leur propre bail.
    private val aiPicture = AiPictureEngine.get(context.applicationContext)
    private val aiLeaseOwner = Any()
    private var aiPlaybackLease: AutoCloseable? = null
    @Volatile private var aiSessionId = 0
    @Volatile private var aiSourceKnown = false
    @Volatile private var aiHdrOrDrm = true
    @Volatile private var aiTargetWidth = 0
    @Volatile private var aiTargetHeight = 0

    private var currentUrl: String? = null
    // Route immuable de l'ouverture courante, conservée lors d'une reprise.
    // Aucun client supplémentaire n'est créé tant que l'option est coupée.
    private var currentHttpProxy: PlaybackProxyRoute = PlaybackProxyRoute.Direct
    private val proxyMedia = PlaybackProxyMedia(context.applicationContext)

    // Mode film/épisode : la reconnexion reprend à [lastKnownPos].
    private var vodMode = false
    // Opt-in des films tactiles : aucun décodeur sur la surface provisoire
    // Media3. Une migration vers la vraie surface peut casser un seek en pause.
    private var waitForSurface = false
    private var lastKnownPos = 0L
    private var lastSentDuration = -1L

    // Reconnexion auto silencieuse. Les délais et le « un seul essai
    // à la fois » sont dans [reconnect] (testé sans ExoPlayer).
    private val reconnect = ReconnectGate()
    private var pendingRetry: Runnable? = null

    // Dernière image copiée. null = on n'a encore rien de montrable.
    private var heldBitmap: Bitmap? = null
    private val frameCopies = FrameCopyGate()
    // finishDispose retire les tâches du handler principal du lecteur.
    // Le callback de copie doit encore passer pour recycler son bitmap,
    // uniquement une fois que PixelCopy a fini d'y écrire.
    private val frameCopyHandler = Handler(Looper.getMainLooper())
    private var lastCopyAt = 0L
    private var sawFrame = false

    // Direct sorti de sa fenêtre (Internet trop lent un moment). On rejoint
    // le direct sans compter une « panne », mais pas à l'infini : au-delà on
    // retombe sur la reconnexion normale, qui finit par prévenir Dart.
    private var behindLiveCount = 0
    private val maxBehindLive = 4

    // Son : vrai dès que le décodeur audio créé s'appelle « ffmpeg… »
    // (AnalyticsListener.onAudioDecoderInitialized). Remis à faux à chaque
    // setUrl et dès qu'un décodeur de la box prend la relève.
    @Volatile
    private var ffmpegAudioActive = false

    /**
     * L'essai « décodeur de la box » a échoué sur CETTE ouverture.
     * On reste sur FFmpeg jusqu'au prochain setUrl. Faux par défaut :
     * le chemin v106 ne le consulte que si le réglage est allumé.
     * Relu par le sélecteur de décodeurs depuis le fil de lecture : @Volatile.
     */
    @Volatile
    private var platformAacGaveUp = false

    /**
     * REPLI AAC → BOX, pour CETTE chaîne seulement (voir [AacRoute]).
     * Avant (v103–v106) c'était un seul drapeau pour tout le processus :
     * une panne FFmpeg renvoyait toutes les chaînes AAC à la box, et le
     * son « vieille radio » revenait sur les chaînes déjà vues. Relu par
     * le sélecteur de décodeurs depuis le fil de lecture : @Volatile.
     */
    @Volatile
    private var forceBoxAacDecoder: Boolean = false

    /** Pourquoi cette chaîne est sur la box (null = FFmpeg). Pour la fiche. */
    private var boxFailure: AacRoute.Failure? = null

    // ---- FOCUS AUDIO géré par Zuno (01/10/2026) ----------------------------
    // Media3 (handleAudioFocus = true) baissait le son à 20 % dès qu'une
    // autre app ou un bip demandait le son « avec baisse », et ne le
    // remontait que si le système renvoyait GAIN, ce qui n'arrive pas
    // toujours : son « dans un trou » jusqu'au zap suivant. Ici on demande
    // le focus nous-mêmes et on applique [AudioFocusPolicy] : jamais de
    // baisse, pause seulement sur une vraie perte. [AudioFixes.androidFocus]
    // vrai = ancien comportement (Media3 gère).
    private val audioManager: AudioManager? =
        context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    private var focusRequest: AudioFocusRequest? = null
    private var focusHeld = false
    private var pausedByFocus = false
    // Intention conservée jusqu'au prepare différé : un repli purement
    // technique ne doit pas annuler une pause utilisateur ou une perte de focus.
    private var preparePlayRequested = true
    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        handler.post { onAudioFocusChange(change) }
    }

    /**
     * Lecture arrêtée parce que l'app est passée en arrière-plan (Home) :
     * décodeur et AudioTrack rendus, focus abandonné. « play » ou « resume »
     * rouvre la chaîne au direct (ou le film à sa position).
     */
    // Le Cast garde le flux fermé, y compris lors d'un retour au premier plan.
    // Home / onResume ne doivent jamais voler la connexion du récepteur.
    private var castSuspended = false
    private var suspended = false

    /** Autres lectures audio actives sur la box (API 26+), pour la fiche. */
    private var playbackCallback: AudioManager.AudioPlaybackCallback? = null
    private var lastPlaybackLine: String? = null

    /**
     * Vrai dès que le lecteur a été « prêt » une fois dans cette session.
     * Le filet des 8 s ne se déclenche que si FFmpeg n'a JAMAIS rendu la
     * chaîne prête : un simple re-tamponnage réseau à la 8e seconde n'est
     * pas un échec de FFmpeg (c'était l'ancien déclencheur fantôme).
     */
    private var readyThisSession = false

    // Jeton du délai de 8 s : l'incrémenter annule le contrôle précédent
    // (zapping, repli, dispose) sans toucher aux autres callbacks du Handler.
    private var ffmpegWatchToken = 0

    // ---- UN SEUL AudioTrack (01/10/2026) -----------------------------------
    // Media3 1.5.1 rend l'AudioTrack APRÈS stop(), sur un fil, et
    // onAudioTrackReleased n'arrive qu'ensuite. [audioGate] retient le
    // prepare() tant qu'une piste est encore comptée. Les compteurs « ici »
    // sont ceux de CETTE vue. [owedTrackReleases] : on a déjà compté le
    // rendu (délai dépassé) ; le callback en retard ne doit pas décompter
    // la piste suivante.
    private val audioGate = AudioGate { AudioFixes.immediateHandoff }
    private var audioTracksHere = 0
    private var audioDecodersHere = 0
    private var owedTrackReleases = 0
    private var owedDecoderReleases = 0
    private var openDeferred = false
    private var deferredStartMs: Long? = null
    private var deferredToken = 0
    // Zap et libération ont chacun leur jeton : un silence (autre lecteur)
    // pendant le dispose ne doit pas annuler l'attente de la piste.
    private var waitToken = 0
    private var disposeWaitToken = 0
    private var disposeStarted = false
    private var disposeResult: MethodChannel.Result? = null
    private val trackWatcher: (Int) -> Unit = { alive -> onGlobalTracks(alive) }

    // true après releasePlayer : plus aucun appel ExoPlayer (release deux fois
    // fait planter, et un événement en retard ne doit pas parler à Dart).
    private var released = false

    // Jeton de CETTE vue. Un callback n'agit que s'il porte le dernier.
    private val sessions = PlaybackSession()

    // Horodatage du dernier silence / zap. Un événement Analytics plus
    // vieux que ça décrit l'ancienne chaîne : on le jette.
    private var sessionOpenedAt = 0L

    // Epoch Dart du setUrl en cours (accusé). null = pas un setUrl.
    private var dartEpoch: Int? = null

    // Langue audio demandée par l'app pour cette lecture.
    private var prefAudio: String? = null

    // true après le premier choix de piste de cette session.
    // Un second onTracksChanged (le nôtre, ou un choix manuel) ne reforce pas.
    private var audioChosenForSession = false

    // Voix claire. Faux par défaut : le processeur reste inactif.
    private var clearVoiceEnabled = false
    private val clearVoiceProcessor = ClearVoiceProcessor()

    // Quatre sondes. Coupées par défaut : onConfigure renvoie NOT_SET,
    // Media3 ne les insère pas. Allumées, chacune copie le PCM sans le modifier.
    // L'ordre est celui de [ZunoAudioChain] : décodeur, voix, silence, AudioTrack.
    private val probeDecoder = AudioProbeProcessor(AudioStages.DECODER, ::onProbe)
    private val probeVoice = AudioProbeProcessor(AudioStages.VOICE, ::onProbe)
    private val probeSilence = AudioProbeProcessor(AudioStages.SILENCE, ::onProbe)
    private val probeSink = AudioProbeProcessor(AudioStages.SINK, ::onProbe)

    // Une seule chaîne de processeurs, partagée par les lecteurs successifs
    // (rebuildPlayer rend l'ancien tout de suite) : l'essai « Sortie :
    // 48 kHz » se règle dessus avant chaque ouverture.
    private val audioChain = ZunoAudioChain(
        probeDecoder,
        clearVoiceProcessor,
        probeVoice,
        probeSilence,
        probeSink,
    )

    // ---- DIAGNOSTIC DU SON (boîte noire, 01/10/2026) -----------------------
    // Pour chaque chaîne : ce qui ENTRE (format du flux), QUI décode (box ou
    // FFmpeg), ce qui SORT (AudioTrack) et les coupures. Envoyé à Dart
    // (« audioDiag ») qui le range dans la boîte noire (Réglages → Boîte
    // noire). Lecture seule : ne change RIEN à la lecture.
    private var diag = AudioSnapshot()
    private var diagLastUnderrunSentMs = 0L
    private var diagCapsSent = false

    // Trace de volume : une ligne par seconde, 10 s après chaque ouverture.
    // Incrémenté à chaque silence : les lignes de l'ancienne chaîne s'arrêtent.
    private var volumeTraceToken = 0

    // Dernier compteur Android. Vide tant que le rappel n'est pas arrivé.
    // getClientUid est bloqué sur Android 16 : on ne s'en sert que s'il
    // renvoie un vrai uid. Sinon la lecture qui naît avec notre AudioTrack
    // est la nôtre (voir AudioRouteState).
    private data class Heard(
        val usage: Int,
        val contentType: Int,
        val deviceType: Int,
        val deviceName: String,
        val uid: Int,
    )
    private var heard: List<Heard> = emptyList()
    private var heardReady = false
    /** Dernière fiche envoyée : on ne la réécrit pas si rien n'a changé. */
    private var lastDiagText: String? = null

    /** Ce que la sortie son de la box accepte tel quel (HDMI / barre de son). */
    private val outputCaps: String = try {
        val caps = AudioCapabilities.getCapabilities(context)
        fun yn(enc: Int) = if (caps.supportsEncoding(enc)) "oui" else "non"
        "Sortie de la box : AC-3 ${yn(C.ENCODING_AC3)}, E-AC-3 ${yn(C.ENCODING_E_AC3)}, " +
            "DTS ${yn(C.ENCODING_DTS)}, ${caps.maxChannelCount} voies max"
    } catch (_: Throwable) {
        "Sortie de la box : inconnue"
    }

    // Identifiant dans [owners]. -1 tant que le lecteur n'est pas inscrit.
    private var playerKey: Int = -1

    // Identifiant dans [AppForeground]. -1 tant que l'activité ne nous
    // prévient pas (Home / retour).
    private var foregroundId: Int = -1

    // Moteur vidéo. [preferredEngine] est le choix de la personne (matériel
    // par défaut). [videoEngine] est celui de la chaîne en cours : un repli
    // ne change pas le choix, la chaîne suivante repart du choix.
    private var preferredEngine: VideoEngine = VideoEngine.HARDWARE
    private var videoEngine: VideoEngine = VideoEngine.HARDWARE

    // Vrai seulement pendant la construction d'un lecteur qui doit mettre
    // FFmpeg vidéo EN PREMIER. Faux au démarrage : même liste qu'en v104.
    private var installFfmpegVideo: Boolean = false
    private var ffmpegRendererInstalled: Boolean = false

    // Contraste réellement traité par Media3. Le choix reste allumé par
    // défaut ; un repli ne change que CETTE adresse, jamais la préférence.
    private var contrastRequested: Boolean = PictureTune.DEFAULT_ENABLED
    private val contrastEffect = VideoContrastEffects()
    @Volatile
    private var contrastPipelineInstalled: Boolean = false
    private var contrastBypassReason: String? = null
    private var contrastFallbackPosted: Boolean = false

    // Graphe GL installé sur CE lecteur. Tant que c'est faux, on peut
    // encore choisir la taille du tampon. Après, on n'y touche plus.
    private var glBound = false
    private var glBindBroken = false
    private var bindingGl = false
    private var outputReady = false
    private var prepareQueued = false
    private var queuedStartMs: Long? = null
    private var surfaceWaitToken = 0
    private var boundWidth = 0
    private var boundHeight = 0
    private var glZeroSinceMs = 0L

    /**
     * La surface Flutter naît après le lecteur, souvent à 0×0, puis
     * est recréée quand la vue entre dans la fenêtre. On ne prépare le
     * GL qu'une fois la taille réelle connue.
     */
    private val surfaceCallback = object : SurfaceHolder.Callback {
        override fun surfaceCreated(holder: SurfaceHolder) = onOutputSurfaceChanged()
        override fun surfaceChanged(
            holder: SurfaceHolder,
            format: Int,
            width: Int,
            height: Int,
        ) = onOutputSurfaceChanged()
        override fun surfaceDestroyed(holder: SurfaceHolder) {
            outputReady = false
        }
    }

    // Relu à chaque demande de décodeur. Le logiciel passe devant seulement
    // quand [videoEngine] est SOFTWARE.
    @Volatile
    private var preferSoftwareVideo: Boolean = false

    private val triedEngines = HashSet<VideoEngine>()
    private var videoGaveUp: Boolean = false
    private var videoFallbackPosted: Boolean = false

    // Notifications AVANT rendu : servent au watchdog, pas à annoncer la
    // cadence réellement affichée. Le compteur est touché sur le fil de
    // lecture, lu sur le fil principal.
    private val renderedFrames = AtomicInteger(0)

    @Volatile
    private var lastFrameAtMs: Long = 0L

    /**
     * Une seule instance : Media3 n'accepte pas null, et
     * [ExoPlayer.clearVideoFrameMetadataListener] ne retire le
     * compteur que si on lui rend le même objet.
     */
    private val frameClock = VideoFrameMetadataListener { _, _, outputFormat, _ ->
        val now = SystemClock.elapsedRealtime()
        val visible = GlSurfaceGate.countsAsVisibleFrame(
            contrastPipelineInstalled,
            outputFormat.sampleMimeType,
            outputFormat.width,
            outputFormat.height,
        )
        if (!visible) {
            // Sortie GL sans taille : ne pas compter ça comme une image.
            // Avant la première vraie trame on lâche vite (graphe figé).
            // Après, un 0 court est souvent le changement de qualité HLS :
            // couper là jetait le décodeur qui affichait déjà.
            if (glZeroSinceMs == 0L) glZeroSinceMs = now
            val sawPositive = renderedFrames.get() > 0
            if (GlSurfaceGate.abandonZeroOutput(now - glZeroSinceMs, sawPositive)) {
                handler.post {
                    if (!released && !disposeStarted) requestContrastDirectFallback("no_frames")
                }
            }
            return@VideoFrameMetadataListener
        }
        glZeroSinceMs = 0L
        renderedFrames.incrementAndGet()
        lastFrameAtMs = now
        observeGlOutputSize(outputFormat)
    }
    private var videoDecoderReady: Boolean = false
    private var decoderReadyAtMs: Long = 0L
    @Volatile private var contentFps: Float = 0f
    private var frameRateMatchEnabled: Boolean = false
    private var frameRateModeApplied: Boolean = false
    private var previousPreferredDisplayModeId: Int = 0
    private var bytesLoaded: Long = 0L
    private var bitrateEstimate: Long = 0L
    private var bandwidthAt = 0L
    private val liveReserve = LiveBitrateReserve()
    private var videoChosenForSession: Boolean = false
    private val videoCadenceWindow = VideoCadenceWindow()
    private var lastVideoCadencePollMs = 0L
    private var videoCadencePublished = false

    // Boîte noire « IMAGE » : dernier format annoncé, dernier décodeur créé,
    // dernière ligne écrite. Remis à zéro quand l'adresse change.
    private var videoDiagSource: String? = null
    private var videoDiagDecoder: String? = null
    private var videoDiagLast: String? = null

    // Contexte créé UNIQUEMENT sur le fil principal, après validation du
    // format de cette session. Le fil vidéo lit cet instantané immuable et
    // n'appelle aucune méthode du lecteur. Une ancienne observation ne peut
    // donc pas publier ses dimensions après un zap/rebuild/silence.
    private class OutputSizeSession(
        val generation: Int,
        val url: String,
        val owner: ExoPlayer,
        val glPipeline: Boolean,
    )
    private data class ObservedOutputSize(val session: OutputSizeSession, val size: MeasuredVideoSize)
    private val outputSizeSession = AtomicReference<OutputSizeSession?>(null)
    private val postedOutputSize = AtomicReference<ObservedOutputSize?>(null)
    private var lastReportedOutputSize: MeasuredVideoSize? = null
    private var lastReportedOutputOrigin: String? = null

    private fun resetLiveReserve() {
        bandwidthAt = 0L
        val params = player.trackSelectionParameters
        val restored = liveReserve.reset(params.maxVideoBitrate)
        if (restored != params.maxVideoBitrate) {
            player.trackSelectionParameters = params.buildUpon().setMaxVideoBitrate(restored).build()
        }
    }

    // La sélection adaptative Media3 reste active. En direct seulement, limiter
    // temporairement le débit à un palier inférieur que le décodeur accepte.
    private fun sampleLiveReserve() {
        if (vodMode || suspended || castSuspended || disposeStarted || !readyThisSession) return
        val buffering = player.playbackState == Player.STATE_BUFFERING
        if (!player.playWhenReady || pausedByFocus || (!buffering && !player.isPlaying)) {
            liveReserve.pause()
            return
        }
        val params = player.trackSelectionParameters
        val group = player.currentTracks.groups.firstOrNull {
            it.type == C.TRACK_TYPE_VIDEO && it.isSelected && it.isAdaptiveSupported
        }
        if (group == null || params.maxVideoBitrate != liveReserve.limit() ||
            params.forceHighestSupportedBitrate || params.forceLowestBitrate ||
            params.overrides.values.any { it.type == C.TRACK_TYPE_VIDEO }) {
            resetLiveReserve()
            return
        }
        val current = player.videoFormat?.bitrate ?: return
        if (current <= 0) return
        var lower = -1
        for (i in 0 until group.length) {
            val rate = group.getTrackFormat(i).bitrate
            if (rate > lower && rate in 1 until current && rate >= params.minVideoBitrate &&
                group.isTrackSupported(i)) lower = rate
        }
        val age = if (bandwidthAt > 0) SystemClock.elapsedRealtime() - bandwidthAt else -1L
        val next = liveReserve.sample(player.totalBufferedDuration, bitrateEstimate, age, current, lower, buffering)
        if (next != params.maxVideoBitrate) {
            player.trackSelectionParameters = params.buildUpon().setMaxVideoBitrate(next).build()
        }
    }

    private val positionPump = object : Runnable {
        override fun run() {
            if (released) return
            if (player.isPlaying) {
                val pos = player.currentPosition
                if (vodMode) lastKnownPos = pos
                emit("position", pos)
                maybeCopyFrame()
            }
            sampleLiveReserve()
            sampleVideoCadence()
            // Filet : la copie de la dernière image est retirée dès qu'une
            // trame a été rendue APRÈS son affichage, sans attendre le
            // signal « première image » (absent sur certaines box quand la
            // surface est réutilisée : la copie restait collée, le son
            // continuait). Voir [HeldFrame].
            if (HeldFrame.shouldHide(
                    holdVisible = holdView.visibility == View.VISIBLE,
                    framesSinceShown = renderedFrames.get() - framesWhenHeldShown,
                )
            ) {
                hideHeldFrame()
                emit("holdFrame", false)
            }
            sendDurationIfChanged()
            if (!released) handler.postDelayed(this, 500)
        }
    }

    /** Compteur de trames au moment où la copie a été affichée. */
    private var framesWhenHeldShown = 0

    /**
     * Toutes les 2 s : image noire (décodeur prêt, aucune trame) ou image
     * figée (plus de trame alors que ça joue). Un chargement en cours
     * ne compte pas. Un seul basculement à la fois.
     */
    private val pictureWatch = object : Runnable {
        override fun run() {
            if (!released) {
                considerPictureFallback()
                handler.postDelayed(this, 2_000)
            }
        }
    }

    /** Envoie un événement à Dart, sauf si le lecteur est déjà libéré. */
    private fun emit(method: String, args: Any?) {
        if (released) return
        channel.invokeMethod(method, args)
    }

    /** Durée totale (ms) envoyée UNE fois quand elle est connue / change. */
    private fun sendDurationIfChanged() {
        val d = player.duration
        if (d != C.TIME_UNSET && d > 0 && d != lastSentDuration) {
            lastSentDuration = d
            emit("duration", d)
        }
    }

    /** Mesure passive : aucune modification du flux, des pistes ou du rendu. */
    private fun sampleVideoCadence() {
        if (!player.isPlaying || player.playbackState != Player.STATE_READY ||
            !AppForeground.allowsReopen()
        ) {
            resetVideoCadence()
            return
        }
        val now = SystemClock.elapsedRealtime()
        if (now >= lastVideoCadencePollMs &&
            now - lastVideoCadencePollMs < VideoCadenceWindow.MIN_WINDOW_MS
        ) return
        lastVideoCadencePollMs = now
        val counters = player.videoDecoderCounters
        if (counters == null) {
            resetVideoCadence()
            return
        }
        // Barrière mémoire prescrite par Media3 : le fil de lecture écrit
        // les compteurs, le fil principal ne doit pas lire un état périmé.
        counters.ensureUpdated()
        val sample = videoCadenceWindow.sample(
            counters = counters,
            nowMs = now,
            rendered = counters.renderedOutputBufferCount.toLong(),
            dropped = counters.droppedBufferCount.toLong(),
            playing = true,
        )
        if (sample == null) {
            if (videoCadencePublished) emit("videoCadence", null)
            videoCadencePublished = false
            return
        }
        videoCadencePublished = true
        // Sortie du décodeur seulement. Les pertes éventuelles dans le GL,
        // le compositeur Android ou la dalle ne sont pas mesurées ici.
        emit("videoCadence", mapOf(
            "renderedFrames" to sample.renderedFrames,
            "droppedFrames" to sample.droppedFrames,
            "windowMs" to sample.windowMs,
        ))
    }

    private fun resetVideoCadence() {
        videoCadenceWindow.reset()
        lastVideoCadencePollMs = 0L
        if (videoCadencePublished) emit("videoCadence", null)
        videoCadencePublished = false
    }

    private fun observeGlOutputSize(outputFormat: Format) {
        val session = outputSizeSession.get() ?: return
        val size = VideoOutputMeasurement.fromGlFrame(
            session.glPipeline, outputFormat.sampleMimeType, outputFormat.width, outputFormat.height,
        ) ?: return
        val observed = ObservedOutputSize(session, size)
        // Une géométrie identique ne poste pas un callback UI à chaque image.
        if (postedOutputSize.getAndSet(observed) == observed) return
        handler.post {
            if (released || disposeStarted || suspended || castSuspended || !::player.isInitialized) return@post
            if (outputSizeSession.get() !== session || player !== session.owner ||
                sessions.generation != session.generation || currentUrl != session.url
            ) return@post
            emitMeasuredOutputSize(size, "gl_output")
        }
    }

    private fun emitMeasuredOutputSize(size: MeasuredVideoSize, origin: String) {
        if (size == lastReportedOutputSize && origin == lastReportedOutputOrigin) return
        lastReportedOutputSize = size
        lastReportedOutputOrigin = origin
        emit("videoSize", mapOf("width" to size.width, "height" to size.height, "origin" to origin))
    }

    private fun resetOutputSizeMeasurement() {
        outputSizeSession.set(null)
        postedOutputSize.set(null)
        lastReportedOutputSize = null
        lastReportedOutputOrigin = null
    }

    init {
        channel.setMethodCallHandler(this)

        // La SurfaceView ne doit PAS être focusable (sinon elle capte le D-pad
        // qui doit revenir au Focus Flutter) ; on garde l'écran allumé.
        surfaceView.isFocusable = false
        surfaceView.isFocusableInTouchMode = false
        surfaceView.keepScreenOn = true
        // OPAQUE : certaines puces (Amlogic & co.) laissent la surface
        // translucide et affichent un écran VERT à la place de la vidéo.
        // Opaque = le décodeur écrit des pixels réels, pas « du vide ».
        surfaceView.holder.addCallback(surfaceCallback)
        surfaceView.holder.setFormat(PixelFormat.OPAQUE)
        surfaceView.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ ->
            updateContrastSurfaceSize()
        }

        player = buildConfiguredPlayer()
        PlayerCensus.playerCreated()
        PlayerCensus.watchTracks(trackWatcher)
        // On NE retire PAS la surface au zap : la retirer fait un flash
        // noir. stop() rend le codec ; la surface, elle, reste. Le logo
        // Flutter couvre l'ancienne image jusqu'à la nouvelle trame.
        attachToSurface(player)
        playerKey = owners.register { silenceForHandoff() }

        handler.postDelayed(positionPump, 500)
        handler.postDelayed(pictureWatch, 2_000)
        handler.post { emitImageCaps() }
        watchOtherPlaybacks()
        // Home : l'activité coupe CE lecteur dans onPause, sans attendre
        // Flutter. On se retire à la destruction.
        foregroundId = AppForeground.watch(
            onBackground = { inBackground -> emit("appBackground", inBackground) },
            stop = { suspendForBackground() },
            resume = { resumeAfterForeground() },
        )
    }

    // ---- focus audio : demande, abandon, décision ----------------------------

    /**
     * Demande le focus pour nous (sauf si Media3 le gère : réglage de repli).
     * Déjà tenu : on ne redemande pas. API < 26 : l'ancienne méthode, les
     * mêmes codes (1 accordé, 0 refusé). La décision est [AudioFocusPolicy.onRequest].
     */
    private fun requestOwnFocus() {
        if (AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus)) return
        val am = audioManager ?: return
        // Déjà tenu : aucun second appel Android.
        if (!AudioFocusPolicy.onRequest(focusHeld, AudioFocusPolicy.REQUEST_GRANTED).asked) return
        val code = try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val attrs = android.media.AudioAttributes.Builder()
                    .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                    .setContentType(
                        if (clearVoiceEnabled) android.media.AudioAttributes.CONTENT_TYPE_SPEECH
                        else android.media.AudioAttributes.CONTENT_TYPE_MOVIE,
                    )
                    .build()
                val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                    .setAudioAttributes(attrs)
                    // Pas de pause automatique sur « baisse demandée » : on décide.
                    .setWillPauseWhenDucked(false)
                    .setAcceptsDelayedFocusGain(false)
                    .setOnAudioFocusChangeListener(focusListener, handler)
                    .build()
                focusRequest = req
                am.requestAudioFocus(req)
            } else {
                @Suppress("DEPRECATION")
                am.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
            }
        } catch (_: RuntimeException) {
            AudioFocusPolicy.REQUEST_FAILED
        }
        val plan = AudioFocusPolicy.onRequest(alreadyHeld = false, systemCode = code)
        focusHeld = plan.held
        // Accordé : on n'est plus en pause à cause d'une perte. Refusé :
        // on ne baisse pas le volume, on le dit, et la lecture part quand
        // même à plein volume (une chaîne muette serait pire).
        if (plan.held) pausedByFocus = false
        plan.line?.let { emit("audioDiag", it) }
    }

    private fun abandonOwnFocus() {
        if (!focusHeld) return
        focusHeld = false
        pausedByFocus = false
        val am = audioManager ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                focusRequest?.let { am.abandonAudioFocusRequest(it) }
            } else {
                @Suppress("DEPRECATION")
                am.abandonAudioFocus(focusListener)
            }
        } catch (_: RuntimeException) {
            // Un abandon raté ne doit pas bloquer la suite.
        }
        emit("audioDiag", "Focus audio : abandonné.")
    }

    /** Sur le fil principal. Applique [AudioFocusPolicy] et le dit à la boîte noire. */
    private fun onAudioFocusChange(change: Int) {
        if (released) return
        val d = AudioFocusPolicy.decide(change, pausedByFocus, player.isPlaying)
        pausedByFocus = d.pausedByFocus
        emit("audioDiag", d.line)
        when (d.action) {
            AudioFocusPolicy.Action.PAUSE -> try { player.pause() } catch (_: RuntimeException) {}
            AudioFocusPolicy.Action.RESUME -> try {
                // Dehors : un GAIN ne doit pas relancer le flux.
                if (refuseReopen()) return
                // Jamais 0,2 : le volume de lecture est 1, le silence de
                // passage (holdMute) reste 0 jusqu'à la nouvelle image.
                if (!reconnect.holdMute) {
                    player.volume = AudioHandoff.outputVolume(handoffMute = false, duckRequested = false)
                }
                player.play()
            } catch (_: RuntimeException) {}
            AudioFocusPolicy.Action.IGNORE, AudioFocusPolicy.Action.NONE -> Unit
        }
    }

    /**
     * Combien de lectures audio tournent sur la box en même temps que nous
     * (API 26+). Deux sons qui se battent = ce compteur à 2 pendant qu'on joue.
     * Une ligne par changement, jamais plus.
     */
    private fun watchOtherPlaybacks() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val am = audioManager ?: return
        val cb = object : AudioManager.AudioPlaybackCallback() {
            override fun onPlaybackConfigChanged(configs: MutableList<AudioPlaybackConfiguration>?) {
                val list = configs ?: return
                val next = list.map { c ->
                    val dev = routedOf(c)
                    Heard(
                        usage = c.audioAttributes.usage,
                        contentType = c.audioAttributes.contentType,
                        deviceType = dev.first,
                        deviceName = dev.second,
                        uid = playbackClientUid(c),
                    )
                }
                heard = next
                heardReady = true
                val owner = ownerNow()
                val line = "Annonces : Android en compte ${next.size}. " +
                    AudioRouteState.playbackPhrase(owner)
                if (line != lastPlaybackLine) {
                    lastPlaybackLine = line
                    handler.post {
                        if (released) return@post
                        emit("audioDiag", line)
                        // La fiche prend le compteur du moment, pas seulement la ligne.
                        if (diag.decoder != null || diag.outSampleRate > 0) sendAudioDiag()
                    }
                }
            }
        }
        try {
            am.registerAudioPlaybackCallback(cb, handler)
            playbackCallback = cb
        } catch (_: RuntimeException) {
            playbackCallback = null
        }
    }

    /**
     * UID du client de cette lecture. -1 si Android ne le dit pas
     * (avant Android 9, ou méthode absente du SDK de compilation).
     */
    private fun playbackClientUid(config: AudioPlaybackConfiguration): Int {
        if (Build.VERSION.SDK_INT < 28) return -1
        return try {
            val method = AudioPlaybackConfiguration::class.java.getMethod("getClientUid")
            method.invoke(config) as? Int ?: -1
        } catch (_: Exception) {
            // Android 16 bloque cette méthode cachée. -1 = on ne s'en sert pas.
            -1
        }
    }

    /** Sortie réelle de cette lecture. API 31+. (−1, "") si Android ne la dit pas. */
    private fun routedOf(config: AudioPlaybackConfiguration): Pair<Int, String> {
        if (Build.VERSION.SDK_INT < 31) return -1 to ""
        return try {
            val info = config.audioDeviceInfo ?: return -1 to ""
            info.type to AudioRouteState.safeName(info.productName?.toString())
        } catch (_: Throwable) {
            -1 to ""
        }
    }

    /**
     * Appareils qu'Android choisirait pour un son média « film »
     * (ou « parole » si voix claire). API 33+. Vide = pas lu.
     */
    private fun plannedTypes(): List<Int> {
        if (Build.VERSION.SDK_INT < 33) return emptyList()
        val am = audioManager ?: return emptyList()
        return try {
            val content = if (clearVoiceEnabled) {
                android.media.AudioAttributes.CONTENT_TYPE_SPEECH
            } else {
                android.media.AudioAttributes.CONTENT_TYPE_MOVIE
            }
            val attrs = android.media.AudioAttributes.Builder()
                .setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                .setContentType(content)
                .build()
            am.getAudioDevicesForAttributes(attrs).map { it.type }
        } catch (_: Throwable) {
            emptyList()
        }
    }

    private fun ownerNow(): AudioRouteState.Owner {
        val tracks = PlayerCensus.tracksAlive()
        if (!heardReady) return AudioRouteState.Owner.unknown(tracks)
        val real = heard.any { it.uid > 0 }
        val matches = if (real) heard.count { it.uid == Process.myUid() } else null
        return AudioRouteState.attribute(heard.size, matches, tracks)
    }

    /** Chiffres du chemin, lus maintenant. Ne change pas le mode Android. */
    private fun currentFacts(): AudioRouteState.Facts {
        val am = audioManager
        val mode = try {
            am?.mode ?: -1
        } catch (_: RuntimeException) {
            -1
        }
        val spk = try {
            am?.isSpeakerphoneOn ?: false
        } catch (_: RuntimeException) {
            false
        }
        val sco = try {
            am?.isBluetoothScoOn ?: false
        } catch (_: RuntimeException) {
            false
        }
        val primary = when {
            heard.size == 1 -> heard.first()
            else -> heard.firstOrNull { it.usage == android.media.AudioAttributes.USAGE_MEDIA }
                ?: heard.firstOrNull()
        }
        return AudioRouteState.Facts(
            mode = mode,
            speakerphone = spk,
            bluetoothSco = sco,
            routedType = primary?.deviceType ?: -1,
            routedName = primary?.deviceName ?: "",
            plannedTypes = plannedTypes(),
            usage = primary?.usage ?: -1,
            contentType = primary?.contentType ?: -1,
        )
    }

    private fun unwatchOtherPlaybacks() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val cb = playbackCallback ?: return
        playbackCallback = null
        try {
            audioManager?.unregisterAudioPlaybackCallback(cb)
        } catch (_: RuntimeException) {
        }
    }

    /**
     * Vrai = l'app est en arrière-plan et le nouveau comportement est actif.
     * Écrit une seule ligne [SON] pour tout le séjour dehors.
     */
    private fun refuseReopen(): Boolean {
        if (castSuspended) return true
        if (AppForeground.allowsReopen()) return false
        AppForeground.noteRefuse()?.let { emit("audioDiag", it) }
        return true
    }

    /**
     * Arrière-plan (Home, multitâche) : on ARRÊTE, on ne met pas en pause.
     * Une pause garde le décodeur, l'AudioTrack et le focus vivants pendant
     * que la box fait autre chose ; au retour, c'est ce qui sonnait faux.
     */
    private fun suspendForBackground() {
        if (released || suspended) return
        recordingTap?.end("source-changed")
        suspended = true
        if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
        silenceForHandoff()
        abandonOwnFocus()
        // Repli Flutter : la phrase d'avant. Nouveau chemin : la ligne [SON]
        // demandée quand l'arrêt part de l'activité (onPause / onStop).
        emit(
            "audioDiag",
            if (AppForeground.flutterOnly) {
                "Arrière-plan : lecture arrêtée, décodeur et sortie son rendus, focus rendu."
            } else {
                BackgroundGate.STOP_LINE
            },
        )
    }

    /**
     * Retour au premier plan. Le direct repart seul, un seul lecteur.
     * Film, enregistrement et son témoin : on ne relance pas tout seul
     * (le bouton OK appelle « play », qui rouvre à la position).
     */
    private fun resumeAfterForeground() {
        if (vodMode) return
        if (playerKey >= 0 && owners.owner != null && owners.owner != playerKey) return
        resumeFromBackground()
    }

    /** Retour au premier plan : on rouvre, comme un zap (direct au bord du direct). */
    private fun resumeFromBackground() {
        if (released || !suspended || castSuspended) return
        suspended = false
        if (currentUrl == null) return
        // Ligne d'avant, gardée. La suivante précise film (position) ou direct.
        emit("audioDiag", "Retour : chaîne rouverte proprement (nouveau décodeur, nouvelle sortie son).")
        val plan = AudioHandoff.resume(vodMode, lastKnownPos)
        emit("audioDiag", plan.line)
        if (holdView.visibility != View.VISIBLE) emit("buffering", true)
        openCurrent(plan.startPositionMs)
        armFfmpegReadyWatchdog()
    }

    /**
     * Construit un ExoPlayer. Relu quand on passe à FFmpeg vidéo (rare) :
     * les rendus sont figés à la construction. Le chemin matériel
     * (installFfmpegVideo = false) est celui de la v104.
     */
    private fun buildConfiguredPlayer(): ExoPlayer {
        // Tampons orientés DÉMARRAGE RAPIDE + fluidité. On lance la lecture dès
        // ~1 s de données (bufferForPlayback INCHANGÉ → ouverture/zapping rapide,
        // déjà plus véloce que le mobile), MAIS on approfondit le matelas
        // anti-coupure : base 5 s, jusqu'à 45 s d'avance (au lieu de 30 s) pour
        // mieux absorber un Wi-Fi qui faiblit (bar, box bas de gamme), façon
        // « démarre vite puis creuse le coussin » du lecteur mobile.
        // Plafond gardé MODÉRÉ (45 s, pas 60 s comme le mobile) car la TV tourne
        // sur les box les plus faibles (1 Go) et prioritizeTimeOverSizeThresholds
        // force le tampon en TEMPS : 45 s reste tenable, 60 s risquerait l'OOM
        // sur un flux 4K.
        //
        // ON NE TOUCHE PAS À CES CHIFFRES. Preuve (29/09/2026, v99–v101) :
        // passer la reprise après coupure de 2 s à 5 s, en même temps que
        // d'autres réglages, a laissé des chaînes bloquées sur le logo.
        // Le matelas anti-saccade reste celui qui est déjà en production.
        // setBackBuffer(0) est le défaut : on ne garde PAS les images déjà
        // jouées (mémoire, et une vieille image ne peut pas rester à l'écran).
        //
        // BOX À FAIBLE MÉMOIRE (≤ 1 Go, ex. Fire TV AFTSS 899 Mo) : plafond EN
        // OCTETS en plus des durées ci-dessus, qui restent identiques. Les 5 s
        // de démarrage passent toujours (priorité au temps) ; au-delà, le
        // chargement s'arrête à 45 s OU 32 Mio. Box plus grosses : inchangé.
        // Voir logic/LowRamBuffer.kt et LowRamBufferTest.
        val loadControlBuilder = DefaultLoadControl.Builder()
            .setBufferDurationsMs(
                5_000,
                45_000,
                ReconnectPlan.BUFFER_FOR_PLAYBACK_MS,
                2_000,
            )
            .setPrioritizeTimeOverSizeThresholds(true)
            .setBackBuffer(0, false)
        lowRamTargetBufferBytes()?.let { loadControlBuilder.setTargetBufferBytes(it) }
        val loadControl = loadControlBuilder.build()

        // DÉCODEUR VIDÉO. Matériel d'abord (MediaCodec Android, le plus
        // compatible sur les box), repli vers le décodeur suivant SEULEMENT
        // si l'init du premier échoue. On ne choisit pas un codec à la main :
        // en écarter un peut laisser une chaîne sans aucun décodeur capable
        // (logo infini). Pas de file asynchrone forcée : cet interrupteur
        // Media3 s'applique aussi au décodeur AUDIO.
        //
        // Joining = 0 : quand le HLS change de résolution, on ne demande PAS
        // au décodeur de « continuer sans coupure » pendant 5 s (le défaut).
        // Sur les puces bas de gamme cette attente se voit comme une image
        // FIGÉE. On recrée le décodeur tout de suite (un flash très court,
        // puis l'image repart). Un flux à une seule qualité (.ts classique)
        // ne change jamais de format : ce réglage ne le ralentit pas.
        //
        // SON : un 2e moteur audio, FFmpeg, placé APRÈS celui de la box. Media3
        // prend le premier moteur qui sait lire la piste : la box garde tout ce
        // qu'elle fait bien (dont le passthrough AC-3 vers l'ampli), FFmpeg prend
        // ce qu'elle ne sait pas lire. On l'ajoute nous-mêmes (et pas par le mode
        // « extension » qui passerait AUSSI par la vidéo) pour que R8 ne le
        // retire jamais, et pour que la vidéo reste sur MediaCodec.
        // FILM « DOLBY VISION + HDR10+ » : sur les clés Amazon MT8696 le
        // décodeur reçoit les deux jeux de réglages et l'écran reste d'une
        // seule couleur, le son continue. Le rendu vidéo retire ce qu'il
        // faut avant le décodeur (voir logic/HybridHdr.kt). Ailleurs il ne
        // lit rien : même chemin qu'avant, octet pour octet.
        val hybridScope = HybridHdr.scope(
            Build.MANUFACTURER,
            Build.MODEL,
            Build.HARDWARE,
            Build.BOARD,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) Build.SOC_MODEL else null,
        )
        // Appelé depuis le fil de lecture : le canal Flutter exige le fil
        // principal. [emit] ne parle plus après release.
        val hybridReport: (String) -> Unit = { line ->
            handler.post { emit("videoDiag", line) }
        }
        val renderersFactory = object : TvVideoRenderersFactory(
            appContext,
            installFfmpegVideo,
            hybridScope,
            "${Build.MANUFACTURER} ${Build.MODEL}",
            hybridReport,
        ) {
            override fun buildAudioRenderers(
                context: Context,
                extensionRendererMode: Int,
                mediaCodecSelector: MediaCodecSelector,
                enableDecoderFallback: Boolean,
                audioSink: AudioSink,
                eventHandler: Handler,
                eventListener: AudioRendererEventListener,
                out: ArrayList<Renderer>,
            ) {
                super.buildAudioRenderers(
                    context, extensionRendererMode, mediaCodecSelector,
                    enableDecoderFallback, audioSink, eventHandler, eventListener, out,
                )
                if (ffmpegReady) {
                    out.add(FfmpegAudioRenderer(eventHandler, eventListener, audioSink))
                }
            }

            override fun buildAudioSink(
                context: Context,
                enableFloatOutput: Boolean,
                enableAudioTrackPlaybackParams: Boolean,
            ): AudioSink {
                // Tampon de sortie un peu plus grand (craquements), pas le
                // tampon réseau. Float coupé : certaines box crachent le PCM
                // flottant. Vitesse AudioTrack coupée : on joue à 1,0.
                val base = DefaultAudioSink.AudioTrackBufferSizeProvider.DEFAULT
                return DefaultAudioSink.Builder(appContext)
                    .setEnableFloatOutput(false)
                    .setEnableAudioTrackPlaybackParams(false)
                    // Sondes inactives tant que le réglage est coupé (NOT_SET).
                    // Voix claire coupée, silences non sautés, vitesse 1 :
                    // aucun processeur actif. Le son par défaut ne change pas.
                    .setAudioProcessorChain(audioChain)
                    .setAudioTrackBufferSizeProvider { min, encoding, mode, frame, rate, bitrate, speed ->
                        val minBytes = base.getBufferSizeInBytes(
                            min, encoding, mode, frame, rate, bitrate, speed,
                        )
                        AudioTrackBuffer.sized(minBytes, frame)
                    }
                    .build()
            }
        }
            .setEnableDecoderFallback(true)
            .setAllowedVideoJoiningTimeMs(0)
            .setEnableAudioFloatOutput(false)
            .setEnableAudioTrackPlaybackParams(false)
            // AAC → on « cache » le décodeur AAC de la box pour que FFmpeg le
            // lise (HE-AAC complet : aigus + stéréo). Tout le reste (vidéo, AC-3,
            // DTS…) passe par la liste normale. Si FFmpeg n'a pas pu se charger,
            // ou si le repli session est armé, rien ne change : la box garde son
            // décodeur AAC.
            // Le drapeau [forceBoxAacDecoder] est relu À CHAQUE appel : Media3
            // redemande la liste à chaque sélection de pistes (donc à chaque
            // re-prepare), il n'y a pas de copie figée au moment du build.
            .setMediaCodecSelector { mimeType, requiresSecure, requiresTunneling ->
                val all = MediaCodecSelector.DEFAULT.getDecoderInfos(
                    mimeType, requiresSecure, requiresTunneling,
                )
                if (mimeType.startsWith("video/")) {
                    // Matériel d'abord, sauf repli / option logiciel. On ne
                    // retire aucun codec : une liste sans logiciel reste
                    // celle de la box.
                    val ordered = CodecOrder.order(
                        all.map { NamedCodec(it.name) },
                        preferSoftwareVideo,
                    )
                    ordered.mapNotNull { want -> all.firstOrNull { it.name == want.name } }
                } else if (preferFfmpegFor(mimeType)) {
                    emptyList<MediaCodecInfo>()
                } else {
                    all
                }
            }

        // Direct HLS : Media3 fait varier la vitesse (0,97–1,03) pour tenir la
        // latence ; l'étirement du son qui en résulte s'entend. On la fige à 1,0
        // (l'IPTV n'a pas besoin d'une latence au dixième de seconde).
        val liveSpeed = DefaultLivePlaybackSpeedControl.Builder()
            .setFallbackMinPlaybackSpeed(1f)
            .setFallbackMaxPlaybackSpeed(1f)
            .build()

        // « film » par défaut. « voix claire » passe en SPEECH le temps
        // de la lecture (le téléviseur peut alors appliquer son propre
        // renfort de dialogue). Le focus audio est VRAI : un second
        // lecteur, ou une autre app, ne se mélange plus au nôtre.
        // L'aperçu est coupé explicitement avant le plein écran (bail),
        // donc il ne reprend pas le focus par-dessus la chaîne.
        val audioAttributes = movieAudioAttributes()

        // User-Agent type lecteur connu + redirections cross-protocole : des
        // panels Xtream ne servent le vrai flux qu'aux signatures connues.
        val httpFactory = DefaultHttpDataSource.Factory()
            .setUserAgent("VLC/3.0.20 LibVLC/3.0.20")
            .setAllowCrossProtocolRedirects(true)
            .setKeepPostFor302Redirects(true)
            .setConnectTimeoutMs(15_000)
            .setReadTimeoutMs(15_000)

        // DefaultDataSource délègue le http(s) au httpFactory ci-dessus (donc
        // MÊME User-Agent / redirections pour le DIRECT) MAIS sait AUSSI ouvrir
        // les sources LOCALES (file://, content://). Indispensable pour LIRE un
        // enregistrement .ts DANS l'app : avant, la lecture était déléguée à un
        // lecteur externe (open_filex) qui, sur cette box, tombait sur la Galerie
        // → FATAL EXCEPTION (gallery3d) qui tuait l'app. Le direct reste 100 %
        // inchangé (http passe toujours par le même httpFactory).
        val dataSourceFactory = DefaultDataSource.Factory(appContext, httpFactory)

        // Politique de ré-essai réseau AGRESSIVE : on retente beaucoup avant
        // d'abandonner un chargement (le direct IPTV coupe souvent brièvement).
        val mediaSourceFactory = DefaultMediaSourceFactory(dataSourceFactory, ZunoExtractorsFactory())
            .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6))

        // QUALITÉ HLS (plusieurs débits dans la même chaîne). On part des
        // défauts Media3 (montée après 10 s de réserve, descente seulement
        // si le matelas tombe sous 25 s, 70 % du débit mesuré). On change
        // UNE chose : on ne JETTE jamais les images déjà en mémoire pour
        // monter plus vite (max largeur/hauteur à jeter = 0). Les jeter
        // faisait un trou noir au moment du changement de résolution.
        //
        // Ce qu'on ne fait PAS (ça a bloqué des chaînes, v99) :
        //   • aucun plafond de débit ou de taille « ou rien » ;
        //   • si aucune qualité ne « rentre » dans l'écran, on joue QUAND
        //     MÊME la piste (exceed = true) — une chaîne 4K sur une TV
        //     1080p doit démarrer, pas rester sur le logo ;
        //   • pas de tunneling audio/vidéo (écran noir fréquent sur ces box) ;
        //   • un changement de qualité non « sans couture » est autorisé :
        //     mieux vaut un bref raccord qu'une image qui ne bouge plus.
        // Un flux à UNE piste (.ts) ignore tout ça : une seule qualité.
        val trackSelector = DefaultTrackSelector(
            appContext,
            AdaptiveTrackSelection.Factory(
                /* minDurationForQualityIncreaseMs = */ 10_000,
                /* maxDurationForQualityDecreaseMs = */ 25_000,
                /* minDurationToRetainAfterDiscardMs = */ 25_000,
                /* maxWidthToDiscard = */ 0,
                /* maxHeightToDiscard = */ 0,
                /* bandwidthFraction = */ 0.7f,
            ),
        )
        trackSelector.setParameters(
            trackSelector.buildUponParameters()
                .setExceedVideoConstraintsIfNecessary(true)
                .setExceedRendererCapabilitiesIfNecessary(true)
                .setAllowVideoNonSeamlessAdaptiveness(true)
                // Un flux qui change de codec vidéo (H.264 → HEVC) ne doit
                // pas rester figé : on autorise le changement. On ne force
                // pas un décodeur à la main (en écarter un a déjà laissé
                // des chaînes sans image).
                .setAllowVideoMixedMimeTypeAdaptiveness(true)
                // La voix « principale », pas le commentaire, quand le
                // flux a mis le drapeau. Sinon le choix fin est dans
                // [SpokenTrackChoice], au moment où les pistes arrivent.
                .setPreferredAudioRoleFlags(C.ROLE_FLAG_MAIN)
                .setTunnelingEnabled(false)
                .build(),
        )

        return ExoPlayer.Builder(appContext, renderersFactory)
            .setTrackSelector(trackSelector)
            .setLoadControl(loadControl)
            .setMediaSourceFactory(if (recordingTap == null) mediaSourceFactory else
                object : MediaSource.Factory by mediaSourceFactory {
                    override fun createMediaSource(mediaItem: MediaItem): MediaSource =
                        forRecording(mediaSourceFactory.createMediaSource(mediaItem))
                }
            )
            .setLivePlaybackSpeedControl(liveSpeed)
            // Focus audio : Zuno le gère lui-même (false), sauf réglage de repli.
            // Relu à chaque ouverture dans openCurrent.
            .setAudioAttributes(
                audioAttributes,
                /* handleAudioFocus = */ AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus),
            )
            // OFF : ne pas demander à la TV de changer de fréquence HDMI
            // (50 Hz ↔ 60 Hz). Sur beaucoup de box ce changement coupe
            // l'image (écran noir de une à plusieurs secondes) et décale
            // l'image par rapport au son. Le décodeur, lui, continue de
            // jeter les images en retard : le son reste le chef d'orchestre,
            // sans qu'on touche au décodeur audio.
            .setVideoChangeFrameRateStrategy(C.VIDEO_CHANGE_FRAME_RATE_STRATEGY_OFF)
            .setHandleAudioBecomingNoisy(true)
            .build()
    }

    /** Profil audio : film, ou parole si la voix claire est allumée. */
    private fun movieAudioAttributes(): AudioAttributes {
        val type = if (clearVoiceEnabled) {
            C.AUDIO_CONTENT_TYPE_SPEECH
        } else {
            C.AUDIO_CONTENT_TYPE_MOVIE
        }
        return AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(type)
            .build()
    }

    /**
     * AAC et MP2 passent par FFmpeg quand il sait les lire. AC-3, E-AC-3
     * et DTS restent sur le décodeur de la box (passthrough HDMI). Le MP2
     * des flux MPEG-TS est souvent mal décodé par les puces bon marché
     * (craquements) ; FFmpeg est le décodeur de référence, avec le même
     * repli « retour à la box » que l'AAC si ça bloque.
     */
    /** Plafond d'octets du tampon réseau, ou null (box > 1 Go : défaut Media3). */
    private fun lowRamTargetBufferBytes(): Int? = try {
        val am = appContext.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        val info = ActivityManager.MemoryInfo()
        am?.getMemoryInfo(info)
        LowRamBuffer.targetBytes(info.totalMem, am?.isLowRamDevice == true)
    } catch (_: Throwable) {
        null // jamais d'échec de lecture à cause d'une mesure mémoire
    }

    private fun preferFfmpegFor(mimeType: String): Boolean {
        if (!ffmpegReady) return false
        if (mimeType == MimeTypes.AUDIO_AAC) {
            // Défaut : FFmpeg, comme la v106. Le réglage « décodeur de la box »
            // est le seul cas où la liste MediaCodec AAC n'est pas vidée.
            return AudioFixes.ffmpegForAac(
                preferPlatform = AudioFixes.preferPlatformAac,
                gaveUpToFfmpeg = platformAacGaveUp,
                forceBox = forceBoxAacDecoder,
                ffmpegReady = true,
                ffmpegSupports = ffmpegAac,
            )
        }
        if (forceBoxAacDecoder) return false
        return when (mimeType) {
            MimeTypes.AUDIO_MPEG_L2 -> ffmpegMp2
            else -> false
        }
    }

    override fun getView(): View = root

    // ---- Dart → natif -------------------------------------------------------

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "startRecording" -> {
                val path = call.arguments as? String
                val tap = recordingTap
                if (tap == null || path == null || released || disposeStarted ||
                    suspended || castSuspended || vodMode) result.success("failed")
                else tap.start(player, path) { result.success(it) }
            }
            "stopRecording" -> recordingTap?.stop { result.success(it) } ?: result.success(0L)
            "setUrl" -> {
                // L'accusé part APRÈS le silence (volume 0 + stop), dans
                // [openCurrent]. Les événements déjà dans le canal (ancienne
                // chaîne) arrivent avant l'ack : Dart les ignore. Un
                // événement né après le silence porte un horodatage neuf.
                val epoch = call.argument<Number>("epoch")?.toInt()
                dartEpoch = epoch
                val url = call.argument<String>("url")
                if (url.isNullOrEmpty()) {
                    result.error("no_url", "setUrl appelé sans url", null)
                    return
                }
                // Même une URL reçue pendant Home/Cast annule l'attente de
                // l'ancien film. Son callback tardif ne doit rien préparer.
                if (waitForSurface) {
                    prepareQueued = false
                    surfaceWaitToken++
                }
                waitForSurface = call.argument<Boolean>("waitForSurface") == true &&
                    call.argument<Boolean>("vod") == true
                // Le choix voyage AVEC l'URL (y compris avant attachement,
                // Home et Cast). Un argument malformé ne permet jamais une
                // connexion directe à la place du relais demandé.
                currentHttpProxy = PlaybackProxyRoute.forMedia(
                    PlaybackProxyRoute.fromWire(call.argument<Any?>("httpProxy")), url,
                )
                if (url != currentUrl) {
                    recordingTap?.end("source-changed")
                    // Tant que le nouveau format n'est pas identifié, aucun
                    // réseau neuronal ne touche les pixels de cette source.
                    aiSourceKnown = false
                    aiHdrOrDrm = true
                    contentFps = 0f
                    // Un numéro de groupe appartient à UNE source. On efface
                    // les choix explicites au vrai zap, jamais à une simple
                    // reprise technique du même film/de la même chaîne.
                    player.trackSelectionParameters = player.trackSelectionParameters
                        .buildUpon().clearOverrides().build()
                    // Même si Home/Cast retarde l'ouverture : un autre flux
                    // a droit au contraste par défaut. Le rendu sera aligné
                    // juste avant sa prochaine ouverture au premier plan.
                    contrastBypassReason = null
                    contrastFallbackPosted = false
                }
                // Garder aussi les langues quand le Cast ou Home retarde
                // l'ouverture. Ce réglage ne prépare aucun flux. Une seule
                // définition, appelée après restorePreferredEngine en lecture
                // normale : ce dernier peut reconstruire le lecteur.
                fun applyPreferredTracks() {
                    prefAudio = call.argument<String>("preferredAudio")
                    val prefText = call.argument<String>("preferredText")
                    if (prefAudio != null || prefText != null) {
                        val b = player.trackSelectionParameters.buildUpon()
                        if (prefAudio != null) b.setPreferredAudioLanguage(prefAudio)
                        if (prefText != null) b.setPreferredTextLanguage(prefText)
                        player.trackSelectionParameters = b.build()
                    }
                }
                // Dehors : on garde l'adresse pour le retour, sans prepare.
                // Un essai déjà armé est annulé, sinon il rouvrirait le flux.
                if (castSuspended || !AppForeground.allowsReopen()) {
                    cancelRetry()
                    applyPreferredTracks()
                    currentUrl = url
                    vodMode = call.argument<Boolean>("vod") ?: false
                    val startMs = (call.argument<Number>("startMs"))?.toLong() ?: 0L
                    lastKnownPos = startMs
                    suspended = true
                    refuseReopen()
                    result.success(null)
                    return
                }
                cancelRetry()
                // Budget remis à zéro SEULEMENT pour une autre adresse.
                // La même adresse (gel, coupure) garde le compteur : après
                // 8 essais on prévient Dart, on ne boucle pas sans fin.
                // On annule aussi l'attente en cours : Dart ré-ouvre, le
                // délai natif ne doit pas préparer une seconde fois.
                if (url != currentUrl) {
                    reconnect.onDifferentUrl()
                    discardHeldFrame()
                    sawFrame = false
                    videoDiagSource = null
                    videoDiagDecoder = null
                    videoDiagLast = null
                } else {
                    reconnect.onExternalReopen()
                }
                behindLiveCount = 0
                currentUrl = url
                vodMode = call.argument<Boolean>("vod") ?: false
                val startMs = (call.argument<Number>("startMs"))?.toLong() ?: 0L
                lastKnownPos = startMs
                lastSentDuration = -1L
                // Nouveau flux : on ne sait pas encore quel décodeur audio
                // va être créé. Le délai de 8 s ne doit pas hériter du « ffmpeg »
                // de la chaîne précédente.
                ffmpegAudioActive = false
                audioChosenForSession = false
                videoChosenForSession = false
                // Nouvelle demande Dart : on repart du moteur choisi, pas
                // du repli de la chaîne d'avant. Le repli automatique, lui,
                // n'appelle pas setUrl : il garde le moteur qui vient de
                // prendre le relais.
                triedEngines.clear()
                videoGaveUp = false
                restorePreferredEngine()
                // Recensement : numéro du zap et « déjà vue ». Aucune URL
                // gardée, seulement son hachage.
                val zapNo = PlayerCensus.onZap(AacRoute.key(url))
                emit("audioDiag", "Zap : n°$zapNo.")
                // Repli AAC → box PAR CHAÎNE : seule une chaîne où FFmpeg a
                // vraiment échoué repasse par la box. « FFmpeg : réessayer »
                // efface d'abord sa mémoire. Le filet des 8 s reste armé plus bas.
                boxFailure = AacRoute.decideForOpen(url, AudioFixes.keepFfmpeg)
                forceBoxAacDecoder = boxFailure != null
                boxFailure?.let { f ->
                    emit(
                        "audioDiag",
                        "Repli : cette chaîne est jouée par le décodeur AAC de la box " +
                            "(${f.reason.label} au zap n°${f.zap} ; zap en cours n°$zapNo).",
                    )
                }
                // Nouvel essai : le repli « box échouée → FFmpeg » ne suit
                // pas la chaîne d'avant.
                platformAacGaveUp = false
                // Diagnostic du son : nouvelle chaîne, compteurs à zéro.
                diag = AudioSnapshot(clearVoice = clearVoiceEnabled)
                diagLastUnderrunSentMs = 0L
                lastDiagText = null
                // Langue audio / sous-titres préférée (langue de l'app) : si le
                // film propose la piste, ExoPlayer la choisit d'office.
                applyPreferredTracks()
                openCurrent(if (vodMode && startMs > 0L) startMs else null)
                // 8 s pour que FFmpeg prouve qu'il sait lire CE flux. Sinon on
                // revient à la box (voir [armFfmpegReadyWatchdog]).
                if (currentHttpProxy !== PlaybackProxyRoute.Invalid) armFfmpegReadyWatchdog()
                result.success(null)
            }
            "silence" -> {
                // Un autre lecteur a pris le son. On se tait et on invalide
                // la session : un retry déjà posté ne doit pas relancer.
                silenceForHandoff()
                result.success(null)
            }
            "setEngine" -> {
                // Choix manuel. « ffmpeg » sans décodeur vidéo ne rouvre
                // pas la chaîne : on le dit, et on reste où on est.
                val requested = VideoEngine.fromWire(call.arguments as? String)
                if (requested == VideoEngine.FFMPEG && !ffmpegVideoReady) {
                    emitEngine(rejected = "ffmpeg")
                    result.success(null)
                    return
                }
                preferredEngine = requested
                triedEngines.clear()
                videoGaveUp = false
                applyEngine(requested, reopen = currentUrl != null)
                result.success(null)
            }
            "setFrameRateMatch" -> {
                frameRateMatchEnabled = call.arguments == true
                if (!frameRateMatchEnabled) {
                    clearFrameRateMode()
                } else if (contentFps > 0f) {
                    applyFrameRate(contentFps)
                }
                result.success(null)
            }
            "setContrast" -> {
                contrastRequested = call.arguments == true
                // Le shader relit cette valeur pour chaque image. Ne pas
                // réenregistrer le flux GL lors d'un simple ON/OFF.
                contrastEffect.setEnabled(contrastRequested, contrastAvailable())
                // Le graphe GL n'existe que contraste allumé : l'ajouter ou
                // le retirer demande un nouveau lecteur. openCurrent le
                // reconstruit. Sans chaîne ouverte (appel d'avant setUrl),
                // la prochaine ouverture s'en charge.
                if (contrastPipelineInstalled != useContrastPipeline(installFfmpegVideo)) {
                    reopenForContrastPipeline()
                }
                emitImageCaps()
                result.success(contrastApplied())
            }
            "setClearVoice" -> {
                val on = call.arguments == true
                if (on == clearVoiceEnabled) {
                    result.success(null)
                    return
                }
                clearVoiceEnabled = on
                clearVoiceProcessor.enabled = on
                // Le processeur n'est relu qu'à la prochaine configuration
                // du sink. Si une chaîne joue, on la rouvre (même URL) pour
                // que le choix prenne effet. Sinon, le prochain zap suffit.
                if (!released && currentUrl != null &&
                    player.playbackState != Player.STATE_IDLE
                ) {
                    if (vodMode && player.currentPosition > 0) {
                        lastKnownPos = player.currentPosition
                    }
                    openCurrent(if (vodMode) lastKnownPos else null)
                } else if (!released) {
                    player.setAudioAttributes(
                        movieAudioAttributes(),
                        AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus),
                    )
                }
                result.success(null)
            }
            "setAndroidFocus" -> {
                // Repli : vrai = Media3 reprend le focus (avec sa baisse à 20 %).
                // Pris en compte à la prochaine ouverture.
                AudioFixes.androidFocus = call.arguments == true
                result.success(null)
            }
            "suspendForCast" -> {
                castSuspended = true
                cancelRetry()
                suspendForBackground()
                result.success(null)
            }
            "resumeAfterCast" -> {
                castSuspended = false
                if (!refuseReopen()) resumeFromBackground()
                result.success(null)
            }
            "suspend" -> {
                // Flutter « paused » en retard, alors qu'on est déjà revenu :
                // ne pas recouper une chaîne que l'activité vient de rouvrir.
                // Repli (flutterOnly) : ce message reste le seul arrêt.
                if (!AppForeground.flutterOnly && AppForeground.allowsReopen()) {
                    result.success(null)
                    return
                }
                suspendForBackground()
                result.success(null)
            }
            "resume" -> {
                if (refuseReopen()) {
                    result.success(null)
                    return
                }
                resumeFromBackground()
                result.success(null)
            }
            "setAudioProbe" -> {
                val on = call.arguments == true
                val turningOn = on && !AudioFixes.probe
                AudioFixes.probe = on
                setProbeEnabled(AudioFixes.probe)
                // Coupé : on oublie le chiffre du passage précédent. Sinon
                // la fiche affiche encore 0,8 % alors que l'interrupteur est éteint.
                if (!AudioFixes.probe && !released) {
                    diag = diag.copy(
                        spectrum = null,
                        stages = emptyList(),
                        probeRequested = false,
                        probeInChain = false,
                        probeFrames = 0,
                        probeReject = null,
                    )
                    sendAudioDiag()
                } else if (ProbeAttach.shouldReopen(turningOn, probeIsPlaying())) {
                    // Media3 ne rappelle onConfigure que si on reconfigure
                    // le sink. Allumer le drapeau sur une chaîne déjà ouverte
                    // laissait la sonde en NOT_SET jusqu'au zap, et parfois
                    // même après (piste réutilisée, flush sans reconfigure).
                    emit(
                        "audioDiag",
                        "Sonde : allumée. On rouvre la chaîne pour la brancher, sans changer les échantillons.",
                    )
                    if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
                    openCurrent(if (vodMode) lastKnownPos else null)
                } else if (turningOn && !released) {
                    emit(
                        "audioDiag",
                        "Sonde : allumée. Branchée à la prochaine ouverture, sans changer les échantillons.",
                    )
                }
                result.success(null)
            }
            "setKeepFfmpeg" -> {
                // Pris en compte au prochain setUrl (forceBoxAfterOpen).
                // On ne rouvre pas la chaîne tout seul.
                AudioFixes.keepFfmpeg = call.arguments == true
                result.success(null)
            }
            "setPreferPlatformAac" -> {
                // Pris en compte au prochain setUrl. On ne rouvre pas.
                AudioFixes.preferPlatformAac = call.arguments == true
                result.success(null)
            }
            "setImmediateHandoff" -> {
                // Repli du passage « un seul AudioTrack » : vrai = on n'attend
                // pas le rendu (ancien comportement, deux pistes possibles).
                // Pris en compte au prochain zap. On ne rouvre pas.
                AudioFixes.immediateHandoff = call.arguments == true
                result.success(null)
            }
            "setOutput48k" -> {
                // Essai : l'app rééchantillonne à 48 kHz avant l'AudioTrack.
                // Pris en compte à la configuration suivante du sink : si une
                // chaîne joue, on la rouvre (même mécanisme que la sonde).
                val on = call.arguments == true
                val changed = on != AudioFixes.output48k
                AudioFixes.output48k = on
                audioChain.setOutputSampleRateHz(AudioFixes.outputSampleRate(on))
                if (changed && !released) {
                    emit(
                        "audioDiag",
                        if (on) "Sortie : essai 48 kHz allumé (rééchantillonnage dans l'app avant l'AudioTrack)."
                        else "Sortie : fréquence du flux (défaut).",
                    )
                    if (probeIsPlaying()) {
                        if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
                        openCurrent(if (vodMode) lastKnownPos else null)
                    }
                }
                result.success(null)
            }
            "setLegacyHoldFrame" -> {
                // Repli de la copie de dernière image : vrai = ancien
                // comportement (copie gardée même noire, retirée au signal).
                HeldFrame.legacy = call.arguments == true
                result.success(null)
            }
            "setHybridHdrOff" -> {
                // Repli du correctif « film Dolby Vision + HDR10+ » : vrai =
                // ancien comportement, le flux part tel quel au décodeur.
                // Lu à chaque ouverture de décodeur : pas de réouverture ici.
                HybridHdr.autoOff = call.arguments == true
                result.success(null)
            }
            "setHdrCompat" -> {
                // Réglage « Compatibilité HDR » : la personne demande de
                // retirer Dolby Vision et HDR10+ du flux, sur cette box.
                // Pris en compte au prochain film ou à la prochaine chaîne.
                HybridHdr.manual = call.arguments == true
                result.success(null)
            }
            "setBackgroundFlutterOnly" -> {
                // Vrai = ancien chemin (Flutter seul). Faux = arrêt dans onPause.
                AppForeground.flutterOnly = call.arguments == true
                result.success(null)
            }
            "setSessionWideFallback" -> {
                // Interrupteur de repli du correctif « repli par chaîne » :
                // vrai = ancien comportement (une panne → la box partout).
                // Pris en compte au prochain setUrl. On ne rouvre pas.
                AacRoute.sessionWide = call.arguments == true
                result.success(null)
            }
            "dispose" -> {
                // Dart attend la réponse : on ne la donne qu'une fois
                // l'AudioTrack vraiment rendu (ou le délai dépassé). Sinon
                // le plein écran en créerait un second par-dessus.
                beginDispose(result)
            }
            "returnToLiveDefaultIfBehind" -> {
                val timeline = player.currentTimeline
                val index = player.currentMediaItemIndex
                if (call.arguments == dartEpoch && !released && !disposeStarted &&
                    !suspended && !castSuspended && !pausedByFocus && !vodMode &&
                    AppForeground.allowsReopen() && player.isPlaying &&
                    player.currentMediaItem?.localConfiguration?.tag == sessions.generation &&
                    index in 0 until timeline.windowCount) {
                    val window = timeline.getWindow(index, Timeline.Window())
                    val anchor = window.defaultPositionMs
                    // Le point recommandé peut se trouver plusieurs segments
                    // derrière le bord absolu. Respecter ce choix du manifeste.
                    if (window.isLive && window.isDynamic && window.isSeekable &&
                        anchor != C.TIME_UNSET && anchor - player.currentPosition >= 8_000L) {
                        player.seekToDefaultPosition()
                    }
                }
                result.success(null)
            }
            "seekTo" -> {
                val ms = (call.argument<Number>("ms"))?.toLong() ?: 0L
                val dur = player.duration
                val target = if (dur != C.TIME_UNSET && dur > 0) ms.coerceIn(0L, dur) else ms.coerceAtLeast(0L)
                player.seekTo(target)
                lastKnownPos = target
                emit("position", target)
                result.success(null)
            }
            "selectTrack" -> {
                // Choix explicite. On ne le réécrase pas au prochain
                // onTracksChanged de cette session.
                audioChosenForSession = true
                // Choix explicite d'une piste audio ou de sous-titres.
                val group = call.argument<Int>("group") ?: -1
                val index = call.argument<Int>("index") ?: -1
                val groups = player.currentTracks.groups
                if (group < 0 || group >= groups.size) {
                    result.error("bad_track", "groupe inconnu", null)
                    return
                }
                val g = groups[group]
                if (index < 0 || index >= g.length) {
                    result.error("bad_track", "piste inconnue", null)
                    return
                }
                if (g.type == C.TRACK_TYPE_VIDEO) {
                    videoChosenForSession = true
                    resetLiveReserve()
                }
                player.trackSelectionParameters = player.trackSelectionParameters
                    .buildUpon()
                    .setTrackTypeDisabled(g.type, false)
                    .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, index))
                    .build()
                result.success(null)
            }
            "disableText" -> {
                // « Sous-titres : désactivés ».
                player.trackSelectionParameters = player.trackSelectionParameters
                    .buildUpon()
                    .clearOverridesOfType(C.TRACK_TYPE_TEXT)
                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                    .build()
                emit("cues", "")
                result.success(null)
            }
            "play" -> {
                if (refuseReopen()) {
                    result.success(null)
                    return
                }
                // Un lecteur déjà coupé par un autre ne reprend pas le son
                // (sinon le retour au premier plan relancerait l'ancienne chaîne).
                if (playerKey >= 0 && owners.owner != null && owners.owner != playerKey) {
                    result.success(null)
                    return
                }
                // Lecture arrêtée pour l'arrière-plan : « play » rouvre
                // (film : à sa position). Un simple play() sur un lecteur
                // vidé ne ferait rien.
                if (suspended) {
                    resumeFromBackground()
                    result.success(null)
                    return
                }
                // Pendant une reconnexion le volume reste à 0 : le remettre
                // ici ferait ressortir l'ancien tampon. La nouvelle session
                // le remonte toute seule (unmuteIfThisSession).
                pausedByFocus = false
                preparePlayRequested = true
                requestOwnFocus()
                if (!reconnect.holdMute && !pausedByFocus) {
                    player.volume = AudioHandoff.VOLUME_FULL
                }
                player.play()
                result.success(null)
            }
            "pause" -> {
                pausedByFocus = false
                preparePlayRequested = false
                player.pause()
                result.success(null)
            }
            else -> result.notImplemented()
        }
    }

    // ---- natif → Dart (AnalyticsListener) ----------------------------------
    //
    // Chaque événement porte l'heure à laquelle il a été PRODUIT, pas
    // l'heure à laquelle on le reçoit. Un zap ou un silence note
    // [sessionOpenedAt] : tout ce qui est plus vieux est l'ancienne
    // chaîne (1re image figée, position, « je joue ») et on le jette.

    private fun fresh(eventTime: AnalyticsListener.EventTime): Boolean {
        if (released) return false
        return eventTime.realtimeMs >= sessionOpenedAt && sessionOpenedAt > 0L
    }

    override fun onPlaybackStateChanged(eventTime: AnalyticsListener.EventTime, state: Int) {
        if (!fresh(eventTime)) return
        when (state) {
            Player.STATE_BUFFERING -> emit("buffering", true)
            Player.STATE_READY -> {
                // On annule une ré-ouverture devenue inutile, MAIS on ne
                // remet pas le budget à zéro ici : « prêt » arrive parfois
                // une fraction de seconde avant un nouvel échec. Le budget
                // repart seulement quand l'image ou le son est vraiment là
                // (voir onRenderedFirstFrame / onIsPlayingChanged).
                // On n'annonce pas « plus en tampon » tant que la copie
                // de la dernière image couvre la surface : sinon Flutter
                // découvrirait le noir avant la nouvelle trame.
                cancelRetry()
                behindLiveCount = 0
                // FFmpeg (ou la box) a rendu cette chaîne prête : le filet
                // des 8 s n'a plus lieu de basculer le décodeur.
                readyThisSession = true
                if (holdView.visibility != View.VISIBLE) {
                    emit("buffering", false)
                }
            }
            Player.STATE_ENDED -> {
                recordingTap?.end("source-changed")
                emit("ended", null)
            }
            Player.STATE_IDLE -> { /* après erreur : géré par onPlayerError */ }
        }
    }

    override fun onIsPlayingChanged(eventTime: AnalyticsListener.EventTime, isPlaying: Boolean) {
        if (!fresh(eventTime)) return
        if (!isPlaying) resetVideoCadence()
        emit("playing", isPlaying)
        // Le son de CETTE session seulement. Avant, le volume remontait
        // juste après prepare() : le tampon HDMI de l'ancienne chaîne
        // (surtout en AC-3) sortait encore pendant que la nouvelle
        // démarrait. Ici on attend que le lecteur dise « je joue ».
        if (isPlaying) {
            reconnect.onRecovered()
            unmuteIfThisSession()
        }
    }

    override fun onTimelineChanged(eventTime: AnalyticsListener.EventTime, reason: Int) {
        if (!released && !disposeStarted) recordingTap?.checkManifest(player)
    }

    /** Pistes disponibles → Dart, puis choix de la voix (une fois). */
    override fun onTracksChanged(eventTime: AnalyticsListener.EventTime, tracks: Tracks) {
        if (!fresh(eventTime)) return
        // Sur le HDR et le DRM, conserver le chemin natif direct. Le GL
        // Media3 1.5.1 ne sait notamment pas sortir du PQ avant Android 13.
        // Regarder uniquement la vidéo sélectionnée, pas une piste inactive.
        if (contrastPipelineInstalled) {
            for (group in tracks.groups) {
                if (group.type != C.TRACK_TYPE_VIDEO) continue
                for (i in 0 until group.length) {
                    if (!group.isTrackSelected(i)) continue
                    val reason = contrastDirectReason(group.getTrackFormat(i))
                    if (reason != null) aiHdrOrDrm = true
                    if (reason != null && requestContrastDirectFallback(reason)) return
                }
            }
        }
        val out = ArrayList<Map<String, Any?>>()
        val audio = ArrayList<SpokenCandidate>()
        tracks.groups.forEachIndexed { gi, g ->
            val type = when (g.type) {
                C.TRACK_TYPE_AUDIO -> "audio"
                C.TRACK_TYPE_TEXT -> "text"
                else -> null
            } ?: return@forEachIndexed
            for (i in 0 until g.length) {
                if (!g.isTrackSupported(i)) continue
                val f = g.getTrackFormat(i)
                val selected = g.isTrackSelected(i)
                out.add(
                    mapOf(
                        "type" to type,
                        "group" to gi,
                        "index" to i,
                        "language" to f.language,
                        "label" to f.label,
                        "channels" to f.channelCount,
                        "selected" to selected,
                        "roleFlags" to f.roleFlags,
                    )
                )
                if (type == "audio") {
                    audio.add(
                        SpokenCandidate(
                            group = gi,
                            index = i,
                            language = f.language,
                            label = f.label,
                            channels = f.channelCount,
                            selected = selected,
                            roleFlags = f.roleFlags,
                        )
                    )
                }
            }
        }
        var audioCount = 0
        var wider = 0
        for (row in out) {
            if (row["type"] != "audio") continue
            audioCount++
            val ch = (row["channels"] as? Int) ?: 0
            val selected = row["selected"] == true
            if (!selected && ch > wider) wider = ch
        }
        diag = diag.copy(audioTrackCount = audioCount, widerTrackChannels = wider)
        if (diag.outSampleRate > 0 || diag.decoder != null) sendAudioDiag()
        emit("tracks", out)
        maybeChooseVideo(tracks)
        if (audioChosenForSession) return
        // Une reprise ou une reconstruction peut remettre ce drapeau à zéro.
        // Le choix explicite reste prioritaire si son TrackGroup existe encore.
        if (tracks.groups.any { it.type == C.TRACK_TYPE_AUDIO &&
                player.trackSelectionParameters.overrides.containsKey(it.mediaTrackGroup) }) {
            audioChosenForSession = true
            return
        }
        val pick = SpokenTrackChoice.pick(audio, prefAudio) ?: return
        audioChosenForSession = true
        val token = sessions.generation
        // Posté : on ne change pas la sélection au milieu du callback.
        handler.post {
            if (released || token != sessions.generation) return@post
            val groups = player.currentTracks.groups
            if (pick.group < 0 || pick.group >= groups.size) return@post
            val g = groups[pick.group]
            if (g.type != C.TRACK_TYPE_AUDIO) return@post
            if (pick.index < 0 || pick.index >= g.length) return@post
            player.trackSelectionParameters = player.trackSelectionParameters
                .buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, false)
                .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, pick.index))
                .build()
        }
    }

    /** Texte des sous-titres courants → Dart (vide = rien à afficher). */
    override fun onCues(eventTime: AnalyticsListener.EventTime, cueGroup: CueGroup) {
        if (!fresh(eventTime)) return
        val text = cueGroup.cues.mapNotNull { it.text?.toString() }.joinToString("\n")
        emit("cues", text)
    }

    override fun onRenderedFirstFrame(
        eventTime: AnalyticsListener.EventTime,
        output: Any,
        renderTimeMs: Long,
    ) {
        // L'heure de l'événement, pas « maintenant » : une trame déjà
        // décodée avant le zap ne retire pas le logo de la nouvelle chaîne.
        if (!fresh(eventTime)) return
        reconnect.onRecovered()
        behindLiveCount = 0
        sawFrame = true
        // La nouvelle trame est à l'écran : on retire la copie.
        hideHeldFrame()
        emit("holdFrame", false)
        emit("reconnecting", false)
        emit("buffering", false)
        unmuteIfThisSession()
        emit("firstFrame", null)
        emitNativeAiStatus()
        // Une copie tôt : si la coupure arrive dans les secondes qui
        // suivent, on a déjà une image à montrer.
        handler.postDelayed({
            if (!released) maybeCopyFrame(force = true)
        }, 400)
    }

    override fun onVideoDecoderInitialized(
        eventTime: AnalyticsListener.EventTime,
        decoderName: String,
        initializedTimestampMs: Long,
        initializationDurationMs: Long,
    ) {
        if (!fresh(eventTime)) return
        resetVideoCadence()
        videoDecoderReady = true
        decoderReadyAtMs = SystemClock.elapsedRealtime()
        emit("videoDecoder", decoderName)
        videoDiagDecoder = decoderName
        noteVideoDiag()
    }

    /**
     * Une ligne « IMAGE » dans la boîte noire quand le format ou le
     * décodeur de CETTE lecture est connu ou change : ce que le flux
     * annonce et qui le décode. Avant, le journal n'avait que le son.
     * Lecture seule, une ligne identique n'est pas répétée.
     */
    private fun noteVideoDiag() {
        val source = videoDiagSource ?: return
        val decoder = videoDiagDecoder ?: return
        val line = "Vidéo : $source. Décodeur $decoder."
        if (line == videoDiagLast) return
        videoDiagLast = line
        emit("videoDiag", line)
    }

    override fun onVideoInputFormatChanged(
        eventTime: AnalyticsListener.EventTime,
        format: Format,
        decoderReuseEvaluation: DecoderReuseEvaluation?,
    ) {
        if (!fresh(eventTime)) return
        val directReason = contrastDirectReason(format)
        aiHdrOrDrm = directReason != null
        aiSourceKnown = true
        if (directReason != null && requestContrastDirectFallback(directReason)) return
        resetVideoCadence()
        outputSizeSession.set(currentUrl?.let {
            OutputSizeSession(sessions.generation, it, player, contrastPipelineInstalled)
        })
        // Métadonnées du flux : elles ne prouvent ni la taille de l'image
        // décodée, ni la cadence réelle, ni le mode HDR de la sortie HDMI.
        val dynamicRange = when {
            format.sampleMimeType == MimeTypes.VIDEO_DOLBY_VISION -> "dolbyVision"
            format.colorInfo?.colorTransfer == C.COLOR_TRANSFER_ST2084 -> "pq"
            format.colorInfo?.colorTransfer == C.COLOR_TRANSFER_HLG -> "hlg"
            format.colorInfo?.colorTransfer == C.COLOR_TRANSFER_SDR -> "sdr"
            else -> null
        }
        emit("videoSource", mapOf(
            "width" to positive(format.width),
            "height" to positive(format.height),
            "mimeType" to format.sampleMimeType,
            "dynamicRange" to dynamicRange,
            "frameRate" to format.frameRate.takeIf { it.isFinite() && it > 0f },
        ))
        videoDiagSource = buildString {
            append(format.sampleMimeType ?: "type inconnu")
            format.codecs?.takeIf { it.isNotBlank() }?.let { append(" (").append(it).append(")") }
            append(", ").append(positive(format.width)).append("×").append(positive(format.height))
            append(", ").append(
                when (dynamicRange) {
                    "dolbyVision" -> "Dolby Vision"
                    "pq" -> "HDR (PQ)"
                    "hlg" -> "HDR (HLG)"
                    "sdr" -> "SDR"
                    else -> "HDR/SDR non renseigné"
                },
            )
        }
        noteVideoDiag()
        val fps = format.frameRate
        if (fps > 0f) {
            contentFps = fps
            applyFrameRate(fps)
        }
    }

    override fun onVideoSizeChanged(eventTime: AnalyticsListener.EventTime, videoSize: VideoSize) {
        if (!fresh(eventTime)) return
        // Taille confirmée par le renderer avant la première image et à
        // chaque changement. Le téléviseur peut encore la mettre à l'échelle.
        emitMeasuredOutputSize(
            MeasuredVideoSize(positive(videoSize.width), positive(videoSize.height)), "renderer_callback",
        )
    }

    override fun onBandwidthEstimate(
        eventTime: AnalyticsListener.EventTime,
        totalLoadTimeMs: Int,
        totalBytesLoaded: Long,
        bitrateEstimate: Long,
    ) {
        if (!fresh(eventTime)) return
        bytesLoaded = totalBytesLoaded
        bandwidthAt = SystemClock.elapsedRealtime()
        this.bitrateEstimate = bitrateEstimate
    }

    override fun onVideoCodecError(
        eventTime: AnalyticsListener.EventTime,
        videoCodecError: Exception,
    ) {
        // Media3 : cet appel n'est PAS un échec de lecture. Le lecteur
        // peut s'en remettre. Changer de moteur ici couperait une image
        // qui va revenir. L'échec réel arrive par onPlayerError.
    }

    override fun onPlayerError(eventTime: AnalyticsListener.EventTime, error: PlaybackException) {
        if (!fresh(eventTime)) return
        recordingTap?.end("error")
        // Surface déjà partie : une erreur ne doit pas repréparer le flux.
        if (refuseReopen()) return
        val token = sessions.generation
        val exo = error as? ExoPlaybackException
        val proxyFailure = if (currentHttpProxy is PlaybackProxyRoute.HttpProxy) {
            PlaybackProxyMedia.failureCode(error)
        } else null
        if (proxyFailure == "authentication") {
            cancelRetry()
            emit("reconnecting", false)
            emit("holdFrame", false)
            emit("error", mapOf("proxyFailure" to proxyFailure))
            return
        }
        // Une panne du processeur de trames n'est pas une panne du serveur.
        // Au maximum un repli direct par adresse, sans changer de décodeur.
        val contrastReason = exo?.rendererFormat?.let(::contrastDirectReason)
        if (contrastPipelineInstalled &&
            (contrastReason != null ||
                error.errorCode == PlaybackException.ERROR_CODE_VIDEO_FRAME_PROCESSOR_INIT_FAILED ||
                error.errorCode == PlaybackException.ERROR_CODE_VIDEO_FRAME_PROCESSING_FAILED)
        ) {
            if (requestContrastDirectFallback(contrastReason ?: "processing_error")) return
        }
        val signal = DecoderFallback.classify(error.errorCode, exo?.rendererName)
        // Vidéo seulement. Une erreur audio FFmpeg garde son propre repli
        // (plus bas) et ne doit pas changer le décodeur d'image.
        if (signal == PictureSignal.DECODE && takeVideoFallback(signal)) {
            return
        }
        // Erreur DU MOTEUR FFmpeg (rendererName « FfmpegAudioRenderer ») :
        // retenter le même moteur reproduirait le blocage v99. On bascule
        // sur le décodeur de la box et on re-prépare tout de suite, SANS
        // entrer dans le back-off de reconnexion (qui, lui, ne change pas).
        // Ça ne compte pas comme une panne de chaîne.
        if (!forceBoxAacDecoder && isFfmpegRendererError(error) && signal != PictureSignal.DECODE) {
            requestBoxAudioFallback(AacRoute.Reason.RENDERER_ERROR)
            return
        }
        // DIRECT « EN RETARD » : le lecteur est sorti de la fenêtre du
        // direct. Ce n'est PAS une panne de chaîne (doc Media3). On rouvre
        // au bord du direct (stop + nouveau média), pas un seek par-dessus
        // l'ancien tampon : sinon le son reste en avance sur l'image.
        if (!vodMode &&
            error.errorCode == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW &&
            behindLiveCount < maxBehindLive
        ) {
            behindLiveCount++
            try {
                player.volume = 0f
            } catch (_: RuntimeException) {
                // Même filet que la reconnexion : pas de second son.
            }
            if (sawFrame && heldBitmap != null) {
                showHeldFrame()
                emit("holdFrame", true)
            } else {
                emit("buffering", true)
            }
            handler.post {
                if (released || token != sessions.generation) return@post
                openCurrent(null)
            }
            return
        }
        // RECONNEXION SILENCIEUSE. Délai croissant (1 s, 2 s, 4 s, 8 s).
        // On ne prépare pas une seconde fois si une attente est déjà là
        // (deux prepare = deux sons). Le volume tombe à 0 tout de suite :
        // l'ancienne piste ne continue pas pendant l'attente.
        val delay = reconnect.onFailure()
        if (delay == null) {
            if (!reconnect.retryPending) {
                emit("reconnecting", false)
                emit("holdFrame", false)
                emit("error", if (currentHttpProxy is PlaybackProxyRoute.HttpProxy) {
                    proxyFailure?.let { mapOf("proxyFailure" to it) }
                } else error.message)
            }
            return
        }
        try {
            player.volume = 0f
        } catch (_: RuntimeException) {
            // Un volume refusé ne doit pas empêcher la ré-ouverture.
        }
        if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
        // Image déjà vue : on la montre (copie) et on NE demande PAS
        // à Flutter un panneau opaque. Sans copie, le panneau (numéro
        // de chaîne) vaut mieux qu'une surface vide.
        if (sawFrame && heldBitmap != null) {
            showHeldFrame()
            emit("holdFrame", true)
        } else {
            emit("holdFrame", false)
            emit("buffering", true)
        }
        emit("reconnecting", true)
        scheduleRetry(delay, token)
    }

    /**
     * Coupe CE lecteur sans en démarrer un autre. Volume 0 d'abord :
     * stop() seul laisse parfois le tampon HDMI (AC-3) sortir encore
     * l'ancienne chaîne. Le jeton change : les callbacks déjà postés
     * ne relancent plus cette session.
     */
    private fun silenceForHandoff() {
        if (released) return
        pausedByFocus = false
        resetLiveReserve()
        sessions.open()
        aiSessionId = sessions.generation
        contrastFallbackPosted = false
        sessionOpenedAt = SystemClock.elapsedRealtime()
        audioChosenForSession = false
        videoChosenForSession = false
        readyThisSession = false
        // Le drapeau « FFmpeg décode » est celui de CETTE ouverture.
        // Le laisser vrai au retour d'arrière-plan faisait tomber le filet
        // des 8 s sur un direct lent, et la chaîne passait à la box.
        ffmpegAudioActive = false
        // Une attente d'AudioTrack de la session d'avant ne doit pas
        // ouvrir par-dessus celle-ci.
        audioGate.cancel()
        openDeferred = false
        waitToken++
        // Une surface qui arrive après le silence ne doit pas prepare()
        // l'ancienne session (le graphe aurait la mauvaise chaîne).
        prepareQueued = false
        surfaceWaitToken++
        // Les « Seconde N » de l'ancienne chaîne ne s'écrivent plus.
        volumeTraceToken++
        resetPictureClock()
        ffmpegWatchToken++
        cancelRetry()
        try {
            player.volume = 0f
            player.playWhenReady = false
            player.stop()
            player.clearMediaItems()
        } catch (_: RuntimeException) {
            // Un stop raté ne doit pas empêcher le lecteur suivant de parler.
        }
    }

    /**
     * Ouvre [currentUrl] en rendant d'abord l'ancien décodeur, l'ancienne
     * socket, ET le son des autres lecteurs (aperçu, sonde, film).
     *
     * Ordre, volontaire :
     *  1. les AUTRES passent volume 0 + stop (un seul AudioTrack parle) ;
     *  2. nous aussi, volume 0, avant le nouveau prepare ;
     *  3. accusé Dart (les événements d'avant sont ignorés) ;
     *  4. nouveau média, puis volume 1.
     *
     * On ne détache PAS la surface : la détacher fait un flash noir.
     * [startPositionMs] > 0 : reprise d'un film. Le direct passe null
     * et repart du bord du direct, pas d'une image figée.
     */
    private fun openCurrent(
        startPositionMs: Long?,
        preservePlayRequested: Boolean? = null,
        preserveFocusPause: Boolean = false,
    ) {
        if (currentUrl == null || released || disposeStarted) return
        // Dehors : pas de nouveau décodeur, pas de nouvel AudioTrack.
        if (refuseReopen()) return
        // Un repli peut avoir été décidé juste avant Home/Cast. Son callback
        // annulé ne doit pas laisser le processeur GL actif au retour. Même
        // règle pour un nouveau flux choisi pendant l'arrière-plan.
        // Graphe GL déjà utilisé par ce lecteur : mesuré sur API 29 en fin
        // de flux direct, stop() puis un second prepare du même lecteur ne
        // recréent jamais le décodeur, l'image gardée reste figée. Chaque
        // ouverture GL repart d'un lecteur et d'une surface neufs.
        if (contrastPipelineInstalled != useContrastPipeline(installFfmpegVideo) || glBound) {
            rebuildPlayer()
            emitImageCaps()
        }
        // Avant stop() : la copie couvre la surface, qui va se vider.
        if (sawFrame && heldBitmap != null) showHeldFrame()
        if (playerKey >= 0) owners.claim(playerKey)
        silenceForHandoff()
        preparePlayRequested = preservePlayRequested ?: true
        pausedByFocus = preserveFocusPause
        val token = sessions.generation
        dartEpoch?.let { emit("ack", it) }
        if (holdView.visibility == View.VISIBLE) emit("holdFrame", true)
        if (released || token != sessions.generation || disposeStarted) return
        // Focus : Zuno (défaut) ou Media3 (repli). Relu à chaque ouverture :
        // le réglage arrive après la construction du lecteur.
        player.setAudioAttributes(
            movieAudioAttributes(),
            AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus),
        )
        if (AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus)) abandonOwnFocus()
        else if (preparePlayRequested && !pausedByFocus) requestOwnFocus()
        if (preserveFocusPause) pausedByFocus = true
        suspended = false
        clearVoiceProcessor.enabled = clearVoiceEnabled
        setProbeEnabled(AudioFixes.probe)
        // Essai « Sortie : 48 kHz » : relu à chaque ouverture, avant le
        // prepare (Sonic ne lit la fréquence demandée qu'à la configuration).
        audioChain.setOutputSampleRateHz(AudioFixes.outputSampleRate(AudioFixes.output48k))
        emit("audioDiag", ProbeAttach.armingLine(AudioFixes.probe))
        // Nouvelle ouverture : les pourcentages et le décodeur de la
        // chaîne d'avant ne doivent pas rester affichés.
        diag = AudioSnapshot(clearVoice = clearVoiceEnabled)
        val tick = audioGate.onStopped(PlayerCensus.tracksAlive())
        tick.line?.let { emit("audioDiag", it) }
        if (!tick.prepare) {
            // stop() a programmé le rendu. On n'appelle pas prepare() tant
            // que la piste (la nôtre ou celle d'une autre vue) est vivante.
            openDeferred = true
            deferredStartMs = startPositionMs
            deferredToken = token
            val ticket = ++waitToken
            handler.postDelayed({
                if (ticket != waitToken || released || !openDeferred) return@postDelayed
                val late = audioGate.onTimeout(PlayerCensus.tracksAlive())
                if (!late.prepare) return@postDelayed
                late.line?.let { emit("audioDiag", it) }
                forceCloseOurAudio(
                    "Zap : événement AudioTrack manquant, compté rendu pour ne pas laisser le compteur collé.",
                )
                finishDeferredOpen()
            }, AudioHandoff.WAIT_MS)
            return
        }
        prepareCurrent(startPositionMs)
    }

    /** prepare() de [currentUrl]. Appelé seulement quand aucune piste ne vit. */
    private fun prepareCurrent(startPositionMs: Long?) {
        val url = currentUrl ?: return
        if (released || disposeStarted) return
        val token = sessions.generation
        // Les overrides d'une autre URL ont déjà été effacés dans setUrl.
        // Ici la même source peut être reprise après réseau/GL : conserver
        // la piste choisie, la langue et « sous-titres désactivés ».
        val params = player.trackSelectionParameters.buildUpon()
            .setPreferredAudioRoleFlags(C.ROLE_FLAG_MAIN)
        val lang = prefAudio
        if (!lang.isNullOrBlank()) params.setPreferredAudioLanguage(lang)
        player.trackSelectionParameters = params.build()
        val item = MediaItem.Builder().setUri(url).setTag(token).build()
        when (val route = currentHttpProxy) {
            PlaybackProxyRoute.Invalid -> {
                proxyMedia.clear()
                cancelRetry()
                emit("reconnecting", false)
                emit("buffering", false)
                emit("holdFrame", false)
                emit("error", mapOf("proxyFailure" to "configuration"))
                return
            }
            PlaybackProxyRoute.Direct -> {
                proxyMedia.clear()
                // Option coupée et fichiers locaux : appels historiques,
                // même fabrique, même tag de session, mêmes pistes et délais.
                if (startPositionMs != null && startPositionMs > 0L) {
                    player.setMediaItem(item, startPositionMs)
                } else {
                    player.setMediaItem(item)
                }
            }
            is PlaybackProxyRoute.HttpProxy -> {
                // Le MediaSource capture CE client ; tous les segments HLS,
                // CDN et redirections de ce média conservent le même relais.
                val source = forRecording(proxyMedia.source(route, item))
                if (startPositionMs != null && startPositionMs > 0L) {
                    player.setMediaSource(source, startPositionMs)
                } else {
                    player.setMediaSource(source)
                }
            }
        }
        // Volume 0 AVANT prepare. Le remettre juste après laissait
        // l'ancien tampon HDMI (AC-3) parler avec le nouveau flux.
        // On ne remonte qu'au « je joue » ou à la nouvelle trame.
        // Ce 0 n'est pas la baisse à 20 % : c'est le silence de passage.
        reconnect.armMute()
        player.volume = AudioHandoff.VOLUME_SILENT
        // Aucun benchmark ne doit se poursuivre pendant le décodage, même
        // si le lecteur est préparé en pause ou si sa première image tarde.
        if (aiPlaybackLease == null) aiPlaybackLease = aiPicture.acquirePlayback(owner = aiLeaseOwner)
        // GL et films tactiles : attendre une surface réelle avant prepare.
        // Les autres lectures directes conservent le démarrage historique.
        queueOrPrepare(startPositionMs)
    }

    /**
     * Dix lignes, une par seconde. On veut voir SI le volume baisse
     * (« son dans un trou ») et QUAND, pas seulement le spectre.
     * Le jeton annule la série si on zappe avant la fin.
     */
    private fun armVolumeTrace() {
        val token = ++volumeTraceToken
        val session = sessions.generation
        for (sec in 1..VolumeTrace.SECONDS) {
            handler.postDelayed({
                if (released || token != volumeTraceToken || session != sessions.generation) return@postDelayed
                val playerVol = try {
                    player.volume
                } catch (_: RuntimeException) {
                    -1f
                }
                val stream = try {
                    val am = audioManager
                    val cur = am?.getStreamVolume(AudioManager.STREAM_MUSIC) ?: -1
                    val max = am?.getStreamMaxVolume(AudioManager.STREAM_MUSIC) ?: -1
                    cur to max
                } catch (_: RuntimeException) {
                    -1 to -1
                }
                emit(
                    "audioDiag",
                    VolumeTrace.line(
                        VolumeTrace.Sample(
                            second = sec,
                            playerVolume = playerVol,
                            // AudioTrack.setVolume n'a pas de lecture en retour.
                            trackVolume = null,
                            streamVolume = stream.first,
                            streamMax = stream.second,
                            focusHeld = focusHeld,
                            media3Focus = AudioFocusPolicy.media3HandlesFocus(AudioFixes.androidFocus),
                            pausedByFocus = pausedByFocus,
                            owner = ownerNow(),
                            path = currentFacts(),
                        ),
                    ),
                )
            }, sec * 1_000L)
        }
    }

    /** Une chaîne est en cours : rouvrir a un sens. Idle = la prochaine ouverture suffit. */
    private fun probeIsPlaying(): Boolean {
        if (released || suspended || currentUrl == null) return false
        return try {
            player.playbackState != Player.STATE_IDLE
        } catch (_: RuntimeException) {
            false
        }
    }

    /** L'attente est finie : on ouvre, si c'est toujours CETTE session. */
    private fun finishDeferredOpen() {
        if (released || !openDeferred) return
        val token = deferredToken
        val start = deferredStartMs
        openDeferred = false
        if (token != sessions.generation) return
        prepareCurrent(start)
    }

    /**
     * Le nombre de pistes du processus a bougé (la nôtre ou une autre vue).
     * Si on attendait et qu'il n'en reste plus, on ouvre.
     */
    private fun onGlobalTracks(alive: Int) {
        if (released || disposeStarted || !openDeferred) return
        val tick = audioGate.onTracksAlive(alive)
        if (!tick.prepare) return
        waitToken++
        tick.line?.let { emit("audioDiag", it) }
        val token = deferredToken
        val start = deferredStartMs
        openDeferred = false
        // Posté : on est souvent DANS le callback AudioTrack de Media3.
        // prepare() réentrant au milieu de ce callback est refusé.
        handler.post {
            if (released || token != sessions.generation) return@post
            prepareCurrent(start)
        }
    }

    /**
     * On a déjà compté le rendu (délai dépassé, ou lecteur qu'on va
     * détruire). Le callback Media3 en retard ne doit pas décompter la
     * piste d'après : il est « dû ».
     */
    private fun forceCloseOurAudio(line: String) {
        val had = audioTracksHere > 0 || audioDecodersHere > 0
        owedTrackReleases += audioTracksHere
        owedDecoderReleases += audioDecodersHere
        while (audioTracksHere > 0) {
            audioTracksHere--
            PlayerCensus.audioTrackClosed()
        }
        while (audioDecodersHere > 0) {
            audioDecodersHere--
            PlayerCensus.audioDecoderClosed()
        }
        if (had) emit("audioDiag", line)
    }

    private fun noteTrackOpened() {
        audioTracksHere++
        PlayerCensus.audioTrackOpened()
        if (audioTracksHere > 1) {
            emit(
                "audioDiag",
                "AudioTrack : une piste de plus sans rendu de la précédente.",
            )
        }
    }

    private fun noteTrackClosed() {
        if (owedTrackReleases > 0) {
            owedTrackReleases--
            return
        }
        if (audioTracksHere <= 0) return
        audioTracksHere--
        PlayerCensus.audioTrackClosed()
        if (disposeStarted && audioTracksHere == 0 && !released) {
            handler.post { if (!released && disposeStarted) finishDispose() }
        }
    }

    private fun noteDecoderOpened() {
        audioDecodersHere++
        PlayerCensus.audioDecoderOpened()
        if (audioDecodersHere > 1) {
            emit(
                "audioDiag",
                "Décodeur audio : un de plus sans rendu du précédent.",
            )
        }
    }

    private fun noteDecoderClosed() {
        if (owedDecoderReleases > 0) {
            owedDecoderReleases--
            return
        }
        if (audioDecodersHere <= 0) return
        audioDecodersHere--
        PlayerCensus.audioDecoderClosed()
    }

    private fun scheduleRetry(delayMs: Long, token: Int) {
        // On retire l'ancien délai SANS effacer le verrou que
        // [ReconnectGate.onFailure] vient de poser : le runnable
        // ci-dessous doit être le seul à pouvoir repartir.
        cancelRetry(clearGate = false)
        val source = currentUrl
        val r = Runnable {
            if (released || disposeStarted || token != sessions.generation ||
                source != currentUrl || castSuspended) return@Runnable
            // Parti pendant l'attente : on n'ouvre pas dans le dos de l'utilisateur.
            if (!AppForeground.allowsReopen()) {
                refuseReopen()
                return@Runnable
            }
            // Un seul feu. Un second callback ne prépare pas encore.
            if (!reconnect.onRetryFired()) return@Runnable
            // L'attente est finie : l'écran peut à nouveau surveiller
            // un gel. La copie, elle, reste jusqu'à la nouvelle trame.
            emit("reconnecting", false)
            // Film : [lastKnownPos] a été figé dans onPlayerError, avant stop().
            // Lire l'intention AU FEU du délai : la personne peut avoir mis
            // en pause pendant la panne. L'ouverture par défaut repart à true.
            openCurrent(
                if (vodMode) lastKnownPos else null,
                preservePlayRequested = preparePlayRequested,
                preserveFocusPause = pausedByFocus,
            )
        }
        pendingRetry = r
        handler.postDelayed(r, delayMs)
    }

    /** Remonte le volume une fois, et seulement si CE lecteur a le son. */
    private fun unmuteIfThisSession() {
        if (!reconnect.onNewSoundAllowed()) return
        if (released) return
        if (playerKey >= 0 && owners.owner != null && owners.owner != playerKey) return
        // Perte de focus pendant le zap : on ne remonte pas. Le GAIN le fera.
        if (pausedByFocus) return
        try {
            player.volume = AudioHandoff.VOLUME_FULL
        } catch (_: RuntimeException) {
            // Un volume refusé laisse la chaîne muette plutôt que planter.
        }
    }

    private fun showHeldFrame() {
        val bmp = heldBitmap ?: return
        if (bmp.isRecycled) return
        holdView.setImageBitmap(bmp)
        holdView.visibility = View.VISIBLE
        holdView.bringToFront()
        // Les trames comptées à partir d'ici sont celles de la reprise.
        framesWhenHeldShown = renderedFrames.get()
    }

    /**
     * Vrai si la copie est toute noire : sur beaucoup de box, PixelCopy
     * d'une SurfaceView vidéo répond SUCCESS avec une image noire (la
     * vidéo vit dans une couche matérielle). Montrer ce noir pendant une
     * coupure était pire que le carton de chaîne. 64 échantillons.
     */
    private fun copyLooksBlank(bmp: Bitmap): Boolean {
        val w = bmp.width
        val h = bmp.height
        if (w < 8 || h < 8) return HeldFrame.looksBlank(IntArray(0))
        val lumas = IntArray(64)
        var i = 0
        for (y in 0 until 8) {
            for (x in 0 until 8) {
                val px = bmp.getPixel((x * w) / 8 + w / 16, (y * h) / 8 + h / 16)
                lumas[i++] = HeldFrame.luma(px)
            }
        }
        return HeldFrame.looksBlank(lumas)
    }

    /** Cache la copie sans la jeter : la prochaine coupure la réutilise. */
    private fun hideHeldFrame() {
        holdView.visibility = View.GONE
        holdView.setImageDrawable(null)
    }

    /** Zap : l'ancienne image ne doit pas rester (mauvaise chaîne). */
    private fun discardHeldFrame() {
        hideHeldFrame()
        val bmp = heldBitmap
        heldBitmap = null
        if (bmp != null && !bmp.isRecycled) bmp.recycle()
    }

    private fun stashFrame(bmp: Bitmap) {
        val previous = heldBitmap
        heldBitmap = bmp
        if (holdView.visibility == View.VISIBLE) {
            holdView.setImageBitmap(bmp)
        } else {
            holdView.setImageDrawable(null)
        }
        if (previous != null && previous !== bmp && !previous.isRecycled) {
            previous.recycle()
        }
    }

    // READY autorise aussi une image volontairement mise en pause, mais
    // pas la surface arrêtée par Retour ni celle d'une reconnexion.
    private fun canCopyCurrentFrame(): Boolean =
        !released && !disposeStarted && !suspended && !castSuspended &&
            AppForeground.allowsReopen() && sawFrame && holdView.visibility != View.VISIBLE &&
            player.playbackState == Player.STATE_READY

    /**
     * Copie une petite image de la surface pendant que ça joue.
     * On ne copie pas pendant la coupure : on remplacerait la bonne
     * image par du noir. Au plus une copie à la fois, toutes les 4 s.
     */
    private fun maybeCopyFrame(force: Boolean = false) {
        if (!canCopyCurrentFrame() || frameCopies.inFlight) return
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return
        val now = SystemClock.elapsedRealtime()
        if (!force && now - lastCopyAt < 4_000L) return
        val w = surfaceView.width
        val h = surfaceView.height
        if (w < 16 || h < 16) return
        // Borner la mémoire de destination en gardant le rapport de la vue.
        // PixelCopy reçoit toute la surface du décodeur, même si ce tampon
        // est plus grand que la vue ou le bitmap (cas courant en HD et UHD).
        val reduction = maxOf(1.0, w / 1280.0, h / 720.0)
        val copyWidth = (w / reduction).roundToInt().coerceAtLeast(1)
        val copyHeight = (h / reduction).roundToInt().coerceAtLeast(1)
        val bmp = Bitmap.createBitmap(copyWidth, copyHeight, Bitmap.Config.RGB_565)
        val ticket = frameCopies.begin(sessions.generation, currentUrl)
        if (ticket == null) {
            bmp.recycle()
            return
        }
        lastCopyAt = now
        try {
            PixelCopy.request(surfaceView, bmp, { code ->
                val completion = frameCopies.finish(
                    ticket, sessions.generation, currentUrl, canCopyCurrentFrame(),
                )
                val keep = completion == FrameCopyGate.Completion.KEEP &&
                    code == PixelCopy.SUCCESS
                // Une copie noire n'est pas une image : on garde la
                // précédente (ou rien, et le carton de chaîne prendra la place).
                if (!keep || copyLooksBlank(bmp)) {
                    if (!bmp.isRecycled) bmp.recycle()
                } else {
                    stashFrame(bmp)
                }
                if (completion == FrameCopyGate.Completion.REFRESH_CURRENT) {
                    // A vient de finir après la première image de B :
                    // B n'hérite ni du bitmap de A ni de son délai de 4 s.
                    lastCopyAt = 0L
                    handler.post { maybeCopyFrame(force = true) }
                }
            }, frameCopyHandler)
        } catch (_: RuntimeException) {
            frameCopies.finish(ticket, sessions.generation, currentUrl, false)
            if (!bmp.isRecycled) bmp.recycle()
        }
    }

    private fun cancelRetry(clearGate: Boolean = true) {
        pendingRetry?.let { handler.removeCallbacks(it) }
        pendingRetry = null
        if (clearGate) reconnect.cancelWait()
    }

    // ---- son : suivi FFmpeg et repli box -----------------------------------

    /**
     * Vrai si l'erreur vient du moteur audio FFmpeg (pas d'un couac réseau).
     * [ExoPlaybackException.TYPE_RENDERER] + nom « Ffmpeg… » : c'est le
     * getName() de [FfmpegAudioRenderer], pas celui d'un décodeur de la box.
     */
    private fun isFfmpegRendererError(error: PlaybackException): Boolean {
        val exo = error as? ExoPlaybackException ?: return false
        return exo.type == ExoPlaybackException.TYPE_RENDERER &&
            exo.rendererName?.contains("Ffmpeg", ignoreCase = true) == true
    }

    /**
     * Arme le filet des 8 s pour le setUrl en cours.
     *
     * Pourquoi 8 s : en v99–v101, certaines chaînes restaient sur la roue
     * SANS erreur, parce que le rendu audio FFmpeg ne devenait jamais prêt
     * et que le lecteur restait donc en BUFFERING. Huit secondes laissent
     * le temps à un flux normal de démarrer, et restent sous les 10 s
     * qu'un téléspectateur accepte avant de zapper.
     *
     * On ne bascule QUE si FFmpeg est vraiment le décodeur audio actif
     * (nom vu dans [onAudioDecoderInitialized]). Un direct lent dont le
     * décodeur n'est pas encore créé n'est pas un échec FFmpeg : la
     * reconnexion réseau existante s'en charge.
     */
    private fun armFfmpegReadyWatchdog() {
        val token = ++ffmpegWatchToken
        val session = sessions.generation
        handler.postDelayed({
            if (token != ffmpegWatchToken || released || session != sessions.generation) {
                return@postDelayed
            }
            // « jamais prêt » et pas « pas prêt à cet instant » : une chaîne
            // qui a joué puis re-tamponne à la 8e seconde n'a pas un FFmpeg
            // en panne (c'est ce faux déclencheur qui envoyait tout à la box).
            if (AudioHandoff.watchdogShouldFallback(
                    ffmpegActiveThisSession = ffmpegAudioActive,
                    readyThisSession = readyThisSession,
                    forceBox = forceBoxAacDecoder,
                    platformGaveUp = platformAacGaveUp,
                    playbackReady = player.playbackState == Player.STATE_READY,
                )
            ) {
                requestBoxAudioFallback(AacRoute.Reason.TIMEOUT)
            }
        }, FFMPEG_READY_TIMEOUT_MS)
    }

    /**
     * Repli pour CETTE chaîne, puis re-préparation IMMÉDIATE du flux.
     *
     * Le drapeau est posé AVANT le re-prepare : la prochaine sélection de
     * pistes relit [forceBoxAacDecoder] et rend l'AAC au décodeur de la
     * box. [AacRoute] s'en souvient pour cette chaîne (et seulement elle,
     * sauf [AacRoute.sessionWide]) : au retour dessus, pas de 8 s d'attente.
     * On ne recrée pas le lecteur : les moteurs sont déjà construits, seul
     * le choix de piste change. La fiche reçoit une ligne « Repli ».
     *
     * On passe par [openCurrent] : le stop() rend le codec et la socket
     * avant de rouvrir, comme un zap. Sans ça, le second prepare() pouvait
     * laisser l'ancienne connexion ouverte (chaîne refusée).
     *
     * Posté sur le thread principal : ces signaux arrivent parfois depuis
     * le thread de lecture, et Media3 n'aime pas un prepare() réentrant
     * au milieu de onPlayerError.
     */
    private fun requestBoxAudioFallback(reason: AacRoute.Reason) {
        if (!AppForeground.allowsReopen()) {
            refuseReopen()
            return
        }
        // Déjà revenu de la box vers FFmpeg : ne pas renvoyer vers la box,
        // les deux se relanceraient.
        if (platformAacGaveUp || forceBoxAacDecoder || released) return
        val url = currentUrl
        if (url != null) {
            val zapNo = PlayerCensus.snapshot(AacRoute.key(url), null).zap
            boxFailure = AacRoute.markFailed(url, reason, zapNo)
        }
        forceBoxAacDecoder = true
        ffmpegAudioActive = false
        ffmpegWatchToken++
        emit(
            "audioDiag",
            "Repli : ${reason.label} → l'AAC de cette chaîne passe au décodeur de la box " +
                "(cette chaîne seulement" +
                (if (AacRoute.sessionWide) ", mode session entière" else "") + ").",
        )
        val session = sessions.generation
        handler.post {
            if (released || session != sessions.generation) return@post
            // Un essai réseau déjà armé ne doit pas lancer un SECOND
            // prepare() par-dessus celui-ci (la chaîne clignoterait).
            // On ne touche pas au compteur : ce n'est pas un échec réseau.
            cancelRetry()
            if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
            emit("buffering", true)
            openCurrent(if (vodMode) lastKnownPos else null)
        }
    }

    /**
     * Le nom renvoyé par FFmpeg est « ffmpeg » + version + codec
     * (ex. « ffmpeg6.0-aac »). Un décodeur de box ressemble à
     * « c2.android.aac.decoder » ou « OMX.google.aac.decoder » : il ne
     * contient pas « ffmpeg ».
     */
    override fun onAudioDecoderInitialized(
        eventTime: AnalyticsListener.EventTime,
        decoderName: String,
        initializedTimestampMs: Long,
        initializationDurationMs: Long,
    ) {
        // Compté AVANT le filtre de session : un décodeur vivant est vivant,
        // même s'il appartient à l'ancienne chaîne.
        noteDecoderOpened()
        if (!fresh(eventTime)) return
        ffmpegAudioActive = decoderName.contains("ffmpeg", ignoreCase = true)
        diag = diag.copy(decoder = decoderName)
    }

    override fun onAudioDecoderReleased(eventTime: AnalyticsListener.EventTime, decoderName: String) {
        noteDecoderClosed()
        if (!fresh(eventTime)) return
        if (decoderName.contains("ffmpeg", ignoreCase = true)) {
            ffmpegAudioActive = false
        }
    }

    /**
     * Erreur de sortie son PENDANT que FFmpeg décode. Media3 précise que
     * ça ne veut pas toujours dire que la lecture a planté : ici on s'en
     * sert quand même comme signal de repli, parce qu'un AudioTrack qui
     * refuse le PCM de FFmpeg laisse la chaîne muette ou bloquée, et que
     * le décodeur de la box, lui, parle le dialecte de l'appareil.
     */
    override fun onAudioSinkError(eventTime: AnalyticsListener.EventTime, audioSinkError: Exception) {
        if (fresh(eventTime)) emit("audioDiag", "Erreur de la sortie son : ${audioSinkError.javaClass.simpleName}")
        if (!fresh(eventTime)) return
        if (ffmpegAudioActive) requestBoxAudioFallback(AacRoute.Reason.SINK_ERROR)
        else requestFfmpegAfterPlatformFailure()
    }

    /** Erreur du décodeur logiciel FFmpeg (DecoderException), même repli. */
    override fun onAudioCodecError(eventTime: AnalyticsListener.EventTime, audioCodecError: Exception) {
        if (fresh(eventTime)) emit("audioDiag", "Erreur du décodeur son : ${audioCodecError.javaClass.simpleName}")
        if (!fresh(eventTime)) return
        if (ffmpegAudioActive) requestBoxAudioFallback(AacRoute.Reason.CODEC_ERROR)
        else requestFfmpegAfterPlatformFailure()
    }

    /**
     * L'essai « décodeur de la box » a échoué. On revient à FFmpeg pour
     * CETTE ouverture. Le réglage reste allumé : la chaîne suivante
     * réessaiera la box. On ne boucle pas (voir [platformAacGaveUp]).
     */
    private fun requestFfmpegAfterPlatformFailure() {
        if (!AppForeground.allowsReopen()) {
            refuseReopen()
            return
        }
        if (!AudioFixes.preferPlatformAac || platformAacGaveUp || released) return
        if (ffmpegAudioActive) return
        platformAacGaveUp = true
        ffmpegWatchToken++
        diag = diag.copy(
            routeNote = "Le décodeur AAC de la box a échoué. Repli FFmpeg pour cette ouverture.",
        )
        val session = sessions.generation
        handler.post {
            if (released || session != sessions.generation) return@post
            cancelRetry()
            if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
            emit("buffering", true)
            openCurrent(if (vodMode) lastKnownPos else null)
        }
    }

    // ---- diagnostic du son (lecture seule) ---------------------------------

    /** Format du flux audio REÇU (avant décodage). */
    override fun onAudioInputFormatChanged(
        eventTime: AnalyticsListener.EventTime,
        format: Format,
        decoderReuseEvaluation: DecoderReuseEvaluation?,
    ) {
        if (!fresh(eventTime)) return
        fun known(v: Int) = if (v == Format.NO_VALUE || v < 0) 0 else v
        diag = diag.copy(
            mime = format.sampleMimeType,
            codecs = format.codecs,
            inSampleRate = known(format.sampleRate),
            inChannels = known(format.channelCount),
            bitrate = known(format.bitrate),
        )
    }

    /** Ce qui part réellement vers la sortie son : on envoie le bilan. */
    override fun onAudioTrackInitialized(
        eventTime: AnalyticsListener.EventTime,
        audioTrackConfig: AudioSink.AudioTrackConfig,
    ) {
        noteTrackOpened()
        if (!fresh(eventTime)) return
        diag = diag.copy(
            outSampleRate = audioTrackConfig.sampleRate,
            outChannels = Integer.bitCount(audioTrackConfig.channelConfig),
            outEncoding = encodingName(audioTrackConfig.encoding),
            passthrough = !Util.isEncodingLinearPcm(audioTrackConfig.encoding),
            clearVoice = clearVoiceEnabled,
        )
        sendAudioDiag()
    }

    /** L'AudioTrack est rendu (stop, zap, libération) : un vivant de moins. */
    override fun onAudioTrackReleased(
        eventTime: AnalyticsListener.EventTime,
        audioTrackConfig: AudioSink.AudioTrackConfig,
    ) {
        noteTrackClosed()
        if (!released) {
            emit(
                "audioDiag",
                "AudioTrack rendu. Pistes encore vivantes : ${PlayerCensus.tracksAlive()}.",
            )
        }
    }

    /** Numéro de session audio Android : un numéro qui change = un AudioTrack neuf. */
    override fun onAudioSessionIdChanged(eventTime: AnalyticsListener.EventTime, audioSessionId: Int) {
        if (!fresh(eventTime)) return
        emit("audioDiag", "Session audio Android n°$audioSessionId")
    }

    /**
     * Media3 (mode repli) retient la lecture sur une perte de focus passagère.
     * On le dit, pour que la fiche montre d'où vient un silence.
     */
    override fun onPlaybackSuppressionReasonChanged(eventTime: AnalyticsListener.EventTime, reason: Int) {
        if (!fresh(eventTime)) return
        if (reason == Player.PLAYBACK_SUPPRESSION_REASON_TRANSIENT_AUDIO_FOCUS_LOSS) {
            emit("audioDiag", "Focus audio (Media3) : perte passagère → lecture retenue par Android.")
        }
    }

    override fun onPlayWhenReadyChanged(eventTime: AnalyticsListener.EventTime, playWhenReady: Boolean, reason: Int) {
        if (!fresh(eventTime)) return
        if (reason == Player.PLAY_WHEN_READY_CHANGE_REASON_AUDIO_FOCUS_LOSS) {
            emit("audioDiag", "Focus audio (Media3) : PERDU → lecture mise en pause par Android.")
        }
    }

    /** Coupure de la sortie son (craquement / trou). Bilan au plus toutes les 30 s. */
    override fun onAudioUnderrun(
        eventTime: AnalyticsListener.EventTime,
        bufferSize: Int,
        bufferSizeMs: Long,
        elapsedSinceLastFeedMs: Long,
    ) {
        if (!fresh(eventTime)) return
        diag = diag.copy(underruns = diag.underruns + 1)
        val now = SystemClock.elapsedRealtime()
        if (now - diagLastUnderrunSentMs >= 30_000L) {
            diagLastUnderrunSentMs = now
            sendAudioDiag()
        }
    }

    /** Les quatre sondes s'allument ensemble. Coupées, chacune renvoie NOT_SET. */
    private fun setProbeEnabled(on: Boolean) {
        probeDecoder.enabled = on
        probeVoice.enabled = on
        probeSilence.enabled = on
        probeSink.enabled = on
    }

    /**
     * Appelé depuis le fil audio. On ne touche [diag] que sur le fil
     * principal : le lecteur le lit aussi pour envoyer le rapport.
     * [spectrum] reste la sonde décodeur, pour les règles déjà écrites.
     * Les quatre chiffres sont dans [AudioSnapshot.stages].
     */
    private fun onProbe(stage: String, judged: AudioSpectrum.Judgement) {
        handler.post {
            if (released) return@post
            val byId = mutableMapOf<String, AudioStages.Reading>()
            for (existing in diag.stages) byId[existing.id] = existing
            byId[stage] = AudioStages.Reading(stage, judged)
            val ordered = ArrayList<AudioStages.Reading>(AudioStages.ORDER.size)
            for (id in AudioStages.ORDER) {
                val reading = byId[id] ?: continue
                ordered.add(reading)
            }
            val decoder = ordered.firstOrNull { it.id == AudioStages.DECODER }?.judgement
            diag = diag.copy(
                stages = ordered,
                spectrum = decoder ?: ordered.firstOrNull()?.judgement,
            )
            sendAudioDiag()
        }
    }

    private fun sendAudioDiag() {
        val audible = try {
            player.isPlaying
        } catch (_: RuntimeException) {
            false
        }
        val live = diag.copy(
            clearVoice = clearVoiceEnabled,
            skipSilence = player.skipSilenceEnabled,
            playbackSpeed = player.playbackParameters.speed,
            cycle = currentUrl?.let { PlayerCensus.snapshot(AacRoute.key(it), boxFailure) },
            probeRequested = AudioFixes.probe,
            probeInChain = probeDecoder.lastAccepted,
            probeFrames = probeDecoder.usefulFrames,
            probeReject = if (AudioFixes.probe) probeDecoder.lastReject else null,
            playback = ownerNow(),
            routeLine = AudioRouteState.pathLine(currentFacts()),
            playerAudible = audible,
        )
        diag = live
        // Le corps, sans la ligne « sortie de la box » : elle ne change
        // pas, et l'ajouter seulement la première fois faisait croire
        // qu'une deuxième fiche était différente.
        val body = AudioDiagnosis.redact(buildString {
            append(AudioDiagnosis.describe(live))
            for (v in AudioDiagnosis.verdicts(diag)) append("\n→ ").append(v)
            append("\n").append(AudioDiagnosis.report(diag))
        })
        if (body == lastDiagText) return
        lastDiagText = body
        val text = if (!diagCapsSent) {
            diagCapsSent = true
            body + "\n" + outputCaps
        } else {
            body
        }
        emit("audioDiag", text)
    }

    private fun encodingName(encoding: Int): String = when (encoding) {
        C.ENCODING_PCM_16BIT -> "PCM 16 bits"
        C.ENCODING_PCM_FLOAT -> "PCM flottant"
        C.ENCODING_PCM_24BIT -> "PCM 24 bits"
        C.ENCODING_PCM_32BIT -> "PCM 32 bits"
        C.ENCODING_AC3 -> "AC-3"
        C.ENCODING_E_AC3, C.ENCODING_E_AC3_JOC -> "E-AC-3"
        C.ENCODING_DTS -> "DTS"
        C.ENCODING_DTS_HD -> "DTS-HD"
        C.ENCODING_DOLBY_TRUEHD -> "TrueHD"
        else -> "codage $encoding"
    }

    // ---- cycle de vie -------------------------------------------------------

    override fun dispose() {
        beginDispose(null)
    }

    /** Both Flutter disposal entry points use the same application-looper gate. */
    private fun releasePlayer() {
        beginDispose(null)
    }

    private fun beginDispose(result: MethodChannel.Result?) {
        val applicationLooper = player.applicationLooper
        if (Looper.myLooper() !== applicationLooper) {
            // Do not call ExoPlayer or mutate lifecycle state from a platform thread.
            // This handler is separate from the playback handler cleared below.
            val posted = Handler(applicationLooper).postAtFrontOfQueue {
                beginDispose(result)
            }
            if (!posted) {
                result?.error("dispose_looper_stopped", "Player application looper is stopped", null)
            }
            return
        }
        if (released) {
            result?.success(null)
            return
        }
        if (disposeStarted) {
            if (result != null) disposeResult = result
            return
        }
        // All calls are serialized above. Set the guard before any callbacks/stop.
        recordingTap?.end("disposed")
        disposeStarted = true
        disposeResult = result
        try { player.removeAnalyticsListener(this) } catch (_: RuntimeException) {}
        try { player.clearVideoFrameMetadataListener(frameClock) } catch (_: RuntimeException) {}
        cancelRetry()
        audioGate.cancel()
        openDeferred = false
        waitToken++
        surfaceWaitToken++
        ffmpegWatchToken++
        abandonOwnFocus()
        unwatchOtherPlaybacks()
        clearFrameRateMode()
        discardHeldFrame()
        try {
            player.volume = AudioHandoff.VOLUME_SILENT
            player.playWhenReady = false
        } catch (_: RuntimeException) {
            // Stop/release must still run when muting fails.
        }
        // Do not wait for an analytics callback after unregistering its listener.
        // release() is the native teardown barrier; counters are settled afterwards.
        finishDispose()
    }

    private fun finishDispose() {
        check(Looper.myLooper() === player.applicationLooper) {
            "Player disposal must run on its application looper"
        }
        if (released) return
        disposeWaitToken++
        PlayerCensus.unwatchTracks(trackWatcher)
        // Block late retries, metadata and deferred fallback callbacks before release.
        released = true
        resetOutputSizeMeasurement()
        handler.removeCallbacksAndMessages(null)
        if (foregroundId >= 0) {
            AppForeground.unwatch(foregroundId)
            foregroundId = -1
        }
        if (playerKey >= 0) {
            owners.unregister(playerKey)
            playerKey = -1
        }
        val target = player
        val applicationLooper = target.applicationLooper
        val hadVideoEffects = glBound
        val playerReleaseConfirmed = VideoRelease.attempt(
            // Detach the consumer; do NOT release the framework-owned Surface.
            clearSurface = { target.clearVideoSurface() },
            releasePlayer = {
                try {
                    // Never call setVideoEffects on the direct path: even an empty
                    // list initializes an effects pipeline. On Android 10 and older,
                    // clear only an already-installed, now-unused effect chain.
                    if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.Q && hadVideoEffects) {
                        try {
                            target.setVideoEffects(emptyList())
                        } catch (_: RuntimeException) {
                            // A failed effect update must not skip stop/release.
                        }
                    }
                    target.stop()
                } finally {
                    // Exactly one call, also when stop() throws.
                    target.release()
                }
            },
        )
        PlayerCensus.playerReleased()
        proxyMedia.clear()
        if (playerReleaseConfirmed && (audioDecodersHere > 0 || audioTracksHere > 0)) {
            forceCloseOurAudio("Libération native terminée : compteurs audio soldés après release.")
        }
        val playbackLease = aiPlaybackLease
        aiPlaybackLease = null
        // Media3 owns its input SurfaceTexture/EGL objects and releases them on
        // its internal processor thread. We must never destroy them ourselves.
        // Defer our UI bookkeeping until release has returned, using a handler
        // that was NOT emptied by removeCallbacksAndMessages above.
        Handler(applicationLooper).post {
            surfaceView.holder.removeCallback(surfaceCallback)
            if (playerReleaseConfirmed) playbackLease?.close()
        }
        // On failure, keep the opaque GPU lease registered in AiPictureEngine.
        // A failed release must not permit another idle GPU benchmark.
        channel.setMethodCallHandler(null)
        val pending = disposeResult
        disposeResult = null
        try {
            if (playerReleaseConfirmed) {
                pending?.success(null)
            } else {
                pending?.error("player_release_failed", "Native player release was not confirmed", null)
            }
        } catch (_: RuntimeException) {
            // A closed Flutter channel must not cause another native release.
        }
    }

    /**
     * Branche le lecteur sur la surface SANS la détacher entre deux
     * chaînes. Toute l'image, bandes noires si ce n'est pas du 16:9 :
     * on ne rogne pas.
     */
    private fun attachToSurface(target: ExoPlayer) {
        // Cet appel précède TOUT prepare, y compris après un changement de
        // moteur. On branche la SurfaceView tout de suite (Media3 attend
        // surfaceCreated), MAIS on n'appelle PAS setVideoEffects ici :
        // sous Flutter la surface est encore absente ou 0×0. Les effets
        // (contraste allumé seulement) partent dans [bindGlIfNeeded], juste
        // avant prepare, une fois la surface réelle connue. Ne jamais
        // appeler setVideoEffects (même vide) pour le chemin direct.
        contrastPipelineInstalled = useContrastPipeline(installFfmpegVideo)
        glBound = false
        glBindBroken = false
        bindingGl = false
        prepareQueued = false
        boundWidth = 0
        boundHeight = 0
        target.setVideoScalingMode(C.VIDEO_SCALING_MODE_SCALE_TO_FIT)
        target.setVideoSurfaceView(surfaceView)
        target.addAnalyticsListener(this)
        target.setVideoFrameMetadataListener(frameClock)
        target.skipSilenceEnabled = false
        target.playWhenReady = true
        ffmpegRendererInstalled = installFfmpegVideo
        refreshOutputReady()
    }

    /**
     * Installe le contraste + l'IA sur une surface déjà mesurable.
     * @return true si l'appelant peut prepare() maintenant.
     */
    private fun bindGlIfNeeded(): Boolean {
        if (glBound || !contrastPipelineInstalled || glBindBroken) return !glBindBroken
        if (!refreshOutputReady()) return false
        contrastEffect.setEnabled(contrastRequested, hardwareAllows = true)
        val aiEffect = aiPicture.newEffect(
            hdrOrDrm = { aiHdrOrDrm },
            framesPerSecond = { contentFps.toDouble() },
            sessionId = { aiSessionId },
            sourceKnown = { aiSourceKnown },
            // Seule une surface réellement plus grande justifie le ×2.
            // Un aperçu ou une géométrie inconnue restent en natif.
            allowUpscale = { width, height ->
                aiTargetWidth > width && aiTargetHeight > height
            },
            onStatus = { status ->
                handler.post {
                    if (!released && !disposeStarted && contrastPipelineInstalled &&
                        status.sessionId == aiSessionId) {
                        emit("aiPicture", status.toMap())
                    }
                }
            },
        )
        bindingGl = true
        try {
            // Surface déjà posée par [attachToSurface]. Les effets
            // ensuite, jamais l'inverse : sinon la résolution de sortie
            // reste 0 (issue Media3, écran noir, audio seul).
            // Pas de LanczosResample ici. Mesure API 29 (flux Mux, piste
            // 1920×1080) : l'ajouter faisait perdre la surface au décodeur
            // matériel (nativeWindowConnect -22) et basculait sur le
            // décodeur logiciel, image rognée. Le scaleToFit de Media3
            // reste disponible ; ce graphe-ci ne le supporte pas sans
            // dégrader. L'échelle reste celle de la surface (SCALE_TO_FIT,
            // sans rognage).
            player.setVideoEffects(listOf(aiEffect, contrastEffect))
        } catch (_: RuntimeException) {
            bindingGl = false
            glBindBroken = true
            handler.post {
                if (!released && !disposeStarted) requestContrastDirectFallback("processing_error")
            }
            return false
        }
        bindingGl = false
        glBound = true
        val frame = surfaceView.holder.surfaceFrame
        boundWidth = frame.width()
        boundHeight = frame.height()
        return true
    }

    /** true si la surface courante peut recevoir le graphe GL. */
    private fun refreshOutputReady(): Boolean {
        val holder = surfaceView.holder
        val frame = holder.surfaceFrame
        val surface = holder.surface
        outputReady = GlSurfaceGate.effectsReady(
            surfaceValid = surface != null && surface.isValid,
            width = frame.width(),
            height = frame.height(),
        )
        return outputReady
    }

    private fun onOutputSurfaceChanged() {
        if (released || disposeStarted || bindingGl || !::player.isInitialized) return
        // Posté : le callback Media3 (enregistré après le nôtre) doit
        // d'abord recevoir la surface et sa taille. Préparer dans CE
        // callback installerait le GL avant que le lecteur ait une sortie.
        handler.post {
            if (released || disposeStarted || !::player.isInitialized) return@post
            if (!refreshOutputReady()) return@post
            if (glBound) {
                val frame = surfaceView.holder.surfaceFrame
                // Taille différente de celle figée dans le graphe : la sortie
                // GL 1.5.1 reste noire. On laisse MediaCodec dessiner en direct.
                if (frame.width() != boundWidth || frame.height() != boundHeight) {
                    requestContrastDirectFallback("surface")
                }
                return@post
            }
            // Tampon 4K éventuel AVANT le graphe. setFixedSize recrée la
            // surface : on attend le callback suivant pour préparer.
            if (applyPendingBufferSize()) return@post
            if (prepareQueued) flushQueuedPrepare()
        }
    }

    /**
     * @return true si le tampon vient de changer : la surface va être
     * recréée, il ne faut pas préparer sur l'ancienne.
     */
    private fun applyPendingBufferSize(): Boolean {
        if (GlSurfaceGate.resizeWouldBlank(glBound)) return false
        val before = contrastSurfaceBuffer
        updateContrastSurfaceSize()
        return contrastSurfaceBuffer != before && contrastSurfaceBuffer != null
    }

    private fun queueOrPrepare(startPositionMs: Long?) {
        if (released || disposeStarted) return
        queuedStartMs = startPositionMs
        if (waitForSurface || (contrastPipelineInstalled && !glBound && !glBindBroken)) {
            prepareQueued = true
            if (!refreshOutputReady() || applyPendingBufferSize()) {
                armSurfaceTimeout()
                return
            }
            flushQueuedPrepare()
            return
        }
        prepareQueued = false
        surfaceWaitToken++
        finishPrepare()
    }

    private fun flushQueuedPrepare() {
        if (!prepareQueued || released || disposeStarted) return
        val surfaceReady = refreshOutputReady()
        val decision = SurfacePrepareGate.decide(
            waitForSurface = waitForSurface,
            surfaceReady = surfaceReady,
            pending = prepareQueued,
            current = !waitForSurface ||
                (!suspended && !castSuspended && AppForeground.allowsReopen()),
        )
        if (decision == SurfacePrepareGate.Decision.IGNORE) {
            prepareQueued = false
            surfaceWaitToken++
            return
        }
        if (decision != SurfacePrepareGate.Decision.PREPARE) return
        if (contrastPipelineInstalled && !glBound && !surfaceReady) return
        prepareQueued = false
        surfaceWaitToken++
        if (!bindGlIfNeeded()) {
            // Surface repartie entre-temps : on réarme l'attente.
            // Graphe refusé : le repli direct reconstruit le lecteur.
            if (!glBindBroken && contrastPipelineInstalled && !glBound) {
                prepareQueued = true
                armSurfaceTimeout()
            }
            return
        }
        finishPrepare()
    }

    private fun armSurfaceTimeout() {
        val token = ++surfaceWaitToken
        val session = sessions.generation
        handler.postDelayed({
            if (token != surfaceWaitToken || !prepareQueued || released || disposeStarted) return@postDelayed
            if (session != sessions.generation) return@postDelayed
            val surfaceReady = refreshOutputReady()
            val decision = SurfacePrepareGate.decide(
                waitForSurface = waitForSurface,
                surfaceReady = surfaceReady,
                pending = prepareQueued,
                current = !waitForSurface ||
                    (!suspended && !castSuspended && AppForeground.allowsReopen()),
                timedOut = true,
            )
            if (decision == SurfacePrepareGate.Decision.IGNORE) {
                prepareQueued = false
                surfaceWaitToken++
                return@postDelayed
            }
            if (decision == SurfacePrepareGate.Decision.FAIL) {
                // Échec borné, sans prepare sur PlaceholderSurface, ni retry
                // automatique qui reprendrait une pause. Le même écran fatal
                // propose Réessayer ; une nouvelle demande setUrl repart à zéro.
                prepareQueued = false
                surfaceWaitToken++
                cancelRetry()
                ffmpegWatchToken++
                videoGaveUp = true
                abandonOwnFocus()
                aiPlaybackLease?.close()
                aiPlaybackLease = null
                emit("audioDiag", "Surface vidéo absente : ouverture annulée avant le décodage.")
                emit("reconnecting", false)
                emit("engineExhausted", "surface")
                return@postDelayed
            }
            if (surfaceReady) {
                flushQueuedPrepare()
                return@postDelayed
            }
            // Toujours pas de surface : préparer QUAND MÊME, sans GL.
            // Le décodeur écrit dès que la SurfaceView se crée. Le graphe
            // GL, lui, serait resté à 0×0 pour toute la lecture.
            prepareQueued = false
            if (contrastPipelineInstalled) {
                contrastBypassReason = contrastBypassReason ?: "surface"
                contrastPipelineInstalled = false
                emitImageCaps()
            }
            finishPrepare()
        }, if (waitForSurface) SurfacePrepareGate.WAIT_MS else GlSurfaceGate.SURFACE_WAIT_MS)
    }

    /** prepare() + playWhenReady. Le média est déjà posé par [prepareCurrent]. */
    private fun finishPrepare() {
        if (released || disposeStarted || !::player.isInitialized) return
        player.prepare()
        player.playWhenReady = preparePlayRequested && !pausedByFocus
        armVolumeTrace()
    }

    private fun emitImageCaps() {
        emit(
            "imageCaps",
            mapOf(
                "ffmpegVideo" to ffmpegVideoReady,
                "engine" to videoEngine.wire,
                // Nom historique du contrat Dart : capacité du chemin de
                // rendu, pas preuve que le décodeur utilise la puce matérielle.
                "contrastHardware" to contrastAvailable(),
                "contrastRequested" to contrastRequested,
                "contrastApplied" to contrastApplied(),
                "contrastReason" to contrastReason(),
            ),
        )
        emit("contrast", contrastApplied())
        emit("contrastReason", contrastReason())
    }

    /**
     * Le graphe GL n'existe que si la personne a demandé le contraste.
     * Contraste coupé = sortie directe MediaCodec → SurfaceView : même
     * une matrice identité dans le GL coûte une passe GPU par image, des
     * images perdues, et la reprise directe en cas de blocage.
     */
    private fun useContrastPipeline(ffmpegVideo: Boolean): Boolean =
        !ffmpegVideo && contrastRequested && contrastBypassReason == null

    private fun contrastAvailable(): Boolean =
        contrastPipelineInstalled && contrastBypassReason == null

    private fun contrastApplied(): Boolean =
        PictureTune.resolve(contrastRequested, contrastAvailable())

    private fun contrastReason(): String? = when {
        contrastBypassReason != null -> contrastBypassReason
        ffmpegRendererInstalled -> "ffmpeg"
        !contrastRequested -> "disabled"
        else -> null
    }

    /** Le chemin HDR/DRM direct n'a aucun shader pour annoncer son repli. */
    private fun emitNativeAiStatus() {
        if (contrastPipelineInstalled || released || disposeStarted || !sawFrame) return
        val reason = when (contrastBypassReason) {
            "hdr", "drm" -> "HDR_OR_DRM"
            "processing_error", "no_frames" -> "GL_FAILURE"
            else -> "NATIVE_RENDERER"
        }
        // Preuve d'inactivité seulement, après une vraie première image. Les
        // mesures source/sortie restent dans leurs événements indépendants.
        emit("aiPicture", mapOf("sessionId" to aiSessionId, "active" to false,
            "reason" to reason, "scale" to 1))
    }

    /** Le contraste SDR n'impose aucune conversion ou perte de métadonnées HDR. */
    private fun contrastDirectReason(format: Format): String? = PictureTune.directReason(
        isHdr = ColorInfo.isTransferHdr(format.colorInfo),
        hasDrm = format.drmInitData != null,
    )

    /** Ne pas limiter une sortie GL 4K à la résolution logique d'une interface TV. */
    @Suppress("DEPRECATION") // getRealSize garde l'écran logique entier, même en PiP.
    private fun updateContrastSurfaceSize() {
        // Après le graphe, setFixedSize détruit la surface et l'image
        // ne revient pas (Media3 1.5.1). On garde le tampon déjà choisi.
        if (released || disposeStarted || GlSurfaceGate.resizeWouldBlank(glBound)) return
        val size = if (contrastPipelineInstalled) try {
            val display = surfaceView.display ?: findActivity(appContext)?.windowManager?.defaultDisplay
            val logical = Point()
            if (display != null) display.getRealSize(logical)
            else {
                logical.x = appContext.resources.displayMetrics.widthPixels
                logical.y = appContext.resources.displayMetrics.heightPixels
            }
            val physical = if (display != null) Util.getCurrentDisplayModeSize(appContext, display)
                else Util.getCurrentDisplayModeSize(appContext)
            VideoSurfaceSize.forContrast(
                pipelineInstalled = true,
                viewWidth = surfaceView.width,
                viewHeight = surfaceView.height,
                logicalWidth = logical.x,
                logicalHeight = logical.y,
                physicalWidth = physical.x,
                physicalHeight = physical.y,
            )
        } catch (_: RuntimeException) {
            null
        } else null
        aiTargetWidth = size?.width ?: surfaceView.width
        aiTargetHeight = size?.height ?: surfaceView.height
        if (size == contrastSurfaceBuffer) return
        contrastSurfaceBuffer = size
        if (size == null) surfaceView.holder.setSizeFromLayout()
        else surfaceView.holder.setFixedSize(size.width, size.height)
    }

    /**
     * Reconstruit réellement sans GL ; vider les effets laisserait le même
     * processeur en place. Une seule tentative par URL, annulée si la personne
     * zappe, quitte l'app ou donne la lecture au Cast pendant le callback.
     */
    private fun requestContrastDirectFallback(reason: String): Boolean {
        if (!contrastPipelineInstalled || released || disposeStarted) return false
        if (contrastFallbackPosted) return true
        if (contrastBypassReason != null || released || currentUrl == null) return false
        if (!AppForeground.allowsReopen() || castSuspended) return false
        contrastBypassReason = reason
        aiHdrOrDrm = true
        contrastFallbackPosted = true
        emitImageCaps()
        val token = sessions.generation
        val source = currentUrl
        handler.post {
            if (released || disposeStarted || token != sessions.generation || source != currentUrl) return@post
            contrastFallbackPosted = false
            if (!AppForeground.allowsReopen() || castSuspended) return@post
            cancelRetry()
            val focusPause = pausedByFocus
            val playRequested = player.playWhenReady || focusPause
            val resumeAt = if (vodMode) player.currentPosition.coerceAtLeast(lastKnownPos) else 0L
            emit("reopen", null)
            if (vodMode) lastKnownPos = resumeAt
            rebuildPlayer()
            openCurrent(
                if (vodMode) resumeAt else null,
                preservePlayRequested = playRequested,
                preserveFocusPause = focusPause,
            )
        }
        return true
    }

    /**
     * Contraste changé pendant une lecture : rouvrir la même chaîne pour
     * que openCurrent reconstruise le lecteur avec (ou sans) le graphe GL.
     * Même garde que le repli : pas dehors, pas pendant le Cast. Un lecteur
     * encore IDLE (ouverture différée, erreur) sera aligné à sa réouverture.
     */
    private fun reopenForContrastPipeline() {
        if (!::player.isInitialized || released || disposeStarted || currentUrl == null) return
        if (player.playbackState == Player.STATE_IDLE) return
        if (!AppForeground.allowsReopen() || castSuspended) return
        cancelRetry()
        val focusPause = pausedByFocus
        val playRequested = player.playWhenReady || focusPause
        val resumeAt = if (vodMode) player.currentPosition.coerceAtLeast(lastKnownPos) else 0L
        emit("reopen", null)
        if (vodMode) lastKnownPos = resumeAt
        openCurrent(
            if (vodMode) resumeAt else null,
            preservePlayRequested = playRequested,
            preserveFocusPause = focusPause,
        )
    }

    private fun emitEngine(rejected: String? = null) {
        val payload = HashMap<String, Any?>()
        payload["name"] = videoEngine.wire
        payload["ffmpegVideo"] = ffmpegVideoReady
        if (rejected != null) payload["rejected"] = rejected
        emit("engine", payload)
    }

    /** Revenir au choix de la personne, sans rouvrir (setUrl le fait). */
    private fun restorePreferredEngine() {
        if (videoEngine == preferredEngine &&
            preferSoftwareVideo == (preferredEngine == VideoEngine.SOFTWARE) &&
            ffmpegRendererInstalled == (preferredEngine == VideoEngine.FFMPEG && ffmpegVideoReady) &&
            contrastPipelineInstalled == useContrastPipeline(
                preferredEngine == VideoEngine.FFMPEG && ffmpegVideoReady,
            )
        ) {
            return
        }
        videoEngine = preferredEngine
        preferSoftwareVideo = preferredEngine == VideoEngine.SOFTWARE
        val wantFfmpeg = preferredEngine == VideoEngine.FFMPEG && ffmpegVideoReady
        if (wantFfmpeg != ffmpegRendererInstalled ||
            contrastPipelineInstalled != useContrastPipeline(wantFfmpeg)
        ) {
            installFfmpegVideo = wantFfmpeg
            rebuildPlayer()
        }
        emitEngine()
        emitImageCaps()
    }

    /**
     * Change le moteur. [reopen] relance le flux en cours. On prévient
     * Dart (`reopen`) AVANT, pour que le carton de chaîne couvre la
     * surface : pas de flash noir.
     */
    private fun applyEngine(next: VideoEngine, reopen: Boolean) {
        if (next == VideoEngine.FFMPEG && !ffmpegVideoReady) {
            emitEngine(rejected = "ffmpeg")
            return
        }
        val changed = next != videoEngine
        videoEngine = next
        preferSoftwareVideo = next == VideoEngine.SOFTWARE
        val wantFfmpeg = next == VideoEngine.FFMPEG && ffmpegVideoReady
        if (wantFfmpeg != ffmpegRendererInstalled) {
            installFfmpegVideo = wantFfmpeg
            rebuildPlayer()
        }
        emitEngine()
        emitImageCaps()
        if (reopen && changed && currentUrl != null && !released) {
            emit("reopen", null)
            if (vodMode && player.currentPosition > 0) lastKnownPos = player.currentPosition
            openCurrent(if (vodMode) lastKnownPos else null)
        }
    }

    /**
     * Nouveau lecteur, MÊME surface : FFmpeg vidéo ou sortie du pipeline
     * de contraste. Matériel et logiciel Android partagent le même rendu.
     */
    private fun rebuildPlayer() {
        if (!::player.isInitialized || released || disposeStarted) return
        val old = player
        val oldUsedGl = contrastPipelineInstalled
        val next = buildConfiguredPlayer()
        // Paramètres immuables de la lecture en cours : le repli HDR/DRM/GL
        // ne doit pas perdre les langues, les pistes ou leur désactivation.
        // setUrl a déjà retiré les overrides si l'adresse a réellement changé.
        next.trackSelectionParameters = old.trackSelectionParameters
        PlayerCensus.playerCreated()
        player = next
        // L'ancien lecteur va perdre son écouteur : son onAudioTrackReleased
        // n'arriverait plus. On solde le compteur maintenant. Un callback
        // en retard est ignoré (piste « due »).
        forceCloseOurAudio(
            "Moteur vidéo : AudioTrack de l'ancien lecteur compté rendu.",
        )
        try {
            old.removeAnalyticsListener(this)
            old.clearVideoFrameMetadataListener(frameClock)
        } catch (_: RuntimeException) {
        }
        // L'ancien lecteur lâche la SurfaceView AVANT que le nouveau s'y
        // branche.
        try {
            old.stop()
            old.clearVideoSurface()
            old.release()
        } catch (_: RuntimeException) {
        }
        PlayerCensus.playerReleased()
        // Un graphe GL bloqué garde la file d'images de la SurfaceView même
        // après release() (délais de libération Media3 dépassés). Mesuré sur
        // API 29 : le décodeur du lecteur suivant reçoit alors « connect:
        // already connected », Decoder init failed, et la chaîne tombe en
        // erreur. Masquer puis réafficher la vue détruit cette surface et en
        // crée une neuve, sans producteur (surfaceDestroyed / surfaceCreated
        // de la doc SurfaceView).
        if (oldUsedGl) renewVideoSurface()
        attachToSurface(next)
    }

    /** Nouvelle surface (nouvelle file d'images) pour la même SurfaceView. */
    private fun renewVideoSurface() {
        if (surfaceView.visibility != View.VISIBLE) return
        surfaceView.visibility = View.GONE
        surfaceView.visibility = View.VISIBLE
    }

    private fun resetPictureClock() {
        glZeroSinceMs = 0L
        resetOutputSizeMeasurement()
        resetVideoCadence()
        emit("videoQualityReset", null)
        renderedFrames.set(0)
        lastFrameAtMs = 0L
        videoDecoderReady = false
        decoderReadyAtMs = 0L
    }

    private fun considerPictureFallback() {
        if (released || videoGaveUp || videoFallbackPosted || contrastFallbackPosted) return
        if (!::player.isInitialized) return
        // Dehors, l'image est partie : ce n'est pas un décodeur à changer.
        if (!AppForeground.allowsReopen()) return
        val now = SystemClock.elapsedRealtime()
        val ready = player.playbackState == Player.STATE_READY
        val buffering = player.playbackState == Player.STATE_BUFFERING
        val frames = renderedFrames.get()
        val black = PictureHealth.black(
            decoderReady = videoDecoderReady,
            framesRendered = frames,
            playbackReady = ready,
            buffering = buffering,
            elapsedMs = if (decoderReadyAtMs == 0L) 0L else now - decoderReadyAtMs,
        )
        val frozen = PictureHealth.frozen(
            framesRendered = frames,
            playing = player.isPlaying,
            buffering = buffering,
            msSinceLastFrame = if (lastFrameAtMs == 0L) 0L else now - lastFrameAtMs,
        )
        if (black || frozen) {
            // Une texture GL bloquée doit d'abord pouvoir rendre la main
            // au chemin direct, avant d'accuser le décodeur de la box.
            if (!requestContrastDirectFallback("no_frames")) {
                takeVideoFallback(PictureSignal.BLACK_OR_FROZEN)
            }
        }
    }

    /**
     * @return true si on a traité l'échec (bascule, ou plus aucun moteur).
     * Le réseau continue alors son chemin habituel seulement si on
     * renvoie false.
     */
    private fun takeVideoFallback(signal: PictureSignal): Boolean {
        if (!AppForeground.allowsReopen()) {
            refuseReopen()
            return true
        }
        if (released || videoGaveUp) return videoGaveUp
        val decision = DecoderFallback.next(
            videoEngine,
            signal,
            ffmpegVideoReady,
            triedEngines,
        )
        if (!decision.reopen) {
            if (decision.giveUp) {
                videoGaveUp = true
                // Pas « error » : Dart rouvrirait l'URL et remettrait le
                // matériel, donc la même panne en boucle. L'écran montre
                // l'échec et attend « Réessayer ».
                emit("engineExhausted", videoEngine.wire)
            }
            return decision.giveUp
        }
        if (videoFallbackPosted) return true
        videoFallbackPosted = true
        triedEngines.add(videoEngine)
        val session = sessions.generation
        val next = decision.engine
        handler.post {
            videoFallbackPosted = false
            if (released || session != sessions.generation) return@post
            cancelRetry()
            applyEngine(next, reopen = true)
        }
        return true
    }

    /**
     * Piste vidéo fixe (pas le ladder HLS). Une fois par chaîne.
     * Le HLS adaptatif reste à Media3 : on ne fige pas un débit.
     */
    private fun maybeChooseVideo(tracks: Tracks) {
        if (videoChosenForSession) return
        if (tracks.groups.any { it.type == C.TRACK_TYPE_VIDEO &&
                player.trackSelectionParameters.overrides.containsKey(it.mediaTrackGroup) }) {
            videoChosenForSession = true
            return
        }
        val videos = ArrayList<VideoCandidate>()
        tracks.groups.forEachIndexed { gi, g ->
            if (g.type != C.TRACK_TYPE_VIDEO) return@forEachIndexed
            // Plusieurs pistes ne signifient pas que le décodeur peut
            // basculer entre elles de manière adaptative.
            val adaptive = g.isAdaptiveSupported
            for (i in 0 until g.length) {
                if (!g.isTrackSupported(i)) continue
                val f = g.getTrackFormat(i)
                videos.add(
                    VideoCandidate(
                        group = gi,
                        index = i,
                        width = positive(f.width),
                        height = positive(f.height),
                        bitrate = positive(f.bitrate),
                        frameRate = if (f.frameRate > 0f) f.frameRate else 0f,
                        mime = f.sampleMimeType,
                        selected = g.isTrackSelected(i),
                        adaptive = adaptive,
                    ),
                )
            }
        }
        if (videos.isEmpty()) return
        val bandwidth = VideoTrackChoice.bandwidthForChoice(bitrateEstimate, bytesLoaded)
        val pick = VideoTrackChoice.pick(videos, bandwidth, screenHeightPx())
        val fixed = videos.count { !it.adaptive }
        if (pick == null) {
            if (player.playbackState == Player.STATE_READY || fixed < 2) {
                videoChosenForSession = true
            }
            return
        }
        videoChosenForSession = true
        val token = sessions.generation
        handler.post {
            if (released || token != sessions.generation) return@post
            val groups = player.currentTracks.groups
            if (groups.any { it.type == C.TRACK_TYPE_VIDEO && it.isAdaptiveSupported && it.isSelected }) {
                return@post
            }
            // Le choix manuel a pu arriver entre la décision et ce callback.
            if (player.trackSelectionParameters.overrides.values.any { it.type == C.TRACK_TYPE_VIDEO }) {
                return@post
            }
            if (pick.group < 0 || pick.group >= groups.size) return@post
            val g = groups[pick.group]
            if (g.type != C.TRACK_TYPE_VIDEO || g.isAdaptiveSupported) return@post
            if (pick.index < 0 || pick.index >= g.length) return@post
            if (!g.isTrackSupported(pick.index)) return@post
            player.trackSelectionParameters = player.trackSelectionParameters
                .buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, false)
                .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, pick.index))
                .build()
        }
    }

    private fun positive(value: Int): Int = if (value > 0) value else 0

    private fun screenHeightPx(): Int {
        val fallback = surfaceView.height.takeIf { it > 0 }
            ?: appContext.resources.displayMetrics.heightPixels
        return try {
            // Media3 traite aussi les TV dont l'interface est en 1080p
            // alors que la SurfaceView peut réellement sortir en 4K.
            val display = surfaceView.display
            val size = if (display != null) {
                Util.getCurrentDisplayModeSize(appContext, display)
            } else {
                Util.getCurrentDisplayModeSize(appContext)
            }
            VideoTrackChoice.landscapeDisplayHeight(size.x, size.y, fallback)
        } catch (_: RuntimeException) {
            fallback
        }
    }

    @Suppress("DEPRECATION") // defaultDisplay : lu seulement pour la liste des modes
    private fun applyFrameRate(fps: Float) {
        if (!frameRateMatchEnabled) return
        val activity = findActivity(appContext) ?: return
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return
        val display = surfaceView.display ?: activity.windowManager.defaultDisplay
        val modes = display.supportedModes.map {
            DisplayModeOption(it.modeId, it.refreshRate, it.physicalWidth, it.physicalHeight)
        }
        // preferredDisplayModeId vaut souvent 0 (automatique), même si
        // la TV est déjà à la bonne cadence. Comparer le mode réel.
        val current = display.mode.modeId
        val pick = FrameRateMatch.pick(true, fps, modes, current) ?: return
        try {
            val attrs = activity.window.attributes
            val previous = attrs.preferredDisplayModeId
            attrs.preferredDisplayModeId = pick.id
            activity.window.attributes = attrs
            if (!frameRateModeApplied) previousPreferredDisplayModeId = previous
            frameRateModeApplied = true
        } catch (_: RuntimeException) {
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            try {
                surfaceView.holder.surface.setFrameRate(
                    fps,
                    Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE,
                    Surface.CHANGE_FRAME_RATE_ONLY_IF_SEAMLESS,
                )
            } catch (_: RuntimeException) {
                // L'indice de cadence est en plus du mode. S'il échoue,
                // le mode d'écran, lui, est déjà posé.
            }
        }
    }

    /** Rend la fréquence à la TV. On ne touche à la fenêtre que si ON l'a changée. */
    private fun clearFrameRateMode() {
        if (!frameRateModeApplied) return
        val activity = findActivity(appContext) ?: return
        try {
            val attrs = activity.window.attributes
            attrs.preferredDisplayModeId = previousPreferredDisplayModeId
            activity.window.attributes = attrs
        } catch (_: RuntimeException) {
            // On note quand même que ce n'est plus notre mode.
        }
        frameRateModeApplied = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            try {
                surfaceView.holder.surface.setFrameRate(
                    0f,
                    Surface.FRAME_RATE_COMPATIBILITY_DEFAULT,
                    Surface.CHANGE_FRAME_RATE_ALWAYS,
                )
            } catch (_: RuntimeException) {
            }
        }
    }

    private fun findActivity(start: Context): Activity? {
        var current: Context? = start
        while (current is ContextWrapper) {
            if (current is Activity) return current
            current = current.baseContext
        }
        return null
    }

    companion object {
        /**
         * Délai après setUrl avant de conclure que FFmpeg ne deviendra pas
         * prêt. Voir [armFfmpegReadyWatchdog].
         */
        private const val FFMPEG_READY_TIMEOUT_MS = 8_000L

        /**
         * FFmpeg chargé ? (bibliothèque native, UNE fois par processus). Si le
         * chargement échoue (architecture exotique), on reste sur les décodeurs
         * de la box, exactement comme avant.
         */
        private val ffmpegReady: Boolean by lazy {
            try {
                FfmpegLibrary.isAvailable()
            } catch (t: Throwable) {
                false
            }
        }

        /** FFmpeg sait-il lire l'AAC (HE-AAC compris) ? */
        private val ffmpegAac: Boolean by lazy {
            ffmpegReady && FfmpegLibrary.supportsFormat(MimeTypes.AUDIO_AAC)
        }

        /** FFmpeg sait-il lire le MP2 (MPEG-1 Layer II, très courant en IPTV) ? */
        private val ffmpegMp2: Boolean by lazy {
            ffmpegReady && FfmpegLibrary.supportsFormat(MimeTypes.AUDIO_MPEG_L2)
        }

        /**
         * Vrai seulement si le .so déclare un décodeur VIDÉO. Le binaire
         * Jellyfin 1.5.0+1 (son de la v104) n'a pas h264 / hevc / mpeg2 :
         * cet appel renvoie faux, et on ne construit pas le rendu vidéo.
         */
        val ffmpegVideoReady: Boolean by lazy {
            if (!ffmpegReady) return@lazy false
            try {
                FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H264) ||
                    FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_H265) ||
                    FfmpegLibrary.supportsFormat(MimeTypes.VIDEO_MPEG2)
            } catch (_: Throwable) {
                false
            }
        }

        /**
         * Tous les lecteurs vivants du processus. [claim] coupe les autres
         * avant qu'un nouveau ne sorte du son.
         */
        val owners: ExclusiveAudio = ExclusiveAudio()

        // Le repli AAC → box n'est PLUS un drapeau de processus : il est
        // par chaîne, dans [AacRoute], et par vue dans `forceBoxAacDecoder`.
    }
}

/**
 * Vrai si le panneau déclare au moins un mode HDR. Inconnu (pas d'écran
 * encore) : on répond vrai pour NE PAS aplatir un vrai flux HDR.
 */
@Suppress("DEPRECATION")
private fun panelSupportsHdr(context: Context): Boolean {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return false
    return try {
        var current: Context? = context
        var activity: Activity? = null
        while (current is android.content.ContextWrapper) {
            if (current is Activity) {
                activity = current
                break
            }
            current = current.baseContext
        }
        val display = activity?.windowManager?.defaultDisplay
            ?: (context.getSystemService(Context.WINDOW_SERVICE) as? WindowManager)?.defaultDisplay
        if (display == null) return true
        val types = display.hdrCapabilities?.supportedHdrTypes
        types != null && types.isNotEmpty()
    } catch (_: RuntimeException) {
        true
    }
}

/**
 * Fabrique de rendus : identique à Media3, SAUF pour la vidéo.
 *
 * Par défaut [installFfmpegVideo] est faux : la vidéo reste sur
 * MediaCodec (matériel, puis le logiciel Android si l'init échoue).
 * On n'ajoute le rendu FFmpeg QUE si la bibliothèque a dit qu'elle
 * sait décoder la vidéo. Le mode « extension » de Media3 est forcé
 * à OFF pour qu'il ne glisse pas FFmpeg tout seul devant l'image.
 * L'audio FFmpeg est ajouté à part, dans [NativeVideoView].
 */
@UnstableApi
private open class TvVideoRenderersFactory(
    private val appContext: Context,
    private val installFfmpegVideo: Boolean,
    private val hybridScope: HybridHdrScope,
    private val hybridDevice: String,
    private val hybridReport: (String) -> Unit,
) : DefaultRenderersFactory(appContext) {
    // Figé à la construction du lecteur : un écran HDR ne doit pas
    // perdre ses métadonnées au milieu d'une chaîne.
    private val toneMapHdrToSdr = !panelSupportsHdr(appContext)

    override fun getCodecAdapterFactory(): MediaCodecAdapter.Factory {
        val base = super.getCodecAdapterFactory()
        if (!toneMapHdrToSdr) return base
        return MediaCodecAdapter.Factory { configuration ->
            val format = configuration.format
            if (HdrToneMap.requestSdr(
                    displaySupportsHdr = false,
                    sdkInt = Build.VERSION.SDK_INT,
                    transferIsHdr = format.colorInfo?.let { ColorInfo.isTransferHdr(it) } == true,
                )
            ) {
                // Android 12+ : le décodeur convertit PQ/HLG vers le SDR
                // au lieu de sortir du noir sur un panneau non HDR.
                configuration.mediaFormat.setInteger(
                    MediaFormat.KEY_COLOR_TRANSFER_REQUEST,
                    MediaFormat.COLOR_TRANSFER_SDR_VIDEO,
                )
            }
            base.createAdapter(configuration)
        }
    }

    @Suppress("UNUSED_PARAMETER") // le mode extension est forcé à OFF plus bas
    override fun buildVideoRenderers(
        context: Context,
        extensionRendererMode: Int,
        mediaCodecSelector: MediaCodecSelector,
        enableDecoderFallback: Boolean,
        eventHandler: Handler,
        eventListener: VideoRendererEventListener,
        allowedVideoJoiningTimeMs: Long,
        out: ArrayList<Renderer>,
    ) {
        if (installFfmpegVideo) {
            out.add(
                ExperimentalFfmpegVideoRenderer(
                    allowedVideoJoiningTimeMs,
                    eventHandler,
                    eventListener,
                    /* maxDroppedFramesToNotify = */ 50,
                ),
            )
        }
        // Même construction que DefaultRenderersFactory (Media3 1.5.1, mode
        // extension OFF) : un seul rendu MediaCodec, mêmes paramètres. Seule
        // la classe change, pour voir passer chaque image compressée.
        out.add(
            HybridHdrVideoRenderer(
                context,
                getCodecAdapterFactory(),
                mediaCodecSelector,
                allowedVideoJoiningTimeMs,
                enableDecoderFallback,
                eventHandler,
                eventListener,
                MAX_DROPPED_VIDEO_FRAME_COUNT_TO_NOTIFY,
                hybridScope,
                hybridDevice,
                hybridReport,
            ),
        )
    }
}

/**
 * Rendu vidéo MediaCodec de Media3, avec le filtre « Dolby Vision + HDR10+ »
 * (logic/HybridHdr.kt) posé juste avant le décodeur.
 *
 * Tant qu'aucun niveau ne s'applique (box ordinaire, réglage coupé, flux
 * H.264…), [filter] est `null` et cette classe se comporte exactement comme
 * [MediaCodecVideoRenderer] : les deux méthodes ne font qu'appeler la sienne.
 *
 * Le niveau est relu à CHAQUE création de décodeur (zap, film, reprise) :
 * le réglage et l'interrupteur de repli arrivent de Flutter après la
 * construction du lecteur.
 */
@UnstableApi
private class HybridHdrVideoRenderer(
    context: Context,
    codecAdapterFactory: MediaCodecAdapter.Factory,
    mediaCodecSelector: MediaCodecSelector,
    allowedJoiningTimeMs: Long,
    enableDecoderFallback: Boolean,
    eventHandler: Handler,
    eventListener: VideoRendererEventListener,
    maxDroppedFramesToNotify: Int,
    private val scope: HybridHdrScope,
    private val device: String,
    private val report: (String) -> Unit,
) : MediaCodecVideoRenderer(
    context,
    codecAdapterFactory,
    mediaCodecSelector,
    allowedJoiningTimeMs,
    enableDecoderFallback,
    eventHandler,
    eventListener,
    maxDroppedFramesToNotify,
) {
    private var filter: HybridHdrFilter? = null
    private var decoder: String = ""

    // Vrai pour une source 4K : c'est là que le défaut existe, et là
    // seulement qu'on écrit « rien trouvé » (pas une ligne par chaîne HD).
    private var ultraHd = false

    // Ce qui a déjà été écrit pour ce décodeur : -1 = rien encore, sinon
    // 1 = Dolby Vision, 2 = HDR10+, 3 = les deux (0 = « rien trouvé »).
    private var toldContent = -1
    private var toldAction = 0

    // Saut dans le film : la prochaine image donnée au décodeur est celle
    // sur laquelle il repart. [fed] évite de compter le démarrage.
    private var fed = false
    private var afterSeek = false

    // Vrai seulement PENDANT le traitement d'un saut : le décodeur est
    // recréé au lieu d'être vidé (voir HybridHdr.freshDecoderAfterSeek).
    private var freshDecoderForSeek = false

    override fun onCodecInitialized(
        name: String,
        configuration: MediaCodecAdapter.Configuration,
        initializedTimestampMs: Long,
        initializationDurationMs: Long,
    ) {
        super.onCodecInitialized(name, configuration, initializedTimestampMs, initializationDurationMs)
        decoder = name
        toldContent = -1
        toldAction = 0
        fed = false
        afterSeek = false
        filter = try {
            val format = configuration.format
            ultraHd = format.width >= 3000 || format.height >= 1700
            val mode = HybridHdr.mode(scope)
            val path = HybridHdr.path(
                format.sampleMimeType,
                format.codecs,
                configuration.codecInfo.mimeType,
            )
            if (mode != null && path != null) HybridHdrFilter(mode, path) else null
        } catch (_: RuntimeException) {
            // Jamais d'échec de lecture à cause du filtre : sans lui, le
            // flux part tel quel, comme avant.
            null
        }
    }

    @Throws(ExoPlaybackException::class)
    override fun onPositionReset(positionUs: Long, joining: Boolean) {
        // [fed] : des images sont déjà parties au décodeur, c'est donc un
        // saut dans la lecture et pas son démarrage.
        val seek = fed
        freshDecoderForSeek = seek && HybridHdr.freshDecoderAfterSeek(filter?.mode, ultraHd)
        try {
            super.onPositionReset(positionUs, joining)
        } finally {
            // Jamais au-delà de ce saut : un rattrapage de retard, plus
            // tard, vide le décodeur comme Media3 l'a toujours fait.
            freshDecoderForSeek = false
        }
        // Après super : un décodeur recréé vient de remettre ce drapeau à zéro.
        if (seek) afterSeek = true
    }

    /**
     * Media3 appelle ceci pour vider le décodeur. Rendre « vrai » après
     * [releaseCodec] est son propre chemin pour les décodeurs qui ne
     * supportent pas d'être vidés : il en crée un neuf aussitôt.
     */
    override fun flushOrReleaseCodec(): Boolean {
        if (freshDecoderForSeek && codec != null) {
            releaseCodec()
            report(HybridHdrReport.FRESH_DECODER)
            return true
        }
        return super.flushOrReleaseCodec()
    }

    @Throws(ExoPlaybackException::class)
    override fun onQueueInputBuffer(buffer: DecoderInputBuffer) {
        val active = filter
        val data = buffer.data
        // Une image chiffrée (DRM) garde sa découpe d'octets : on n'y touche pas.
        if (active != null && data != null && !buffer.isEncrypted) {
            try {
                if (afterSeek) {
                    afterSeek = false
                    HybridHdrReport.afterSeek(HybridHdrFilter.firstPictureType(data))?.let(report)
                }
                fed = true
                active.process(data, buffer.isKeyFrame)
                tell(active)
            } catch (_: RuntimeException) {
                // Image que le filtre ne sait pas lire : il s'arrête pour
                // ce décodeur, la lecture continue sans lui.
                filter = null
                report("Correctif HDR arrêté pour cette lecture : image illisible par le filtre.")
            }
        }
        super.onQueueInputBuffer(buffer)
    }

    /** Écrit dans la boîte noire ce qui est nouveau, et rien d'autre. */
    private fun tell(active: HybridHdrFilter) {
        val content = (if (active.sawDolbyVision) 1 else 0) or (if (active.sawHdr10Plus) 2 else 0)
        if (content != 0) {
            if (content != toldContent) {
                toldContent = content
                report(HybridHdrReport.content(active, decoder, device))
            }
        } else if (toldContent == -1 && ultraHd && active.settled) {
            toldContent = 0
            report(HybridHdrReport.content(active, decoder, device))
        }
        val action = (if (active.removedDolbyVision > 0) 1 else 0) or
            (if (active.removedHdr10Plus > 0) 2 else 0)
        if (action != 0 && action != toldAction) {
            toldAction = action
            HybridHdrReport.action(active)?.let(report)
        }
    }
}
