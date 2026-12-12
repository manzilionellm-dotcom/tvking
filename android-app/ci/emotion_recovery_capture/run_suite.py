#!/usr/bin/env python3
"""Réessai d'import du candidat exact ; OCR local pendant le transfert.

Aucun changement APK et aucune statistique nouvelle. Les assertions métier
du scénario initial sont conservées. Pendant le téléchargement animé, on
observe exclusivement les pixels du bandeau : UIAutomator exige un écran
inactif et ne doit pas servir de détecteur de progression continue.
"""

import csv
import io
import re
import subprocess
import time

from PIL import Image, ImageOps

import core_suite


class RecoverySuite(core_suite.Suite):
    def __init__(self, args):
        super().__init__(args)
        self.stages = []
        self.current_stage = None
        self.tree_retries = []
        original_tree = self.device.tree

        def fresh_tree():
            # original_tree supprime le XML avant CHAQUE dump. Aucun arbre
            # précédent n'est renvoyé quand Android refuse une capture fraîche.
            for attempt in range(1, 4):
                try:
                    return original_tree()
                except core_suite.QAError as error:
                    transient = str(error) in (
                        "fresh_ui_tree_unavailable", "invalid_ui_tree", "adb_operation_timeout")
                    if not transient or attempt == 3:
                        raise
                    self.tree_retries.append({"stage": self.current_stage,
                        "attempt": attempt, "reason": str(error), "stale_tree_used": False})
                    self.report()
                    time.sleep(.4 * attempt)
            raise core_suite.QAError("fresh_ui_tree_unavailable")

        self.device.tree = fresh_tree

    def report(self):
        self.result["scope"] = "Single exact candidate import recovery; no before/after comparison or performance series"
        self.result["timing_usage"] = "One retry-to-banner observation only; never the initial form connection latency"
        self.result["current_stage"] = getattr(self, "current_stage", None)
        self.result["stages"] = getattr(self, "stages", [])
        self.result["fresh_tree_retries"] = getattr(self, "tree_retries", [])
        core_suite.write_json(self.out / "recovery-results.json", self.result)
        lines = ["# Emotion TV — réessai d'import ciblé", "",
                 "Profil : **" + self.args.profile + "**, émulateur uniquement.", "",
                 "Même APK candidat. Un parcours de récupération ; aucune nouvelle série statistique.", "",
                 "| Scénario | Verdict |", "|---|---|"]
        for row in self.rows:
            lines.append("| " + row["scenario"] + " | " + row["status"] + " |")
        lines += ["", "Étape courante : `" + str(getattr(self, "current_stage", None)) + "`.",
                  "La progression est lue par OCR local du bandeau seulement ; aucun texte OCR brut ni formulaire exporté.",
                  "La mesure isolée concerne le bouton Réessayer, pas le formulaire initial.",
                  "France 2 et appareils physiques non vérifiés."]
        (self.out / "decision.md").write_text("\n".join(lines) + "\n")

    def stage(self, name):
        if self.stages and self.stages[-1]["status"] == "running":
            self.stages[-1]["status"] = "completed"
        self.current_stage = name
        self.stages.append({"stage": name, "status": "running"})
        self.report()
        print(core_suite.json.dumps({"recovery_stage": name, "profile": self.args.profile}), flush=True)

    def safe_error_tree(self, failure_labels, edit_labels):
        tree = self.device.wait(failure_labels, timeout=70)
        if any(node.get("class") == "android.widget.EditText" or
               re.search(r"https?://", self.device.text(node)) for node in tree.iter("node")):
            raise core_suite.QAError("source_form_not_closed_no_recording_allowed")
        if not self.device.matches(tree, core_suite.RETRY) or not self.device.matches(tree, edit_labels):
            raise core_suite.QAError("failed_import_retry_or_edit_missing")
        return tree

    def banner_region(self, tree, failure_labels, edit_labels):
        raw, _, _ = self.device.screenshot()
        width, height = Image.open(io.BytesIO(raw)).size
        labels = (failure_labels, core_suite.RETRY, edit_labels)
        boxes = [self.device.bounds(self.device.matches(tree, aliases)[0]) for aliases in labels]
        # Déterminé depuis les vrais contrôles de la bannière d'erreur sûre,
        # pas depuis « Connecting » du petit lecteur situé plus haut.
        first_y = min(box[1] for box in boxes)
        if first_y < height * .60:
            raise core_suite.QAError("import_banner_not_in_lower_screen_region")
        top = max(round(height * .60), first_y - round(height * .07))
        return (0, top, width, height)

    @staticmethod
    def quantities_and_label(crop):
        # OCR en mémoire uniquement. PNG original conservé séparément pour
        # relecture humaine ; ni TSV ni texte reconnus n'atteignent les logs.
        prepared = ImageOps.autocontrast(ImageOps.invert(ImageOps.grayscale(crop)))
        prepared = prepared.resize((prepared.width * 2, prepared.height * 2))
        encoded = io.BytesIO()
        prepared.save(encoded, format="PNG")
        observed_values = []
        label = False
        for mode in (6, 11):
            try:
                result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng+fra",
                    "--psm", str(mode), "tsv"], input=encoded.getvalue(), capture_output=True, timeout=12)
            except subprocess.TimeoutExpired:
                raise core_suite.QAError("local_banner_ocr_timeout") from None
            if result.returncode:
                raise core_suite.QAError("local_banner_ocr_failed")
            words = []
            for row in csv.DictReader(io.StringIO(result.stdout.decode(errors="replace")), delimiter="\t"):
                try:
                    if float(row.get("conf", "-1")) >= 25 and row.get("text", "").strip():
                        words.append(row["text"].strip())
                except ValueError:
                    continue
            text = " ".join(words)
            normalized = core_suite.norm(text)
            label = label or any(token in normalized for token in (
                "telechargement", "downloading", "analyse des chaines", "analyzing channels",
                "enregistrement de la liste", "saving playlist"))
            for match in re.finditer(r"(\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?)\s*(Ko|Mo|KB|MB)\b", text, re.I):
                compact = re.sub(r"[ \u00a0\u202f]", "", match[1])
                if match[2].lower() in ("ko", "kb"):
                    # L'app affiche les Ko/KB en entier (#,##0). Une virgule
                    # anglaise dans « 1,005 KB » sépare donc les milliers.
                    amount = float(compact.replace(",", "").replace(".", ""))
                    observed_values.append(amount * 1024)
                else:
                    observed_values.append(float(compact.replace(",", ".")) * 1024 * 1024)
            if label and observed_values:
                break
        return sorted(set(observed_values)), label

    def observe_banner_transfer(self, region, action, expected_bytes, before_state):
        samples = []
        origin = time.monotonic_ns()
        action()
        input_finished = time.monotonic_ns()
        first_label = None
        deadline = time.monotonic() + 150
        complete = False
        while time.monotonic() < deadline:
            raw, capture_start, capture_end = self.device.screenshot()
            picture = Image.open(io.BytesIO(raw)).convert("RGB")
            if picture.width != region[2] or picture.height != region[3]:
                raise core_suite.QAError("screen_geometry_changed_during_retry")
            crop = picture.crop(region)
            values, label = self.quantities_and_label(crop)
            state = self.state()
            transferred = state["playlist_bytes_sent"] - before_state["playlist_bytes_sent"]
            # Le nombre est arrondi par l'app ; une tolérance de 64 KiB
            # couvre l'affichage à 0,1 Mo. Une quantité OCR impossible n'est
            # jamais utilisée pour prouver une progression.
            plausible = [value for value in values if 0 <= value <= min(expected_bytes, transferred) + 65536]
            amount = max(plausible) if plausible else None
            elapsed = round((capture_end - origin) / 1e6, 3)
            if label and first_label is None:
                first_label = elapsed
            sample = {"capture_start_ms": round((capture_start - origin) / 1e6, 3),
                      "capture_end_ms": elapsed, "ocr_progress_label_detected": label,
                      "ui_bytes_estimate": amount, "server_bytes_sent": transferred,
                      "numeric_candidates_rejected": len(values) - len(plausible)}
            samples.append(sample)
            if label and amount is not None:
                filename = f"retry-banner-{len(samples):03d}.png"
                crop.save(self.out / filename)
                sample["banner_image"] = filename
            core_suite.write_json(self.out / "recovery-banner-samples.json", samples)
            if (state["playlist_responses_complete"] > before_state["playlist_responses_complete"]
                    and transferred >= expected_bytes):
                complete = True
                break
            time.sleep(.25)
        numeric = [sample["ui_bytes_estimate"] for sample in samples
                   if sample["ocr_progress_label_detected"] and sample["ui_bytes_estimate"] is not None]
        ui_increases = sum(right > left for left, right in zip(numeric, numeric[1:]))
        server_increases = sum(right["server_bytes_sent"] > left["server_bytes_sent"]
                               for left, right in zip(samples, samples[1:]))
        result = {"transmission_complete_observed": complete, "expected_source_bytes": expected_bytes,
                  "server_bytes_sent": samples[-1]["server_bytes_sent"] if samples else 0,
                  "numeric_ui_increases": ui_increases, "server_byte_increases": server_increases,
                  "numeric_ui_progress_increased": ui_increases >= 2,
                  "actual_server_bytes_increased": server_increases >= 2,
                  "retry_OK_to_banner_feedback_observed_upper_ms": first_label,
                  "retry_input_command_ms": round((input_finished - origin) / 1e6, 3),
                  "input_kind": "D-pad OK" if self.args.profile == "tv" else "touch",
                  "measurement_scope": "One retry only; lower import banner OCR, capture timestamps; not the initial form connection latency",
                  "ocr_raw_text_exported": False}
        self.result["recovery_observations"].update(result)
        self.report()
        if not complete:
            raise core_suite.QAError("retry_transmission_not_completed")
        return result

    def exact_recovery_group(self, tree):
        for node in tree.iter("node"):
            if not self.device.bounds(node):
                continue
            for text in self.device.text(node).splitlines():
                if re.fullmatch(r"aa recovery import\s*·\s*25000", core_suite.norm(text.strip())):
                    return text.strip()
        return None

    def wait_finished_import_ui(self, region):
        # READY est émis avant activation. Le bouton Fermer/Close du bandeau
        # n'existe qu'après task.running=false et sans erreur : exiger les
        # deux dans UN arbre frais fournit la fin de tâche observable.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            tree = self.device.tree()
            ready = [node for node in self.device.matches(tree, core_suite.READY)
                     if self.device.bounds(node)[1] >= region[1]]
            close = [node for node in self.device.matches(tree, ("Close", "Fermer"))
                     if self.device.bounds(node)[1] >= region[1]]
            if ready and close:
                return tree, close
            time.sleep(.3)
        raise core_suite.QAError("import_task_finish_ready_and_close_not_observed")

    def reveal_recovery_group(self):
        # Les groupes sont ordonnés par insertion, pas alphabétiquement.
        # Révéler réellement le groupe ajouté après les groupes des 3 000
        # anciennes entrées ; aucun repli sur une chaîne simplement visible.
        tree = self.device.tree()
        group = self.exact_recovery_group(tree)
        if group:
            return group
        if self.args.profile == "tv":
            anchors = []
            for node in tree.iter("node"):
                if not self.device.bounds(node):
                    continue
                for text in self.device.text(node).splitlines():
                    if re.fullmatch(r"(?:toutes les chaines|all channels|favoris|favorites|emotion witness|qa recovery|qa group \d+)\s*·\s*\d+", core_suite.norm(text.strip())):
                        anchors.append((self.device.bounds(node)[1], text.strip()))
            if not anchors:
                raise core_suite.QAError("group_navigation_anchor_unavailable")
            self.device.choose((min(anchors)[1],), activate=False)
        for attempt in range(70):
            tree = self.device.tree()
            group = self.exact_recovery_group(tree)
            if group:
                self.result["recovery_observations"]["group_reveal_steps"] = attempt
                return group
            panels = self.device.matches(tree, ("Panneau des groupes",))
            if not panels:
                raise core_suite.QAError("group_panel_not_visible")
            box = self.device.bounds(panels[0])
            if self.args.profile == "tv":
                focused = [n for n in tree.iter("node") if n.get("focused") == "true" and self.device.bounds(n)]
                if not focused or not (box[0] <= self.device.center(self.device.bounds(focused[-1]))[0] <= box[2]):
                    raise core_suite.QAError("group_dpad_focus_left_group_panel")
                self.device.key("KEYCODE_DPAD_DOWN")
            else:
                x = (box[0] + box[2]) // 2
                self.device.shell("input", "swipe", str(x), str(box[3] - 25), str(x), str(box[1] + 45), "350")
            time.sleep(.15)
        raise core_suite.QAError("recovered_import_group_25000_not_revealed")

    def verify_selected_group(self, label):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            tree = self.device.tree()
            matches = self.device.matches(tree, (label,))
            if any(node.get("selected") == "true" for node in matches):
                return {"group_name": "AA Recovery Import", "count": 25000, "selected": True}
            time.sleep(.2)
        raise core_suite.QAError("recovery_group_not_actually_selected")

    def recovery(self):
        result = {"outside_benchmark": True, "previous_count": 3000}
        self.result["recovery_observations"] = result
        failure_labels = ("Échec de l’import", "Échec de l'import", "Import failed")
        edit_labels = ("Modifier le lien", "Edit the link")
        handle = None
        try:
            self.stage("install_exact_candidate")
            self.install("after")
            self.stage("prepare_valid_3000_list")
            initial = self.import_list(3000, "ts", "recovery-initial-3000")
            result["initial_setup_touch_fallback"] = initial.get("setup_touch_fallback", False)
            self.stage("verify_initial_3000_count")
            if not self.device.catalogue_summary(3000)["entire_catalogue_count_verified"]:
                raise core_suite.QAError("recovery_initial_3000_catalogue_not_verified")
            self.control(playlist_offline=True)
            failures_before = self.state()["playlist_failures"]
            self.stage("submit_new_source_while_server_503")
            self.prepare_import("recovery-25000", "ts", existing=True)()
            self.stage("wait_first_real_503_error")
            self.safe_error_tree(failure_labels, edit_labels)
            if self.state()["playlist_failures"] <= failures_before:
                raise core_suite.QAError("real_import_503_not_observed")
            self.stage("verify_previous_3000_and_real_selection")
            if not self.device.catalogue_summary(3000)["entire_catalogue_count_verified"]:
                raise core_suite.QAError("valid_catalogue_lost_after_failed_import")
            self.device.group()
            self.device.choose((self.device.channel("QA Witness A"),), activate=False)
            result["old_selection_preserved_and_usable"] = self.wait_selection("QA Witness A")
            self.image_safe("recovery-old-3000-selection-kept")
            self.stage("open_preserved_source_form")
            self.device.choose(edit_labels)
            tree = self.device.wait(("M3U URL", "URL M3U"))
            kept = any("playlist-recovery-25000-ts.m3u" in self.device.text(node) for node in tree.iter("node"))
            if not kept:
                raise core_suite.QAError("failed_import_source_not_preserved")
            result["source_kept_in_edit_form"] = True
            self.stage("submit_second_real_503")
            if self.args.profile == "tv":
                self.device.choose(core_suite.LOAD, activate=False)
                second_failures_before = self.state()["playlist_failures"]
                self.device.key("KEYCODE_DPAD_CENTER")
            else:
                second_failures_before = self.state()["playlist_failures"]
                self.device.choose(core_suite.LOAD)
            self.stage("verify_second_form_closed_and_safe_error")
            tree = self.safe_error_tree(failure_labels, edit_labels)
            result["real_503_responses"] = self.state()["playlist_failures"] - failures_before
            result["new_503_responses_after_second_submission"] = self.state()["playlist_failures"] - second_failures_before
            if result["new_503_responses_after_second_submission"] <= 0:
                raise core_suite.QAError("edited_source_did_not_retry_real_503")
            region = self.banner_region(tree, failure_labels, edit_labels)
            result["banner_region"] = list(region)
            self.stage("focus_retry_without_activating")
            if self.args.profile == "tv":
                self.device.choose(core_suite.RETRY, activate=False)
                tree = self.safe_error_tree(failure_labels, edit_labels)
                retry_nodes = [node for node in self.device.matches(tree, core_suite.RETRY)
                               if self.device.bounds(node)[1] >= region[1]]
                if not any(node.get("focused") == "true" for node in retry_nodes):
                    raise core_suite.QAError("retry_banner_not_focused_by_dpad")
                action = lambda: self.device.key("KEYCODE_DPAD_CENTER")
            else:
                tree = self.safe_error_tree(failure_labels, edit_labels)
                retry_nodes = [node for node in self.device.matches(tree, core_suite.RETRY)
                               if self.device.bounds(node)[1] >= region[1]]
                if not retry_nodes:
                    raise core_suite.QAError("retry_banner_button_unavailable")
                center = self.device.center(self.device.bounds(retry_nodes[0]))
                action = lambda: self.device.tap(*center)
            # Aucun geste à venir n'ouvre un formulaire. La vidéo commence
            # uniquement après la vérification fraîche ci-dessus.
            result["recording_started_after_safe_closed_form_check"] = True
            self.image_safe("recovery-safe-error-before-recording")
            self.control(playlist_chunk_delay=.07)
            before_state = self.state()
            expected_bytes = (self.media / "playlist-recovery-25000-ts.m3u").stat().st_size
            self.stage("record_retry_and_ocr_banner_without_ui_dumps")
            handle = self.record_start("recovery-retry-and-progress")
            transfer = self.observe_banner_transfer(region, action, expected_bytes, before_state)
            result["retry_video"] = self.record_stop(handle)
            handle = None
            self.stage("transmission_finished_wait_fresh_ready_and_close")
            tree, close = self.wait_finished_import_ui(region)
            result["task_finished_ready_and_close_in_same_fresh_tree"] = True
            self.device.choose((self.device.text(close[0]).splitlines()[0],))
            self.stage("reveal_exact_25000_group_after_transmission")
            label = self.reveal_recovery_group()
            self.stage("select_and_verify_actual_recovery_group")
            self.device.choose((label,))
            result["new_group"] = self.verify_selected_group(label)
            self.stage("select_and_verify_real_new_channel")
            deadline = time.monotonic() + 35
            channel = None
            while time.monotonic() < deadline:
                try:
                    channel = self.device.channel("QA Recovery 00001")
                    break
                except core_suite.QAError:
                    time.sleep(.2)
            if channel is None:
                raise core_suite.QAError("new_recovery_channel_not_visible")
            self.device.choose((channel,), activate=False)
            result["new_selection_usable"] = self.wait_selection("QA Recovery 00001")
            result["group_still_selected_after_channel"] = self.verify_selected_group(label)
            self.image_safe("recovery-25000-group-selected-channel-usable")
            self.stage("completed_recovery_checks")
            result["retry_navigation"] = "D-pad/OK" if self.args.profile == "tv" else "touch"
            result["status"] = "pass" if (transfer["numeric_ui_progress_increased"]
                                          and transfer["actual_server_bytes_increased"]) else "failed"
            result["failure"] = None if result["status"] == "pass" else "ocr_numeric_progress_not_proven"
            return result
        finally:
            if handle is not None:
                try:
                    result["retry_video"] = self.record_stop(handle)
                except Exception:
                    result["retry_video_stop_failed"] = True
            self.control()
            self.report()

    def run(self):
        self.not_executed.extend(["baseline_execution_in_this_recovery_job", "performance_statistics_in_this_recovery_job"])
        row = self.case("after", "import-recovery-with-banner-ocr", self.recovery)
        if self.stages:
            self.stages[-1]["status"] = "completed" if row["status"] == "pass" else "failed"
        self.result["complete"] = True
        self.result["candidate_gate"] = "pass" if row["status"] == "pass" else "failed"
        self.report()


if __name__ == "__main__":
    core_suite.Suite = RecoverySuite
    core_suite.main()
