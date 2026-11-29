"""Vérifie les résultats de l'import Android, sur le banc ou sur son journal archivé."""
import argparse
import json
from pathlib import Path


def expected_cases(selection):
    return {
        (mode, count, repeat)
        for mode in ("m3u", "xtream")
        for count in (5000, 20000)
        if not selection or selection in (mode, f"{mode}-{count}")
        for repeat in range(2)
    }


def reached_end(row, require_transfer):
    timings = ("source_start_ms", "provider_response_ms", "full_count_visible_in_sqlite_ms",
               "first_selectable_ms", "restart_selectable_ms")
    if any(type(row.get(key)) is not int or row[key] < 0 for key in timings):
        return False
    size = row.get("provider_bytes")
    if type(size) is not int or size <= 0:
        return False
    if row.get("mode") == "xtream" and row.get("xtream_auth_accepted") is not True:
        return False
    if require_transfer:
        transfer = row.get("android_download") or {}
        trial_id = f"{row.get('mode')}{row.get('count')}r{row.get('repeat')}"
        if (transfer.get("bytes") != size or transfer.get("trial") != trial_id
                or type(transfer.get("download_us")) is not int or transfer["download_us"] < 0):
            return False
    return row.get("outcome") == "ok" and row.get("stage") == "complete"


def validate(path, package, digest, selection=None, require_transfer=False):
    expected = expected_cases(selection)
    if not expected:
        raise ValueError("Sélection de catalogue inconnue")
    attempts = {}
    identities = []
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        if row["task"] == "installed":
            identities.append((row.get("package"), row.get("sha256")))
        elif row["task"] == "import":
            case = row.get("mode"), row.get("count"), row.get("repeat")
            attempts.setdefault(case, []).append(row)
    if identities != [(package, digest)]:
        raise ValueError("Le journal ne contient pas une identité installée unique et attendue")
    if set(attempts) - expected:
        raise ValueError("Une tentative ne correspond pas à la matrice demandée")
    failures = []
    for case in sorted(expected):
        rows = attempts.get(case, [])
        if len(rows) != 1:
            failures.append((*case, f"{len(rows)} lignes"))
        elif not reached_end(rows[0], require_transfer):
            failures.append((*case, rows[0].get("stage", "inconnu")))
    return {"expected": len(expected), "passed": len(expected) - len(failures), "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal")
    parser.add_argument("--package", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--selection")
    parser.add_argument("--require-transfer", action="store_true")
    args = parser.parse_args()
    summary = validate(args.journal, args.package, args.sha256, args.selection, args.require_transfer)
    print(json.dumps(summary, ensure_ascii=False))
    return int(bool(summary["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
