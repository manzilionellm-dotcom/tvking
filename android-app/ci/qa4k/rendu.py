"""Measure only the fixture actually visible in an installed Android player's fullscreen view."""
import argparse
import collections
import csv
import os
import http.server
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageDraw, ImageStat

CI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CI / "novatube_phone_gallery"))
from check_phone import PhoneScenario, PACKAGE
from competitor_playback import visible
from record_review import normalise
from phone_fixtures import PORT, ORIGIN

COLORS = [(190,32,30),(36,184,30),(28,54,191),(181,155,33),(28,166,165),(167,34,170),(170,170,170),(49,49,49)]
LEGACY = "com.manthefew"
os.environ["OMP_THREAD_LIMIT"]="1"

class ChartScenario(PhoneScenario):
    def lab_import_button(self):
        # Reprendre le geste OCR du test galerie validé. Un ancêtre Flutter
        # peut agréger « Add M3U » et avoir un rectangle couvrant tout l'écran.
        return super().lab_import_button()

    def words(self,name="current"):
        path=self.screenshot(name)
        with Image.open(path) as source:
            screen=source.convert("RGB"); scale=min(1.,1280/max(screen.size))
            if scale<1: screen=screen.resize(tuple(round(d*scale) for d in screen.size))
            encoded=io.BytesIO(); screen.save(encoded,format="PNG")
        text=subprocess.check_output(["tesseract","stdin","stdout","--psm","11","tsv"],input=encoded.getvalue(),stderr=subprocess.DEVNULL,timeout=45).decode()
        words=[]
        for w in csv.DictReader(io.StringIO(text),delimiter="\t"):
            label=normalise(w["text"] or "")
            if label: words.append((label,round((int(w["left"])+int(w["width"])/2)/scale),round((int(w["top"])+int(w["height"])/2)/scale)))
        return words

