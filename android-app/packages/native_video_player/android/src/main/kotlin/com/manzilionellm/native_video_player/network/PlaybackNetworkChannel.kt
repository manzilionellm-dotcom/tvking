package com.manzilionellm.native_video_player.network

import android.content.Context
import android.os.Handler
import android.os.Looper
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/**
 * Le stockage et AndroidKeyStore restent hors du fil UI. Aucun réseau n'est
 * ouvert ici ; attacher ce canal ne lit pas le fichier et ne crée pas de clé.
 * Le détachement termine chaque réponse une fois et bloque les callbacks tardifs.
 */
internal class PlaybackNetworkChannel(
    context: Context,
    messenger: BinaryMessenger,
) : MethodChannel.MethodCallHandler, AutoCloseable {
    private val appContext = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val store by lazy { SecurePlaybackNetworkStore(appContext) }
    private val device by lazy {
        SecurePlaybackNetworkStore(appContext, SecurePlaybackNetworkStore.Slot.DEVICE)
    }
    private val atlas by lazy {
        SecurePlaybackNetworkStore(appContext, SecurePlaybackNetworkStore.Slot.ATLAS)
    }
    private val channel = MethodChannel(messenger, "zuno/playback_network")
    private val pending = mutableMapOf<Long, MethodChannel.Result>()
    private var nextId = 0L
    @Volatile private var closed = false

    init { channel.setMethodCallHandler(this) }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        if (closed) {
            result.error("network_storage_detached", "Réglages réseau indisponibles.", null)
            return
        }
        val operation: () -> Any? = when (call.method) {
            "readSettings" -> ({ store.read() })
            "readDevice" -> ({ device.read() })
            "readAtlas" -> ({ atlas.read() })
            "writeSettings", "writeDevice", "writeAtlas" -> {
                val json = (call.arguments as? Map<*, *>)?.get("json") as? String
                if (json == null) {
                    result.error("network_settings_invalid", "Réglages réseau invalides.", null)
                    return
                }
                ({
                    when (call.method) {
                        "writeDevice" -> device.write(json)
                        "writeAtlas" -> atlas.write(json)
                        else -> store.write(json)
                    }
                    null
                })
            }
            "clearSettings" -> ({ store.clear(); null })
            else -> { result.notImplemented(); return }
        }
        val id = ++nextId
        pending[id] = result
        try {
            worker.execute {
                var value: Any? = null
                var error: String? = null
                try {
                    if (!closed) value = operation()
                } catch (failure: SecurePlaybackNetworkStore.Failure) {
                    error = failure.code
                } catch (_: Exception) {
                    error = "network_storage_unavailable"
                }
                main.post {
                    val reply = pending.remove(id)
                    if (reply != null && !closed) {
                        try {
                            val code = error
                            if (code == null) reply.success(value)
                            else reply.error(code, "Réglages réseau indisponibles.", null)
                        } catch (_: RuntimeException) {
                            // Le moteur Flutter peut s'être fermé entre-temps.
                        }
                    }
                }
            }
        } catch (_: RejectedExecutionException) {
            pending.remove(id)?.error("network_storage_detached", "Réglages réseau indisponibles.", null)
        }
    }

    override fun close() {
        closed = true
        channel.setMethodCallHandler(null)
        worker.shutdownNow()
        val replies = pending.values.toList()
        pending.clear()
        for (reply in replies) {
            try {
                reply.error("network_storage_detached", "Réglages réseau indisponibles.", null)
            } catch (_: RuntimeException) { /* Moteur déjà détaché. */ }
        }
    }
}
