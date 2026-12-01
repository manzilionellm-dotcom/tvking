"""Transitions visibles sur flux MPEG-TS avec compte à une seule connexion."""
import json
import time
import handset_probe as probe
from seed_avd import seed

def launch():
    probe.adb("shell","am","start","-W","-n",probe.result["package"]+"/com.example.tv_king.MainActivity",timeout=75)

def start():
    # Le test porte sur le lecteur. L'import depuis le presse-papiers est éprouvé
    # sans préparation de la base dans une matrice distincte.
    launch()
    time.sleep(8)
    seed()
    probe.route_witness()
    probe.adb("reverse","tcp:18225","tcp:18225")
    launch()
    # Attendre le vrai menu (le démarrage à froid peut dépasser 20 s dans l'AVD chargé).
    row=None
    for _ in range(3):
        try:
            row=probe.find(r"bench\s*00001",6)
            break
        except RuntimeError:
            probe.tap(probe.find(r"(?:^|\n)(?:live(?: tv)?|direct)(?:\n|$)",75))
        try:
            row=probe.find(r"bench\s*00001",28)
            break
        except RuntimeError:
            pass
    if row is None: raise RuntimeError("Live menu did not reach the channel rail")
    prior,_,_=probe.moving(1,12,archive="before-channel-open")
    lo=time.monotonic_ns()
    probe.tap(row)
    hi=time.monotonic_ns()
    seq,_,obs=probe.moving(1,45,archive="after-channel-open")
    (probe.out/"opening.json").write_text(json.dumps(obs))
    if not seq:
        raise RuntimeError("CH01 not observed in motion after selection")
    probe.result["opening"]={"press_ns":[lo,hi],"preview_seen":bool(prior),
        "cell_preview":prior[-1]["marker"]["cell_px"] if prior else None,
        "cell_playing":seq[-1]["marker"]["cell_px"],
        "moving_upper_s":round((seq[0]["end_ns"]-lo)/1e9,3)}
    if seq[-1]["marker"]["cell_px"] <12:
        row=probe.find(r"bench\s*00001",10)
        before=time.monotonic_ns()
        probe.tap(row)
        motion,_,_=probe.moving(1,28,archive="fullscreen")
        if motion:probe.result["fullscreen_after_second_tap"]={"cell":motion[-1]["marker"]["cell_px"],"moving_upper_s":round((motion[0]["end_ns"]-before)/1e9,3)}
    probe.save()

try:
    probe.campaign(start,requested=10,cut_durations=())
except Exception as error:
    probe.result["driver_error"]=str(error)[:250]
    raise
finally:
    sessions=[json.loads(line) for line in (probe.out/"ts-sessions.jsonl").read_text().splitlines()]
    probe.result["sessions"]={"admitted_max":max((i.get("admitted_active",0) for i in sessions),default=0),
        "attempt_overlap_429":sum(i["kind"]=="rejected_overlap" for i in sessions),
        "redirects":sum(i["kind"]=="redirect" for i in sessions),
        "opened":sum(i["kind"]=="opened" for i in sessions)}
    probe.save()
