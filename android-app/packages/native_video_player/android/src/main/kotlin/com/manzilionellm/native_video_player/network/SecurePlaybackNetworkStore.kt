package com.manzilionellm.native_video_player.network

import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.File
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/**
 * Configuration locale chiffrée, exclue de la sauvegarde Android. La clé reste
 * dans AndroidKeyStore ; le JSON n'est jamais écrit en clair, même en cas de
 * panne. AtomicFile conserve l'ancienne configuration si une écriture échoue.
 * La création/lecture de clé n'arrive qu'à l'écriture ou si un fichier existe.
 */
internal class SecurePlaybackNetworkStore(
    context: Context,
    slot: Slot = Slot.PLAYBACK,
) {
    // Cloisonnement strict : ni la réinitialisation du lecteur ni une
    // rotation Atlas ne modifient l'identité des autres services.
    enum class Slot(val filename: String, val alias: String) {
        PLAYBACK(FILE_NAME, KEY_ALIAS),
        DEVICE("zuno-device-v1.enc", "zuno.device.aes.v1"),
        ATLAS("zuno-atlas-v1.enc", "zuno.atlas.aes.v1"),
    }
    private val alias = slot.alias
    private val file = File(context.noBackupFilesDir, slot.filename)
    private val atomic = AtomicFile(file)

    fun read(): String? = synchronized(lock) {
        if (!exists()) return@synchronized null
        requireKeystore()
        try {
            val packed = atomic.openRead().use { input ->
                val bytes = ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    if (bytes.size() + count > MAX_JSON_BYTES + 64) throw IOException()
                    bytes.write(buffer, 0, count)
                }
                bytes.toByteArray()
            }
            if (packed.size < 4 + 12 + 16 || !packed.copyOfRange(0, 4).contentEquals(MAGIC)) {
                throw IOException()
            }
            val nonce = packed.copyOfRange(4, 16)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(create = false), GCMParameterSpec(128, nonce))
            cipher.updateAAD(MAGIC)
            val plain = cipher.doFinal(packed, 16, packed.size - 16)
            if (plain.size > MAX_JSON_BYTES) throw IOException()
            val json = plain.toString(Charsets.UTF_8)
            JSONObject(json)
            json
        } catch (_: Exception) {
            throw Failure("network_storage_read_failed")
        }
    }

    fun write(json: String) = synchronized(lock) {
        val bytes = json.toByteArray(Charsets.UTF_8)
        if (bytes.size > MAX_JSON_BYTES) throw Failure("network_settings_invalid")
        try { JSONObject(json) } catch (_: Exception) { throw Failure("network_settings_invalid") }
        requireKeystore()
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key(create = true))
            cipher.updateAAD(MAGIC)
            val ciphertext = cipher.doFinal(bytes)
            val nonce = cipher.iv
            if (nonce.size != 12) throw IOException()
            val stream = atomic.startWrite()
            try {
                stream.write(MAGIC)
                stream.write(nonce)
                stream.write(ciphertext)
                atomic.finishWrite(stream)
            } catch (error: Exception) {
                atomic.failWrite(stream)
                throw error
            }
        } catch (_: Exception) {
            throw Failure("network_storage_write_failed")
        }
    }

    fun clear() = synchronized(lock) {
        // Supprimer le fichier n'exige ni d'ouvrir ni de générer une clé. La
        // clé système peut rester inutilisée ; aucune donnée ne la référence.
        try {
            atomic.delete()
            if (exists()) throw IOException()
        } catch (_: Exception) {
            throw Failure("network_storage_clear_failed")
        }
    }

    private fun exists() = file.exists() || File(file.path + ".bak").exists()

    private fun requireKeystore() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            throw Failure("network_storage_unavailable")
        }
    }

    private fun key(create: Boolean): SecretKey {
        // Garde explicite aussi ici pour le vérificateur Android/API 21–22.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            throw Failure("network_storage_unavailable")
        }
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = store.getKey(alias, null)
        if (existing is SecretKey) return existing
        if (!create) throw IOException()
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(
            alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .setRandomizedEncryptionRequired(true)
            .build())
        return generator.generateKey()
    }

    class Failure(val code: String) : Exception()

    companion object {
        internal const val FILE_NAME = "zuno-playback-network-v1.enc"
        private const val KEY_ALIAS = "zuno.playback_network.aes.v1"
        private const val MAX_JSON_BYTES = 64 * 1024
        private val MAGIC = byteArrayOf(0x5a, 0x4e, 0x50, 0x31) // ZNP1
        // Plusieurs moteurs Flutter éventuels sérialisent aussi leurs fichiers.
        private val lock = Any()
    }
}
