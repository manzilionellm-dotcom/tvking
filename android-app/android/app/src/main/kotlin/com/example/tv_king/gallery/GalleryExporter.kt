// =========================================================
//  GalleryExporter.kt — Export d'enregistrements vers la Galerie
// =========================================================
//  Sur Android moderne (10+), les apps n'ont plus accès au stockage
//  externe librement (`scoped storage`). Pour qu'un fichier apparaisse
//  dans la GALERIE PHOTO native du téléphone, il faut passer par
//  MediaStore.Video.Media qui gère automatiquement :
//    - L'indexation du fichier dans la base de données médias
//    - L'apparition dans Galerie, Files, Photos
//    - La survie après désinstallation de l'app
//
//  Méthode exposée :
//    - exportVideo(srcPath, displayName) : bool
//      Convertit l'enregistrement en VRAI MP4 H.264/AAC puis le
//      range dans Movies/ via MediaStore. Retourne true si OK.
//
//  H.264 + AAC compatibles : remux sans ré-encodage ni perte de qualité.
//  Autres codecs : conversion native, si les codecs du téléphone le permettent.
//  Un TS renommé MP4, une piste sonore perdue ou une copie partielle sont
//  des ÉCHECS. Le fichier original reste toujours conservé dans l'application.
//
//  Tout tourne sur un thread d'ARRIÈRE-PLAN (le transcodage peut durer
//  plusieurs secondes) ; le résultat est renvoyé à Flutter sur le thread
//  principal. On ne touche PAS au pipeline d'enregistrement / de lecture.
// =========================================================

package com.example.tv_king.gallery

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.Surface
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileInputStream
import java.io.DataInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.util.UUID
import java.util.concurrent.Executors

class GalleryExporter(
    messenger: BinaryMessenger,
    private val context: Context,
    private val activity: Activity? = null,
    // Retient le moteur pendant l’attente du résultat, sans prolonger le service DVR.
    private val beginPublication: (() -> Runnable)? = null,
) : MethodChannel.MethodCallHandler {

    companion object {
        private const val CHANNEL = "com.manzilionellm.tvking/gallery"
        private const val STORAGE_REQUEST_CODE = 55021
        // L’export manuel reste disponible immédiatement et ne requiert aucun service.
        private val ioExecutor = Executors.newSingleThreadExecutor()
    }

    private val channel: MethodChannel =
        MethodChannel(messenger, CHANNEL).apply {
            setMethodCallHandler(this@GalleryExporter)
        }

    // Le transcodage est lourd → thread dédié. Les callbacks Flutter
    // doivent revenir sur le thread principal (mainHandler).
    private val publications = GalleryPublications(context.applicationContext)
    private val mainHandler = Handler(Looper.getMainLooper())
    private var attached = true
    internal var legacyDenied = false
    private var pendingPermission: Pair<Map<String, Any?>, MethodChannel.Result>? = null

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "cancelPublication" -> {
                val key = (call.arguments as? Map<*, *>)?.get("recordingKey") as? String
                if (key.isNullOrBlank()) {
                    result.error("INVALID_ARGS", "Identifiant d’enregistrement requis", null)
                    return
                }
                publications.cancel(key) { confirmed -> if (attached) result.success(confirmed) }
            }
            "exportVideo", "publishRecording" -> {
                if (pendingPermission != null) {
                    result.error("EXPORT_IN_PROGRESS", "Un export est déjà en cours", null)
                    return
                }
                @Suppress("UNCHECKED_CAST")
                val input = call.arguments as? Map<String, Any?> ?: emptyMap()
                // Seule la commande DVR demande une publication persistante.
                val args = if (call.method == "publishRecording") input else input - "recordingKey"
                if (call.method == "publishRecording" && (args["recordingKey"] as? String).isNullOrBlank()) {
                    result.error("INVALID_ARGS", "Identifiant d’enregistrement requis", null)
                    return
                }
                if (GalleryExportPolicy.legacyPermissionRequired(Build.VERSION.SDK_INT) &&
                    (context.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED ||
                        (beginPublication != null && context.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED))) {
                    // L'autorisation a été proposée avant REC. Une alarme ou une
                    // conversion en veille ne doit jamais ouvrir de dialogue.
                    if (beginPublication != null) {
                        result.error(if (legacyDenied) "PERMISSION_DENIED" else "PERMISSION_REQUIRED", null, null)
                        return
                    }
                    pendingPermission = args to result
                    try {
                        if (activity == null) throw SecurityException("Activity requise pour l'autorisation Android")
                        activity.requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE,
                            Manifest.permission.READ_EXTERNAL_STORAGE), STORAGE_REQUEST_CODE)
                    } catch (e: Exception) {
                        pendingPermission = null
                        finish(result, ExportOutcome.error("PERMISSION_DENIED", e.message))
                    }
                } else {
                    startExport(args, result)
                }
            }
            else -> result.notImplemented()
        }
    }

    fun detach() {
        attached = false
        publications.detach()
        channel.setMethodCallHandler(null)
        pendingPermission = null
    }

    fun onRequestPermissionsResult(requestCode: Int, grantResults: IntArray): Boolean {
        if (requestCode != STORAGE_REQUEST_CODE) return false
        val pending = pendingPermission ?: return true
        pendingPermission = null
        if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            startExport(pending.first, pending.second)
        } else {
            finish(pending.second, ExportOutcome.error("PERMISSION_DENIED", "Accès au dossier Movies refusé"))
        }
        return true
    }

    private fun startExport(args: Map<String, Any?>, result: MethodChannel.Result) {
        val release = beginPublication?.invoke()
        val complete = { outcome: ExportOutcome ->
            try { finish(result, outcome) } finally { release?.run() }
        }
        if (args["recordingKey"] != null) {
            publications.enqueue(args, complete)
            return
        }
        ioExecutor.execute {
            val outcome = GalleryConversion(context.applicationContext).run(args)
            mainHandler.post { complete(outcome) }
        }
    }

    private fun finish(result: MethodChannel.Result, outcome: ExportOutcome) {
        if (!attached) return
        if (outcome.ok) result.success(true)
        else result.error(outcome.code ?: "EXPORT_FAILED", outcome.message, null)
    }

}

