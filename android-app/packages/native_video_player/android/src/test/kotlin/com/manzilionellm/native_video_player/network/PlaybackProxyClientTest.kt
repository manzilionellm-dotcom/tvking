package com.manzilionellm.native_video_player.network

import java.io.IOException
import java.net.InetAddress
import java.net.ProxySelector
import java.net.ProtocolException
import java.net.ServerSocket
import java.util.concurrent.TimeUnit
import okhttp3.Credentials
import okhttp3.Dns
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import okhttp3.tls.HandshakeCertificates
import okhttp3.tls.HeldCertificate
import org.junit.After
import org.junit.Assert.*
import org.junit.Test

/** Vraies sockets locales : ni flux fournisseur ni proxy externe. */
class PlaybackProxyClientTest {
    private val servers = mutableListOf<MockWebServer>()
    private val clients = mutableListOf<OkHttpClient>()

    private fun server(): MockWebServer = MockWebServer().also { servers += it }
    private fun client(proxy: MockWebServer, user: String = "", password: String = ""): OkHttpClient {
        val settings = PlaybackProxyRoute.fromWire(mapOf(
            "host" to "127.0.0.1", "port" to proxy.port,
            "username" to user, "password" to password,
        )) as PlaybackProxyRoute.HttpProxy
        return PlaybackProxyClient.create(settings).also { clients += it }
    }

    @After fun close() {
        clients.forEach(PlaybackProxyClient::close)
        servers.forEach { it.shutdown() }
    }

    @Test fun originAndRedirectedCdnUseTheSameExplicitProxyWithoutGlobalChanges() {
        val global = ProxySelector.getDefault()
        val proxy = server()
        proxy.enqueue(MockResponse().setResponseCode(302).setHeader("Location", "http://cdn.example/segment.ts"))
        proxy.enqueue(MockResponse().setBody("media"))
        client(proxy).newCall(Request.Builder().url("http://origin.example/manifest.m3u8").build())
            .execute().use { assertEquals("media", it.body!!.string()) }
        assertTrue(proxy.takeRequest().requestLine.contains("http://origin.example/manifest.m3u8"))
        assertTrue(proxy.takeRequest().requestLine.contains("http://cdn.example/segment.ts"))
        assertSame(global, ProxySelector.getDefault())
    }

