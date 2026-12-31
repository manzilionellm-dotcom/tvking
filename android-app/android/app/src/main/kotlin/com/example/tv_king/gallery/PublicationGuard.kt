package com.example.tv_king.gallery

import java.io.File
import java.io.IOException
import java.io.OutputStream

internal class ExportFailure(val code: String, message: String) : IOException(message)

/**
 * La copie et la conversion sont interruptibles. Seule la dernière opération
 * rendant la vidéo visible est indivisible par rapport au bouton Annuler.
 * Le partage et l'export manuel n'ont pas de requête WorkManager associée.
 */
internal open class PublicationGuard {
    open fun check() = Unit

    /** Un remux incompatible autorise le repli, une interruption l'interdit. */
    fun convert(remux: () -> File?, encode: () -> File?): File? {
        check()
        remux()?.let { return it }
        check()
        return encode()
    }

    open fun publish(makeVisible: () -> Unit) {
        check()
        makeVisible()
    }

    /** Vérifie l'annulation entre deux blocs sans jamais modifier le fichier d'entrée. */
    fun copy(source: File, out: OutputStream): Long = source.inputStream().use { input ->
        val buffer = ByteArray(128 * 1024)
        var copied = 0L
        while (true) {
            check()
            val count = input.read(buffer)
            if (count < 0) break
            out.write(buffer, 0, count)
            copied += count
        }
        check()
        copied
    }
}
