package com.manzilionellm.native_video_player.network

import org.junit.Assert.*
import org.junit.Test

class PlaybackProxyRouteTest {
    private fun configured(vararg replacements: Pair<String, Any>) = PlaybackProxyRoute.fromWire(
        mapOf("host" to "proxy.example", "port" to 3128, "username" to "", "password" to "") + replacements,
    )

    @Test fun absentKeepsDirectAndMalformedNeverBecomesDirect() {
        assertSame(PlaybackProxyRoute.Direct, PlaybackProxyRoute.fromWire(null))
        for (value in listOf(emptyMap<String, Any>(), mapOf("invalid" to true), "proxy.example")) {
            assertSame(PlaybackProxyRoute.Invalid, PlaybackProxyRoute.fromWire(value))
        }
        assertSame(PlaybackProxyRoute.Invalid, configured("port" to 0))
        assertSame(PlaybackProxyRoute.Invalid, configured("port" to 3128.5))
        assertSame(PlaybackProxyRoute.Invalid, configured("host" to "https://proxy.example/path"))
        assertSame(PlaybackProxyRoute.Invalid, configured("username" to "u\r\nInjected:yes"))
        assertSame(PlaybackProxyRoute.Invalid, configured("username" to "user:name"))
        assertSame(PlaybackProxyRoute.Invalid, configured("password" to "secret-without-username"))
    }

    @Test fun onlyLocalMediaBypassesAnExplicitRoute() {
        val route = configured()
        for (url in listOf(
            "file:///storage/recording.ts", "content://media/external/42",
            "http://127.0.0.1:8401/s?u=secret", "http://127.2.3.4/stream",
            "http://localhost/stream", "http://receiver.localhost/stream",
            "http://localhost./stream", "http://receiver.localhost./stream",
            "http://0x7f000001/stream", "http://127/stream",
            "http://[::1]/stream", "http://[0000:0000:0000:0000:0000:0000:0000:0001]/stream",
            "http://[::127.0.0.1]/stream", "http://[::ffff:127.0.0.2]/stream",
            "http://[::ffff:127.0.0.1]/stream", "http://[0:0:0:0:0:ffff:7f00:1]/stream",
        )) assertSame(url, PlaybackProxyRoute.Direct, PlaybackProxyRoute.forMedia(route, url))
        for (url in listOf("http://origin.example/live.ts", "https://cdn.example/segment.ts", "http://192.168.1.10/live")) {
            assertSame(url, route, PlaybackProxyRoute.forMedia(route, url))
        }
        assertSame(PlaybackProxyRoute.Invalid,
            PlaybackProxyRoute.forMedia(PlaybackProxyRoute.Invalid, "https://origin.example/live"))
    }

    @Test fun ipv6EndpointAndCredentialsAreNotPrinted() {
        val route = configured("host" to "[2001:db8::1]", "username" to "alice", "password" to "private-password")
        assertTrue(route is PlaybackProxyRoute.HttpProxy)
        assertEquals("2001:db8::1", (route as PlaybackProxyRoute.HttpProxy).host)
        assertFalse(route.toString().contains("private-password"))
        assertFalse(route.toString().contains("alice"))
    }
}
