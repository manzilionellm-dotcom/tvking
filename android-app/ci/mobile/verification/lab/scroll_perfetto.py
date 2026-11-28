"""7 MOTION Android retest, called on an already opened synthetic catalogue shelf."""
import bisect
import concurrent.futures
import csv
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from xml.etree import ElementTree as ET

from labui import PACKAGE, adb, label, tree
from catalog_view import CHANNEL, category_header, dock_top, vertical_rows
from media_fixture import witness
from native_capture import AndroidCapture,MissingCapture
from scroll import latency

SHELVES = {'chains': CHANNEL,
           'categories': re.compile(r'\bLABGROUP\d{3}\b',re.I),
           'movie-posters': re.compile(r'\bLab Film \d{4}\b', re.I)}
CONFIG = '''buffers { size_kb: 8192 fill_policy: RING_BUFFER }
data_sources { config { name: "android.surfaceflinger.frametimeline" } }
data_sources { config { name: "linux.process_stats" process_stats_config { scan_all_processes_on_start: true } } }
data_sources { config { name: "linux.ftrace" ftrace_config { ftrace_events: "ftrace/print" } } }
duration_ms: 68000
'''
MEASURE = 60
NS = 1_000_000_000


def box(n):
    numbers = re.findall(r'-?\d+', n.get('bounds', ''))
    return tuple(map(int, numbers)) if len(numbers) == 4 else (0,0,0,0)


def view_tree():
    for attempt in range(3):
        try:return tree()
        except (ET.ParseError,OSError,subprocess.SubprocessError):
            if attempt==2:raise RuntimeError('Android UI tree did not stabilize')
            time.sleep(.18)

def viewport(shelf):
    root = view_tree()
    pattern = SHELVES[shelf]
    if shelf=='chains' and not category_header(root,PACKAGE,r'LABGROUP\d{3}'):
        raise RuntimeError('channel category header missing')
    rows=[]
    cut=dock_top(root,PACKAGE)
    for n in root.iter('node'):
        hits=list(dict.fromkeys(match.upper() for match in pattern.findall(label(n))))
        l,t,r,b=box(n)
        if cut is not None:b=min(b,cut-12)
        if n.get('package')==PACKAGE and len(hits)==1 and l<r and t+8<b:
            rows.append((hits[0].upper(),(l,t,r,b)))
    if not vertical_rows(rows):
        raise RuntimeError('expected at least two distinct vertical catalogue rows above navigation')
    def inside(b,outer):
        l,t,r,bottom=b
        return outer[0]<=(l+r)//2<outer[2] and outer[1]<=(t+bottom)//2<outer[3]
    candidates=[]
    for n in root.iter('node'):
        if n.get('package')!=PACKAGE or n.get('scrollable')!='true':continue
        bounds=box(n)
        members=[(v,b) for v,b in rows if inside(b,bounds)]
        if vertical_rows(members):
            area=(bounds[2]-bounds[0])*(bounds[3]-bounds[1])
            candidates.append((len(set(v for v,b in members)),-area,members))
    if candidates: rows=max(candidates,key=lambda c:c[:2])[2]
    ids={v for v,b in rows}
    # Use the exposed extent of the actual items. A scroll container can include the dock.
    bounds=(min(b[0] for v,b in rows),min(b[1] for v,b in rows),
            max(b[2] for v,b in rows),max(b[3] for v,b in rows))
    if bounds[2]-bounds[0]<40 or bounds[3]-bounds[1]<110:
        raise RuntimeError('visible catalogue rows do not define a usable swipe area')
    return bounds, tuple(sorted(ids))


