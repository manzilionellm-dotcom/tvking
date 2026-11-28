"""Drive Android through its visible accessibility tree; keep private labels in memory."""
import re
import os
import socket
import json
import subprocess
import time
from xml.etree import ElementTree as ET

PACKAGE = os.environ.get("LAB_PACKAGE", "com.manzilionellm.tvking.lab")
assert PACKAGE in {"com.manzilionellm.tvking.lab", "com.manzilionellm.tvking"}


def adb(*args, timeout=20):
    return subprocess.check_output(["adb", *args], timeout=timeout, text=True).strip()


def tree():
    if os.environ.get("SEVEN_ACCESSIBILITY")=="1":
        for _ in range(3):
            try:
                with socket.create_connection(("127.0.0.1",18431),2) as sock:
                    sock.sendall(b"SNAPSHOT\n")
                    with sock.makefile("rb") as raw:
                        return ET.parse(raw).getroot()
            except (OSError,ET.ParseError):
                time.sleep(.08)
        raise ET.ParseError("Accessibility tree unavailable")
    path = "/data/local/tmp/seven-lab-ui.xml"
    # A previous tree must not be mistaken for a successful response.
    adb("shell", "rm", "-f", path)
    adb("shell", "uiautomator", "dump", path, timeout=12)
    return ET.fromstring(adb("shell", "cat", path))


def label(node):
    return " ".join(filter(None, (node.get("text"), node.get("content-desc"))))


