"""Non-recorded release APK comparison. Invoke with serial, evidence dir, profile.

A trial without a conforming observation remains in the denominator. The time
of the second confirmed image is an upper bound including ADB + screen grabs.
"""
import json
import math
import re
import statistics
import sys
import time
import traceback

import fullscreen_review as c
from smoke import ADD, DEMO_URL, IMPORT_READY, TIMING

s, proof = c.s, c.proof
clock = time.monotonic
LIMIT = 15000
data = dict(profile=c.profile, code=c.data['code'], device='AVD', limitMs=LIMIT,
            cold=[], zap=[], rounds=[], memory=[], errors=[])


def elapsed(start):
    return round(1000 * (clock() - start))


def stats(rows, key):
    # Quantiles on successes plus nearest-rank quantiles on ALL attempts:
    # failed/censored values rank above all finite times and yield null.
    total = len(rows)
    values = sorted(r[key] for r in rows if r.get(key) is not None)
    def rank(p):
        i = math.ceil(total * p) - 1
        return values[i] if 0 <= i < len(values) else None
    median = (values[(total-1)//2] + values[total//2])/2 if total and total//2 < len(values) else None
    return dict(n=total, failed=total-len(values), allMedian=median,
                allP95Rank=rank(.95), successfulMedian=statistics.median(values) if values else None,
                successfulP95=values[math.ceil(.95*len(values))-1] if values else None)


def save(stage):
    data['stage'] = stage
    data['summary'] = {
        tag: stats(data[section], field) for tag, section, field in (
            ('usable','cold','usableMs'), ('coldMotion','cold','motionMs'),
            ('zap','zap','motionMs'), ('enter','rounds','enterMs'),
            ('return','rounds','returnMs'), ('roundTrip','rounds','roundTripMs'))}
    tmp = proof / 'compare.tmp'
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(proof / 'compare.json')


def issue(stage, exc):
    data['errors'].append(dict(stage=stage, error=type(exc).__name__,
                               lines=[x.lineno for x in traceback.extract_tb(exc.__traceback__)]))
    save(stage)


def memory(stage):
    try:
        info = s.adb('shell', 'dumpsys', 'meminfo', s.package, check=False)
        row = dict(stage=stage)
        for label in ('TOTAL PSS', 'TOTAL RSS', 'Java Heap', 'Native Heap', 'Graphics'):
            m = re.search(re.escape(label) + r':\s+(\d+)', info)
            if m:
                row[label+'KiB'] = int(m[1])
        data['memory'].append(row)
    except Exception as exc:
        issue('meminfo', exc)


def marks(row):
    # Same device clock for command, Flutter and optional Android intro layer.
    raw = s.adb('logcat', '-d', '-v', 'epoch', 'ECbench:I', 'EmotionCinema:I',
                'flutter:I', 'ExoPlayerImpl:I', '*:S', check=False)
    t0 = None
    times = {}
    row['introStartCount'] = 0
    for line in raw.splitlines():
        stamp = re.match(r'^\s*(\d+\.\d+)', line)
        if not stamp:
            continue
        t = float(stamp[1])
        if re.search(r'ECbench\s*:\s*launch\s*$', line):
            t0 = t
            continue
        if t0 is None:
            continue
        ms = round(1000*(t-t0))
        m = TIMING.match(line)
        if m and m[2] in ('first_frame','local_page_ready','local_list_loaded',
                           'overlay_closed','channels_usable'):
            times.setdefault(m[2], ms)
        intro = re.search(r'EmotionCinema\s*:\s*(started|closed|reduced)\s*$', line)
        if intro:
            if intro[1] == 'started':
                row['introStartCount'] += 1
            times['native_'+intro[1]] = ms
    if 'native_started' in times and 'native_closed' in times:
        row['introStartToCloseMs'] = times['native_closed'] - times['native_started']
    row['deviceMs'] = times
    usable = times.get('channels_usable')
    native = times.get('native_closed', times.get('native_reduced'))
    if usable is not None and (data['code'] == 12008 or native is not None):
        at = max(usable, native or 0)
        if 0 <= at <= LIMIT:
            row.update(usableMs=at, usableSource='deviceMarkers')
    row['exoInits'] = len(re.findall(r'ExoPlayerImpl\s*:\s*Init\s', raw))
    row['exoReleases'] = len(re.findall(r'ExoPlayerImpl\s*:\s*Release\s', raw))


def observe(row, t, target, tag, before=None, full=False):
    prev = None
    key = 'sports.ts' if target else 'direct.ts'
    row.update(samples=[], target=target, motionMs=None)
    prev_raw = None
    raw = None
    while elapsed(t) < LIMIT:
        raw = c.screen()
        at = elapsed(t)
        im, state = c.measure(raw, None if full else c.area)
        ok = state['marker'] == target and state['clear']
        if before is not None:
            state['newGet'] = s.media_count(key) > before
            ok = ok and state['newGet']
        changed = c.motion(prev, im) if ok else None
        row['samples'].append(dict(atMs=at, changed=changed, **state))
        if state['marker'] is not None and state['marker'] != target:
            row['lastWrongMarkerMs'] = at
        if ok and at <= LIMIT:
            row.setdefault('firstClearMs', at)
            if changed is not None and changed > .005:
                row['motionMs'] = at
                if row['i'] <= 2 and prev_raw:
                    (proof/(tag+'-a.png')).write_bytes(prev_raw)
                    (proof/(tag+'-b.png')).write_bytes(raw)
                break
        prev = im if ok else None
        prev_raw = raw
        time.sleep(.15)
    if row['motionMs'] is None and raw and row['i'] <= 3:
        (proof/(tag+'-unconfirmed.png')).write_bytes(raw)


def checked_row(label, bounds):
    root, _ = s.tree(compressed=False)
    nodes = s.matching(root, (label,))
    return bool(nodes and nodes[0].get('selected') == 'true' and
                (not c.tv or nodes[0].get('focused') == 'true') and
                s.bounds(nodes[0]) == bounds and s.landscape(root))


def cold():
    for i in range(1,21):
        row = dict(i=i, usableMs=None, motionMs=None)
        try:
            s.adb('shell', 'am', 'force-stop', s.package)
            s.adb('logcat', '-c', check=False)
            before = s.media_count('direct.ts')
            data['cold'].append(row)
            t = clock()
            s.adb('shell', 'log -t ECbench launch; am start -n '+s.component)
            observe(row, t, 0, 'cold-%02d'%i, before=before)
            s.require_alive()
            marks(row)
            if row['usableMs'] is None:
                # UIAutomator is slower. Keep this explicit fallback separate.
                visible = checked_row(c.line, c.rowbox)
                row['uiObservedMs'] = elapsed(t) if visible else None
                if visible and row['uiObservedMs'] <= LIMIT and row['motionMs'] is not None:
                    row.update(usableMs=row['uiObservedMs'], usableSource='hostUIUpperBound')
        except Exception as exc:
            row['motionMs'] = None
            issue('cold-%02d'%i, exc)
        save('cold')


def align(target, relaunch=False):
    if relaunch:
        s.launch()
        s.ready()
    label = c.other if target else c.line
    s.select((label,), activate=False)
    s.wait_labels(('En direct',), timeout=30)
    c.pid = s.require_alive()


def zap():
    align(0, relaunch=True)
    s.adb('logcat','-c')
    for i in range(1,21):
        target = i % 2
        row = dict(i=i, target=target, motionMs=None)
        data['zap'].append(row)
        try:
            before = c.counts()[target]
            t = clock()
            c.act(row,'sports' if target else 'direct')
            observe(row,t,target,'zap-%02d'%i,before=before)
            row['sameProcess'] = s.require_alive() == c.pid
            if not row['sameProcess']:
                row['motionMs'] = None
        except Exception as exc:
            row['motionMs'] = None
            issue('zap-%02d'%i, exc)
        save('zap')
        if not row.get('motionMs'):
            # Recovery is never counted as a success or as another trial.
            try:
                align(target)
            except Exception:
                align(target, relaunch=True)
        if i % 5 == 0:
            memory('zap-%02d'%i)
    c.logs()


def decoder_stats():
    # Allowlisted Media3 measurements only. Distinguish source, renderer,
    # surface bounds and output buffers. No arbitrary app messages exported.
    raw = s.adb('logcat','-d','-v','epoch','EmotionStats:I','*:S',check=False)
    obs = []
    for line in raw.splitlines():
        m = re.match(r'^\s*(\d+\.\d+).*?EmotionStats\s*:\s*'
                     r'(size \d+ \d+ (?:gl_output|renderer_callback)|'
                     r'cadence \d+ \d+ \d+|view \d+ \d+|'
                     r'source \d+ \d+ (?:null|video/[a-zA-Z0-9._+-]+) '
                     r'(?:null|pq|hlg|dolbyVision|sdr) [-.0-9]+)\s*$',line)
        if m:
            obs.append([float(m[1]),m[2]])
    return obs


def fullscreen():
    align(0)
    s.adb('logcat','-c',check=False)
    for i in range(1,5):
        row = dict(i=i, enter=dict(i=i), back=dict(i=i))
        data['rounds'].append(row)
        try:
            t = clock()
            c.act(row,'ok')
            observe(row['enter'],t,0,'enter-%02d'%i,full=True)
            row['enterMs'] = row['enter']['motionMs']
            ret = clock()
            c.act(row,'back')
            observe(row['back'],ret,0,'back-%02d'%i)
            end = elapsed(t)
            row['focusAndSelection'] = c.same_row(row)
            if row['focusAndSelection']:
                row['returnMs'] = row['back']['motionMs']
            if row.get('enterMs') and row.get('returnMs'):
                row['roundTripMs'] = end
        except Exception as exc:
            issue('round-%02d'%i, exc)
        save('rounds')
        if not row.get('roundTripMs') and i < 4:
            align(0, relaunch=True)
    c.logs()
    data['fullscreenMedia3'] = decoder_stats()


def large_import():
    # Entire catalogue is local and synthetic. No timing based on percentage.
    s.adb('shell','am','force-stop',s.package)
    s.adb('shell','pm','clear',s.package)
    s.launch()
    s.ready()
    s.select(ADD)
    fields = s.source_fields(s.wait_labels(('M3U URL','URL M3U')))
    s.activate_source_field(fields[0],'test')
    s.adb('shell','input','text',DEMO_URL)
    s.key('KEYCODE_BACK')
    result = data['import3000'] = dict(firstUsableMs=None,totalMs=None,
                                        fullCountMs=None, snapshots=[])
    t = s.select(('Load my channels','Charger mes chaînes'),timed=True)
    while elapsed(t) < 100000:
        root, _ = s.tree(compressed=False)
        at = elapsed(t)
        s.require_alive()
        count = max((x[2] for x in s.group_nodes(root)),default=0)
        done = bool(s.matching(root, IMPORT_READY))
        usable = any(re.search(r'Chaîne \d+ · Emotion QA Démo', s.node_text(n),re.I)
                     and s.bounds(n) and n.get('enabled') != 'false' and
                     (n.get('focused')=='true' if c.tv else n.get('clickable')=='true')
                     for n in root.iter('node'))
        result['snapshots'].append(dict(atMs=at, count=count, done=done, row=usable))
        if count and usable and result['firstUsableMs'] is None:
            result['firstUsableMs'] = at
        if done and result['totalMs'] is None:
            result['totalMs'] = at
        if count >= 3000 and result['fullCountMs'] is None:
            result['fullCountMs'] = at
        save('import')
        if done and count >= 3000:
            if not usable:
                # TV focus sometimes remains on the completion banner.
                label = s.channel_label('Emotion QA Démo 0001')
                s.select((label,),activate=False)
                nodes = s.matching(s.wait_labels((label,)),(label,))
                if nodes and nodes[0].get('selected') == 'true' and (
                        not c.tv or nodes[0].get('focused') == 'true'):
                    result['firstUsableMs'] = result['firstUsableMs'] or elapsed(t)
                    result['navigationNeeded'] = True
            break
    result['serverCompleted'] = 'THROTTLED_SOURCE_COMPLETED' in (
        c.out/'media-http.txt').read_text(errors='replace')
    if result['fullCountMs']:
        _, launch = s.timed_launch(minimum=3000)
        result['reopen'] = {k:v for k,v in launch.items()
                            if k.endswith('Ms') or k=='firstObservedChannels'}


def main():
    save('starting')
    c.prepare()
    root = s.ready()
    data.update(bounds=c.area, landscape=s.landscape(root))
    try:
        data['panels'] = s.panel_shares(root)
    except Exception as exc:
        issue('layout', exc)
    memory('before')
    for stage, fn in [('cold',cold),('zap',zap),('rounds',fullscreen),('import',large_import)]:
        save(stage)
        try:
            fn()
        except Exception as exc:
            issue(stage,exc)
        memory(stage)
    if data['code'] != 12008:
        data['introConfirmed'] = sum(r.get('introStartCount') == 1 and
            0 < r.get('introStartToCloseMs', 0) <= 2000 for r in data['cold'])
    save('done')
    imp = data.get('import3000', {})
    return (not data['errors'] and data['landscape'] and data.get('introConfirmed',20) == 20 and
            len(data['cold']) == len(data['zap']) == 20 and len(data['rounds']) == 4 and
            all(v['failed'] == 0 for v in data['summary'].values()) and
            all(imp.get(k) for k in ('serverCompleted','firstUsableMs','totalMs','fullCountMs')))


if __name__ == '__main__':
    try:
        sys.exit(0 if main() else 1)
    except Exception as exc:
        issue('setup',exc)
        sys.exit(2)
