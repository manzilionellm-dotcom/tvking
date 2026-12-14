package com.manzilionellm.native_video_player.network

import android.content.Context
import android.content.ContextWrapper
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import java.io.File
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Vérifie le vrai AndroidKeyStore et les octets persistés, sans secret réel. */
@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 23)
class SecurePlaybackNetworkStoreTest {
    private lateinit var folder: File
    private lateinit var store: SecurePlaybackNetworkStore

    @Before fun prepare() {
        val app = ApplicationProvider.getApplicationContext<Context>()
        folder = File(app.noBackupFilesDir, "network-store-test-${System.nanoTime()}").apply { mkdirs() }
        val isolated = object : ContextWrapper(app) {
            override fun getNoBackupFilesDir() = folder
        }
        store = SecurePlaybackNetworkStore(isolated)
    }

    @After fun clean() { folder.deleteRecursively() }

    @Test fun absentStaysAbsentAndWritesOnlyAuthenticatedCiphertext() {
        assertNull(store.read())
        assertTrue(folder.listFiles().orEmpty().isEmpty())
        val json = "{\"enabled\":true,\"password\":\"a-unique-test-secret\"}"
        store.write(json)
        val file = File(folder, SecurePlaybackNetworkStore.FILE_NAME)
        val first = file.readBytes()
        assertFalse(first.toString(Charsets.UTF_8).contains("a-unique-test-secret"))
        assertEquals(json, store.read())
        store.write(json)
        assertFalse(first.contentEquals(file.readBytes()))
        assertEquals(json, store.read())
        store.clear()
        assertNull(store.read())
        assertTrue(folder.listFiles().orEmpty().isEmpty())
    }

    @Test fun corruptCiphertextFailsClosedAndCanBeCleared() {
        store.write("{\"enabled\":true}")
        val file = File(folder, SecurePlaybackNetworkStore.FILE_NAME)
        val corrupt = file.readBytes()
        corrupt[corrupt.lastIndex] = (corrupt.last().toInt() xor 1).toByte()
        file.writeBytes(corrupt)
        try {
            store.read()
            fail("Une configuration corrompue doit signaler un échec")
        } catch (failure: SecurePlaybackNetworkStore.Failure) {
            assertEquals("network_storage_read_failed", failure.code)
        }
        store.clear()
        assertNull(store.read())
    }

    @Test fun rejectedJsonDoesNotOverwriteExistingConfiguration() {
        val before = "{\"enabled\":false}"
        store.write(before)
        for (invalid in listOf("not JSON", "{\"password\":\"${"x".repeat(70 * 1024)}\"}")) {
            try {
                store.write(invalid)
                fail("JSON invalide ou trop grand accepté")
            } catch (failure: SecurePlaybackNetworkStore.Failure) {
                assertEquals("network_settings_invalid", failure.code)
            }
            assertEquals(before, store.read())
        }
    }
}
