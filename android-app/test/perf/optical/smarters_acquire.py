"""Locate a signed public Smarters Mobile package for the synthetic playback bench."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from zipfile import ZipFile

pkg = "com.smarters.smarterspro"
cert_sha1 = "0f1c9155fa1e14b659c47559503369478fb1b23c"
cert_md5 = "2445681e5e96efa7af8bb9a120f1d8d0"
sdk = Path(os.environ["ANDROID_HOME"])/"build-tools"
build_tools = next(p for p in sorted(sdk.iterdir(), reverse=True) if (p/"apksigner").is_file())
dest = Path(os.environ["RUNNER_TEMP"])/"smarters"
dest.mkdir()
results = []
candidates = []
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"ZUNO compatibility bench (public catalog request)"}), timeout=28)
def status(src, msg):
    results.append({"store":src, "result":msg})
    print(src, msg, flush=True)
try:
    with get("https://ws75.aptoide.com/api/7/app/get/package_name="+pkg) as req:
        store = json.load(req)
    meta = store["nodes"]["meta"]["data"]
    file = meta["file"]
    if meta["package"] == pkg:
        urls = [file["path"]]
        urls.extend(split["path"] for split in file.get("splits", []) if split.get("path"))
        if all(urllib.parse.urlsplit(u).scheme=="https" for u in urls):
            candidates.append(("Aptoide",urls))
except Exception as e:
    status("Aptoide metadata", str(getattr(e,"code",type(e).__name__)))
candidates.append(("APKPure",["https://d.apkpure.net/b/XAPK/"+pkg+"?version=latest"]))
for store, urls in candidates:
    try:
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            for i,url in enumerate(urls):
                with get(url) as src, open(folder/f"input{i}", "wb") as target:
                    remaining=160*1024*1024
                    while remaining:
                        chunk=src.read(min(524288,remaining))
                        if not chunk: break
                        target.write(chunk)
                        remaining-=len(chunk)
                    if remaining==0: raise ValueError("archive size limit")
                p=folder/f"input{i}"
                with ZipFile(p) as z:
                    if "AndroidManifest.xml" in z.namelist():
                        p.rename(folder/f"part{i}.apk")
                    else:
                        for member in z.infolist():
                            if member.filename.endswith(".apk") and member.file_size<140*1024*1024:
                                with z.open(member) as a, open(folder/Path(member.filename).name,"wb") as b: shutil.copyfileobj(a,b)
            parts=sorted(folder.glob("*.apk"))
            if not parts: raise ValueError("empty package")
            records=[]
            for p in parts:
                checks=subprocess.check_output([build_tools/"apksigner","verify","--print-certs",p], text=True)
                badging=subprocess.check_output([build_tools/"aapt","dump","badging",p], text=True)
                if (cert_sha1 not in checks.lower() and cert_md5 not in checks.lower()) or f"name='{pkg}'" not in badging.splitlines()[0]:
                    raise ValueError("package or signing certificate does not match")
                records.append({"package":badging.splitlines()[0], "apk":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"architecture":next((l for l in badging.splitlines() if l.startswith("native-code:")),"")})
            for p in parts: shutil.copy2(p,dest/p.name)
            status(store,"matched package and signing certificate")
            results.append({"source":store,"files":records})
            break
    except Exception as e:
        status(store,str(getattr(e,"code",type(e).__name__)))
Path("smarters-provenance.json").write_text(json.dumps(results,indent=2))
