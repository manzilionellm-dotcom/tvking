package com.example.tv_king.gallery

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Publie aussi bien un MP4 issu de REC qu'un fichier vidéo reçu intact. Les appels sont hors UI. */
class GalleryStore(private val context: Context) {
    companion object {
        // Deux activités (partage et lecteur) peuvent terminer au même instant.
        private val lock = Any()
    }

    private val resolver = context.contentResolver
    private val journal = context.getSharedPreferences("zuno_gallery", Context.MODE_PRIVATE)
    private val directory = Environment.DIRECTORY_MOVIES + "/ZUNO/"

    private val collection: Uri
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        else MediaStore.Video.Media.EXTERNAL_CONTENT_URI

    private fun checkName(name: String) {
        require(name.isNotBlank() && name != "." && name != ".." &&
            '/' !in name && '\\' !in name && name.none { it.code < 32 })
    }

    @Suppress("DEPRECATION")
    private fun legacyFile(name: String) = File(
        File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MOVIES), "ZUNO"), name,
    )

    /** Le journal privé conserve l'URI réellement attribuée, même si le téléphone ajuste le nom. */
    fun isPublished(name: String): Boolean = synchronized(lock) {
        checkName(name)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            val target = legacyFile(name)
            if (!target.isFile || target.length() == 0L) return@synchronized false
            @Suppress("DEPRECATION")
            val cursor = resolver.query(collection, arrayOf(MediaStore.Video.Media._ID),
                "${MediaStore.Video.Media.DATA} = ?", arrayOf(target.absolutePath), null)
                ?: throw IOException("Catalogue vidéo Android indisponible")
            return@synchronized cursor.use { it.moveToFirst() }
        }
        val saved = journal.getString(name, null) ?: return@synchronized false
        val uri = Uri.parse(saved)
        // OWNER_PACKAGE_NAME n'est public qu'à partir d'Android 11 ; notre journal
        // privé ne contient que des URI obtenues directement de notre propre insert().
        val fields = arrayOf(MediaStore.MediaColumns.IS_PENDING, MediaStore.MediaColumns.SIZE)
        val cursor = resolver.query(uri, fields, null, null, null)
            ?: throw IOException("Catalogue vidéo Android indisponible")
        val state = cursor.use { if (it.moveToFirst()) it.getInt(0) to it.getLong(1) else null }
        if (state?.first == 0 && state.second > 0) return@synchronized true
        if (state?.first == 1) resolver.delete(uri, null, null)
        journal.edit().remove(name).commit()
        false
    }

    /** Invisible jusqu'à la clôture. Un deuxième appel avec la même clé ne crée pas de doublon. */
    internal fun publish(
        file: File,
        name: String,
        mime: String = "video/mp4",
        takenAt: Long = file.lastModified(),
        remember: Boolean = true,
        guard: PublicationGuard = PublicationGuard(),
    ) = synchronized(lock) {
        guard.check()
        require(file.isFile && file.length() > 0L && mime.startsWith("video/"))
        checkName(name)
        if (remember && isPublished(name)) return@synchronized
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, name)
            put(MediaStore.Video.Media.MIME_TYPE, mime)
            put(MediaStore.Video.Media.DATE_TAKEN, takenAt)
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            publishLegacy(file, name, mime, takenAt, guard)
            return@synchronized
        }
        values.put(MediaStore.Video.Media.RELATIVE_PATH, directory)
        values.put(MediaStore.Video.Media.IS_PENDING, 1)
        val uri = resolver.insert(collection, values) ?: throw IOException("Insertion MediaStore refusée")
        try {
            if (remember && !journal.edit().putString(name, uri.toString()).commit())
                throw IOException("Publication impossible à mémoriser")
            val copied = resolver.openOutputStream(uri, "w")?.use { out -> guard.copy(file, out) }
            if (copied != file.length()) throw IOException("Copie MediaStore incomplète")
            val finalValues = ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }
            guard.publish {
                if (resolver.update(uri, finalValues, null, null) != 1) throw IOException("Publication MediaStore refusée")
            }
        } catch (e: Exception) {
            // Le journal conserve l'URI en cas de panne du fournisseur, pour la prochaine tentative.
            val retired = runCatching { resolver.delete(uri, null, null) }.isSuccess
            if (remember && retired) journal.edit().remove(name).commit()
            throw e
        }
        Unit
    }

    @Suppress("DEPRECATION")
    private fun publishLegacy(file: File, name: String, mime: String, takenAt: Long, guard: PublicationGuard) {
        val target = legacyFile(name)
        val dir = target.parentFile ?: throw IOException("Dossier Movies indisponible")
        if (!dir.isDirectory && !dir.mkdirs()) throw IOException("Dossier Movies indisponible")
        if (!target.exists()) {
            val stage = File.createTempFile(".zuno-", ".part", dir)
            try {
                stage.outputStream().use { out ->
                    if (guard.copy(file, out) != file.length()) throw IOException("Copie incomplète")
                    out.fd.sync()
                }
                guard.publish {
                    if (!stage.renameTo(target)) throw IOException("Création de la vidéo impossible")
                }
            } finally {
                stage.delete()
            }
        }
        // Après un arrêt entre renommage et indexation, le fichier complet est réutilisé.
        if (target.length() != file.length()) throw IOException("Un fichier différent porte déjà ce nom")
        // Android 7–9 ne peut pas publier avec IS_PENDING. L’indexation du fichier
        // finalisé permet à la galerie de trouver aussi la durée et les dimensions.
        target.setLastModified(takenAt)
        val scan = CountDownLatch(1)
        var indexed: Uri? = null
        MediaScannerConnection.scanFile(context, arrayOf(target.absolutePath), arrayOf(mime)) { _, uri ->
            indexed = uri
            scan.countDown()
        }
        if (!scan.await(30, TimeUnit.SECONDS) || indexed == null || !isPublished(name)) {
            throw IOException("En attente d’indexation dans la galerie Android")
        }
    }
}
