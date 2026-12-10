package com.manzilionellm.native_video_player

import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.trackselection.AdaptiveTrackSelection
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector

@UnstableApi
internal object AdaptiveVideoPolicy {
    fun factory(novaTube: Boolean) = AdaptiveTrackSelection.Factory(
        /* minDurationForQualityIncreaseMs = */ 10_000,
        /* maxDurationForQualityDecreaseMs = */ 25_000,
        /* minDurationToRetainAfterDiscardMs = */ 25_000,
        // Keep frames already buffered during a quality transition.
        /* maxWidthToDiscard = */ 0,
        /* maxHeightToDiscard = */ 0,
        /* bandwidthFraction = */ if (novaTube) 0.75f else 0.70f,
    )

    fun viewport(parameters: DefaultTrackSelector.Parameters.Builder, novaTube: Boolean): DefaultTrackSelector.Parameters.Builder {
        // A 720p display can downsample a better 1080p source when the decoder and network support it.
        if (novaTube) parameters.clearViewportSizeConstraints()
        return parameters
    }
}
