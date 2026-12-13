"""Identifier la fenêtre de retour après le verdict. Ne pas exporter les dumps."""
import os
import time


def run(c):
    s, data = c.s, c.data
    case = os.environ['EMOTION_TV_CASE']
    assert c.tv and case in ('cancel', 'sleep')
    c.trial(1, case)
    row = data['trials'][0]
    row['postmortem'] = []
    for j in range(2):
        if j:
            time.sleep(5)
        state = s.adb('shell','dumpsys','window','windows',check=False)
        current = [l for l in state.splitlines() if 'mCurrentFocus=' in l]
        power = s.adb('shell','dumpsys','power',check=False)
        activities = s.adb('shell','dumpsys','activity','activities',check=False)
        active = [l for l in activities.splitlines() if 'ResumedActivity' in l]
        raw = c.screen()
        _, marker = c.measure(raw, c.area)
        (c.proof/('post-%d.png'%j)).write_bytes(raw)
        obs = dict(ms=c.ms(), window=bool(current), foreground=any(s.package in l for l in current),
                   resumed=any(s.package in l for l in active), alive=bool(s.adb(
                       'shell','pidof',s.package,check=False).strip()),
                   awake='mWakefulness=Awake' in power, preview=marker)
        row['postmortem'].append(obs)
        c.save()
        if obs['foreground'] and obs['preview']['marker']==0:
            break
    c.save('done')
    return row['passed']
