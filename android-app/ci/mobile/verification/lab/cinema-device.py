"""Film, restart/resume, track selection, rotation, series and server-provided replay."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.etree import ElementTree as ET
from cinema_source import BASE, PORT, CinemaSource
from audio_probe import AudioProbe
from extended_ui import *
from ui_state import click,button,candidate,curated_state
from labui import PACKAGE,adb,tap,press,launch,tree,locate,label

apk,out=map(Path,sys.argv[1:]);out.mkdir(parents=True,exist_ok=True);log=Log(out/"cinema.jsonl")


def import_xtream():
    source_form(r"^(?:Xtream Codes|Codes Xtream)$", [BASE, "lab", "lab"])
    calibration=dismiss_calibration(12)
    locate(r"^(Movies|Films|Cin.ma)$",60)
    log.emit("source-added-sheet",dismissed=calibration)
    if not any(e["resource"]=="login" for e in source.events):raise RuntimeError("no matching login request")
    log.emit("import-xtream",ok=True)


def movie_detail():
    home();button(r"^(Movies|Films|Cin.ma)$",35)
    deadline=now()+35;tile=None
    while now()<deadline:
        ns=list(tree().iter("node"))
        hits=[n for n in ns if "labmovie" in label(n).lower()]
        if hits:tile=next((n for n in hits if n.get("clickable")=="true"),hits[0]);break
        # Sole synthetic film present in the API's response. Use its real poster tile.
        if resource_seen("get_vod_streams",deadline-35):
            for n in ns:
                if n.get("package")!=PACKAGE or n.get("clickable")!="true":continue
                box=list(map(int,re.findall(r'-?\d+',n.get("bounds",""))))
                if len(box)==4 and box[3]-box[1]>320 and box[2]-box[0]>160 and box[1]>525 and box[3]<1690:
                    tile=n;break
        if tile is not None:break
        time.sleep(.25)
    log.emit("movie-navigation",ui=curated_state(),poster=tile is not None)
    if tile is None:raise TimeoutError("No actual synthetic poster on Movies")
    click(tile)
    return candidate(r"^(Watch( now)?|Play( now)?|Resume|Regarder|Lire|Reprendre)$",18)


def resource_seen(name,since):
    return any(e["resource"]==name and e["t"]>=since for e in source.events)


def first_movie():
    play=movie_detail();anchor=engine_anchor();t=now();click(play)
    try:frame=observe("A",30)
    finally:log.emit("film-runtime",engine=player_at(anchor),movie_http=resource_seen("movie",t))
    if not resource_seen("movie",t):raise RuntimeError("movie HTTP was not observed")
    log.emit("film-first",touch_to_advancing_ms=round(1000*(frame["observed_at"]-t)),counter=frame["frame"],engine=player_at(anchor),
             desired_tone_ms=audio.first("A",t),cellular_prompt=frame["cellular_dialog"])


def tracks():
    tap(controls(r"^Tracks$|^Pistes$"))
    fr=locate(r"French|Français|Französisch|\bfra\b",8)
    t=now();tap(fr)
    time.sleep(1)
    # Some UI builds close the sheet after a choice. Only press Back if the sheet is still open.
    try:locate(r"^AUDIO$",2);adb("shell","input","keyevent","KEYCODE_BACK")
    except TimeoutError:pass
    frame=observe("A")
    tone=audio.first("B",t)
    log.emit("second-audio",counter=frame["frame"],tone_880_ms=tone,
             verified=tone is not None)
    tap(controls(r"^Tracks$|^Pistes$"))
    candidates=[n for n in tree().iter("node") if re.search(r"English|Anglais|\beng\b",label(n),re.I)]
    if not candidates:raise TimeoutError("English subtitle row unavailable")
    tap(candidates[-1]);time.sleep(.5)
    try:locate(r"^AUDIO$",2);adb("shell","input","keyevent","KEYCODE_BACK")
    except TimeoutError:pass
    shown=False
    # Subtitle rendering is checked separately from selecting its menu item.
    if shutil.which("tesseract"):
        for _ in range(6):
            raw=snapshot()
            chars=subprocess.run(["tesseract","stdin","stdout","--psm","11"],input=raw,capture_output=True,timeout=10).stdout.decode(errors="replace")
            if re.search(r"LAB\s*SUB\s*(ONE|TWO)",chars,re.I):shown=True;break
    log.emit("subtitle",choice_tapped=True,render_visible=shown)


def rotate_resume():
    before=observe("A")
    for axis in ("1","0"):
        adb("shell","settings","put","system","accelerometer_rotation","0")
        adb("shell","settings","put","system","user_rotation",axis);time.sleep(.7)
        frame=observe("A",14);log.emit("rotation",screen=dimensions(),frame=frame["frame"],
                                       previous=before["frame"]);before=frame
    # Actually play past 60 seconds, the product's minimum for a saved movie position.
    deadline=now()+90
    while before["frame"]/2<68 and now()<deadline:
        time.sleep(1.8);before=observe("A",8)
    if before["frame"]/2<65:raise TimeoutError("60s movie resume threshold not reached")
    original=before["frame"]/2
    adb("shell","input","keyevent","KEYCODE_BACK")
    locate(r"^Resume$|^Reprendre$",12)
    button=movie_detail()
    documented="resum" in label(button).lower() or "repren" in label(button).lower()
    t=now();tap(button)
    # mpv may first render the beginning before a persisted seek is applied.
    observations=[];deadline=now()+12
    while now()<deadline:
        frame=observe("A",7);value=frame["frame"]/2;observations.append(value)
        if abs(value-original)<6:break
    log.emit("film-resume",before_s=original,after_samples_s=observations,button_resume=documented,
             first_match_ms=round((now()-t)*1000) if abs(observations[-1]-original)<6 else None)


def episodes():
    home();button(r"^(Movies|Films|Cin.ma)$",25);button(r"^(TV Series|Series|Séries TV|Séries)$",20)
    tap(find(r"LABSERIES"))
    first=find(r"LABEP1");t=now();tap(first);first_frame=observe("A",18)
    log.emit("episode1",duration_ms=round((first_frame['observed_at']-t)*1000),server_match=resource_seen("episode1",t))
    # Natural end and auto-next are separate from manually choosing episode 2.
    deadline=now()+155;second=None
    while now()<deadline:
        snap=witness(snapshot())
        if snap and snap[0]=="B":
            second=observe("B",8);break
        time.sleep(1.5)
    log.emit("next-episode",automatic=bool(second),source_requested=resource_seen("episode2",t),
             frame=second["frame"] if second else None)
    if not second:
        adb("shell","input","keyevent","KEYCODE_BACK")
        tap(find(r"LABEP2"));second=observe("B",16)
        log.emit("manual-episode2",frame=second["frame"])


def replay():
    # In the actual simple mobile Home, channel cards launch playback. SearchScreen's
    # channel result explicitly supports a long-press and opens the programmes sheet.
    home()
    search=candidate(r"^(Search|Recherche|Rechercher)$",35);click(search)
    from labui import ime_shown
    deadline=now()+27;edit=None;retry=False;typed=False
    while now()<deadline:
        ns=list(tree().iter('node'))
        edit=next((n for n in ns if n.get("package")==PACKAGE and n.get('class')=='android.widget.EditText'),None)
        if edit is not None or ime_shown():break
        if not retry and now()+16>deadline:
            same=next((n for n in ns if n.get('package')==PACKAGE and re.fullmatch(r'Search|Recherche|Rechercher',label(n),re.I)),None)
            if same is not None:
                try:tap(same)
                except subprocess.TimeoutExpired:pass
            retry=True
        time.sleep(.35)
    if edit is not None:typed=accessibility(edit,'set','LABLIVE')
    if not typed and (edit is not None or ime_shown()):
        if edit is not None:click(edit)
        adb('shell','input','text','LABLIVE',timeout=12);typed=True
    log.emit('search-form',field=edit is not None,typed=typed,ui=curated_state())
    if not typed:raise TimeoutError("global Search did not focus its Android text field")
    if ime_shown():
        try:adb('shell','input','keyevent','KEYCODE_BACK',timeout=8)
        except subprocess.TimeoutExpired:pass
    limit=now()+22;row=None
    while now()<limit and row is None:
        rs=[n for n in tree().iter('node') if n.get('package')==PACKAGE and n.get('class')!='android.widget.EditText' and re.search(r'\bLABLIVE\b',label(n),re.I)]
        row=next((n for n in rs if n.get('long-clickable')=='true'),None)
        if row is None:row=next((n for n in rs if n.get('clickable')=='true'),None)
        if row is None:time.sleep(.35)
    log.emit("search-replay-row",found=row is not None,ui=curated_state())
    if row is None:raise TimeoutError("global Search did not show the channel")
    if not accessibility(row,"long"):
        x1,y1,x2,y2=map(int,re.findall(r'-?\d+',row.get('bounds')));x=(x1+x2)//2;y=(y1+y2)//2
        adb("shell","input","swipe",str(x),str(y),str(x),str(y),"1050")
    button(r"programmes.*Replay|programs.*Replay",19)
    log.emit("replay-list",ui=curated_state())
    anchor=engine_anchor();t=now();button(r"LABREPLAY",25)
    try:frame=observe("B",12)
    except TimeoutError:
        tap(find(r"^Replay$|^Revoir$"));frame=observe("B",18)
    requested=resource_seen("replay",t)
    log.emit("server-replay",frame=frame['frame'],engine=player_at(anchor),source_timeshift_requested=requested,ok=requested,
             touch_to_advancing_ms=round(1000*(frame["observed_at"]-t)),
             matching_archive_minutes=(source.programs[0][1]-source.programs[0][0])//60)


with tempfile.TemporaryDirectory() as tmp,CinemaSource(tmp) as source,AudioProbe() as audio:
    # The panel advertises UTC. The generated URL is checked against the actual archived item's UTC minute.
    adb("shell","setprop","persist.sys.timezone","UTC")
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    log.emit("input",sha256=prepare_apk(apk),fixture="124 s MP4, H.264 1920x1080, frame clock 2 Hz, AAC eng 440 Hz/fra 880 Hz, mov_text")
    imported=False
    if os.environ.get("SEVEN_CINEMA_SEED")!="1":imported=log.try_stage("personal-Xtream",import_xtream)
    def fixture_only():
        # All writes take place after reset, with a second blank-playlist guard in the fixture.
        prepare_apk(apk);db="/data/user/0/"+PACKAGE+"/app_flutter/tv_king.db"
        until=now()+60
        while now()<until:
            if subprocess.run(["adb","shell","test","-s",db]).returncode==0:break
            time.sleep(.3)
        time.sleep(1)
        adb("shell","am","force-stop",PACKAGE)
        adb("shell","/data/local/tmp/seven-seed-cinema",db,str(source.programs[0][0]),str(source.programs[0][1]))
        uid=adb("shell","stat","-c","%u",db)
        if not uid.isdigit() or int(uid)<10000:raise RuntimeError("wrong app database owner")
        adb("shell",f"chown {uid}:{uid} {db}*");launch()
        log.emit("seeded",fixture="new blank LAB database only, synthetic Xtream, normal film/replay buttons")
    if imported or log.try_stage("seed-controlled-source",fixture_only):
        if os.environ.get("SEVEN_REPLAY_FIRST")=="1":log.try_stage("replay",replay)
        if log.try_stage("first-film",first_movie):
            log.try_stage("tracks",tracks)
            log.try_stage("rotation-resume",rotate_resume)
        log.try_stage("series",episodes)
        if os.environ.get("SEVEN_REPLAY_FIRST")!="1":log.try_stage("replay",replay)
    (out/"cinema-endpoints.json").write_text(json.dumps(source.events))

assess(log, {
    "personal_xtream": ("import-xtream", lambda e: e[-1]["ok"]),
    "film_advancing": ("film-first", lambda e: e[-1]["touch_to_advancing_ms"] > 0),
    "film_audio": ("film-first", lambda e: e[-1]["desired_tone_ms"] is not None),
    "second_audio_track": ("second-audio", lambda e: e[-1]["verified"]),
    "subtitles_rendered": ("subtitle", lambda e: e[-1]["render_visible"]),
    "orientation": ("rotation", lambda e: len(e)==2 and e[0]["screen"] == list(reversed(e[1]["screen"]))),
    "resume_after_relaunch": ("film-resume", lambda e: e[-1]["button_resume"] and e[-1]["first_match_ms"] is not None),
    "first_episode": ("episode1", lambda e: e[-1]["server_match"]),
    "next_episode": ("next-episode", lambda e: e[-1]["automatic"] and e[-1]["source_requested"]),
    "replay": ("server-replay", lambda e: e[-1]["ok"]),
})
