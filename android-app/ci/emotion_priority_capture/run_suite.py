#!/usr/bin/env python3
"""Capture prioritaire du même candidat ; aucun nouveau benchmark ni APK.

Le workflow copie le banc immuable dans RUNNER_TEMP et renomme sa suite
originale core_suite.py. Seul l'ordre des scénarios exécutés change : les
assertions, les contrôles d'identité et les méthodes de navigation restent
ceux de la qualification complète, qui continue indépendamment.
"""

import json

import core_suite


class PrioritySuite(core_suite.Suite):
    def report(self):
        # Pas de médiane/P95 tirée d'un parcours isolé. Les observations
        # brutes restent disponibles comme diagnostics de qualification.
        self.result["scope"] = "Single exact candidate TS preview journey; no before/after benchmark"
        self.result["timing_usage"] = "Diagnostic observations only; no new performance statistics"
        self.result["priority_capture"] = True
        core_suite.write_json(self.out / "priority-results.json", self.result)
        lines = ["# Emotion TV — capture prioritaire", "",
                 "Profil : **" + self.args.profile + "**, émulateur uniquement.", "",
                 "Même candidat APK, sans reconstruction. Un seul parcours de qualification TS ; aucune nouvelle statistique de performance.", "",
                 "| Scénario | Verdict |", "|---|---|"]
        for row in self.rows:
            lines.append("| " + row["scenario"] + " | " + row["status"] + " |")
        lines += ["", "Le résultat complet du benchmark initial demeure indépendant.",
                  "France 2 non vérifiée. Aucun appareil physique. Aucun APK tiers.",
                  "Une vidéo ou un fichier présent ne suffit pas à valider un parcours : relire ses images et les assertions."]
        (self.out / "decision.md").write_text("\n".join(lines) + "\n")

    def snapshot(self, stage):
        # Ne jamais capturer un formulaire source : image_safe conserve le
        # garde existant (EditText ou URL visible => aucun export d'image).
        record = {"stage": stage, "after_existing_case_recovery_if_failed": True}
        try:
            name = "priority-" + stage
            self.image_safe(name)
            record.update(status="captured", image=name + ".png")
        except core_suite.QAError as error:
            record.update(status="not_captured", reason=str(error))
        except Exception as error:
            record.update(status="not_captured", reason=type(error).__name__)
        self.result.setdefault("safe_state_captures", []).append(record)
        self.report()

    def finish(self):
        self.result["complete"] = True
        self.result["candidate_gate"] = "pass" if all(
            row.get("status") in ("pass", "success") for row in self.rows
            if row["version"] == "after") else "failed"
        self.report()

    def run(self):
        self.not_executed.extend([
            "baseline_execution_in_this_priority_job",
            "repeated_performance_trials_in_this_priority_job",
            "hls_in_this_priority_job",
            "large_imports_in_this_priority_job",
            "error_retry_race_sleep_in_this_priority_job",
        ])
        installed = self.case("after", "install-ts", lambda: self.install("after"))
        if installed["status"] != "pass":
            self.not_executed.append("priority_playback_exact_install_failed")
            self.finish()
            return
        self.case("after", "startup", lambda: self.startup("after"))
        self.snapshot("after-startup")
        imported = self.case("after", "setup-ts", lambda: self.import_list(5, "ts", "after-setup-ts"))
        self.snapshot("after-setup")
        # Identique au garde du banc complet : un setup partiel permet de
        # collecter la vidéo mais ne rend jamais le verdict global réussi.
        if imported["status"] not in ("pass", "partial"):
            self.not_executed.append("priority_preview_fullscreen_return_setup_failed")
            self.finish()
            return
        self.case("after", "preview-fullscreen-return-ts", lambda: self.demo("after", "ts"))
        self.snapshot("after-preview-journey")
        self.finish()


if __name__ == "__main__":
    # main() conserve les vérifications SHA, le stop final, l'export et le
    # code d'échec. Aucune assertion du candidat n'est remplacée.
    core_suite.Suite = PrioritySuite
    core_suite.main()
