"""Observed phone lifecycle on an isolated emulator with synthetic incoming calls."""
import re
import subprocess
import time

from labui import PACKAGE, adb, launch


def phone_state():
    payload=adb('shell','dumpsys','telephony.registry')
    current=re.findall(r'^\s*mCallState\s*=\s*(\d+)\s*$',payload,re.M)
    return [int(n) for n in current]


def route():
    status=subprocess.run(['adb','shell','ip','route','get','198.51.100.9'],
                          capture_output=True,text=True,timeout=7)
    # Local route lookup only. No packet or Internet request is issued.
    match=re.search(r'\bdev\s+(\w+)',status.stdout)
    if not match:
        return None
    name=match[1]
    return 'wifi' if name.startswith('wlan') else ('cellular' if name.startswith(('rmnet','ccmni','wwan')) else name)


def wait_route(expected):
    limit=time.monotonic()+18
    current=None
    while time.monotonic()<limit:
        current=route()
        if current==expected: break
        time.sleep(.5)
    return current


def interactive():
    dump=adb('shell','dumpsys','power')
    match=re.search(r'^\s*mWakefulness=(\w+)',dump,re.M)
    return match[1] if match else None


def run(open_first, optical, emit, sound):
    if adb('shell','getprop','ro.kernel.qemu')!='1' and adb('shell','getprop','ro.boot.qemu')!='1':
        raise RuntimeError('Lifecycle suite requires an emulator')
    def observe(stage, start, **metadata):
        obs=optical('A',start,32)
        emit('lifecycle',stage=stage,**metadata,**obs,tone_ms=sound.first('A',start))
        return bool(obs['ok'])
    def ensure_playing(was_playing):
        if not was_playing:
            emit('lifecycle-reset',reason='prior intervention did not return advancing video')
            open_first()

    try:open_first()
    except (TimeoutError,RuntimeError) as initial:
        emit('lifecycle-setup-retry',error=type(initial).__name__)
        open_first()
    pid=adb('shell','pidof',PACKAGE)
    adb('shell','input','keyevent','KEYCODE_HOME')
    time.sleep(4)
    focus=adb('shell','dumpsys','window','displays')
    focused=re.search(r'mCurrentFocus=([^\n]+)',focus)
    backgrounded=bool(focused and PACKAGE not in focused[1])
    t=time.monotonic()
    launch()
    moving=observe('background-return',t,background_confirmed=backgrounded,
                   process_preserved=adb('shell','pidof',PACKAGE)==pid)
    ensure_playing(moving)

    adb('shell','input','keyevent','KEYCODE_SLEEP')
    time.sleep(4)
    asleep=interactive()
    t=time.monotonic()
    adb('shell','input','keyevent','KEYCODE_WAKEUP')
    adb('shell','wm','dismiss-keyguard')
    awake=interactive()
    moving=observe('screen-lock-unlock',t,before_wake=asleep,after_wake=awake)
    ensure_playing(moving)

    # Console GSM commands synthesize an incoming call inside the emulator.
    # There is no outbound telephone number or external call.
    number='5550107'
    pre=time.monotonic()
    time.sleep(2)
    before=sound.first('A',pre)
    try:
        adb('emu','gsm','call',number)
        time.sleep(1.2)
        ringing=phone_state()
        adb('emu','gsm','accept',number)
        time.sleep(1.2)
        established=phone_state()
        since=time.monotonic()
        time.sleep(4)
        during=sound.first('A',since)
    finally:
        adb('emu','gsm','cancel',number)
    t=time.monotonic()
    time.sleep(.4)
    moving=observe('virtual-incoming-call',t,before_call_tone_ms=before,ringing_state=ringing,
                   established_state=established,after_call_state=phone_state(),
                   tone_while_offhook_ms=during,media_muted_observed=(before is not None and
                       2 in established and during is None) if established else None)
    ensure_playing(moving)

    try:
        adb('shell','svc','data','enable')
        adb('shell','svc','wifi','enable')
        initial=wait_route('wifi')
        adb('shell','svc','wifi','disable')
        mid=wait_route('cellular')
        t=time.monotonic()
        observe('wifi-to-cellular',t,from_interface=initial,to_interface=mid,
                transition_verified=initial=='wifi' and mid=='cellular',
                source_path='controlled ADB loopback')
    finally:
        adb('shell','svc','wifi','enable')
    final=wait_route('wifi')
    t=time.monotonic()
    observe('cellular-to-wifi',t,from_interface=mid,to_interface=final,
            transition_verified=mid=='cellular' and final=='wifi',source_path='controlled ADB loopback')
