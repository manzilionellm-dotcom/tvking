package com.manzilionellm.native_video_player.network

import java.io.IOException
import java.net.ConnectException
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ProxySelector
import java.net.SocketAddress
import java.net.URI
import java.util.concurrent.TimeUnit
import okhttp3.Authenticator
import okhttp3.Call
import okhttp3.Credentials
import okhttp3.EventListener
import okhttp3.OkHttpClient
import okhttp3.Protocol

/**
 * Un client réutilisé pour une route. Aucun sélecteur/proxy système n'est
 * modifié. La liste ne contient JAMAIS de secours DIRECT pour un flux distant.
 * Le contournement de boucle locale permet REC (127.0.0.1) et reste local même
 * lorsqu'un manifeste renvoie explicitement vers l'appareil.
 */
internal object PlaybackProxyClient {
    class AuthenticationRequired : IOException()
    class EndpointUnreachable : IOException()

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
            // Avant CONNECT, OkHttp envoie un défi synthétique sans réponse
            // du serveur. Un 407 à l'intérieur de TLS vient de l'origine.
            val challenges = response.challenges()
            val proxyChallenge = route?.proxy == proxy && response.code == 407 &&
                (response.request.method == "CONNECT" || !response.request.isHttps) &&
                challenges.none { it.scheme.equals("OkHttp-Preemptive", ignoreCase = true) }
            // Un serveur d'origine peut aussi envoyer 407 : sans route proxy,
            // il n'a aucun droit à recevoir les identifiants de notre relais.
            if (!proxyChallenge) {
                null
            } else if (settings.username.isEmpty() ||
                response.request.header("Proxy-Authorization") != null ||
                challenges.none { it.scheme.equals("Basic", ignoreCase = true) }) {
                throw AuthenticationRequired()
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
            .eventListener(object : EventListener() {
                override fun connectFailed(call: Call, inetSocketAddress: InetSocketAddress,
                    failedProxy: Proxy, protocol: Protocol?, ioe: IOException) {
                    // Un refus TCP vers le proxy identifié diffère d'un HTTP
                    // 502 du flux ou d'un échec sur une redirection directe.
                    if (failedProxy == proxy && ioe is ConnectException) {
                        ioe.addSuppressed(EndpointUnreachable())
                    }
                }
            })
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
