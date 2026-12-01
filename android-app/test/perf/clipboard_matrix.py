"""Mesure la première configuration tactile sur des AVD jetables et des sources témoins."""
import base64
import collections
import http.server
import io
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from PIL import Image

PKG = os.environ["TEST_PACKAGE"]
OUT = pathlib.Path("proof")
OUT.mkdir(exist_ok=True)
DB = f"/data/user/0/{PKG}/app_flutter/tv_king.db"
ROOT = "http://127.0.0.1:18223"
VALID = ROOT + "/get.php?username=qa&password=test&output=ts&type=m3u_plus"
DENIED = VALID.replace("password=test", "password=denied")
DIRECT = ROOT + "/direct.m3u"
OTHER = ROOT + "/second.m3u"
EVENTS = []
RESULTS = {}
POPUP = re.compile(r"another method|try another|server is unavailable|connection failed|connecting\s*(?:…|\.\.\.)|use a different method", re.I)


def adb(*args, check=True, timeout=16):
    result = subprocess.run(["adb", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=check)
    return result.stdout


class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        uri = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(uri.query)
        action = query.get("action", [""])[0]
        authorized = query.get("password", [""])[0] == "test"
        EVENTS.append({"at": round(time.monotonic(), 3), "path": uri.path, "action": action, "authorized": authorized})
        code, mime = 200, "application/json"
        if uri.path == "/get.php":
            code, payload = 884, b""
            # La temporisation rend un éventuel écran transitoire observable.
            time.sleep(1.0)
        elif uri.path == "/player_api.php":
            if not action:
                obj = {"user_info": {"auth": int(authorized), "status": "Active" if authorized else "Disabled", "allowed_output_formats": ["ts","m3u8"]}, "server_info": {"url":"127.0.0.1","port":"18223","server_protocol":"http"}}
            elif not authorized:
                code, obj = 401, {}
            elif action == "get_live_categories":
                obj = [{"category_id":"1", "category_name":"Fixtures"}]
            elif action == "get_live_streams":
                obj = [{"num":i,"stream_type":"live","name":f"Matrix API {i}","stream_id":i,"category_id":"1"} for i in [1,2]]
            else:
                obj = []
            payload = json.dumps(obj).encode()
        elif uri.path in ("/direct.m3u", "/second.m3u"):
            name = "Direct" if uri.path == "/direct.m3u" else "Other"
            mime = "audio/x-mpegurl"
            payload = ("#EXTM3U\n" + "".join(f'#EXTINF:-1 group-title="Fixtures",Matrix {name} {i}\n{ROOT}/{i}.ts\n' for i in [1,2])).encode()
        elif uri.path.endswith(".m3u8"):
            mime = "application/vnd.apple.mpegurl"
            payload = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:12\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:12,\n{ROOT}/1.ts\n#EXT-X-ENDLIST\n").encode()
        elif uri.path.endswith(".ts") or re.search(r"/qa/test/[12]$",uri.path):
            mime = "video/mp2t"
            payload = pathlib.Path("qa.ts").read_bytes()
        else:
            code, payload = 404, b""
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


def build_clip():
    sdk = pathlib.Path(os.environ["ANDROID_HOME"])
    tools = max(sdk.glob("build-tools/*/apksigner"), key=lambda p: tuple(int(n) for n in re.findall(r"\d+",p.parent.name))).parent
    jar = max((p for p in sdk.glob("platforms/android-*/android.jar") if p.parent.name.split("-")[-1].isdigit()), key=lambda p:int(p.parent.name.split("-")[-1]))
    with tempfile.TemporaryDirectory() as work:
        d=pathlib.Path(work)
        def run(*cmd):
            subprocess.run([str(x) for x in cmd],cwd=d,check=True)
        (d/"AndroidManifest.xml").write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="test.optical.clip"><uses-sdk android:minSdkVersion="24" android:targetSdkVersion="30"/><application><activity android:name=".Copy" android:exported="true"/></application></manifest>')
        (d/"Copy.java").write_text("""package test.optical.clip;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.util.Base64;
public class Copy extends Activity {
 public void onWindowFocusChanged(boolean focused) {
  super.onWindowFocusChanged(focused);
  if (!focused) return;
  String value=new String(Base64.decode(getIntent().getStringExtra("b64"),Base64.DEFAULT));
  ClipboardManager c=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
  c.setPrimaryClip(ClipData.newPlainText("fixture",value));
  android.util.Log.i("MatrixClipboard","verified="+value.contentEquals(c.getPrimaryClip().getItemAt(0).getText()));
 }
}""")
        run("javac","-source","8","-target","8","-cp",jar,"-d",d,"Copy.java")
        run(tools/"d8","--lib",jar,"--min-api","24","--output",d,d/"test/optical/clip/Copy.class")
        run(tools/"aapt","package","-f","-M","AndroidManifest.xml","-I",jar,"-F","unsigned.apk")
        with zipfile.ZipFile(d/"unsigned.apk","a") as z:
            z.write(d/"classes.dex","classes.dex")
        run(tools/"zipalign","4","unsigned.apk","aligned.apk")
        run("keytool","-genkeypair","-alias","fixture","-keystore","local.jks","-storepass","localfixture","-keypass","localfixture","-dname","CN=Local disposable test","-keyalg","RSA","-validity","1")
        run(tools/"apksigner","sign","--ks","local.jks","--ks-pass","pass:localfixture","--out","fixture.apk","aligned.apk")
        adb("install",str(d/"fixture.apk"))


def preload(value):
    adb("shell","am","force-stop","test.optical.clip")
    adb("logcat","-c")
    encoded = base64.b64encode(value.encode()).decode()
    adb("shell","am","start","-W","-n","test.optical.clip/.Copy","--es","b64",encoded)
    for _ in range(10):
        if b"verified=true" in adb("logcat","-d","-s","MatrixClipboard:I"):
            return
        time.sleep(0.5)
    raise RuntimeError("Clipboard fixture readback failed")


def start():
    adb("shell","am","start","-W","-n",PKG+"/com.example.tv_king.MainActivity",timeout=40)


def source():
    # Lire la base de l'AVD, y compris les transactions validées dans son WAL.
    with tempfile.TemporaryDirectory() as tmp:
        db = pathlib.Path(tmp)/"source.db"
        subprocess.run(["adb","pull", DB, str(db)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if not db.exists():return []
        subprocess.run(["adb","pull", DB+"-wal", str(db)+"-wal"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with sqlite3.connect(db) as con:
                return list(con.execute("select p.id,c.name from playlists p join channels c on c.playlist_id=p.id where p.is_active=1 order by c.name"))
        except sqlite3.Error:
            return []


def labels():
    adb("shell","rm","-f","/sdcard/qa.xml")
    adb("shell","uiautomator","dump","/sdcard/qa.xml",timeout=8,check=False)
    xml = adb("shell","cat","/sdcard/qa.xml",check=False)
    try:
        tree=ET.fromstring(xml)
    except ET.ParseError:
        return []
    return [(n.get("text","")+"\n"+n.get("content-desc",""),n.get("bounds","")) for n in tree.iter("node")]


def inspect(scenario, until, condition):
    history=[]
    end=time.monotonic()+until
    while time.monotonic()<end:
        try:
            items=labels()
        except subprocess.TimeoutExpired:
            items=[]
        text="\n".join(label for label, _ in items)
        if not text.strip():
            # Les transitions Flutter peuvent omettre l'arbre. Contrôle optique indépendant.
            try:
                raw=adb("exec-out","screencap","-p",timeout=8)
                opt=subprocess.run(["tesseract","stdin","stdout","--psm","11"],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8)
                text=opt.stdout.decode(errors="replace").strip()
            except (OSError,subprocess.SubprocessError):
                pass
        db=source()
        history.append({"at":round(time.monotonic(),2),"ui":text,"db":db})
        if condition(text,db):
            break
        time.sleep(0.4)
    (OUT/(scenario+".json")).write_text(json.dumps(history,indent=2))
    try:
        (OUT/(scenario+".png")).write_bytes(adb("exec-out","screencap","-p",timeout=30))
    except subprocess.SubprocessError:
        # L'arbre UI et les comptes SQLite restent disponibles si le compositeur a saturé.
        pass
    return {"passed":bool(history and condition(history[-1]["ui"], history[-1]["db"])),
            "samples":len(history), "readable_samples":sum(bool(i["ui"].strip()) for i in history),
            "visible_status_labels":sorted({m.group(0) for i in history for m in POPUP.finditer(i["ui"])}),
            "last_catalogue":history[-1]["db"] if history else []}


def expect(name):
    return lambda text,db: bool(text.strip()) and [row[1] for row in db]==[f"Matrix {name} 1", f"Matrix {name} 2"]


def manual(text,db):
    return "m3u" in text.lower() and "xtream" in text.lower() and not db


def home(text,db):
    return bool(db and re.search(r"matrix (api|direct) 1|(?:^|\n)(?:live|live tv|direct)(?:\n|$)",text,re.I))


def tap_label(regex, timeout):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            targets=labels()
        except subprocess.TimeoutExpired:
            targets=[]
        for label,bounds in targets:
            if re.search(regex,label,re.I):
                coords=[int(x) for x in re.findall(r"\d+",bounds)]
                if len(coords)==4:
                    l,t,r,b=coords
                    adb("shell","input","tap",str((l+r)//2),str((t+b)//2))
                    return True
        time.sleep(0.3)
    return False


def playback_after_import():
    # Premier appui seulement APRÈS confirmation du catalogue déjà actif.
    navigation = []
    if not tap_label(r"Matrix API 1(?:\n|$)",4):
        navigation.append(("Direct",tap_label(r"(?:^|\n)(?:live|live tv|direct)(?:\n|$)",15)))
        navigation.append(("Chaîne",tap_label(r"Matrix API 1(?:\n|$)",16)))
    else:
        navigation.append(("Chaîne",True))
    # Les trois repères couleur viennent de la vidéo témoin, pas du texte de l'app.
    observed=[]
    end=time.monotonic()+23
    while time.monotonic()<end:
        try:
            data=adb("exec-out","screencap","-p",timeout=15)
        except subprocess.SubprocessError:
            continue
        img=Image.open(io.BytesIO(data)).convert("RGB")
        if img.width>img.height:
            line=[img.getpixel((int(img.width*x),img.height//2)) for x in (0.25,0.5,0.75)]
            a,b,c=line
            match=(a[0]>160 and a[1]<90 and a[2]<90 and b[0]>160 and b[1]>160 and b[2]<90 and c[0]<90 and c[1]>160 and c[2]>160)
            if match:
                crop=img.crop((img.width//4,img.height//4,3*img.width//4,5*img.height//12)).resize((40,16))
                signature=bytes(x//16 for x in crop.tobytes())
                if all(signature!=x for x in observed):
                    observed.append(signature)
                    (OUT/f"api-fullscreen-{len(observed)}.png").write_bytes(data)
                if len(observed)>=3: break
        time.sleep(0.4)
    return {"navigation":navigation,"distinct_fullscreen_witnesses":len(observed),
            "provider_video_requested":any(e["path"].endswith((".m3u8",".ts")) or re.search(r"/qa/test/[12]$",e["path"]) for e in EVENTS)}

def main():
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1":
        raise RuntimeError("Only disposable emulators are supported")
    build_clip()
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1",18223),Provider).serve_forever,daemon=True).start()
    adb("reverse","tcp:18223","tcp:18223")
    # Une réinitialisation ne cible que l'appli de ce téléphone virtuel.
    adb("shell","pm","clear",PKG)
    preload("not-a-playlist")
    start()
    RESULTS["manual"]=inspect("manual",55,manual)
    adb("shell","pm","clear",PKG)
    preload(VALID)
    start()
    RESULTS["exact_884_then_xtream"]=inspect("exact_884_then_xtream",55,expect("API"))
    RESULTS["api_seen"] = any(e["action"]=="get_live_streams" and e["authorized"] for e in EVENTS)
    RESULTS["get_884_seen"] = any(e["path"]=="/get.php" for e in EVENTS)
    if RESULTS["exact_884_then_xtream"]["passed"]:
        RESULTS["home_after_api"]=inspect("home_after_api",55,home)
        RESULTS["playback_after_api"] = playback_after_import()
        before=source()
        preload(OTHER)
        start()
        time.sleep(7)
        RESULTS["existing_source_kept"] = before==source() and not any(e["path"]=="/second.m3u" for e in EVENTS)
    adb("shell","pm","clear",PKG)
    preload(DIRECT)
    start()
    RESULTS["direct_m3u"]=inspect("direct_m3u",45,expect("Direct"))
    adb("shell","pm","clear",PKG)
    preload(DENIED)
    start()
    begin = time.monotonic()
    RESULTS["rejected_returns_form"]=inspect("rejected_returns_form",44,lambda text,db: time.monotonic()-begin>6 and manual(text,db))
    RESULTS["no_partial_source_after_denial"] = not source()
    preload(VALID)
    start()
    RESULTS["new_clip_after_denial"]=inspect("new_clip_after_denial",55,expect("API"))
    (OUT/"requests.json").write_text(json.dumps(EVENTS,indent=2))
    print(json.dumps(RESULTS,indent=2))
    (OUT/"summary.json").write_text(json.dumps(RESULTS,indent=2))
    if os.environ.get("REQUIRE_FIX")=="1":
        assert all(RESULTS[k]["passed"] for k in ("manual","exact_884_then_xtream","direct_m3u","rejected_returns_form","new_clip_after_denial","home_after_api"))
        assert RESULTS["existing_source_kept"] and RESULTS["api_seen"] and RESULTS["get_884_seen"]
        assert all(RESULTS[k]["readable_samples"] for k in ("exact_884_then_xtream","direct_m3u","rejected_returns_form"))
        assert not any(RESULTS[k]["visible_status_labels"] for k in ("exact_884_then_xtream","direct_m3u","rejected_returns_form","new_clip_after_denial"))

if __name__=="__main__":
    main()
