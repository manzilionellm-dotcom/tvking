"""Use the published Mobile app's own controls with credentials for the loopback fixture only."""
import io
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from avd_smoke import adb, tap, optical_controls, route_witness
from interval_probe import sample
import handset_probe as phone

out=phone.out
states=[]
last_action=None
taps={}


def current_nodes():
    remote="/data/local/tmp/smarters-ui.xml"
    try:
        adb("shell","uiautomator","dump",remote,timeout=10)
        raw=adb("exec-out","cat",remote)
        root=ET.fromstring(raw)
    except Exception:
        return []
    items=[]
    for node in root.iter("node"):
        bounds=list(map(int,re.findall(r"\d+",node.get("bounds",""))))
        if len(bounds)!=4: continue
        label=" ".join(node.get(key,"") for key in ("text","content-desc","hint","resource-id")).lower().strip()
        items.append({"label":label,"box":bounds,"class":node.get("class",""),"click":node.get("clickable")=="true",
                      "enabled":node.get("enabled")=="true","value":node.get("text",""),"check":node.get("checked","")})
    return items


def press(item):
    tap((item["label"],item["box"],item["class"],item["click"]))


def dump_state(step,nodes,img):
    snapshot=sorted({n["label"][:100] for n in nodes if n["label"]})
    states.append({"step":step,"labels":snapshot,"last_action":last_action})
    (out/"smarters-navigation.json").write_text(json.dumps(states,indent=2))
    if step<8 or step%3==0:
        (out/f"smarters-step-{step:02}.png").write_bytes(img)
    return snapshot


def pick(nodes,pattern):
    hits=[item for item in nodes if item["enabled"] and re.search(pattern,item["label"],re.I)]
    if not hits: return None
    def weight(n):
        l,t,r,b=n["box"]
        return (not n["click"],(r-l)*(b-t))
    return min(hits,key=weight)


def add_values(fields):
    """Populate only fields on playlist/Xtream import form, never a service account."""
    values=[]
    for i,el in enumerate(fields):
        label=el["label"]
        if re.search(r"password|passwd|pass word",label):
            value="bench"
        elif re.search(r"username|user.name|login.name",label): value="bench"
        elif re.search(r"server|portal|host|url|playlist.link",label):
            value="http://127.0.0.1:18223" if len(fields)>=4 else "http://127.0.0.1:18223/list.m3u"
        elif len(fields)>=4:
            value=["Optical","bench","bench","http://127.0.0.1:18223"][min(3,i)]
        elif len(fields)==2: value=["Optical","http://127.0.0.1:18223/list.m3u"][i]
        elif len(fields)==1 and ("url" in label or "link" in label): value="http://127.0.0.1:18223/list.m3u"
        else: value="Optical"
        values.append(value)
        if el["value"]==value or (value=="bench" and el["value"] and re.search(r"password|passwd",label)): continue
        press(el)
        adb("shell","input","keycombination","KEYCODE_CTRL_LEFT","KEYCODE_A")
        adb("shell","input","text",value)
        adb("shell","input","keyevent","KEYCODE_BACK")
    return values


def start_smarters():
    global last_action
    route_witness()
    pkg=phone.result["package"]
    adb("shell","monkey","-p",pkg,"-c","android.intent.category.LAUNCHER","1")
    player_selected=False
    for step in range(32):
        time.sleep(2)
        obs,img=sample(adb,timeout=20)
        if obs["marker"]:
            m=obs["marker"]
            if m["channel"]==1:
                streak,_,_=phone.moving(1,12)
                if streak:
                    width,_=Image.open(io.BytesIO(img)).size
                    if m["cell_px"]*42/width<.60 and not player_selected:
                        x=round(m["stripe_first_white_x"]+19*m["cell_px"])
                        y=max(0,round(m["stripe_y"]-4*m["cell_px"]))
                        adb("shell","input","tap",str(x),str(y))
                        player_selected=True
                        continue
                    phone.result["initial_marker"]=m
                    phone.result["initial_video_fraction"]=m["cell_px"]*42/width
                    phone.result["initial_age_s"]=phone.source_age(streak[-1])
                    (out/"smarters-moving.png").write_bytes(img)
                    return
        nodes=current_nodes()
        nodes.extend({"label":e[0],"box":list(e[1]),"click":False,"enabled":True,"class":"OCR","value":"","check":""}
                     for e in optical_controls())
        snapshot=dump_state(step,nodes,img)
        key=tuple(snapshot)
        fields=sorted((n for n in nodes if n["class"].endswith("EditText")),key=lambda n:(n["box"][1],n["box"][0]))
        all_text=" ".join(snapshot)
        form = fields and any(re.search(r"/et_(playlist_name|m3u_url|server|username|password)|input m3u url",f["label"])
                              for f in fields) and not any("et_search" in f["label"] for f in fields)
        # Smarters Mobile defaults to local M3U file mode. The URL EditText
        # only appears after explicitly choosing the visible M3U URL radio.
        radio_url=next((n for n in nodes if "id/rb_m3u_url" in n["label"]),None)
        if radio_url and radio_url["check"]!="true" and len(fields)<2:
            press(radio_url)
            last_action="choose the M3U URL radio"
            continue
        if form:
            if len(fields)<3 and re.search(r"\b(email|mobile number|phone number)\b",all_text):
                raise RuntimeError("Smarters account screen; no test account")
            add_values(fields)
            nodes=current_nodes()
            submit=pick(nodes,r"(add.{0,3}(user|playlist)|load.{0,5}playlist|login\b|sign.in|connect\b|submit|proceed|next\b)")
            if submit:
                press(submit); last_action="submit on playlist import"; continue
        patterns=[r"while using the app|only this time|permission_allow_button",r"\baccept\b|\bagree\b",r"\bmobile\b|phone layout",
                  r"save.{0,3}(layout|changes)|\bcontinue\b|\bconfirm\b",r"\bskip\b|not now|maybe later",
                  r"bench.{0,5}00001|\bch 01\b",r"\bgroup 1\b",r"all.channels|all categories",r"live.tv|\blive\b",
                  r"\boptical\b",r"m3u.{0,14}(playlist|url)|playlist.{0,16}(from.url|m3u)|load.{0,20}playlist",
                  r"\bm3u\b",r"xtream.codes|xtream.api",r"add.{0,4}(playlist|user)|\badd new\b",r"\bnext\b|\bok\b|\bsave\b"]
        for pattern in patterns:
            item=pick(nodes,pattern)
            if not item or taps.get((key,pattern),0)>=2: continue
            if re.search(r"buy|purchase|subscribe.{0,4}now|premium.{0,3}login",item["label"]):continue
            taps[(key,pattern)]=taps.get((key,pattern),0)+1
            press(item); last_action="select "+item["label"][:70]; break
        else:
            if re.search(r"activate|smart(ers)?.pro.account|purchase|sign.up",all_text):
                phone.result["possible_account_or_entitlement_screen"]=True
            last_action="no matching public control"
            if step>=12 and len(states)>=3 and states[-2]["labels"]==snapshot and states[-3]["labels"]==snapshot:
                break
    raise RuntimeError("Smarters did not reach moving CH01 through the visible public controls")

try:
    phone.campaign(start_smarters,requested=8)
except Exception as error:
    phone.result["driver_error"]=str(error)[:250]
    raise
finally:
    phone.save()
