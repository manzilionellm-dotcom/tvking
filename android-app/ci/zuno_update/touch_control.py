"""Drive the ZUNO handset release-control APK on a fresh seeded Android AVD."""

import io
import json
import csv
import shutil
from PIL import Image, ImageDraw, ImageFilter, ImageChops
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

PKG = "com.sevenmotion.tv.seven_tv"
serial = os.environ.get("ANDROID_SERIAL", "")
out = Path(os.environ.get("HANDSET_EVIDENCE", "handset-touch-proof"))
out.mkdir(exist_ok=True, parents=True)
ui_path = "/data/local/tmp/zuno-touch-hierarchy.xml"
log_path = f"/data/user/0/{PKG}/files/blackbox.log"

live = ("live", "direct")
settings = ("settings", "réglages")
movies = ("movies", "films")
series = ("series", "séries")
sources = ("my sources", "mes sources")
settings_labels = ("extras", "en plus", "my device", "mon appareil",
                   "on startup", "au démarrage", "remote", "télécommande")
fixture = "zuno visual proof"
proof = {}


def adb(*args, timeout=15, check=True):
    return subprocess.run(["adb", "-s", serial, *args], capture_output=True,
                          timeout=timeout, check=check).stdout


def shell(*args, timeout=13):
    return adb("shell", *args, timeout=timeout).decode(errors="replace").strip()


def png():
    try:
        shot=adb("exec-out","screencap","-p",timeout=28)
    except subprocess.TimeoutExpired:
        device_path="/data/local/tmp/zuno-handset-screenshot.png"
        adb("shell","screencap","-p",device_path,timeout=22)
        shot=adb("exec-out","cat",device_path,timeout=18)
    if shot[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("Invalid emulator screenshot.")
    return shot, struct.unpack(">II", shot[16:24])


def hierarchy():
    adb("shell", "rm", "-f", ui_path)
    adb("shell", "uiautomator", "dump", ui_path, timeout=12)
    data = adb("exec-out", "cat", ui_path, check=False)
    root = ET.fromstring(data)
    nodes = []
    for e in root.iter("node"):
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", e.get("bounds", ""))
        if bounds is None:
            continue
        x1, y1, x2, y2 = map(int, bounds.groups())
        if x2 <= x1 or y2 <= y1:
            continue
        labels = {line.strip().casefold() for attr in ("text", "content-desc")
                  for line in e.get(attr, "").splitlines() if line.strip()}
        # Android exposes Flutter input labels as hint or comma-joined content descriptions.
        hint=e.get("hint","").strip().casefold()
        if hint: labels.add(hint)
        raw=" ".join(sorted(labels))
        for word in ("username","identifiant","password","mot de passe","server","serveur","m3u url","url m3u"):
            if re.search(r"(?<!\w)"+re.escape(word)+r"(?!\w)",raw):
                labels.add(word)
        if e.get("class","").endswith("EditText"):
            labels.add("[edit]")
        if e.get("password","")=="true":
            labels.add("[password]")
        nodes.append((e.get("package", ""), labels, (x1, y1, x2, y2), e.get("clickable") == "true"))
    return nodes


def optical_nodes(shot):
    if not shutil.which("tesseract") or not native_foreground(): return []
    # Use the composite from this synthetic emulator and retain only known navigation labels.
    data=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm","11","tsv"],
                        input=shot,capture_output=True,timeout=20,check=True).stdout.decode(errors="replace")
    groups={}
    for word in csv.DictReader(io.StringIO(data),delimiter="\t"):
        if word.get("level")!="5" or not word.get("text","").strip(): continue
        key=(word["block_num"],word["par_num"],word["line_num"])
        groups.setdefault(key,[]).append(word)
    options=set(live+settings+movies+series+sources+settings_labels+
                ("my sources","m3u / url","xtream codes","zuno visual proof","settings","general","my device","home"))
    nodes=[]
    for words in groups.values():
        tx=" ".join(w["text"] for w in words).casefold()
        labels={label for label in options if re.search(r"(?<!\w)"+re.escape(label)+r"(?!\w)",tx)}
        if not labels: continue
        coords=[(int(w["left"]),int(w["top"]),int(w["left"])+int(w["width"]),int(w["top"])+int(w["height"])) for w in words]
        nodes.append((PKG,labels,(min(c[0] for c in coords), min(c[1] for c in coords),
                                  max(c[2] for c in coords),max(c[3] for c in coords)),False))
    return nodes

