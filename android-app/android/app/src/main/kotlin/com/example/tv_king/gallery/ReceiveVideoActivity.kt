package com.example.tv_king.gallery

import android.Manifest
import android.app.Activity
import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.provider.MediaStore
import android.webkit.MimeTypeMap
import android.widget.ProgressBar
import android.widget.Toast
import com.example.tv_king.R
import java.io.File
import java.io.IOException
import java.security.DigestInputStream
import java.security.MessageDigest
import java.util.concurrent.Executors

/** Point d'entrée du bouton Partager Android. Le lecteur Flutter reste indépendant. */
class ReceiveVideoActivity : Activity() {
    private var transfer: VideoShare? = null
    private var requestedPermission = false

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        setTitle(R.string.zuno_share_saving)
        setContentView(ProgressBar(this))
        requestedPermission = state?.getBoolean("requestedPermission") ?: false
        @Suppress("DEPRECATION")
        val retained = lastNonConfigurationInstance as? VideoShare
        val uri = runCatching { streamWithGrant(intent) }.getOrNull()
        if (uri == null) {
            complete(R.string.zuno_share_failed, false)
            return
        }
        val job = retained ?: VideoShare(applicationContext, uri)
        transfer = job
        job.onChange = ::showState
        if (retained == null) job.checkExisting() else showState(job.state)
    }

    /** N'accepte qu'un document explicitement partagé avec une délégation de lecture. */
    @Suppress("DEPRECATION")
    private fun streamWithGrant(message: Intent): Uri? {
        if (message.action != Intent.ACTION_SEND || message.type?.startsWith("video/") != true) return null
        // Android migre le stream de ACTION_SEND vers ClipData avant la livraison.
        // La délégation du système est attachée à ce ClipData, pas aux extras libres.
        val uri = message.clipData?.takeIf { it.itemCount == 1 }?.getItemAt(0)?.uri ?: return null
        val extra = if (Build.VERSION.SDK_INT >= 33) {
            message.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        } else {
            message.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
        }
        if (extra != null && extra != uri) return null
        if (uri.scheme != ContentResolver.SCHEME_CONTENT || uri.authority.isNullOrBlank() ||
            message.flags and Intent.FLAG_GRANT_READ_URI_PERMISSION == 0) return null
        // Une application peut construire elle-même un Intent explicite. Le drapeau
        // seul ne suffit pas : ne republier aucun fichier interne, même si Android
        // considère que le processus ZUNO peut le lire en tant que propriétaire.
        val authority = uri.authority.orEmpty().substringAfterLast('@')
        val ownProviders = packageManager.getPackageInfo(packageName, PackageManager.GET_PROVIDERS).providers
        if (ownProviders?.any { authority in it.authority.orEmpty().split(';') } == true) return null
        return uri.takeIf { checkUriPermission(it, Process.myPid(), Process.myUid(),
            Intent.FLAG_GRANT_READ_URI_PERMISSION) == PackageManager.PERMISSION_GRANTED }
    }

    private fun showState(state: ShareState) {
        when (state) {
            ShareState.CHECKED -> {
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q &&
                    checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                    if (!requestedPermission) {
                        requestedPermission = true
                        requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), 1)
                    }
                } else transfer?.save()
            }
            ShareState.EXISTS -> complete(R.string.zuno_share_present, true)
            ShareState.SAVED -> complete(R.string.zuno_share_saved, true)
            ShareState.FAILED -> complete(R.string.zuno_share_failed, false)
            else -> Unit
        }
    }

    override fun onRequestPermissionsResult(code: Int, names: Array<String>, results: IntArray) {
        super.onRequestPermissionsResult(code, names, results)
        if (code == 1) {
            requestedPermission = false
            if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) transfer?.save()
            else complete(R.string.zuno_share_denied, false)
        }
    }

    private fun complete(message: Int, success: Boolean) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_LONG).show()
        setResult(if (success) RESULT_OK else RESULT_CANCELED)
        finish()
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        out.putBoolean("requestedPermission", requestedPermission)
    }

    @Deprecated("Le travail est local à cette activité native")
    override fun onRetainNonConfigurationInstance(): Any? = transfer

    override fun onDestroy() {
        transfer?.onChange = null
        if (isFinishing) transfer?.cancelled = true
        super.onDestroy()
    }
}

private enum class ShareState { CHECKING, CHECKED, SAVING, EXISTS, SAVED, FAILED }

private class VideoShare(private val context: Context, private val uri: Uri) {
    // Une rotation conserve le transfert, mais jamais l'ancienne activité ni sa vue.
    var state = ShareState.CHECKING
        private set
    var onChange: ((ShareState) -> Unit)? = null
    @Volatile var cancelled = false
    private val main = Handler(Looper.getMainLooper())

