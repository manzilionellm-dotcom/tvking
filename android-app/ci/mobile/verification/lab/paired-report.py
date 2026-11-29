"""Summarise only recorded successes and distinguish attempted failures from missing trials."""
import collections
import json
import math
import statistics
import sys
from pathlib import Path
import os


def distribution(values):
    if not values: return None
    ordered=sorted(values)
    return dict(median=statistics.median(ordered), p95=ordered[math.ceil(.95*len(ordered))-1], worst=ordered[-1])


def summarise_zap(rows):
    summary={}
    for mode,goal,gestures in [('spaced',100,1),('burst',10,5)]:
        trials=[r for r in rows if r.get('task')=='zap' and r.get('mode')==mode]
        valid=[r for r in trials if len(r.get('requests',[]))==gestures and all(e.get('accepted') for e in r['requests'])]
        passed=[r for r in valid if r.get('ok') and r.get('first_motion_verified') and isinstance(r.get('advancing_ms'),(int,float))]
        numeric=lambda field,items:[r[field] for r in items if isinstance(r.get(field),(int,float))]
        failed=[r for r in valid if r not in passed]
        stats=distribution(numeric('advancing_ms',passed))
        summary[mode]=dict(requested=goal,recorded=len(trials),accepted_commands=len(valid),missing=max(0,goal-len(trials)),
            successful=len(passed),failure_count=len(valid)-len(passed),invalid_input=len(trials)-len(valid),
            advancing_ms_successes=stats,failed_observation_ms=distribution(numeric('observed_until_ms',failed)),
            first_network_response_ms=distribution(numeric('first_source_response_headers_ms',valid)),
            first_target_tone_ms=distribution(numeric('first_sound_ms',valid)),
            first_image_ms=distribution(numeric('first_correct_ms',valid)),
            dark_centre_trials=sum((r.get('near_black_centre_samples') or 0)>0 for r in valid),
            whole_black_trials=sum((r.get('near_black_whole_screen_samples') or 0)>0 for r in valid),
            last_wrong_optical_channel=sum(r.get('last_channel') in ('A','B') and r['last_channel']!=r.get('target') for r in failed),
            missing_final_optical_channel=sum(r.get('last_composed_sample') is None for r in failed),
            timeouts_without_two_images=sum(not r.get('first_motion_verified') for r in failed),
            capture_missing_trials=sum((r.get('capture_missing') or 0)>0 for r in valid),
            overlap_sessions=sum(bool(r.get('overlapping_consuming_sessions')) for r in valid),
            longest_old_picture_ms=max(numeric('longest_consecutive_pre_input_identical_counter_ms',valid),default=None),
            correct_last_request=sum(r.get('settling',{}).get('ok',False) for r in passed) if mode=='burst' else None,
            pass_target=(len(passed)==goal and len({r['number'] for r in passed})==goal and
                         (mode=='burst' or stats['p95']<3000)))
    return summary


def main():
    suite,root=sys.argv[1],Path(sys.argv[2]); report={}; healthy=True
    inputs=json.loads((root/'pair-identities.json').read_text())
    home=any(k in suite for k in ('-home-','-upgrade-'))
    fixture_reference=None
    boot=(root/'boot-id.txt').read_text().strip()
    for edition in ('before','after'):
        dest=root/edition; identity=inputs[edition]
        if not boot or (dest/'boot-id.txt').read_text().strip()!=boot:
            raise ValueError('AVD boot changed between editions')
        name='startup-trials.jsonl' if home else 'media-trials.jsonl'
        rows=[json.loads(line) for line in (dest/name).read_text().splitlines()]
        if home:
            if not rows or any(r.get('sha256')!=identity['sha256'] for r in rows):raise ValueError('home APK hash mismatch')
            groups={}
            for mode in ('cold','warm'):
                trials=[r for r in rows if r['mode']==mode]; passed=[r for r in trials if r['status']=='pass']
                groups[mode]=dict(requested=30,recorded=len(trials),success=len(passed),failure=len(trials)-len(passed),
                                  reasons=dict(collections.Counter(r.get('reason') for r in trials if r['status']!='pass')),
                                  home_response_ms=distribution([r['home_response_ms'] for r in passed]))
            ok=all(s['success']==s['recorded']==30 for s in groups.values())
        else:
            apk=[r for r in rows if r.get('task')=='apk']
            if len(apk)!=1 or apk[0]['sha256']!=identity['sha256']:raise ValueError('media APK hash mismatch')
            reference=next((r['programmes'] for r in rows if r.get('task')=='fixture-reference'),None)
            if not reference or not all(reference.get(k,{}).get('sha256') for k in 'AB'):
                raise ValueError('two controlled programmes must have a verified source')
            expected=(1920,1080) if os.environ.get('SEVEN_SOURCE_RESOLUTION')=='1080p' else (640,360)
            for channel in 'AB':
                video=next((s for s in reference[channel]['streams'] if s['codec_type']=='video'),{})
                if (video.get('width'),video.get('height'))!=expected:
                    raise ValueError('controlled programme dimensions differ from request')
            if fixture_reference is not None and fixture_reference!=reference:
                raise ValueError('source content or tracks differ between editions')
            fixture_reference=reference
            if '-zap-' in suite:
                groups=summarise_zap(rows);ok=all(s['pass_target'] for s in groups.values())
            else:
                summaries=[r for r in rows if r.get('task')=='soak-summary']
                cuts=[r for r in rows if r.get('task')=='server-cut']
                samples=[r for r in rows if r.get('task')=='soak-sample']
                groups=dict(end=summaries[-1] if summaries else None,samples=len(samples),
                            last_elapsed_s=max((r['elapsed_s'] for r in samples),default=None),
                            freezes=sum(r.get('task')=='freeze-observed' for r in rows),
                            recovered_cuts_s=[r['seconds'] for r in cuts if r.get('ok')])
                e=groups['end'] or {}
                ok=bool(e.get('duration_s',0)>=5400 and e.get('independent_frames',0)>0 and
                        not groups['freezes'] and e.get('longest_capture_outage_s',100)<6 and set(groups['recovered_cuts_s'])=={5,15,60})
        if '-upgrade-' in suite:
            persistence=json.loads((dest/'persisted-fixture.json').read_text())
            groups['persisted_fixture']=persistence
            ok=ok and persistence.get('all_verified') is True
        report[edition]=dict(sha256=identity['sha256'],pass_target=ok,measurements=groups)
        if edition=='after' and not ok:healthy=False
    (root/'paired-summary.json').write_text(json.dumps(report,indent=2)+'\n')
    return int(not healthy)


if __name__=='__main__':raise SystemExit(main())
