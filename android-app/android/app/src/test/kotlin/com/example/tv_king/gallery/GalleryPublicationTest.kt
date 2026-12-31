package com.example.tv_king.gallery

import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files

/**
 * Test JVM autonome, exécutable avec kotlinc sur PublicationGuard.kt,
 * GalleryExportPolicy.kt et ce fichier. Aucun appareil ou codec simulé.
 */
fun main() {
    val source = Files.createTempFile("zuno-test-", ".ts").toFile()
    val content = ByteArray(400_007) { (it % 251).toByte() }
    source.writeBytes(content)
    val guard = object : PublicationGuard() {
        var cancelled = false
        override fun check() {
            if (cancelled) throw ExportFailure("CANCELLED", "Annulé")
        }
    }

    fun expectCancellation(task: () -> Unit) {
        try {
            task()
            error("Annulation omise")
        } catch (e: ExportFailure) {
            check(e.code == "CANCELLED")
            check(source.readBytes().contentEquals(content))
        } finally {
            guard.cancelled = false
        }
    }

    try {
        check(GalleryExportPolicy.canRemux("video/avc", "audio/mp4a-latm", true))
        check(!GalleryExportPolicy.canRemux("video/hevc", "audio/mp4a-latm", true))
        check(!GalleryExportPolicy.canRemux("video/avc", "audio/ac3", true))
        val mp4 = File("remux.mp4")
        val encoded = File("encoded.mp4")
        check(guard.convert({ mp4 }, { error("Réencodage inutile") }) == mp4)
        check(guard.convert({ null }, { encoded }) == encoded)
        check(guard.convert({ null }, { null }) == null)

        expectCancellation {
            guard.cancelled = true
            guard.convert({ error("Remux après annulation") }, { error("Encodage après annulation") })
        }
        expectCancellation {
            guard.convert({ guard.cancelled = true; null }, { error("Repli après annulation") })
        }
        expectCancellation {
            guard.convert({ throw ExportFailure("CANCELLED", "") }, { error("Repli interdit") })
        }
        expectCancellation {
            guard.convert({ null }, { guard.cancelled = true; guard.check(); encoded })
        }

        val complete = ByteArrayOutputStream()
        check(guard.copy(source, complete) == content.size.toLong())
        check(complete.toByteArray().contentEquals(content))
        val interrupted = object : ByteArrayOutputStream() {
            override fun write(bytes: ByteArray, offset: Int, size: Int) {
                super.write(bytes, offset, size)
                guard.cancelled = true
            }
        }
        expectCancellation { guard.copy(source, interrupted) }
        check(interrupted.size() in 1 until content.size)
        expectCancellation {
            guard.cancelled = true
            guard.publish { error("Un fichier partiel ne doit jamais être visible") }
        }
        var published = false
        guard.publish { published = true }
        check(published)
        check(source.readBytes().contentEquals(content))
        println("OK — remux, repli, annulation avant et pendant conversion/copie, publication et source intacte")
    } finally {
        source.delete()
    }
}