def locate(pattern, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            for node in tree().iter("node"):
                if re.search(pattern, label(node), re.I) and node.get("enabled") == "true":
                    return node
        except (ET.ParseError, subprocess.SubprocessError):
            pass
        time.sleep(.06)
    raise TimeoutError("Visible control unavailable: " + pattern)


def tap(node):
    left, top, right, bottom = map(int, re.findall(r"-?[0-9]+", node.attrib["bounds"]))
    adb("shell", "input", "tap", str((left+right)//2), str((top+bottom)//2))


def press(pattern, timeout=12):
    tap(locate(pattern, timeout))


def launch():
    component = adb("shell", "cmd", "package", "resolve-activity", "--brief",
                    "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
                    PACKAGE).splitlines()[-1]
    if not component.startswith(PACKAGE + "/"):
        raise ValueError("No LAB launcher")
    adb("shell", "am", "start", "-a", "android.intent.action.MAIN", "-c",
        "android.intent.category.LAUNCHER", "-n", component)


def isolate_app():
    lines = adb("shell", "cmd", "package", "list", "packages", "-U", PACKAGE)
    known = re.search(r"^package:"+re.escape(PACKAGE)+r" uid:([0-9]+)$", lines, re.M)
    uid = known[1] if known else adb("shell","stat","-c","%u","/data/user/0/"+PACKAGE)
    if not uid.isdigit() or int(uid)<10000: raise ValueError("application UID not found")
    for tool in ("iptables", "ip6tables"):
        rule = ["OUTPUT", "!", "-o", "lo", "-m", "owner", "--uid-owner", uid,
                "-j", "REJECT"]
        # Le service Android et ADB restent connectés, le téléphone LAB accède
        # uniquement au serveur contrôlé du banc via adb reverse.
        test = subprocess.run(["adb", "shell", tool, "-C", *rule], capture_output=True)
        if test.returncode:
            adb("shell", tool, "-I", *rule)
        adb("shell", tool, "-C", *rule)


def safe_screen():
    """Only known fixture and public UI labels can enter a shared report."""
    allowed = re.compile(r"(?i)^(?:add an M3U list|my own source|xtream codes|support|instant message|phone call|load my channels|favorites|movies|films|cinema|live|library|search|cast|stop|rec|next|tv|play|watch|channels|settings|allow|don.t allow|while using the app|labgroup[0-9]+|lab[0-9]+[ab]|lab film [0-9]+)$")
    try:
        nodes=tree()
        out=[]
        for n in nodes.iter("node"):
            chunks=(n.get('text','')+'\n'+n.get('content-desc','')).splitlines()
            tags=[part.strip() for part in chunks if allowed.fullmatch(part.strip())]
            if tags or n.get('clickable')=='true' or n.get('class')=='android.widget.EditText':
                out.append(dict(labels=tags,bounds=n.get('bounds'),widget=n.get('class'),
                                package=n.get('package') if n.get('package')==PACKAGE else 'Android'))
        return out[:60]
    except Exception:
        return []

def permit_cellular(timeout=.65):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            nodes=list(tree().iter("node"))
        except ET.ParseError: continue
        alert=any(re.search(r"Cellular data|Donn.es mobiles",label(n),re.I) for n in nodes)
        if alert:
            for n in nodes:
                if re.search(r"warn me again|avertir",label(n),re.I):
                    tap(n);break
            press(r"^(Continue|Continuer|Play anyway)$",3)
            return True
        time.sleep(.08)
    return False

def fields(minimum=1, timeout=8):
    deadline = time.monotonic()+timeout
    old=None
    while time.monotonic()<deadline:
        try:
            result=[n for n in tree().iter("node") if n.get("package")==PACKAGE and n.get("class")=="android.widget.EditText"]
        except (ET.ParseError,subprocess.SubprocessError):
            result=[]
        signature=[n.get("bounds") for n in result]
        if len(result)>=minimum and signature==old: return result
        old=signature
        time.sleep(.14)
    raise TimeoutError("Source fields unavailable")

def ime_shown():
    return bool(re.search(r"mInputShown=true|mIsInputViewShown=true",adb("shell","dumpsys","input_method")))

def enter(node, text):
    tap(node)
    time.sleep(.42)
    adb("shell","input","text",text)
    time.sleep(.28)
    if ime_shown():
        adb("shell","input","keyevent","KEYCODE_BACK")
        time.sleep(.35)

def postpone_optimizer():
    try:
        for n in tree().iter("node"):
            if re.fullmatch(r"Later|Plus tard|Ahora no|Más tarde",label(n).strip(),re.I):
                tap(n)
                time.sleep(.32)
                return True
    except (ET.ParseError,subprocess.SubprocessError): pass
    return False

def accessibility(node,op,content=""):
    if os.environ.get("SEVEN_ACCESSIBILITY")!="1":return False
    l,t,r,b=map(int,re.findall(r"-?[0-9]+",node.get("bounds")))
    msg=dict(op=op,content=content,pkg=node.get("package"),widget=node.get("class"),x=(l+r)//2,y=(t+b)//2,
             label="" if op=="set" else (node.get("text") or node.get("content-desc") or ""))
    try:
        with socket.create_connection(("127.0.0.1",18431),3) as sock:
            sock.sendall((json.dumps(msg)+"\n").encode());return sock.recv(4)==b"OK"
    except OSError:return False

def choose(pattern,timeout=12):
    node=locate(pattern,timeout)
    if not accessibility(node,"click"):tap(node)

def set_field(node,content):
    if not accessibility(node,"set",content):
        enter(node,content)
    deadline=time.monotonic()+2
    while time.monotonic()<deadline:
        if any(content in label(n) for n in tree().iter("node") if n.get("class")=="android.widget.EditText"):
            return
        time.sleep(.1)
    if not node.get("password")=="true":
        raise RuntimeError("Source entry was not confirmed in the Android field")

def clear_playback_intros(timeout=4):
    stop=time.monotonic()+timeout; handled=[]
    while time.monotonic()<stop:
        try:
            nodes=list(tree().iter("node"))
            if any("Viewing full screen" in label(n) for n in nodes):
                n=next((n for n in nodes if label(n).strip().lower()=="got it"),None)
                if n is not None:tap(n);handled.append("android-fullscreen-education");time.sleep(.22)
            if any(re.search(r"Cellular data|Donn.es mobiles",label(n),re.I) for n in nodes):
                permit_cellular(.85);handled.append("mobile-data-consent")
        except (ET.ParseError,TimeoutError):pass
        time.sleep(.12)
    return handled

def hit_visible(node, dock=False):
    left,top,right,bottom=map(int,re.findall(r"-?\d+",node.get("bounds")))
    if dock:
        try:
            bars=[n for n in tree().iter("node") if n.get('package')==PACKAGE and
                  re.fullmatch(r"(?:Sport|Search|Favorites|Favoris|Rechercher)",label(n).strip(),re.I)]
            for bar in bars:
                l,y,r,b=map(int,re.findall(r"-?\d+",bar.get("bounds")))
                if b>y and b-y<350 and y>0 and bottom>y: bottom=min(bottom,y-12)
        except ET.ParseError:pass
    if bottom<=top+8:raise ValueError("tile fully occluded by navigation")
    # Use an exposed part of the tile; the translucent bottom dock can cover its midpoint.
    adb("shell","input","tap",str(left+max(8,(right-left)//3)),str(top+max(5,(bottom-top)//3)))

def _fixture_button(pattern):
    """Match a complete label on an actionable node owned by the tested app."""
    for node in tree().iter("node"):
        if (node.get("package") != PACKAGE or node.get("enabled") != "true"
                or node.get("clickable") != "true"):
            continue
        labels = (node.get("text", "") + "\n" + node.get("content-desc", "")).splitlines()
        if any(re.fullmatch(pattern, item.strip(), re.I) for item in labels):
            return node
    return None


def activate_fixture_control(node):
    # A semantic click cannot land on the animated dock or an adjacent tile.
    if not accessibility(node, "click"):
        hit_visible(node, dock=True)


def _wait_fixture_button(pattern, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            node = _fixture_button(pattern)
            if node is not None:
                return node
        except (ET.ParseError, subprocess.SubprocessError):
            pass
        time.sleep(.12)
    return None


def _scroll_fixture_list(up):
    # Stay in the catalogue viewport, above the bottom navigation.
    y1, y2 = ("710", "1370") if up else ("1370", "710")
    adb("shell", "input", "swipe", "350", y1, "350", y2, "370")


def open_fixture_group(group, channel):
    group_pattern = re.escape(group) + r"(?:\s+\d+\s+(?:channels?|chaînes?))?"
    # Prefer the category route: a Home preview may omit or reorder channels.
    for _ in range(7):
        node = _wait_fixture_button(group_pattern, 2)
        if node is not None:
            break
        _scroll_fixture_list(up=False)
    else:
        raise TimeoutError(f"Fixture category unavailable: {group}")

    activate_fixture_control(node)
    target = _wait_fixture_button(channel, 4)
    if target is not None:
        return target

    # Retry by position only if the original category button is still visible:
    # an acknowledged accessibility click does not prove navigation happened.
    still_on_catalogue = _wait_fixture_button(group_pattern, .75)
    if still_on_catalogue is not None:
        hit_visible(still_on_catalogue, dock=True)
        target = _wait_fixture_button(channel, 4)
        if target is not None:
            return target

    # The first channel may be above the fold when a list restores its offset.
    # Do not substitute a different fixture: the optical test expects A then B.
    for _ in range(4):
        _scroll_fixture_list(up=True)
        target = _wait_fixture_button(channel, 2)
        if target is not None:
            return target
    raise TimeoutError(f"Fixture category {group} did not expose channel {channel}")
