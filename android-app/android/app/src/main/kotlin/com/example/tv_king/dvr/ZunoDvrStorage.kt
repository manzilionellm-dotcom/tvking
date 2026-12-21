package com.example.tv_king.dvr

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.os.storage.StorageManager
import android.provider.DocumentsContract
import android.system.Os
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.IOException
import java.lang.ref.WeakReference
import java.security.MessageDigest
import java.util.concurrent.Executors

/**
 * Un disque est choisi par son identifiant de volume, jamais par un chemin
 * fourni par le panel. Le service peut rouvrir le dossier sans activité.
 * Aucune permission de gestion de tous les fichiers n'est nécessaire.
 */
object ZunoDvrStorage {
    private const val CHANNEL = "com.sevenmotion.zuno/dvr_storage"
    private const val TV = "tv"
    private const val CHOICE = "volume"
    private const val PICK_FILE = 55029
    private const val MIB = 1024L * 1024
    private const val START_BYTES = 256 * MIB
    private const val STOP_BYTES = 128 * MIB
    private val io = Executors.newSingleThreadExecutor()
    // Une copie USB de deux heures ne doit pas retarder la surveillance
    // de l'espace des enregistrements démarrés entre-temps.
    private val copies = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var screen: WeakReference<Activity>? = null
    private var picker: Copy? = null

    private class LowSpace : IOException()
    private data class Disk(val id: String, val label: String, val base: File)
    private data class Copy(val path: String, val result: MethodChannel.Result)

