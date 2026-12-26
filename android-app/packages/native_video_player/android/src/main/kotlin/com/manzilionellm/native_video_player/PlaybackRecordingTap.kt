package com.manzilionellm.native_video_player

import android.content.Context
import android.media.MediaCodec
import android.os.Handler
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.container.Mp4OrientationData
import androidx.media3.muxer.Mp4Muxer
import androidx.media3.muxer.Muxer
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.hls.HlsManifest
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.util.ArrayDeque
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

@UnstableApi
internal class PlaybackRecordingTap(private val context: Context, private val main: Handler, private val ended: (String) -> Unit) {
    @Volatile private var owner: Any? = null
    @Volatile private var session: RecordingSession? = null
    private var video: Format? = null
    private var audio: Format? = null
    private var protectedSource = false

    @Synchronized fun newSource(): Any {
        end("source-changed")
        video = null
        audio = null
        protectedSource = false
        return Any().also { owner = it }
    }

    @Synchronized fun format(source: Any, kind: Int, format: Format, hasSession: Boolean) {
        if (source !== owner) return
        if (hasSession || protectedFormat(format)) { protectedSource = true; end("protected") }
        if (kind == C.TRACK_TYPE_VIDEO) video = format else audio = format
        session?.let {
            if (it.owner === source && !it.accepts(kind, format)) {
                // Une piste MP4 du multiplexeur n'accepte qu'une configuration.
                // Fermer la portion valide avant le premier échantillon différent.
                val changed = kind == C.TRACK_TYPE_AUDIO && !protectedSource &&
                    it.audio.id == format.id && format.sampleMimeType == MimeTypes.AUDIO_AAC &&
                    it.audio.codecs == "mp4a.40.2" && format.codecs == it.audio.codecs &&
                    format.sampleRate == it.audio.sampleRate &&
                    ((it.audio.channelCount == 2 && format.channelCount == 6) ||
                        (it.audio.channelCount == 6 && format.channelCount == 2))
                end(if (changed) "audio-format-changed" else "error")
            }
        }
    }

    fun sample(source: Any, kind: Int, format: Format?, buffer: DecoderInputBuffer, from: Int) {
        if (source !== owner) return
        if (buffer.isEncrypted) {
            synchronized(this) { if (owner === source) { protectedSource = true; end("protected") } }
            return
        }
        val s = session ?: return
        if (s.owner !== source || format == null || !s.accepts(kind, format)) return
        s.offer(kind, buffer, from)
    }

    /** Refuser aussi les segments HLS chiffrés avant l’extraction des échantillons. */
    @Synchronized fun checkManifest(player: ExoPlayer) {
        val manifest = player.currentManifest as? HlsManifest ?: return
        val playlist = manifest.mediaPlaylist
        val encrypted = manifest.multivariantPlaylist.sessionKeyDrmInitData.isNotEmpty() || playlist.protectionSchemes != null ||
            (playlist.segments.asSequence() + playlist.trailingParts.asSequence()).any {
                it.drmInitData != null || it.fullSegmentEncryptionKeyUri != null || it.initializationSegment?.fullSegmentEncryptionKeyUri != null
            }
        if (encrypted) { protectedSource = true; end("protected") }
    }

    @Synchronized fun start(player: ExoPlayer, path: String, result: (String) -> Unit) {
        checkManifest(player)
        val selected = player.currentTracks.groups.flatMap { group ->
            (0 until group.length).filter(group::isTrackSelected).map(group::getTrackFormat)
        }
        if (protectedSource || selected.any(::protectedFormat) || player.currentMediaItem?.localConfiguration?.drmConfiguration != null) {
            result("protected"); return
        }
        val source = owner
        if (session != null || source == null || selected.isEmpty()) { result("failed"); return }
        val v = video
        val a = audio
        if (selected.none { it.sampleMimeType == MimeTypes.VIDEO_H264 } || selected.none { it.sampleMimeType == MimeTypes.AUDIO_AAC } ||
            v == null || a == null || v.sampleMimeType != MimeTypes.VIDEO_H264 || a.sampleMimeType != MimeTypes.AUDIO_AAC ||
            v.initializationData.size != 2 || a.initializationData.size != 1 || v.width <= 0 || v.height <= 0 || a.sampleRate <= 0 || a.channelCount <= 0) {
            result("unsupported"); return
        }
        // Restreindre l’écriture aux répertoires privés de cette installation.
        // La sélection d'une carte SD ou d'un disque USB reste valable. Ne
        // suivre aucun lien symbolique pointant hors du dossier Recordings.
        val target = try {
            val file = File(path)
            val roots = context.getExternalFilesDirs(null).filterNotNull() + context.filesDir
            val allowed = roots.any { root ->
                val dir = File(root.canonicalFile, "Recordings")
                dir == file.parentFile && dir.canonicalFile == dir && dir.isDirectory
            }
            if (!allowed || file.canonicalFile != file || file.extension != "mp4" || file.exists()) {
                result("failed"); return
            }
            file
        } catch (_: Exception) {
            result("failed"); return
        }
        lateinit var s: RecordingSession
        s = RecordingSession(source, target, v, a, main,
            onStarted = { status -> synchronized(this) { if (status != "started" && session === s) session = null }; result(status) },
            onEnded = { reason -> if (session === s) ended(reason) })
        session = s
        main.postDelayed({ if (!s.started.get()) s.finish("no_data") }, 12_000)
    }

    @Synchronized fun discontinuity(source: Any) { if (owner === source) end("source-changed") }

    @Synchronized fun end(reason: String) { session?.takeIf { it.owner === owner }?.finish(reason) }

