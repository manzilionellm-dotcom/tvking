set -euo pipefail
q="$GITHUB_WORKSPACE/qa/android-app/ci/mobile/measurement-atlas"
out="$GITHUB_WORKSPACE/results"
mkdir -p "$out" "$HOME/.gradle/init.d"
cp "$GITHUB_WORKSPACE/recipe/android-app/ci/mobile/lab/central.gradle" "$HOME/.gradle/init.d/atlas.gradle"
keytool -genkeypair -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 90 -keystore "$RUNNER_TEMP/7motion-qa.jks" -storetype JKS -storepass android -keypass android -dname 'CN=7 MOTION QA'
python3 -m venv "$RUNNER_TEMP/atlas-python"
"$RUNNER_TEMP/atlas-python/bin/pip" -q install PyYAML==6.0.2 numpy==2.2.6
export PATH="$RUNNER_TEMP/atlas-python/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
recipe="$GITHUB_WORKSPACE/recipe/android-app/ci/mobile"
cd "$GITHUB_WORKSPACE/phone"
bash "$recipe/free/assemble-qa-sources.sh" "$recipe" "$GITHUB_WORKSPACE/production-source"
python3 "$recipe/free/prepare_qa_android.py" --mode debug
git apply "$recipe/free/lab-cinema-dlna-handoff.patch"
if [[ -f "$recipe/free/lab-fullscreen-player-route.patch" ]]; then
    git apply "$recipe/free/lab-fullscreen-player-route.patch"
fi
sed -i 's/applicationIdSuffix = ".qa"/applicationIdSuffix = ".qa.atlas"/' android/app/build.gradle.kts
cp "$q/entry.dart" lib/atlas_lab_temp.dart
flutter build apk --debug --no-pub --target-platform=android-x64 --dart-define=PLAY_BUILD=true --target=lib/atlas_lab_temp.dart
apk=build/app/outputs/flutter-apk/app-debug.apk
sha256sum "$apk" | cut -d' ' -f1 > "$out/instrumented-apk.sha256"
git -C "$GITHUB_WORKSPACE/recipe" rev-parse HEAD > "$out/source.txt"
sudo apt-get -qq update
sudo apt-get -qq install -y libsqlite3-dev
cc -Os -static "$q/read.c" -lsqlite3 -lm -lz -ldl -lpthread -o "$RUNNER_TEMP/read-panel"
sudo setfacl -m "u:$(id -un):rw" /dev/kvm
export ANDROID_AVD_HOME="$RUNNER_TEMP/avd"
mkdir -p "$ANDROID_AVD_HOME"
image="system-images;android-35;google_apis;x86_64"
if [[ ! -d "$ANDROID_HOME/system-images/android-35/google_apis/x86_64" ]]; then sdkmanager emulator "$image" >/dev/null; fi
avdmanager create avd -f -n panel -k "$image" -d pixel_2 <<< no
"$ANDROID_HOME/emulator/emulator" -avd panel -no-window -noaudio -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader -memory 3072 -cores 4 > "$RUNNER_TEMP/avd.txt" 2>&1 &
trap 'adb emu kill >/dev/null 2>&1 || true' EXIT
timeout 150 adb wait-for-device
for attempt in {1..90}; do if [[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; then break; fi; sleep 3; done
adb root
adb wait-for-device
adb install "$apk"
adb push "$RUNNER_TEMP/read-panel" /data/local/tmp/read-panel
adb shell chmod 755 /data/local/tmp/read-panel
adb reverse tcp:18880 tcp:18880
package=com.manzilionellm.tvking.qa.atlas
component=$(adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "$package" | tail -1 | tr -d '\r')
[[ "$component" == "$package/"* ]]
uid=$(adb shell stat -c %u /data/user/0/"$package" | tr -d '\r')
for filter in iptables ip6tables; do adb shell "$filter" -I OUTPUT ! -o lo -m owner --uid-owner "$uid" -j REJECT; done
for trial in 1:5000 1:20000 2:20000 2:5000 3:5000 3:20000; do
    r=${trial%:*}
    n=${trial#*:}
    adb shell pm clear "$package"
    file="$out/events-$n-$r.json"
    python3 "$q/server.py" "$n" "$file" "/data/user/0/$package/app_flutter/tv_king.db" > "$RUNNER_TEMP/serverlog" 2>&1 &
    server=$!
    sleep .5
    adb logcat -c
    adb shell am start -n "$component" >/dev/null
    for sample in {1..65}; do
        if adb logcat -d -s flutter:I | grep -qE 'SEVEN_ANDROID_ATLAS_(COMPLETED|FAILED)'; then break; fi
        sleep 2
    done
    adb logcat -d -s flutter:I | sed -nE 's/.*(SEVEN_ANDROID_ATLAS_(COMPLETED|FAILED).*)/\1/p' > "$out/status-$n-$r.txt"
    adb shell am force-stop "$package"
    kill "$server" || true
    wait "$server" 2>/dev/null || true
done
python3 - "$out" <<'PY'
from pathlib import Path
import json,sys
out=Path(sys.argv[1]);data=[]
for n in (5000,20000):
 for r in (1,2,3):
  p=out/f'events-{n}-{r}.json'
  es=json.loads(p.read_text()) if p.exists() else []
  records=[e for e in es if e['step']=='ack-applied']
  ok=len(records)==1 and records[0]['revision']==42 and records[0]['disk_counts']==[n+1,1,1,1] and bool([e for e in es if e['step']=='confirmed' and e['android']['cursor']==1]) and bool([e for e in es if e.get('status')==503])
  data.append(dict(count=n,trial=r,pass_with_revision_and_durable_db=ok))
(out/'summary.json').write_text(json.dumps(data,indent=2))
if not all(q['pass_with_revision_and_durable_db'] for q in data):sys.exit(1)
PY
