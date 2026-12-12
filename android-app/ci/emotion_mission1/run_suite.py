#!/usr/bin/env python3
"""Qualification Essai 8 / candidat, APK inchangés, sur le même AVD jetable.

Le délai de lecture est une borne observée (entrée ADB + capture), confirmée
par deux images différentes de la bonne mire. L'import sépare le catalogue
visible, une vraie sélection utilisable, sa première image et la fin visible.
Un échec reste un échec ; aucun délai d'abandon n'entre dans les percentiles.
"""

import argparse
import io
import json
import math
import re
import statistics
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from playback_observer import ADD, FULL, LOAD, PACKAGE, Benchmark, Device, QAError
from playback_observer import decode_png, motion_fraction, norm, sha256, witness_present
from witness_server import write_json

BASELINE_SHA = "c1f0c12c837f1d62c482c89c95147ccc9e61200afa7dbd264e3e5c61bc222622"
RETRY = ("Réessayer", "Try again", "Retry")
ERROR = ("Lecture indisponible", "Playback unavailable")
READY = ("Liste prête", "Playlist ready")


def summary(values, attempts):
    good = [float(v) for v in values if v is not None]
    return {"attempts": attempts, "successful_measurements": len(good),
            "failures_or_unmeasured": attempts-len(good),
            "median_ms": statistics.median(good) if good else None,
            "p95_nearest_rank_ms": sorted(good)[math.ceil(.95*len(good))-1] if good else None,
            "p95_limit": "Small sample: nearest-rank P95 is the observed maximum when n < 20."}


