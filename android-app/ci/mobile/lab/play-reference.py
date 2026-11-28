"""Attach CI evidence to the same AAB delivered through the Play Console."""
from pathlib import Path
import hashlib, json, sys

root, channel, output = Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3])
expected = {"public": "81d1504587aae9ddffcfc10da0a0fabb672a27e08a0529afcb66dfafdc8a261b",
            "internal": "139d5edc820e0ea8ff3d8edd502abf7b186b23b4f832a07df9b87ba27d87e30a"}
bundle = next(root.rglob("7motion.aab"))
with bundle.open("rb") as src:
    assert hashlib.file_digest(src, "sha256").hexdigest()==expected[channel]
apk = next(root.rglob("7motion-play.apk"))
with apk.open("rb") as src:
    sha = hashlib.file_digest(src,"sha256").hexdigest()
report = json.loads(next(root.rglob("build-provenance.json")).read_text())
assert report["aabSha256"]==expected[channel] and report["package"]=="com.manzilionellm.tvking"
output.mkdir(parents=True, exist_ok=True)
(output/(channel+"-reference.json")).write_text(json.dumps({"apk_sha256":sha,**report},indent=2))
print(apk.resolve())
