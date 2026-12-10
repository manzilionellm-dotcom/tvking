"""Rapport du seul contrôle tactile sur les octets signés réellement installés."""
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

out = Path(sys.argv[1])
expected_sha = sys.argv[2]
record = {
    "passed": False,
    "source_commit": "a3131cc368bbe3df7a6127486e624fc82d7e7da7",
    "harness_commit": "d6c3c39799102df8c1f502946b2cd4e58604bd9c",
    "package": "com.sevenmotion.novatube.tv",
    "backend": "Production inchangée de l’APK signé",
    "fixture": "Mire HLS synthétique locale 1920x1080, fixe",
    "expected_apk_sha256": expected_sha,
    "activation_method": "Utilisation normale de l’application uniquement",
}
try:
    digest = (out / "installed-apk-sha256.txt").read_text().split()[0]
    record["installed_apk_sha256"] = digest
    assert digest == expected_sha, "Empreinte de l’APK installé incorrecte"
    record["android_api"] = int((out / "android-api.txt").read_text().strip())
    assert record["android_api"] == 30, "Android 11 attendu"
    package = (out / "installed-package.txt").read_text()
    record["version_code"] = int(re.search(r"\bversionCode=(\d+)", package).group(1))
    record["version_name"] = re.search(r"\bversionName=([^\s]+)", package).group(1)
    assert record["version_code"] == 1795880004 and record["version_name"] == "1.0.9", "Version installée incorrecte"
    result = json.loads((out / "results.json").read_text())["novatube-fixed"]
    record["scenario"] = result
    record["m3u_field_match"] = result.get("m3u_field_match")
    record["m3u_submitted"] = "tapped visible playlist submit" in result.get("onboarding_actions", [])
    record["m3u_downloaded"] = any(item[1] == "channels.m3u" for item in result.get("fixture_http_requests", []))
    xml = out / "final-ui.xml"
    if xml.exists() and xml.stat().st_size:
        root = ET.parse(xml).getroot()
        record["final_rotation"] = root.get("rotation")
        record["final_visible_labels"] = [
            " ".join(node.get(key, "") for key in ("text", "content-desc")).strip()
            for node in root.iter("node")
            if node.get("text") or node.get("content-desc")
        ]
    rect = result.get("video_rect_px")
    size = result.get("screen_px")
    record["full_display_covered"] = bool(rect and size and
        abs(rect[0]) <= 3 and abs(rect[1]) <= 3 and
        abs(rect[2] - size[0]) <= 3 and abs(rect[3] - size[1]) <= 3)
    crash = (out / "crash-buffer.txt").read_text()
    record["app_crash_detected"] = bool(re.search(r"Process: " + re.escape(record["package"]) + r"[,\s]", crash))
    assert record["m3u_submitted"], "Validation du formulaire non observée"
    assert record["m3u_downloaded"], "Téléchargement de la playlist synthétique non observé"
    assert result.get("status") == "measured", result.get("reason", "Mire non mesurée")
    assert record["full_display_covered"], "La mire ne couvre pas l’écran complet"
    assert not record["app_crash_detected"], "Crash Android du package"
    record["passed"] = True
except Exception as error:
    record["error"] = str(error)
finally:
    (out / "official-playback-smoke.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: record.get(key) for key in (
        "passed", "installed_apk_sha256", "android_api", "version_name", "version_code",
        "m3u_submitted", "m3u_downloaded", "full_display_covered", "error"
    )}, indent=2, ensure_ascii=False))
if not record["passed"]:
    raise SystemExit(2)
