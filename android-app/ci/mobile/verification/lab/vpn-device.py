"""Test the exact APK with an Android VpnService scoped to this package and two test routes."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cast_renderer import BASE, PORT, Renderer
from extended_ui import cast_fixture_phone, Log, assess, cells, controls, find, grant_cellular_dialog, home, observe, prepare_apk, dismiss_calibration, write_field
from labui import PACKAGE, adb, launch, locate, press, tap, tree, label

apk, out = map(Path,sys.argv[1:])
out.mkdir(parents=True,exist_ok=True)
log=Log(out/"dlna-vpn.jsonl")
here=Path(__file__).resolve().parent
vpn="seven.motion.vpnlab"
if PACKAGE!="com.manzilionellm.tvking.lab": raise RuntimeError("only the separate LAB application is allowed")


def mode(name):
    """Switch the local companion, retain only bools from Android connectivity state."""
    adb("shell","am","force-stop",vpn)
    if name!="off":
        adb("shell","am","start","-n",vpn+"/.Consent","--es","mode",name)
        try: press(r"(?im)^\s*(?:OK|Allow|Autoriser)\s*$",3)
        except TimeoutError: pass
    deadline=time.monotonic()+12
    tunnel_name=None; route=False; isolated=False; transport=False
    while time.monotonic()<deadline:
        # dumpsys connectivity includes historical and pending network *requests* for VPN.
        # The companion owns this exact TUN IPv4 address, established solely by Android VpnService.
        link=adb("shell","ip","-o","-4","addr","show")
        found=re.search(r"^\d+:\s+(\S+)\s+inet\s+198\.18\.77\.2/32\b",link,re.M)
        tunnel_name=found[1].split("@")[0] if found else None
        route=isolated=transport=False
        if tunnel_name:
            routes=adb("shell","ip","-4","route","show","table","all")
            def on_tun(addr):
                return bool(re.search(r"^"+re.escape(addr)+r"(?:/32)?\s+[^\n]*\bdev "+re.escape(tunnel_name)+r"\b",routes,re.M))
            route=on_tun("198.18.77.1");isolated=on_tun("10.0.2.2")
            service=adb("shell","dumpsys","activity","services",vpn)
            transport=(vpn in service and "Tunnel" in service and route)
        if (name=="off" and tunnel_name is None) or (name!="off" and transport and isolated==(name=="isolate")):break
        time.sleep(.35)
    verified=(tunnel_name is None if name=="off" else transport and route and isolated==(name=="isolate"))
    log.emit("android-vpn-state",mode=name,android_vpn_transport=transport,fixture_route=route,
             receiver_route=isolated,verified=verified,scope="isolated AVD, companion TUN address plus kernel interface and IPv4 routes")
    if not verified:raise RuntimeError("Android VPN state or fixture routes unconfirmed")


def local_play(first):
    try:
        obs=cast_fixture_phone(BASE+"/catalog.m3u",first)
    except TimeoutError:
        # A fresh Android boot can expose this application prompt after the
        # first playback checks. Use the actual user-facing action for the fixture.
        from ui_state import click
        nodes=[n for n in tree().iter("node") if n.get("package")==PACKAGE]
        title=any(label(n).strip().casefold() in {"cellular data","données mobiles"} for n in nodes)
        buttons=[n for n in nodes if n.get("class")=="android.widget.Button"
                 and n.get("enabled")=="true" and label(n).strip().casefold() in {"continue","continuer"}]
        if not title or len(buttons)!=1:
            raise
        click(buttons[0])
        log.emit("cellular-warning-continued", action="Continue", package=PACKAGE)
        until=time.monotonic()+8
        while True:
            active=[label(n).strip().casefold() for n in tree().iter("node") if n.get("package")==PACKAGE]
            if not {"cellular data","données mobiles"}.intersection(active):
                break
            if time.monotonic()>=until:
                raise TimeoutError("The application's cellular-data prompt did not close")
            time.sleep(.25)
        try:
            obs=observe("A",25)
        except TimeoutError:
            # The existing verifier still requires the actual source and Cast
            # button before allowing a receiver trial without optical evidence.
            obs={"frame":None,"previous":None}

    if obs.get("previous") is None or obs.get("frame") is None:
        log.emit("phone-optical-unconfirmed", evidence="No two advancing frames before the receiver path")
        return []
    return [obs["previous"],obs["frame"]]


def open_picker(name):
    from cast_glyph import find as cast_glyph
    from ui_state import click
    from poster_probe import screen
    selector=r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer"
    dialog=r"7 MOTION LAB Renderer|No receiver|Aucun récepteur|Refresh|Actualiser|Nearby devices"
    for attempt in range(3):
        try:
            target=locate(selector,1.5)
        except TimeoutError:
            # Afficher les commandes en dehors du bouton Lecture au centre.
            image=screen();w,h=image.size
            adb("shell","input","tap",str(round(.36*w)),str(round(.45*h)))
            try:target=locate(selector,2.4)
            except TimeoutError:
                target,match=cast_glyph(screen())
                if target is None:
                    home()
                    local_play(False)
                    continue
        # Le pilote tactile générique pouvait toucher le centre d'un ancien
        # rectangle après rotation et perdre le lecteur. Préférer le nœud natif.
        click(target)
        try:
            visible=locate(dialog,12)
            log.emit("picker-confirmed",mode=name,attempt=attempt+1,
                     confirmation="receiver or discovery status visible",bounds=visible.get("bounds"))
            return
        except TimeoutError:
            home()
            local_play(False)
    raise TimeoutError("phone Cast picker did not open from a confirmed channel")


def trial(name,first):
    mode(name)
    home()
    phone=local_play(first)
    log.emit('phone-before-cast',mode=name,phone_frames=phone)
    t=time.monotonic();open_picker(name)
    if name=="isolate":
        log.emit("isolated-picker-open",mode=name)
        msg=locate(r"No receiver|Aucun récepteur",28)
        guidance="vpn" in label(msg).lower()
        log.emit("isolated-notice",public_message=label(msg) if guidance and len(label(msg))<850 and 'http' not in label(msg) else None)
        seen=any("7 MOTION LAB Renderer" in label(n) for n in tree().iter("node"))
        logs=adb("logcat","-d","-v","brief","SevenLabVpn:I","*:S")
        dropped=len(re.findall(r'DROPPED_FIXTURE_DESCRIPTOR',logs))
        descriptor=any(e["event"]=="description" and e["t"]>=t for e in renderer.events)
        log.emit("isolated-network",guidance=guidance,no_receiver_visible=not seen,
                 receiver_description_reached=descriptor,tunnel_receiver_requests_dropped=dropped)
        adb("shell","input","keyevent","KEYCODE_BACK")
        try:
            continued=observe("A",30)
        except TimeoutError:
            from phone_cast_return import exercise
            result=exercise(apk,renderer,out,name,"A",log.emit)
            log.emit("isolated-manual-phone-action",mode=name,**result)
            raise TimeoutError("Spontaneous phone continuation not confirmed after closing the receiver sheet")
        log.emit("isolated",guidance=guidance,no_receiver_visible=not seen,receiver_description_reached=descriptor,
                 tunnel_receiver_requests_dropped=dropped,phone_frames=[continued["previous"],continued["frame"]])
        return
    from ui_state import click
    try:device=locate(r"7 MOTION LAB Renderer",10)
    except TimeoutError:
        press(r"^(Refresh|Actualiser)$",6);device=locate(r"7 MOTION LAB Renderer",18)
    touch=time.monotonic();log.emit("receiver-touch",mode=name,channel="A",clock=touch);tap(device)
    # On .16 the final captured Android tree still showed the selected receiver row.
    # Permit the semantic action only while the same target is still visible
    # and its SOAP endpoint has seen no request following the physical tap.
    until=touch+9
    while time.monotonic()<until and not any(e["event"]=="soap" and e["t"]>=touch for e in renderer.events):
        time.sleep(.18)
    if not any(e["event"]=="soap" and e["t"]>=touch for e in renderer.events):
        try:
            same=locate(r"7 MOTION LAB Renderer",2)
        except TimeoutError:
            same=None
        if same is not None and same.get("package")==PACKAGE:
            click(same)
            log.emit("receiver-row-retried",mode=name,action="Android accessibility click on the same visible receiver",
                     after_ms=round((time.monotonic()-touch)*1000))
    def moving(letter,start,phase):
        limit=start+65
        while time.monotonic()<limit:
            matches=[e for e in renderer.events if e['event']=='receiver-frame' and e['t']>=start and e['letter']==letter]
            if matches:
                e=matches[0];log.emit(phase,mode=name,channel=letter,frame=e['frame'],touch_to_receiver_advancing_ms=round(1000*(e['t']-start)))
                return e
            time.sleep(.15)
        raise TimeoutError("receiver did not decode two advancing "+letter+" frames")
    obs=moving('A',touch,'receiver-image')
    log.emit("cast-"+name,phone_before=phone,receiver_frames=True,touch_to_receiver_advancing_ms=round((obs["t"]-touch)*1000))
    from remote_controls import control
    active_letter='A'
    try:
        nx=control(apk,'next',log.emit)
        t=time.monotonic();tap(nx);moving('B',t,'receiver-zap');active_letter='B'
    except Exception as ex:log.emit('remote-zap-incomplete',mode=name,error=type(ex).__name__)
    stop=control(apk,'stop',log.emit);t=time.monotonic();tap(stop)
    limit=t+22
    while time.monotonic()<limit:
        stopped=any(e['event']=='soap' and e['action']=='Stop' and e['t']>=t for e in renderer.events)
        closed=any(e['event']=='slot-close' and e['actor']=='receiver' and e['t']>=t for e in renderer.events)
        if stopped and closed:break
        time.sleep(.2)
    log.emit('remote-stop',mode=name,soap_stop=stopped,receiver_closed=closed)
    from phone_cast_return import exercise
    outcome=exercise(apk,renderer,out,name,active_letter,log.emit)
    log.emit("phone-after-stop",mode=name,**outcome)
    adb("shell","am","force-stop",PACKAGE);renderer.stop()
    time.sleep(2)


with tempfile.TemporaryDirectory() as tmp, Renderer(Path(tmp)) as renderer:
    work=Path(tmp)
    digest=prepare_apk(apk)
    device_path=adb("shell","pm","path",PACKAGE).splitlines()[0].removeprefix("package:").strip()
    if not re.fullmatch(r"/data/app/[^\s]+/base\.apk",device_path):
        raise ValueError("Unexpected APK path")
    device_hash=adb("shell","sha256sum",device_path).split()[0]
    log.emit("file",sha256=digest,installed_sha256=device_hash)
    if digest!=device_hash or digest!="bffa21d59ecd0826540486c179a493f7d75368c525bffcd0747c1eaa69c4ac4c":
        raise ValueError("Installed file differs from the signed candidate")
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    subprocess.run(["bash",str(here/"vpn/build.sh"),str(work/"companion.apk")],check=True)
    adb("install",str(work/"companion.apk"))
    subprocess.run(["adb","shell","cmd","appops","set",vpn,"ACTIVATE_VPN","allow"],capture_output=True)
    log.emit("vpn-system-consent",method="allowlisted test companion in disposable Android; verify each TUN in the kernel")
    from local_discovery import LocalDiscovery
    group=LocalDiscovery(here,work,"10.0.2.2")
    log.emit("ssdp-loopback",**group.start())
    uid=re.search(r" uid:(\d+)",adb("shell","cmd","package","list","packages","-U",PACKAGE))[1]
    # SSDP itself is emulated on-device; descriptor and SOAP must really traverse the selected Android route.
    allow=["OUTPUT","-p","tcp","-d","10.0.2.2","--dport",str(PORT),"-m","owner","--uid-owner",uid,"-j","ACCEPT"]
    from receiver_ad import Ad
    ad=Ad(here,work,"10.0.2.2");ad.start()
    try:
        adb("shell","iptables","-I",*allow)
        # Isolated last to separate its dropped requests from the two permitted modes.
        for i,name in enumerate((os.environ["VPN_SCENARIO"],)):
            if name not in {"allow","isolate"}:
                raise ValueError("Only VPN-on tests may run here")
            success=log.try_stage("scenario-"+name,lambda:trial(name,i==0))
            log.emit("scenario-boundary",mode=name,user_actions_completed=success,
                open_source_slots_before_test_cleanup=len(renderer.active))
            # Separate the three network scenarios even when the user's remote Stop was not reached.
            adb("shell","am","force-stop",PACKAGE);renderer.stop()
            until=time.monotonic()+12
            while renderer.active and time.monotonic()<until:time.sleep(.25)
            log.emit("scenario-cleanup",mode=name,remaining_fixture_slots=len(renderer.active))
    finally:
        log.emit("ssdp-loopback-result",**group.stop())
        log.emit("ad-samples",sampled_sends=ad.stop(),method="test-only unicast SSDP")
        adb("shell","am","force-stop",vpn)
        subprocess.run(["adb","shell","iptables","-D",*allow],capture_output=True)
        subprocess.run(["adb","uninstall",vpn],capture_output=True)
        (out/"dlna-vpn-source.json").write_text(json.dumps(renderer.events))

conditions={"android_vpn_verified":("android-vpn-state", lambda rows: any(r["verified"] and r["android_vpn_transport"] for r in rows))}
if os.environ["VPN_SCENARIO"]=="allow":
    conditions.update({
        "receiver_A":("receiver-image",lambda rows: any(r.get("channel")=="A" for r in rows)),
        "receiver_B":("receiver-zap",lambda rows: any(r.get("channel")=="B" for r in rows)),
        "remote_stop":("remote-stop",lambda rows: any(r["soap_stop"] and r["receiver_closed"] for r in rows)),
        "phone_return":("phone-after-stop",lambda rows: any(r.get("ok") and r.get("server_phone_open") for r in rows)),
    })
else:
    conditions.update({
        "isolation_observed":("isolated-network",lambda rows: any(r["no_receiver_visible"] and not r["receiver_description_reached"] and r["tunnel_receiver_requests_dropped"]>0 for r in rows)),
        "guidance_displayed":("isolated-network",lambda rows:any(r["guidance"] for r in rows)),
        "phone_continued":("isolated",lambda rows:any(len(r.get("phone_frames",[]))==2 for r in rows)),
    })
assess(log,conditions)