    fun checkExisting() = dispatch {
        if (isPublicGalleryVideo()) ShareState.EXISTS else ShareState.CHECKED
    }

    fun save() {
        if (state != ShareState.CHECKED) return
        state = ShareState.SAVING
        dispatch {
            importOriginal()
            ShareState.SAVED
        }
    }

    private fun dispatch(action: () -> ShareState) {
        worker.execute {
            if (cancelled) return@execute
            val result = try { action() } catch (_: Exception) { ShareState.FAILED }
            main.post {
                state = result
                if (!cancelled) onChange?.invoke(result)
            }
        }
    }

    private fun isPublicGalleryVideo(): Boolean {
        val mediaUri = when (uri.authority) {
            MediaStore.AUTHORITY -> uri
            "com.android.providers.media.documents", "com.android.externalstorage.documents" ->
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
                    runCatching { MediaStore.getMediaUri(context, uri) }.getOrNull() else null
            else -> null
        } ?: return false
        val path = mediaUri.pathSegments
        if (mediaUri.authority != MediaStore.AUTHORITY || path.firstOrNull() == "internal" ||
            path.lastOrNull()?.toLongOrNull() == null) return false
        val video = path.size == 4 && path[1] == "video" && path[2] == "media"
        val file = path.size == 3 && path[1] == "file"
        if (!video && !file) return false
        val cols = mutableListOf(MediaStore.MediaColumns.SIZE)
        if (Build.VERSION.SDK_INT >= 29) cols += MediaStore.MediaColumns.IS_PENDING
        if (Build.VERSION.SDK_INT >= 30) cols += MediaStore.MediaColumns.IS_TRASHED
        if (file) cols += MediaStore.Files.FileColumns.MEDIA_TYPE
        // L'URI équivalente issue de DocumentsProvider peut être inaccessible.
        // Dans ce cas on lit le document d'origine avec le droit du partage.
        return runCatching {
            context.contentResolver.query(mediaUri, cols.toTypedArray(), null, null, null)?.use {
                it.moveToFirst() && it.getLong(0) > 0 && cols.drop(1).all { column ->
                    val value = it.getInt(it.getColumnIndexOrThrow(column))
                    if (column == MediaStore.Files.FileColumns.MEDIA_TYPE)
                        value == MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO else value == 0
                }
            } ?: false
        }.getOrDefault(false)
    }

    private fun importOriginal() {
        val resolver = context.contentResolver
        val dir = File(context.cacheDir, "zuno-video-share")
        if (!dir.isDirectory && !dir.mkdirs()) throw IOException("Cache inaccessible")
        // Un seul import à la fois. Une copie interrompue par l'arrêt du processus
        // n'est jamais publique et peut être retirée à la prochaine réception.
        dir.listFiles()?.forEach { it.delete() }
        val staged = File.createTempFile("incoming-", ".video", dir)
        try {
            val digest = MessageDigest.getInstance("SHA-256")
            val asset = resolver.openAssetFileDescriptor(uri, "r") ?: throw IOException("Vidéo inaccessible")
            asset.use {
                val advertisedLength = it.length
                DigestInputStream(it.createInputStream(), digest).use { source ->
                    staged.outputStream().use { dest ->
                        val buf = ByteArray(128 * 1024)
                        while (!cancelled) {
                            val n = source.read(buf)
                            if (n < 0) break
                            dest.write(buf, 0, n)
                        }
                    }
                }
                if (advertisedLength >= 0 && staged.length() != advertisedLength)
                    throw IOException("Partage vidéo incomplet")
            }
            if (cancelled || staged.length() == 0L) throw IOException("Vidéo vide ou annulée")
            // Le type déclaré par l'expéditeur ne prouve pas la présence de vidéo.
            // On conserve les octets d'origine, y compris rotation, audio et HDR.
            val probe = MediaMetadataRetriever()
            val mime = try {
                probe.setDataSource(staged.absolutePath)
                require(probe.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO) == "yes")
                probe.extractMetadata(MediaMetadataRetriever.METADATA_KEY_MIMETYPE)
                    ?.takeIf { it.startsWith("video/") }
                    ?: resolver.getType(uri)?.takeIf { it.startsWith("video/") && '*' !in it }
                    ?: throw IOException("Type vidéo inconnu")
            } finally { probe.release() }
            val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mime)
                ?.takeIf { it.matches(Regex("[a-zA-Z0-9]{1,8}")) } ?: "video"
            val id = digest.digest().joinToString("") { "%02x".format(it) }
            if (!cancelled) GalleryStore(context).publish(staged, "ZUNO_${id}.${ext}", mime)
        } finally {
            staged.delete()
        }
    }

    companion object {
        private val worker = Executors.newSingleThreadExecutor()
    }
}
