"""Vérifie le paquet Play et ses données dans un émulateur jetable sans accès au panel."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

base, internal, output = map(Path, sys.argv[1:])
loader = importlib.util.spec_from_file_location("startup", Path(__file__).with_name("startup-stable.py"))
startup = importlib.util.module_from_spec(loader)
loader.loader.exec_module(startup)
case = os.environ["RETAIL_CASE"]
if startup.adb("shell", "getprop", "ro.kernel.qemu") != "1" or case not in {"fresh", "upgrade"}:
    raise RuntimeError("Émulateur de test requis")
package = startup.PLAY
if case == "upgrade":
    old = startup.install(base, package, fresh=True)
    assert old["sha256"] == "15731725b48b871519611924cff5697af0b89392d954a0fab3c63af3327a930b"
    before = startup.fixture_db("seed", old)
    (output / "state-before.json").write_text(json.dumps(before))
current = startup.install(internal, package, fresh=case == "fresh")
assert current["sha256"] == "dcb8e45768232dc1d5f382f2108cd935cb0174725297dade3524fc49643783d4"
assert current["versionName"] == "0.4.4" and current["versionCode"] == 1795637260
label = "CI 0.4.4 · paquet Play"
(output / "identity.json").write_text(json.dumps(current, indent=2))
if case == "upgrade":
    migrated = startup.fixture_db("verify", current)
    (output / "state-after-install.json").write_text(json.dumps(migrated))
action = "favorites" if case == "upgrade" else "m3u"
rows = []
for index in range(30):
    for mode in ("cold", "warm"):
        try:
            row = startup.one(label, current, action, mode, index + 1, case)
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            row = dict(edition=label, phase=case, mode=mode, action=action, round=index + 1,
                       status="failed", reason=type(error).__name__)
        rows.append(row)
        with (output / "startup-trials.jsonl").open("a") as log:
            print(json.dumps(row), file=log)
        startup.save(output, rows, {label: current})
if case == "upgrade":
    final = startup.fixture_db("verify", current)
    (output / "state-after-trials.json").write_text(json.dumps(final))
    if final != before:
        raise RuntimeError("État de migration différent")
if any(r.get("status") != "pass" for r in rows):
    raise SystemExit(1)
