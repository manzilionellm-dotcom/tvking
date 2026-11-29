"""Run BA on one boot, reusing the fresh .18 already installed for setup."""
from pathlib import Path
import sys

lab = Path(sys.argv[1])
path = lab / "device.sh"
source = path.read_text()
def replace_once(old, new):
    global source
    if source.count(old) != 1:
        raise ValueError("Unexpected pinned device.sh layout: " + old)
    source = source.replace(old, new)

replace_once('set -euo pipefail', """set -Eeuo pipefail
trap 'rc=$?; echo "device.sh failed at line ${LINENO}, status ${rc}" >&2' ERR""")
replace_once('      if adb shell pm path "$LAB_PACKAGE" | grep -q', '      if [[ "$edition" != after ]] && adb shell pm path "$LAB_PACKAGE" | grep -q')
replace_once('    pm_split "$apk" "$out/$edition/package-manager.txt"', '''    if [[ "$edition" == after ]]; then
      [[ "$sequence" == ba && "$apk" == "$candidate" ]]
      adb shell pm path "$LAB_PACKAGE" | tr -d '\\r' | grep -q '^package:.*/base.apk$'
      cp "$out/initial-install.txt" "$out/$edition/package-manager.txt"
    else
      pm_split "$apk" "$out/$edition/package-manager.txt"
    fi''')
read_id = r'''read_boot_id() {
  local result="$1" value
  for trial in {1..6}; do
    value=$(timeout 12 adb shell cat /proc/sys/kernel/random/boot_id | tr -d '\r') || value=''
    if [[ "$value" =~ ^[[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12}$ ]]; then
      echo "$value" > "$result"
      return 0
    fi
    timeout 12 adb wait-for-device || true
    sleep 2
  done
  echo 'Failed to read a valid Android boot ID' >&2
  return 1
}
'''
replace_once('export PYTHONPATH="$lab"',read_id+'export PYTHONPATH="$lab"')
for prefix in ('','/edition'):
    file = '$out/boot-id.txt' if not prefix else '$out/$edition/boot-id.txt'
    old = 'adb shell cat /proc/sys/kernel/random/boot_id | tr -d ' + "'\\r'" + ' > "' + file + '"'
    if old not in source: raise ValueError(file)
    source = source.replace(old,'read_boot_id "' + file + '"')
path.write_text(source)
