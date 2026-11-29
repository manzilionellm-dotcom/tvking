package com.manzilionellm.native_video_player.network

import java.io.IOException
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ProxySelector
import java.net.SocketAddress
import java.net.URI
import java.util.concurrent.TimeUnit
import okhttp3.Authenticator
import okhttp3.Credentials
import okhttp3.OkHttpClient

/**
 * Un client réutilisé pour une route. Aucun sélecteur/proxy système n'est
 * modifié. La liste ne contient JAMAIS de secours DIRECT pour un flux distant.
 * Le contournement de boucle locale permet REC (127.0.0.1) et reste local même
 * lorsqu'un manifeste renvoie explicitement vers l'appareil.
 */
internal object PlaybackProxyClient {
    fun create(settings: PlaybackProxyRoute.HttpProxy): OkHttpClient {
        val endpoint = InetSocketAddress.createUnresolved(settings.host, settings.port)
        val proxy = Proxy(Proxy.Type.HTTP, endpoint)
        val selector = object : ProxySelector() {
            override fun select(uri: URI): List<Proxy> =
                listOf(if (PlaybackProxyRoute.isLocalHost(uri.host)) Proxy.NO_PROXY else proxy)

            override fun connectFailed(uri: URI, sa: SocketAddress, ioe: IOException) {
                // La panne appartient à CE relais : pas de repli sur l'IP directe.
            }
        }
        val authentication = Authenticator { route, response ->
            // Un serveur d'origine peut aussi envoyer 407 : sans route proxy,
            // il n'a aucun droit à recevoir les identifiants de notre relais.
            if (route?.proxy != proxy || response.code != 407 ||
                settings.username.isEmpty() ||
                response.request.header("Proxy-Authorization") != null ||
                response.challenges().none { it.scheme.equals("Basic", ignoreCase = true) }) {
                null
            } else {
                response.request.newBuilder()
                    .header("Proxy-Authorization", Credentials.basic(
                        settings.username, settings.password, Charsets.UTF_8,
                    ))
                    .build()
            }
        }
        return OkHttpClient.Builder()
            .proxySelector(selector)
            .proxyAuthenticator(authentication)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .followRedirects(true)
            .followSslRedirects(true)
            .addNetworkInterceptor { chain ->
                val request = chain.request()
                // CONNECT est authentifié avant TLS par proxyAuthenticator.
                // Le header ne doit ensuite jamais entrer dans le tunnel vers
                // l'origine, ni survivre à une redirection vers la boucle locale.
                val direct = chain.connection()?.route()?.proxy?.type() == Proxy.Type.DIRECT
                val safeRequest = if (request.isHttps || direct) {
                    request.newBuilder().removeHeader("Proxy-Authorization").build()
                } else request
                chain.proceed(safeRequest)
            }
            .build()
    }

    fun close(client: OkHttpClient) {
        client.dispatcher.cancelAll()
        client.connectionPool.evictAll()
        client.dispatcher.executorService.shutdown()
    }
}
