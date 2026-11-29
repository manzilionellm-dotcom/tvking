import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from catalog_gate import expected_cases, validate


class CatalogueGateTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.file = Path(scratch.name) / "catalog-ui.jsonl"
        self.identity = {"task": "installed", "package": "test.package", "sha256": "9" * 64}
        self.rows = [self.identity]
        for mode, count, repeat in sorted(expected_cases("xtream-5000")):
            self.rows.append({
                "task": "import", "mode": mode, "count": count, "repeat": repeat,
                "outcome": "ok", "stage": "complete", "provider_bytes": 4096,
                "xtream_auth_accepted": True, "source_start_ms": 5, "provider_response_ms": 0,
                "full_count_visible_in_sqlite_ms": 165, "first_selectable_ms": 220,
                "restart_selectable_ms": 110,
                "android_download": {"trial": f"{mode}{count}r{repeat}", "download_us": 200,
                                     "bytes": 4096},
            })

    def check(self, selection="xtream-5000"):
        self.file.write_text("".join(json.dumps(row) + "\n" for row in self.rows))
        return validate(self.file, "test.package", "9" * 64, selection, True)

    def test_complete_filtered_matrix(self):
        self.assertEqual(self.check(), {"expected": 2, "passed": 2, "failures": []})
        self.assertEqual(len(expected_cases(None)), 8)

    def test_missing_or_repeated_trial_cannot_pass(self):
        self.rows[2] = self.rows[1].copy()
        self.assertEqual(self.check()["passed"], 0)

    def test_failed_trial_and_missing_observations(self):
        self.rows[1].update(outcome="failed", stage="provider-request")
        self.rows[2].update(first_selectable_ms=None)
        self.assertEqual(self.check()["passed"], 0)

    def test_wrong_fixture_or_auth_cannot_pass(self):
        self.rows[1]["android_download"]["trial"] = "stale"
        self.rows[2]["xtream_auth_accepted"] = False
        self.assertEqual(self.check()["passed"], 0)

    def test_unexpected_package_or_trial_is_rejected(self):
        with self.assertRaises(ValueError):
            self.check("m3u")
        self.identity["package"] = "other.package"
        with self.assertRaises(ValueError):
            self.check()
