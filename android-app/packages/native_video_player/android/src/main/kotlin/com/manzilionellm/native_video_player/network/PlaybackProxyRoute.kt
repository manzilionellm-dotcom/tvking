package com.manzilionellm.native_video_player.network

import java.net.IDN
import java.net.URI

/**
 * Photographie immuable du choix envoyé avec UNE ouverture. Les segments HLS
 * et leurs CDN héritent de ce choix ; ils ne le recalculent pas par domaine.
 * Une configuration présente mais invalide ne devient jamais une connexion
 * directe. Le lecteur traite Invalid comme une erreur de configuration.
 */
sealed class PlaybackProxyRoute {
    object Direct : PlaybackProxyRoute()
    object Invalid : PlaybackProxyRoute()

    class HttpProxy internal constructor(
        val host: String,
        val port: Int,
        val username: String,
        val password: String,
    ) : PlaybackProxyRoute() {
        // Pas de data class : son toString automatique exposerait les secrets
        // à la première interpolation dans un diagnostic.
        override fun toString() = "HttpProxy(configured)"

        override fun equals(other: Any?): Boolean = other is HttpProxy &&
            host == other.host && port == other.port &&
            username == other.username && password == other.password

        override fun hashCode(): Int =
            (((host.hashCode() * 31 + port) * 31 + username.hashCode()) * 31) + password.hashCode()
    }

    companion object {
        /** null = le chemin historique, toute autre forme doit être valide. */
        fun fromWire(value: Any?): PlaybackProxyRoute {
            if (value == null) return Direct
            val map = value as? Map<*, *> ?: return Invalid
            if (map["invalid"] == true) return Invalid
            val rawHost = map["host"] as? String ?: return Invalid
            val rawPort = map["port"] as? Number ?: return Invalid
            val username = map["username"] as? String ?: if (map["username"] == null) "" else return Invalid
            val password = map["password"] as? String ?: if (map["password"] == null) "" else return Invalid
            val port = rawPort.toInt()
            if (port !in 1..65535 || rawPort.toDouble() != port.toDouble()) return Invalid
            if (username.length > 512 || password.length > 4096 || ':' in username) return Invalid
            if (username.isEmpty() && password.isNotEmpty()) return Invalid
            if (username.any(::unsafeCredentialChar) || password.any(::unsafeCredentialChar)) return Invalid
            val host = normalizeHost(rawHost) ?: return Invalid
            return HttpProxy(host, port, username, password)
        }

        private fun unsafeCredentialChar(c: Char) = c == '\r' || c == '\n' || c == '\u0000'

        private fun normalizeHost(raw: String): String? {
            val host = raw.trim().removeSurrounding("[", "]")
            if (host.isEmpty() || host.length > 253 ||
                host.any { it.isWhitespace() || it.code < 32 || it in "/\\@?#%" }) return null
            return try {
                if (':' in host) {
                    // URI valide la forme IPv6 sans résolution DNS sur le fil UI.
                    if (URI("http://[$host]/").host == null) null else host.lowercase()
                } else {
                    val ascii = IDN.toASCII(host, IDN.USE_STD3_ASCII_RULES).lowercase()
                    if (ascii.length > 253 || URI("http://$ascii/").host == null) null else ascii
                }
            } catch (_: IllegalArgumentException) {
                null
            } catch (_: java.net.URISyntaxException) {
                null
            }
        }

        /** Fichiers, content providers et boucle locale restent sur l'appareil. */
        fun forMedia(route: PlaybackProxyRoute, url: String): PlaybackProxyRoute {
            val uri = try { URI(url) } catch (_: java.net.URISyntaxException) { return route }
            if (uri.scheme?.lowercase() !in setOf("http", "https")) return Direct
            return if (isLocalHost(uri.host)) Direct else route
        }

        fun isLocalHost(raw: String?): Boolean {
            val host = raw?.lowercase()?.removeSurrounding("[", "]")?.removeSuffix(".") ?: return false
            if (host == "localhost" || host.endsWith(".localhost")) return true
            val ipv6 = ipv6Words(host)
            if (ipv6 != null) {
                if (ipv6.take(7).all { it == 0 } && ipv6[7] in 0..1) return true
                if (ipv6.take(5).all { it == 0 } && ipv6[5] in listOf(0, 0xffff) &&
                    (ipv6[6] in 0x7f00..0x7fff || (ipv6[6] == 0 && ipv6[7] == 0))) return true
                return false
            }
            // IPv4 décimale (incluant les formes courtes comprises par Android).
            if (host.all { it.isDigit() || it == '.' }) {
                val parts = host.split('.')
                if (parts.size in 2..4 && parts.all { it.isNotEmpty() && it.toLongOrNull() != null }) {
                    if (parts.first().toLong() == 127L || parts.all { it.toLong() == 0L }) return true
                }
                if (parts.size == 1) {
                    val number = host.toLongOrNull()
                    if (number == 0L || number == 127L ||
                        (number != null && number in 2130706432L..2147483647L)) return true
                }
            }
            if (host.startsWith("0x")) {
                val number = host.substring(2).toLongOrNull(16)
                if (number == 0L || (number != null && number in 2130706432L..2147483647L)) return true
            }
            return false
        }

        /** Reconnaissance numérique seule, sans appel DNS ni socket. */
        private fun ipv6Words(value: String): List<Int>? {
            if (':' !in value) return null
            var host = value
            if ('.' in host) {
                val tail = host.substringAfterLast(':').split('.')
                if (tail.size != 4) return null
                val bytes = tail.map { it.toIntOrNull()?.takeIf { b -> b in 0..255 } ?: return null }
                host = host.substringBeforeLast(':') + ":" +
                    (bytes[0] * 256 + bytes[1]).toString(16) + ":" +
                    (bytes[2] * 256 + bytes[3]).toString(16)
            }
            val compressed = host.split("::")
            if (compressed.size > 2) return null
            fun words(part: String): List<Int>? {
                if (part.isEmpty()) return emptyList()
                return part.split(':').map {
                    if (it.isEmpty() || it.length > 4) return null
                    it.toIntOrNull(16)?.takeIf { n -> n in 0..65535 } ?: return null
                }
            }
            val left = words(compressed[0]) ?: return null
            if (compressed.size == 1) return left.takeIf { it.size == 8 }
            val right = words(compressed[1]) ?: return null
            val missing = 8 - left.size - right.size
            if (missing < 1) return null
            return left + List(missing) { 0 } + right
        }
    }
}
