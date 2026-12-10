"""Install timing probes in the isolated QA build. Never log source addresses."""
from pathlib import Path


def replace_once(code, old, new):
    if code.count(old) != 1:
        raise ValueError(f'Unexpected source around {old.splitlines()[0]}')
    return code.replace(old, new)


def instrument_native(code):
    pairs = [
        ('    private var qaFirstFrameSeen = false',
         '''    private var qaFirstFrameSeen = false
    private val qaZapPhases = mutableSetOf<String>()

    private fun qaZapPhase(phase: String, at: Long = SystemClock.elapsedRealtime(), details: String = "") {
        if (!qaPhases || sessionOpenedAt <= 0L || at < sessionOpenedAt || !qaZapPhases.add(phase)) return
        android.util.Log.i("NovaTubeQA", "view=$qaViewId epoch=$dartEpoch phase=$phase open_ms=${at - sessionOpenedAt} uptime_ms=$at $details")
    }'''),
        ('        qaDecoderReadyAt = 0L\n        qaFirstFrameSeen = false',
         '''        qaDecoderReadyAt = 0L
        qaFirstFrameSeen = false
        qaZapPhases.clear()'''),
        ('        val tick = audioGate.onStopped(PlayerCensus.tracksAlive())',
         '''        val tick = audioGate.onStopped(PlayerCensus.tracksAlive())
        if (qaPhases) qaZapPhase("audio_gate", details = "pending=${!tick.prepare}")'''),
        ('        val tick = audioGate.onTracksAlive(alive)\n        if (!tick.prepare) return',
         '''        val tick = audioGate.onTracksAlive(alive)
        if (!tick.prepare) return
        if (qaPhases) qaZapPhase("audio_drained", details = "timeout=false")'''),
        ('                val late = audioGate.onTimeout(PlayerCensus.tracksAlive())\n                if (!late.prepare) return@postDelayed',
         '''                val late = audioGate.onTimeout(PlayerCensus.tracksAlive())
                if (!late.prepare) return@postDelayed
                if (qaPhases) qaZapPhase("audio_drained", details = "timeout=true")'''),
        ('        player.prepare()\n        player.playWhenReady = preparePlayRequested',
         '''        if (qaPhases) qaZapPhase("prepare")
        player.prepare()
        player.playWhenReady = preparePlayRequested'''),
        ('    override fun onPlaybackStateChanged(eventTime: AnalyticsListener.EventTime, state: Int) {',
         '''    override fun onLoadStarted(
        eventTime: AnalyticsListener.EventTime,
        loadEventInfo: androidx.media3.exoplayer.source.LoadEventInfo,
        mediaLoadData: androidx.media3.exoplayer.source.MediaLoadData,
    ) {
        if (!qaPhases || !fresh(eventTime)) return
        // The two controlled HLS feeds have different HTTP directories. Match the exact
        // selected origin and directory even before Media3 has a nonempty timeline.
        val expected = android.net.Uri.parse(currentUrl ?: return)
        val requested = loadEventInfo.dataSpec.uri
        if (expected.scheme != requested.scheme || expected.authority != requested.authority) return
        val path = requested.path ?: return
        val targetPath = expected.path ?: return
        if (path == targetPath && path.endsWith(".m3u8")) {
            qaZapPhase("first_manifest", loadEventInfo.elapsedRealtimeMs)
        } else if (path.endsWith(".ts") && path.substringBeforeLast('/') == targetPath.substringBeforeLast('/')) {
            qaZapPhase("first_segment", loadEventInfo.elapsedRealtimeMs)
        }
    }

    override fun onPlaybackStateChanged(eventTime: AnalyticsListener.EventTime, state: Int) {'''),
        ('            Player.STATE_READY -> {\n                // On annule',
         '''            Player.STATE_READY -> {
                if (qaPhases && freshRendererEvent(eventTime, eventTime.realtimeMs)) {
                    qaZapPhase("ready", eventTime.realtimeMs)
                }
                // On annule'''),
    ]
    for old, new in pairs:
        code = replace_once(code, old, new)
    return code


def instrument_dart(code):
    return replace_once(code, '      _controller.setUrl(_playingUrl);\n      _catchup = false;',
                        '''      if (_measure && _startAction == 'zap_key' && _startClock != null) {
        debugPrint('[NovaTubeQA] action=zap_key phase=before_set_url elapsed_ms=${_startClock!.elapsedMilliseconds}');
      }
      _controller.setUrl(_playingUrl);
      _catchup = false;''')


def main():
    native = Path('packages/native_video_player/android/src/main/kotlin/com/manzilionellm/native_video_player/NativeVideoView.kt')
    dart = Path('lib/features/tv/presentation/tv_player_screen.dart')
    result_native = instrument_native(native.read_text())
    result_dart = instrument_dart(dart.read_text())
    native.write_text(result_native)
    dart.write_text(result_dart)


if __name__ == '__main__':
    main()
