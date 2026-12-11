"""Opt-in branding for a prepared Android project; never uploads or signs a build."""
import re
import shutil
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

# Un seul APK de revue pour téléphone et Android TV. Le lanceur TV n'affiche
# pas une application qui n'annonce que LAUNCHER, même si son APK s'installe.
# Les deux fonctions sont facultatives : ne pas exclure le téléphone ou une
# télé sans écran tactile. Les permissions et l'identité restent inchangées.
for feature_name in ("android.software.leanback", "android.hardware.touchscreen"):
    feature = next(
        (node for node in tree.getroot().findall("uses-feature")
         if node.get(f"{{{ns}}}name") == feature_name),
        None,
    )
    if feature is None:
        feature = ET.SubElement(tree.getroot(), "uses-feature")
        feature.set(f"{{{ns}}}name", feature_name)
    feature.set(f"{{{ns}}}required", "false")

main = next(
    (node for node in app.findall("activity")
     if node.get(f"{{{ns}}}name", "").endswith("MainActivity")),
    None,
)
if main is None:
    raise SystemExit("MainActivity de la recette mobile introuvable")
launcher = next(
    (node for node in main.findall("intent-filter")
     if any(action.get(f"{{{ns}}}name") == "android.intent.action.MAIN"
            for action in node.findall("action"))),
    None,
)
if launcher is None:
    raise SystemExit("Filtre de lancement Android introuvable")
if not any(node.get(f"{{{ns}}}name") == "android.intent.category.LEANBACK_LAUNCHER"
           for node in launcher.findall("category")):
    ET.SubElement(launcher, "category", {
        f"{{{ns}}}name": "android.intent.category.LEANBACK_LAUNCHER",
    })

# Le logo approuvé est copié intact. La ressource Android compose le fond
# opaque et ce logo à son rapport d'origine : 160×90 dp, donc 320×180 px
# à la densité xhdpi du lanceur TV. Aucune nouvelle image de marque.
res = root / "android/app/src/main/res"
(res / "drawable-nodpi").mkdir(parents=True, exist_ok=True)
(res / "drawable").mkdir(parents=True, exist_ok=True)
shutil.copyfile(assets / "wordmark.png", res / "drawable-nodpi/emotion_tv_wordmark.png")
(res / "drawable/emotion_tv_banner.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<layer-list xmlns:android="http://schemas.android.com/apk/res/android">\n'
    '  <item><shape android:shape="rectangle">\n'
    '    <size android:width="160dp" android:height="90dp" />\n'
    '    <solid android:color="#17111C" />\n'
    '  </shape></item>\n'
    '  <item android:gravity="center" android:width="140dp"\n'
    '      android:height="45.5dp" android:drawable="@drawable/emotion_tv_wordmark" />\n'
    '</layer-list>\n',
    encoding="utf-8",
)
app.set(f"{{{ns}}}banner", "@drawable/emotion_tv_banner")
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