def swipe(bounds, direction):
    l,t,r,b=bounds
    x=str((l+r)//2)
    a,c=(.81,.24) if direction>0 else (.24,.81)
    adb('shell','input','swipe',x,str(round(t+(b-t)*a)),x,str(round(t+(b-t)*c)),'450')


def rewind(shelf):
    expected={'categories':'LABGROUP000','chains':'LAB00000A','movie-posters':'LAB FILM 0000'}[shelf]
    previous=None
    for _ in range(20):
        try:
            bounds,ids=viewport(shelf)
        except RuntimeError:
            # On Home the first category may be partly visible below the horizontal rails.
            if shelf!='categories':raise
            root=view_tree()
            rects=[box(n) for n in root.iter('node') if n.get('package')==PACKAGE and box(n)[2]>box(n)[0]]
            if not rects:time.sleep(.2);continue
            height=max(x[3]for x in rects);bottom=dock_top(root,PACKAGE) or height
            left=min(x[0]for x in rects);right=max(x[2]for x in rects)
            swipe((left,round(bottom*.35),right,bottom-12),1)
            time.sleep(.2);continue
        if expected in ids or ids==previous:return bounds,ids
        previous=ids
        swipe(bounds,-1);time.sleep(.15)
    raise RuntimeError('same catalogue start not established')


def anchor():
    # /proc/uptime is Android BOOTTIME at 10 ms precision. Store the best of
    # three host round trips, including quantization, to bound network alignment.
    observations=[]
    for _ in range(3):
        a=time.monotonic_ns()
        value=int(round(float(adb('shell','cat','/proc/uptime').split()[0])*NS))+5_000_000
        b=time.monotonic_ns()
        observations.append(((a+b)//2,value,(b-a)//2+5_000_000))
    return min(observations,key=lambda row:row[2])


class ClockMap:
    def __init__(self, anchors):
        (h1,d1,e1),(h2,d2,e2)=anchors[0],anchors[-1]
        self.origin_host,self.origin_device=h1,d1
        self.slope=(d2-d1)/(h2-h1)
        self.error=max(e1,e2,*(int(abs(self.device(h)-d)+err) for h,d,err in anchors))
    def device(self,host):
        return int(self.origin_device+(host-self.origin_host)*self.slope)


def summary(values):
    if not values: return None
    v=sorted(values)
    return {'n':len(v),'median':statistics.median(v),'p95':v[math.ceil(.95*len(v))-1],'worst':v[-1]}


def sf_layer():
    layers=adb('shell','dumpsys','SurfaceFlinger','--list').splitlines()
    candidates=[]
    for line in layers:
        if PACKAGE not in line or 'SurfaceView' not in line or '(BLAST)' not in line:continue
        inner=line.removeprefix('RequestedLayerState{').removesuffix('}').split(' parentId=')[0]
        for name in dict.fromkeys([inner,re.sub(r'#\d+$','',inner),line]):
            lines=latency(name)
            if lines and lines[0].isdigit() and int(lines[0])>0 and len(lines)>1:
                hits=sum(1 for v in lines[1:] if re.match(r'\d+\s+[1-9]',v))
                candidates.append((hits,name))
    return max(candidates)[1] if candidates else None


def sf_sample(layer,stop,records,errors):
    while not stop.is_set():
        try:
            content=latency(layer)
            period=int(content[0])
            for line in content[1:]:
                fields=line.split()
                if len(fields)==3:
                    t=int(fields[1])
                    if 0<t<2**63-1 and period>0: records.setdefault(t,period)
        except (IndexError,ValueError,subprocess.SubprocessError):
            errors.append(time.monotonic_ns())
        stop.wait(.42)


def trace_query(binary,path,sql):
    # Current and classic official Trace Processor CLIs both emit quoted CSV.
    for args in ([binary,'query','--format','csv',str(path),sql],[binary,'-Q',sql,str(path)]):
        result=subprocess.run(args,capture_output=True,text=True,timeout=70)
        if result.returncode==0:
            lines=[line for line in result.stdout.splitlines() if line.strip()]
            return list(csv.DictReader(lines))
    raise RuntimeError('Trace Processor SQL failed')


def frame_counts(rows):
    total=len(rows)
    counts={}
    for row in rows:
        cause=row.get('jank_type') or ''
        counts[cause]=counts.get(cause,0)+1
    unknown=sum(v for k,v in counts.items() if k.lower() in ('','[null]','unknown','unspecified','null'))
    clean=sum(v for k,v in counts.items() if k.lower()=='none')
    unique={r.get('surface_frame_token') for r in rows if str(r.get('surface_frame_token','')).isdigit() and int(r['surface_frame_token'])>0}
    janky={r.get('surface_frame_token') for r in rows if r.get('surface_frame_token') in unique and
           r['jank_type'].lower() not in ('','none','[null]','unknown','unspecified','null')}
    return {'slices':total,'distinct_surface_frame_tokens':len(unique) if unique else None,
            'janky_surface_frame_tokens':len(janky) if unique else None,'classified_janky':total-clean-unknown if total>unknown else None,
            'classification_missing':unknown,'by_android_jank_type':counts,
            'dropped':sum('drop' in r['present_type'].lower() for r in rows) if total else None}


def phase(value):
    # The shell writes only a synthetic test counter. Perfetto reads its exact
    # device timestamp from the ftrace clock rather than relying on host adb time.
    cmd=('for p in /sys/kernel/tracing/trace_marker /sys/kernel/debug/tracing/trace_marker; do '
         f'if test -w "$p"; then echo "C|$$|seven_scroll_phase|{value}" > "$p" && exit 0; fi; '
         'done; exit 1')
    try: return subprocess.run(['adb','shell',cmd],capture_output=True,timeout=5).returncode==0
    except subprocess.TimeoutExpired: return False


def marker():
    return witness(AndroidCapture(lambda *a,**kw:None).sample())


def visible_playback():
    first=marker()
    if not first: return None
    time.sleep(.15)
    second=marker()
    return {'channel':first[0],'counter_1':first[1],
            'counter_2':second[1] if second and second[0]==first[0] else None,
            'advancing':bool(second and second[0]==first[0] and second[1]!=first[1])}


def network(events, clock):
    downloads={'channel_logo':[],'movie_poster':[],'logo_unclassified':[],'guide':[]}
    media=[]
    for e in events:
        if e.get('independent'): continue
        src=e['source']
        if src in ('guide','logo'):
            index=e.get('lab_logo_index')
            kind='guide' if src=='guide' else ('logo_unclassified' if index is None else
                    'channel_logo' if index<5000 else 'movie_poster')
            downloads[kind].append(clock.device(int(e['end']*NS)))
        if (src in ('A','B') and e['kind']=='playlist') or src in ('movie-A','movie-B'):
            media.append({'letter':src[-1], 'entry':e.get('lab_entry'), 'status':e['status']})
    return {k:sorted(v) for k,v in downloads.items()},media


def resource_near(t,arrivals,err):
    # A server write is a lower bound for arrival and decode on the handset.
    return bisect.bisect_left(arrivals,t-150_000_000-err) < bisect.bisect_right(arrivals,t+err)


def analyse(trace,binary,a,b,records,errors,windows,assets,clock):
    unavailable=None
    bounds=[]; loss=[]; frames=[]; phase_found=False
    if binary:
        try:
            phases=trace_query(binary,trace,"SELECT c.ts,c.value FROM counter c JOIN counter_track t ON c.track_id=t.id WHERE t.name='seven_scroll_phase' ORDER BY c.ts")
            times={int(float(p['value'])):int(p['ts']) for p in phases}
            if times.get(2,0)>times.get(1,0)>0:
                a,b=times[1],times[2];phase_found=True
        except RuntimeError:
            pass
    try: target_pids=[int(n) for n in adb('shell','pidof',PACKAGE).split() if n.isdigit()]
    except subprocess.SubprocessError: target_pids=[]
    pid_list=','.join(map(str,target_pids)) or '0'
    layer_pattern=PACKAGE+'/'
    diagnostics={}
    if binary:
        for key,sql in {
            'any_frames':'SELECT count(*) AS count FROM actual_frame_timeline_slice',
            'sources':'SELECT p.pid,p.name,substr(a.layer_name,1,150) AS layer,count(*) AS cnt FROM actual_frame_timeline_slice a LEFT JOIN process p USING(upid) GROUP BY p.pid,p.name,a.layer_name ORDER BY cnt DESC LIMIT 40'
        }.items():
            try: diagnostics[key]=trace_query(binary,trace,sql)
            except (RuntimeError,KeyError,subprocess.SubprocessError): pass
    frame_sql=f"""SELECT a.id,a.ts,a.dur,a.surface_frame_token,a.display_frame_token,
        coalesce(a.layer_name,'') AS layer_name,coalesce(a.jank_type,'') AS jank_type,
        coalesce(a.present_type,'') AS present_type FROM actual_frame_timeline_slice a
        LEFT JOIN process p USING(upid) WHERE (p.name='{PACKAGE}' OR p.pid IN ({pid_list}) OR instr(a.layer_name,'{layer_pattern}')>0) AND a.ts BETWEEN {a} AND {b}
        ORDER BY a.ts,a.id"""
    if binary:
        try:
            frames=trace_query(binary,trace,frame_sql)
            bounds=trace_query(binary,trace,'SELECT start_ts,end_ts FROM trace_bounds')
            loss=trace_query(binary,trace,"SELECT name,value FROM stats WHERE value>0 AND severity IN ('error','data_loss')")
        except (RuntimeError,subprocess.SubprocessError,OSError) as e:
            unavailable=type(e).__name__
    else:
        unavailable='official Trace Processor missing on host'
    groups={k:[] for k in ('surface_view','app_non_surface','unidentified_layer')}
    for row in frames:
        name=row['layer_name']
        kind='surface_view' if 'SurfaceView' in name else ('app_non_surface' if name and name!='[NULL]' else 'unidentified_layer')
        groups[kind].append(row)
    sf=sorted((t,p) for t,p in records.items() if a<=t<=b)
    touches=[(clock.device(x),clock.device(y)) for x,y in windows]
    gaps=[(start,end,(end-start)/1e6,period) for (start,_),(end,period) in zip(sf,sf[1:])]
    active=[g for g in gaps if any(g[0]<right and g[1]>left for left,right in touches)]
    during=[g for g in gaps if any(left<=g[0] and g[1]<=right for left,right in touches)]
    surface={'presented_buffers':len(sf),'collector_errors':len(errors),
             'interval_ms':summary([g[2] for g in gaps]),'touch_intersecting_interval_ms':summary([g[2] for g in active]),
             'fully_during_touch_interval_ms':summary([g[2] for g in during]),
             'gaps_over_1_5_refresh':sum(g[2]*1e6>1.5*g[3] for g in gaps) if gaps else None,
             'refresh_hz':summary([round(NS/p,3) for _,p in sf])}
    related={}
    for kind,arrivals in assets.items():
        match=[g for g in gaps if resource_near(g[1],arrivals,clock.error)]
        related[kind]={'server_writes':len(arrivals),
                       'surface_interval_after_write_ms':summary([g[2] for g in match]),
                       'android_completion_near_write':{k:frame_counts([r for r in rr if int(r['dur'])>=0 and
                         resource_near(int(r['ts'])+int(r['dur']),arrivals,clock.error)]) for k,rr in groups.items()}}
    presented=sorted(set(int(r['ts'])+int(r['dur']) for r in frames if int(r['dur'])>=0 and
                         'drop' not in r['present_type'].lower() and 'surfaceview' in r['layer_name'].lower()))
    delta=[(t1,t2,(t2-t1)/1e6) for t1,t2 in zip(presented,presented[1:])]
    return {'present_timeline_intervals_ms':summary([g[2] for g in delta]),
            'present_intervals_during_input_ms':summary([g[2] for g in delta if any(x<=g[0] and g[1]<=y for x,y in touches)]),
            'observed_frame_sources':diagnostics,'expected_pids':target_pids,
            'android_frame_timeline':{k:frame_counts(v) for k,v in groups.items()},
            'surfaceflinger':surface,'time_association':related,'trace_loss_or_error_stats':loss,'frametimeline_query_error':unavailable,
            'boundary_clock':'Android trace marker' if phase_found else 'host/guest clock mapping',
            'interval_start_device_ns':a,'interval_end_device_ns':b,
            'trace_covers_interval':bool(bounds and int(bounds[0]['start_ts'])<=a and int(bounds[0]['end_ts'])>=b)}


def shelf_checkpoint(shelf):
    try:
        _,ids=viewport(shelf)
        app_shelf=True
    except (RuntimeError, ET.ParseError, OSError, subprocess.SubprocessError):
        app_shelf=False
        ids=()
    try:
        marker=visible_playback()
        visible=True
    except (MissingCapture,RuntimeError,OSError,subprocess.SubprocessError):
        marker=None
        visible=False
    return ids,app_shelf,marker,visible


def hwui_counters():
    try:
        stats=adb('shell','dumpsys','gfxinfo',PACKAGE,timeout=12)
    except subprocess.SubprocessError:
        return {}
    counts={}
    for key, caption in [('total','Total frames rendered'),('janky','Janky frames')]:
        match=re.search(r'^\s*'+caption+r':\s*(\d+)',stats,re.M)
        if match: counts[key]=int(match[1])
    return counts


def open_trace(remote, message_file):
    # Feed the configuration to perfetto through stdin. The SELinux domain of
    # the tracing client on Android need not be able to re-open /data/local/tmp.
    tracer=subprocess.Popen(['adb','shell','perfetto','--txt','-c','-','-o',remote],
                            stdin=subprocess.PIPE,stdout=message_file,stderr=subprocess.STDOUT)
    try:
        tracer.stdin.write(CONFIG.encode())
        tracer.stdin.close()
    except BrokenPipeError: pass
    return tracer


def measure(shelf,emit,fixture,out):
    if shelf not in SHELVES: raise ValueError('unknown catalogue shelf')
    out=Path(out)/'frametimeline'; out.mkdir(parents=True,exist_ok=True)
    binary=os.environ.get('TRACE_PROCESSOR_BIN') or shutil.which('trace_processor_shell') or shutil.which('trace_processor')
    first_signature=None
    for trial in range(1,int(os.getenv('SEVEN_SCROLL_ROUNDS','5'))+1):
        try:
            visible_bounds,sig=rewind(shelf)
        except (RuntimeError, ET.ParseError, OSError, subprocess.SubprocessError) as exc:
            emit('scroll-start-unobserved',shelf=shelf,trial=trial,reason=type(exc).__name__)
            try:
                from normal_input import recover_system_ui
                recover_system_ui()
            except (RuntimeError,ET.ParseError,OSError,subprocess.SubprocessError):pass
            continue
        # Fixed physical pixels in the verified content area of this 1080 x 1920 AVD.
        # Identical in all editions, including when extra partially visible rows differ.
        viewport_bounds=(320,1430,760,1632) if shelf=='categories' else (320,840,760,1420)
        x=(viewport_bounds[0]+viewport_bounds[2])//2
        y1=round(viewport_bounds[1]+.24*(viewport_bounds[3]-viewport_bounds[1]))
        y2=round(viewport_bounds[1]+.81*(viewport_bounds[3]-viewport_bounds[1]))
        if not (visible_bounds[0]<=x<=visible_bounds[2] and visible_bounds[1]<=y1<y2<=visible_bounds[3]):
            raise RuntimeError('Fixed swipe endpoints outside the exposed catalogue')
        if first_signature is None: first_signature=sig
        if sig[:1]!=first_signature[:1]: raise RuntimeError('catalogue start differs between trials')
        layers=[l for l in adb('shell','dumpsys','SurfaceFlinger','--list').splitlines()
                if PACKAGE in l or 'surfaceview' in l.lower()]
        (out/('layers-'+str(trial)+'.txt')).write_text('\n'.join(layers))
        try: layer=sf_layer()
        except (OSError,subprocess.SubprocessError): layer=None
        start_stats=subprocess.run(['adb','shell','dumpsys','SurfaceFlinger','--timestats','-clear','-enable'],capture_output=True,timeout=15)
        window_before=hwui_counters()
        anchors=[anchor()]
        prefix=f'{shelf}-{trial}'
        local=out/(prefix+'.pftrace')
        remote='/data/misc/perfetto-traces/seven-'+prefix+'.pftrace'
        adb('shell','rm','-f',remote)
        trace_status=out/(prefix+'-recorder.txt')
        with trace_status.open('wb') as diagnostic:
            tracer=open_trace(remote,diagnostic)
        wait=lambda t:time.sleep(max(0,t-time.monotonic()))
        records,errors,windows,slips={},[],[],[]
        stop=threading.Event()
        worker=threading.Thread(target=sf_sample,args=(layer,stop,records,errors),daemon=True) if layer else None
        points=[sig]; seen=[]; lost_optical=0; identity_events=[]; trial_error=None
        checks=[]
        checkpoint_worker=concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            time.sleep(1.4)
            trace_started=tracer.poll() is None
            if worker: worker.start()
            phase(1); start=time.monotonic()
            for block in range(5):
                direction=1 if block%2==0 else -1
                for i in range(10):
                    scheduled=start+12*block+.83*i
                    wait(scheduled)
                    before=time.monotonic_ns()
                    try:
                        swipe(viewport_bounds,direction*(1 if (i//2)%2==0 else -1))
                    except (OSError,subprocess.SubprocessError) as exc:
                        trial_error='android_input_'+type(exc).__name__
                        continue
                    windows.append((before,time.monotonic_ns()));slips.append(round(before/1e6-scheduled*1000,1))
                wait(start+12*block+8.6)
                # Do not delay the next scheduled gesture if display readback is slow.
                if not checks or checks[-1].done():
                    checks.append(checkpoint_worker.submit(shelf_checkpoint,shelf))
                else:
                    lost_optical+=1
            wait(start+MEASURE)
            end=time.monotonic(); phase(2); anchors.append(anchor())
            end_events=[e for e in fixture.events if e['t']<=end and e['end']>=start]
        finally:
            stop.set()
            if worker and worker.ident: worker.join(timeout=8)
            try: tracer.wait(timeout=14)
            except subprocess.TimeoutExpired:
                tracer.terminate();tracer.wait(timeout=5)
        window_after=hwui_counters()
        with (out/(prefix+'-surface-timestats.txt')).open('wb') as sf_details:
            subprocess.run(['adb','shell','dumpsys','SurfaceFlinger','--timestats','-dump','-maxlayers','80'],
                           stdout=sf_details,stderr=subprocess.STDOUT,timeout=20)
        checkpoint_worker.shutdown(wait=True)
        accepted_checkpoint_count=0
        for future in checks:
            ids,app_shelf,playback,visible=future.result()
            if app_shelf: accepted_checkpoint_count+=1
            if ids:points.append(ids)
            if playback:seen.append(playback)
            if not visible:lost_optical+=1
        window_deltas={k:window_after[k]-n for k,n in window_before.items()
                       if k in window_after and window_after[k]>=n}
        has_trace=False
        if trace_started and not tracer.returncode:
            try:
                adb('pull',remote,str(local),timeout=60)
                has_trace=local.is_file() and local.stat().st_size>32
            except subprocess.SubprocessError: pass
        subprocess.run(['adb','shell','rm','-f',remote],capture_output=True)
        clock=ClockMap(anchors)
        a,b=clock.device(int(start*NS)),clock.device(int(end*NS))
        assets,requests=network(end_events,clock)
        data=analyse(local,binary if has_trace else None,a,b,records,errors,windows,assets,clock)
        data['trace_recorded']=has_trace
        data['trace_exit_code']=tracer.returncode
        data['application_hwui_frame_counts']=window_deltas
        data['hwui_scope']='HWUI application window, distinct from Flutter surface'
        data['measured_frame_timeline']=bool(has_trace and any(g['slices'] for g in data['android_frame_timeline'].values()))
        changes=sum(bool(x and y) and x!=y for x,y in zip(points,points[1:]))
        rec={'shelf':shelf,'trial':trial,'surfaceflinger_sampled_layer':layer,'gesture_bounds':viewport_bounds,'visible_bounds_at_start':visible_bounds,'gesture_count':len(windows),
             'seconds':round(end-start,3),'schedule_lag_ms':summary(slips),
             'clock_mapping_uncertainty_ms':round(clock.error/1e6,3),'clock_rate_guest_to_host':clock.slope,
             'distinct_viewports':len(set(points)),'viewport_changes':changes,'fixture_rows_at_checkpoints':points,
             'optical_player':seen,'missing_optical_checks':lost_optical,'media_requests':requests,'visible_fixture_selection_after_exit':identity_events,
             'trial_error':trial_error,'accepted_shelf_checkpoints':accepted_checkpoint_count,
             'optical_channel_checks_complete':not lost_optical and len(checks)==5,**data}
        rec['valid_60s_swipe_trial']=bool(not trial_error and len(windows)==50 and changes>0 and
            59.9<=end-start<=61 and max(slips)<500 and not any(p['advancing'] for p in seen))
        (out/(prefix+'.json')).write_text(json.dumps(rec,indent=2)+'\n')
        emit('scroll-frametimeline',**rec)
        if seen or (trial_error and not trial_error.startswith('android_input_')):
            raise RuntimeError('catalogue playback or navigation changed during the gesture sequence')
