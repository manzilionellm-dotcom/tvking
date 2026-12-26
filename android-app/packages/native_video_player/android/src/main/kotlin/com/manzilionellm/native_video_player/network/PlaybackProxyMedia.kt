package com.manzilionellm.native_video_player.network

import android.content.Context
import androidx.media3.common.MediaItem
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import com.manzilionellm.native_video_player.ZunoExtractorsFactory
import okhttp3.OkHttpClient

/**
 * Appartient à UNE vue de lecture. À chaque ouverture, la fabrique capture le
 * client choisi : manifeste, variantes, pistes et segments HLS utilisent donc
 * le même relais, même si leur nom de domaine est différent.
 */
@UnstableApi
internal class PlaybackProxyMedia(private val context: Context) {
    companion object {
        fun failureCode(error: Throwable): String? {
            val causes = generateSequence(error) { it.cause }
            if (causes.any { it is PlaybackProxyClient.AuthenticationRequired }) {
                return "authentication"
            }
            if (causes.any { cause -> cause.suppressed.any { it is PlaybackProxyClient.EndpointUnreachable } }) {
                return "connection"
            }
            return if (causes.any { it is HttpDataSource.HttpDataSourceException }) "stream" else null
        }
    }

    private var current: PlaybackProxyRoute.HttpProxy? = null
    private var client: OkHttpClient? = null

    fun source(settings: PlaybackProxyRoute.HttpProxy, item: MediaItem): MediaSource {
        if (settings != current) {
            clear()
            current = settings
            client = PlaybackProxyClient.create(settings)
        }
        val http = OkHttpDataSource.Factory(checkNotNull(client))
            .setUserAgent("VLC/3.0.20 LibVLC/3.0.20")
        return DefaultMediaSourceFactory(DefaultDataSource.Factory(context, http), ZunoExtractorsFactory())
            .setLoadErrorHandlingPolicy(DefaultLoadErrorHandlingPolicy(6))
            .createMediaSource(item)
    }

    /** Appel après l'arrêt de l'ancien média, ou après la libération de la vue. */
    fun clear() {
        client?.let(PlaybackProxyClient::close)
        client = null
        current = null
    }
}
