#!/usr/bin/env python3
"""Preserve the exact public consolidation 14 beside a separate Test 9 dossier.

Run from the public-delivery build directory, after preparing out/live-test9/:
    python3 preserve_consolidation_14.py

Only EMOTION_CONSOLIDATED_BUILD_SOURCE_14 supplies the temporary ZIP address.
It is never printed or written to an output file. All identities are fixed in
this script; there is no CLI switch to relax hashes, sizes, TLS or CRC checks.
The original release.json and sha256.txt remain byte-identical. The only edit
to the preserved landing page is one link paragraph before its closing main.
"""

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import stat
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile


SOURCE_ENV = "EMOTION_CONSOLIDATED_BUILD_SOURCE_14"
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
DOWNLOAD_SECONDS = 240
CHUNK = 1024 * 1024
SOURCE_APK = "Emotion-TV-internal-candidate.apk"
OUTPUT_APK = "Emotion-TV-Consolidee-14.apk"


@dataclass(frozen=True)
class Pin:
    size: int
    sha256: str


ARCHIVE = Pin(98424144, "54228799412f1b405e3a24d530222282535ca658860e8d06a2889dfedff9eaac")
APK = Pin(198233185, "b3e214efd2733b9ee1328cb3576c2e8198d2fd6848bcbe1a8382b0a559d69599")
PRESERVED_FILES = {
    "index.html": Pin(1072, "86638cc96e010252cd5c2b4ef1e51488cc06b86882c46023f7d6340f1f0099ce"),
    "release.json": Pin(3976, "30826b22ddbc9fd2e4ff03890f68624fc902132a454b5442e2e62b002b0e22ed"),
    "sha256.txt": Pin(95, "1e8f63867a7100f97287746698b3a93fcf27af84c88173529b304c8e8b815b34"),
}
RECEIPT = Pin(552, "ea2c7f8d3bfa0c275beb033da6b7b9daa77f6e0ca805c95a4dd9dca532fc1b1d")
DEPLOYMENT_14 = "dpl_6PeVyFLMs21GAQa8SmpR4zPmRuux"
IDENTITY_14 = {
    "file": OUTPUT_APK,
    "bytes": APK.size,
    "sha256": APK.sha256,
    "package": "com.manzilionellm.tvking.emotionreview3",
    "versionName": "0.4.0-consolidation.1",
    "versionCode": 14,
    "label": "Emotion TV",
    "sourceCommit": "febec32ecc20beed9a5aeb7636ef496b377aa333",
    "runId": "48975126655",
    "certificateSha256": "57f85d36ef57b4cf6a0a54603898787756732195693690ea6dd34b8af16db476",
    "signatureKind": "Android Debug — internal QA only",
    "official": False,
    "distribution": "public-test-download",
    "playSubmissionPerformed": False,
    "sourceArtifactFile": SOURCE_APK,
}
IDENTITY_9 = {
    "file": "Emotion-TV-Test-9.apk",
    "bytes": 200356364,
    "sha256": "de6c7ee4ef7d340e6ec255281e38f943bb38fc36a2f1dfd25d2d402e0102dd4b",
    "package": "com.manzilionellm.tvking.emotionreview3",
    "versionName": "0.4.0-emotion-test.9",
    "versionCode": 13,
    "sourceCommit": "009ca4098ef934e8729afa4f97b8fa02772faa99",
}
TEST9_LINK = (
    '<p><a href="/live-test9/">Test 9 — dossier de mesure séparé</a> '
    '(les mesures de Test 9 ne valident pas la version consolidée 14).</p>'
).encode("utf-8")


class PreservationError(Exception):
    """Fixed safe code only: never a server response, URL or environment value."""


def require(condition, code):
    if not condition:
        raise PreservationError(code)


def regular_file(path, code):
    require(not path.is_symlink() and path.is_file(), code)
    require(stat.S_ISREG(path.stat().st_mode), code)


def directory(path, code):
    require(not path.is_symlink() and path.is_dir(), code)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK), b""):
            result.update(chunk)
    return result.hexdigest()


def checked_small_file(path, pin):
    regular_file(path, "preserved_file_missing_or_unsafe")
    require(path.stat().st_size == pin.size, "preserved_file_size_mismatch")
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == pin.sha256, "preserved_file_hash_mismatch")
    return data


def checked_identity(data, expected, code):
    require(isinstance(data, dict), code)
    for key, value in expected.items():
        require(type(data.get(key)) is type(value) and data[key] == value, code)


