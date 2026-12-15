"""Relais Android public ZUNO. Ni clé de signature, ni exécution du contenu reçu."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import zipfile

REPO = "manzilionellm-dotcom/tvking"
BRANCH = "zuno-android-stable"
CERT = "5145b8e019f6d5fb96a207f2e73673fd954f799966fd598889211556cbdf9e61"
PACKAGE = "com.sevenmotion.tv.seven_tv"
FIRST = "846c85a63d406edc7af3fbb298487a98301726fae2dcc8b70f534984a2ccbdf1"
FIRST_CODE = 1794999784

def require(ok, reason):
    if not ok:
        raise SystemExit(reason)

def call(*args, data=None):
    return subprocess.check_output(args, input=data, text=True).strip()

def api(path, body=None, method="POST"):
    args = ["gh", "api", f"repos/{REPO}/{path}"]
    if body is None:
        return json.loads(call(*args))
    return json.loads(call(*args, "--method", method, "--input", "-", data=json.dumps(body)))

def sha(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()

def verify_identity(path, name, code):
    tools = Path(os.environ["ANDROID_HOME"]) / "build-tools"
    tools = max((x for x in tools.iterdir() if re.fullmatch(r"\d+\.\d+\.\d+", x.name)),
                key=lambda x: tuple(map(int, x.name.split("."))))
    proof = call(tools / "apksigner", "verify", "--verbose", "--print-certs",
                 "--print-certs-pem", path)
    certs = re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", proof, re.S)
    hashes = [hashlib.sha256(base64.b64decode(c)).hexdigest() for c in certs]
    require(hashes == [CERT] and "Number of signers: 1" in proof, "Mauvaise signature")
    info = call(tools / "aapt", "dump", "badging", path)
    fields = dict(re.findall(r"([A-Za-z]+)='([^']*)'", info.splitlines()[0]))
    require(fields.get("name") == PACKAGE and fields.get("versionName") == name
            and fields.get("versionCode") == str(code) and "application-debuggable" not in info,
            "Identité Android ou mode de compilation incorrect")
    manifest = call(tools / "aapt", "dump", "xmltree", path, "AndroidManifest.xml")
    require(all("android.intent.category." + c in manifest for c in ("LAUNCHER", "LEANBACK_LAUNCHER")),
            "Lanceur téléphone ou TV manquant")
    require(all(a in info for a in ("arm64-v8a", "armeabi-v7a", "x86_64")), "ABI manquante")
    print("APK vérifié", PACKAGE, name, code, CERT, flush=True)

def candidate(run):
    require(re.fullmatch(r"[1-9][0-9]{0,15}", run), "Run non numérique")
    src = api(f"actions/runs/{run}")
    commit = src["head_sha"]
    require(src["workflow_id"] == 403768966 and src["conclusion"] == "success"
            and src["path"] == ".github/workflows/build-zuno-play-editions.yml"
            and src["head_branch"] == "ccr-b93e1afd-gwirw0"
            and src["head_repository"]["full_name"] == REPO
            and src["event"] in ("push", "workflow_dispatch")
            and src["actor"]["login"] == src["triggering_actor"]["login"] == REPO.split("/")[0]
            and re.fullmatch("[0-9a-f]{40}", commit), "Source non autorisée")
    assets = api(f"actions/runs/{run}/artifacts?per_page=100")["artifacts"]
    selected = [a for a in assets if a["name"] == "zuno-play-auto-" + commit and not a["expired"]]
    if not selected and os.environ.get("GITHUB_EVENT_NAME") == "workflow_run":
        print("Édition non universelle ignorée")
        return
    require(len(selected) == 1, "Artefact universel absent ou ambigu")
    art = selected[0]
    with open("signed.zip", "wb") as file:
        subprocess.run(["gh", "api", f"repos/{REPO}/actions/artifacts/{art['id']}/zip"],
                       check=True, stdout=file)
    require("sha256:" + sha("signed.zip") == art["digest"], "Archive non conforme")
    with zipfile.ZipFile("signed.zip") as archive:
        files = [x for x in archive.namelist() if re.fullmatch(r"ZUNO-auto-[1-9][0-9]{0,8}\.apk", x)]
        require(len(files) == 1, "APK universel absent ou ambigu")
        apk = files[0]
        require(0 < archive.getinfo(apk).file_size <= 512*1024*1024
                and archive.getinfo(apk + ".json").file_size < 1000000, "Taille invalide")
        meta = json.loads(archive.read(apk + ".json"))
        name, code = meta["version_name"], meta["version_code"]
        require(meta["file"] == apk == f"ZUNO-auto-{name}.apk" and type(name) is str
                and type(code) is int and FIRST_CODE <= code <= 2100000000 and int(name) >= 125
                and meta["edition"] == "auto" and meta["source_sha"] == commit
                and meta["package"] == PACKAGE and meta["artifact_type"] == "universal-apk"
                and meta["signing_certificate_sha256"] == CERT, "Provenance incorrecte")
        archive.extract(apk)
    digest, size = sha(apk), Path(apk).stat().st_size
    require(digest == meta["sha256"], "Empreinte invalide")
    if code == FIRST_CODE or run == "49239993026":
        require((name, code, digest, size) == ("125", FIRST_CODE, FIRST, 128272449), "125 inattendue")
    verify_identity(apk, name, code)
    return dict(packageName=PACKAGE, versionName=name, versionCode=code, sha256=digest, size=size,
                certificateSha256=CERT, source=commit, buildRun=run, file=apk)

def release(item):
    apk = item["file"]
    tag = f"zuno-download-{item['versionName']}-{item['versionCode']}"
    commit = item["source"]
    asset = f"https://github.com/{REPO}/releases/download/{tag}/{apk}"
    Path("SHA256SUMS.txt").write_text(f"{item['sha256']}  {apk}\n")
    Path("zuno.json").write_text(json.dumps(item, indent=2) + "\n")
    names = [apk, "zuno.json", "SHA256SUMS.txt"]
    releases = json.loads(call("gh", "api", "--paginate", "--slurp", f"repos/{REPO}/releases?per_page=100"))
    found = [r for page in releases for r in page if r["tag_name"] == tag]
    require(len(found) <= 1, "Tag ambigu")
    if not found:
        notes = (f"Installation directe téléphone et Android TV. Code {item['versionCode']}. "
                 f"SHA-256 {item['sha256']}.\n\nPour une installation depuis Google Play, "
                 "effectuez la mise à jour dans Google Play. Les signatures sont différentes.")
        call("gh", "release", "create", tag, "--target", commit, "--draft", "--latest=false",
             "--title", f"ZUNO {item['versionName']} · Android TV et téléphone", "--notes", notes)
    rid = call("gh", "release", "view", tag, "--json", "apiUrl", "--jq", '.apiUrl | split("/") | last')
    rec = api(f"releases/{rid}")
    require(rec["target_commitish"] == commit and not rec["prerelease"], "Tag déjà utilisé")
    for name in names:
        if not any(a["name"] == name for a in rec["assets"]):
            require(rec["draft"], "Une version publique ne peut pas être remplacée")
            call("gh", "release", "upload", tag, name)
    uploads = api(f"releases/{rid}/assets")
    require(len(uploads) == len(names) and all(a["name"] in names and a["state"] == "uploaded"
            and a["digest"] == "sha256:" + sha(a["name"]) and a["size"] == Path(a["name"]).stat().st_size
            for a in uploads), "Échec de vérification des fichiers publiés")
    if rec["draft"]:
        call("gh", "release", "edit", tag, "--draft=false", "--latest=false")
    require(api(f"git/ref/tags/{tag}")["object"]["sha"] == commit, "Tag incorrect")
    call("curl", "-fsSL", "--proto", "=https", "--retry", "4", "--retry-all-errors",
         "--max-time", "180", asset, "-o", "public.apk")
    require(sha("public.apk") == item["sha256"], "Téléchargement public altéré")
    print("Téléchargement GitHub contrôlé", asset, item["sha256"], flush=True)

def main():
    item = candidate(os.environ["BUILD_RUN"])
    if not item:
        return
    # Une seule référence Git avance, après lecture du fichier public complet.
    refs = api(f"git/matching-refs/heads/{BRANCH}")
    parents = [r["object"]["sha"] for r in refs if r["ref"] == "refs/heads/" + BRANCH]
    if parents:
        previous = json.loads(base64.b64decode(api(f"contents/latest.json?ref={parents[0]}")["content"]))
        if item["versionCode"] < previous["versionCode"]:
            print("Version plus ancienne ignorée")
            return
        if item["versionCode"] == previous["versionCode"]:
            require(item["sha256"] == previous["sha256"], "Réutilisation du code interdite")
            print("Version publique déjà vérifiée")
            return
    release(item)
    tree = api("git/trees", {"tree": [dict(path="latest.json", mode="100644", type="blob",
                                            content=json.dumps(item, indent=2) + "\n")]})
    head = api("git/commits", dict(message="ZUNO Android " + item["versionName"] + " [skip ci]",
                                    tree=tree["sha"], parents=parents))
    if parents:
        api("git/refs/heads/" + BRANCH, dict(sha=head["sha"], force=False), "PATCH")
    else:
        api("git/refs", dict(ref="refs/heads/" + BRANCH, sha=head["sha"]))
    print("Version active", item, flush=True)

if __name__ == "__main__":
    main()