def click(bounds):
    x1, y1, x2, y2 = bounds
    shell("input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))


def matches(nodes, words):
    allowed = set(words)
    return [n for n in nodes if n[0] == PKG and n[1] & allowed]


def home(nodes):
    groups = (live, movies, series, sources, settings)
    return sum(bool(matches(nodes, g)) for g in groups) >= 3


def native_foreground():
    lines = shell("dumpsys", "activity", "activities").splitlines()
    return any(PKG in line and ("mResumedActivity" in line or
               "topResumedActivity" in line or "ResumedActivity:" in line) for line in lines)


def live_page(nodes):
    if any(fixture in label for pkg, names, _, _ in nodes if pkg == PKG for label in names):
        return "fixture channel in Live"
    notes = adb("exec-out", "cat", log_path, check=False).decode(errors="replace")
    routes = re.findall(r"\[SCREEN\] Direct (ouvert|fermé)", notes)
    if routes and routes[-1] == "ouvert" and not home(nodes):
        return "ZUNO Live route event"
    return None


def observation(name, shot=None, nodes=None):
    # All installed data is synthetic. Mask on-screen addresses, tokens and credential fields.
    if shot is None:
        shot,_=png()
    if nodes is None:
        try:
            nodes=hierarchy()
        except (subprocess.SubprocessError, ET.ParseError, RuntimeError, OSError):
            nodes=[]
    im=Image.open(io.BytesIO(shot)).convert("RGB")
    pen=ImageDraw.Draw(im)
    if nodes:
        for _, labels, rect, _ in nodes:
            combined=" ".join(labels)
            if re.search(r"(?:[0-9a-f]{2}[:-]){4}|\d{6,}|https?://|@[a-z]|\b(?:mac|identifiant|password|secret|credentials)\b",combined):
                # Window-sized parent descriptions often aggregate children, so use child geometry.
                if (rect[2]-rect[0])*(rect[3]-rect[1])<im.width*im.height*.65:
                    pen.rectangle(rect,fill=(75,75,75))
    else:
        im=im.filter(ImageFilter.GaussianBlur(9))
    im.thumbnail((800,800))
    stem=re.sub(r"[^a-z0-9]+","-",name.casefold()).strip("-")
    im.save(out/(stem+".jpg"),quality=84)
    known=set(live+movies+series+sources+settings+settings_labels+("xtream codes","m3u / url","server","serveur","username","identifiant","password","mot de passe","m3u url","url m3u","[edit]","[password]","back","retour","cast to a tv","got it","ok","quit","exit","cancel","zuno visual proof"))
    visible=[{"words":sorted(labels&known),"bounds":rect} for pkg,labels,rect,_ in nodes if pkg==PKG and labels&known]
    android=[l.strip()[:230] for l in shell("dumpsys","window").splitlines() if re.search(r"mCurrentFocus|mLastOrientationSource|mCurrentAppOrientation|mUserRotation=|mFocusedApp=",l)]
    notes=adb("exec-out","cat",log_path,check=False).decode(errors="replace")
    routes = re.findall(r"\[SCREEN\] (Accueil|Direct ouvert|Direct fermé|Lecteur ouvert|Lecteur fermé)",notes)
    proof[name+" probe"]={"known_fields":visible[:35],"app_nodes":sum(pkg==PKG for pkg,*_ in nodes),
                           "android_window":android[-10:],"recent_routes":routes[-10:],"picture":stem+".jpg"}
    return nodes

def wait_view(name, orientation, predicate, limit=95):
    until = time.monotonic() + limit
    last = None
    recorded=False
    while time.monotonic() < until:
        try:
            shot, (w, h) = png()
            if (w > h) != (orientation == "landscape") or w == h:
                last=f"{w}x{h}, expected {orientation}"
                if not recorded and time.monotonic()+limit-8 < until:
                    observation(name+" start", shot)
                    recorded=True
                time.sleep(.75)
                continue
            source="Android hierarchy"
            try:
                nodes=hierarchy()
            except (ET.ParseError,subprocess.SubprocessError):
                nodes=[]
            if not nodes and name not in ("fresh M3U input","fresh Xtream fields"):
                shot,(w,h)=png()
                nodes=optical_nodes(shot)
                source="screen OCR"
            # On a fresh sandbox image this can be the notification, immersive mode,
            # or Play services prompt. Click only the known OS dismissal controls.
            for pkg, labels, bounds, _ in nodes:
                if pkg in {"com.android.systemui", "com.google.android.permissioncontroller",
                           "com.android.permissioncontroller"} and labels & {"got it", "ok", "allow",
                                                                           "while using the app", "compris"}:
                    click(bounds)
                    time.sleep(.5)
                    break
            else:
                evidence = predicate(nodes)
                if evidence and native_foreground():
                    proof[name] = {"pixels": [w, h], "orientation": orientation, "source":source,
                                   "evidence": evidence if isinstance(evidence, str) else "UI labels"}
                    if name in ("launch home","fresh handset source form","fresh Xtream fields","Live open","Settings open","large screen home","home rotated landscape"):
                        observation(name,None,nodes)
                    print(name, orientation, f"{w}x{h}", proof[name]["evidence"], flush=True)
                    return nodes
            last = f"{w}x{h}, app nodes={sum(n[0] == PKG for n in nodes)}"
        except (subprocess.SubprocessError, ET.ParseError, RuntimeError, OSError) as err:
            last = type(err).__name__
        time.sleep(.65)
    observation(name+" timeout")
    raise RuntimeError(f"{name} verification expired ({last}).")


def tap_home_tile(words, name, nodes):
    # Prefer the clickable Flutter semantics node but the text node occupies the
    # same physical tap target when an Android accessibility wrapper is used.
    for _ in range(5):
        choices = matches(nodes, words)
        if choices:
            picked = sorted(choices, key=lambda n: (not n[3], n[2][1]))[0]
            click(picked[2])
            proof[name] = {"action": "touch", "tile": next(iter(picked[1] & set(words))), "bounds": picked[2]}
            return
        _, (w, h) = png()
        shell("input", "swipe", str(w // 2), str(h * 3 // 4),
              str(w // 2), str(h // 3), "400")
        time.sleep(.8)
        try:
            nodes = hierarchy()
        except (subprocess.SubprocessError, ET.ParseError):
            nodes = []
    raise RuntimeError(f"No actionable {name} tile in handset home.")


def rotation(which):
    shell("settings", "put", "system", "accelerometer_rotation", "0")
    shell("settings", "put", "system", "user_rotation", str(which))
    # wm user-rotation is available on both image versions. The system
    # orientation field is set above as well for older window managers.
    adb("shell", "wm", "user-rotation", "lock", str(which), check=False)


def back():
    shell("input", "keyevent", "KEYCODE_BACK")

def freely_rotating_phone():
    adb("emu","sensor","set","acceleration","0:9.81:0")
    shell("settings","put","system","accelerometer_rotation","1")
    adb("shell","wm","user-rotation","free",check=False)
    proof["portrait sensor"]={"acceleration":adb("emu","sensor","get","acceleration").decode()[:120],
                              "user_mode":shell("settings","get","system","accelerometer_rotation")}

def verify_back(name, problems, lock_mode=True):
    back()
    try:
        return wait_view(name,"portrait",home,26)
    except RuntimeError:
        _, (width,height)=png()
        nodes=observation(name+" observed")
        if home(nodes) and width>height:
            problems.append(name+": Android returned to the home, still in landscape.")
        else:
            problems.append(name+": home was not observed after one Android Back.")
            # Keep evidence of whether a child/dialog received the first Back instead of the page.
            if not home(nodes):
                back()
        # Recover only from this synthetic state to test the remaining independent routes.
        rotation(0)
        if not lock_mode: freely_rotating_phone()
        return wait_view(name+" after lab orientation recovery","portrait",home,50)



def ime_window():
    # Read the live InputMethod window, excluding stale histories from dumpsys input_method.
    raw=shell("dumpsys","window","windows")
    blocks=re.split(r"(?=Window #\d+ Window\{)", raw)
    for block in blocks:
        header=block.partition("\n")[0]
        if not re.search(r"Window #\d+ Window\{[^}]* (?:InputMethod|InputMethodDialog)\}",header):
            continue
        visible=re.search(r"\bisVisible=(true|false)\b",block)
        shown=re.search(r"Surface:.*?shown=(true|false)",block)
        view=re.search(r"mViewVisibility=(0x[0-9a-f]+)",block)
        current=(visible.group(1)=="true" if visible else False) or (shown is not None and shown.group(1)=="true")
        if view is not None and view.group(1)!="0x0":
            current=False
        frame=re.search(r"(?:mFrame|\bframe)=\[(\d+),(\d+)\]\[(\d+),(\d+)\]",block)
        return {"visible":bool(current),"frame":list(map(int,frame.groups())) if frame else None,
                "surface_shown":shown.group(1) if shown else None,"view_flag":view.group(1) if view else None}
    return {"visible":False,"frame":None,"surface_shown":None,"view_flag":None}

def visible_ime():
    return ime_window()["visible"]

def visible_keyboard_band(before, after):
    # The InputMethod window may fill most of the screen with transparent decor.
    # Measure the broad connected changed band in the composited image itself.
    base=Image.open(io.BytesIO(before)).convert("RGB")
    active=Image.open(io.BytesIO(after)).convert("RGB")
    if base.size!=active.size: return None
    w,h=base.size
    vertical=360
    area=(w//9,h//4,w*8//9,h)
    base=base.crop(area).resize((90,vertical))
    active=active.crop(area).resize((90,vertical))
    difference=ImageChops.difference(base,active)
    changed=[]
    for y in range(vertical):
        fraction=sum(max(difference.getpixel((x,y)))>37 for x in range(90))/90
        changed.append(fraction>=.58)
    spans=[]
    start=None
    last=None
    for y,is_changed in enumerate(changed):
        if is_changed:
            if start is None: start=y
            last=y
        if start is not None and (y-last>=6 or y==vertical-1):
            if last-start>=vertical*.15: spans.append((start,last))
            start=last=None
    lower=[(y1,y2) for y1,y2 in spans if y2>=vertical*.60]
    if not lower: return None
    y1,y2=max(lower,key=lambda span:span[1]-span[0])
    return [round(h/4 + 3*h/4*y1/vertical),round(h/4 + 3*h/4*y2/vertical)]

def fresh_keyboard(nodes):
    shell("settings","put","secure","show_ime_with_hard_keyboard","1")
    field=matches(nodes,("m3u url","url m3u")) or matches(nodes,("[edit]",))
    if not field: raise RuntimeError("M3U text field unavailable.")
    # Capture the composed, empty form after the tab animation.
    time.sleep(.8)
    before,_=png()
    observation("M3U empty form immediately before IME",before,nodes)
    click(field[0][2])
    until=time.monotonic()+23
    while time.monotonic()<until and not visible_ime(): time.sleep(.3)
    if not visible_ime(): raise RuntimeError("InputMethod surface did not become visible.")
    measurements=[]
    keyboard_nodes=nodes
    after=None
    for _ in range(4):
        time.sleep(.7)
        keyboard_nodes=hierarchy()
        current=matches(keyboard_nodes,("m3u url","url m3u")) or matches(keyboard_nodes,("[edit]",))
        after,(w,h)=png()
        band=visible_keyboard_band(before,after)
        if current and band and w<h and native_foreground():
            measurements.append({"field":list(current[0][2]),"keyboard_band":band,"screen":[w,h]})
            if len(measurements)>=2 and abs(measurements[-2]["keyboard_band"][0]-band[0])<=h*.025: break
    observation("M3U Android IME open",after,keyboard_nodes)
    state=ime_window()
    proof["M3U keyboard deployed"]={"current_window":state,"measurements":measurements}
    if len(measurements)<2: raise RuntimeError("The visible keyboard band did not stabilize across two screenshots.")
    for m in measurements[-2:]:
        if m["field"][3]>=m["keyboard_band"][0]:
            raise RuntimeError("The input field overlaps the composited keyboard keys.")
    shell("input","text","https://example.invalid/fixture")
    typed=hierarchy()
    if not any("example.invalid/fixture" in label for pkg,labels,_,_ in typed if pkg==PKG for label in labels):
        raise RuntimeError("The synthetic URL was not present in the editable Android field.")
    proof["M3U test input"]={"field_received_synthetic_text":True,"source_submitted":False}
    before_back=ime_window()
    if before_back["visible"]: back()
    until=time.monotonic()+20
    while time.monotonic()<until and visible_ime(): time.sleep(.4)
    time.sleep(.45)
    after_back,_=png()
    observation("M3U Android IME after Back",after_back)
    band_after=visible_keyboard_band(before,after_back)
    proof["M3U keyboard dismissed"]={"current_window":ime_window(),"optical_band_after":band_after,
                                     "back_sent":before_back["visible"]}
    if visible_ime() or band_after is not None:
        raise RuntimeError("The current InputMethod or its composite is still visible after Back.")
    wait_view("M3U form after keyboard", "portrait", lambda ns: matches(ns, ("m3u / url",)))

def fresh_form():
    xtream=("xtream codes",)
    m3u=("m3u / url",)
    nodes=wait_view("fresh handset source form", "portrait",
                    lambda ns: matches(ns, xtream) and matches(ns, m3u), 140)
    tap_home_tile(xtream, "Xtream form tap", nodes)
    time.sleep(1.0)
    observation("after Xtream tap")
    nodes=wait_view("fresh Xtream fields", "portrait",
                    lambda ns: len(matches(ns,("[edit]",)))>=2 or any(matches(ns, group) for group in
                                   (("username","identifiant"), ("password","mot de passe"), ("server","serveur"))), 34)
    tap_home_tile(m3u, "M3U form tap", nodes)
    nodes=wait_view("fresh M3U input", "portrait", lambda ns: matches(ns, ("m3u url","url m3u")) or len(matches(ns,("[edit]",)))==1, 32)
    fresh_keyboard(nodes)

def cropped_settings_title():
    result={"title_seen":False,"focus":False}
    for i in range(6):
        time.sleep(1.1)
        raw,(w,h)=png()
        if w<h: continue
        result["focus"]=native_foreground()
        if not result["focus"]: continue
        im=Image.open(io.BytesIO(raw)).convert("RGB")
        region=im.crop((0,0,w*4//10,h*23//100))
        region.thumbnail((640,210))
        region.save(out/f"settings-title-{i}.png")
        data=io.BytesIO()
        region.save(data,format="PNG")
        try:
            ocr=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm","11"],
                               input=data.getvalue(),capture_output=True,timeout=6,
                               env={**os.environ,"OMP_THREAD_LIMIT":"1"},check=True).stdout.decode(errors="replace")
        except subprocess.SubprocessError:
            ocr=""
        result["pixels"]=[w,h]
        if re.search(r"\b(?:settings|réglages|paramètres)\b",ocr,re.I):
            result.update(title_seen=True,picture=f"settings-title-{i}.png")
            break
    proof["Settings selected portrait phone"]=result
    return result["title_seen"]

def remaining_api35(launch):
    # These were previously cut off when an animated settings screen withheld UiAutomator.
    # Start each independent trial at a known, foreground, landscape-capable phone hub.
    problems=[]
    def restart_heading(name, large=False, sensor=False):
        shell("wm","size","1200x1920" if large else "reset")
        shell("wm","density","240" if large else "reset")
        rotation(0)
        if sensor: freely_rotating_phone()
        shell("am","force-stop",PKG)
        time.sleep(1.5)
        shell("am","start","-W","-n",launch,timeout=45)
        return wait_view(name,"portrait",home,75)
    def locked_case():
        nodes=restart_heading("locked phone home")
        tap_home_tile(live,"locked phone Live tap",nodes)
        wait_view("locked phone Live","landscape",live_page,55)
        back()
        wait_view("locked phone Back home","portrait",home,45)
        rotation(1)
        wait_view("locked phone rotated landscape","landscape",home,40)
        rotation(0)
        wait_view("locked phone rotated portrait","portrait",home,40)
    def sensor_case():
        nodes=restart_heading("sensor phone home",sensor=True)
        tap_home_tile(live,"sensor phone Live tap",nodes)
        wait_view("sensor phone Live","landscape",live_page,50)
        back()
        wait_view("sensor phone Back home","portrait",home,40)
    def large_case():
        nodes=restart_heading("800dp phone home",large=True)
        if proof["800dp phone home"]["pixels"]!=[1200,1920]:
            raise RuntimeError("800dp phone geometry not granted.")
        proof["800dp phone home"]["width_dp"]=800
        tap_home_tile(live,"800dp phone Live tap",nodes)
        wait_view("800dp phone Live","landscape",live_page,55)
        back()
        wait_view("800dp phone Back home","portrait",home,45)
    def settings_case():
        nodes=restart_heading("settings trial phone home")
        tap_home_tile(settings,"settings trial touch",nodes)
        recognized=cropped_settings_title()
        back()
        wait_view("settings trial Back home","portrait",home,40)
        if not recognized: raise RuntimeError("Raw settings heading requires independent visual inspection.")
    for name,trial in (("locked and manual rotation",locked_case),("sensor",sensor_case),("800dp",large_case),("settings",settings_case)):
        try:
            trial()
            proof[name+" independent trial"]={"status":"pass"}
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError,ET.ParseError) as exc:
            problems.append(name+": "+str(exc))
            proof[name+" independent trial"]={"status":"fail","reason":str(exc)}
    if problems: raise RuntimeError("; ".join(problems))

def go():
    if not re.fullmatch(r"emulator-\d+", serial) or shell("getprop", "ro.kernel.qemu") != "1":
        raise RuntimeError("An isolated emulator serial is required.")
    api = int(shell("getprop", "ro.build.version.sdk"))
    if api not in (29, 35):
        raise RuntimeError("Expected Android 10 or Android 15.")
    expected = os.environ.get("HANDSET_CODE", "")
    if not re.fullmatch(r"[1-9][0-9]{0,9}", expected):
        raise RuntimeError("HANDSET_CODE must contain the expected Android version code.")
    actual = re.search(r"\bversionCode=([0-9]+)\b", shell("dumpsys", "package", PKG))
    if actual is None or actual.group(1) != expected:
        raise RuntimeError("Installed handset control version differs from HANDSET_CODE.")
    proof["version_code"] = int(expected)
    proof["api"] = api
    shell("svc", "power", "stayon", "true")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")
    rotation(0)
    shell("am", "force-stop", PKG)
    launch = shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                   "-c", "android.intent.category.LAUNCHER", PKG).splitlines()[-1]
    if not launch.startswith(PKG + "/"):
        raise RuntimeError("Android phone launcher did not resolve.")
    shell("am", "start", "-W", "-n", launch, timeout=40)
    if "--fresh" in sys.argv:
        fresh_form()
        return
    if os.environ.get("LAB_REMAINING_PHONE")=="1":
        remaining_api35(launch)
        return
    try:
        nodes = wait_view("launch home", "portrait", home, 65)
    except RuntimeError:
        # Keep the first failure. A cold restart on this disconnected emulator is a separate attempt.
        proof["seeded home retry"]={"action":"cold launch"}
        shell("am","force-stop",PKG)
        time.sleep(2)
        shell("am","start","-W","-n",launch,timeout=40)
        nodes=wait_view("launch home retry","portrait",home,90)
    tap_home_tile(live, "Live tap", nodes)
    wait_view("Live open", "landscape", live_page, 95)
    observation("Live before Android Back")
    problems=[]
    nodes=verify_back("Live back home (rotation locked)",problems)
    tap_home_tile(settings, "Settings tap", nodes)
    wait_view("Settings open", "landscape", lambda ns:
              any(label in settings_labels or any(label.startswith(t + " ·") for t in settings_labels)
                  for pkg, labels, _, _ in ns if pkg == PKG for label in labels) and not home(ns))
    verify_back("Settings back home (rotation locked)",problems)
    rotation(1)
    wait_view("home rotated landscape", "landscape", home)
    rotation(0)
    wait_view("home rotated portrait", "portrait", home)
    freely_rotating_phone()
    nodes=wait_view("home with upright physical sensor","portrait",home,35)
    tap_home_tile(live,"Live with physical sensor",nodes)
    wait_view("Live with autorotation","landscape",live_page,55)
    verify_back("Live back home (orientation sensor upright)",problems,False)
    rotation(0)
    shell("wm", "size", "1200x1920")
    shell("wm", "density", "240")
    nodes = wait_view("large screen home", "portrait", home)
    if proof["large screen home"]["pixels"] != [1200, 1920]:
        raise RuntimeError("Large viewport dimensions were not applied.")
    proof["large screen home"]["width_dp"] = 800
    # Exercise a physical tap in the enlarged configuration as well.
    tap_home_tile(live, "large screen Live tap", nodes)
    wait_view("large screen Live", "landscape", live_page)
    verify_back("large screen back home",problems)
    if problems: raise RuntimeError("; ".join(problems))


if __name__ == "__main__":
    status = 0
    try:
        go()
        proof["status"] = "passed"
    except (IndexError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        proof["status"] = "failed"
        proof["error"] = str(exc)
        print(str(exc), file=sys.stderr)
        status = 1
    finally:
        # Restrict persisted diagnostics to UI geometry, names of tested routes,
        # and input actions. Do not publish identifiers displayed in settings.
        (out / ("fresh.json" if "--fresh" in sys.argv else "touch.json")).write_text(json.dumps(proof, indent=2, ensure_ascii=False))
    sys.exit(status)
