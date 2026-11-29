"""Drive Android through its visible accessibility tree; keep private labels in memory."""
import re
import os
import socket
import json
import subprocess
import time
from xml.etree import ElementTree as ET
from catalog_view import CHANNEL, bounds as rect, caption, category_header, channel_visible, dock_top

PACKAGE = os.environ.get("LAB_PACKAGE", "com.manzilionellm.tvking.lab")
assert PACKAGE in {"com.manzilionellm.tvking.lab", "com.manzilionellm.tvking"}


def adb(*args, timeout=20):
    return subprocess.check_output(["adb", *args], timeout=timeout, text=True).strip()


_restarted=False
def _raw_tree():
    global _restarted
    if os.environ.get("SEVEN_ACCESSIBILITY")=="1":
        for cycle in range(2):
            for _ in range(2):
                try:
                    with socket.create_connection(("127.0.0.1",18431),2) as sock:
                        sock.settimeout(5);sock.sendall(b"SNAPSHOT\n")
                        with sock.makefile("rb") as raw:root=ET.parse(raw).getroot()
                        if root.find("node") is not None:return root
                except (OSError,ET.ParseError):pass
                time.sleep(.1)
            if _restarted:break
            _restarted=True
            try:
                adb("shell","am","force-stop","seven.motion.audit",timeout=6)
                subprocess.Popen(["adb","shell","am","instrument","-w","seven.motion.audit/.UiSnapshot"],
                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                time.sleep(1)
            except (OSError,subprocess.SubprocessError):pass
        # CLI UiAutomator needs the accessibility session released by our own instrumentation.
        try:adb("shell","am","force-stop","seven.motion.audit",timeout=6)
        except (OSError,subprocess.SubprocessError):pass
        os.environ["SEVEN_ACCESSIBILITY"]="0"
    path="/data/local/tmp/seven-lab-ui.xml"
    for attempt in range(3):
        try:
            adb("shell","rm","-f",path,timeout=5)
            adb("shell","uiautomator","dump",path,timeout=16)
            root=ET.fromstring(adb("shell","cat",path,timeout=6))
            if root.find("node") is not None:return root
        except (OSError,ET.ParseError,subprocess.SubprocessError):pass
        time.sleep(.2)
    raise ET.ParseError("Android accessibility and fresh CLI snapshots were both unavailable")


def label(node):
    return " ".join(filter(None, (node.get("text"), node.get("content-desc"))))


def tree():
    deadline = time.monotonic() + 12
    while True:
        root = _raw_tree()
        rows = [node for node in root.iter("node") if node.get("package") == "android"]
        system_dialog = next((node for node in rows if re.fullmatch(
            r"(?:System UI|Process system|Permission controller) isn.t responding",
            (node.get("text") or "").strip(), re.I)), None)
        wait = next((node for node in rows if (node.get("text") or "").casefold() == "wait"
                     or node.get("resource-id", "").endswith("/aerr_wait")), None)
        if system_dialog is None or wait is None or time.monotonic() >= deadline:
            return root
        tap(wait)
        log = os.environ.get("SEVEN_SYSTEM_DIALOG_LOG")
        if log:
            with open(log, "a") as stream:
                stream.write(json.dumps(dict(monotonic=time.monotonic(),
                    stage=os.getenv("SEVEN_CATALOG_STAGE"), dialog=system_dialog.get("text"),
                    action="Wait")) + "\n")
        time.sleep(.7)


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
        # The old emulator can briefly lose adbd. Check both the actual UID
        # rule and transport before ever opening the application.
        for attempt in range(5):
            checked=subprocess.run(["adb","shell",tool,"-C",*rule],capture_output=True,timeout=15)
            if checked.returncode==0:
                break
            if checked.returncode==1:
                subprocess.run(["adb","shell",tool,"-I",*rule],capture_output=True,timeout=15)
            subprocess.run(["adb","wait-for-device"],timeout=25,check=True)
            if subprocess.run(["adb","shell","id","-u"],capture_output=True,text=True,timeout=8).stdout.strip()!="0":
                subprocess.run(["adb","root"],timeout=18,check=False)
                subprocess.run(["adb","wait-for-device"],timeout=25,check=True)
            time.sleep(1.5)
        else:
            raise RuntimeError("Isolation du paquet non confirmée pour "+tool)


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
            cut=dock_top(tree(),PACKAGE)
            if cut is not None: bottom=min(bottom,cut-12)
        except ET.ParseError:pass
    if bottom<=top+8:raise ValueError("tile fully occluded by navigation")
    # Use an exposed part of the tile; the translucent bottom dock can cover its midpoint.
    adb("shell","input","tap",str(left+max(8,(right-left)//3)),str(top+max(5,(bottom-top)//3)))

def open_fixture_group(group,channel):
    def visible(wait):
        end=time.monotonic()+wait
        while time.monotonic()<end:
            try:
                n=channel_visible(tree(),PACKAGE,channel,group)
                if n is not None: return n
            except ET.ParseError:pass
            time.sleep(.09)
        raise TimeoutError("target channel absent from vertical category list")
    history=[]
    for attempt in range(7):
        try:
            root=tree()
            current=channel_visible(root,PACKAGE,channel,group)
            if current is not None:return current
            page=category_header(root,PACKAGE,group)
            rows=sum(bool(CHANNEL.search(caption(n))) for n in root.iter('node') if n.get('package')==PACKAGE)
            phase='category-header' if page else 'outside-channel-list'
            if not page:
                button=next((n for n in root.iter('node') if n.get('package')==PACKAGE and
                    n.get('enabled')=='true' and n.get('clickable')=='true' and
                    re.search(group,caption(n),re.I)),None)
                if button is not None:
                    if accessibility(button,"click"): phase='semantic-category-click'
                    else:
                        hit_visible(button,dock=True)
                        phase='exposed-category-tap'
                    history.append((phase,rows))
                    try:return visible(4)
                    except TimeoutError:continue
            history.append((phase,rows))
            # Revealing the category scrolls down on Home. Inside its vertical list
            # seek the first row by scrolling back up, without tapping its back header.
            nodes=[rect(n) for n in root.iter('node') if n.get('package')==PACKAGE]
            if nodes:
                l,t,r,b=min(v[0] for v in nodes),min(v[1] for v in nodes),max(v[2] for v in nodes),max(v[3] for v in nodes)
                cut=dock_top(root,PACKAGE)
                if cut is not None:b=min(b,cut-12)
                if b>t+110:
                    y1,y2=t+(b-t)*72//100,t+(b-t)*41//100
                    if page:y1,y2=y2,y1
                    adb('shell','input','swipe',str((l+r)//2),str(y1),str((l+r)//2),str(y2),'370')
            time.sleep(.45)
        except (ET.ParseError,ValueError,subprocess.SubprocessError) as ex:
            history.append((type(ex).__name__,0));time.sleep(.22)
    raise TimeoutError("fixture first channel unavailable; category navigation: "+str(history))
