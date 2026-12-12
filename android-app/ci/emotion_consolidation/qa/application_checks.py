#!/usr/bin/env python3
"""UI checks on the already installed Emotion review candidate after preview QA.

Only an ephemeral Android emulator and the existing three-channel witness
catalogue are accepted. This script neither installs/clears an app nor imports
another source. It uses Device's touch/D-pad navigation and records UI assertions
with screenshots. These checks do not prove video playback, physical-device
compatibility, large imports, a Play installation, or production readiness.
"""

import argparse
import copy
import hashlib
import json
import re
import time
from pathlib import Path

from playback_benchmark import Device, PACKAGE, QAError, norm, sha256
from witness_server import write_json

CHANNELS = ("Chaînes", "Channels")
HOME = ("Accueil", "Home")
MOVIES = ("Films", "Movies")
SERIES = ("Séries", "Series", "TV Series")
SEARCH = ("Recherche", "Rechercher", "Search")
ADD_FAVORITE = ("Ajouter aux favoris", "Add to favorites")
REMOVE_FAVORITE = ("Retirer des favoris", "Remove from favorites")
MOVIES_EMPTY = ("Aucun film pour le moment.", "No movies yet.")
SERIES_EMPTY = ("Aucune série pour le moment.", "No series right now.")
WITNESSES = ("QA Idle", "QA Witness A", "QA Witness B")
CHECK_NAMES = (
    "existing_synthetic_catalogue",
    "favorite_add",
    "favorite_consult",
    "search_exact_result",
    "cinema_home",
    "movies_empty_catalogue",
    "series_empty_catalogue",
    "catalogue_and_favorite_after_restart",
)


def safe_error(error):
    value = str(error)
    return value if isinstance(error, QAError) and re.fullmatch(r"[a-z0-9_]{1,100}", value) else "qa_operation_failed"


