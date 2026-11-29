"""Measure 30 cold starts and resumes against the actual source form on this installed LAB."""
import importlib.util
import json
import sys
from pathlib import Path

apk, target = map(Path, sys.argv[1:3])
edition = sys.argv[3]
spec = importlib.util.spec_from_file_location("startup_stable", Path(__file__).with_name("startup-stable.py"))
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)
identity = startup.install(apk, startup.LAB, fresh=False)
rows = []
for index in range(1, 31):
    for mode in ("cold", "warm"):
        try:
            row = startup.one(edition, identity, "m3u", mode, index, "fresh")
        except (OSError, ValueError, RuntimeError, *startup.TRANSIENT) as exc:
            row = dict(edition=edition, phase="fresh", mode=mode, action="m3u", round=index,
                       sha256=identity["sha256"], status="failed", reason="harness_"+type(exc).__name__)
        rows.append(row)
        with (target/"startup-trials.jsonl").open("a") as handle:
            print(json.dumps(row), file=handle)
        startup.save(target, rows, {edition: identity})
sys.exit(any(row.get("status") != "pass" for row in rows))
