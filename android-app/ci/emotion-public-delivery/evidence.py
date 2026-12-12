#!/usr/bin/env python3
"""Publish only SHA-pinned, already-filtered synthetic QA evidence."""
import os, json, pathlib, hashlib, urllib.request, zipfile, io, base64
specs = [
 ("phone","EMOTION_QA_PHONE_SOURCE","e5f4cc1e0a00c1ef7300438c6d3c821c711df706a408f1c96b6cb469cff96b44",16614631987),
 ("tv","EMOTION_QA_TV_SOURCE","6fbad3031fce45b13fd5f0c56cbd2622573ed68a9dc8e4ffb722b01288fd0aef",16614871918)]
root = pathlib.Path("out/evidence")
root.mkdir(parents=True, exist_ok=True)
manifest = {"run_id":48968629722,"private_source_used":False,"media":"Local synthetic FFmpeg test patterns only","platforms":{}}
for profile, key, expected, artifact_id in specs:
    with urllib.request.urlopen(os.environ[key], timeout=60) as response:
        data = response.read(32*1024*1024)
    assert hashlib.sha256(data).hexdigest() == expected, "Evidence archive hash mismatch"
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert archive.testzip() is None, "Evidence CRC failure"
    paths = []
    destination = root/profile
    for entry in archive.infolist():
        path = pathlib.PurePosixPath(entry.filename)
        assert not path.is_absolute() and ".." not in path.parts, "Invalid evidence path"
        if entry.is_dir():
            continue
        assert path.suffix.lower() in {".json",".jsonl",".csv",".md",".png",".jpg",".jpeg",".mp4",".txt"}, "Unexpected evidence type"
        assert entry.file_size <= 24*1024*1024, "Unexpected evidence size"
        target = destination/path
        target.parent.mkdir(parents=True, exist_ok=True)
        content = archive.read(entry)
        target.write_bytes(content)
        paths.append(str(path))
        if path.suffix.lower() == ".png":
            # Byte-preserving image transport for a read-only evidence viewer.
            target.with_suffix(".png.json").write_text(json.dumps({"image_url":"data:image/png;base64,"+base64.b64encode(content).decode()}))
    manifest["platforms"][profile] = {"artifact_id":artifact_id,"archive_sha256":expected,"files":sorted(paths)}
(root/"index.json").write_text(json.dumps(manifest, indent=2)+"\n")
print("SYNTHETIC_EVIDENCE_EXPORTED", json.dumps({k:len(v["files"]) for k,v in manifest["platforms"].items()}))
