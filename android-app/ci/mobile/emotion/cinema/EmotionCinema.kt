package review.emotion

import android.app.Activity
import android.content.Context
import android.graphics.SurfaceTexture
import android.media.MediaPlayer
import android.provider.Settings
import android.util.Log
import android.view.Gravity
import android.view.KeyEvent
import android.view.Surface
import android.view.TextureView
import android.view.ViewGroup
import android.widget.FrameLayout
import java.util.concurrent.atomic.AtomicBoolean

/** Silent, skippable cover over an already running Flutter activity. */
class EmotionCinema(private val host: Activity) {
    companion object {
        private val consumed = AtomicBoolean()
        private const val tag = "EmotionCinema"
    }
    private var cover: FrameLayout? = null
    private var decoder: MediaPlayer? = null
    private var surface: Surface? = null
    private var consumedKey = KeyEvent.KEYCODE_UNKNOWN
    private val expire = Runnable { close() }

    private var prepared = false
    private var started = false

    // Prepare in parallel with Flutter startup and surface creation.
    private fun playIfReady() {
        val player = decoder ?: return
        if (surface == null) return
        if (!prepared || started || cover == null) return
        started = true
        try {
            player.start()
        } catch (_: Exception) { close() }
    }

    fun attach(restored: Boolean) {
        if (!consumed.compareAndSet(false, true) || restored) return
        try {
            val prefs = host.getSharedPreferences("FlutterSharedPreferences", Context.MODE_PRIVATE)
            if (!prefs.getBoolean("flutter.emotion_cinema_motion_v1", true) ||
                Settings.Global.getFloat(host.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f ||
                Settings.Global.getFloat(host.contentResolver, Settings.Global.TRANSITION_ANIMATION_SCALE, 1f) == 0f) {
                Log.i(tag, "reduced")
                return
            }
            val layer = FrameLayout(host)
            cover = layer
            layer.setBackgroundColor(0xff0c1739.toInt())
            layer.setOnClickListener { close() }
            val player = MediaPlayer()
            decoder = player
            player.setVolume(0f, 0f)
            player.setOnErrorListener { _, _, _ -> close(); true }
            player.setOnCompletionListener { close() }
            player.setOnInfoListener { p, what, _ ->
                if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START && p === decoder) {
                    // Start the display budget only once rendering actually began.
                    layer.removeCallbacks(expire)
                    layer.postDelayed(expire, 1880L)
                    Log.i(tag, "started")
                }
                false
            }
            player.setOnPreparedListener {
                if (it === decoder) {
                    prepared = true
                    playIfReady()
                }
            }
            val metrics = host.resources.displayMetrics
            val asset = if (minOf(metrics.widthPixels, metrics.heightPixels) < 900)
                "emotion-cinema-720.mp4" else "Emotion-TV-3D-Cinema-60fps.mp4"
            host.assets.openFd(asset).use {
                player.setDataSource(it.fileDescriptor, it.startOffset, it.length)
            }
            val video = TextureView(host)
            layer.addView(video, FrameLayout.LayoutParams(1, 1, Gravity.CENTER))
            layer.addOnLayoutChangeListener { _, l, t, r, b, _, _, _, _ ->
                val w = minOf(r - l, (b - t) * 16 / 9)
                if (w > 0 && video.layoutParams.width != w)
                    video.layoutParams = FrameLayout.LayoutParams(w, w * 9 / 16, Gravity.CENTER)
            }
            video.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
                override fun onSurfaceTextureAvailable(texture: SurfaceTexture, w: Int, h: Int) {
                    if (cover !== layer) return
                    try {
                        val target = Surface(texture)
                        surface = target
                        player.setSurface(target)
                        player.prepareAsync()
                    } catch (_: Exception) { layer.post(expire) }
                }
                override fun onSurfaceTextureSizeChanged(t: SurfaceTexture, w: Int, h: Int) {}
                override fun onSurfaceTextureUpdated(t: SurfaceTexture) {}
                override fun onSurfaceTextureDestroyed(t: SurfaceTexture): Boolean {
                    if (cover === layer) layer.post(expire)
                    return true
                }
            }
            host.addContentView(layer, ViewGroup.LayoutParams(-1, -1))
            // Preparation watchdog only. No minimum display time or blocking wait.
            layer.postDelayed(expire, 2000L)
        } catch (_: Exception) { close() }
    }

    fun skip(event: KeyEvent): Boolean {
        if (event.action == KeyEvent.ACTION_UP && event.keyCode == consumedKey) {
            consumedKey = KeyEvent.KEYCODE_UNKNOWN
            return true
        }
        if (cover == null || event.action != KeyEvent.ACTION_DOWN ||
            event.keyCode !in intArrayOf(KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_DPAD_CENTER,
                KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_SPACE)) return false
        consumedKey = event.keyCode
        close()
        return true
    }

    fun close() {
        val layer = cover ?: return
        cover = null
        layer.removeCallbacks(expire)
        val p = decoder
        decoder = null
        (layer.parent as? ViewGroup)?.removeView(layer)
        Log.i(tag, "closed")
        runCatching { p?.release() }
        surface?.release()
        surface = null
    }
}
