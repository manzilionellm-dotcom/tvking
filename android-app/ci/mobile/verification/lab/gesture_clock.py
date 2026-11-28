"""Bound a touchscreen injection on both sides of the adb transport."""
import re,time

def align(adb):
    values=[]
    for _ in range(5):
        before=time.monotonic();raw=adb('shell','date','+%s.%N',timeout=4);after=time.monotonic()
        if re.fullmatch(r'\d+\.\d+',raw.strip()):
            values.append((after-before,(before+after)/2-float(raw.strip())))
    if not values:return None
    round_trip,offset=min(values)
    return dict(guest_epoch_to_host_monotonic_s=offset,uncertainty_ms=round(500*round_trip,1))

def inject(adb,coordinates,duration_ms,clock):
    numeric=[int(v)for v in coordinates]+[int(duration_ms)]
    if len(numeric)!=5 or min(numeric)<0:raise ValueError('expected nonnegative screen coordinates')
    command='date +%s.%N; input touchscreen swipe '+' '.join(str(v)for v in numeric)+'; code=$?; date +%s.%N; exit "$code"'
    before=time.monotonic();raw=adb('shell',command,timeout=9);after=time.monotonic()
    stamps=[float(s)for s in raw.splitlines() if re.fullmatch(r'\d+\.\d+',s)]
    data=dict(host_send_s=before,host_command_return_s=after,
        android_before_input_epoch_s=stamps[0] if len(stamps)==2 else None,
        android_after_input_epoch_s=stamps[1] if len(stamps)==2 else None,
        android_before_input_host_s=stamps[0]+clock['guest_epoch_to_host_monotonic_s'] if clock and len(stamps)==2 else None,
        android_after_input_host_s=stamps[1]+clock['guest_epoch_to_host_monotonic_s'] if clock and len(stamps)==2 else None,
        type='Android shell bounds around InputManager gesture; physical finger and MotionEvent timestamps unavailable')
    return before,after,data
