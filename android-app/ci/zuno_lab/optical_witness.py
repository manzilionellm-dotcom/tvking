"""Importe deux mires par les contrôles de ZUNO, puis observe les pixels de la sortie Android."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
from android_ui import visible_nodes
from hub_remote import dpad_to_server, live_row_visible
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from read_display_capture import decode
from display_capture import capture_png
from optical_film import Recorder, clocked_key, score as score_film
from zuno_ui_path import next_step, normalized

APK_PACKAGE = os.environ.get("BENCH_PACKAGE", "com.sevenmotion.tv.seven_tv")
URL = "http://127.0.0.1:18471/channels.m3u"
ALLOWED = set("zuno live direct settings movies films series guide sources playlists channels add my source connect load paste file xtream m3u url server username password playlist list enter http mire a b all favourites favorites search watch now loading welcome allow while using app notifications ok continue start skip done english francais deutsch select language langue serveur reglages mes ma liste listes ajouter ajouter ma source coller fichier codes sign in and se connecter et charger autoriser sources series my channels toutes les chaines favoris".split())


def adb(*parts, timeout=15, check=True):
    return subprocess.run(["adb", *parts], capture_output=True, timeout=timeout, check=check).stdout


def key(code):
    adb("shell", "input", "keyevent", code)


def tap(x, y):
    adb("shell", "input", "tap", str(int(x)), str(int(y)), timeout=25)


def screen():
    return Image.open(io.BytesIO(capture_png())).convert("RGB")


def words(im):
    buff = io.BytesIO()
    im.save(buff, "PNG")
    output = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], input=buff.getvalue(),
                            capture_output=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=20, check=True).stdout.decode(errors="replace")
    items = []
    for row in csv.DictReader(io.StringIO(output), delimiter="\t"):
        labels = normalized(row["text"]).split()
        x, y, w, h = [int(row[k]) for k in ("left","top","width","height")]
        for i, label in enumerate(labels):
            if label in ALLOWED:
                items.append((label, x + (i + .5) * w / len(labels), y + h / 2))
    return items




def event(folder, state, **details):
    with (folder / "events.jsonl").open("a") as f:
        f.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "monotonic": time.monotonic(),
                            "state": state, **details})+"\n")


def observe_ui(folder, state, classify=None, retry=False):
    ns, ts, im, focused = [], [], None, []
    try:
        if retry:
            try:
                raw=adb("exec-out","screencap","-p",timeout=5)
                im=Image.open(io.BytesIO(raw)).convert("RGB")
                event(folder,"input-cross-check",sensor="android-screencap")
            except (OSError, ValueError, subprocess.SubprocessError):
                event(folder,"input-cross-check",sensor="console-fallback")
        if im is None:
            im = screen()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        event(folder, "screen-unavailable", stage=state, reason=type(exc).__name__)
    if im is not None:
        size = im.size
        try:
            ts = words(im)
        except (OSError, subprocess.SubprocessError):
            event(folder, "ocr-unavailable", stage=state)
    else:
        # La phase de configuration peut employer les coordonnées exactes
        # d’un contrôle accessible. La mesure vidéo ultérieure exige des pixels.
        raw_size = adb("shell", "wm", "size", timeout=4, check=False)
        matches = re.findall(rb"(?:Physical|Override) size:\s*(\d+)x(\d+)", raw_size)
        if not matches:
            event(folder, "display-size-unavailable", stage=state)
            raise RuntimeError("Dimensions de la sortie Android indisponibles")
        size = tuple(map(int, matches[-1]))
    # Le dump de l’émulateur peut attendre une interface idle. Un contrôle
    # OCR déjà reconnu évite tout appel à uiautomator sur cet écran.
    if retry or im is None or classify is None or classify([], ts, size)[0] == "wait":
        try:
            ns = visible_nodes(APK_PACKAGE, focused)
        except (OSError, subprocess.SubprocessError):
            event(folder, "semantics-unavailable", stage=state)
    # Ne conserver que des mots d'interface connus et une empreinte des pixels.
    event(folder, state, ocr=[(w,int(x),int(y)) for w,x,y in ts], size=size,
          sha256_rgb=hashlib.sha256(im.tobytes()).hexdigest() if im is not None else None,
          semantics=[(sorted(set(re.findall(r"[a-z]+", t)) & ALLOWED), int(x), int(y), c.endswith("EditText"))
                     for t,x,y,c in ns if (set(re.findall(r"[a-z]+", t)) & ALLOWED or c.endswith("EditText"))])
    return ns, ts, size, im, focused


def open_fixture(folder, stop_at_grid=False, observer=None):
    phase = "after-submit" if os.environ.get("ZUNO_PRELOADED_BY_PANEL") == "yes" else "choose"
    via_sources = False
    backed_out = False
    deadline = time.monotonic() + 180
    actions = {}
    last_action = {}
    previous = None
    remote_steps = 0
    remote_positions = set()
    hub_focus_attempts = 0
    live_keys_at = None
    last_restore = 0.0
    while time.monotonic() < deadline:
        if phase == "after-submit":
            # Le lanceur système offre aussi des entrées Live/Settings.
            # N'envoyer le D-pad/Pointeur qu'à cette activité ZUNO.
            try:
                activity = adb("shell", "dumpsys", "activity", "activities", timeout=6).decode(errors="replace")
            except (OSError, subprocess.SubprocessError):
                event(folder, "foreground-unavailable"); time.sleep(.5); continue
            tops = [s for s in activity.splitlines() if re.search(r"topResumedActivity|mResumedActivity", s)]
            if not tops:
                event(folder, "foreground-unavailable"); time.sleep(.5); continue
            if not any(APK_PACKAGE + "/" in s for s in tops):
                if time.monotonic() - last_restore >= 12:
                    adb("shell", "am", "start", "-n", APK_PACKAGE + "/com.example.tv_king.MainActivity")
                    event(folder, "setup-restore-foreground")
                    last_restore = time.monotonic()
                time.sleep(1.5); continue
        def classify(ns, ts, size):
            return next_step(ns, ts, size, phase, via_sources, backed_out)
        ns, ts, size, image, focus = observe_ui(folder, phase, classify, retry=previous is not None)
        if observer is not None:
            observer(image, ts, ns, size)
        # Évaluer l'arbre et les pixels séparément. Un écran initial figé de
        # la console ne doit pas masquer un formulaire interactif déjà présent.
        ax_action, ax_point = classify(ns, [], size) if ns else ("wait", None)
        if ax_action != "wait":
            action, point = ax_action, ax_point
        else:
            action, point = classify(ns, ts, size)
        now = time.monotonic()
        if phase == "after-submit" and action == "live":
            # Le vrai hub place ces cinq libellés dans la même rangée. Un
            # assistant système qui les disperse ne doit déclencher aucune touche.
            if not live_row_visible(ns, ts, size):
                event(folder, "unconfirmed-hub-row"); time.sleep(.5); continue
            if live_keys_at is None:
                for _ in range(5):
                    key("KEYCODE_DPAD_LEFT"); time.sleep(.16)
                key("KEYCODE_DPAD_CENTER")
                event(folder, "setup-open-live-dpad", left=5, center=1)
                live_keys_at = time.monotonic()
                previous = action
                time.sleep(2); continue
            if now - live_keys_at < 15:
                time.sleep(.5); continue
        if action == previous == "server" and image is not None:
            move, selected = dpad_to_server(ns, ts, image, focus)
            if move and selected not in remote_positions and remote_steps < 8:
                remote_positions.add(selected)
                remote_steps += 1
                event(folder,"hub-dpad",key=move,focused=selected[0],evidence=selected[1])
                key("KEYCODE_" + move)
                time.sleep(.5)
                continue
            if move is None and not remote_positions and hub_focus_attempts < 3:
                # La télécommande peut entrer sur la barre haute ou dans le
                # bandeau. Ces seules directions ne déclenchent aucune action.
                direction=("KEYCODE_DPAD_DOWN","KEYCODE_DPAD_UP","KEYCODE_DPAD_UP")[hub_focus_attempts]
                hub_focus_attempts += 1
                event(folder,"hub-focus-search",key=direction)
                key(direction)
                time.sleep(.5)
                continue
            # La touche de direction suivante ne se suppose jamais efficace.
            if remote_positions:
                event(folder,"hub-focus-unconfirmed",actions=remote_steps)
        if previous and action != previous and action != "wait":
            remote_positions.clear()
            remote_steps = 0
        if action == "wait" or now - last_action.get(action, 0) < 6:
            time.sleep(.4)
            continue
        actions[action] = actions.get(action, 0) + 1
        if actions[action] > 2 or (action in {"type-url", "submit-button"} and actions[action] > 1):
            event(folder, "navigation-stalled", phase=phase, action=action)
            raise RuntimeError("Le contrôle TV ne change pas d’écran : " + action)
        event(folder, "ui-action", phase=phase, action=action,
              sensor="accessibility" if ax_action != "wait" else "pixels",
              point=[int(v) for v in point] if point else None)
        previous = action
        last_action[action] = now
        if action == "channel-a" and stop_at_grid:
            event(folder,"two-channel-grid-detected")
            return
        if point is not None:
            tap(*point)
        if action == "channel-a":
            return
        if action in {"return-to-hub", "return-from-settings"}:
            key("KEYCODE_BACK")
            backed_out = True
        elif action == "add-m3u":
            via_sources = True
            phase = "url"  # route dédiée ouverte avec initialMode=m3u
        elif action == "choose-m3u":
            phase = "url"
        elif action == "type-url":
            adb("shell", "input", "text", URL)
            key("KEYCODE_ENTER")  # TextInputAction.done => _submit
            phase = "after-submit"
            last_action["submit-button"] = time.monotonic()
        time.sleep(.7)
    event(folder, "navigation-timeout", phase=phase, actions=actions)
    raise RuntimeError("Aucune ouverture de la chaîne A confirmable dans le délai")


def read_marker(im):
    gray = im.convert("L")
    w,h=im.size
    for top,bottom in ((0,0),(0,24),(0,48),(24,0),(24,24),(48,0),(48,48)):
        vh=min(h-top-bottom,w*9/16)
        vw=vh*16/9
        x=(w-vw)/2
        y=top+(h-top-bottom-vh)/2
        cy=round(y+vh*650/1080)
        scores=[gray.getpixel((round(x+vw*(496+32*i)/1920),cy)) for i in range(30)]
        ch,n=decode(scores)
        if ch:
            return ch,n,(round(x+vw*.25),round(y+vh*640/1080),round(x+vw*.75),round(y+vh*660/1080))
    return None,None,None


REFERENCE_WINDOW_S = 9

def motion(folder, name, target, timeout, rows, save=False, *, started_at=None):
    deadline=(time.monotonic() if started_at is None else started_at)+timeout
    prev=None
    while time.monotonic()<deadline:
        start=time.monotonic()
        im=screen()
        ch,n,box=read_marker(im)
        end=time.monotonic()
        rows.append([name,start,end,ch,n])
        if ch and ch==target:
            if save:
                # Cette bande contient exclusivement les cases binaires vérifiées de la mire.
                im.crop(box).save(folder / f"marker-{name}-{n}.png")
            if prev is not None and 0<(n-prev)%3000<300:
                return end
            prev=n
        else:
            prev=None
    return None


def run(folder, count, target_window_s=REFERENCE_WINDOW_S):
    diagnostic = (APK_PACKAGE.endswith(".lab.tracediag") and os.environ.get("ZUNO_DIAG_FULL_SCREEN") == "yes")
    if target_window_s != REFERENCE_WINDOW_S and not diagnostic:
        raise ValueError("Fenêtre étendue réservée au diagnostic des phases")

    folder.mkdir(exist_ok=True, parents=True)
    event(folder,"started", package=APK_PACKAGE, source="two synthetic HLS 1080p25; 2 s segments")
    if not diagnostic:
        open_fixture(folder)
    rows=[]
    cases=[]
    recorder=None
    def persist():
        with (folder/"samples.csv").open("w",newline="") as f:
            w=csv.writer(f);w.writerow(["trial","host_before_s","host_after_s","channel","counter"]);w.writerows(rows)
        (folder/"trials.json").write_text(json.dumps(cases,indent=2))
    try:
        seen=motion(folder,"onboard","A",10,rows,True)
        if not seen:
            key("KEYCODE_DPAD_CENTER")
            seen=motion(folder,"confirm","A",15,rows,True)
        if not seen:
            observe_ui(folder,"missing-motion")
            raise RuntimeError("Plein écran A non confirmé par deux compteurs croissants")
        event(folder,"first-moving-channel",channel="A")
        # Suite prédéfinie, même ordre quel que soit le résultat. Les délais sont des bornes hautes.
        last_confirmed="A"
        recorder=Recorder(folder/"films-android")
        recorder.start()
        for i in range(count*2):
            phase="spaced" if i<count else "burst"
            target="B" if i%2==0 else "A"
            code="KEYCODE_CHANNEL_DOWN" if i%2==0 else "KEYCODE_CHANNEL_UP"
            if last_confirmed == target or last_confirmed is None:
                raise RuntimeError("Destination initiale non prouvée ; série interrompue.")
            dispatch=time.monotonic()
            attempt = {"number":i+1,"phase":phase,"key":code,"target":target,
                       "from":last_confirmed,"dispatch_s":dispatch,"movement_upper_ms":None,
                       "status":"dispatch-requested"}
            cases.append(attempt)
            persist()
            try:
                before,after=clocked_key(code)
                attempt.update(key_elapsed_min=before,key_elapsed_max=after)
                attempt["status"] = "command-returned"
                observation_start=time.monotonic()
                attempt.update(observation_start_s=observation_start,
                               target_window_s=target_window_s, reference_window_s=REFERENCE_WINDOW_S,
                               reference_window_status="unknown", movement_upper_over_9s=None)
                end=motion(folder,str(i+1),target,target_window_s,rows,i<2,started_at=observation_start)
                attempt["observation_end_s"]=end if end is not None else time.monotonic()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                event(folder, "trial-collection-failure", number=i+1, stage=attempt["status"],
                      reason=type(exc).__name__)
                attempt["status"] = ("dispatch-uncertain" if attempt["status"] == "dispatch-requested"
                                     else "capture-failed")
                raise
            if end is None:
                attempt.update(status="target-timeout", reference_window_status="not-confirmed")
                raise RuntimeError("Destination non confirmée ; conserver l’expiration puis recalibrer hors série.")
            # La fenêtre historique lance une capture tant que le délai n'est
            # pas écoulé. Une capture lancée à temps peut se terminer plus tard.
            inside_reference = rows[-1][1] < observation_start + REFERENCE_WINDOW_S
            attempt.update(status="verified-motion",movement_upper_ms=round((end-dispatch)*1000,3),
                           reference_window_status="verified-motion" if inside_reference else "not-confirmed",
                           movement_upper_over_9s=end-dispatch > REFERENCE_WINDOW_S)
            persist()
            last_confirmed=target
            if phase=="spaced":
                time.sleep(max(0,dispatch+5-time.monotonic()))
    finally:
        persist()
        if recorder is not None:
            complete=recorder.finish()
            verified_film=score_film(recorder.out,cases)
            if not complete:
                event(folder,"continuous-film-incomplete")
            if sys.exc_info()[0] is None and (not complete or len(verified_film) != count*2 or
                    any(row.get("outcome") != "mouvement_observe" for row in verified_film)):
                raise RuntimeError("La totalité des commandes doit aussi être visible sur le film")
    if target_window_s > REFERENCE_WINDOW_S and any(
            trial["reference_window_status"] != "verified-motion" for trial in cases):
        raise RuntimeError("Série recueillie ; au moins une cible n’était pas confirmée dans la fenêtre de référence de 9 s")


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--count",type=int,default=100)
    p.add_argument("--target-window-seconds", type=int, choices=(REFERENCE_WINDOW_S, 20),
                   default=REFERENCE_WINDOW_S)
    a=p.parse_args()
    run(a.folder,a.count,a.target_window_seconds)
