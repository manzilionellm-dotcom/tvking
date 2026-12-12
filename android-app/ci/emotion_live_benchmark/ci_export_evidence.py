#!/usr/bin/env python3
"""Copy only generated public-fixture evidence into the Actions upload folder.

This is not a sanitizer for provider data. No provider data may be supplied
to the runner in the first place. Raw SDK/emulator logs, inputs and APKs are
outside the evidence tree and are rejected if accidentally placed inside it.
"""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED = {".json", ".jsonl", ".csv", ".txt", ".md", ".png", ".mp4", ".nut", ".wav"}
TEXT = {".json", ".jsonl", ".csv", ".txt", ".md"}
FORBIDDEN_NAMES = {"plan.json", "playlist-url.txt", "control.json", "emulator.log", "logcat.txt"}


def inspect(source):
    manifest = []
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ValueError("symlink_not_exportable")
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if (path.suffix not in ALLOWED or path.name in FORBIDDEN_NAMES
                or not re.fullmatch(r"[A-Za-z0-9_./-]+", relative.as_posix())):
            raise ValueError("non_evidence_file_present")
        if path.suffix in TEXT:
            text = path.read_text()
            for url in re.findall(r"https?://[^\s\"'<>]+", text):
                if urlsplit(url).hostname not in {"127.0.0.1", "localhost", "10.0.2.2"}:
                    raise ValueError("external_url_in_evidence")
            if re.search(r"(?i)(?:username|password|access_token|authorization|bearer)\s*[=:]\s*[^\s,}\]]+", text):
                raise ValueError("credential_shaped_text_in_evidence")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest.append({"file": relative.as_posix(), "bytes": path.stat().st_size, "sha256": digest})
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit("export_destination_must_be_new")
    args.out.mkdir(parents=True)
    try:
        manifest = inspect(args.source)
        if not manifest:
            raise ValueError("no_evidence_created")
        for record in manifest:
            target = args.out/record["file"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.source/record["file"], target)
        (args.out/"export-manifest.json").write_text(json.dumps({
            "scope": "Generated public synthetic fixtures only; no provider source accepted by runner",
            "files": manifest, "raw_emulator_or_provider_logs_exported": False}, indent=2)+"\n")
        print(json.dumps({"evidence_export": "qualified", "files": len(manifest)}))
    except (OSError, ValueError) as error:
        code = str(error) if isinstance(error, ValueError) else "evidence_io_failure"
        # Fail before copying any suspect file. Error strings are fixed
        # codes, never offending file content, request targets, or secrets.
        for path in args.out.iterdir():
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        (args.out/"export-blocked.json").write_text(json.dumps({"status": "blocked", "reason": code})+"\n")
        print(json.dumps({"evidence_export": "blocked", "reason": code}))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
