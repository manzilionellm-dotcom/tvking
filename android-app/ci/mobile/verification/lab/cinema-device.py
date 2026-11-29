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
    home();tap(candidate(r"^(Movies|Films|Cin.ma)$",35));time.sleep(.5)
    deadline=now()+42;tile=None;last_retry=now()
    while now()<deadline:
        if any(e["resource"]=="poster-movie" for e in source.events):
            from poster_probe import poster,screen
            try:tile=poster(screen(),"movie")
            except (OSError,subprocess.SubprocessError):tile=None
            if tile is not None:log.emit("film-poster-pixels",match=True);break
        try:ns=list(tree().iter("node"))
        except (ET.ParseError,subprocess.SubprocessError,TimeoutError):
            time.sleep(.3);continue
        still_home=any(re.search(r"From your channels|Your television|This device's address|Votre télévision",label(n),re.I) for n in ns)
        if still_home and now()-last_retry>=4:
            movie_tab=next((n for n in ns if n.get('package')==PACKAGE and re.fullmatch(r'Movies|Films|Cin.ma',label(n),re.I)),None)
            if movie_tab is not None:tap(movie_tab);last_retry=now();time.sleep(.55);continue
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
    tap(tile)
    return candidate(r"^(Watch( now)?|Play( now)?|Resume|Regarder|Lire|Reprendre)$",18)


def resource_seen(name,since):
    return any(e["resource"]==name and e["t"]>=since for e in source.events)


def first_movie():
    play=movie_detail();anchor=engine_anchor();t=now();tap(play)
    try:frame=observe("A",30)
    finally:log.emit("film-runtime",engine=player_at(anchor),movie_http=resource_seen("movie",t))
    if not resource_seen("movie",t):raise RuntimeError("movie HTTP was not observed")
    log.emit("film-first",touch_to_advancing_ms=round(1000*(frame["observed_at"]-t)),counter=frame["frame"],engine=player_at(anchor),
             desired_tone_ms=audio.first("A",t),cellular_prompt=frame["cellular_dialog"])


