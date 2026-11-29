"""Improve external collection only: retry the clock before parallel ADB use and decode numeric layer topology."""
from pathlib import Path
import sys
p=Path(sys.argv[1])
s=p.read_text()
a="""        source_probe.start(); console_probe.start()
        from correlate_frame_plane import capture as numeric_plane, clock as android_clock
        anchor=android_clock()
        start=now()"""
b="""        from correlate_frame_plane import capture as numeric_plane, clock as android_clock
        anchor=android_clock()
        start=now()
        source_probe.start();console_probe.start()"""
assert s.count(a)==1;p.write_text(s.replace(a,b))
clock=p.parent/'correlate_frame_plane.py';s=clock.read_text();a=' p=subprocess.run(["adb","shell","date","+%s.%3N"],capture_output=True,text=True,timeout=5,check=True)';b=""" for attempt,deadline in enumerate((12,20,30)):
  try:
   p=subprocess.run(["adb","shell","date","+%s.%3N"],capture_output=True,text=True,timeout=deadline,check=True)
   break
  except (subprocess.TimeoutExpired,subprocess.CalledProcessError):
   if attempt==2:raise"""
assert s.count(a)==1;clock.write_text(s.replace(a,b))
h=p.parent/'pixel_harness.py';s=h.read_text();a='            raw=shell(timeout=10)';b="""            raw=shell(timeout=10)
            from flinger_snapshot import read
            snapshot=subprocess.run(['adb','exec-out','dumpsys','SurfaceFlinger','--proto'],capture_output=True,timeout=12)
            try:
                numeric_snapshot=read(snapshot.stdout)
            except (ValueError,TypeError,struct.error) as exc:
                numeric_snapshot={'error':type(exc).__name__,'bytes_received':len(snapshot.stdout),'returncode':snapshot.returncode}
"""
assert s.count(a)==1;s=s.replace(a,b).replace('import subprocess\n','import subprocess\nimport struct\n');a="            out.append(item)";assert s.count(a)==1;h.write_text(s.replace(a,"            item['native_snapshot']=numeric_snapshot\n"+a))