def validate_preserved(folder):
    directory(folder, "preserved_directory_missing_or_unsafe")
    receipt = json.loads(checked_small_file(folder/"preservation-receipt.json", RECEIPT))
    require(receipt.get("deployment_id") == DEPLOYMENT_14
            and receipt.get("downloaded_without_credentials") is True,
            "preservation_receipt_identity_mismatch")
    expected_records = [{"file": name, "bytes": pin.size, "sha256": pin.sha256}
                        for name, pin in PRESERVED_FILES.items()]
    require(receipt.get("files") == expected_records, "preservation_receipt_file_pins_mismatch")
    originals = {name: checked_small_file(folder/name, pin)
                 for name, pin in PRESERVED_FILES.items()}
    release = json.loads(originals["release.json"])
    checked_identity(release, IDENTITY_14, "consolidation_14_release_identity_mismatch")
    expected_sum = (APK.sha256+"  "+OUTPUT_APK+"\n").encode("ascii")
    require(originals["sha256.txt"] == expected_sum, "consolidation_14_checksum_file_mismatch")
    page = originals["index.html"]
    require(page.count(b"</main>") == 1 and b"/live-test9/" not in page,
            "preserved_landing_insertion_point_changed")
    published = originals.copy()
    published["index.html"] = page.replace(b"</main>", TEST9_LINK+b"</main>", 1)
    require(published["index.html"].replace(TEST9_LINK, b"", 1) == page,
            "unexpected_landing_modification")
    return published


def validate_test9(out):
    directory(out, "output_directory_missing_or_unsafe")
    folder = out/"live-test9"
    directory(folder, "separate_test9_directory_required")
    for name in ("index.html", "release.json", "sha256.txt"):
        regular_file(folder/name, "separate_test9_file_missing_or_unsafe")
        require(0 < (folder/name).stat().st_size <= CHUNK, "separate_test9_file_size_invalid")
    release = json.loads((folder/"release.json").read_bytes())
    checked_identity(release, IDENTITY_9, "separate_test9_release_identity_mismatch")
    expected_sum = (IDENTITY_9["sha256"]+"  "+IDENTITY_9["file"]+"\n").encode("ascii")
    require((folder/"sha256.txt").read_bytes() == expected_sum, "separate_test9_checksum_mismatch")
    # Do not rewrite or copy the Test9 page, metadata, evidence or APK here.
    for name in (*PRESERVED_FILES, OUTPUT_APK):
        target = out/name
        require(not target.is_symlink(), "output_destination_symlink_rejected")
        if target.exists():
            regular_file(target, "output_destination_not_regular")


def safe_https_address(value):
    try:
        parsed = urlsplit(value)
        require(parsed.scheme == "https" and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and not parsed.fragment and not any(ord(c) < 33 for c in value),
                "artifact_source_must_be_https_without_userinfo")
        _ = parsed.port
    except (ValueError, TypeError):
        raise PreservationError("artifact_source_address_invalid") from None


class HttpsRedirects(HTTPRedirectHandler):
    max_redirections = 5
    max_repeats = 2

    def redirect_request(self, request, response, code, message, headers, new_url):
        safe_https_address(new_url)
        return super().redirect_request(request, response, code, message, headers, new_url)


def copy_checked(source, target, pin, maximum, deadline=None):
    total, hashed = 0, hashlib.sha256()
    while True:
        if deadline is not None:
            require(time.monotonic() < deadline, "artifact_download_time_limit")
        chunk = source.read(CHUNK)
        if not chunk:
            break
        total += len(chunk)
        require(total <= maximum and total <= pin.size, "artifact_stream_size_limit")
        target.write(chunk)
        hashed.update(chunk)
    require(total == pin.size, "artifact_stream_size_mismatch")
    require(hashed.hexdigest() == pin.sha256, "artifact_stream_hash_mismatch")


def download_archive(address, path):
    safe_https_address(address)
    opener = build_opener(HttpsRedirects())  # Default TLS trust remains enabled.
    request = Request(address, headers={"Accept": "application/zip", "Accept-Encoding": "identity",
                                        "User-Agent": "Emotion-additive-delivery/1"})
    deadline = time.monotonic()+DOWNLOAD_SECONDS
    try:
        with opener.open(request, timeout=30) as response:
            safe_https_address(response.geturl())
            require(response.status == 200, "artifact_download_http_status_unexpected")
            length = response.headers.get("Content-Length")
            if length is not None:
                require(length.isascii() and length.isdigit(), "artifact_content_length_invalid")
                require(int(length) == ARCHIVE.size and int(length) <= MAX_ARCHIVE_BYTES,
                        "artifact_content_length_mismatch")
            with path.open("xb") as target:
                copy_checked(response, target, ARCHIVE, MAX_ARCHIVE_BYTES, deadline)
    except HTTPError:
        raise PreservationError("artifact_download_http_error") from None
    except URLError:
        raise PreservationError("artifact_download_transport_error") from None


