"""Verify installed APK identity and recover checkpoint ages relative to the actual network gate."""
import argparse
import json
from pathlib import Path
from statistics import median
from rollup import recoveries

REVISIONS = {
    "reference": "7233250bd9ebbb8388e2d3ac72154bbfdaa3f182",
    "candidate": "77f2a5b0dca4fc1eeece4fc0b100159c48784a51",
}


def summarize(base, run, build_run=None):
    build_run = run if build_run is None else build_run
    output = {}
    for pair in sorted(base.glob(f"run-{run}-paired-live-catchup-*")):
        order = pair.name.split("paired-live-catchup-",1)[1]
        variants = {}
        for variant, commit in REVISIONS.items():
            parent = pair / variant
            identity = base / f"run-{build_run}-lab-apk-{variant}" / "independent-verification.json"
            case = {"expected_commit": commit, "installation_verified": False, "trials": []}
            variants[variant] = case
            if not (identity.exists() and (parent / "installed.sha256").exists()):
                continue
            binary = json.loads(identity.read_text())
            installed = (parent / "installed.sha256").read_text().strip()
            case["installation_verified"] = (installed == binary["apk_sha256"]
                and binary["commit"] == commit and (parent / "commit.txt").read_text().strip() == commit
                and (parent/"checksum.sha256").read_text().split()[0] == installed
                and binary["local_signer_sha256"] in (parent / "signature.txt").read_text())
            if not case["installation_verified"]:
                continue
            case["apk_sha256"] = installed
            path = parent / "outage-trials.json"
            if not path.exists():
                continue
            case["trials"] = recoveries(path)
            for checkpoint in (30, 120):
                key = f"at_{checkpoint}s"
                ages = []
                for item in case["trials"]:
                    observations = item.get(key, {})
                    if not (item["before_motion"] and item["post_motion_without_input"]
                            and observations.get("advancing") and observations.get("observations")):
                        continue
                    first = observations["observations"][0]
                    begin, end = first["elapsed_since_restore_s"]
                    if checkpoint-.5 <= begin <= checkpoint+3:
                        ages.append(first["source_age_s"])
                case[key] = dict(qualified=len(ages), median_source_age_s=[
                    round(median(age[j] for age in ages), 3) for j in (0,1)] if ages else None)
        output[order] = variants
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("run", type=int)
    parser.add_argument("--build-run", type=int, help="source run for the same signed APKs")
    args = parser.parse_args()
    print(json.dumps(summarize(args.evidence, args.run, args.build_run), indent=2))
