#!/usr/bin/env python3
"""Pin exact public Actions artifacts; never read or accept a provider source.

API token is used only for api.github.com GET metadata. Artifact download is
performed by GitHub's pinned download-artifact action, not by this script.
Only fixed error codes and allowlisted metadata are written to evidence.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = "manzilionellm-dotcom/tvking"
BRANCH = "test/emotion-live-private-20261212"
PACKAGE = "com.manzilionellm.tvking.emotionreview3"
BASELINE = {
    "run_id": 48946893023, "artifact_id": 16604943800,
    "app_commit": "441e53b37a3d7ba71e26f814af13c2bb584003e5",
    "apk_sha256": "6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208",
    "version_name": "0.4.0-emotion-test.7", "version_code": 11,
    "apk_filename": "Emotion-TV-Test-7.apk", "artifact_name": "Emotion-TV-Test-7-universal",
}
REFERENCE_SHA = "347cef5d0c2fe76ec95e19685597ad5d208e5309cc0642d51ae656b125ce1d07"
REFERENCE_URL = "https://github.com/mpv-android/mpv-android/releases/download/2026-09-17/app-default-x86_64-release.apk"


class InputError(RuntimeError):
    pass


def load_config(path):
    config = json.loads(path.read_text())
    if config.get("schema_version") != 1 or config.get("repository") != REPO or config.get("branch") != BRANCH:
        raise InputError("unexpected_repository_or_branch")
    if config.get("baseline") != BASELINE:
        raise InputError("immutable_test7_reference_changed")
    candidate = config.get("candidate", {})
    for key in ("run_id", "artifact_id"):
        if type(candidate.get(key)) is not int or candidate[key] <= 0:
            raise InputError("candidate_artifact_not_fully_pinned")
    if not re.fullmatch(r"[0-9a-f]{40}", candidate.get("app_commit") or ""):
        raise InputError("candidate_commit_not_pinned")
    if not re.fullmatch(r"[0-9a-f]{64}", candidate.get("apk_sha256") or ""):
        raise InputError("candidate_digest_not_pinned")
    if (candidate.get("version_code") != 13 or candidate.get("version_name") != "0.4.0-emotion-test.9"
            or candidate.get("apk_filename") != "Emotion-TV-Test-9.apk"
            or candidate.get("artifact_name") != "Emotion-TV-Test-9-universal"):
        raise InputError("unexpected_candidate_identity")
    reference = config.get("reference", {})
    if reference.get("apk_sha256") != REFERENCE_SHA or reference.get("release_asset_url") != REFERENCE_URL:
        raise InputError("official_reference_identity_changed")
    measurements = config.get("measurements", {})
    # Dix minutes sans coupure imposée, puis une fenêtre distincte pour
    # observer l'interruption de vingt secondes et la reprise automatique.
    if (measurements.get("repetitions") != 20 or measurements.get("soak_seconds") != 720
            or measurements.get("outage_at_seconds") != 600
            or measurements.get("outage_seconds") != 20):
        raise InputError("required_measurement_counts_changed")
    return config


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2)+"\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api(path):
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise InputError("actions_read_token_unavailable")
    request = urllib.request.Request("https://api.github.com/repos/"+REPO+path, headers={
        "Accept": "application/vnd.github+json", "Authorization": "Bearer "+token,
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "emotion-synthetic-benchmark"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            return json.loads(response.read(2*1024*1024))
    except urllib.error.HTTPError as error:
        raise InputError("github_metadata_http_"+str(error.code)) from None
    except (OSError, ValueError):
        raise InputError("github_metadata_unavailable") from None


def metadata(config, out):
    records = {}
    for role in ("baseline", "candidate"):
        expected = config[role]
        artifact = api("/actions/artifacts/"+str(expected["artifact_id"]))
        run = api("/actions/runs/"+str(expected["run_id"]))
        attached = artifact.get("workflow_run") or {}
        if (artifact.get("id") != expected["artifact_id"] or artifact.get("name") != expected["artifact_name"]
                or artifact.get("expired") is not False or attached.get("id") != expected["run_id"]
                or attached.get("head_sha") != expected["app_commit"]
                or run.get("head_sha") != expected["app_commit"] or run.get("status") != "completed"):
            raise InputError(role+"_artifact_run_identity_mismatch_or_expired")
        if role == "candidate" and (run.get("head_branch") != BRANCH or run.get("conclusion") != "success"):
            raise InputError("candidate_build_not_successful_on_test_branch")
        records[role] = {"run_id": expected["run_id"], "artifact_id": artifact["id"],
            "artifact_name": artifact["name"], "app_commit": attached["head_sha"],
            "archive_digest": artifact.get("digest"), "expires_at": artifact.get("expires_at"),
            "run_conclusion": run.get("conclusion")}
    write(out / "artifact-identities.json", records)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as outputs:
            for role in ("baseline", "candidate"):
                for key in ("run_id", "artifact_id"):
                    outputs.write(f"{role}_{key}={config[role][key]}\n")
    print(json.dumps({"artifact_metadata": "verified", "baseline": "Test7", "candidate": "Test9"}))


def verify_apk(apk, expected, build_tools, role, out):
    if not apk.is_file() or digest(apk) != expected["apk_sha256"]:
        raise InputError(role+"_apk_digest_mismatch")
    tools = Path(build_tools)
    signed = subprocess.run([str(tools / "apksigner"), "verify", "--verbose", "--print-certs", str(apk)],
                            capture_output=True, timeout=60)
    badging = subprocess.run([str(tools / "aapt2"), "dump", "badging", str(apk)],
                             capture_output=True, timeout=30)
    if signed.returncode or badging.returncode:
        raise InputError(role+"_signature_or_manifest_verification_failed")
    text = badging.stdout.decode(errors="replace")
    identity = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", text, re.M)
    if (not identity or identity.groups() != (expected.get("package", PACKAGE), str(expected["version_code"]), expected["version_name"])):
        raise InputError(role+"_manifest_identity_mismatch")
    with zipfile.ZipFile(apk) as archive:
        if archive.testzip() is not None:
            raise InputError(role+"_apk_zip_crc_failure")
        if role != "reference" and not {"lib/x86_64/libapp.so", "lib/x86_64/libflutter.so"}.issubset(archive.namelist()):
            raise InputError(role+"_x64_engine_unavailable")
    if role != "reference":
        build_path = apk.parent / "build.json"
        if role == "candidate" and not build_path.is_file():
            raise InputError("candidate_build_metadata_missing")
        if build_path.is_file():
            build = json.loads(build_path.read_text())
            if (build.get("sourceCommit") != expected["app_commit"]
                    or str(build.get("runId")) != str(expected["run_id"])
                    or build.get("sha256") != expected["apk_sha256"]):
                raise InputError(role+"_build_metadata_mismatch")
    certificates = re.findall(r"certificate SHA-256 digest: ([0-9a-f]+)", signed.stdout.decode(errors="replace"))
    record = {"role": role, "filename": apk.name, "bytes": apk.stat().st_size,
        "sha256": expected["apk_sha256"], "package": identity.group(1),
        "version_code": int(identity.group(2)), "version_name": identity.group(3),
        "signature_verified": True, "certificate_sha256": certificates,
        "zip_crc_verified": True, "app_commit": expected.get("app_commit")}
    write(out / (role+"-apk.json"), record)
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--metadata-only", action="store_true")
    modes.add_argument("--verify-local", action="store_true")
    parser.add_argument("--baseline-dir", type=Path)
    parser.add_argument("--candidate-dir", type=Path)
    parser.add_argument("--reference-apk", type=Path)
    parser.add_argument("--build-tools", type=Path)
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        if args.metadata_only:
            metadata(config, args.out)
        else:
            if not all((args.baseline_dir, args.candidate_dir, args.reference_apk, args.build_tools)):
                raise InputError("local_verification_arguments_missing")
            for role, directory in (("baseline", args.baseline_dir), ("candidate", args.candidate_dir)):
                matches = list(directory.rglob(config[role]["apk_filename"]))
                if len(matches) != 1:
                    raise InputError(role+"_single_expected_apk_required")
                verify_apk(matches[0], config[role], args.build_tools, role, args.out)
            verify_apk(args.reference_apk, config["reference"], args.build_tools, "reference", args.out)
            print(json.dumps({"immutable_apks": "verified", "reference": "official_mpv"}))
    except InputError as error:
        write(args.out / "input-stop.json", {"status": "blocked", "reason": str(error)})
        print(json.dumps({"status": "blocked", "reason": str(error)}))
        raise SystemExit(2)
    except Exception as error:
        write(args.out / "input-stop.json", {"status": "blocked", "reason": type(error).__name__})
        print(json.dumps({"status": "blocked", "reason": type(error).__name__}))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
