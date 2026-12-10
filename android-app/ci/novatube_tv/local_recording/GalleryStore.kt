package com.example.tv_king.novatube

import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Publication de REC via le journal MediaStore de ZUNO 124, dans la pellicule NOVATUBE. Hors UI. */
class GalleryStore(private val context: Context) {
    companion object {
        // Deux moteurs Flutter peuvent finaliser la même capture pendant une recréation.
        private val lock = Any()
    }

    private val resolver = context.contentResolver
    private val journal = context.getSharedPreferences("novatube_publications", Context.MODE_PRIVATE)
    private val tvDirectory = Environment.DIRECTORY_MOVIES + "/NOVATUBE/"
    private val relativeDirectory: String by lazy {
        val mode = context.resources.configuration.uiMode and Configuration.UI_MODE_TYPE_MASK
        val pm = context.packageManager
        if (mode != Configuration.UI_MODE_TYPE_TELEVISION &&
            !pm.hasSystemFeature(PackageManager.FEATURE_LEANBACK) &&
            pm.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN)) {
            Environment.DIRECTORY_DCIM + "/Camera/"
        } else tvDirectory
    }
    private val collection: android.net.Uri
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        } else {
            MediaStore.Video.Media.EXTERNAL_CONTENT_URI
        }

    @Suppress("DEPRECATION")
    private fun legacyTarget(name: String, directory: String = relativeDirectory): File {
        val base = Environment.getExternalStoragePublicDirectory(directory.substringBefore('/'))
        return File(File(base, directory.substringAfter('/').trimEnd('/')), name)
    }

    /** Le répertoire et l'auteur font partie de l'identité, une autre vidéo homonyme est ignorée. */
    @Suppress("DEPRECATION")
    private fun alreadyPublished(name: String, directory: String = relativeDirectory): Boolean {
        val modern = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
        val where = if (modern) {
            "${MediaStore.MediaColumns.DISPLAY_NAME} = ? AND ${MediaStore.MediaColumns.RELATIVE_PATH} = ? " +
                "AND ${MediaStore.MediaColumns.OWNER_PACKAGE_NAME} = ? AND ${MediaStore.MediaColumns.IS_PENDING} = 0"
        } else {
            "${MediaStore.MediaColumns.DATA} = ?"
        }
        val args = if (modern) arrayOf(name, directory, context.packageName)
            else arrayOf(legacyTarget(name, directory).absolutePath)
        val cursor = context.contentResolver.query(collection, arrayOf(MediaStore.MediaColumns.SIZE), where, args, null)
            ?: throw IOException("Catalogue vidéo Android indisponible")
        return cursor.use { it.moveToFirst() && it.getLong(0) > 0L }
    }


    private fun checkName(name: String) {
        require(name.isNotBlank() && name != "." && name != ".." &&
            '/' !in name && '\\' !in name && name.none { it.code < 32 })
    }

    /** Le journal privé conserve l'URI réellement attribuée, même si le téléphone ajuste le nom. */
    fun isPublished(name: String): Boolean = synchronized(lock) {
        checkName(name)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            return@synchronized alreadyPublished(name) ||
                (relativeDirectory != tvDirectory && alreadyPublished(name, tvDirectory))
        }
        val saved = journal.getString(name, null)
        if (saved == null) {
            // Le journal conserve les URI automatiques des versions précédentes. À partir
            // d’Android 11, rechercher aussi une ancienne publication sans entrée de journal.
            return@synchronized Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
                (alreadyPublished(name) || (relativeDirectory != tvDirectory && alreadyPublished(name, tvDirectory)))
        }
        val uri = Uri.parse(saved)
        // Cette URI provient directement de notre insertion et reste la même si Android renomme la vidéo.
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
    fun publish(file: File, name: String, takenAt: Long, remember: Boolean) = synchronized(lock) {
        require(file.isFile && file.length() > 0L)
        checkName(name)
        if (remember && isPublished(name)) return@synchronized
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, name)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            put(MediaStore.Video.Media.DATE_TAKEN, takenAt)
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            publishLegacy(file, name, takenAt)
            return@synchronized
        }
        values.put(MediaStore.Video.Media.RELATIVE_PATH, relativeDirectory)
        values.put(MediaStore.Video.Media.IS_PENDING, 1)
        val uri = resolver.insert(collection, values) ?: throw IOException("Insertion MediaStore refusée")
        try {
            if (remember && !journal.edit().putString(name, uri.toString()).commit())
                throw IOException("Publication impossible à mémoriser")
            val copied = resolver.openOutputStream(uri, "w")?.use { out -> file.inputStream().use { it.copyTo(out) } }
            if (copied != file.length()) throw IOException("Copie MediaStore incomplète")
            val finalValues = ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }
            if (resolver.update(uri, finalValues, null, null) != 1) throw IOException("Publication MediaStore refusée")
        } catch (e: Exception) {
            // Le journal conserve l'URI en cas de panne du fournisseur, pour la prochaine tentative.
            val retired = runCatching { resolver.delete(uri, null, null) }.isSuccess
            if (remember && retired) journal.edit().remove(name).commit()
            throw e
        }
        Unit
    }

    private fun publishLegacy(dataFile: File, name: String, takenAt: Long) {
        // Sous Android 7–9, pas d'IS_PENDING. Préparer le fichier dans le même
        // dossier avec un nom caché, puis publier en une seule opération locale.
        val target = legacyTarget(name)
        val dir = target.parentFile ?: throw IOException("Dossier Movies indisponible")
        if (!dir.isDirectory && !dir.mkdirs()) throw IOException("Dossier Movies indisponible")
        if (!target.exists()) {
            val stage = File.createTempFile(".novatube-", ".part", dir)
            try {
                stage.outputStream().use { to ->
                    val bytes = dataFile.inputStream().use { it.copyTo(to) }
                    if (bytes == 0L || bytes != dataFile.length()) throw IOException("Copie incomplète")
                    to.fd.sync()
                }
                if (!stage.renameTo(target)) throw IOException("Création du MP4 impossible")
            } finally {
                stage.delete()
            }
        }
        if (target.length() != dataFile.length()) throw IOException("Un fichier différent porte déjà ce nom")
        // Un arrêt entre le renommage et l'indexation se reprend sur le fichier complet.
        // Le scanner publie aussi la durée, la date et les dimensions utilisées par les galeries.
        target.setLastModified(takenAt)
        val scanned = CountDownLatch(1)
        var indexed: Uri? = null
        MediaScannerConnection.scanFile(context, arrayOf(target.absolutePath), arrayOf("video/mp4")) { _, uri ->
            indexed = uri
            scanned.countDown()
        }
        if (!scanned.await(30, TimeUnit.SECONDS) || indexed == null || !alreadyPublished(name)) {
            throw IOException("Le MP4 attend son indexation par la galerie Android")
        }
    }
}
