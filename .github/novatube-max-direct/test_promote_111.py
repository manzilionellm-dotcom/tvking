"""Simulation locale du publisher : aucun réseau, aucune API, aucun APK exécuté."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

SOURCE = Path(__file__).with_name("promote-111.py").resolve()
OLD = b"simulated signed APK 1.0.9"
NEW = b"simulated signed APK 1.0.11"
OLD_SHA = hashlib.sha256(OLD).hexdigest()
NEW_SHA = hashlib.sha256(NEW).hexdigest()


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(temporary.name)
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "example/repo", "FINAL_SHA": NEW_SHA}):
            spec = importlib.util.spec_from_file_location("publisher_under_test", SOURCE)
            self.p = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.p)
        self.p.PREVIOUS_SHA = OLD_SHA
        self.p.PROPAGATION_TIMEOUT = 15
        self.p.RETRY_DELAYS = (2, 3, 4)
        self.now = 0
        self.p.PUBLISH_DEADLINE = 600
        self.p.HARD_DEADLINE = 1020
        self.p.ACTIVE_DEADLINE = 600
        self.original_gh = self.p.gh
        self.mode = "normal"
        self.stale_count = 0
        self.calls = []
        self.mutations = []
        p = self.p
        self.data = {
            p.STABLE: self.entry(1, p.STABLE, OLD_SHA),
            p.ARCHIVE: self.entry(2, p.ARCHIVE, OLD_SHA),
            p.VERSION: self.entry(3, p.VERSION, NEW_SHA),
            p.STAGED: self.entry(4, p.STAGED, NEW_SHA),
        }
        Path("signed.apk").write_bytes(NEW)
        for target, replacement in (
            ("assets", lambda: copy.deepcopy(self.data)),
            ("gh", self.fake_gh),
        ):
            active = patch.object(p, target, replacement)
            active.start()
            self.addCleanup(active.stop)
        for target, replacement in (
            (p.subprocess, ("run", self.fake_curl)),
            (p.time, ("monotonic", lambda: self.now)),
            (p.time, ("sleep", self.sleep)),
        ):
            active = patch.object(target, replacement[0], replacement[1])
            active.start()
            self.addCleanup(active.stop)

    def entry(self, identifier, name, sha):
        # Volontairement périmée : aucun téléchargement ne doit utiliser ceci.
        return {"id": identifier, "name": name, "state": "uploaded",
                "digest": "sha256:" + sha,
                "browser_download_url": "https://wrong.example/stale.apk?token=DO_NOT_USE"}

    def sleep(self, delay):
        self.now += delay

    def fake_gh(self, *args):
        if self.now >= self.p.ACTIVE_DEADLINE:
            raise RuntimeError("Budget des opérations GitHub épuisé.")
        if args[:2] == ("release", "upload"):
            source = Path(args[3])
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            identifier = max(e["id"] for e in self.data.values()) + 1
            self.data[source.name] = self.entry(identifier, source.name, digest)
            self.mutations.append(("upload", source.name))
            return ""
        self.assertEqual(args[:2], ("api", "--method"))
        identifier = int(args[3].rsplit("/", 1)[1])
        name = next(name for name, e in self.data.items() if e["id"] == identifier)
        if args[2] == "PATCH":
            destination = args[5].split("=", 1)[1]
            self.assertNotIn(destination, self.data)
            entry = self.data.pop(name)
            entry["name"] = destination
            self.data[destination] = entry
            self.mutations.append(("rename", name, destination))
            if self.mode == "api_deadline_after_rename" and destination == self.p.ROLLBACK:
                self.now = self.p.ACTIVE_DEADLINE + 0.1
        elif args[2] == "DELETE":
            self.data.pop(name)
            self.mutations.append(("delete", name))
        else:
            self.fail("Mutation inattendue")
        return ""

    def fake_curl(self, command, **kwargs):
        self.assertEqual(command[:2], ["curl", "--disable"])
        self.assertNotIn("--header", command)
        self.assertNotIn("-H", command)
        self.assertNotIn("--user", command)
        url = command[-1]
        parsed = urlsplit(url)
        self.assertEqual(parsed.query, "")
        self.assertEqual(parsed.fragment, "")
        short = url == self.p.SHORT_URL
        name = self.p.STABLE if short else unquote(parsed.path.rsplit("/", 1)[1])
        if not short:
            self.assertEqual(url, self.p.canonical_url(name))
        desired = self.data[name]["digest"].removeprefix("sha256:")
        payload = NEW if desired == NEW_SHA else OLD
        status, returncode = 200, 0
        if desired == NEW_SHA and name == self.p.STABLE:
            if self.mode == "canonical_never" and not short:
                payload = OLD
            elif self.mode == "short_never" and short:
                payload = OLD
            elif self.mode == "temporary" and not short and self.stale_count < 2:
                self.stale_count += 1
                payload = OLD
        if self.mode == "unexpected":
            payload = b"not an expected signed APK"
        if self.mode == "short_http_failure" and short:
            payload, status, returncode = b"", 503, 22
        self.now += min(1, float(command[command.index("--max-time") + 1]))
        Path(command[command.index("--output") + 1]).write_bytes(payload)
        self.calls.append(("short" if short else name, hashlib.sha256(payload).hexdigest()))
        output = (
            "HTTP/2 302\nDate: Thu, 10 Dec 2026 19:00:00 GMT\nAge: 30\n"
            "Cache-Control: public, max-age=60\nX-Cache: HIT\n"
            "Location: https://release-assets.example/blob?sig=PRIVATE_SIGNATURE\n\n"
            f"HTTP/2 {status}\nContent-Type: application/octet-stream\n\n"
            f"NOVATUBE_HTTP_CODE:{status}\n"
        )
        return subprocess.CompletedProcess(command, returncode, output, "private stderr is not printed")

    def diagnostics(self):
        return [json.loads(line) for line in
                (self.p.WORK / "download-diagnostics.jsonl").read_text().splitlines()]

    def assert_preserved_versions(self):
        self.assertEqual(self.data[self.p.ARCHIVE]["digest"], "sha256:" + OLD_SHA)
        self.assertEqual(self.data[self.p.VERSION]["digest"], "sha256:" + NEW_SHA)

    def test_temporary_old_content_then_new_and_filtered_diagnostics(self):
        self.mode = "temporary"
        result = self.p.promote()
        self.assertEqual(result, self.p.canonical_url(self.p.STABLE))
        self.assertEqual(self.stale_count, 2)
        self.assertEqual(self.data[self.p.STABLE]["digest"], "sha256:" + NEW_SHA)
        self.assertNotIn(self.p.ROLLBACK, self.data)
        self.assertEqual(self.calls[-3:], [
            (self.p.STABLE, NEW_SHA), ("short", NEW_SHA), (self.p.STABLE, NEW_SHA)])
        self.assertEqual(self.mutations[-1], ("delete", self.p.ROLLBACK))
        self.assert_preserved_versions()
        log = (self.p.WORK / "download-diagnostics.jsonl").read_text()
        self.assertNotIn("PRIVATE_SIGNATURE", log)
        self.assertNotIn("Location", log)
        self.assertNotIn("https://", log)
        self.assertTrue(any(row["received_sha256"] == OLD_SHA and
                            row["phase"] == "promotion-canonical" for row in self.diagnostics()))
        self.assertTrue(any(r["headers"].get("age") == "30"
                            for row in self.diagnostics() for r in row["responses"]))
        self.assertFalse([path for path in self.p.WORK.glob("download-*") if path.is_dir()])

    def test_canonical_timeout_restores_previous_and_keeps_staging(self):
        self.mode = "canonical_never"
        with self.assertRaisesRegex(RuntimeError, "promotion-canonical: délai"):
            self.p.promote()
        self.assertEqual(self.data[self.p.STABLE]["digest"], "sha256:" + OLD_SHA)
        self.assertEqual(self.data[self.p.STAGED]["digest"], "sha256:" + NEW_SHA)
        self.assertEqual(self.calls[-3:], [
            (self.p.STABLE, OLD_SHA), ("short", OLD_SHA), (self.p.STABLE, OLD_SHA)])
        self.assertFalse(any(action[0] == "delete" for action in self.mutations))
        self.assert_preserved_versions()
        elapsed = [r["elapsed_seconds"] for r in self.diagnostics()
                   if r["phase"] == "promotion-canonical"]
        self.assertLessEqual(max(elapsed), self.p.PROPAGATION_TIMEOUT)

    def test_short_url_failure_is_inside_transaction_and_rolls_back(self):
        self.mode = "short_never"
        with self.assertRaisesRegex(RuntimeError, "promotion-downloader: délai"):
            self.p.promote()
        self.assertEqual(self.data[self.p.STABLE]["digest"], "sha256:" + OLD_SHA)
        self.assertEqual(self.data[self.p.STAGED]["digest"], "sha256:" + NEW_SHA)
        self.assertFalse(any(action[0] == "delete" for action in self.mutations))
        self.assert_preserved_versions()

    def test_rollback_verification_error_does_not_hide_original_failure(self):
        self.mode = "short_http_failure"
        with self.assertRaisesRegex(RuntimeError, "restauration publique non vérifiée") as caught:
            self.p.promote()
        self.assertIn("promotion-downloader", str(caught.exception))
        self.assertIn("rollback-downloader", str(caught.exception))
        self.assertIsNotNone(caught.exception.__cause__)
        self.assertEqual(self.data[self.p.STABLE]["digest"], "sha256:" + OLD_SHA)
        self.assert_preserved_versions()

    def test_already_promoted_is_idempotent_and_still_checks_public_bytes(self):
        self.data[self.p.STABLE] = self.entry(4, self.p.STABLE, NEW_SHA)
        self.data.pop(self.p.STAGED)
        self.assertEqual(self.p.promote(), self.p.canonical_url(self.p.STABLE))
        self.assertEqual(self.mutations, [])
        self.assertEqual(self.calls[-3:], [
            (self.p.STABLE, NEW_SHA), ("short", NEW_SHA), (self.p.STABLE, NEW_SHA)])

    def test_unknown_alias_is_refused_before_mutation_or_download(self):
        self.data[self.p.STABLE]["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(RuntimeError, "autre version"):
            self.p.promote()
        self.assertEqual(self.mutations, [])
        self.assertEqual(self.calls, [])

    def test_complete_unknown_payload_is_never_accepted_from_api_digest(self):
        self.mode = "unexpected"
        with self.assertRaisesRegex(RuntimeError, "SHA public inattendu"):
            self.p.verify_download(self.data[self.p.VERSION], NEW_SHA, expected_name=self.p.VERSION)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.mutations, [])

    def test_missing_numbered_archive_is_created_and_preserved(self):
        self.data.pop(self.p.ARCHIVE)
        self.p.promote()
        self.assertIn(("upload", self.p.ARCHIVE), self.mutations)
        self.assert_preserved_versions()

    def test_api_deadline_after_first_rename_keeps_rollback_budget(self):
        self.mode = "api_deadline_after_rename"
        with self.assertRaisesRegex(RuntimeError, "Budget des opérations GitHub épuisé"):
            self.p.promote()
        self.assertEqual(self.data[self.p.STABLE]["digest"], "sha256:" + OLD_SHA)
        self.assertEqual(self.data[self.p.STAGED]["digest"], "sha256:" + NEW_SHA)
        self.assertEqual(self.calls[-3:], [
            (self.p.STABLE, OLD_SHA), ("short", OLD_SHA), (self.p.STABLE, OLD_SHA)])
        self.assertLess(self.now, self.p.HARD_DEADLINE)
        self.assertFalse(any(action[0] == "delete" for action in self.mutations))
        self.assert_preserved_versions()

    def test_real_gh_wrapper_limits_subprocess_and_refuses_expired_budget(self):
        self.p.ACTIVE_DEADLINE = 8
        with patch.object(self.p.subprocess, "check_output", return_value="bounded") as call:
            self.assertEqual(self.original_gh("api", "repos/example/repo"), "bounded")
            self.assertEqual(call.call_args.kwargs["timeout"], 8)
            self.now = 9
            with self.assertRaisesRegex(RuntimeError, "Budget des opérations GitHub épuisé"):
                self.original_gh("api", "repos/example/repo")
            self.assertEqual(call.call_count, 1)

    def test_job_preparation_consumes_the_budget_before_script_start(self):
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "example/repo", "FINAL_SHA": NEW_SHA,
                                     "NOVATUBE_JOB_STARTED_EPOCH": "1000"}), \
                patch.object(self.p.time, "time", return_value=1300), \
                patch.object(self.p.time, "monotonic", return_value=50):
            spec = importlib.util.spec_from_file_location("publisher_after_preparation", SOURCE)
            delayed = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(delayed)
        self.assertEqual(delayed.JOB_ELAPSED, 300)
        self.assertEqual(delayed.PUBLISH_DEADLINE - delayed.SCRIPT_STARTED, 600)
        self.assertEqual(delayed.HARD_DEADLINE - delayed.SCRIPT_STARTED, 1020)


if __name__ == "__main__":
    unittest.main(verbosity=2)
