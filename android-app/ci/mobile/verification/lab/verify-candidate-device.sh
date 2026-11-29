#!/usr/bin/env bash
# Vérifier les octets téléchargés et tracer l'identité réellement installée sur chaque AVD.
set -euo pipefail
work="$RUNNER_TEMP/verified-pair"
evidence="$GITHUB_WORKSPACE/results"
mkdir -p "$evidence" "$RUNNER_TEMP/seven-verified-adb"
cd "$work"
sha256sum --check SHA256SUMS
echo "$QA_APK_SHA  candidate.apk" | sha256sum --check
echo "$QA_CERT_SHA  candidate-cert.der" | sha256sum --check
grep -Fx "recipe=$QA_RECIPE_SHA" candidate-source.txt
sdk="$ANDROID_HOME/build-tools/35.0.0"
"$sdk/apksigner" verify --verbose --print-certs candidate.apk > "$evidence/candidate-signature.txt"
grep -F "certificate SHA-256 digest: $QA_CERT_SHA" "$evidence/candidate-signature.txt"
"$sdk/aapt2" dump badging candidate.apk > "$evidence/candidate-badging.txt"
grep -F "package: name='com.manzilionellm.tvking.lab' versionCode='1795900022' versionName='0.4.16-lab'" "$evidence/candidate-badging.txt"
grep -Fx "application-label:'7 MOTION LAB'" "$evidence/candidate-badging.txt"
cp candidate-source.txt SHA256SUMS "$evidence/"
echo "$QA_APK_SHA" > "$evidence/download.sha256"
echo "https://github.com/$GITHUB_REPOSITORY/actions/runs/$QA_BUILD_RUN/artifacts/$QA_ARTIFACT" > "$evidence/artifact-source.txt"
# Les comparaisons LAB utilisent la .15 effectivement distribuée. Les défilements
# public/LAB conservent le témoin Play de la campagne historique.
if [[ -f "$RUNNER_TEMP/precedent/candidate.apk" ]]; then
    previous="$RUNNER_TEMP/precedent/candidate.apk"
    echo "4d0d410f7134617ed8874809faedef0ea07215a1488851ec7c38528c4dc29cb3  $previous" | sha256sum --check
    "$sdk/apksigner" verify --print-certs "$previous" > "$evidence/baseline-signature.txt"
    grep -F "certificate SHA-256 digest: 6d6adadda3a62935128a2267aae95b208b3623c8f18f55519ed7e7e54c5f946e" "$evidence/baseline-signature.txt"
    ln "$previous" "$work/baseline.apk"
fi
bin="$RUNNER_TEMP/seven-verified-adb"
cat > "$bin/adb" <<'ADB'
#!/usr/bin/env bash
set -euo pipefail
real="$ANDROID_HOME/platform-tools/adb"
if [[ "${1:-}" != install ]]; then exec "$real" "$@"; fi
"$real" "$@"
for member in "$@"; do
    if [[ "$member" != "$RUNNER_TEMP/verified-pair/candidate.apk" ]]; then continue; fi
    package=com.manzilionellm.tvking.lab
    path=$("$real" shell pm path "$package" | tr -d '\r' | sed -n 's/^package://p')
    [[ "$path" == /data/app/*/base.apk && "$path" != *$'\n'* ]]
    actual=$("$real" exec-out cat "$path" | sha256sum | cut -d' ' -f1)
    [[ "$actual" == "$QA_APK_SHA" ]]
    stamp=$("$real" shell dumpsys package "$package")
    grep -Fq 'versionName=0.4.16-lab' <<< "$stamp"
    grep -Fq 'versionCode=1795900022 ' <<< "$stamp"
    jq -cn --arg sha "$actual" --arg utc "$(date -u +%FT%TZ)" \
        '{sha256:$sha,utc:$utc,package:"com.manzilionellm.tvking.lab",versionName:"0.4.16-lab",versionCode:1795900022}' \
        >> "$GITHUB_WORKSPACE/results/candidate-installed-identities.jsonl"
    break
done
ADB
chmod 0755 "$bin/adb"
cd "$GITHUB_WORKSPACE"
# Le banc ajoute platform-tools en tête de PATH. Placer la sonde après ce réglage.
python3 - "$bin" <<'PY'
from pathlib import Path
import sys
p=Path("android-app/ci/mobile/verification/lab/device.sh")
lines=p.read_text().splitlines()
for i in range(len(lines)-1,-1,-1):
    if lines[i].startswith("export PATH="):
        lines.insert(i+1, f'export PATH="{sys.argv[1]}:$PATH"')
lines.insert(1, f'export PATH="{sys.argv[1]}:$PATH"')
p.write_text("\n".join(lines)+"\n")
PY
