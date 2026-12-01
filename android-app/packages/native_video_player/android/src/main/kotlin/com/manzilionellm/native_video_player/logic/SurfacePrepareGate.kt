package com.manzilionellm.native_video_player.logic

/**
 * Décision de préparation du cinéma tactile, avant toute ouverture réseau.
 * Les jetons et le cycle Android restent dans NativeVideoView ; leur verdict
 * [current] empêche une ancienne attente de démarrer après Home, Cast ou stop.
 */
object SurfacePrepareGate {
    /** Laisser Flutter attacher sa surface, puis rendre la main à Réessayer. */
    const val WAIT_MS = 5_000L

    enum class Decision { IGNORE, WAIT, PREPARE, FAIL }

    fun decide(
        waitForSurface: Boolean,
        surfaceReady: Boolean,
        pending: Boolean,
        current: Boolean,
        timedOut: Boolean = false,
    ): Decision = when {
        !pending || !current -> Decision.IGNORE
        !waitForSurface || surfaceReady -> Decision.PREPARE
        timedOut -> Decision.FAIL
        else -> Decision.WAIT
    }
}
