"""Apply numeric-only instrumentation to an already assembled LAB tree. The official sources remain unchanged."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
native = root/'packages/novatube_video/android/src/main/kotlin/com/manzilionellm/novatube_video/NativeVideoView.kt'
bridge = root/'packages/novatube_video/lib/novatube_video.dart'
screen = root/'lib/features/player/presentation/video_player_screen.dart'

def once(path, before, after):
    value=path.read_text()
    if value.count(before)!=1:
        raise ValueError(f'{path.name}: anchor count {value.count(before)}: {before[:65]}')
    path.write_text(value.replace(before,after))

once(native, '    private fun emit(method: String, args: Any?) {', '''    private fun qaPlane(e: Int, a: Long = -1, b: Long = -1) {
        val holder = surfaceView.holder
        val box = holder.surfaceFrame
        android.util.Log.i("SevenMotionPlane",
            "7MPLANE e=$e ep=${dartEpoch ?: -1} a=$a b=$b w=${box.width()} h=${box.height()} valid=${if (holder.surface?.isValid == true) 1 else 0} attached=${if (surfaceView.isAttachedToWindow) 1 else 0} visible=${if (surfaceView.isShown) 1 else 0} session=$sessionOpenedAt")
    }

    private fun emit(method: String, args: Any?) {
        if (method == "ack") qaPlane(3, (args as? Number)?.toLong() ?: -1)
        if (method == "firstFrame") qaPlane(5)''')
once(native,'                dartEpoch = epoch\n','                dartEpoch = epoch\n                qaPlane(1)\n')
once(native,'    private fun prepareCurrent(startPositionMs: Long?) {','    private fun prepareCurrent(startPositionMs: Long?) {\n        qaPlane(2)')
once(native,'        if (!fresh(eventTime)) return\n        reconnect.onRecovered()','        qaPlane(4, if (fresh(eventTime)) 1L else 0L, eventTime.realtimeMs)\n        if (!fresh(eventTime)) return\n        reconnect.onRecovered()')
once(native,'    private fun onOutputSurfaceChanged() {','    private fun onOutputSurfaceChanged() {\n        qaPlane(6)')
once(native,'        override fun surfaceDestroyed(holder: SurfaceHolder) {','        override fun surfaceDestroyed(holder: SurfaceHolder) {\n            qaPlane(7)')
once(native,'    override fun onVideoSizeChanged(eventTime: AnalyticsListener.EventTime, videoSize: VideoSize) {','    override fun onVideoSizeChanged(eventTime: AnalyticsListener.EventTime, videoSize: VideoSize) {\n        qaPlane(if (fresh(eventTime)) 8 else 9, videoSize.width.toLong(), videoSize.height.toLong())')
once(native,'        when (call.method) {','''        when (call.method) {
            "qaNumericPlane" -> {
                val data = call.arguments as? List<*>
                val e = (data?.getOrNull(0) as? Number)?.toInt()
                if (e != null && e in 10..29) {
                    qaPlane(e, (data.getOrNull(1) as? Number)?.toLong() ?: -1,
                        (data.getOrNull(2) as? Number)?.toLong() ?: -1)
                }
                result.success(null)
            }'''.replace('data.getOrNull','data?.getOrNull'))
once(bridge,'  Future<void> attach(int id) async {','''  void qaNumericPlane(int event, int a, int b) {
    debugPrintSynchronously('7MPLANE e=$event ep=$_epoch a=$a b=$b');
    final channel = _channel;
    if (channel != null) {
      unawaited(channel.invokeMethod<void>('qaNumericPlane', [event,a,b]).catchError((Object _) {}));
    }
  }

  Future<void> attach(int id) async {''')
once(bridge,"    if (call.method == 'ack') {\n      if (value == _epoch)", """    if (call.method == 'ack') {
      qaNumericPlane(10, value is int ? value : -1, value == _epoch ? 1 : 0);
      if (value == _epoch)""")
once(bridge,"    if (_ack != _epoch) return;\n    switch (call.method)", """    if (call.method == 'firstFrame') qaNumericPlane(11, _ack, _ack == _epoch ? 1 : 0);
    if (_ack != _epoch) return;
    switch (call.method)""")
once(bridge,'          firstFrame = true;\n          _renderedFrames.add(null);','          firstFrame = true;\n          qaNumericPlane(12, _ack, _renderedFrames.hasListener ? 1 : 0);\n          _renderedFrames.add(null);')
once(screen,'  String? _playedChannelId;','''  String? _playedChannelId;
  final Map<int,String> _qaLastPlane = {};
  void _qaView(int event, int a, int b) {
    final key = '$_openGeneration/$a/$b';
    if (_qaLastPlane[event] == key) return;
    _qaLastPlane[event] = key;
    final native = _phoneVideo;
    if (native != null) {
      native.qaNumericPlane(event,a,b);
    } else {
      debugPrintSynchronously('7MPLANE e=$event ep=-1 a=$a b=$b');
    }
  }
''')
once(screen,'''      _subs.add(native.renderedFrames.listen((_) {
        _markPlaybackStarted(evidenceSource);''','''      _subs.add(native.renderedFrames.listen((_) {
        _qaView(13, _openGeneration, identical(_player,evidenceSource) ? 1 : 0);
        _markPlaybackStarted(evidenceSource);''')
once(screen,'''  void _markPlaybackStarted(Player source) {
    if (!_ownsPlayback''','''  void _markPlaybackStarted(Player source) {
    _qaView(14, _openGeneration, (_ownsPlayback ? 1 : 0) | (_playbackEvidence.accepts(source) ? 2 : 0) |
        (_phoneVideo?.firstFrame == true ? 4 : 0) | (_audioOnly ? 8 : 0) | (_phoneVideo?.audioWithoutVideo == true ? 16 : 0));
    if (!_ownsPlayback''')
once(screen,'      setState(() => _playedChannelId = _currentChannel.id);','      setState(() => _playedChannelId = _currentChannel.id);\n      _qaView(15,_openGeneration,1);')
once(screen,'''  Widget _buildPlayerSurface() {''','''  Widget _buildPlayerSurface() {
    final played = _playedChannelId == _currentChannel.id;
    final mask = ((!_hasError && !_audioOnly && !played) ? 1 : 0) | (_overlayVisible ? 2 : 0) |
        (_isBuffering ? 4 : 0) | (_hasError ? 8 : 0) | (_audioOnly ? 16 : 0) | (played ? 32 : 0) |
        (_phoneVideo == null ? 0 : 64) | (_ownsPlayback ? 128 : 0) | (_playbackTerminated ? 256 : 0);
    _qaView(16,_openGeneration,mask);''')