def safe_zip_member(info):
    raw = info.orig_filename
    require(raw == info.filename and "\\" not in raw and not any(ord(c) < 32 for c in raw),
            "archive_member_name_unsafe")
    name = raw[:-1] if info.is_dir() else raw
    path = PurePosixPath(name)
    require(bool(name) and not path.is_absolute() and not PureWindowsPath(name).drive
            and not any(part in ("", ".", "..") for part in name.split("/"))
            and path.as_posix() == name, "archive_member_path_unsafe")
    mode = stat.S_IFMT(info.external_attr >> 16)
    require(mode in (0, stat.S_IFREG, stat.S_IFDIR), "archive_member_special_file_rejected")
    require(not info.flag_bits & 1, "encrypted_archive_member_rejected")
    require(info.file_size >= 0 and info.compress_size >= 0, "archive_member_size_invalid")
    return name


def extract_checked_apk(archive, target, apk_pin=APK):
    # No extractall: even safe unrelated entries are never copied to out/.
    with zipfile.ZipFile(archive) as source:
        members = source.infolist()
        require(0 < len(members) <= 4096, "archive_member_count_invalid")
        names = [safe_zip_member(info) for info in members]
        require(len(names) == len(set(names)), "archive_duplicate_paths_rejected")
        require(sum(info.file_size for info in members) <= MAX_UNCOMPRESSED_BYTES,
                "archive_uncompressed_size_limit")
        matching = [info for info in members if info.filename == SOURCE_APK]
        require(len(matching) == 1 and not matching[0].is_dir(), "exact_candidate_apk_member_required")
        require(matching[0].file_size == apk_pin.size, "apk_archive_member_size_mismatch")
        require(source.testzip() is None, "archive_crc_mismatch")
        with source.open(matching[0], "r") as contents, target.open("xb") as destination:
            copy_checked(contents, destination, apk_pin, apk_pin.size)
    require(target.stat().st_size == apk_pin.size and digest(target) == apk_pin.sha256,
            "staged_apk_identity_mismatch")


def publish_local_files(staged_apk, stage, out, preserved):
    # All bytes were validated before the first output replacement. The build
    # must succeed before deployment; write the public landing page last.
    for name, data in preserved.items():
        (stage/name).write_bytes(data)
    validate_test9(out)
    os.replace(staged_apk, out/OUTPUT_APK)
    for name in ("release.json", "sha256.txt", "index.html"):
        os.replace(stage/name, out/name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preserved-dir", type=Path, default=Path("preserved-consolidation-14"))
    parser.add_argument("--out", type=Path, default=Path("out"))
    args = parser.parse_args(argv)
    preserved = validate_preserved(args.preserved_dir)
    validate_test9(args.out)
    address = os.environ.get(SOURCE_ENV, "")
    require(bool(address), "consolidation_14_artifact_source_missing")
    safe_https_address(address)
    require(shutil.disk_usage(args.out.parent).free >= ARCHIVE.size+APK.size+16*CHUNK,
            "insufficient_space_for_pinned_archive_and_apk")
    # Stage beside out/, so no ZIP, temporary URL or failed download can become
    # a published output. Same filesystem permits atomic per-file replacement.
    with tempfile.TemporaryDirectory(prefix="emotion-consolidation-14-", dir=args.out.parent) as temp:
        stage = Path(temp)
        archive, staged_apk = stage/"build.zip", stage/OUTPUT_APK
        download_archive(address, archive)
        extract_checked_apk(archive, staged_apk)
        publish_local_files(staged_apk, stage, args.out, preserved)
    print(json.dumps({"status": "preserved_consolidation_14_with_separate_test9_link",
        "file": OUTPUT_APK, "bytes": APK.size, "sha256": APK.sha256,
        "versionCode": 14, "archive_sha256": ARCHIVE.sha256,
        "preserved_release_sha256": PRESERVED_FILES["release.json"].sha256,
        "preserved_checksum_file_sha256": PRESERVED_FILES["sha256.txt"].sha256,
        "landing_sha256": hashlib.sha256(preserved["index.html"]).hexdigest(),
        "test9_path": "/live-test9/", "test9_measurements_validate_14": False,
        "source_address_logged": False}))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PreservationError as error:
        print(json.dumps({"status": "failed", "reason": str(error)}), file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:
        # Exception messages can contain redirect URLs or signed query strings.
        print(json.dumps({"status": "failed", "reason": "unexpected_preservation_error",
                          "error_type": type(error).__name__}), file=sys.stderr)
        raise SystemExit(1) from None