class Suite:
    def __init__(self, args):
        self.args = args
        self.out, self.work, self.media = args.out, args.work, args.media
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.device = Device(args.serial, args.profile)
        self.versions = {"before": args.before, "after": args.after}
        self.rows = []
        self.not_executed = ["physical_phone", "physical_android_tv", "France_2",
                             "external_provider_network", "audio_latency", "hardware_decoded_dropped_frames"]
        self.native_start = None
        self.device.adb("reverse", "tcp:18472", "tcp:18472")
        self.result = {"profile": args.profile, "physical_device": False,
            "baseline_sha256": BASELINE_SHA, "candidate_sha256": args.after_sha,
            "source": "Local synthetic H264/AAC color-marked moving patterns only",
            "protocols": {"ts": "Real-time endless MPEG-TS", "hls": "120-second synthetic VOD playlist; sliding live window not tested"},
            "method": "Same AVD, unmodified APKs, fresh review-package data before each installation",
            "input": "Phone touch; TV D-pad/OK/Back for playback. M3U field entry uses a setup tap and ADB text.",
            "timing": "External observed upper bounds include input, screenshot and UIAutomator overhead; raw observations retained.",
            "first_image": "First matching source-image capture subsequently confirmed moving, distinct from the first Flutter frame.",
            "not_executed": self.not_executed,
            "device": {key: self.device.shell("getprop", prop).strip() for key, prop in
                (("model", "ro.product.model"), ("sdk", "ro.build.version.sdk"), ("abi", "ro.product.cpu.abi"))},
            "rows": self.rows}

    def control(self, **values):
        write_json(self.media/"control.json", values)

    def state(self):
        return json.loads((self.media/"stats.json").read_text())

    def report(self):
        groups = []
        keys = sorted({(x["version"], x["scenario"]) for x in self.rows})
        for version, scenario in keys:
            subset = [x for x in self.rows if x["version"] == version and x["scenario"] == scenario]
            metrics = {}
            for name in ("ttff_observed_upper_ms", "connection_feedback_upper_ms", "catalogue_visible_upper_ms",
                         "channels_usable_upper_ms", "import_finished_upper_ms", "first_video_image_upper_ms"):
                if any(name in x for x in subset):
                    metrics[name] = summary([x.get(name) if x.get("status") in ("pass", "success") else None for x in subset], len(subset))
            groups.append({"version": version, "scenario": scenario, "attempts": len(subset),
                           "passed": sum(x.get("status") in ("pass", "success") for x in subset),
                           "failed": sum(x.get("status") not in ("pass", "success") for x in subset), "metrics": metrics})
        self.result["summary"] = groups
        write_json(self.out/"mission1-results.json", self.result)
        lines = ["# Emotion TV — Mission 1", "", "Profil : **"+self.args.profile+"**, émulateur uniquement.", "",
                 "Les chiffres sont des bornes observées incluant ADB et les sondages. Les échecs restent séparés.", "",
                 "| Version | Scénario | Essais | Réussis | Échecs |", "|---|---|---:|---:|---:|"]
        for group in groups:
            lines.append("| "+" | ".join(str(group[k]) for k in ("version", "scenario", "attempts", "passed", "failed"))+" |")
        lines += ["", "France 2 non vérifiée. Aucun appareil physique. Aucun APK tiers utilisé.", "",
                  "La validation complète exige une lecture humaine des vidéos et de la matrice des cas."]
        (self.out/"decision.md").write_text("\n".join(lines)+"\n")

    def case(self, version, scenario, action, repetition=1):
        row = {"version": version, "scenario": scenario, "repetition": repetition, "status": "running"}
        self.rows.append(row)
        self.report()
        try:
            row.update(action() or {})
            if row["status"] == "running":
                row["status"] = "pass"
        except QAError as error:
            row.update(status="failed", failure=str(error))
        except Exception as error:
            # Ne jamais reprendre stdout/stderr ou les valeurs des formulaires.
            row.update(status="harness_error", failure=type(error).__name__)
        if row["status"] in ("failed", "harness_error") and not scenario.startswith("install-"):
            try:
                # Un échec au plein écran ne doit pas faire échouer toutes les
                # sélections suivantes pour une simple mauvaise route de setup.
                # Cette reprise n'efface rien et ne change jamais le verdict.
                self.device.stop()
                self.device.launch()
                self.device.wait(("Chaînes", "Channels"), timeout=30)
                row["post_failure_recovery"] = "force-stop/relaunch outside timing; failed case unchanged"
            except Exception:
                row["post_failure_recovery"] = "failed"
        self.report()
        print(json.dumps({k: row[k] for k in ("version", "scenario", "repetition", "status")}), flush=True)
        return row

    def install(self, version):
        self.control()
        self.device.install(self.versions[version])
        path = self.device.shell("pm", "path", PACKAGE).strip().removeprefix("package:")
        if not path or "\n" in path:
            raise QAError("installed_package_path_invalid")
        installed_hash = self.device.shell("sha256sum", path).split()[0]
        if installed_hash != sha256(self.versions[version]):
            raise QAError("installed_apk_bytes_differ")

    def image_safe(self, name):
        tree = self.device.tree()
        if any(n.get("class") == "android.widget.EditText" or re.search(r"https?://", self.device.text(n)) for n in tree.iter("node")):
            raise QAError("form_image_not_exported")
        raw, _, _ = self.device.screenshot()
        (self.out/(name+".png")).write_bytes(raw)
        return raw

    def record_start(self, name):
        remote = "/sdcard/emotion-mission1-"+name+".mp4"
        self.device.shell("rm", "-f", remote)
        proc = subprocess.Popen(["adb", "-s", self.args.serial, "shell", "screenrecord", "--time-limit", "170",
            "--bit-rate", "3000000", remote], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
        return name, remote, proc

    def record_stop(self, handle):
        name, remote, proc = handle
        self.device.shell("pkill", "-INT", "screenrecord", check=False)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        destination = self.out/(name+".mp4")
        self.device.adb("pull", remote, str(destination), timeout=90)
        self.device.shell("rm", "-f", remote, check=False)
        if not destination.is_file() or destination.stat().st_size < 4096:
            raise QAError("recording_unavailable")
        return destination.name

    def startup(self, version):
        self.device.adb("logcat", "-c", check=False)
        handle = self.record_start(version+"-startup")
        try:
            before = self.device.shell("date", "+%s.%N").strip()
            self.device.launch()
            self.device.wait(ADD, timeout=60)
            self.image_safe(version+"-startup-channels")
            log = self.device.adb("logcat", "-d", "-v", "epoch", "-s", "flutter:I").decode(errors="replace")
            marks = {}
            for line in log.splitlines():
                m = re.match(r"^\s*(\d+\.\d+)\s+\d+\s+\d+\s+[VDIWEF]\s+flutter\s*:\s*EMOTION_TIMING\s+(first_frame|local_list_loaded|overlay_closed)\b", line)
                if m and m[2] not in marks and re.fullmatch(r"\d+\.\d+", before):
                    marks[m[2]] = round((float(m[1])-float(before))*1000, 3)
            time.sleep(2)
        finally:
            video = self.record_stop(handle)
        return {"video": video, "startup_device_clock_markers_ms": marks,
                "note": "first_frame is the Flutter UI frame, not the first decoded stream image."}

    def prepare_import(self, count, protocol, existing=False):
        source = f"http://127.0.0.1:18472/playlist-{count}-{protocol}.m3u"
        self.device.launch()
        if existing:
            # Parcours Essai8 éprouvé : une liste chargée n'affiche pas ADD
            # dans Chaînes. Passer par Accueil puis Mes listes.
            self.device.choose(("Accueil", "Home"))
            self.device.choose(("My playlists", "Mes listes", "Mes playlists"))
            self.device.choose(("Add a playlist", "Ajouter une liste", "Ajouter une playlist"))
        else:
            self.device.choose(ADD)
        tree = self.device.wait(("M3U URL", "URL M3U"))
        self.fill_field(self.source_fields(tree)[0], source)
        tree = self.device.wait(LOAD)
        fields = self.source_fields(tree)
        if len(fields) == 2:
            self.fill_field(fields[1], "Mission%sQA")
        if self.args.profile == "tv":
            self.device.choose(LOAD, activate=False)
            return lambda: self.device.key("KEYCODE_DPAD_CENTER")
        tree = self.device.wait(LOAD)
        box = self.device.bounds(self.device.matches(tree, LOAD)[0])
        return lambda: self.device.tap(*self.device.center(box))

    def source_fields(self, tree):
        # Reprise du sélecteur éprouvé dans smoke.py Essai8, sans export XML.
        nodes = list(tree.iter("node"))
        positions = {node: i for i, node in enumerate(nodes)}
        visible = [node for node in nodes if self.device.bounds(node) and node.get("enabled") != "false"
                   and node.get("package", PACKAGE) == PACKAGE]
        native = [node for node in visible if node.get("class") == "android.widget.EditText"]
        if len(native) > 2:
            raise QAError("source_form_ambiguous")
        if len(native) == 2 or self.args.profile != "tv":
            if not native:
                raise QAError("source_input_unavailable")
            return sorted(native, key=lambda n: self.device.bounds(n)[1])
        anchors = []
        for aliases in (("M3U URL", "URL M3U"), ("Name (optional)", "Nom (optionnel)"), LOAD):
            found = [n for n in self.device.matches(tree, aliases) if n in visible]
            if len(found) != 1:
                raise QAError("source_form_anchor_ambiguous")
            anchors.append(found[0])
        result = []
        for label, following in zip(anchors, anchors[1:]):
            start, end = self.device.bounds(label), self.device.bounds(following)
            def inside(n):
                b = self.device.bounds(n)
                return (positions[label] < positions[n] < positions[following] and start[0] <= b[0] < b[2] <= start[2]
                        and start[3] <= b[1] < b[3] <= end[1])
            candidates = [n for n in native if inside(n)]
            if not candidates:
                candidates = [n for n in visible if inside(n) and n.get("class") == "android.view.View"
                              and n.get("focusable") == "true" and not self.device.text(n).strip()]
            if len(candidates) != 1:
                raise QAError("source_form_field_ambiguous")
            result.append(candidates[0])
        return result

    def fill_field(self, field, value):
        self.device.tap(*self.device.center(self.device.bounds(field)))
        deadline = time.monotonic()+15
        while time.monotonic() < deadline:
            tree = self.device.tree()
            if any(n.get("class") == "android.widget.EditText" and n.get("focused") == "true" for n in tree.iter("node")):
                break
        else:
            raise QAError("source_input_not_editable")
        self.device.shell("input", "text", value)
        self.device.key("KEYCODE_BACK")

    def import_list(self, count, protocol, prefix, measure=False):
        action = self.prepare_import(count, protocol)
        requested = self.state()["playlist_requests"]
        origin = time.monotonic()
        action()
        connection = ready = visible = None
        probes = []
        end = origin + (240 if count >= 25000 else 150)
        while time.monotonic() < end:
            started = time.monotonic()
            tree = self.device.tree()
            finished = time.monotonic()
            text = " ".join(self.device.text(n) for n in tree.iter("node"))
            texts = norm(text)
            exact = bool(re.search(r"(?:toutes les chaines|all channels)\s*·\s*"+str(count)+r"\b", texts))
            if connection is None and any(x in texts for x in ("connexion", "connecting", "telechargement", "downloading")):
                connection = round((finished-origin)*1000, 3)
            if ready is None and (self.device.matches(tree, READY) or exact):
                ready = round((finished-origin)*1000, 3)
            probes.append({"start_ms": round((started-origin)*1000, 3), "end_ms": round((finished-origin)*1000, 3),
                           "complete_count_visible": exact, "connection_visible": connection is not None})
            if exact:
                visible = round((finished-origin)*1000, 3)
                break
            later = self.device.matches(tree, ("Later", "Plus tard", "Not now", "Pas maintenant"))
            if later:
                self.device.choose((self.device.text(later[0]).splitlines()[0],))
            time.sleep(.2)
        write_json(self.out/(prefix+"-import-observations.json"), probes)
        if visible is None:
            raise QAError("complete_catalogue_not_observed")
        if self.state()["playlist_requests"] <= requested:
            raise QAError("fresh_playlist_request_not_observed")
        tree = self.device.tree()
        close = self.device.matches(tree, ("Close", "Fermer"))
        banner_fallback = False
        if close:
            try:
                self.device.choose((self.device.text(close[0]).splitlines()[0],))
            except QAError as error:
                if self.args.profile != "tv" or str(error) != "dpad_target_unreachable":
                    raise
                # L'import télécommandé reste en échec. Un toucher de setup
                # explicitement enregistré permet néanmoins de tester Direct.
                tree = self.device.tree()
                close = self.device.matches(tree, ("Close", "Fermer"))
                if not close:
                    raise QAError("banner_recovery_target_unavailable")
                self.device.tap(*self.device.center(self.device.bounds(close[0])))
                banner_fallback = True
        self.device.group()
        self.device.choose((self.device.channel("QA Idle"),), activate=False)
        roi = self.device.preview_box("QA Idle")
        selection = self.device.selection("QA Witness B")
        selection()
        confirmed = self.wait_selection("QA Witness B")
        usable = round((time.monotonic()-origin)*1000, 3) if confirmed["verified"] else None
        observer = Benchmark(self.device, self.out, timeout=25)
        first = observer.observe(lambda: None, roi, "B", prefix+"-first-video", allow_initial=True)
        # Le début de l'observation vidéo est retrouvé via son horloge avant
        # sélection ; l'instant d'import reste séparé des preuves d'utilisabilité.
        first_relative = None
        if first.get("status") == "success":
            first_relative = round((first["origin_monotonic_ns"]/1e9-origin)*1000 + first["ttff_observed_upper_ms"], 3)
        self.image_safe(prefix+"-import-complete")
        verdict = "pass" if confirmed["verified"] else "failed"
        if banner_fallback:
            verdict = "failed" if measure else "partial"
        return {"status": verdict, "entries": count,
                "connection_feedback_upper_ms": connection, "catalogue_visible_upper_ms": visible,
                "channels_usable_upper_ms": usable, "import_finished_upper_ms": ready,
                "import_finished_basis": "First ready banner or full committed catalogue count; not an internal write timestamp.",
                "first_video_image_upper_ms": first_relative,
                "first_video_observation": first, "selection_verified": confirmed,
                "first_video_origin_note": "Import submission to first matching image observed AFTER UI selection confirmation, subsequently confirmed moving. This is a conservative upper bound; video may already have started during the UI probe. Playback TTFF is measured separately without that probe.",
                "tv_import_close_dpad_passed": not banner_fallback if self.args.profile == "tv" else None,
                "setup_touch_fallback": banner_fallback,
                "import_input": "OK" if self.args.profile == "tv" else "touch",
                "setup": "Synthetic source field populated outside timing; no field image exported."}

    def wait_selection(self, name, timeout=20):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            try:
                value = self.device.selection_state(name)
                if value["verified"]:
                    return value
            except QAError:
                pass
            time.sleep(.2)
        raise QAError("selected_channel_or_focus_not_confirmed")

    def timing(self, prefix):
        self.device.choose((self.device.channel("QA Idle"),), activate=False)
        time.sleep(.7)
        roi = self.device.preview_box("QA Idle")
        observed = Benchmark(self.device, self.out, timeout=25).observe(self.device.selection("QA Witness B"), roi, "B", prefix)
        selection = self.wait_selection("QA Witness B")
        observed["selection"] = selection
        if not selection["verified"]:
            observed.update(status="failed", failure="timed_selection_not_verified")
        return observed

    def demo(self, version, protocol):
        self.device.choose((self.device.channel("QA Idle"),), activate=False)
        roi = self.device.preview_box("QA Idle")
        observer = Benchmark(self.device, self.out, timeout=25)
        self.control(connection_delay=1.5)
        name = version+"-"+protocol+"-preview-fullscreen-return"
        handle = self.record_start(name)
        result = {}
        try:
            result["preview"] = observer.observe(self.device.selection("QA Witness B"), roi, "B", name+"-preview")
            result["selected_before"] = self.wait_selection("QA Witness B")
            tree = self.device.tree()
            panel_boxes = []
            for aliases in (("Panneau des groupes",), ("Panneau des chaînes",), ("Panneau de l’aperçu", "Panneau de l'aperçu")):
                nodes = self.device.matches(tree, aliases)
                if not nodes:
                    raise QAError("landscape_three_panels_not_exposed")
                panel_boxes.append(self.device.bounds(nodes[0]))
            widths = [b[2]-b[0] for b in panel_boxes]
            shares = [w/sum(widths) for w in widths]
            result["panel_shares"] = shares
            if any(abs(actual-expected) > .03 for actual, expected in zip(shares, (.22, .27, .51))):
                raise QAError("landscape_three_panel_ratios_changed")
            result["preview_aspect_ratio"] = (roi[2]-roi[0])/(roi[3]-roi[1])
            if abs(result["preview_aspect_ratio"]-16/9) > .1:
                raise QAError("preview_aspect_ratio_not_16_by_9")
            result["live_label_after_picture"] = bool(self.device.matches(tree, ("En direct", "Live")))
            if self.args.profile == "tv":
                self.device.key("KEYCODE_DPAD_CENTER")
            else:
                self.device.choose(FULL)
            raw, _, _ = self.device.screenshot()
            width, height = Image.open(io.BytesIO(raw)).size
            result["fullscreen"] = observer.observe(lambda: None, [0, 0, width, height], "B", name+"-fullscreen", allow_initial=True)
            self.device.key("KEYCODE_BACK")
            result["returned_selection"] = self.wait_selection("QA Witness B")
            returned_roi = self.device.preview_box("QA Witness B")
            result["returned_preview"] = observer.observe(lambda: None, returned_roi, "B", name+"-returned", allow_initial=True)
            self.image_safe(name+"-end")
            time.sleep(2)
        finally:
            result["video"] = self.record_stop(handle)
            self.control()
        checks = [result.get(x, {}).get("status") == "success" for x in ("preview", "fullscreen", "returned_preview")]
        checks += [result.get("returned_selection", {}).get("verified") is True, result.get("live_label_after_picture") is True]
        result["status"] = "pass" if all(checks) else "failed"
        return result

    def invalid_retry(self, prefix):
        self.device.group("QA Recovery", 2, "QA Unavailable")
        self.device.choose((self.device.channel("QA Unavailable"),), activate=False)
        tree = self.device.wait(ERROR, timeout=45)
        if not self.device.matches(tree, RETRY) or self.device.matches(tree, ("En direct", "Live")):
            raise QAError("invalid_stream_state_or_retry_missing")
        self.image_safe(prefix+"-error")
        previous = self.state()["invalid_requests"]
        self.device.choose(RETRY)
        deadline = time.monotonic()+20
        while self.state()["invalid_requests"] <= previous and time.monotonic() < deadline:
            time.sleep(.2)
        if self.state()["invalid_requests"] <= previous:
            raise QAError("retry_did_not_open_stream")
        self.device.wait(ERROR, timeout=40)
        roi = self.device.preview_box("QA Unavailable")
        self.control(recover_invalid=True)
        observed = Benchmark(self.device, self.out, timeout=30).observe(lambda: self.device.choose(RETRY), roi, "B", prefix+"-retry-recovered")
        self.control()
        return {"status": "pass" if observed["status"] == "success" else "failed", "new_request_on_retry": True,
                "invalid_stream_message": True, "recovered_same_stream": observed,
                "retry_navigation": "D-pad/OK" if self.args.profile == "tv" else "touch"}

    def race(self, prefix):
        self.device.group()
        self.device.choose((self.device.channel("QA Witness A"),), activate=False)
        roi = self.device.preview_box("QA Witness A")
        observer = Benchmark(self.device, self.out, timeout=30)
        initial = observer.observe(lambda: None, roi, "A", prefix+"-initial", allow_initial=True)
        if initial["status"] != "success":
            raise QAError("race_initial_picture_not_qualified")
        targets = {}
        for channel in ("A", "B"):
            label = self.device.channel("QA Witness "+channel)
            tree = self.device.tree()
            targets[channel] = self.device.center(self.device.bounds(self.device.matches(tree, (label,))[0]))
        commands = []
        for index in range(9):
            target = "B" if index % 2 == 0 else "A"
            if self.args.profile == "tv":
                commands.append("input keyevent KEYCODE_DPAD_"+("UP" if target == "B" else "DOWN"))
            else:
                x, y = targets[target]
                commands.append(f"input tap {x} {y}")
            commands.append("sleep 0.08")
        observed = observer.observe(lambda: self.device.shell("sh", "-c", "; ".join(commands)), roi, "B", prefix+"-final")
        wrong = 0
        matches = 0
        frames = []
        deadline = time.monotonic()+6
        while time.monotonic() < deadline:
            raw, start, end = self.device.screenshot()
            frame = decode_png(raw, roi)
            a, b = witness_present(frame, "A")[0], witness_present(frame, "B")[0]
            wrong += int(a)
            matches += int(b)
            frames.append({"capture_duration_ms": (end-start)/1e6, "old_A": a, "final_B": b})
            time.sleep(.2)
        write_json(self.out/(prefix+"-retention.json"), frames)
        selected = self.wait_selection("QA Witness B")
        return {"status": "pass" if observed["status"] == "success" and wrong == 0 and matches >= 3 and selected["verified"] else "failed",
                "commands": 9, "pause_requested_ms": 80, "final_picture": observed,
                "old_picture_after_final": wrong, "final_picture_samples": matches,
                "retention_seconds": 6, "final_selection": selected}

    def sleep_resume(self, prefix):
        self.device.group()
        self.device.choose((self.device.channel("QA Witness B"),), activate=False)
        roi = self.device.preview_box("QA Witness B")
        observer = Benchmark(self.device, self.out, timeout=30)
        prior = observer.observe(lambda: None, roi, "B", prefix+"-before", allow_initial=True)
        if prior["status"] != "success":
            raise QAError("resume_initial_picture_not_qualified")
        self.device.key("KEYCODE_SLEEP")
        time.sleep(2)
        self.device.key("KEYCODE_WAKEUP")
        self.device.key("KEYCODE_MENU")
        roi = self.device.preview_box("QA Witness B")
        result = observer.observe(lambda: None, roi, "B", prefix+"-after", allow_initial=True)
        result["selection"] = self.wait_selection("QA Witness B")
        return {"status": "pass" if result["status"] == "success" and result["selection"]["verified"] else "failed",
                "screen_off_seconds": 2, "resumed": result}

    def import_recovery(self, version):
        """Une panne réelle, une liste valide conservée, puis un vrai réessai.

        Ce scénario est hors benchmark. Sa panne ne prive pas les tests Direct
        de leurs preuves : il s'exécute après les parcours et mesures vidéo.
        """
        self.install(version)
        initial = self.import_list(3000, "ts", version+"-recovery-setup")
        previous = self.device.catalogue_summary(3000)
        if not previous["entire_catalogue_count_verified"]:
            raise QAError("recovery_initial_3000_catalogue_not_verified")
        failure_labels = ("Échec de l’import", "Échec de l'import", "Import failed")
        edit_labels = ("Modifier le lien", "Edit the link")
        try:
            self.control(playlist_offline=True)
            failures_before = self.state()["playlist_failures"]
            action = self.prepare_import("recovery-25000", "ts", existing=True)
            action()
            tree = self.device.wait(failure_labels, timeout=70)
            if not self.device.matches(tree, RETRY) or not self.device.matches(tree, edit_labels):
                raise QAError("failed_import_retry_or_edit_missing")
            preserved = self.device.catalogue_summary(3000)
            if not preserved["entire_catalogue_count_verified"]:
                raise QAError("valid_catalogue_lost_after_failed_import")
            if self.state()["playlist_failures"] <= failures_before:
                raise QAError("real_import_503_not_observed")
            # Une ligne réellement sélectionnable prouve plus qu'un compteur.
            self.device.group()
            self.device.choose((self.device.channel("QA Witness A"),), activate=False)
            kept_selection = self.wait_selection("QA Witness A")
            self.image_safe(version+"-import-failed-valid-list-kept")
            # Vérifier le formulaire conservé en mémoire sans l'exporter.
            self.device.choose(edit_labels)
            tree = self.device.wait(("M3U URL", "URL M3U"))
            link_kept = any("playlist-recovery-25000-ts.m3u" in self.device.text(n) for n in tree.iter("node"))
            if not link_kept:
                raise QAError("failed_import_source_not_preserved")
            if self.args.profile == "tv":
                self.device.choose(LOAD, activate=False)
                self.device.key("KEYCODE_DPAD_CENTER")
            else:
                self.device.choose(LOAD)
            self.device.wait(failure_labels, timeout=70)
            if self.state()["playlist_failures"] < failures_before+2:
                raise QAError("edited_source_did_not_retry_real_503")
            self.control(playlist_chunk_delay=.07)
            bytes_before = self.state()["playlist_bytes_sent"]
            self.device.choose(RETRY)
            samples = []
            numeric_progress = []
            deadline = time.monotonic()+180
            complete = False
            while time.monotonic() < deadline:
                tree = self.device.tree()
                text = " ".join(self.device.text(n) for n in tree.iter("node"))
                text_normal = norm(text)
                values = []
                # Extraire uniquement les quantités ; jamais l'arbre ou une URL.
                for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(Ko|Mo|KB|MB)\b", text, re.I):
                    amount = float(match[1].replace(",", "."))
                    values.append(amount*(1024 if match[2].lower() in ("ko", "kb") else 1024*1024))
                amount = max(values) if values else None
                received = self.state()["playlist_bytes_sent"]-bytes_before
                active = any(label in text_normal for label in ("telechargement", "downloading"))
                new_count = bool(re.search(r"aa recovery import\s*·\s*25000\b", text_normal))
                samples.append({"ui_bytes_estimate": amount, "server_bytes_sent": received,
                                "downloading_visible": active, "new_group_25000_visible": new_count})
                if active and amount is not None:
                    numeric_progress.append(amount)
                if new_count:
                    complete = True
                    break
                time.sleep(.25)
            write_json(self.out/(version+"-import-recovery-progress.json"), samples)
            if not complete:
                raise QAError("recovered_import_group_25000_not_observed")
            increasing_ui = any(right > left for left, right in zip(numeric_progress, numeric_progress[1:]))
            increasing_server = any(right["server_bytes_sent"] > left["server_bytes_sent"] for left, right in zip(samples, samples[1:]))
            tree = self.device.tree()
            close = self.device.matches(tree, ("Close", "Fermer"))
            if close:
                # Aucune exception tactile pour ce test de réessai TV.
                self.device.choose((self.device.text(close[0]).splitlines()[0],))
            self.device.group("AA Recovery Import", 25000, "QA Recovery 00001")
            self.device.choose((self.device.channel("QA Recovery 00001"),), activate=False)
            new_selection = self.wait_selection("QA Recovery 00001")
            self.image_safe(version+"-import-retry-25000-usable")
            return {"status": "pass" if increasing_ui and increasing_server else "failed",
                    "failure": None if increasing_ui and increasing_server else "numeric_progress_not_proven",
                    "outside_benchmark": True, "old_count": 3000, "new_named_group_count": 25000,
                    "old_selection_preserved_and_usable": kept_selection,
                    "source_kept_in_edit_form": link_kept, "real_503_responses": self.state()["playlist_failures"]-failures_before,
                    "retry_navigation": "D-pad/OK" if self.args.profile == "tv" else "touch",
                    "numeric_ui_progress_increased": increasing_ui, "actual_server_bytes_increased": increasing_server,
                    "new_selection_usable": new_selection,
                    "initial_setup_touch_fallback": initial.get("setup_touch_fallback", False)}
        finally:
            self.control()

    def run(self):
        for version in ("before", "after"):
            for protocol in ("ts", "hls"):
                installed = self.case(version, "install-"+protocol, lambda: self.install(version))
                if installed["status"] != "pass":
                    self.not_executed.append(version+"-"+protocol+"-exact-install-failed")
                    continue
                if protocol == "ts":
                    self.case(version, "startup", lambda: self.startup(version))
                imported = self.case(version, "setup-"+protocol, lambda: self.import_list(5, protocol, version+"-setup-"+protocol))
                if imported["status"] not in ("pass", "partial"):
                    self.not_executed.append(version+"-"+protocol+"-playback-setup-failed")
                    continue
                self.case(version, "preview-fullscreen-return-"+protocol, lambda: self.demo(version, protocol))
                for repetition in range(1, self.args.repetitions+1):
                    self.case(version, "selection-first-picture-"+protocol,
                              lambda: self.timing(f"{version}-{protocol}-ttff-{repetition}"), repetition)
                self.case(version, "rapid-A-B-"+protocol, lambda: self.race(version+"-"+protocol+"-race"))
                self.case(version, "sleep-resume-"+protocol, lambda: self.sleep_resume(version+"-"+protocol+"-resume"))
                if protocol == "ts":
                    self.case(version, "invalid-stream-retry", lambda: self.invalid_retry(version+"-invalid"))
                self.device.stop()
        for count in (3000, 25000):
            for repetition in range(1, self.args.import_repetitions+1):
                order = ("before", "after") if repetition % 2 else ("after", "before")
                for version in order:
                    def import_case():
                        self.install(version)
                        return self.import_list(count, "ts", f"{version}-import-{count}-{repetition}", measure=True)
                    self.case(version, "import-"+str(count), import_case, repetition)
                    self.device.stop()
        for version in ("before", "after"):
            self.case(version, "import-failure-retention-retry-progress", lambda: self.import_recovery(version))
            self.device.stop()
        self.result["complete"] = True
        self.result["candidate_gate"] = "pass" if all(row.get("status") in ("pass", "success") for row in self.rows if row["version"] == "after") else "failed"
        self.report()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--after-sha", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--import-repetitions", type=int, default=3)
    args = parser.parse_args()
    if sha256(args.before) != BASELINE_SHA or sha256(args.after) != args.after_sha:
        raise SystemExit("Immutable APK identity check failed")
    suite = Suite(args)
    try:
        suite.run()
    finally:
        suite.device.stop()
        suite.report()
    if suite.result.get("candidate_gate") != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
