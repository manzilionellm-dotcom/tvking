"""Test the exact APK with an Android VpnService scoped to this package and two test routes."""
import json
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
    obs=cast_fixture_phone(BASE+"/catalog.m3u",first)
    return [obs["previous"],obs["frame"]]


def trial(name,first):
    mode(name)
    home()
    phone=local_play(first)
    t=time.monotonic();tap(controls(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer"))
    if name=="isolate":
        msg=locate(r"No receiver|Aucun récepteur",28)
        guidance="vpn" in label(msg).lower()
        seen=any("7 MOTION LAB Renderer" in label(n) for n in tree().iter("node"))
        logs=adb("logcat","-d","-v","brief","SevenLabVpn:I","*:S")
        dropped=len(re.findall(r'DROPPED_FIXTURE_DESCRIPTOR',logs))
        descriptor=any(e["event"]=="description" and e["t"]>=t for e in renderer.events)
        adb("shell","input","keyevent","KEYCODE_BACK")
        continued=observe("A",15)
        log.emit("isolated",guidance=guidance,no_receiver_visible=not seen,receiver_description_reached=descriptor,
                 tunnel_receiver_requests_dropped=dropped,phone_frames=[continued["previous"],continued["frame"]])
        return
    from ui_state import click
    try:device=locate(r"7 MOTION LAB Renderer",10)
    except TimeoutError:
        press(r"^(Refresh|Actualiser)$",6);device=locate(r"7 MOTION LAB Renderer",18)
    touch=time.monotonic();click(device)
    deadline=touch+40;obs=None
    while time.monotonic()<deadline:
        found=[e for e in renderer.events if e["event"]=="receiver-frame" and e["t"]>=touch and e["letter"]=="A"]
        if found:obs=found[0];break
        time.sleep(.1)
    if obs is None:raise TimeoutError("software receiver did not decode A after device selection")
    tap(controls(r"Send to a TV|Casting.*manage|Envoyer.*télé|Diffusion.*gérer"))
    press(r"^Stop$|Stop casting|Arrêter",12)
    log.emit("cast-"+name,phone_before=phone,receiver_frames=True,touch_to_receiver_advancing_ms=round((obs["t"]-touch)*1000))
    adb("shell","am","force-stop",PACKAGE);renderer.stop()
    time.sleep(2)


with tempfile.TemporaryDirectory() as tmp, Renderer(Path(tmp)) as renderer:
    work=Path(tmp)
    log.emit("file",sha256=prepare_apk(apk))
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    subprocess.run(["bash",str(here/"vpn/build.sh"),str(work/"companion.apk")],check=True)
    adb("install",str(work/"companion.apk"))
    subprocess.run(["adb","shell","cmd","appops","set",vpn,"ACTIVATE_VPN","allow"],capture_output=True)
    log.emit("vpn-system-consent",method="allowlisted test companion in disposable Android; verify each TUN in the kernel")
    binary=work/"vpn-ssdp-lab"
    subprocess.run(["cc","-O2","-static","-s",str(here/"vpn/ssdp.c"),"-o",str(binary)],check=True)
    adb("push",str(binary),"/data/local/tmp/vpn-ssdp-lab");adb("shell","chmod","0755","/data/local/tmp/vpn-ssdp-lab")
    uid=re.search(r" uid:(\d+)",adb("shell","cmd","package","list","packages","-U",PACKAGE))[1]
    # SSDP itself is emulated on-device; descriptor and SOAP must really traverse the selected Android route.
    redirect=["OUTPUT","-p","udp","-d","239.255.255.250","--dport","1900","-m","owner","--uid-owner",uid,
              "-j","DNAT","--to-destination","127.0.0.1:18750"]
    allow=["OUTPUT","-p","tcp","-d","10.0.2.2","--dport",str(PORT),"-m","owner","--uid-owner",uid,"-j","ACCEPT"]
    responder=subprocess.Popen(["adb","shell","/data/local/tmp/vpn-ssdp-lab"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    from receiver_ad import Ad
    ad=Ad(here,work,"10.0.2.2");ad.start()
    try:
        adb("shell","iptables","-I",*allow);adb("shell","iptables","-t","nat","-I",*redirect)
        # Isolated last to separate its dropped requests from the two permitted modes.
        for i,name in enumerate(("off","allow","isolate")):
            log.try_stage("scenario-"+name,lambda:trial(name,i==0))
    finally:
        log.emit("ad-samples",sampled_sends=ad.stop(),method="test-only unicast SSDP")
        adb("shell","am","force-stop",vpn)
        subprocess.run(["adb","shell","iptables","-D",*allow],capture_output=True)
        subprocess.run(["adb","shell","iptables","-t","nat","-D",*redirect],capture_output=True)
        subprocess.run(["adb","shell","pkill","-x","vpn-ssdp-lab"],capture_output=True)
        responder.terminate()
        subprocess.run(["adb","uninstall",vpn],capture_output=True)
        (out/"dlna-vpn-source.json").write_text(json.dumps(renderer.events))

assess(log,{
    "three_android_modes":("android-vpn-state",lambda e:len(e)==3 and all(r["verified"] for r in e)),
    "no_vpn_receiver_frames":("cast-off",lambda e:e[-1]["receiver_frames"]),
    "vpn_lan_allowed_receiver_frames":("cast-allow",lambda e:e[-1]["receiver_frames"]),
    "vpn_lan_isolated_notice_and_phone":("isolated",lambda e:e[-1]["guidance"] and e[-1]["no_receiver_visible"]
       and not e[-1]["receiver_description_reached"] and e[-1]["tunnel_receiver_requests_dropped"]>0 and len(e[-1]["phone_frames"])==2),
})