def make_media(root):
    root.mkdir(exist_ok=True, parents=True)
    for h in (360, 720, 1080, 2160):
        w = h * 16 // 9
        im = Image.new("RGB", (w, h))
        d = ImageDraw.Draw(im)
        for k,rgb in enumerate(COLORS):
            d.rectangle((k*w//8,0,(k+1)*w//8-1,h-1), fill=rgb)
        d.rectangle((0,0,w-1,h-1),outline=(235,235,235),width=max(4,w//160))
        d.ellipse((w//2-h//5, h*3//5-h//5, w//2+h//5, h*3//5+h//5),outline=(235,235,235),width=max(3,w//240))
        p=root/f"{h}.png"; im.save(p)
        subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-loop","1","-framerate","25","-i",str(p),
            "-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","2","-c:v","libx264","-threads","2",
            "-preset","veryfast","-crf","17","-vf","scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
            "-x264-params","colorprim=bt709:transfer=bt709:colormatrix=bt709","-g","50","-bf","0","-c:a","aac",
            "-ar","48000","-f","mpegts",str(root/f"{h}.ts")],check=True)
        # Re-multiplex timestamps continuously, preserving the identical encoded image.
        subprocess.run(["ffmpeg","-v","error","-nostdin","-y","-stream_loop","79","-i",str(root/f"{h}.ts"),
            "-map","0","-c","copy","-f","hls","-hls_time","2","-hls_list_size","0",
            "-hls_segment_filename",str(root/f"{h}-%03d.ts"),str(root/f"segments{h}.m3u8")],check=True)

def get_fixture(handler, path):
    state = handler.server
    if path == "channels.m3u":
        return f'#EXTM3U\n#EXTINF:-1 group-title="Bench",Mire locale\n{ORIGIN}/mire.m3u8\n'.encode()
    if path == "mire.m3u8":
        if state.mode == "fixed":
            return get_fixture(handler,"stream1080.m3u8")
        return ("#EXTM3U\n" + "".join(f'#EXT-X-STREAM-INF:BANDWIDTH={rate},RESOLUTION={h*16//9}x{h},CODECS="avc1.640033,mp4a.40.2"\nstream{h}.m3u8\n' for h,rate in [(360,500000),(720,1200000),(1080,3800000),(2160,11000000)])).encode()
    match = re.fullmatch(r"stream(360|720|1080|2160)\.m3u8",path)
    if match:
        h=int(match[1]); end=min(78,6+int((time.monotonic()-state.origin)/2)); start=max(0,end-5)
        return ("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXT-X-INDEPENDENT-SEGMENTS\n" +
            f"#EXT-X-MEDIA-SEQUENCE:{start}\n"+"".join(f"#EXTINF:2.000,\n{h}-{i:03}.ts\n" for i in range(start,end+1))).encode()
    if re.fullmatch(r"(360|720|1080|2160)-[0-9]{3}\.ts", path):
        p=state.media/path
        if p.is_file():
            state.requests.append([round(time.monotonic()-state.origin,1),path])
            return p.read_bytes()
    return None

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*ignored): pass
    def do_GET(self):
        path=self.path.split("?")[0].lstrip("/")
        # Journal limité à nos noms de fichiers synthétiques ; aucune URL client.
        self.server.http_requests.append([round(time.monotonic()-self.server.origin,1), path])
        body=get_fixture(self,path)
        if body is None:
            self.send_error(404); return
        self.send_response(200)
        self.send_header("Content-Type","video/mp2t" if path.endswith(".ts") else "application/vnd.apple.mpegurl")
        self.send_header("Content-Length",str(len(body))); self.send_header("Cache-Control","no-store")
        self.end_headers()
        try: self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError): pass

def analyze(im):
    im=im.convert("RGB"); w,h=im.size
    def close(p,q): return max(abs(a-b) for a,b in zip(p,q)) <= 44
    # Match ordered picture bars on a straight scanline; UI logos/tools can't satisfy the pattern.
    for y in range(h//6, h*3//5, max(1,h//48)):
        endpoints=[]
        for c in COLORS:
            loc=[x for x in range(0,w,2) if close(im.getpixel((x,y)),c)]
            if len(loc)<w//27: break
            endpoints.append((loc[0],loc[-1]))
        if len(endpoints)!=8 or any(abs(endpoints[i][1]-endpoints[i+1][0])>w//55 for i in range(7)): continue
        band=(endpoints[6][0]-endpoints[1][0])/5; left=round(endpoints[1][0]-band); right=round(left+8*band)
        if right-left<w*.6: continue
        xc=(endpoints[1][0]+endpoints[1][1])//2
        lines=[yy for yy in range(h) if close(im.getpixel((xc,yy)),COLORS[1])]
        if not lines or max(lines)-min(lines)<h*.35: continue
        top=min(lines); bottom=max(lines)
        while top>0 and max(im.getpixel((xc,top-1)))-min(im.getpixel((xc,top-1)))<24 and min(im.getpixel((xc,top-1)))>190: top-=1
        while bottom<h-1 and max(im.getpixel((xc,bottom+1)))-min(im.getpixel((xc,bottom+1)))<24 and min(im.getpixel((xc,bottom+1)))>190: bottom+=1
        rect=[max(0,left),top,min(w,right),bottom+1]
        colors=[list(im.getpixel(((a+b)//2,y))) for a,b in endpoints]
        return dict(screen_px=list(im.size),video_rect_px=rect,source_swatch_rgb=COLORS,measured_swatch_rgb=colors)
    return None

def measure(ui, dest, mode, state):
    # Android affiche une aide la première fois qu'une app cache les barres.
    # Sa surcouche assombrit les couleurs : la fermer par le bouton public avant
    # de capturer la mire, sans modifier les préférences système par ADB.
    point=ui.accessibility_point(r"^\s*(?:Got it|OK|Compris)\s*$",package="com.android.systemui")
    if point:
        ui.adb("shell","input","tap",*map(str,point))
        time.sleep(.8)
    deadline=time.monotonic()+(48 if mode=="adaptive" else 37)
    last=None
    while time.monotonic()<deadline:
        im=Image.open(io.BytesIO(ui.adb("exec-out","screencap","-p",binary=True,timeout=44)))
        metrics=analyze(im)
        if metrics:
            last=metrics
            im.save(dest/f"{mode}.png")
            if mode=="fixed" and time.monotonic()>state.origin+8: break
        time.sleep(2)
    if last:
        last["selected_segment_requests"]=list(state.requests)
        return last
    raise RuntimeError("The benchmark chart did not appear at presentation size in Android's composition.")

def launch(ui,component):
    ui.adb("shell","am","force-stop",ui.package)
    ui.adb("shell","am","start","-W","-n",component)
    time.sleep(2)

def fields(ui):
    """Lit les vrais champs éditables de l'écran, sans toucher aux données privées."""
    ui.adb("shell","uiautomator","dump","/sdcard/qa4k-fields.xml",timeout=12)
    xml=ui.adb("exec-out","cat","/sdcard/qa4k-fields.xml")
    (ui.out/"last-fields.xml").write_text(xml)
    root=ET.fromstring(xml)
    result=[]
    for node in root.iter("node"):
        if node.get("package") != ui.package or not node.get("class","").endswith("EditText"):
            continue
        bounds=list(map(int,re.findall(r"\d+",node.get("bounds",""))))
        if len(bounds)!=4 or bounds[2]<=bounds[0] or bounds[3]<=bounds[1]: continue
        label=" ".join(node.get(key,"") for key in ("resource-id","hint","text","content-desc")).lower()
        result.append((label, ((bounds[0]+bounds[2])//2,(bounds[1]+bounds[3])//2)))
    return result

def open_nova(ui, first, details):
    component=ui.adb("shell","cmd","package","resolve-activity","--brief","-a","android.intent.action.MAIN","-c","android.intent.category.LAUNCHER",ui.package).strip().splitlines()[-1]
    if "/" not in component: raise RuntimeError("Installed APK has no public launcher")
    launch(ui,component)
    if first:
        ui.allow_notifications()
        point=ui.lab_import_button()
        ui.screenshot("nova-before-import")
        ui.adb("shell","input","tap",*map(str,point))
        deadline=time.monotonic()+25
        point=None
        while time.monotonic()<deadline:
            ui.screenshot("nova-import-form")
            editors=fields(ui)
            # L'ancien banc touchait le mot URL avec OCR : le titre pouvait
            # recevoir le tap sans donner le focus au champ. On touche le centre
            # du véritable EditText qui porte l'étiquette M3U/URL.
            point=next((point for label,point in editors if re.search(r"m3u|http|url",label)
                        and not re.search(r"epg|name|nom|optional",label)),None)
            if point is None and editors:
                # Sur Android 11 les EditText Flutter observés ont tous leurs
                # libellés accessibles vides. Le mot URL se trouve à l'intérieur
                # du premier champ dans la capture réelle : associer cette
                # position OCR au centre du champ voisin, sans choisir le nom.
                label_point=ui.find("url",bounds=(0,.13,1,.62),timeout=2)
                if label_point:
                    candidates=[pos for _,pos in editors if abs(pos[1]-label_point[1])<ui.height*.05]
                    if len(candidates)==1:
                        point=candidates[0]
                        details["m3u_field_match"]="visible URL label associated with unique adjacent EditText"
            if point: break
            time.sleep(.6)
        if point is None: raise RuntimeError("Le véritable champ URL M3U n'est pas accessible")
        ui.adb("shell","input","tap",*map(str,point))
        ui.adb("shell","input","text",ORIGIN+"/channels.m3u")
        ui.screenshot("nova-url-entered")
        details.setdefault("onboarding_actions",[]).append("entered synthetic URL in M3U EditText")
        # Enter peut être consommé par l'IME : fermer le clavier puis toucher
        # le bouton affiché donne la même action utilisateur sur tous les skins.
        ui.key("KEYCODE_BACK",.7)
        button=ui.accessibility_point(r"sign in and load|connect.*load|connexion|connecter|charger|add the list",package=ui.package)
        if button is None:
            button=ui.find("connect|connexion|load|charger",timeout=7)
        if button is None: raise RuntimeError("Bouton de validation M3U introuvable")
        ui.adb("shell","input","tap",*map(str,button))
        ui.screenshot("nova-submitted")
        details["onboarding_actions"].append("tapped visible playlist submit")
        if not ui.lab_home(35): raise RuntimeError("La liste M3U n'est pas arrivée sur l'accueil après validation")
    else:
        if not ui.lab_home(24): raise RuntimeError("Stored NOVATUBE playlist did not reopen")
    ui.tap_word("live|direct",timeout=12)
    ui.tap_word("mire",bounds=(.12,0,.75,1),timeout=14)
    if not ui.find("cast",bounds=(.55,0,1,.3),timeout=2):
        pt=ui.find("mire",bounds=(.12,0,.65,.85),timeout=2)
        if pt: ui.adb("shell","input","tap",*map(str,pt))

def fill_legacy(ui):
    # N'envoyer le formulaire que si l'écran contient réellement une URL.
    # Un champ « nom » seul n'est pas une importation de playlist réussie.
    editors=fields(ui)
    writable=[(label,point) for label,point in editors
              if not re.search(r"user|password|device|code|pin",label)]
    urls=[(label,point) for label,point in writable
          if re.search(r"url|http|link|lien|address|adresse|m3u",label)]
    if not urls: return 0
    for label,point in writable:
        val=ORIGIN+"/channels.m3u" if (label,point) in urls else ("Mire" if re.search(r"name|nom|title",label) else None)
        if val is None: continue
        ui.adb("shell","input","tap",*map(str,point))
        ui.adb("shell","input","text",val)
    ui.key("KEYCODE_BACK",.6)
    return len(urls)

def save_legacy_screen(ui, dest):
    # Keep only individually verified UI words. All QR codes and unknown/device-specific text stay masked.
    image=Image.open(io.BytesIO(ui.adb("exec-out","screencap","-p",binary=True))).convert("RGB")
    raw=io.BytesIO(); image.save(raw,format="PNG")
    tsv=subprocess.check_output(["tesseract","stdin","stdout","--psm","11","tsv"],input=raw.getvalue(),stderr=subprocess.DEVNULL).decode()
    allowed=set("no network internet connection please check your server error failed trial expired activation required playlist upload play online app 4k player m3u home add live tv settings about user device key mac address refresh retry exit start scan qr code initial loading unrecognized invalid communication domain channel channels list link reload information data update portal".split())
    redacted=Image.new("RGB",image.size,(36,36,36))
    import csv
    words=[]
    for row in csv.DictReader(io.StringIO(tsv),delimiter="\t"):
        word=re.sub(r"[^a-z0-9]","",row["text"].lower())
        if word not in allowed: continue
        x,y,w,h=[int(row[k]) for k in ("left","top","width","height")]
        redacted.paste(image.crop((x,y,x+w,y+h)),(x,y)); words.append(word)
    redacted.save(dest)
    return words

def open_legacy(ui,first,details):
    launch(ui,"com.manthefew/com.kkstore.fourkplayer.HomeActivity")
    typed=not first; seen=collections.Counter()
    for step in range(35):
        if analyze(Image.open(io.BytesIO(ui.adb("exec-out","screencap","-p",binary=True)))): return
        controls,editor=visible(ui); page=" ".join(controls)
        # L'appareil est synthétique. Garder la preuve originale de ce parcours
        # pour le diagnostic privé ; ne publier que les captures masquées.
        ui.screenshot("legacy-step-"+str(step))
        try:
            (ui.out/("legacy-step-"+str(step)+".xml")).write_text(ui.adb("exec-out","cat","/sdcard/qa-playback-ui.xml"))
        except subprocess.SubprocessError: pass
        menu_words=set("live tv channels settings movies series account change choose player language general playlist playlists manage m3u add remove activate activation expiration device id code address mac key select server servers portal portals list lists content refresh reload trial online login local url http stream streaming xtream source sources parental audio guide favorites favourites all other options ok back support help profile media interface choose edit setting apk update display network links connect database provider information version delete app pin external loading categories groups upload extend expiry date browser website following information no available".split())
        safe=[" ".join(w for w in label.split() if w in menu_words) for label in controls]
        screen_words=sorted(set(w for w in safe if w))
        if screen_words not in details.setdefault("public_menu_words",[]): details["public_menu_words"].append(screen_words)
        # Expose only matched words rather than complete labels which could contain activation identifiers.
        labels=("no internet connection","please check your internet connection","network error","server error","connection failed",
          "trial expired","trial period has expired","trial has expired","expired","activation required","no playlist","scan qr","terms of use","internal server error",
          "trial","activation","device key","device id","mac address","pin","adding playlist","add playlist","add m3u","add list",
          "playlist","m3u","settings","live tv","live","mire locale","manage playlists","retry","refresh","reload","upload your playlist","extend expiry date","no server","no playlist found","change server")
        matched=[l for l in labels if l in page]
        if matched not in details["observed_screens"]: details["observed_screens"].append(matched)
        stop=next((k for k in labels[:14] if k in page and k!="no playlist"),None)
        if stop: raise RuntimeError("Launched 4K Player's public screen displayed: "+stop)
        if editor and not typed:
            try: typed=bool(fill_legacy(ui))
            except (ET.ParseError,subprocess.SubprocessError): pass
            if typed: continue
        candidates=(["save","add","ok","done","next"] if typed and editor else [])+[
          "allow","while using the app","mire locale","mire"]+ (["all channels","all","live tv","live"] if typed else [])+[
          "add m3u xtream","add playlist","add m3u","m3u playlist","m3u url","playlist url","manage playlists",
          "change playlist","manage playlist","change server","add server","add portal","manage portals","playlists","playlist","select playlist","server settings","servers","portals",
          "settings","setting","network","refresh","retry"]
        chosen=next((k for k in candidates if k in controls and seen[(tuple(matched),k)]<2),None)
        if chosen:
            details.setdefault("onboarding_actions",[]).append(chosen)
            seen[(tuple(matched),chosen)]+=1; ui.adb("shell","input","tap",*map(str,controls[chosen])); time.sleep(1.0); continue
        bucket=(tuple(matched),"read")
        seen[bucket]+=1
        if seen[bucket]==2 and any(seen[(tuple(matched),k)] for k in ("settings","setting","playlist","manage playlists","change server")):
            ui.key("KEYCODE_BACK",1)
            continue
        if seen[bucket]>=4: raise RuntimeError("The public 4K Player screen did not offer a working local-playlist action. Observed: "+", ".join(matched))
        time.sleep(1.5)
    raise RuntimeError("4K Player did not open the fixture using its public launcher and controls.")

def main():
    parser=argparse.ArgumentParser(); parser.add_argument("media",type=Path); parser.add_argument("output",type=Path)
    parser.add_argument("--players",choices=("both","novatube"),default="both")
    args=parser.parse_args()
    make_media(args.media)
    state=http.server.ThreadingHTTPServer(("127.0.0.1",PORT),Handler); state.media=args.media; state.mode="fixed"; state.origin=time.monotonic(); state.requests=[]; state.http_requests=[]
    threading.Thread(target=state.serve_forever,daemon=True).start()
    args.output.mkdir(parents=True,exist_ok=True)
    results={}
    players=(("4kplayer",LEGACY),("novatube",PACKAGE)) if args.players=="both" else (("novatube",PACKAGE),)
    for title,package in players:
        dest=args.output/title; dest.mkdir(exist_ok=True); traces=args.media/(title+"-internal"); traces.mkdir(exist_ok=True)
        ui=ChartScenario(traces,"emulator-5554",package=package)
        for mode in ("fixed","adaptive"):
            record=results[title+"-"+mode]={"package":package,"status":"unmeasured","observed_screens":[]}
            # Un lecteur en arrière-plan ne doit pas contaminer le journal de
            # variantes de l'autre. On arrête seulement ces deux apps du labo.
            for other in (LEGACY,PACKAGE):
                ui.adb("shell","am","force-stop",other)
            state.mode=mode; state.requests=[]; state.http_requests=[]; state.origin=time.monotonic()
            try:
                if title=="4kplayer": open_legacy(ui,mode=="fixed",record)
                else: open_nova(ui,mode=="fixed",record)
                record.update(measure(ui,dest,mode,state)); record["status"]="measured"
            except Exception as exc:
                record["reason"]=str(exc)
                record["requested_ts"]=list(state.requests)
                try:
                    ui.screenshot(mode+"-original-blocker")
                    (ui.out/"foreground-activity.txt").write_text(ui.adb("shell","dumpsys","activity","activities"))
                    (ui.out/"foreground-windows.txt").write_text(ui.adb("shell","dumpsys","window","windows"))
                    (ui.out/"errors.log").write_text(ui.adb("logcat","-d","-v","threadtime","AndroidRuntime:E","ActivityManager:E","flutter:E","*:S"))
                    shutil.copytree(ui.out,dest/(mode+"-private-diagnostics"),dirs_exist_ok=True)
                except Exception as diagnostic_error:
                    record["diagnostic_error_type"]=type(diagnostic_error).__name__
                if title=="novatube": record["visible_public_words"]=save_legacy_screen(ui,dest/(mode+"-blocker-redacted.png"))
                if title=="4kplayer": record["visible_public_words"]=save_legacy_screen(ui,dest/(mode+"-blocker-redacted.png"))
                if title=="4kplayer" and mode=="fixed" and not state.requests:
                    results[title+"-adaptive"]={"package":package,"status":"unmeasured","reason":"Fixed fixture onboarding unavailable on same device."}; break
            finally:
                record["fixture_http_requests"]=list(state.http_requests)
                (args.output/"results.json").write_text(json.dumps(results,indent=2)+"\n")
    state.shutdown()
    print(json.dumps({k:[v["status"],v.get("reason"),v.get("video_rect_px")] for k,v in results.items()},indent=2))
    # Un job vert ne doit jamais être interprété comme un comparatif validé
    # quand aucune image n'a été vue. Les preuves restent téléversées « always ».
    if len(results)!=len(players)*2 or any(value["status"]!="measured" for value in results.values()):
        raise SystemExit(2)

if __name__=="__main__": main()
