"""Measure both players with the same two target programmes rendered full-screen."""
import io
import os
import time
from PIL import Image
import handset_probe as phone
from avd_smoke import adb


def verify_fullscreen():
    shots,_,_ = phone.moving(1,20)
    if not shots:
        raise RuntimeError("CH01 is not moving")
    obs, pixels = phone.marker()
    if not pixels or not obs["marker"]:
        raise RuntimeError("current video area unknown")
    width, _ = Image.open(io.BytesIO(pixels)).size
    fixed = obs["marker"]
    x=round(fixed["stripe_first_white_x"]+19*fixed["cell_px"])
    y=max(0,round(fixed["stripe_y"]-4*fixed["cell_px"]))
    for label, action in [("initial",None),("select_visible_video",["input","tap",str(x),str(y)]),
                          ("select_remote",["input","keyevent","KEYCODE_DPAD_CENTER"])]:
        if action:
            adb("shell",*action)
            time.sleep(2)
        samples,_,_ = phone.moving(1,14,archive="tv-"+label)
        if samples and samples[-1]["marker"]["cell_px"]*42/width >= .60:
            phone.result["fullscreen_verification"]={"frame":samples[-1]["marker"],"display_width":width,
                                                     "target_fraction":samples[-1]["marker"]["cell_px"]*42/width,"action":label}
            phone.result["initial_age_s"]=phone.source_age(samples[-1])
            return
    raise RuntimeError("full-screen moving target unconfirmed")


def tv_start():
    if os.environ["BENCH_PACKAGE"]=="ar.tvplayer.tv":
        import tv_pilot
        import outage_suite
        # The existing UI driver hands off to its outage campaign on first motion.
        # This wrapper runs the same paired campaign below after full-screen validation.
        outage_suite.run=lambda adb,folder: None
        tv_pilot.main()
    else:
        phone.begin()
    verify_fullscreen()

try:
    phone.campaign(tv_start, requested=int(os.environ.get("BENCH_ZAPS","8")))
except Exception as error:
    phone.result["driver_error"]=str(error)[:250]
    raise
finally:
    phone.save()
