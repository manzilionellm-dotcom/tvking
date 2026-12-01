"""Populate a disposable phone's clipboard through a foreground Activity and inspect actual recorded media."""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from PIL import Image
from avd_smoke import adb, controls, find, optical_controls, tap, PKG, route_witness
from observe import analyze

URL="http://127.0.0.1:18223/list.m3u"
out=Path(os.environ["BENCH_EVIDENCE"])/"mobile-features"
out.mkdir(exist_ok=True,parents=True)
def write(name,obj):
    (out/(name+".json")).write_text(json.dumps(obj,indent=2))
def screenshot(name):
    Image.open(io.BytesIO(adb("exec-out","screencap","-p"))).save(out/(name+".png"))
def clipboard(*, setup_only=False):
    if adb("shell","getprop","ro.kernel.qemu").strip()!=b"1": raise RuntimeError("fresh AVD required")
    root=Path(os.environ["ANDROID_HOME"])
    tools=sorted(root.glob("build-tools/*/apksigner"),key=lambda p:int(p.parent.name.split('.')[0]))[-1].parent
    jar=sorted(root.glob("platforms/android-*/android.jar"),key=lambda p:int(p.parent.name.split('-')[1]) if p.parent.name.split('-')[1].isdigit() else 0)[-1]
    manifest='<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="test.optical.clip"><uses-sdk android:minSdkVersion="24" android:targetSdkVersion="28"/><application><activity android:name=".Copy" android:exported="true"/></application></manifest>'
    source='''package test.optical.clip;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
public class Copy extends Activity {
 public void onWindowFocusChanged(boolean focused) {
  super.onWindowFocusChanged(focused);
  if (!focused) return;
  ClipboardManager manager=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
  manager.setPrimaryClip(ClipData.newPlainText("fixture","http://127.0.0.1:18223/list.m3u"));
  android.util.Log.i("OpticalClipboard","fixture write verified "+manager.hasPrimaryClip());
 }
}'''
    with tempfile.TemporaryDirectory() as work:
        d=Path(work)
        def run(*cmd): subprocess.run(list(map(str,cmd)),cwd=work,check=True,stdout=subprocess.DEVNULL)
        (d/"AndroidManifest.xml").write_text(manifest)
        (d/"Copy.java").write_text(source)
        run("javac","-source","8","-target","8","-cp",jar,"-d",d,"Copy.java")
        run(tools/"d8","--lib",jar,"--min-api","24","--output",d,d/"test/optical/clip/Copy.class")
        run(tools/"aapt","package","-f","-M","AndroidManifest.xml","-I",jar,"-F","unsigned.apk")
        with zipfile.ZipFile(d/"unsigned.apk","a") as z: z.write(d/"classes.dex","classes.dex")
        run(tools/"zipalign","4","unsigned.apk","aligned.apk")
        run("keytool","-genkeypair","-alias","fixture","-keystore","local.jks","-storepass","localfixture","-keypass","localfixture","-dname","CN=Local disposable test","-keyalg","RSA","-validity","1")
        run(tools/"apksigner","sign","--ks","local.jks","--ks-pass","pass:localfixture","--out","fixture.apk","aligned.apk")
        adb("install",str(d/"fixture.apk"))
    route_witness()
    adb("shell","am","start","-W","-n","test.optical.clip/.Copy")
    time.sleep(2)
    if b"fixture write verified true" not in adb("logcat","-d","-s","OpticalClipboard:I"):
        raise RuntimeError("fixture clipboard unverified")
    adb("shell","am","start","-W","-n",PKG+"/com.example.tv_king.MainActivity",timeout=60)
    data={"clipboard_present_before_first_launch":True}
    if setup_only:
        return data
    try:
        # The signed release may automatically import the foreground clipboard URL.
        try:
            try:
                first=find(r"bench\s*00001",8)
            except RuntimeError:
                live=find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",30)
                data["automatic_usable_home"]=True
                tap(live)
                first=find(r"bench\s*00001",30)
            tap(first)
            from interval_probe import sample
            witnessed=[]
            until=time.monotonic()+35
            while time.monotonic()<until:
                obs,_=sample(adb)
                m=obs["marker"]
                if m and m["channel"]==1 and (not witnessed or m["frame"]>witnessed[-1]["marker"]["frame"]): witnessed.append(obs)
                if len(witnessed)>=3: break
            data["automatically_imported_channel_witnesses"]=witnessed
            screenshot("automatic-import-result")
            write("clipboard",data)
            if len(witnessed)>=3 and os.environ.get("BENCH_CLIPBOARD_TV_OUTAGES")=="1":
                from outage_suite import run
                run(adb,out.parent)
            if len(witnessed)>=3 and os.environ.get("BENCH_STARTUP")=="1":
                from startup import run
                run(adb,out.parent,find,tap,"ZUNO")
            return
        except RuntimeError: pass
        btn=find(r"paste.*clipboard|paste.*link|use.*clipboard|import.*playlist|detected.*playlist",30)
        screenshot("offer")
        data["offered_label"]=btn[0]
        tap(btn)
        time.sleep(2)
        screenshot("after-accept")
        items=controls()+optical_controls()
        data["field_contains_exact_url"]=any(URL in i[0] for i in items)
        data["home_live_visible"]=any(i[0] in ("live","live tv","direct") for i in items)
    except (RuntimeError,subprocess.SubprocessError) as e:
        screenshot("unclassified-first-launch")
        data["incomplete"]=str(e)
    write("clipboard",data)
def recording():
    def paths():
        return set(adb("shell","find /sdcard/Movies /sdcard/Download /sdcard/Android/data/"+PKG+"/files -type f 2>/dev/null || true").decode(errors="replace").splitlines())
    before=paths()
    adb("shell","input","keyevent","KEYCODE_R")
    time.sleep(3)
    screenshot("after-record-control")
    time.sleep(14)
    adb("shell","input","keyevent","KEYCODE_R")
    time.sleep(12)
    adb("shell","input","keyevent","BACK")
    time.sleep(5)
    results=[]
    for path in sorted(paths()-before):
        if not path.startswith("/sdcard/") or Path(path).suffix.lower() not in (".ts",".mp4",".mkv",".m4v"): continue
        file=out/("export"+str(len(results))+Path(path).suffix)
        adb("pull",path,str(file))
        probe=subprocess.run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(file)],capture_output=True)
        data={"bytes":file.stat().st_size,"file":file.name,"public_movies":path.startswith("/sdcard/Movies/")}
        if probe.returncode==0:
            metadata=json.loads(probe.stdout)
            data["streams"]=[s["codec_name"] for s in metadata["streams"]]
            data["duration_s"]=metadata["format"].get("duration")
            try: data["content"]=analyze(file,1,0,120,out/(file.stem+"-frames.csv"),None)
            except Exception as e: data["content_error"]=type(e).__name__
        results.append(data)
    write("export",{"record_control":"KEYCODE_R", "files":results})
if __name__=="__main__": clipboard()
