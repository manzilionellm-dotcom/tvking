package emotion.consolidation.placeholder

import android.app.Activity
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

/**
 * Contrat natif fermé de l'édition Emotion en attente d'essais récepteurs.
 * Aucun argument média, aucune URL, aucun identifiant, aucun SDK ni réseau.
 * Les anciennes surfaces obtiennent une indisponibilité explicite.
 */
@Suppress("UNUSED_PARAMETER")
class GoogleCastApi(
    messenger: BinaryMessenger,
    activity: Activity,
) : MethodChannel.MethodCallHandler {
    private val channel = MethodChannel(messenger, "com.manzilionellm.tvking/cast").apply {
        setMethodCallHandler(this@GoogleCastApi)
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "isCastAvailable", "hasActiveSession" -> result.success(false)
            "currentReceiverApplicationId" -> result.success(null)
            "stop", "disconnect" -> result.success(null)
            else -> result.error(
                "CAST_UNAVAILABLE",
                "Cast indisponible dans cette version.",
                null,
            )
        }
    }
}