    @Synchronized fun stop(result: (Long) -> Unit) {
        val s = session ?: run { result(0); return }
        s.stop { n -> synchronized(this) { if (session === s) session = null }; result(n) }
    }

    private fun protectedFormat(f: Format) = f.drmInitData != null || f.cryptoType != C.CRYPTO_TYPE_NONE
}

@UnstableApi
private class RecordingSession(
    val owner: Any, val file: File, val video: Format, val audio: Format, val main: Handler,
    val onStarted: (String) -> Unit, val onEnded: (String) -> Unit,
) {
    val started = AtomicBoolean(false)
    private val worker = Executors.newSingleThreadExecutor { r -> Thread(r, "ZunoRecorder") }
    private val queuedBytes = AtomicInteger()
    private val queuedCount = AtomicInteger()
    private var closing = false
    private var discard = false
    private var completed: Long? = null
    private val waiters = mutableListOf<(Long) -> Unit>()
    // Les fichiers et le multiplexeur ne sont manipulés que sur le fil de travail.
    private var muxer: Mp4Muxer? = null
    private var output: FileOutputStream? = null
    private var created = false
    private lateinit var audioTrack: Muxer.TrackToken
    private lateinit var videoTrack: Muxer.TrackToken
    private var anchor = C.TIME_UNSET
    private var wroteVideo = false
    private var wroteAudio = false
    private val earlyAudio = ArrayDeque<Frame>()
    private var earlyBytes = 0
    private data class Frame(val kind: Int, val pts: Long, val key: Boolean, val bytes: ByteArray)

    fun accepts(kind: Int, f: Format): Boolean {
        val expected = if (kind == C.TRACK_TYPE_VIDEO) video else audio
        if (expected === f) return true
        return expected.sampleMimeType == f.sampleMimeType && expected.width == f.width && expected.height == f.height &&
            expected.sampleRate == f.sampleRate && expected.channelCount == f.channelCount && expected.initializationDataEquals(f)
    }

    @Synchronized fun offer(kind: Int, buffer: DecoderInputBuffer, from: Int) {
        if (closing) return
        val original = buffer.data ?: return
        val size = original.position() - from
        if (size <= 0 || from < 0) return
        if (size > 8 * 1024 * 1024 || queuedBytes.get() + size > 16 * 1024 * 1024 || queuedCount.get() >= 384) { finish("error"); return }
        val copy = ByteArray(size)
        original.duplicate().apply { limit(original.position()); position(from) }.get(copy)
        val frame = Frame(kind, buffer.timeUs, buffer.isKeyFrame, copy)
        queuedCount.incrementAndGet()
        queuedBytes.addAndGet(size)
        worker.execute {
            try { if (!isDiscarded()) write(frame) } catch (_: Exception) { finish("error") }
            finally { queuedCount.decrementAndGet(); queuedBytes.addAndGet(-size) }
        }
    }

    @Synchronized private fun isDiscarded() = discard

    private fun write(frame: Frame) {
        if (anchor == C.TIME_UNSET) {
            if (frame.kind == C.TRACK_TYPE_AUDIO) {
                earlyAudio.addLast(frame)
                earlyBytes += frame.bytes.size
                while (earlyAudio.size > 384 || earlyBytes > 2 * 1024 * 1024) earlyBytes -= earlyAudio.removeFirst().bytes.size
                return
            }
            if (!frame.key) return
            anchor = frame.pts
            check(file.createNewFile())
            created = true
            val outputStream = FileOutputStream(file)
            output = outputStream
            val m = Mp4Muxer.Builder(outputStream)
                .setSampleCopyEnabled(false)
                .setSampleBatchingEnabled(false)
                .build()
            muxer = m
            videoTrack = m.addTrack(video)
            audioTrack = m.addTrack(audio)
            if (video.rotationDegrees in setOf(90, 180, 270)) m.addMetadataEntry(Mp4OrientationData(video.rotationDegrees))
            append(frame)
            while (earlyAudio.isNotEmpty()) append(earlyAudio.removeFirst())
            earlyBytes = 0
        } else append(frame)
        if (wroteVideo && wroteAudio && started.compareAndSet(false, true)) main.post { onStarted("started") }
    }

    private fun append(f: Frame) {
        val pts = f.pts - anchor
        if (pts < 0) return
        val isVideo = f.kind == C.TRACK_TYPE_VIDEO
        val flags = if (!isVideo || f.key) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
        val bytes = f.bytes
        val info = MediaCodec.BufferInfo().apply { set(0, bytes.size, pts, flags) }
        muxer!!.writeSampleData(if (isVideo) videoTrack else audioTrack, ByteBuffer.wrap(bytes), info)
        if (isVideo) wroteVideo = true else wroteAudio = true
    }

    @Synchronized fun finish(reason: String) {
        if (completed != null) return
        if (reason == "protected" || reason == "error" || reason == "no_data") discard = true
        if (closing) return
        closing = true
        worker.execute {
            var ok = started.get() && !isDiscarded()
            try { muxer?.close() } catch (_: Exception) { ok = false }
            finally { try { output?.close() } catch (_: Exception) { ok = false } }
            worker.shutdown()
            synchronized(this) {
                ok = ok && !discard
                val bytes = if (ok) file.length() else 0L
                if (bytes == 0L && created) file.delete()
                completed = bytes
                if (!started.get()) main.post { onStarted(if (reason == "protected" || reason == "no_data") reason else "failed") }
                else if (reason != "stop") main.post { onEnded(reason) }
                val listeners = waiters.toList(); waiters.clear()
                main.post { listeners.forEach { it(bytes) } }
            }
        }
    }

    @Synchronized fun stop(callback: (Long) -> Unit) {
        completed?.let { value -> main.post { callback(value) }; return }
        waiters += callback
        finish("stop")
    }
}
