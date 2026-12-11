"""Opt-in branding for a prepared Android project; never uploads or signs a build."""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

root = Path(sys.argv[1]).resolve()
gradle = root / "android/app/build.gradle.kts"
manifest = root / "android/app/src/main/AndroidManifest.xml"
assets = root / "assets/emotion"
if not (assets / "launcher.png").is_file():
    raise SystemExit("Apply prepare-emotion-review.sh first")
if re.findall(r'^\s*applicationId\s*=\s*"([^"]+)"', gradle.read_text(), re.M) != [
    "com.manzilionellm.tvking"
]:
    raise SystemExit("Run prepare_play.py first; expected original Play application ID")
ns = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ns)
ET.register_namespace("tools", "http://schemas.android.com/tools")
tree = ET.parse(manifest)
app = tree.getroot().find("application")
if app is None:
    raise SystemExit("Missing Android application")
app.set(f"{{{ns}}}label", "Emotion TV")
tree.write(manifest, encoding="unicode")
(root / "emotion_launcher_review.yaml").write_text(
    'flutter_launcher_icons:\n'
    '  android: true\n'
    '  ios: false\n'
    '  image_path: assets/emotion/launcher.png\n'
    '  adaptive_icon_background: "#17111C"\n'
    '  adaptive_icon_foreground: assets/emotion/mark.png\n'
    '  adaptive_icon_foreground_inset: 10\n',
    encoding="utf-8",
)
print("Native branding prepared; application ID and permission settings are unchanged.")
