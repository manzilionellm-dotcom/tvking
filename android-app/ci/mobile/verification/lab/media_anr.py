"""Monitor Android's input event stream while the exact installed APK runs Direct and REC."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from first_anr import Watch
from installed_apk import installed_digest


def main():
    apk, output = map(Path, sys.argv[1:])
    package = os.environ["LAB_PACKAGE"]
    with apk.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()
    observed = installed_digest(package, expected, apk.stat().st_size)
    if observed != os.environ["SEVEN_CANDIDATE_SHA256"]:
        raise RuntimeError("Installed APK differs from the pinned release")
    metadata = json.loads((output / "one-instance.json").read_text())
    if metadata["package"] != package:
        raise RuntimeError("The session and installed package disagree")
    identity = {"sha256": observed, "versionCode": metadata["stamps"]["versionCode"][0].split()[0]}
    watch = Watch(output, identity)
    try:
        media = Path(__file__).with_name("media.py")
        replay = subprocess.run([sys.executable, str(media), str(apk), str(output), "rec"])
    finally:
        watch.finish()
    event = watch.started.is_set()
    outcome = {"media_exit_code": replay.returncode, "package_anr_observed": event,
               "coverage": "Direct and REC until the media test reboots Android or exits",
               "sha256": observed}
    (output / "media-anr-verdict.json").write_text(json.dumps(outcome, indent=2) + "\n")
    print(outcome, flush=True)
    return replay.returncode or int(event)


if __name__ == "__main__":
    sys.exit(main())
