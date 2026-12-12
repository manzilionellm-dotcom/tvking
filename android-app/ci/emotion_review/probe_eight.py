"""Rejeu ciblé. Conserver les preuves d'un échec sans exporter le journal système."""
import json
from pathlib import Path
import sys
import time
from smoke import Smoke
from hd_video import marker


def main():
    serial, folder, profile = sys.argv[1:]
    out = Path(folder)
    s = Smoke(serial, out, profile)
    s.resolve_activity()
    s.adb("logcat", "-c")
    if s.case("04-import-authorized-list", s.import_list):
        s.case("07-preview-fullscreen-back", s.preview_fullscreen_back)
        # 20 démarrages à froid sans enregistrement concurrent. Les PNG
        # incluent ADB et leur encodage, d'où les bornes supérieures.
        samples = []
        label = ("Aperçu vidéo de Emotion QA Direct",)
        s.launch()
        root = s.wait_labels(label, timeout=30)
        area = s.bounds(s.matching(root, label)[0])
        for i in range(20):
            s.adb("shell", "am", "force-stop", s.package)
            before = s.media_count("direct.ts")
            start = time.monotonic()
            s.adb("shell", "am", "start", "-n", s.component)
            first = None
            while time.monotonic()-start < 12:
                raw = s.adb("exec-out", "screencap", "-p", binary=True)
                at = round(1000*(time.monotonic()-start))
                if marker(raw, area) == 0 and s.media_count("direct.ts") > before and at <= 12000:
                    first = at
                    break
                time.sleep(.15)
            samples.append(dict(trial=i+1, firstSeenMs=first))
            (out/"cold-hd.json").write_text(json.dumps(samples, indent=2))
            if i == 0 or first is None:
                (out/f"cold-{i+1}.png").write_bytes(raw)
            s.require_alive()
    s.case("11-nouvelle-liste-lente-video", s.first_slow_add_video)
    if s.demo_ready:
        s.case("11b-3000", lambda: s.saved_list_start(
            True, video="parcours-demarrage-liste-enregistree", minimum=3000))
    # Ne conserver que les résultats nécessaires à l'interprétation.
    selected = []
    for r in s.results:
        fields = {k: r[k] for k in ("case", "status", "seconds")}
        if r["case"] == "11b-3000" and isinstance(r.get("detail"), dict):
            fields["timing"] = {k: v for k, v in r["detail"].items() if k.endswith("Ms")}
        selected.append(fields)
    (out/"summary.json").write_text(json.dumps(selected, indent=2))
    if len(selected) != 4 or any(r["status"] != "passed" for r in selected) or any(
            t["firstSeenMs"] is None for t in samples):
        sys.exit(1)


if __name__ == "__main__":
    main()
