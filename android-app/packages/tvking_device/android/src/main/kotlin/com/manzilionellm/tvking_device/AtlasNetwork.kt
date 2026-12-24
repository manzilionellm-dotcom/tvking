package com.manzilionellm.tvking_device

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build

/** Route par défaut de CETTE application, sans identifiant, adresse ni sonde. */
object AtlasNetwork {
    fun read(context: Context?): Map<String, Any> {
        if (context == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return emptyMap()
        return try {
            val service = context.getSystemService(Context.CONNECTIVITY_SERVICE)
                as? ConnectivityManager ?: return emptyMap()
            val active = service.activeNetwork ?: return emptyMap()
            val caps = service.getNetworkCapabilities(active) ?: return emptyMap()
            // En cas de bascule entre ces deux lectures, attendre le prochain signal.
            if (service.activeNetwork != active) return emptyMap()
            val vpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
            val fields = mutableMapOf<String, Any>()
            if (vpn || caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) {
                fields["vpnActive"] = vpn
            }
            // Un tunnel peut aussi exposer son support radio. On conserve
            // le type physique uniquement si Android n'en indique qu'un.
            val links = listOfNotNull(
                "wifi".takeIf { caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) },
                "ethernet".takeIf { caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) },
                "mobile".takeIf { caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) },
            )
            fields["networkType"] = links.singleOrNull() ?: if (vpn) "vpn" else "other"
            fields
        } catch (_: RuntimeException) {
            // Permission absente, service non disponible, TV ancienne.
            emptyMap()
        }
    }
}