/** Le même nom est utilisé pour reconnaître une sortie 126 antérieure à WorkManager. */
internal fun galleryName(context: Context, displayName: String, key: String?): String {
    val stem = GalleryExportPolicy.displayName(displayName).removeSuffix(".mp4")
    val suffix = key?.let { UUID.nameUUIDFromBytes((context.packageName + "/" + it).toByteArray()) }
        ?: UUID.randomUUID()
    return "${stem}_${suffix}.mp4"
}

internal class ExportOutcome private constructor(
    val ok: Boolean,
    val code: String?,
    val message: String?,
) {
    companion object {
        fun success() = ExportOutcome(true, null, null)
        fun error(code: String, message: String?) = ExportOutcome(false, code, message)
    }
}

/** Pipeline partagé entre l’export manuel et un Worker recréé sans moteur Flutter. */
internal class GalleryConversion(
    private val context: Context,
    private val guard: PublicationGuard = PublicationGuard(),
) {
    companion object {
        private const val TAG = "GalleryExporter"
        // Taille plancher du tampon de copie d'échantillon (remux). Une
        // I-frame 4K peut dépasser 1 MiB ; on prend large pour ne pas
        // lever "buffer too small" sur readSampleData.
        private const val MIN_BUFFER_BYTES = 4 * 1024 * 1024

        // Délai d'attente unitaire des opérations MediaCodec (µs).
        private const val CODEC_TIMEOUT_US = 10_000L
        // Une seule conversion matérielle à la fois, y compris si plusieurs REC se terminent ensemble.
        private val codecLock = java.util.concurrent.locks.ReentrantLock(true)
    }

    private val store = GalleryStore(context)
    private data class SourceTracks(
        val videoTrack: Int,
        val videoFormat: MediaFormat,
        val audioTrack: Int,
        val audioFormat: MediaFormat?,
    ) {
        val hasAudio: Boolean get() = audioFormat != null
    }

    fun run(args: Map<String, Any?>): ExportOutcome = try {
        guard.check()
        while (!codecLock.tryLock(250, java.util.concurrent.TimeUnit.MILLISECONDS)) guard.check()
        try {
            guard.check()
            exportVideoBlocking(args)
        } finally {
            codecLock.unlock()
        }
    } catch (e: ExportFailure) {
        ExportOutcome.error(e.code, e.message)
    } catch (e: Exception) {
        Log.e(TAG, "exportVideo failed: ${e.javaClass.simpleName}")
        ExportOutcome.error("EXPORT_FAILED", e.message)
    }

    // ============================================================
    //  EXPORT (thread d'arrière-plan)
    // ============================================================

    private fun exportVideoBlocking(args: Map<String, Any?>): ExportOutcome {
        val srcPath = args["srcPath"] as? String
        val displayName = args["displayName"] as? String

        if (srcPath.isNullOrBlank() || displayName.isNullOrBlank()) {
            return ExportOutcome.error("INVALID_ARGS", "srcPath et displayName requis")
        }

        // Nom reproductible par enregistrement. Après une perte de connexion Flutter
        // entre la publication et son accusé, la relance retrouve exactement le même MP4.
        val key = args["recordingKey"] as? String
        val publicName = galleryName(context, displayName, key)
        if (key != null && store.isPublished(publicName)) {
            guard.publish { /* La sortie a survécu à la fermeture de l'application. */ }
            return ExportOutcome.success()
        }

        val srcFile = File(srcPath)
        // Une conversion peut être longue. Ne jamais présenter comme
        // terminée une capture qui a été tronquée pendant la conversion.
        val expected = (args["expectedBytes"] as? Number)?.toLong()
        fun changed() = expected != null && (expected <= 0L || srcFile.length() != expected)
        if (changed()) return ExportOutcome.error("SRC_CHANGED", null)
        if (!srcFile.isFile) {
            Log.w(TAG, "Source introuvable")
            return ExportOutcome.error("SRC_MISSING", "Fichier introuvable: $srcPath")
        }
        if (srcFile.length() == 0L) {
            Log.w(TAG, "Source vide (0 octets)")
            return ExportOutcome.error(
                "SRC_EMPTY",
                "Fichier .ts vide — libmpv n'a peut-être pas eu le temps de flush",
            )
        }

        guard.check()
        val source = inspectSource(srcFile)
        val dataFile = guard.convert(
            remux = { remuxToMp4(srcFile, source) },
            encode = { transcodeToMp4(srcFile, source) },
        )
            ?: return ExportOutcome.error("CONVERSION_FAILED", "Aucun MP4 H.264/AAC complet n'a été produit")
        return try {
            guard.check()
            validatePortableMp4(dataFile, source)
            if (changed()) return ExportOutcome.error("SRC_CHANGED", null)
            val takenAt = (args["recordedAtMillis"] as? Number)?.toLong()?.takeIf { it > 0L }
                ?: srcFile.lastModified()
            store.publish(dataFile, publicName, takenAt = takenAt, remember = key != null, guard = guard)
            ExportOutcome.success()
        } catch (e: ExportFailure) {
            ExportOutcome.error(e.code, e.message)
        } catch (e: SecurityException) {
            Log.e(TAG, "Écriture MediaStore refusée")
            ExportOutcome.error(
                "PERMISSION_DENIED",
                "Permission MediaStore refusée — vérifie les autorisations de l'app",
            )
        } catch (e: Exception) {
            Log.e(TAG, "insertIntoGallery failed: ${e.javaClass.simpleName}")
            ExportOutcome.error("EXPORT_FAILED", e.message ?: e.javaClass.simpleName)
        } finally {
            dataFile.delete()
        }
    }

    private fun inspectSource(file: File): SourceTracks {
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(file.absolutePath)
            var video = -1
            var audio = -1
            for (index in 0 until extractor.trackCount) {
                val mime = extractor.getTrackFormat(index).getString(MediaFormat.KEY_MIME).orEmpty()
                if (video < 0 && mime.startsWith("video/")) video = index
                if (audio < 0 && mime.startsWith("audio/")) audio = index
            }
            if (video < 0) throw ExportFailure("UNSUPPORTED_CODEC", "Aucune piste vidéo décodable identifiée")
            if (audio < 0) {
                val prefix = ByteArray(minOf(file.length(), 2L * 1024 * 1024).toInt())
                val read = FileInputStream(file).use { input ->
                    var position = 0
                    while (position < prefix.size) {
                        guard.check()
                        val count = input.read(prefix, position, prefix.size - position)
                        if (count < 0) break
                        position += count
                    }
                    position
                }
                val bytes = prefix.copyOf(read)
                if (!GalleryExportPolicy.isMp4Header(bytes) && GalleryExportPolicy.transportStreamOffset(bytes) != null &&
                    GalleryExportPolicy.declaredTsAudio(bytes) != false) {
                    throw ExportFailure("UNSUPPORTED_CODEC", "L'audio TS ne peut pas être préservé par cet appareil")
                }
            }
            return SourceTracks(video, extractor.getTrackFormat(video), audio,
                if (audio >= 0) extractor.getTrackFormat(audio) else null)
        } catch (e: ExportFailure) {
            throw e
        } catch (e: Exception) {
            throw ExportFailure("UNSUPPORTED_CODEC", "Format source non pris en charge")
        } finally {
            extractor.release()
        }
    }

    /** Vérifie le conteneur et les pistes réellement écrites avant toute insertion publique. */
    private fun validatePortableMp4(file: File, source: SourceTracks) {
        val header = ByteArray(12)
        DataInputStream(FileInputStream(file)).use { it.readFully(header) }
        if (!GalleryExportPolicy.isMp4Header(header)) {
            throw ExportFailure("CONVERSION_FAILED", "Conteneur MP4 invalide")
        }
        val output = inspectSource(file)
        if (!GalleryExportPolicy.canRemux(output.videoFormat.getString(MediaFormat.KEY_MIME),
                output.audioFormat?.getString(MediaFormat.KEY_MIME), source.hasAudio) ||
            output.hasAudio != source.hasAudio) {
            throw ExportFailure("CONVERSION_FAILED", "Piste H.264/AAC absente ou audio perdu")
        }
        for (key in listOf(MediaFormat.KEY_WIDTH, MediaFormat.KEY_HEIGHT)) {
            if (!output.videoFormat.containsKey(key) || !source.videoFormat.containsKey(key) ||
                output.videoFormat.getInteger(key) != source.videoFormat.getInteger(key)) {
                throw ExportFailure("CONVERSION_FAILED", "Dimensions de la source non conservées")
            }
        }
        for (track in listOf(output.videoTrack, output.audioTrack).filter { it >= 0 }) {
            val extractor = MediaExtractor()
            try {
                extractor.setDataSource(file.absolutePath)
                extractor.selectTrack(track)
                if (extractor.sampleTrackIndex < 0 || extractor.sampleTime < 0) {
                    throw ExportFailure("CONVERSION_FAILED", "Une piste MP4 est vide")
                }
            } finally {
                extractor.release()
            }
        }
    }

    // ============================================================
    //  NIVEAU 1 : REMUX (copie de pistes, sans ré-encodage)
    // ============================================================

    private fun remuxToMp4(srcFile: File, source: SourceTracks): File? {
        if (!GalleryExportPolicy.canRemux(source.videoFormat.getString(MediaFormat.KEY_MIME),
                source.audioFormat?.getString(MediaFormat.KEY_MIME), source.hasAudio)) return null
        val extractor = MediaExtractor()
        var muxer: MediaMuxer? = null
        val outFile = File.createTempFile("zuno_remux_", ".mp4", context.cacheDir)
        var complete = false
        try {
            extractor.setDataSource(srcFile.absolutePath)
            muxer = MediaMuxer(outFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            setOrientation(muxer, source.videoFormat)
            val indexMap = HashMap<Int, Int>()
            val markedAdts = source.audioFormat?.let {
                it.containsKey(MediaFormat.KEY_IS_ADTS) && it.getInteger(MediaFormat.KEY_IS_ADTS) != 0
            } == true
            val probe = ByteArray(minOf(srcFile.length(), 4L * 188).toInt())
            DataInputStream(FileInputStream(srcFile)).use { it.readFully(probe) }
            val isTransportStream = GalleryExportPolicy.transportStreamOffset(probe) != null
            var maxInputSize = MIN_BUFFER_BYTES
            // Une piste vidéo + la première piste audio : compatible dès API24.
            // Ne jamais accepter une piste refusée en la supprimant silencieusement.
            for (i in listOf(source.videoTrack, source.audioTrack).filter { it >= 0 }) {
                val format = extractor.getTrackFormat(i)
                // La configuration AAC (csd-0) est conservée. Le conteneur de
                // sortie transporte les unités élémentaires sans en-tête ADTS.
                if (i == source.audioTrack && markedAdts) format.setInteger(MediaFormat.KEY_IS_ADTS, 0)
                indexMap[i] = muxer.addTrack(format)
                if (format.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
                    maxInputSize = maxOf(maxInputSize, format.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE))
                }
            }
            if (maxInputSize > GalleryExportPolicy.MAX_SAMPLE_BYTES) return null
            for (srcIndex in indexMap.keys) extractor.selectTrack(srcIndex)
            muxer.start()
            var buffer = ByteBuffer.allocate(maxInputSize)
            val bufferInfo = MediaCodec.BufferInfo()
            val lastPts = HashMap<Int, Long>()
            val sampleCounts = HashMap<Int, Int>()
            while (true) {
                guard.check()
                var sampleSize: Int
                while (true) {
                    try {
                        buffer.clear()
                        sampleSize = extractor.readSampleData(buffer, 0)
                        break
                    } catch (e: IllegalArgumentException) {
                        if (buffer.capacity() >= GalleryExportPolicy.MAX_SAMPLE_BYTES) throw e
                        val newCap = buffer.capacity() * 2
                        buffer = ByteBuffer.allocate(minOf(newCap, GalleryExportPolicy.MAX_SAMPLE_BYTES))
                    }
                }
                if (sampleSize < 0) break
                val dstTrack = indexMap[extractor.sampleTrackIndex]
                if (dstTrack != null && sampleSize > 0) {
                    val pts = extractor.sampleTime
                    if (pts < 0) return null
                    val prev = lastPts[dstTrack]
                    // Les B-frames sont prises en charge à partir d'API25.
                    // Modifier leurs timestamps détruirait la cadence : sur API24,
                    // demander une conversion au lieu d'inventer des PTS.
                    if (Build.VERSION.SDK_INT < 25 && prev != null && pts < prev) return null
                    bufferInfo.flags = sampleFlagsToBufferFlags(extractor.sampleFlags)
                    if (extractor.sampleTrackIndex == source.audioTrack &&
                        (markedAdts || isTransportStream && GalleryExportPolicy.adtsSync(buffer, 0, sampleSize))) {
                        val frames = GalleryExportPolicy.adtsFrames(buffer, sampleSize) ?: return null
                        for (frame in frames) {
                            guard.check()
                            bufferInfo.set(frame.offset, frame.size, pts + frame.timeOffsetUs, bufferInfo.flags)
                            muxer.writeSampleData(dstTrack, buffer, bufferInfo)
                        }
                        lastPts[dstTrack] = pts + frames.last().timeOffsetUs
                        sampleCounts[dstTrack] = (sampleCounts[dstTrack] ?: 0) + frames.size
                    } else {
                        bufferInfo.set(0, sampleSize, pts, bufferInfo.flags)
                        muxer.writeSampleData(dstTrack, buffer, bufferInfo)
                        lastPts[dstTrack] = pts
                        sampleCounts[dstTrack] = (sampleCounts[dstTrack] ?: 0) + 1
                    }
                }
                extractor.advance()
            }
            muxer.stop()
            if (indexMap.values.any { (sampleCounts[it] ?: 0) == 0 }) return null
            complete = true
            return outFile
        } catch (e: ExportFailure) {
            // Une annulation ne doit jamais provoquer un repli vers le transcodage.
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "remux échoué (${e.javaClass.simpleName}: ${e.message})")
            try {
                outFile.delete()
            } catch (_: Exception) {
            }
            return null
        } finally {
            try {
                extractor.release()
            } catch (_: Exception) {
            }
            try {
                muxer?.release()
            } catch (_: Exception) {
            }
            if (!complete) outFile.delete()
        }
    }

    private fun setOrientation(muxer: MediaMuxer, format: MediaFormat) {
        val rotation = if (format.containsKey(MediaFormat.KEY_ROTATION)) format.getInteger(MediaFormat.KEY_ROTATION) else 0
        if (rotation in setOf(0, 90, 180, 270)) muxer.setOrientationHint(rotation)
    }

    // ============================================================
    //  NIVEAU 2 : TRANSCODE (ré-encodage H.264/AAC via MediaCodec)
    // ============================================================

    /** Petit échantillon encodé mis en attente tant que le muxer n'est pas
     *  démarré (on attend d'avoir le format des DEUX encodeurs). */
    private class PendingSample(val data: ByteArray, val info: MediaCodec.BufferInfo)

    /** Conversion native complète : l'audio présent dans la source est obligatoire. */
    private fun transcodeToMp4(srcFile: File, source: SourceTracks): File? {
        guard.check()
        val vFormat = source.videoFormat
        if (!vFormat.containsKey(MediaFormat.KEY_WIDTH) || !vFormat.containsKey(MediaFormat.KEY_HEIGHT)) {
            throw ExportFailure("UNSUPPORTED_CODEC", "Dimensions vidéo inconnues")
        }
        val width = vFormat.getInteger(MediaFormat.KEY_WIDTH)
        val height = vFormat.getInteger(MediaFormat.KEY_HEIGHT)
        val frameRate = sourceFrameRate(srcFile, source)
        if (vFormat.containsKey(MediaFormat.KEY_COLOR_TRANSFER) &&
            vFormat.getInteger(MediaFormat.KEY_COLOR_TRANSFER) in setOf(MediaFormat.COLOR_TRANSFER_ST2084, MediaFormat.COLOR_TRANSFER_HLG)) {
            // Sans moteur de tone-mapping, une conversion HDR→SDR ferait perdre
            // les couleurs. Refuser plutôt que livrer un MP4 délavé.
            throw ExportFailure("UNSUPPORTED_CODEC", "Conversion HDR vers H.264 SDR indisponible")
        }
        val outFile = File.createTempFile("zuno_xcode_", ".mp4", context.cacheDir)
        var complete = false

        var vExtractor: MediaExtractor? = null
        var aExtractor: MediaExtractor? = null
        var vDecoder: MediaCodec? = null
        var vEncoder: MediaCodec? = null
        var aDecoder: MediaCodec? = null
        var inputSurface: Surface? = null
        var muxer: MediaMuxer? = null

        try {
            // --- Encodeur vidéo H.264 avec Surface d'entrée ---------------
            val outVideoFormat = MediaFormat.createVideoFormat(
                MediaFormat.MIMETYPE_VIDEO_AVC, width, height,
            ).apply {
                setInteger(
                    MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface,
                )
                setFloat(MediaFormat.KEY_FRAME_RATE, frameRate.toFloat())
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
                if (Build.VERSION.SDK_INT >= 29) setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
                for (key in listOf(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.KEY_COLOR_RANGE, MediaFormat.KEY_COLOR_TRANSFER)) {
                    if (vFormat.containsKey(key)) setInteger(key, vFormat.getInteger(key))
                }
            }
            val sourceBitrate = if (vFormat.containsKey(MediaFormat.KEY_BIT_RATE)) vFormat.getInteger(MediaFormat.KEY_BIT_RATE) else 0
            vEncoder = configuredEncoder(outVideoFormat,
                GalleryExportPolicy.videoBitrate(width, height, frameRate, sourceBitrate))
            inputSurface = vEncoder.createInputSurface()
            vEncoder.start()

            // --- Décodeur vidéo → rend sur la Surface de l'encodeur -------
            // (peut lever si l'appareil n'a pas de décodeur pour ce codec).
            vExtractor = MediaExtractor().apply {
                setDataSource(srcFile.absolutePath)
                selectTrack(source.videoTrack)
            }
            val decodeFormat = vExtractor.getTrackFormat(source.videoTrack).apply {
                // L'orientation est portée par le MP4, pas appliquée deux fois.
                setInteger(MediaFormat.KEY_ROTATION, 0)
                // Android Q permet d'interdire les images supprimées quand
                // l'encodeur est plus lent ; la constante publique arrive en S.
                if (Build.VERSION.SDK_INT >= 29) setInteger("allow-frame-drop", 0)
            }
            val videoDecoderName = MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(decodeFormat)
                ?: throw ExportFailure("UNSUPPORTED_CODEC", "Décodeur vidéo indisponible")
            vDecoder = MediaCodec.createByCodecName(videoDecoderName)
            vDecoder.configure(decodeFormat, inputSurface, null, 0)
            vDecoder.start()

            // L'encodeur AAC sera créé à réception du format PCM réel du
            // décodeur (fréquence/canaux parfois différents du format compressé).
            if (source.hasAudio) {
                aExtractor = MediaExtractor().apply {
                    setDataSource(srcFile.absolutePath)
                    selectTrack(source.audioTrack)
                }
                val audioDecodeFormat = aExtractor.getTrackFormat(source.audioTrack).apply {
                    setInteger(MediaFormat.KEY_PCM_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                }
                val audioDecoderName = MediaCodecList(MediaCodecList.REGULAR_CODECS).findDecoderForFormat(audioDecodeFormat)
                    ?: throw ExportFailure("UNSUPPORTED_CODEC", "Décodeur audio indisponible")
                aDecoder = MediaCodec.createByCodecName(audioDecoderName)
                aDecoder.configure(audioDecodeFormat, null, null, 0)
                aDecoder.start()
            }

            muxer = MediaMuxer(outFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            setOrientation(muxer, source.videoFormat)

            val ok = runTranscodeLoop(
                vExtractor!!, vDecoder!!, vEncoder!!,
                aExtractor, aDecoder,
                muxer,
            )
            if (!ok) {
                try { outFile.delete() } catch (_: Exception) {}
                return null
            }
            complete = true
            return outFile
        } catch (e: ExportFailure) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "transcode échoué (${e.javaClass.simpleName}: ${e.message})")
            try { outFile.delete() } catch (_: Exception) {}
            return null
        } finally {
            try { vDecoder?.stop() } catch (_: Exception) {}
            try { vDecoder?.release() } catch (_: Exception) {}
            try { vEncoder?.stop() } catch (_: Exception) {}
            try { vEncoder?.release() } catch (_: Exception) {}
            try { aDecoder?.stop() } catch (_: Exception) {}
            try { aDecoder?.release() } catch (_: Exception) {}
            try { inputSurface?.release() } catch (_: Exception) {}
            try { vExtractor?.release() } catch (_: Exception) {}
            try { aExtractor?.release() } catch (_: Exception) {}
            try { muxer?.release() } catch (_: Exception) {}
            if (!complete) outFile.delete()
        }
    }

    /** Choisit un encodeur qui accepte réellement la taille/cadence et borne son débit. */
    private fun configuredEncoder(format: MediaFormat, targetBitrate: Int): MediaCodec {
        val mime = format.getString(MediaFormat.KEY_MIME)!!
        for (info in MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos) {
            guard.check()
            if (!info.isEncoder || !info.supportedTypes.any { it.equals(mime, ignoreCase = true) }) continue
            var codec: MediaCodec? = null
            try {
                val capabilities = info.getCapabilitiesForType(mime)
                val range = if (mime.startsWith("video/")) capabilities.videoCapabilities.bitrateRange
                            else capabilities.audioCapabilities.bitrateRange
                format.setInteger(MediaFormat.KEY_BIT_RATE, targetBitrate.coerceIn(range.lower, range.upper))
                val mode = listOf(MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR,
                    MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR).firstOrNull {
                    capabilities.encoderCapabilities.isBitrateModeSupported(it)
                } ?: continue
                // Réécrire le mode pour chaque candidat : un VBR essayé sur
                // le précédent ne doit pas empêcher un encodeur CBR compatible.
                format.setInteger(MediaFormat.KEY_BITRATE_MODE, mode)
                if (!capabilities.isFormatSupported(format)) continue
                codec = MediaCodec.createByCodecName(info.name)
                codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                return codec
            } catch (_: Exception) {
                try { codec?.release() } catch (_: Exception) {}
            }
        }
        throw ExportFailure("UNSUPPORTED_CODEC", "Aucun encodeur compatible avec la qualité source")
    }

    private fun sourceFrameRate(file: File, source: SourceTracks): Double {
        if (source.videoFormat.containsKey(MediaFormat.KEY_FRAME_RATE)) {
            val rate = runCatching { source.videoFormat.getFloat(MediaFormat.KEY_FRAME_RATE).toDouble() }
                .getOrElse { runCatching { source.videoFormat.getInteger(MediaFormat.KEY_FRAME_RATE).toDouble() }.getOrDefault(0.0) }
            if (rate.isFinite() && rate > 0) return rate
        }
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(file.absolutePath)
            extractor.selectTrack(source.videoTrack)
            val timestamps = ArrayList<Long>()
            while (timestamps.size < 120 && extractor.sampleTime >= 0) {
                guard.check()
                timestamps.add(extractor.sampleTime)
                if (!extractor.advance()) break
            }
            val differences = timestamps.sorted().zipWithNext { a, b -> b - a }.filter { it > 0 }.sorted()
            if (differences.isNotEmpty()) return 1_000_000.0 / differences[differences.size / 2]
        } finally { extractor.release() }
        // Une source d'une seule image n'a pas de cadence mesurable. Les PTS
        // restent copiés tels quels : aucune image supplémentaire n'est créée.
        return 30.0
    }

    /**
     * Boucle de transcodage coordonnée (vidéo Surface + audio buffers).
     * Démarre le muxer seulement quand les DEUX encodeurs ont publié leur
     * format ; les échantillons produits avant sont mis en attente.
     * Retourne true seulement si toutes les pistes attendues sont non vides
     * et si le conteneur a été finalisé après leur fin de flux.
     */
    private fun runTranscodeLoop(
        vExtractor: MediaExtractor,
        vDecoder: MediaCodec,
        vEncoder: MediaCodec,
        aExtractor: MediaExtractor?,
        aDecoder: MediaCodec?,
        muxer: MediaMuxer,
    ): Boolean {
        val doAudio = aExtractor != null && aDecoder != null
        var aEncoder: MediaCodec? = null
        var lastProgressMs = SystemClock.elapsedRealtime()
        var audioSampleRate = 0
        var audioChannels = 0

        var videoExtractorDone = false
        var videoDecoderDone = false
        var videoEncoderDone = false
        var audioExtractorDone = false
        var audioDecoderDone = false
        var audioEncoderDone = !doAudio

        var videoFormatReady = false
        var audioFormatReady = !doAudio
        var muxing = false
        var videoMuxTrack = -1
        var audioMuxTrack = -1

        val pendingVideo = ArrayList<PendingSample>()
        val pendingAudio = ArrayList<PendingSample>()
        var pendingBytes = 0L
        var videoSamples = 0
        var audioSamples = 0

        // Index d'un buffer de sortie du décodeur audio gardé en attente
        // tant que l'encodeur audio n'a pas de slot d'entrée libre.
        var pendingAudioDecoderOut = -1
        var pendingAudioConsumed = 0
        val audioDecInfo = MediaCodec.BufferInfo()

        val vInfo = MediaCodec.BufferInfo()
        val vEncInfo = MediaCodec.BufferInfo()
        val aEncInfo = MediaCodec.BufferInfo()

        fun maybeStartMuxer() {
            if (!muxing && videoFormatReady && audioFormatReady) {
                muxer.start()
                muxing = true
                // Vide les échantillons mis en attente avant le démarrage.
                for (p in pendingVideo) {
                    guard.check()
                    muxer.writeSampleData(videoMuxTrack, ByteBuffer.wrap(p.data), p.info)
                }
                for (p in pendingAudio) {
                    guard.check()
                    muxer.writeSampleData(audioMuxTrack, ByteBuffer.wrap(p.data), p.info)
                }
                pendingVideo.clear()
                pendingAudio.clear()
                pendingBytes = 0L
            }
        }

        fun writeOrBuffer(track: Int, list: ArrayList<PendingSample>, buf: ByteBuffer, info: MediaCodec.BufferInfo) {
            if (muxing) {
                muxer.writeSampleData(track, buf, info)
            } else {
                pendingBytes += info.size
                if (pendingBytes > GalleryExportPolicy.MAX_PENDING_BYTES) {
                    throw ExportFailure("CONVERSION_FAILED", "Une piste ne démarre pas ; export interrompu")
                }
                val copy = ByteArray(info.size)
                buf.position(info.offset)
                buf.get(copy, 0, info.size)
                val ic = MediaCodec.BufferInfo()
                ic.set(0, info.size, info.presentationTimeUs, info.flags)
                list.add(PendingSample(copy, ic))
            }
        }

        fun prepareAudioEncoder() {
            val pcmFormat = aDecoder!!.outputFormat
            val sampleRate = pcmFormat.getInteger(MediaFormat.KEY_SAMPLE_RATE)
            val channels = pcmFormat.getInteger(MediaFormat.KEY_CHANNEL_COUNT)
            val encoding = if (pcmFormat.containsKey(MediaFormat.KEY_PCM_ENCODING))
                pcmFormat.getInteger(MediaFormat.KEY_PCM_ENCODING) else AudioFormat.ENCODING_PCM_16BIT
            if (encoding != AudioFormat.ENCODING_PCM_16BIT || sampleRate <= 0 || channels <= 0) {
                throw ExportFailure("UNSUPPORTED_CODEC", "Format PCM non pris en charge")
            }
            if (aEncoder != null) {
                if (sampleRate != audioSampleRate || channels != audioChannels) {
                    throw ExportFailure("UNSUPPORTED_CODEC", "Le format audio change pendant l'enregistrement")
                }
                return
            }
            audioSampleRate = sampleRate
            audioChannels = channels
            val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, sampleRate, channels).apply {
                setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
                setInteger(MediaFormat.KEY_PCM_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 64 * 1024)
            }
            aEncoder = configuredEncoder(format, GalleryExportPolicy.audioBitrate(channels))
            aEncoder!!.start()
        }

        try {
            while (!videoEncoderDone || !audioEncoderDone) {
                guard.check()
                if (GalleryExportPolicy.stalled(SystemClock.elapsedRealtime(), lastProgressMs)) {
                    Log.w(TAG, "transcode: aucune progression depuis une minute")
                    return false
                }

                // ---- 1. Alimente le décodeur vidéo -------------------------
                if (!videoExtractorDone) {
                    val inIdx = vDecoder.dequeueInputBuffer(CODEC_TIMEOUT_US)
                    if (inIdx >= 0) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        val buf = vDecoder.getInputBuffer(inIdx)!!
                        val size = vExtractor.readSampleData(buf, 0)
                        if (size < 0) {
                            vDecoder.queueInputBuffer(inIdx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            videoExtractorDone = true
                        } else {
                            vDecoder.queueInputBuffer(inIdx, 0, size, vExtractor.sampleTime, 0)
                            vExtractor.advance()
                        }
                    }
                }

                // ---- 2. Draine le décodeur vidéo → Surface de l'encodeur ----
                if (!videoDecoderDone) {
                    val outIdx = vDecoder.dequeueOutputBuffer(vInfo, CODEC_TIMEOUT_US)
                    if (outIdx >= 0) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        val eos = (vInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0
                        // render=true → la frame décodée part sur la Surface de
                        // l'encodeur, qui la ré-encode en H.264.
                        vDecoder.releaseOutputBuffer(outIdx, vInfo.size > 0)
                        if (eos) {
                            videoDecoderDone = true
                            vEncoder.signalEndOfInputStream()
                        }
                    }
                }

                // ---- 3. Draine l'encodeur vidéo → muxer --------------------
                if (!videoEncoderDone) {
                    val outIdx = vEncoder.dequeueOutputBuffer(vEncInfo, CODEC_TIMEOUT_US)
                    if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        videoMuxTrack = muxer.addTrack(vEncoder.outputFormat)
                        videoFormatReady = true
                        maybeStartMuxer()
                    } else if (outIdx >= 0) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        val encBuf = vEncoder.getOutputBuffer(outIdx)!!
                        if ((vEncInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                            vEncInfo.size = 0
                        }
                        if (vEncInfo.size > 0 && videoMuxTrack >= 0) {
                            writeOrBuffer(videoMuxTrack, pendingVideo, encBuf, vEncInfo)
                            videoSamples++
                        }
                        val eos = (vEncInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0
                        vEncoder.releaseOutputBuffer(outIdx, false)
                        if (eos) videoEncoderDone = true
                    }
                }

                // ---- 4. Audio : extracteur → décodeur ----------------------
                if (doAudio && !audioExtractorDone) {
                    val inIdx = aDecoder!!.dequeueInputBuffer(CODEC_TIMEOUT_US)
                    if (inIdx >= 0) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        val buf = aDecoder.getInputBuffer(inIdx)!!
                        val size = aExtractor!!.readSampleData(buf, 0)
                        if (size < 0) {
                            aDecoder.queueInputBuffer(inIdx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                            audioExtractorDone = true
                        } else {
                            aDecoder.queueInputBuffer(inIdx, 0, size, aExtractor.sampleTime, 0)
                            aExtractor.advance()
                        }
                    }
                }

                // ---- 5. Audio : décodeur (PCM) → encodeur AAC --------------
                if (doAudio && !audioDecoderDone) {
                    if (pendingAudioDecoderOut < 0) {
                        val o = aDecoder!!.dequeueOutputBuffer(audioDecInfo, CODEC_TIMEOUT_US)
                        if (o >= 0) {
                            lastProgressMs = SystemClock.elapsedRealtime()
                            pendingAudioDecoderOut = o
                            pendingAudioConsumed = 0
                            if (aEncoder == null) prepareAudioEncoder()
                        } else if (o == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                            lastProgressMs = SystemClock.elapsedRealtime()
                            prepareAudioEncoder()
                        }
                    }
                    if (pendingAudioDecoderOut >= 0) {
                        val encoder = aEncoder!!
                        val inIdx = encoder.dequeueInputBuffer(CODEC_TIMEOUT_US)
                        if (inIdx >= 0) {
                            lastProgressMs = SystemClock.elapsedRealtime()
                            val eos = (audioDecInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0
                            val encIn = encoder.getInputBuffer(inIdx)!!
                            encIn.clear()
                            val count = GalleryExportPolicy.pcmChunkBytes(
                                audioDecInfo.size - pendingAudioConsumed, encIn.remaining(), audioChannels)
                            if (count > 0) {
                                val pcm = aDecoder!!.getOutputBuffer(pendingAudioDecoderOut)!!
                                pcm.position(audioDecInfo.offset + pendingAudioConsumed)
                                pcm.limit(audioDecInfo.offset + pendingAudioConsumed + count)
                                encIn.put(pcm)
                            }
                            val lastChunk = pendingAudioConsumed + count == audioDecInfo.size
                            encoder.queueInputBuffer(
                                inIdx, 0, count,
                                GalleryExportPolicy.pcmTimestampUs(audioDecInfo.presentationTimeUs, pendingAudioConsumed,
                                    audioSampleRate, audioChannels),
                                if (eos && lastChunk) MediaCodec.BUFFER_FLAG_END_OF_STREAM else 0,
                            )
                            pendingAudioConsumed += count
                            if (lastChunk) {
                                aDecoder!!.releaseOutputBuffer(pendingAudioDecoderOut, false)
                                pendingAudioDecoderOut = -1
                                if (eos) audioDecoderDone = true
                            }
                        }
                    }
                }

                // ---- 6. Audio : encodeur AAC → muxer -----------------------
                if (doAudio && !audioEncoderDone && aEncoder != null) {
                    val encoder = aEncoder!!
                    val outIdx = encoder.dequeueOutputBuffer(aEncInfo, CODEC_TIMEOUT_US)
                    if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        audioMuxTrack = muxer.addTrack(encoder.outputFormat)
                        audioFormatReady = true
                        maybeStartMuxer()
                    } else if (outIdx >= 0) {
                        lastProgressMs = SystemClock.elapsedRealtime()
                        val encBuf = encoder.getOutputBuffer(outIdx)!!
                        if ((aEncInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                            aEncInfo.size = 0
                        }
                        if (aEncInfo.size > 0 && audioMuxTrack >= 0) {
                            writeOrBuffer(audioMuxTrack, pendingAudio, encBuf, aEncInfo)
                            audioSamples++
                        }
                        val eos = (aEncInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0
                        encoder.releaseOutputBuffer(outIdx, false)
                        if (eos) audioEncoderDone = true
                    }
                }
            }

            // Sécurité : si le muxer n'a jamais démarré (formats jamais reçus),
            // l'export n'a rien produit d'exploitable.
            if (!muxing) {
                Log.w(TAG, "transcode: muxer jamais démarré")
                return false
            }
            try {
                muxer.stop()
            } catch (e: Exception) {
                Log.w(TAG, "transcode: muxer.stop() a levé: ${e.message}")
                return false
            }
            return videoSamples > 0 && (!doAudio || audioSamples > 0)
        } finally {
            try { aEncoder?.stop() } catch (_: Exception) {}
            try { aEncoder?.release() } catch (_: Exception) {}
        }
    }

    /** Traduit les flags d'échantillon de MediaExtractor en flags MediaCodec
     *  attendus par MediaMuxer.writeSampleData (seul le keyframe nous importe). */
    private fun sampleFlagsToBufferFlags(sampleFlags: Int): Int {
        var flags = 0
        if (sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0) {
            flags = flags or MediaCodec.BUFFER_FLAG_KEY_FRAME
        }
        return flags
    }
}