    @Test fun authenticationOnlyAnswersOneProxyChallengeAndUsesUtf8() {
        val proxy = server()
        repeat(2) {
            proxy.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"relay\""))
        }
        assertThrows(PlaybackProxyClient.AuthenticationRequired::class.java) {
            client(proxy, "élise", "clé").newCall(Request.Builder().url("http://origin.example/live.ts").build())
                .execute().close()
        }
        assertNull(proxy.takeRequest().getHeader("Proxy-Authorization"))
        assertEquals(Credentials.basic("élise", "clé", Charsets.UTF_8),
            proxy.takeRequest().getHeader("Proxy-Authorization"))
        assertEquals(2, proxy.requestCount)
    }

    @Test fun authenticatedRedirectToLocalOriginDoesNotLeakProxyCredentials() {
        val origin = server()
        origin.enqueue(MockResponse().setBody("local"))
        val proxy = server()
        proxy.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"relay\""))
        proxy.enqueue(MockResponse().setResponseCode(302).setHeader("Location", origin.url("/recording.ts")))
        client(proxy, "alice", "private-password")
            .newCall(Request.Builder().url("http://origin.example/live.ts").build())
            .execute().use { assertEquals("local", it.body!!.string()) }
        assertEquals(2, proxy.requestCount)
        val received = origin.takeRequest()
        assertNull(received.getHeader("Proxy-Authorization"))
        assertNull(received.getHeader("Authorization"))
    }

    @Test fun localOriginCannotStealCredentialsByReturning407() {
        val origin = server()
        origin.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"fake\""))
        val proxy = server()
        proxy.start()
        try {
            client(proxy, "alice", "private-password")
                .newCall(Request.Builder().url(origin.url("/local")).build())
                .execute().use { fail("Un 407 reçu sans proxy doit être rejeté") }
        } catch (_: ProtocolException) {
            // OkHttp refuse ce faux défi avant toute tentative d'authentification.
        }
        assertNull(origin.takeRequest().getHeader("Proxy-Authorization"))
        assertEquals(1, origin.requestCount)
        assertEquals(0, proxy.requestCount)
    }

    @Test fun refusedProxyNeverFallsBackToOrigin() {
        val origin = server()
        origin.enqueue(MockResponse().setBody("must-not-be-read"))
        val port = ServerSocket(0).use { it.localPort }
        val route = PlaybackProxyRoute.fromWire(mapOf("host" to "127.0.0.1", "port" to port)) as PlaybackProxyRoute.HttpProxy
        val client = PlaybackProxyClient.create(route).newBuilder()
            .dns(object : Dns {
                override fun lookup(hostname: String) = listOf(InetAddress.getByName("127.0.0.1"))
            })
            .connectTimeout(500, TimeUnit.MILLISECONDS)
            .callTimeout(2, TimeUnit.SECONDS)
            .build().also { clients += it }
        try {
            client.newCall(Request.Builder().url("http://origin.example:${origin.port}/live").build())
                .execute().use { fail("Le relais refusé ne doit pas ouvrir la source directement") }
        } catch (failure: IOException) {
            assertTrue(generateSequence<Throwable>(failure) { it.cause }
                .any { it.suppressed.any { marker -> marker is PlaybackProxyClient.EndpointUnreachable } })
        }
        assertEquals(0, origin.requestCount)
    }

    @Test fun httpsConnectIsAuthenticatedButInnerOriginRequestNeverHasProxyHeader() {
        val certificate = HeldCertificate.Builder().addSubjectAlternativeName("origin.example").build()
        val serverTls = HandshakeCertificates.Builder().heldCertificate(certificate).build()
        val clientTls = HandshakeCertificates.Builder().addTrustedCertificate(certificate.certificate).build()
        val proxy = server()
        proxy.useHttps(serverTls.sslSocketFactory(), true)
        proxy.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"relay\""))
        proxy.enqueue(MockResponse().setSocketPolicy(SocketPolicy.UPGRADE_TO_SSL_AT_END))
        proxy.enqueue(MockResponse().setBody("tls-media"))
        val secure = client(proxy, "alice", "private-password").newBuilder()
            .sslSocketFactory(clientTls.sslSocketFactory(), clientTls.trustManager)
            .callTimeout(5, TimeUnit.SECONDS)
            .build().also { clients += it }
        secure.newCall(Request.Builder().url("https://origin.example/video.mp4")
            .header("Range", "bytes=128-255").build()).execute().use {
            assertEquals("tls-media", it.body!!.string())
        }
        val first = proxy.takeRequest()
        val authenticated = proxy.takeRequest()
        val origin = proxy.takeRequest()
        assertEquals("CONNECT", first.method)
        assertNull(first.getHeader("Proxy-Authorization"))
        assertEquals("CONNECT", authenticated.method)
        assertEquals(Credentials.basic("alice", "private-password", Charsets.UTF_8),
            authenticated.getHeader("Proxy-Authorization"))
        assertEquals("GET", origin.method)
        assertNull(origin.getHeader("Proxy-Authorization"))
        assertEquals("bytes=128-255", origin.getHeader("Range"))
    }

    @Test fun realTunnelChallengeWithoutCredentialsHasExplicitAuthenticationError() {
        val proxy = server()
        proxy.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"relay\""))
        assertThrows(PlaybackProxyClient.AuthenticationRequired::class.java) {
            client(proxy).newCall(Request.Builder().url("https://origin.example/media.ts").build()).execute().close()
        }
        assertEquals("CONNECT", proxy.takeRequest().method)
        assertEquals(1, proxy.requestCount)
    }

    @Test fun origin407InsideTlsIsNotReportedAsProxyAuthentication() {
        val certificate = HeldCertificate.Builder().addSubjectAlternativeName("origin.example").build()
        val serverTls = HandshakeCertificates.Builder().heldCertificate(certificate).build()
        val clientTls = HandshakeCertificates.Builder().addTrustedCertificate(certificate.certificate).build()
        val proxy = server()
        proxy.useHttps(serverTls.sslSocketFactory(), true)
        proxy.enqueue(MockResponse().setSocketPolicy(SocketPolicy.UPGRADE_TO_SSL_AT_END))
        proxy.enqueue(MockResponse().setResponseCode(407).setHeader("Proxy-Authenticate", "Basic realm=\"origin\""))
        val secure = client(proxy, "alice", "fixture").newBuilder()
            .sslSocketFactory(clientTls.sslSocketFactory(), clientTls.trustManager)
            .callTimeout(5, TimeUnit.SECONDS)
            .build().also { clients += it }
        secure.newCall(Request.Builder().url("https://origin.example/media.ts").build())
            .execute().use { assertEquals(407, it.code) }
        assertEquals("CONNECT", proxy.takeRequest().method)
        assertNull(proxy.takeRequest().getHeader("Proxy-Authorization"))
        assertEquals(2, proxy.requestCount)
    }
}
