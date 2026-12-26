package com.manzilionellm.native_video_player

import android.net.Uri
import androidx.media3.common.util.TimestampAdjuster
import androidx.media3.common.util.UnstableApi
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.extractor.Extractor
import androidx.media3.extractor.ExtractorsFactory
import androidx.media3.extractor.text.DefaultSubtitleParserFactory
import androidx.media3.extractor.text.SubtitleParser
import androidx.media3.extractor.ts.DefaultTsPayloadReaderFactory
import androidx.media3.extractor.ts.PesReader
import androidx.media3.extractor.ts.TsExtractor
import androidx.media3.extractor.ts.TsPayloadReader

/**
 * Conserve la détection et l’ordre des extracteurs de Media3 pour les sources
 * progressives. Seul l’AAC ADTS dans un TS requiert un lecteur adaptatif.
 */
@UnstableApi
internal class ZunoExtractorsFactory : ExtractorsFactory {
    private var subtitleParser: SubtitleParser.Factory = DefaultSubtitleParserFactory()
    private var transcodeSubtitles = true
    private val delegate = DefaultExtractorsFactory().setSubtitleParserFactory(subtitleParser)

    // Media3 peut modifier ces options avant la création des extracteurs.
    // Les appliquer à l’identique au TS et aux autres conteneurs.
    @Synchronized
    override fun setSubtitleParserFactory(subtitleParserFactory: SubtitleParser.Factory): ZunoExtractorsFactory {
        delegate.setSubtitleParserFactory(subtitleParserFactory)
        subtitleParser = subtitleParserFactory
        return this
    }

    @Synchronized
    override fun experimentalSetTextTrackTranscodingEnabled(enabled: Boolean): ZunoExtractorsFactory {
        delegate.experimentalSetTextTrackTranscodingEnabled(enabled)
        transcodeSubtitles = enabled
        return this
    }

    @Synchronized
    override fun createExtractors(): Array<Extractor> = adaptTs(delegate.createExtractors())

    @Synchronized
    override fun createExtractors(uri: Uri, responseHeaders: Map<String, List<String>>): Array<Extractor> =
        adaptTs(delegate.createExtractors(uri, responseHeaders))

    private fun adaptTs(extractors: Array<Extractor>): Array<Extractor> {
        for (index in extractors.indices) {
            if (extractors[index] !is TsExtractor) continue
            // Paramètres de DefaultExtractorsFactory 1.5.1, avec un ajusteur
            // et des lecteurs indépendants pour chaque nouvelle extraction.
            extractors[index] = TsExtractor(
                TsExtractor.MODE_SINGLE_PMT,
                if (transcodeSubtitles) 0 else TsExtractor.FLAG_EMIT_RAW_SUBTITLE_DATA,
                subtitleParser,
                TimestampAdjuster(0L),
                PayloadReaderFactory(),
                TsExtractor.DEFAULT_TIMESTAMP_SEARCH_BYTES,
            )
        }
        return extractors
    }

    private class PayloadReaderFactory : TsPayloadReader.Factory {
        private val delegate = DefaultTsPayloadReaderFactory(0, emptyList())

        override fun createInitialPayloadReaders() = delegate.createInitialPayloadReaders()

        override fun createPayloadReader(streamType: Int, esInfo: TsPayloadReader.EsInfo): TsPayloadReader? =
            if (streamType == TsExtractor.TS_STREAM_TYPE_AAC_ADTS) {
                PesReader(AdaptiveAdtsReader(esInfo.language, esInfo.getRoleFlags()))
            } else {
                delegate.createPayloadReader(streamType, esInfo)
            }
    }
}
