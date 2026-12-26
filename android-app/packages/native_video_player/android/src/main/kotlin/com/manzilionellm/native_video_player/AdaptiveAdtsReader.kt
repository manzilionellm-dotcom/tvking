package com.manzilionellm.native_video_player

import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.util.ParsableByteArray
import androidx.media3.common.util.UnstableApi
import androidx.media3.extractor.AacUtil
import androidx.media3.extractor.ExtractorOutput
import androidx.media3.extractor.ForwardingTrackOutput
import androidx.media3.extractor.TrackOutput
import androidx.media3.extractor.ts.AdtsReader
import androidx.media3.extractor.ts.ElementaryStreamReader
import androidx.media3.extractor.ts.TsPayloadReader
import com.manzilionellm.native_video_player.logic.AdtsLayout

/**
 * Media3 1.5.1 conserve la première configuration ADTS de la piste et
 * retire ses en-têtes avant décodage. En cas de bascule stéréo ↔ 5.1 sur
 * le même PID, annoncer la nouvelle configuration avant de valider la trame.
 * Le lecteur Media3 reste seul responsable du découpage, des PTS et d'ID3.
 */
@UnstableApi
internal class AdaptiveAdtsReader(language: String?, roles: Int) : ElementaryStreamReader {
    private val reader = AdtsReader(false, language, roles)
    private val layout = AdtsLayout()
    private var firstPart = true

    override fun createTracks(output: ExtractorOutput, ids: TsPayloadReader.TrackIdGenerator) {
        reader.createTracks(object : ExtractorOutput by output {
            override fun track(id: Int, type: Int): TrackOutput {
                val track = output.track(id, type)
                if (type != C.TRACK_TYPE_AUDIO) return track
                return object : ForwardingTrackOutput(track) {
                    private var current: Format? = null

                    override fun format(format: Format) {
                        current = format
                        super.format(format)
                    }

                    override fun sampleData(data: ParsableByteArray, length: Int) {
                        if (firstPart && length > 0) {
                            layout.payload(data.position)
                            firstPart = false
                        }
                        super.sampleData(data, length)
                    }

                    override fun sampleMetadata(
                        timeUs: Long, flags: Int, size: Int, offset: Int,
                        cryptoData: TrackOutput.CryptoData?,
                    ) {
                        firstPart = true
                        val old = current
                        val count = layout.finish(size, old?.sampleRate ?: Format.NO_VALUE)
                        if (old != null && count != 0 && count != old.channelCount &&
                            (old.channelCount == 2 || old.channelCount == 6) &&
                            offset == 0 && cryptoData == null && old.codecs == "mp4a.40.2"
                        ) {
                            // Ne pas remplacer une configuration étendue (SBR, PS, PCE).
                            val asc = old.initializationData.singleOrNull()
                            if (asc != null && asc.contentEquals(
                                    AacUtil.buildAacLcAudioSpecificConfig(old.sampleRate, old.channelCount)
                                )
                            ) {
                                val updated = AacUtil.buildAacLcAudioSpecificConfig(old.sampleRate, count)
                                format(old.buildUpon().setChannelCount(count)
                                    .setInitializationData(listOf(updated)).build())
                            }
                        }
                        super.sampleMetadata(timeUs, flags, size, offset, cryptoData)
                    }
                }
            }
        }, ids)
    }

    override fun consume(data: ParsableByteArray) {
        layout.begin(data.data, data.position, data.limit())
        try {
            reader.consume(data)
        } finally {
            layout.end()
        }
    }

    override fun seek() {
        firstPart = true
        layout.reset()
        reader.seek()
    }

    override fun packetStarted(pesTimeUs: Long, flags: Int) = reader.packetStarted(pesTimeUs, flags)
    override fun packetFinished(isEndOfInput: Boolean) = reader.packetFinished(isEndOfInput)
}
