package com.manzilionellm.native_video_player

import android.os.Handler
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.Timeline
import androidx.media3.common.TrackGroup
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.TransferListener
import androidx.media3.exoplayer.RendererCapabilities
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.TrackGroupArray
import androidx.media3.exoplayer.source.chunk.MediaChunkIterator
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector
import androidx.media3.exoplayer.upstream.BandwidthMeter
import org.junit.Assert.assertEquals
import org.junit.Test

@UnstableApi
class AdaptiveVideoPolicyTest {
    private val group = TrackGroup("ladder", *listOf(
        360 to 850_000, 720 to 1_500_000, 1080 to 2_900_000, 2160 to 6_000_000,
    ).map { (height, bitrate) -> Format.Builder().setSampleMimeType(MimeTypes.VIDEO_H264)
        .setWidth(height * 16 / 9).setHeight(height).setFrameRate(25f).setAverageBitrate(bitrate).build()
    }.toTypedArray())

    @Test fun smallDisplayDoesNotCapAnEligibleSourceOnNovaTube() {
        assertEquals(1080, selectedHeight(true, 1280, 5_000_000))
        assertEquals(720, selectedHeight(false, 1280, 5_000_000))
    }

    @Test fun aVariantBetweenSeventyAndSeventyFivePercentFitsOnlyOnNovaTube() {
        assertEquals(1080, selectedHeight(true, 3840, 4_000_000))
        assertEquals(720, selectedHeight(false, 3840, 4_000_000))
    }

    @Test fun lowBandwidthSelectsLowestAvailableVariant() {
        assertEquals(360, selectedHeight(true, 1280, 500_000))
    }

    @Test fun theDecoderAndManualChoiceTakePrecedenceOverBitrate() {
        assertEquals(2160, selectedHeight(true, 1280, 15_000_000))
        assertEquals(1080, selectedHeight(true, 1280, 15_000_000, decoderLimit = 1080))
        assertEquals(720, selectedHeight(true, 1280, 15_000_000, manualIndex = 1))
    }

    @Suppress("DEPRECATION") // Explicit viewport and bandwidth keep this fixture independent of the test device.
    private fun selectedHeight(novaTube: Boolean, viewportWidth: Int, bandwidth: Long,
        decoderLimit: Int = 2160, manualIndex: Int? = null): Int {
        val builder = DefaultTrackSelector.Parameters.Builder()
            .setViewportSize(viewportWidth, viewportWidth * 9 / 16, false)
        if (manualIndex != null) builder.setOverrideForType(TrackSelectionOverride(group, manualIndex))
        val selector = DefaultTrackSelector(AdaptiveVideoPolicy.viewport(builder, novaTube).build(), AdaptiveVideoPolicy.factory(novaTube))
        val meter = object : BandwidthMeter {
            override fun getBitrateEstimate() = bandwidth
            override fun getTransferListener(): TransferListener? = null
            override fun addEventListener(eventHandler: Handler, eventListener: BandwidthMeter.EventListener) = Unit
            override fun removeEventListener(eventListener: BandwidthMeter.EventListener) = Unit
        }
        val renderer = object : RendererCapabilities {
            override fun getName() = "Test H.264 decoder"
            override fun getTrackType() = C.TRACK_TYPE_VIDEO
            override fun supportsMixedMimeTypeAdaptation() = RendererCapabilities.ADAPTIVE_NOT_SUPPORTED
            override fun supportsFormat(format: Format) = RendererCapabilities.create(
                if (format.height <= decoderLimit) C.FORMAT_HANDLED else C.FORMAT_EXCEEDS_CAPABILITIES,
                RendererCapabilities.ADAPTIVE_SEAMLESS, RendererCapabilities.TUNNELING_NOT_SUPPORTED,
            )
        }
        selector.init({}, meter)
        try {
            val result = selector.selectTracks(arrayOf(renderer), TrackGroupArray(group), MediaSource.MediaPeriodId("fixture"), Timeline.EMPTY)
            val selection = requireNotNull(result.selections.single())
            selection.updateSelectedTrack(0, 0, C.TIME_UNSET, emptyList(), Array(selection.length()) { MediaChunkIterator.EMPTY })
            return selection.selectedFormat.height
        } finally { selector.release() }
    }
}
