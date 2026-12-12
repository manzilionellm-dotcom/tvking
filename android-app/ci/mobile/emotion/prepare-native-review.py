"""Prépare le natif de la seule revue Emotion, sans signature ni publication."""
import hashlib
import re
import shutil
import subprocess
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

# L'ANR du build 5 a laissé le thread principal dans nativeSurfaceDestroyed,
# le raster en attente EGL et le préflight IA dans AiEglSession.close.
# Le patch porte sur la copie du plugin de revue seulement ; le package
# emotionreview3 est aussi vérifié dans le Kotlin ; les autres apps conservent
# leur démarrage automatique.
engine = root / "packages/novatube_video/android/src/main/kotlin/com/manzilionellm/novatube_video/ai/AiPictureEngine.kt"
if hashlib.sha256(engine.read_bytes()).hexdigest() != "e475e1d73704d993227b3b7992fd0b8c3ebf3e51a9fd38c930c934d1fb4077d0":
    raise SystemExit("Préflight IA différent du build diagnostiqué : revue requise")
patch = Path(__file__).resolve().with_name("ai-demand.patch")
subprocess.run(["git", "-C", str(root), "apply", "--check", str(patch)], check=True)
subprocess.run(["git", "-C", str(root), "apply", str(patch)], check=True)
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

# Bannière du lanceur Android TV, préparée À PART de l'icône du téléphone :
# 320 × 180 px (160 × 90 dp en xhdpi), logo fourni + nom sur bleu nuit,
# sans slogan. Fichier `tv-banner.png` produit par make_logo_assets.py.
res = root / "android/app/src/main/res"
(res / "drawable-xhdpi").mkdir(parents=True, exist_ok=True)
shutil.copyfile(assets / "tv-banner.png", res / "drawable-xhdpi/emotion_tv_banner.png")
app.set(f"{{{ns}}}banner", "@drawable/emotion_tv_banner")
tree.write(manifest, encoding="unicode")

# Lancement SANS FLASH : le modèle `flutter create` démarre sur un fond
# blanc (thème clair) avant la première image Flutter. On le remplace par le
# bleu nuit uni de l'ouverture (kEmotionNight) : on passe du lanceur au logo
# centré sans aucun éclair. Sur Android 12+, l'écran système de démarrage
# prend la même couleur, sans icône, pour que le logo n'apparaisse qu'une
# fois (au centre, avec son slogan).
(res / "values").mkdir(parents=True, exist_ok=True)
(res / "values/emotion_launch.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<resources><color name="emotion_launch">#0E1840</color></resources>\n',
    encoding="utf-8",
)
launch_drawable = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<layer-list xmlns:android="http://schemas.android.com/apk/res/android">\n'
    '  <item android:drawable="@color/emotion_launch" />\n'
    '</layer-list>\n'
)
for folder in ("drawable", "drawable-v21"):
    (res / folder).mkdir(parents=True, exist_ok=True)
    (res / folder / "launch_background.xml").write_text(launch_drawable, encoding="utf-8")


def launch_styles(splash: bool) -> str:
    extra = (
        '        <item name="android:windowSplashScreenBackground">@color/emotion_launch</item>\n'
        '        <item name="android:windowSplashScreenAnimatedIcon">@android:color/transparent</item>\n'
        if splash else ""
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        '    <style name="LaunchTheme" parent="@android:style/Theme.Black.NoTitleBar">\n'
        '        <item name="android:windowBackground">@drawable/launch_background</item>\n'
        + extra +
        '    </style>\n'
        '    <style name="NormalTheme" parent="@android:style/Theme.Black.NoTitleBar">\n'
        '        <item name="android:windowBackground">@color/emotion_launch</item>\n'
        '    </style>\n</resources>\n'
    )


for folder, splash in (("values", False), ("values-night", False),
                       ("values-v31", True), ("values-night-v31", True)):
    (res / folder).mkdir(parents=True, exist_ok=True)
    (res / folder / "styles.xml").write_text(launch_styles(splash), encoding="utf-8")
(root / "emotion_launcher_review.yaml").write_text(
    'flutter_launcher_icons:\n'
    '  android: true\n'
    '  ios: false\n'
    '  image_path: assets/emotion/launcher.png\n'
    '  adaptive_icon_background: "#0E1840"\n'
    '  adaptive_icon_foreground: assets/emotion/mark.png\n'
    '  adaptive_icon_foreground_inset: 10\n',
    encoding="utf-8",
)
print("Native branding prepared; application ID and permission settings are unchanged.")