    fun attach(activity: Activity) {
        screen = WeakReference(activity)
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences("zuno_dvr_storage", Context.MODE_PRIVATE)

    private fun disks(context: Context): List<Disk> {
        val result = mutableListOf<Disk>()
        val roots = context.getExternalFilesDirs(null)
        val primary = roots.firstOrNull()?.takeIf {
            Environment.getExternalStorageState(it) == Environment.MEDIA_MOUNTED &&
                !Environment.isExternalStorageRemovable(it) && it.canWrite()
        }
        result += Disk(TV, "", (primary ?: context.filesDir).canonicalFile)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return result

        val manager = context.getSystemService(Context.STORAGE_SERVICE) as StorageManager
        for (root in roots) {
            if (root == null || root == primary) continue
            // Une clé peut avoir été débranchée pendant l'énumération.
            try {
                val volume = manager.getStorageVolume(root) ?: continue
                val uuid = volume.uuid?.takeIf { it.isNotBlank() } ?: continue
                if (volume.state != Environment.MEDIA_MOUNTED || !volume.isRemovable ||
                    !root.isDirectory || !root.canWrite()) continue
                val description = volume.getDescription(context)
                    .replace(Regex("[\\p{Cntrl}\\u202A-\\u202E\\u2066-\\u2069]"), " ")
                    .trim().take(48).ifBlank { "USB / SD" }
                result += Disk("disk:$uuid", "$description · ${uuid.takeLast(4)}", root.canonicalFile)
            } catch (_: Exception) {
                continue
            }
        }
        // Deux médias clonés ne doivent pas être confondus au rebranchement.
        return result.filter { disk -> result.count { it.id == disk.id } == 1 }
    }

    private fun folder(disk: Disk): File {
        val child = File(disk.base, "Recordings")
        if (child.canonicalFile != child) throw IOException()
        return child
    }

    private fun source(context: Context, path: String): Pair<File, Disk> {
        val file = File(path)
        if (!file.isAbsolute || file.canonicalFile != file || !file.isFile ||
            file.extension.lowercase() !in listOf("mp4", "ts")) throw IOException()
        val disk = disks(context).singleOrNull { folder(it) == file.parentFile } ?: throw IOException()
        return file to disk
    }

    private fun directory(context: Context, id: String): File {
        val disk = disks(context).singleOrNull { it.id == id } ?: throw IOException()
        if (disk.base.usableSpace < START_BYTES) throw LowSpace()
        val dir = folder(disk)
        if (!dir.isDirectory && !dir.mkdirs() && !dir.isDirectory) throw IOException()
        if (dir.canonicalFile != dir || !dir.canWrite()) throw IOException()
        return dir
    }

    private fun query(context: Context, method: String, id: String?, path: String?): Any {
        val prefs = prefs(context)
        val selected = prefs.getString(CHOICE, TV) ?: TV
        return when (method) {
            "disks" -> disks(context).map {
                val bytes = it.base.usableSpace
                mapOf("id" to it.id, "label" to it.label, "selected" to (it.id == selected),
                    "ready" to (bytes >= START_BYTES), "free" to bytes)
            }
            "select" -> {
                directory(context, id ?: throw IOException())
                prefs.edit().putString(CHOICE, id).commit()
            }
            "directory" -> directory(context, selected).absolutePath
            "hasSpace" -> {
                val (file, disk) = source(context, path ?: throw IOException())
                if (!file.canWrite()) throw IOException()
                disk.base.usableSpace >= STOP_BYTES
            }
            "mayExport", "exportAvailability" -> {
                val (file, disk) = source(context, path ?: throw IOException())
                // Le remux et la copie MediaStore coexistent temporairement.
                val free = minOf(context.cacheDir.usableSpace, disk.base.usableSpace)
                val state = when {
                    disk.id != TV -> "external"
                    file.length() <= 0L || file.length() > (free - STOP_BYTES) / 2 -> "lowSpace"
                    else -> "ready"
                }
                if (method == "mayExport") state == "ready" else state
            }
            else -> throw IOException()
        }
    }

    fun register(context: Context, messenger: BinaryMessenger) {
        val app = context.applicationContext
        MethodChannel(messenger, CHANNEL).setMethodCallHandler { call, result ->
            val path = call.argument<String>("path")
            val id = call.argument<String>("id")
            when (call.method) {
                "copyDocument" -> beginCopy(path, result)
                "disks", "select", "directory", "hasSpace", "mayExport", "exportAvailability" -> io.execute {
                    answer(result) { query(app, call.method, id, path) }
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun answer(result: MethodChannel.Result, block: () -> Any) {
        try {
            val value = block()
            main.post { result.success(value) }
        } catch (_: LowSpace) {
            main.post { result.error("DVR_LOW_SPACE", null, null) }
        } catch (_: Exception) {
            main.post { result.error("DVR_DISK", null, null) }
        }
    }

    // Les clés USB temporaires n'apparaissent pas toujours dans
    // getExternalFilesDirs. Le sélecteur système permet une copie locale
    // vers un document choisi explicitement, sans conserver d'autorisation.
    private fun beginCopy(path: String?, result: MethodChannel.Result) {
        val activity = screen?.get()
        if (activity == null || activity.isFinishing || activity.isDestroyed ||
            picker != null || path == null) {
            result.error("DVR_DISK", null, null)
            return
        }
        val mp4 = path.endsWith(".mp4", true)
        val ext = if (mp4) "mp4" else "ts"
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = if (mp4) "video/mp4" else "video/mp2t"
            putExtra(Intent.EXTRA_LOCAL_ONLY, true)
            putExtra(Intent.EXTRA_TITLE, "ZUNO-${System.currentTimeMillis()}.$ext")
        }
        picker = Copy(path, result)
        try {
            activity.startActivityForResult(intent, PICK_FILE)
        } catch (_: Exception) {
            picker = null
            result.error("DVR_DISK", null, null)
        }
    }

    fun onActivityResult(activity: Activity, requestCode: Int, resultCode: Int, data: Intent?): Boolean {
        if (requestCode != PICK_FILE) return false
        val copy = picker ?: return true
        picker = null
        val target = data?.data
        if (resultCode != Activity.RESULT_OK) {
            copy.result.success(null)
        } else if (target == null || target.scheme != "content") {
            copy.result.error("DVR_DISK", null, null)
        } else {
            val app = activity.applicationContext
            copies.execute { answer(copy.result) { copyDocument(app, copy.path, target) } }
        }
        return true
    }

    private fun copyDocument(context: Context, path: String, uri: Uri): Boolean {
        val resolver = context.contentResolver
        var removeEmptyOrPartial = false
        try {
            val file = source(context, path).first
            val size = file.length()
            if (size <= 0L) throw IOException()
            val hash = MessageDigest.getInstance("SHA-256")
            val buffer = ByteArray(256 * 1024)
            resolver.openFileDescriptor(uri, "rw")?.use { descriptor ->
                // ACTION_CREATE_DOCUMENT crée un nouveau document vide.
                // Ne jamais écraser un fichier déjà rempli.
                if (descriptor.statSize != 0L) throw IOException()
                removeEmptyOrPartial = true
                val stats = Os.fstatvfs(descriptor.fileDescriptor)
                if (stats.f_bavail * stats.f_frsize < size + STOP_BYTES) throw LowSpace()
            } ?: throw IOException()
            resolver.openOutputStream(uri, "w")?.use { out ->
                file.inputStream().use { input ->
                    var count = 0L
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        hash.update(buffer, 0, n)
                        out.write(buffer, 0, n)
                        count += n
                    }
                    if (count != size) throw IOException()
                }
            } ?: throw IOException()
            val original = hash.digest()
            resolver.openInputStream(uri)?.use { input ->
                while (true) {
                    val n = input.read(buffer)
                    if (n < 0) break
                    hash.update(buffer, 0, n)
                }
            } ?: throw IOException()
            if (!hash.digest().contentEquals(original)) throw IOException()
            removeEmptyOrPartial = false
            return true
        } finally {
            if (removeEmptyOrPartial) runCatching { DocumentsContract.deleteDocument(resolver, uri) }
        }
    }
}
