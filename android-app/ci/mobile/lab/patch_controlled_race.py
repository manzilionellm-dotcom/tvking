"""Instrument the software receiver and UI driver for one bounded, ordered diagnostic."""
from pathlib import Path
import sys
here=Path(sys.argv[1])
def edit(path, before, after):
    text=path.read_text()
    if text.count(before)!=1:
        raise ValueError(f'Unexpected pinned protocol in {path.name}: {before[:40]}')
    path.write_text(text.replace(before,after))
renderer=here/'cast_renderer.py'
edit(renderer,'        self.events = []','''        self.events = []
        self.ab_armed = False
        self.ab_stopped = threading.Event()
        self.ab_waiting = threading.Event()''')
edit(renderer,'self.emit("receiver-frame",letter=obs[0],frame=obs[1])','self.emit("receiver-frame",letter=obs[0],previous=prior[1],frame=obs[1])')
edit(renderer,'                elif action=="Stop": owner.stop()', '''                elif action=="Stop":
                    if owner.ab_waiting.is_set():
                        owner.emit("race-stop-soap-received")
                        owner.ab_stopped.set()
                    owner.stop()''')
edit(renderer,'                    fields=f"<CurrentTransportState>{owner.state}', '''                    snapshot=owner.state
                    marker=owner.last[0] if owner.last else None
                    held=bool(owner.ab_armed and snapshot=="PLAYING" and marker=="B")
                    if held:
                        owner.emit("race-B-playing-held")
                        owner.ab_waiting.set()
                        released=owner.ab_stopped.wait(9)
                        owner.emit("race-B-response-release",after_soap_stop=released)
                    fields=f"<CurrentTransportState>{snapshot}''')
edit(renderer,'                self.reply(env.encode())','''                try:
                    self.reply(env.encode())
                except (BrokenPipeError,ConnectionResetError):
                    if action=="GetTransportInfo" and held:
                        owner.emit("race-B-response-disconnected")
                    return
                if action=="GetTransportInfo" and snapshot=="PLAYING" and marker in ("A","B"):
                    owner.emit("race-playing-reply-sent",letter=marker)''')
driver=here/'vpn-device.py'
edit(driver,"obs=moving('A',touch,'receiver-image')","""obs=moving('A',touch,'receiver-image')
    ready=time.monotonic()+8
    while not any(e["event"]=="race-playing-reply-sent" and e["letter"]=="A" for e in renderer.events):
        if time.monotonic()>=ready:raise TimeoutError("A PLAYING response was not confirmed")
        time.sleep(.04)""")
edit(driver,"t=time.monotonic();tap(nx);moving('B',t,'receiver-zap');active_letter='B'","""renderer.ab_armed=True
        t=time.monotonic();tap(nx);moving('B',t,'receiver-zap');active_letter='B'
        if not renderer.ab_waiting.wait(5):
            raise TimeoutError("signed app did not request B state after two receiver frames")""")
edit(driver,"except Exception as ex:log.emit('remote-zap-incomplete',mode=name,error=type(ex).__name__)","""except Exception as ex:
        log.emit('remote-zap-incomplete',mode=name,error=type(ex).__name__)
        raise""")
edit(driver,"stop=control(apk,'stop',log.emit);t=time.monotonic();tap(stop)","""stop=control(apk,'stop',log.emit);t=time.monotonic()
    log.emit('race-user-stop',mode=name,clock=t,hold_pending=renderer.ab_waiting.is_set() and not renderer.ab_stopped.is_set())
    tap(stop)""")
# Clicking non-visible fallback controls would invalidate the end-to-end diagnosis.
phone=here/'phone_cast_return.py'
chunk=phone.read_text()
a=chunk.index('            if not foreground():return',chunk.index('if not tapped:'))
b=chunk.index('        until=start+30',a)
phone.write_text(chunk[:a]+'            return {"ok":False,"cause":"visible play not identified","visible_button_tapped":False}\n'+chunk[b:])
for p in (renderer,driver,phone):
    compile(p.read_text(),str(p),'exec')
