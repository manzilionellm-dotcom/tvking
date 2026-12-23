"""Read-only inventory of an explicitly selected Android device."""
import argparse
import json
import re
import subprocess
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument("--serial",required=True)
p.add_argument("--output",type=Path,required=True)
a=p.parse_args()
def shell(*args):
    return subprocess.check_output(["adb","-s",a.serial,"shell",*args],timeout=30).decode(errors="replace").strip()
props=["ro.product.manufacturer","ro.product.model","ro.product.device","ro.build.version.release",
       "ro.build.version.sdk","ro.hardware","ro.kernel.qemu"]
data={x:shell("getprop",x) for x in props}
data["mem_total"]=next(x for x in shell("cat","/proc/meminfo").splitlines() if x.startswith("MemTotal:"))
data["battery_temperature_tenths_c"]=next((int(x.split(":")[1]) for x in shell("dumpsys","battery").splitlines() if x.strip().startswith("temperature:")),None)
data["low_power_setting"]=shell("settings","get","global","low_power")
data["display_size"]=shell("wm","size")
data["display_density"]=shell("wm","density")
data["packages"]={}
for pkg in ("com.sevenmotion.tv.seven_tv","com.ottplay.ottplay","ar.tvplayer.tv","com.smarters.smarterspro","com.smarterspro.smartersprotv"):
    info=shell("dumpsys","package",pkg)
    version=re.search(r"^\s*versionName=(.+)$",info,re.M)
    code=re.search(r"\bversionCode=(\d+)",info)
    if version and code:
        data["packages"][pkg]=dict(versionName=version[1].strip(),versionCode=int(code[1]))
a.output.write_text(json.dumps(data,indent=2,ensure_ascii=False))
