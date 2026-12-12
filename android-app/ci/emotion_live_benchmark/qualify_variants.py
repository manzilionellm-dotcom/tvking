#!/usr/bin/env python3
"""Sélection et favoris distincts pour deux noms/tvg-id identiques, M3U brut."""

import argparse
import json
import re
import time
from pathlib import Path

from playback_benchmark import Benchmark, Device, QAError, norm, sha256
from witness_server import write_json


def labels(device):
    tree = device.tree()
    result = []
    for node in tree.iter("node"):
        for value in device.text(node).splitlines():
            found = re.fullmatch(r"(?:chaine|channel)\s+(\d+)\s*·\s*qa variant", norm(value))
            if found and device.bounds(node):
                result.append((int(found.group(1)), value))
    return sorted(set(result))


def favorite_count(device):
    tree = device.tree()
    for node in tree.iter("node"):
        for value in device.text(node).splitlines():
            found = re.fullmatch(r"(?:favoris|favorites)\s*·\s*(\d+)", norm(value))
            if found:
                return int(found.group(1)), value
    return None, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--source-file", type=Path, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--profile", choices=["phone", "tv"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"profile": args.profile, "scenario": "raw_m3u_same_name_same_tvg_id_distinct_urls",
              "synthetic_only": True, "sha256": sha256(args.apk), "stage": "hash_check"}
    device = None
    try:
        if result["sha256"] != args.expected_sha:
            raise QAError("apk_hash_mismatch")
        device = Device(args.serial, args.profile)
        device.install(args.apk)
        result["stage"] = "importing_two_variants"
        write_json(args.out / "variants-progress.json", result)
        device.import_source(args.source_file, "QA Variants", 2, "QA Variant")
        rows = labels(device)
        result["visible_variant_rows"] = len(rows)
        if len(rows) != 2:
            raise QAError("two_variant_rows_not_preserved")
        observer = Benchmark.__new__(Benchmark)
        observer.device, observer.out, observer.plan, observer.timeout = device, args.out, {}, 20
        result["variants"] = []
        for index, (_, label) in enumerate(rows):
            result["stage"] = "selecting_variant_"+str(index+1)
            write_json(args.out / "variants-progress.json", result)
            device.choose((label,), activate=False)
            roi = device.preview_box("QA Variant")
            tree = device.tree()
            selected = sum(device.matches(tree, (row_label,))[0].get("selected") == "true"
                           for _, row_label in rows if device.matches(tree, (row_label,)))
            proof = observer.observe(lambda: None, roi, "AB"[index], "variant-"+str(index+1), allow_initial=True)
            entry = {"variant_id": index+1, "selected_rows": selected, "expected_video": "AB"[index], "video": proof}
            add = device.matches(device.tree(), ("Ajouter aux favoris", "Add to favorites"))
            entry["independent_add_action_present"] = bool(add)
            if add:
                device.choose((device.text(add[0]).splitlines()[0],))
                time.sleep(.5)
            entry["favorites_count_after_add"] = favorite_count(device)[0]
            result["variants"].append(entry)
        # Après avoir favorisé séparément les deux entrées, retirer A doit
        # laisser B seule. Le décodage de B confirme de quelle variante il s'agit.
        if all(v["independent_add_action_present"] for v in result["variants"]):
            device.choose((rows[0][1],), activate=False)
            device.choose(("Retirer des favoris", "Remove from favorites"))
            count, group = favorite_count(device)
            result["favorites_after_removing_first"] = count
            if count == 1:
                device.choose((group,))
                remaining = labels(device)
                result["favorite_rows_remaining"] = len(remaining)
                if len(remaining) == 1:
                    device.choose((remaining[0][1],), activate=False)
                    roi = device.preview_box("QA Variant")
                    result["remaining_favorite_is_variant_B"] = observer.observe(
                        lambda: None, roi, "B", "remaining-favorite", allow_initial=True)
        raw, _, _ = device.screenshot()
        (args.out / "variants-final-screen.png").write_bytes(raw)
        checks = [len(result["variants"]) == 2]
        for index, variant in enumerate(result["variants"]):
            checks += [variant["selected_rows"] == 1, variant["video"]["status"] == "success",
                       variant["independent_add_action_present"], variant["favorites_count_after_add"] == index+1]
        checks += [result.get("favorites_after_removing_first") == 1,
                   result.get("favorite_rows_remaining") == 1,
                   result.get("remaining_favorite_is_variant_B", {}).get("status") == "success"]
        result.update(status="pass" if all(checks) else "observed_failure", stage="completed", sequence_completed=True)
    except QAError as error:
        result.update(status="blocked", failure=str(error))
    except Exception as error:
        result.update(status="harness_error", failure=type(error).__name__)
    finally:
        write_json(args.out / "variants-result.json", result)
        if device is not None:
            device.stop()
        print(json.dumps({"variants_status": result.get("status"), "failure": result.get("failure")}), flush=True)


if __name__ == "__main__":
    main()
