"""Use exactly the short Android 7 boot profile and split package installation; retain full metrics."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
device=(Path('api25-short')/root/'device.sh').read_text()
begin=device.index('for attempt in 1 2 3; do\n  if timeout 145 adb install')
end=device.index('export PYTHONPATH="$lab"',begin)
install=r'''test "$(adb shell getprop ro.build.version.sdk | tr -d '\r')" = 25
pm_split() {
  local apk_file="$1" out_file="$2"
  if adb shell pm path "$LAB_PACKAGE" | grep -q '^package:'; then
    echo 'The lab app must be absent before split package installation' >&2
    return 1
  fi
  timeout 360 adb push "$apk_file" /data/local/tmp/seven-verified.apk
  timeout 600 adb shell pm install /data/local/tmp/seven-verified.apk | tee "$out_file"
  grep -F Success "$out_file"
  adb shell rm /data/local/tmp/seven-verified.apk
}
pm_split "$candidate" "$out/initial-install.txt"
'''
device=device[:begin]+install+device[end:]
before='    adb install -r "$apk"\n'
assert device.count(before)==1
device=device.replace(before,'    pm_split "$apk" "$out/$edition/package-manager.txt"\n')
(root/'device.sh').write_text(device)
media=root/'media.py'
s=media.read_text()
old='if not (sys.argv[3] == "decoder-gap" and os.environ.get("SEVEN_API") == "25"):'
assert s.count(old)==1
s=s.replace(old,'if not (sys.argv[3] in ("zap","decoder-gap") and os.environ.get("SEVEN_API") == "25"):')
assert 'installed_sha != expected' in s and '("spaced",100),("burst",10)' in s
media.write_text(s)