def tracks():
    click(controls(r"^Tracks$|^Pistes$"))
    french=candidate(r"French|Français|Französisch|\bfra\b",12)
    t=now();click(french)
    # The mobile track tile changes the stream but keeps the sheet open (onTap only
    # sets AudioTrack). Close it explicitly before measuring the outgoing device PCM.
    adb("shell","input","keyevent","KEYCODE_BACK");time.sleep(.3)
    frame=observe("A",18);tone=audio.first("B",t)
    log.emit("second-audio",counter=frame["frame"],tone_880_ms=tone,verified=tone is not None)
    click(controls(r"^Tracks$|^Pistes$"))
    selected=None
    for _ in range(8):
        nodes=list(tree().iter("node"))
        def box(n):return list(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
        heads=[box(n) for n in nodes if re.search(r"(?i)subtitles|sous.titres",label(n)) and n.get('package')==PACKAGE]
        if heads:
            min_y=min(v[1] for v in heads if len(v)==4)
            rows=[n for n in nodes if n.get('package')==PACKAGE and n.get('enabled')=='true'
                  and re.search(r"English|Anglais|\beng\b",label(n),re.I) and len(box(n))==4 and box(n)[1]>=min_y]
            if rows:selected=next((n for n in rows if n.get('clickable')=='true'),rows[0]);break
        w,h=dimensions()
        try:adb('shell','input','swipe',str(w//2),str(int(h*.83)),str(w//2),str(int(h*.44)),'380',timeout=8)
        except subprocess.TimeoutExpired:pass
        time.sleep(.3)
    if selected is None:raise TimeoutError("eligible English subtitle in the subtitle portion of the sheet unavailable")
    click(selected);adb('shell','input','keyevent','KEYCODE_BACK');time.sleep(.5)
    shown=False;accessible=False
    from PIL import Image,ImageOps
    import io
    for _ in range(8):
        try:accessible |= any(re.search(r"LAB\s*SUB\s*(ONE|TWO)",label(n),re.I)for n in tree().iter('node'))
        except Exception:pass
        if shutil.which('tesseract'):
            im=Image.open(io.BytesIO(snapshot())).convert('RGB')
            w,h=im.size;im=im.crop((0,int(h*.30),w,h));img=io.BytesIO();im.save(img,format='PNG')
            try:chars=subprocess.run(['tesseract','stdin','stdout','--psm','11'],input=img.getvalue(),capture_output=True,timeout=8).stdout.decode(errors='replace')
            except subprocess.TimeoutExpired:continue
            if re.search(r'LAB\s*SUB\s*(ONE|TWO)',chars,re.I):shown=True;break
    log.emit("subtitle",choice_tapped=True,render_visible=shown,android_semantic_caption=accessible)


def rotate_resume():
    try:before=observe("A",5)
    except TimeoutError:
        play=movie_detail();click(play);before=observe("A",18)

    for axis in ("1","0"):
        adb("shell","settings","put","system","accelerometer_rotation","0")
        adb("shell","settings","put","system","user_rotation",axis);time.sleep(.7)
        frame=observe("A",14);log.emit("rotation",screen=dimensions(),frame=frame["frame"],
                                       previous=before["frame"]);before=frame
    # Actually play past 60 seconds, the product's minimum for a saved movie position.
    if before["frame"]/2<55:
        try:
            w,h=dimensions();adb('shell','input','tap',str(w//2),str(h//2))
            slider=next((n for n in tree().iter('node') if n.get('package')==PACKAGE and n.get('class')=='android.widget.SeekBar'),None)
            if slider is not None:
                l,t,r,b=map(int,re.findall(r'-?\d+',slider.get('bounds')))
                adb('shell','input','tap',str(int(l+(r-l)*.55)),str((t+b)//2))
                time.sleep(.7);before=observe('A',9)
                log.emit('visible-seek',frame=before['frame'],at_s=before['frame']/2)
        except (TimeoutError,subprocess.SubprocessError):pass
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
        try:frame=observe("A",6)
        except TimeoutError:
            if not observations and not resource_seen('movie',t):
                try:actual=candidate(r'^Resume$|^Reprendre$',3);click(actual);log.emit('resume-button-retry',observed_real_button=True)
                except TimeoutError:pass
            continue
        value=frame["frame"]/2;observations.append(value)
        if abs(value-original)<6:break
    log.emit("film-resume",before_s=original,after_samples_s=observations,button_resume=documented,
             first_match_ms=round((now()-t)*1000) if observations and abs(observations[-1]-original)<6 else None)


def episodes():
    home();tap(candidate(r"(?im)^(Movies|Films|Cin.ma)$",28));tap(candidate(r"(?im)^\s*(TV Series|Series|Séries TV|Séries)\b",25))
    try:tile=candidate(r"LABSERIES",12)
    except TimeoutError:
        if not any(e["resource"]=="get_series" for e in source.events):raise
        from poster_probe import poster,screen
        visual=poster(screen(),"series") if any(e["resource"]=="poster-series" for e in source.events) else None
        if visual is not None:
            tap(visual);log.emit("series-poster-pixels",match=True);return play_episodes_after_poster()
        w,h=dimensions();tile=None
        for n in tree().iter("node"):
            v=list(map(int,re.findall(r'-?\d+',n.get('bounds',''))))
            if n.get('package')==PACKAGE and n.get('clickable')=='true' and len(v)==4 and v[1]>.26*h and v[3]-v[1]>.18*h and v[2]-v[0]>.14*w:
                tile=n;break
        if tile is None:raise
        log.emit("series-poster",method="sole series fixture and real rendered card")
    tap(tile)
    return play_episodes_after_poster()

def play_episodes_after_poster():
    first=candidate(r"LABEP1",22);anchor=engine_anchor();t=now();click(first)
    try:first_frame=observe("A",30)
    finally:log.emit("episode1-runtime",engine=player_at(anchor),server_match=resource_seen("episode1",t))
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


def guide_archive():
    # Guide starts at the current local whole hour. The ten-minute completed item is visible
    # on the actual Guide timeline, via the released Home's Account/TV Guide controls.
    home()
    account=candidate(r"(?im)^(?:My account|Mon compte)$",25);click(account)
    guide=candidate(r"(?im)TV Guide|Guide TV|Guide télé",27);click(guide)
    log.emit('real-account-guide',ui=curated_state())
    try:item=candidate(r'(?i)LABREPLAY',16)
    except TimeoutError:
        w,h=dimensions()
        adb('shell','input','swipe',str(round(.48*w)),str(round(.43*h)),str(round(.88*w)),str(round(.43*h)),'420')
        item=candidate(r'(?i)LABREPLAY',16)
    anchor=engine_anchor();t=now();click(item)
    log.emit('guide-archive-action',bounds=item.get('bounds'))
    try:frames=observe('B',35)
    finally:
        log.emit('replay-runtime',engine=player_at(anchor),source_timeshift_requested=resource_seen('replay',t),route='Account > TV Guide > archived item')
    requested=resource_seen('replay',t)
    log.emit('server-replay',ok=requested,frame=frames['frame'],engine=player_at(anchor),source_timeshift_requested=requested,
             touch_to_advancing_ms=round(1000*(frames['observed_at']-t)),
             matching_archive_minutes=(source.programs[0][1]-source.programs[0][0])//60,route='TV Guide')
    if not requested:raise RuntimeError('archive time and duration did not match provider')

def replay():
    # In the actual simple mobile Home, channel cards launch playback. SearchScreen's
    # channel result explicitly supports a long-press and opens the programmes sheet.
    home()
    search=candidate(r"^(Search|Recherche|Rechercher)$",35);tap(search)
    from labui import ime_shown
    deadline=now()+48;edit=None;last_touch=now();typed=False
    while now()<deadline:
        try:ns=list(tree().iter('node'))
        except (ET.ParseError,subprocess.SubprocessError,TimeoutError):time.sleep(.3);continue
        edit=next((n for n in ns if n.get("package")==PACKAGE and n.get('class')=='android.widget.EditText'),None)
        if edit is not None or ime_shown():break
        if now()-last_touch>4:
            same=next((n for n in ns if n.get('package')==PACKAGE and re.fullmatch(r'Search|Recherche|Rechercher',label(n),re.I)),None)
            if same is not None:
                try:tap(same)
                except subprocess.TimeoutExpired:pass
            last_touch=now()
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
    limit=now()+32;row=None;seen_suggestions=0
    while now()<limit and row is None:
        from ui_state import attach
        ns=[n for n in attach() if n.get('class')!='android.widget.EditText']
        rs=[n for n in ns if re.search(r'\bLABLIVE\b',label(n),re.I)]
        long_rows=[n for n in rs if n.get('long-clickable')=='true']
        row=next(iter(long_rows),None)
        # SearchResultCard can expose its nested Material badge and genre on a separate
        # Android virtual node. The fixture has exactly one live result; suggestions
        # lack this LIVE/Others combination. Preserve the real card bounds.
        if row is None:
            qualifying=[n for n in ns if re.search(r'\bLIVE\b',label(n),re.I) and re.search(r'\bOthers\b',label(n),re.I)]
            if qualifying:
                row=max(qualifying,key=lambda n:int(n.get('long-clickable')=='true')*2+int(n.get('clickable')=='true'))
                log.emit('actual-search-live-card',matches=len(qualifying),bounds=row.get('bounds'),long_clickable=row.get('long-clickable'))
        if row is None:
            seen_suggestions+=len(rs);time.sleep(.35)
    log.emit("search-replay-row",found=row is not None,skipped_suggestion_observations=seen_suggestions,ui=curated_state())
    if row is None:raise TimeoutError("normal search results never replaced matching suggestion")
    held=accessibility(row,"long")
    def physical_hold():
        x1,y1,x2,y2=map(int,re.findall(r'-?\d+',row.get('bounds')));x=(x1+x2)//2;y=(y1+y2)//2
        adb("shell","input","swipe",str(x),str(y),str(x),str(y),"1090")
    if not held:physical_hold()
    if held:
        try:candidate(r"programmes.*Replay|programs.*Replay",4)
        except TimeoutError:physical_hold()
    log.emit('actual-channel-details',ui=curated_state())
    button(r"programmes.*Replay|programs.*Replay",19)
    log.emit("replay-list",ui=curated_state())
    anchor=engine_anchor();t=now();button(r"LABREPLAY",25)
    try:
        try:frame=observe("B",12)
        except TimeoutError:
            tap(find(r"^Replay$|^Revoir$"));frame=observe("B",18)
    finally:
        log.emit("replay-runtime",engine=player_at(anchor),source_timeshift_requested=resource_seen("replay",t))
    requested=resource_seen("replay",t)
    log.emit("server-replay",frame=frame['frame'],engine=player_at(anchor),source_timeshift_requested=requested,ok=requested,
             touch_to_advancing_ms=round(1000*(frame["observed_at"]-t)),
             matching_archive_minutes=(source.programs[0][1]-source.programs[0][0])//60)


with tempfile.TemporaryDirectory() as tmp,CinemaSource(tmp) as source,AudioProbe() as audio:
    # The panel advertises UTC. The generated URL is checked against the actual archived item's UTC minute.
    # The historical item must be in "today" on the phone. Around UTC midnight,
    # use a fixed UTC−6 client while the synthetic provider keeps its declared UTC.
    # This changes only the disposable AVD display zone, never either clock.
    zone="Pacific/Marquesas" if time.gmtime().tm_min<16 else "Etc/GMT+6"
    adb("shell","settings","put","global","auto_time_zone","0")
    subprocess.run(["adb","shell","cmd","alarm","set-timezone",zone],capture_output=True)
    adb("shell","setprop","persist.sys.timezone",zone)
    log.emit("archive-clocks",provider_zone="UTC",avd_zone=adb("shell","getprop","persist.sys.timezone"),
             avd_utc_epoch=adb("shell","date","+%s"),programme_utc_epoch=source.programs[0][0])
    subprocess.run(["adb","shell","cmd","media_session","volume","--stream","3","--set","12"],capture_output=True)
    vol=subprocess.run(["adb","shell","cmd","media_session","volume","--stream","3","--get"],capture_output=True,text=True)
    log.emit("android-media-volume",observed=re.findall(r"volume is (\d+)",vol.stdout,re.I))
    adb("reverse",f"tcp:{PORT}",f"tcp:{PORT}")
    log.emit("input",sha256=prepare_apk(apk),fixture="124 s MP4, H.264 1920x1080, frame clock 2 Hz, AAC eng 440 Hz/fra 880 Hz, mov_text")
    imported=False
    if os.environ.get("SEVEN_CINEMA_SEED")!="1":imported=log.try_stage("personal-Xtream",import_xtream)
    def fixture_only():
        # All writes take place after reset, with a second blank-playlist guard in the fixture.
        prepare_apk(apk);db="/data/user/0/"+PACKAGE+"/app_flutter/tv_king.db"
        from ui_state import wait_for_schema
        wait_for_schema(db)
        adb("shell","am","force-stop",PACKAGE)
        adb("shell","/data/local/tmp/seven-seed-cinema",db,str(source.programs[0][0]),str(source.programs[0][1]))
        uid=adb("shell","stat","-c","%u",db)
        if not uid.isdigit() or int(uid)<10000:raise RuntimeError("wrong app database owner")
        adb("shell",f"chown {uid}:{uid} {db}*");launch()
        log.emit("seeded",fixture="new blank LAB database only, synthetic Xtream, normal film/replay buttons")
    if imported or log.try_stage("seed-controlled-source",fixture_only):
        if os.environ.get("SEVEN_REPLAY_FIRST")=="1":
            if not log.try_stage("account-guide-archive",guide_archive):log.try_stage("search-archive",replay)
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
