"""Remove only the other 7 MOTION test edition, and verify fresh Android evidence."""
import json,re,subprocess,sys,time
from pathlib import Path
allowed={'com.manzilionellm.tvking','com.manzilionellm.tvking.lab'}
current,dest=sys.argv[1],Path(sys.argv[2])
if current not in allowed:raise ValueError('Unexpected edition')
other,=allowed-{current}
def sh(*a):
    return subprocess.run(['adb','shell',*a],capture_output=True,text=True,timeout=14)
def state():
    proc=sh('pidof',other)
    window=sh('dumpsys','window','windows')
    if proc.returncode not in (0,1) or window.returncode:raise RuntimeError('Unable to distinguish packages and active windows')
    # Match complete Android package/component, so the public ID does not also match LAB.
    ids=[int(v) for v in proc.stdout.split() if v.isdecimal()]
    wins=[l for l in window.stdout.splitlines()if re.search(r'^\s*(?:Window #\d+ Window\{|mCurrentFocus=Window\{)',l) and re.search(r'(?<![.\w])'+re.escape(other)+r'/',l)]
    return dict(other_pid=ids,other_window_refs=len(wins))
before=state()
out=sh('am','force-stop',other)
if out.returncode:raise RuntimeError('Unable to stop other 7 MOTION edition')
for _ in range(10):
    after=state()
    if not after['other_pid'] and not after['other_window_refs']:break
    time.sleep(.5)
success=not after['other_pid'] and not after['other_window_refs']
dest.write_text(json.dumps(dict(edition=current,other=other,before=before,after=after,exclusivity_verified=success))+'\n')
if not success:raise RuntimeError('Other 7 MOTION process or windows still present')
