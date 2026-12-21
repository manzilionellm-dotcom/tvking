package com.manzilionellm.native_video_player

import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.util.UnstableApi
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.exoplayer.FormatHolder
import androidx.media3.exoplayer.source.MediaPeriod
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.SampleStream
import androidx.media3.exoplayer.source.WrappingMediaSource
import androidx.media3.exoplayer.trackselection.ExoTrackSelection
import androidx.media3.exoplayer.upstream.Allocator

/** Copie uniquement les échantillons encodés consommés par les pistes actives. */
@UnstableApi
internal class RecordingMediaSource(
    delegate: MediaSource,
    private val tap: PlaybackRecordingTap,
    private val owner: Any,
) : WrappingMediaSource(delegate) {
    override fun createPeriod(id: MediaSource.MediaPeriodId, allocator: Allocator, startPositionUs: Long): MediaPeriod =
        RecordingPeriod(super.createPeriod(id, allocator, startPositionUs), tap, owner)

    override fun releasePeriod(mediaPeriod: MediaPeriod) = super.releasePeriod((mediaPeriod as RecordingPeriod).child)
}

@UnstableApi
private class RecordingPeriod(val child: MediaPeriod, val tap: PlaybackRecordingTap, val owner: Any) : MediaPeriod by child {
    override fun prepare(callback: MediaPeriod.Callback, positionUs: Long) {
        child.prepare(object : MediaPeriod.Callback {
            override fun onPrepared(mediaPeriod: MediaPeriod) = callback.onPrepared(this@RecordingPeriod)
            override fun onContinueLoadingRequested(source: MediaPeriod) = callback.onContinueLoadingRequested(this@RecordingPeriod)
        }, positionUs)
    }

    override fun seekToUs(positionUs: Long): Long {
        tap.discontinuity(owner)
        return child.seekToUs(positionUs)
    }

    override fun readDiscontinuity(): Long = child.readDiscontinuity().also {
        if (it != C.TIME_UNSET) tap.discontinuity(owner)
    }

    override fun selectTracks(selections: Array<ExoTrackSelection?>, mayRetainStreamFlags: BooleanArray,
        streams: Array<SampleStream?>, streamResetFlags: BooleanArray, positionUs: Long): Long {
        val underlying = Array(streams.size) { i -> (streams[i] as? RecordingStream)?.child ?: streams[i] }
        val newPosition = child.selectTracks(selections, mayRetainStreamFlags, underlying, streamResetFlags, positionUs)
        for (i in streams.indices) {
            val stream = underlying[i]
            val kind = selections[i]?.trackGroup?.type
            val old = streams[i] as? RecordingStream
            streams[i] = when {
                stream == null || (kind != C.TRACK_TYPE_AUDIO && kind != C.TRACK_TYPE_VIDEO) -> stream
                old?.child === stream && old?.kind == kind -> old
                else -> RecordingStream(stream, kind, tap, owner)
            }
        }
        return newPosition
    }
}

@UnstableApi
private class RecordingStream(val child: SampleStream, val kind: Int, val tap: PlaybackRecordingTap, val owner: Any) : SampleStream by child {
    private var format: Format? = null

    override fun readData(formatHolder: FormatHolder, buffer: DecoderInputBuffer, readFlags: Int): Int {
        val previousPosition = buffer.data?.position() ?: 0
        val result = child.readData(formatHolder, buffer, readFlags)
        if (result == C.RESULT_FORMAT_READ) {
            format = formatHolder.format
            format?.let { tap.format(owner, kind, it, formatHolder.drmSession != null) }
        } else if (result == C.RESULT_BUFFER_READ && !buffer.isEndOfStream &&
            readFlags and (SampleStream.FLAG_PEEK or SampleStream.FLAG_OMIT_SAMPLE_DATA) == 0) {
            tap.sample(owner, kind, format, buffer, previousPosition)
        }
        return result
    }
}
