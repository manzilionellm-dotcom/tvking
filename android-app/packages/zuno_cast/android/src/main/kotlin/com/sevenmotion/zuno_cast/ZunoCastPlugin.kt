package com.sevenmotion.zuno_cast

import android.app.UiModeManager
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.ResultReceiver
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import com.manzilionellm.tvking.GoogleCastApi
import com.manzilionellm.tvking.MulticastLockBridge
import com.manzilionellm.tvking.PlaybackForegroundService
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.MethodChannel

/** Le téléphone émet ; une box reste un lecteur. Aucun scan au démarrage. */
class ZunoCastPlugin : FlutterPlugin, ActivityAware {
    companion object {
        private const val PIP_CHANNEL = "com.manzilionellm.tvking/pip"
    }

    private var binding: FlutterPlugin.FlutterPluginBinding? = null
    private var capability: MethodChannel? = null
    private var playbackChannel: MethodChannel? = null
    private var cast: GoogleCastApi? = null
    private var multicast: MulticastLockBridge? = null
    private var handset = false
    private var activityLifecycle: Lifecycle? = null
    private var currentRelay: Int? = null

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        this.binding = binding
        val context = binding.applicationContext
        val mode = context.getSystemService(Context.UI_MODE_SERVICE) as UiModeManager
        // Une box AOSP peut n'annoncer ni le mode TV ni Leanback. L'absence
        // de ces deux signaux ne suffit donc pas à en faire un téléphone :
        // le Cast émetteur exige aussi un véritable écran tactile déclaré.
        // TV et Leanback restent prioritaires, même sur un écran tactile.
        // Les deux fiches Play ont une édition figée dans le manifeste signé.
        // Ce contrôle natif précède la création du SDK Cast et de son service.
        val edition = try {
            context.packageManager.getApplicationInfo(
                context.packageName, PackageManager.GET_META_DATA,
            ).metaData?.getString("com.sevenmotion.zuno.EDITION") ?: "auto"
        } catch (_: Exception) {
            "unknown"
        }
        handset = ZunoDeviceCapabilities.isHandset(
            edition,
            mode.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION,
            context.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK),
            context.packageManager.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN),
        )
        capability = MethodChannel(binding.binaryMessenger, "com.sevenmotion.zuno/cast-capability").apply {
            setMethodCallHandler { call, result ->
                if (call.method == "isHandset") result.success(handset) else result.notImplemented()
            }
        }
        if (handset) {
            // Ce pont appartient au moteur, pas à l'activité. Rotation,
            // Home et écran éteint ne doivent pas arrêter le relais réseau.
            playbackChannel = MethodChannel(binding.binaryMessenger, PIP_CHANNEL).apply {
                setMethodCallHandler { call, result ->
                    when (call.method) {
                        "startBackgroundAudio" -> {
                            // Dans ZUNO le lecteur local est géré par MainActivity.
                            // Seul le relais d'une lecture distante, déjà confirmé
                            // par le lecteur, peut demander ce service au plugin.
                            val session = call.argument<Number>(PlaybackForegroundService.EXTRA_RELAY_SESSION)?.toInt()
                            if (session == null || session <= 0 ||
                                !PlaybackForegroundService.canShowRelayNotification(context) ||
                                activityLifecycle?.currentState?.isAtLeast(Lifecycle.State.STARTED) != true) {
                                result.success(false)
                                return@setMethodCallHandler
                            }
                            currentRelay = session
                            val main = Handler(Looper.getMainLooper())
                            var answered = false
                            fun answer(started: Boolean) {
                                if (answered) return
                                answered = true
                                if (!started && currentRelay == session) currentRelay = null
                                result.success(started)
                            }
                            // Le retour de startForegroundService confirme seulement
                            // l'envoi de l'intention. Attendre la promotion réelle.
                            val callback = object : ResultReceiver(main) {
                                override fun onReceiveResult(code: Int, data: Bundle?) {
                                    if (currentRelay != session) {
                                        answer(false)
                                        return
                                    }
                                    when (code) {
                                        PlaybackForegroundService.RELAY_STARTED -> answer(true)
                                        PlaybackForegroundService.RELAY_FAILED -> answer(false)
                                        PlaybackForegroundService.RELAY_STOPPED -> {
                                            currentRelay = null
                                            answer(false)
                                            playbackChannel?.invokeMethod("onRelayStopped", session)
                                        }
                                    }
                                }
                            }
                            val intent = Intent(context, PlaybackForegroundService::class.java).apply {
                                action = PlaybackForegroundService.ACTION_START
                                putExtra(PlaybackForegroundService.EXTRA_RELAY_SESSION, session)
                                putExtra(PlaybackForegroundService.EXTRA_RELAY_CALLBACK, callback)
                                putExtra(PlaybackForegroundService.EXTRA_TITLE,
                                    call.argument<String>("title") ?: "Zuno")
                                for (extra in listOf(
                                    PlaybackForegroundService.EXTRA_BODY,
                                    PlaybackForegroundService.EXTRA_STOP_LABEL,
                                    PlaybackForegroundService.EXTRA_CHANNEL_NAME,
                                    PlaybackForegroundService.EXTRA_CHANNEL_DESC,
                                )) {
                                    call.argument<String>(extra)?.let { putExtra(extra, it) }
                                }
                            }
                            try {
                                val started = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                                    context.startForegroundService(intent)
                                } else {
                                    context.startService(intent)
                                }
                                if (started == null) {
                                    answer(false)
                                } else {
                                    // Si la session est supprimée avant onStartCommand,
                                    // aucun accusé de démarrage ne reviendra au moteur.
                                    main.postDelayed({
                                        if (!answered && currentRelay == session) stopPlaybackService(context)
                                        answer(false)
                                    }, 6000L)
                                }
                            } catch (_: Exception) {
                                answer(false)
                            }
                        }
                        "canShowRelayNotification" -> {
                            result.success(PlaybackForegroundService.canShowRelayNotification(context))
                        }
                        "stopBackgroundAudio" -> {
                            stopPlaybackService(context)
                            result.success(null)
                        }
                        else -> result.notImplemented()
                    }
                }
            }
        }
    }
    override fun onAttachedToActivity(activity: ActivityPluginBinding) {
        val engine = binding ?: return
        if (!handset) return
        activityLifecycle = (activity.activity as? LifecycleOwner)?.lifecycle
        // Le bridge gère lui-même les téléphones sans Google Play Services.
        cast = GoogleCastApi(engine.binaryMessenger, activity.activity)
        multicast = MulticastLockBridge(engine.binaryMessenger, engine.applicationContext)
    }
    private fun detachActivity() {
        activityLifecycle = null
        cast?.dispose(); cast = null
        multicast?.dispose(); multicast = null
    }
    override fun onDetachedFromActivityForConfigChanges() = detachActivity()
    override fun onReattachedToActivityForConfigChanges(binding: ActivityPluginBinding) = onAttachedToActivity(binding)
    override fun onDetachedFromActivity() = detachActivity()
    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        detachActivity()
        if (playbackChannel != null) {
            playbackChannel?.setMethodCallHandler(null)
            playbackChannel = null
            stopPlaybackService(binding.applicationContext)
        }
        capability?.setMethodCallHandler(null); capability = null
        this.binding = null
    }

    private fun stopPlaybackService(context: Context) {
        currentRelay = null
        // stopService est idempotent et ne crée jamais un nouveau service
        // en arrière-plan. onDestroy du service partagé libère les verrous.
        try {
            context.stopService(Intent(context, PlaybackForegroundService::class.java))
        } catch (_: Exception) {
            // Le moteur peut être détaché alors que l'OS a déjà tout arrêté.
        }
    }
}
