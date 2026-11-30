#!/usr/bin/env bash
# Independent framework decoder and compositor control for the local red/blue HLS fixture.
# Normal use: ANDROID_SERIAL=emulator-5554 bash standalone-control.sh
set -euo pipefail
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$sdk" ]]; then echo 'Android SDK required' >&2; exit 2; fi
platform="${CONTROL_ANDROID_JAR:-$(find "$sdk/platforms" -name android.jar | sort -V | tail -1)}"
build="${CONTROL_BUILD_TOOLS:-$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)}"
test -f "$platform"
test -x "$build/d8"
pkg=org.example.zunorendercontrol
work=$(mktemp -d)
cleanup() { rm -rf -- "$work"; }
trap cleanup EXIT
cd "$work"
mkdir -p classes dex

cat > AndroidManifest.xml <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.example.zunorendercontrol" android:versionCode="1" android:versionName="1">
  <uses-sdk android:minSdkVersion="24" android:targetSdkVersion="32"/>
  <uses-permission android:name="android.permission.INTERNET"/>
  <application android:label="Android HLS control" android:usesCleartextTraffic="true" android:theme="@android:style/Theme.Material.NoActionBar">
    <activity android:name=".FrameActivity" android:exported="true"/>
  </application>
</manifest>
XML
cat > FrameActivity.java <<'JAVA'
package org.example.zunorendercontrol;

import android.app.Activity;
import android.media.MediaPlayer;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.VideoView;

public class FrameActivity extends Activity implements MediaPlayer.OnInfoListener,
        MediaPlayer.OnErrorListener, MediaPlayer.OnPreparedListener {
    private VideoView video;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN |
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        FrameLayout container = new FrameLayout(this);
        video = new VideoView(this);
        container.addView(video, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        setContentView(container);
        video.setOnErrorListener(this);
        video.setOnInfoListener(this);
        video.setOnPreparedListener(this);
        video.setVideoURI(Uri.parse("http://127.0.0.1:18223/stream.m3u8"));
        video.start();
    }
    @Override public void onPrepared(MediaPlayer player) {
        Log.i("ZunoRenderControl", "FRAMEWORK_PREPARED");
    }
    @Override public boolean onInfo(MediaPlayer player, int what, int extra) {
        if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START) {
            Log.i("ZunoRenderControl", "FIRST_VIDEO_FRAME");
        }
        return false;
    }
    @Override public boolean onError(MediaPlayer player, int what, int extra) {
        Log.e("ZunoRenderControl", "FRAMEWORK_ERROR " + what + " " + extra);
        return true;
    }
    @Override protected void onDestroy() {
        if (video != null) video.stopPlayback();
        super.onDestroy();
    }
}
JAVA
if [[ -n "${CONTROL_ECJ_JAR:-}" ]]; then
    java -jar "$CONTROL_ECJ_JAR" -source 8 -target 8 -bootclasspath "$platform" -d classes FrameActivity.java
else
    javac -source 8 -target 8 -bootclasspath "$platform" -d classes FrameActivity.java
fi
"$build/d8" --min-api 24 --lib "$platform" --output dex classes/org/example/zunorendercontrol/FrameActivity.class
"$build/aapt" package -f -M AndroidManifest.xml -I "$platform" -F control-unsigned.apk
(cd dex && "$build/aapt" add ../control-unsigned.apk classes.dex)
"$build/zipalign" -f 4 control-unsigned.apk control-aligned.apk
keytool -genkeypair -alias control -keyalg RSA -validity 1 -keystore control.jks -dname 'CN=Disposable Video Control' -storepass disposableControl -keypass disposableControl >/dev/null 2>&1
"$build/apksigner" sign --ks control.jks --ks-pass pass:disposableControl --out control.apk control-aligned.apk
"$build/apksigner" verify control.apk
if [[ "${1:-}" == --build-only ]]; then echo 'Control APK compilation and signing verified.'; exit 0; fi

# Never install this QA fixture on a physical device.
[[ "${ANDROID_SERIAL:-}" == emulator-* ]]
[[ "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" == 1 || "$(adb shell getprop ro.boot.qemu | tr -d '\r')" == 1 ]]
if adb shell pm path "$pkg" | tr -d '\r' | grep -q '^package:'; then
    echo 'Control package already exists; use a fresh test AVD.' >&2
    exit 2
fi
adb reverse tcp:18223 tcp:18223
adb install control.apk
cleanup() { adb shell am force-stop "$pkg" >/dev/null 2>&1 || true; rm -rf -- "$work"; }
adb shell am start -W -n "$pkg/.FrameActivity" >/dev/null
/usr/bin/python3 - <<'PY'
import io, re, subprocess, time
from PIL import Image

package = 'org.example.zunorendercontrol'
def adb(*args):
    return subprocess.check_output(['adb', *args], timeout=7)
def foreground():
    activities = adb('shell','dumpsys','activity','activities').decode(errors='replace')
    for line in activities.splitlines():
        if re.search(r'\b(?:topResumedActivity|mResumedActivity|ResumedActivity)\s*[:=]',line) and package + '/' in line:
            return True
    return False
def color():
    png = adb('exec-out','screencap','-p')
    with Image.open(io.BytesIO(png)) as screen:
        w, h = screen.size
        pixels = list(screen.convert('RGB').crop((w * 3//8, h * 3//8, w * 5//8, h * 5//8)).resize((32,32)).getdata())
    red = sum(r >= 140 and r-g >= 90 and r-b >= 90 for r,g,b in pixels)
    blue = sum(b >= 140 and b-g >= 90 and b-r >= 90 for r,g,b in pixels)
    return 'red' if red > 0.60*len(pixels) else 'blue' if blue > 0.60*len(pixels) else None

started = time.monotonic()
first_displayed = None
transitions = []
marker = False
while time.monotonic()-started < 50:
    if foreground():
        sample = color()
        if sample and foreground() and (not transitions or sample != transitions[-1]):
            if first_displayed is None: first_displayed = round(time.monotonic()-started, 2)
            transitions.append(sample)
    pid = adb('shell','pidof',package).decode().strip()
    if not re.fullmatch(r'\d+',pid): raise SystemExit('Control process exited.')
    logs = adb('logcat','-d','--pid='+pid,'-s','ZunoRenderControl:I').decode(errors='replace')
    if 'FRAMEWORK_ERROR' in logs: raise SystemExit(next(l for l in logs.splitlines() if 'FRAMEWORK_ERROR' in l))
    marker = 'FIRST_VIDEO_FRAME' in logs
    if marker and len(transitions)>=2 and foreground():
        print(f'Control PASS foreground={package}, frameworkFirstVideoFrame=true, '
              f'firstVisibleSampleAfterActivityStartCommandSeconds={first_displayed}, displayedColors={transitions}')
        break
    time.sleep(.3)
else:
    raise SystemExit(f'Control FAIL firstFrameCallback={marker}, foreground={foreground()}, visibleSamples={transitions}')
PY
