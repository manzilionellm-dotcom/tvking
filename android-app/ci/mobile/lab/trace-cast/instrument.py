"""Apply log-only probes to the assembled disposable 0.4.17 phone source."""
from pathlib import Path

def replace(source, anchor, addition):
    if source.count(anchor) != 1:
        raise ValueError(f"instrumentation anchor missing or ambiguous: {anchor}")
    return source.replace(anchor, addition, 1)

screen = Path("lib/features/player/presentation/video_player_screen.dart")
s = screen.read_text()
s = replace(s, "import 'package:flutter/foundation.dart';", "import 'package:flutter/foundation.dart';\nimport 'package:flutter/gestures.dart' as trace_gestures;")
s = replace(s, "  bool get _screenActive =>", """  void _tracePointer(trace_gestures.PointerEvent event) {
    if (event is trace_gestures.PointerDownEvent) {
      print('SMQ pointer overlay=$_overlayVisible idle=$_castEndedIdle owns=$_ownsPlayback');
    }
  }

  bool get _screenActive =>""")
s = replace(s, "    // Mode Bouclier : VPN qui tombe", "    trace_gestures.GestureBinding.instance.pointerRouter.addGlobalRoute(_tracePointer);\n    // Mode Bouclier : VPN qui tombe")
s = replace(s, "    final bool wasOwner = StreamSlot.instance.owns(this);", "    trace_gestures.GestureBinding.instance.pointerRouter.removeGlobalRoute(_tracePointer);\n    final bool wasOwner = StreamSlot.instance.owns(this);")
s = replace(s, "  void _toggleOverlay() {", "  void _toggleOverlay() {\n    print('SMQ overlay before=$_overlayVisible');")
s = replace(s, "  void _togglePlayPause() {", """  void _togglePlayPause() {
    print('SMQ callback idle=$_castEndedIdle owns=$_ownsPlayback revoked=$_slotRevoked terminated=$_playbackTerminated playing=${_player.state.playing} native=${_phoneVideo != null}');""")
s = replace(s, "    _wasCasting = engaged;", """    print('SMQ cast engaged=$engaged state=${st.index} owns=$_ownsPlayback');
    _wasCasting = engaged;""")
s = replace(s, "      _castEndedIdle = true;", "      _castEndedIdle = true;\n      print('SMQ idle owns=$_ownsPlayback');")
s = replace(s, "  Future<void> _openMedia(String realUrl) {", """  Future<void> _openMedia(String realUrl) {
    print('SMQ opening active=$_screenActive owns=$_ownsPlayback generation=$_openGeneration');""")
s = replace(s, "    _openChain = _openChain.then((_) async {", """    _openChain = _openChain.then((_) async {
      print('SMQ queued generation=$gen cancelled=${_openCancelled(gen)} owns=$_ownsPlayback');""")
s = replace(s, "      String realUrl, int gen, Object downloadHold) async {", """      String realUrl, int gen, Object downloadHold) async {
    print('SMQ inner generation=$gen owns=$_ownsPlayback');""")
s = replace(s, "    if (!ready) return;", """    print('SMQ transition ready=$ready generation=$gen');
    if (!ready) return;""")
a=s.index('class _PlayPauseButton extends StatelessWidget')
b=s.index('class _SeekIconButton',a)
control=s[a:b]
control=replace(control,"    return Material(", """    return Listener(
      onPointerDown: (_) => print('SMQ button_down'),
      child: Material(""")
control=replace(control,"        onTap: onTap,", """        onTap: () {
          print('SMQ button_tap');
          onTap();
        },""")
control=replace(control,"    );\n  }", "    ));\n  }")
screen.write_text(s[:a]+control+s[b:])

bridge=Path('packages/novatube_video/lib/novatube_video.dart')
s=bridge.read_text()
for a,b in [
  ('  Future<void> attach(int id) async {', "    print('SMQ attach closed=$_closed epoch=$_epoch');"),
  ('  Future<void> open(Playable playable, {bool play = true}) async {',"    print('SMQ bridge_open closed=$_closed play=$play epoch=$_epoch');"),
  ("    if (call.method == 'ack') {","      print('SMQ dart_ack matched=${value == _epoch} epoch=$_epoch');"),
  ("      case 'firstFrame':","        print('SMQ dart_frame epoch=$_epoch');")
]:
    s=replace(s,a,a+'\n'+b)
s=replace(s,'    if (media == null || channel == null || _closed) return;',"""    print('SMQ flush media=${media != null} attached=${channel != null} closed=$_closed epoch=$_epoch');
    if (media == null || channel == null || _closed) return;""")
s=replace(s,"    await channel.invokeMethod<void>('setUrl', <String, Object?>{","    print('SMQ set_url epoch=$epoch');\n    await channel.invokeMethod<void>('setUrl', <String, Object?>{")
bridge.write_text(s)

native=Path('packages/novatube_video/android/src/main/kotlin/com/manzilionellm/novatube_video/NativeVideoView.kt')
s=native.read_text()
for anchor,line in [
 ('            "setUrl" -> {','                android.util.Log.i("SMQ", "SMQ native_set suspended=$castSuspended foreground=${AppForeground.allowsReopen()} released=$released")'),
 ('    private fun prepareCurrent(startPositionMs: Long?) {','        android.util.Log.i("SMQ", "SMQ native_prepare released=$released disposing=$disposeStarted")'),
 ('    private fun queueOrPrepare(startPositionMs: Long?) {','        android.util.Log.i("SMQ", "SMQ native_queue")'),
 ('        dartEpoch?.let { emit("ack", it) }','        android.util.Log.i("SMQ", "SMQ native_ack epoch=${dartEpoch ?: -1}")'),
 ('        renderTimeMs: Long,\n    ) {','        android.util.Log.i("SMQ", "SMQ native_frame fresh=${fresh(eventTime)}")')]:
    s=replace(s,anchor,anchor+'\n'+line)
native.write_text(s)