class ApplicationChecks:
    def __init__(self, serial, profile, out, build):
        self.out = out
        self.device = None
        self.fixture_verified = False
        self.build = build
        self.report = {
            "schemaVersion": 1,
            "status": "running",
            "profile": profile,
            "package": PACKAGE,
            "sourceCommit": build['sourceCommit'],
            "expectedApkSha256": build['sha256'],
            "physicalDevice": False,
            "syntheticOnly": True,
            "playInstalled": False,
            "officialReleaseAllowed": False,
            "scriptSha256": sha256(Path(__file__)),
            "deviceHelperSha256": sha256(Path(__file__).with_name("playback_benchmark.py")),
            "startedUnixSeconds": round(time.time(), 3),
            "navigationMethod": "dpad" if profile == "tv" else "touch",
            "textEntryMethod": "adb input text into the observed focused Android EditText",
            "scope": "Existing three synthetic live channels on the same candidate installation after preview QA",
            "notValidated": {
                "movingPreview": "Covered separately by consolidation_proof.py; screenshots here are not playback evidence",
                "france2": "No authorized France 2 source in this synthetic catalogue",
                "physicalPhoneAndTv": "Emulator UI checks only",
                "moviesAndSeriesContent": "No movie or series fixture; only navigation and truthful empty states are checked",
                "largeLists3000And25000": "Not executed; the current fixture has exactly three channels",
                "importProgressResponsivenessAndRollback": "Not executed; no playlist mutation in this post-preview protocol",
                "updateMigration": "Force-stop/relaunch is not an APK or Google Play update",
                "tvOnScreenKeyboard": "Text is injected into the focused field; virtual-keyboard usability is not tested",
            },
            "checks": {name: {"status": "not_executed"} for name in CHECK_NAMES},
            "navigation": [],
        }
        self.serial, self.profile = serial, profile

    def persist(self):
        write_json(self.out / "application-checks.json", self.report)

    def wait_for(self, predicate, failure, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                tree = self.device.tree()
                if predicate(tree):
                    return tree
            except QAError:
                pass
            time.sleep(.25)
        raise QAError(failure)

    def choose(self, labels, action, activate=True):
        try:
            self.device.choose(labels, activate=activate)
        finally:
            self.report["navigation"].append({
                "action": action,
                "observation": copy.deepcopy(self.device.last_navigation),
            })

    def key(self, key, action):
        self.device.key(key)
        self.report["navigation"].append({"action": action, "key": key})

    def group_nodes(self, tree, name):
        prefix = {"all": r"(?:toutes les chaines|all channels)",
                  "favorites": r"(?:favoris|favorites)"}[name]
        found = []
        for node in tree.iter("node"):
            if not self.device.bounds(node):
                continue
            for label in self.device.text(node).splitlines():
                match = re.fullmatch(prefix + r"\s*·\s*(\d+)", norm(label.strip()))
                if match:
                    found.append((node, label.strip(), int(match.group(1))))
        return found

    def group_count(self, tree, name):
        counts = {count for _, _, count in self.group_nodes(tree, name)}
        return next(iter(counts)) if len(counts) == 1 else None

    def visible_channels(self, tree):
        # Never export arbitrary UI labels or a complete accessibility tree.
        found = set()
        for node in tree.iter("node"):
            if not self.device.bounds(node):
                continue
            for label in self.device.text(node).splitlines():
                match = re.fullmatch(r"(?:chaine|channel)\s+\d+\s*·\s*(.+)", norm(label.strip()))
                if match:
                    if match.group(1) not in set(map(norm, WITNESSES)):
                        raise QAError("unexpected_non_witness_channel")
                    found.add(next(name for name in WITNESSES if norm(name) == match.group(1)))
        return sorted(found)

    def channels_ready(self, tree):
        return (bool(self.device.matches(tree, CHANNELS))
                and self.group_count(tree, "all") == 3)

    def return_to_channels(self):
        for attempt in range(5):
            tree = self.device.tree()
            if self.channels_ready(tree):
                return tree
            if attempt < 4:
                self.key("KEYCODE_BACK", "return_to_channels")
                time.sleep(.5)
        raise QAError("channels_route_not_restored")

    def select_group(self, name, count):
        tree = self.wait_for(lambda t: self.group_count(t, name) == count,
                             "expected_group_count_not_visible")
        node, label, _ = self.group_nodes(tree, name)[0]
        self.choose((label,), "select_" + name + "_group")
        return self.wait_for(
            lambda t: any(n.get("selected") == "true" and c == count
                          for n, _, c in self.group_nodes(t, name)),
            "group_selection_not_observed")

    def screenshot(self, name):
        if not self.fixture_verified:
            return {"status": "not_captured", "reason": "synthetic_catalogue_not_verified"}
        raw, started, ended = self.device.screenshot()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise QAError("invalid_screenshot")
        filename = name + ".png"
        (self.out / filename).write_bytes(raw)
        return {"file": filename, "sha256": hashlib.sha256(raw).hexdigest(),
                "captureStartMonotonicNs": started, "captureEndMonotonicNs": ended,
                "meaning": "UI state only; no video-motion claim"}

    def installed_identity(self):
        paths = self.device.shell("pm", "path", PACKAGE).strip().splitlines()
        if len(paths) != 1 or not paths[0].startswith("package:/data/app/"):
            raise QAError("single_review_apk_not_installed")
        digest = self.device.shell("sha256sum", paths[0][len("package:"):]).split()
        if not digest or not re.fullmatch(r"[a-f0-9]{64}", digest[0]):
            raise QAError("installed_apk_hash_unavailable")
        details = self.device.shell("dumpsys", "package", PACKAGE)
        code = re.search(r"\bversionCode=(\d+)\b", details)
        version = re.search(r"\bversionName=([^\s]+)", details)
        return {"apkSha256": digest[0], "versionCode": int(code.group(1)) if code else None,
                "versionName": version.group(1) if version and re.fullmatch(r"[A-Za-z0-9.+_-]{1,80}", version.group(1)) else None,
                "signatureIdentity": "Not assessed by this UI script",
                "productionIdentity": "Unconfirmed; review package only"}

    def fixture(self):
        self.report["installed"] = self.installed_identity()
        if self.report['installed']['apkSha256'] != self.build['sha256']:
            raise QAError('installed_candidate_differs_from_verified_build')
        self.device.launch()
        self.device.wait(CHANNELS + HOME, timeout=45)
        self.return_to_channels()
        tree = self.select_group("all", 3)
        tree = self.wait_for(lambda t: self.visible_channels(t) == sorted(WITNESSES),
                             "three_witness_channels_not_visible")
        self.fixture_verified = True
        if self.group_count(tree, "favorites") != 0:
            raise QAError("fresh_candidate_favorites_not_empty")
        return {"displayedCatalogueCount": 3, "visibleChannels": self.visible_channels(tree),
                "initialFavoritesCount": 0, "appDataCleared": False, "playlistImported": False}

    def favorite_add(self):
        self.return_to_channels()
        self.select_group("all", 3)
        self.choose((self.device.channel("QA Witness B"),), "select_favorite_candidate", activate=False)
        selected = self.device.selection_state("QA Witness B")
        if not selected["verified"]:
            raise QAError("favorite_target_selection_not_observed")
        self.device.wait(ADD_FAVORITE, timeout=15)
        self.choose(ADD_FAVORITE, "add_favorite")
        tree = self.wait_for(
            lambda t: self.group_count(t, "favorites") == 1
            and bool(self.device.matches(t, REMOVE_FAVORITE)),
            "favorite_add_not_reflected_in_ui")
        return {"channel": "QA Witness B", "selectionBeforeAction": selected,
                "displayedFavoritesCount": self.group_count(tree, "favorites"),
                "removeFavoriteActionVisible": True}

    def favorite_consult(self):
        self.return_to_channels()
        self.select_group("favorites", 1)
        tree = self.wait_for(
            lambda t: self.visible_channels(t) == ["QA Witness B"]
            and bool(self.device.matches(t, REMOVE_FAVORITE)),
            "favorites_did_not_filter_to_saved_channel")
        return {"displayedFavoritesCount": 1, "visibleChannels": self.visible_channels(tree),
                "nonFavoriteRowsAbsent": True}

    def search(self):
        self.return_to_channels()
        self.choose(SEARCH, "open_search")
        tree = self.wait_for(
            lambda t: any(n.get("class") == "android.widget.EditText"
                          and n.get("focused") == "true" and self.device.bounds(n)
                          for n in t.iter("node")),
            "search_edit_field_not_focused")
        fields = [n for n in tree.iter("node") if n.get("class") == "android.widget.EditText"
                  and n.get("focused") == "true"]
        if len(fields) != 1 or (fields[0].get("text", "").strip() not in (
                "", "Chercher une chaîne, un sport, un film…", "Search a channel, sport or movie…")):
            raise QAError("search_input_not_empty")
        self.device.shell("input", "text", "Idle")
        counts = ('1 résultats pour "Idle"', '1 results for "Idle"')
        tree = self.wait_for(
            lambda t: bool(self.device.matches(t, counts))
            and bool(self.device.matches(t, ("QA Idle",)))
            and not self.device.matches(t, ("QA Witness A", "QA Witness B")),
            "search_exact_result_not_observed")
        # Checking the result count plus the result-card label prevents an
        # echo of the typed search term from passing as a search result.
        return {"query": "Idle", "displayedResultCount": 1,
                "visibleResult": "QA Idle", "otherWitnessResultsAbsent": True,
                "tvKeyboardNavigationTested": False}

    def home(self):
        self.return_to_channels()
        self.choose(HOME, "open_cinema_home")
        shortcuts = (("Direct", "Live"), MOVIES, SERIES, ("Sports",),
                     ("Mes listes", "My playlists", "Mes playlists"))
        self.wait_for(
            lambda t: bool(self.device.matches(t, ("Votre cinéma", "Your cinema")))
            and all(self.device.matches(t, labels) for labels in shortcuts),
            "cinema_home_title_or_destinations_missing")
        return {"editorialFallbackTitleVisible": True,
                "visibleDestinations": ["Direct", "Films", "Séries", "Sports", "Mes listes"],
                "tmdbArtworkValidated": False}

    def empty_vod(self, kind):
        self.return_to_channels()
        labels, empty = (MOVIES, MOVIES_EMPTY) if kind == "movies" else (SERIES, SERIES_EMPTY)
        self.choose(labels, "open_" + kind)
        self.wait_for(lambda t: bool(self.device.matches(t, empty))
                      and bool(self.device.matches(t, MOVIES))
                      and bool(self.device.matches(t, SERIES)),
                      kind + "_empty_state_not_observed")
        return {"destination": kind, "dedicatedEmptyStateVisible": True,
                "contentAvailableInFixture": False, "contentPlaybackTested": False}

    def restart(self):
        self.return_to_channels()
        self.select_group("all", 3)
        self.wait_for(lambda t: self.visible_channels(t) == sorted(WITNESSES),
                      "three_witness_channels_missing_before_restart")
        before = self.screenshot("restart-before")
        self.device.stop()
        self.device.launch()
        # Do not select a route or re-import to manufacture the expected state.
        tree = self.wait_for(
            lambda t: self.channels_ready(t)
            and self.visible_channels(t) == sorted(WITNESSES)
            and self.group_count(t, "favorites") == 1,
            "saved_catalogue_not_restored_on_launch", timeout=60)
        catalogue = {"displayedCatalogueCount": self.group_count(tree, "all"),
                     "visibleChannels": self.visible_channels(tree),
                     "displayedFavoritesCount": self.group_count(tree, "favorites")}
        after = self.screenshot("restart-channels-restored")
        self.favorite_consult()
        identity = self.installed_identity()
        if identity["apkSha256"] != self.report["installed"]["apkSha256"]:
            raise QAError("installed_apk_changed_during_checks")
        return {"before": before, "afterLaunch": after, "catalogueAfterLaunch": catalogue,
                "favoriteConsultedAfterRestart": "QA Witness B", "sameInstalledApk": True,
                "updateMigrationTested": False}

    def run_case(self, name, action):
        record = {"status": "running", "startedMonotonicNs": time.monotonic_ns()}
        self.report["checks"][name] = record
        self.persist()
        try:
            record["observations"] = action()
            record["screenshot"] = self.screenshot(name)
            record["status"] = "passed"
        except Exception as error:
            record.update(status="failed", failure=safe_error(error))
            try:
                record["screenshot"] = self.screenshot(name + "-failed")
            except Exception as capture_error:
                record["screenshot"] = {"status": "failed", "failure": safe_error(capture_error)}
        record["endedMonotonicNs"] = time.monotonic_ns()
        self.persist()
        print(json.dumps({"check": name, "status": record["status"]}), flush=True)
        return record["status"] == "passed"

    def run(self):
        self.persist()
        try:
            self.device = Device(self.serial, self.profile)
            if self.run_case(CHECK_NAMES[0], self.fixture):
                for name, action in (
                    (CHECK_NAMES[1], self.favorite_add),
                    (CHECK_NAMES[2], self.favorite_consult),
                    (CHECK_NAMES[3], self.search),
                    (CHECK_NAMES[4], self.home),
                    (CHECK_NAMES[5], lambda: self.empty_vod("movies")),
                    (CHECK_NAMES[6], lambda: self.empty_vod("series")),
                    (CHECK_NAMES[7], self.restart),
                ):
                    self.run_case(name, action)
                # Leave the candidate at its normal channel list without
                # removing the favorite whose persistence was just checked.
                try:
                    self.return_to_channels()
                    self.select_group("all", 3)
                except Exception as error:
                    self.report["finalRouteFailure"] = safe_error(error)
        except Exception as error:
            self.report["setupFailure"] = safe_error(error)
        passed = all(c["status"] == "passed" for c in self.report["checks"].values())
        self.report["status"] = "passed" if passed and "finalRouteFailure" not in self.report else "failed"
        self.report["finishedUnixSeconds"] = round(time.time(), 3)
        self.persist()
        return 0 if self.report["status"] == "passed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=("phone", "tv"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / "application-checks.json").exists():
        print(json.dumps({"status": "failed", "failure": "output_already_contains_results"}))
        return 1
    build = json.loads(args.build.read_text())
    if build.get('package') != PACKAGE or build.get('official') is not False:
        raise QAError('expected_internal_candidate_identity_required')
    return ApplicationChecks(args.serial, args.profile, args.out, build).run()


if __name__ == "__main__":
    raise SystemExit(main())
