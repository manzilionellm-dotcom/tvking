#!/usr/bin/env python3
"""Preuves réelles d'AVD ; mesures externes, jamais revendiquées sur matériel.

La mire animée a des couleurs propres à chaque chaîne. Les deux images
différentes doivent montrer la bonne mire : l'état « playing » ne suffit pas.
La vidéo est enregistrée séparément des mesures afin de ne pas fausser l'A/B.
"""
import argparse
import io
import json
import math
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from PIL import Image
from playback_benchmark import (Benchmark, Device, FULL, PACKAGE, QAError, norm,
    sha256, decode_png, witness_present, motion_fraction, MIN_MOTION)
from witness_server import write_json

class ProofDevice(Device):
    def __init__(self, serial, profile):
        super().__init__(serial, profile)
        self.allow_baseline_setup_touch = False
        self.setup_limits = []

    def dismiss_import_banner(self, labels):
        # Le helper amont 4bc5fb9 restaure le focus après le piège du
        # Test7 immuable. Le candidat ne reçoit jamais ce secours tactile.
        if self.allow_baseline_setup_touch:
            super().dismiss_import_banner(labels)
            if self.import_preparation[-1].get('method') == 'setup_touch_fallback':
                self.setup_limits.append('baseline_import_banner_dpad_failed_setup_touch_used')
            return
        event = {'operation':'dismiss_import_banner','profile':self.profile,
            'outside_playback_timing':True,'method':'dpad' if self.profile=='tv' else 'touch'}
        try:
            self.choose(labels)
            deadline = time.monotonic()+8
            while time.monotonic()<deadline:
                if not self.matches(self.tree(), labels):
                    event['banner_dismissed'] = True
                    return
            raise QAError('candidate_import_banner_did_not_dismiss')
        except QAError as error:
            event.update(status='failed',failure=str(error))
            raise
        finally:
            self.import_preparation.append(event)
            self.preparation_history.append(event)


def summarize(rows):
    values = [r['ttff_observed_upper_ms'] for r in rows if r.get('status') == 'success']
    timed = [r for r in rows if r.get('timedSelectionExecuted') is True]
    return {'requestedAttempts': len(rows), 'attempts': len(timed),
        'successes': len(values), 'failures': len(timed)-len(values),
        'preparationFailures': len(rows)-len(timed),
        'median_ms': statistics.median(values) if values else None,
        'p95_ms': sorted(values)[math.ceil(.95*len(values))-1] if values else None,
        'percentile_method': 'nearest rank on successful trials; all failures listed separately',
        'measurement': 'selection command to first matching image, confirmed moving; ADB/capture overhead included'}

def recorded_preview_motion(path, roi, screen_size, channel):
    """Le MP4 lui-même doit contenir deux vraies images différentes de l'aperçu.

    Un screenrecord lisible peut encore capturer une surface noire. Les PNG
    observés pendant le parcours ne suffisent donc pas à valider ce fichier.
    Ceci n'est pas une mesure de latence : extraction à deux images/seconde.
    """
    with tempfile.TemporaryDirectory(prefix='emotion-clip-proof-') as temporary:
        destination = Path(temporary)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(path),
            '-vf','fps=2','-frames:v','300',str(destination/'frame-%04d.png')],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=90)
        candidate = None
        matched = []
        decoded_count = 0
        for index, frame_path in enumerate(sorted(destination.glob('frame-*.png'))):
            raw = frame_path.read_bytes()
            width, height = Image.open(io.BytesIO(raw)).size
            scaled = [round(roi[0]*width/screen_size[0]),
                round(roi[1]*height/screen_size[1]),
                round(roi[2]*width/screen_size[0]),
                round(roi[3]*height/screen_size[1])]
            frame = decode_png(raw, scaled)
            decoded_count += 1
            if not witness_present(frame, channel)[0]:
                candidate = None
                continue
            matched.append(index/2)
            if candidate is not None and motion_fraction(candidate, frame) >= MIN_MOTION:
                return {'status':'passed','sampleRate':2,'matchingFramesAtSeconds':matched,
                    'decodedFrames':decoded_count,'scope':'moving witness inside recorded preview region'}
            candidate = frame
        return {'status':'failed','sampleRate':2,'matchingFramesAtSeconds':matched,
            'decodedFrames':decoded_count,'failure':'recorded_preview_motion_not_proven'}

def main():
    parser = argparse.ArgumentParser()
    for name in ('candidate','build','baseline','source','server-stats','out'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--profile', choices=('phone','tv'), required=True)
    parser.add_argument('--repetitions', type=int, default=20)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    build = json.loads(args.build.read_text())
    if build['sha256'] != sha256(args.candidate) or build['official'] is not False:
        raise QAError('candidate_identity_mismatch')
    if sha256(args.baseline) != '6a2b73677762cec43e97325cfb2bbe4360aeeaa58c0a05202a6a500719131208':
        raise QAError('baseline_identity_mismatch')
    device = ProofDevice(args.serial, args.profile)
    observer = Benchmark.__new__(Benchmark)
    observer.device, observer.out, observer.plan, observer.timeout = device, args.out, {}, 20
    result = {'profile': args.profile, 'sourceCommit': build['sourceCommit'], 'candidateSha256': build['sha256'],
        'physicalDevice': False, 'syntheticOnly': True, 'france2Tested': False, 'playInstalled': False,
        'source': 'local original FFmpeg H264/AAC moving witnesses A/B; one connection allowed',
        'runtime': 'KVM AVD; same profile and local network for both APKs; no physical speed claim',
        'audio': 'not measured; preview muted',
        'selectionScenario': 'warm application: unavailable Idle channel then B; not a cold process launch',
        'sourceEntry': 'setup uses a field tap and ADB text injection on both formats; not a D-pad-only import proof',
        'versions': {}, 'checks': {}, 'officialReleaseAllowed': False}
    def persist():
        write_json(args.out/'proof.json', result)
    def snapshot(name):
        raw, _, _ = device.screenshot()
        (args.out/(name+'.png')).write_bytes(raw)
        return raw
    def quiet():
        end = time.monotonic()+12
        while time.monotonic()<end:
            if json.loads(args.server_stats.read_text()).get('active') == 0:
                return
            time.sleep(.1)
        raise QAError('previous_stream_not_released')
    def selected(name):
        label = device.channel(name)
        node = device.matches(device.wait((label,)), (label,))[0]
        return node.get('selected') == 'true' and (args.profile != 'tv' or node.get('focused') == 'true')
    def observe_existing(name, channel, prefix):
        return observer.observe(lambda: None, device.preview_box(name), channel, prefix, allow_initial=True)
    def timed_action(action, row):
        def execute():
            row['timedSelectionExecuted'] = True
            return action()
        return execute
    persist()
    for role, apk in (('before',args.baseline),('after',args.candidate)):
        record = {'apkSha256': sha256(apk), 'selection': [], 'zapping': [], 'setup': 'pending'}
        result['versions'][role] = record
        try:
            device.stop(); quiet()
            record['serverAtStart'] = {
                key: value for key, value in json.loads(args.server_stats.read_text()).items()
                if key in ('opens', 'rejectedOverlap')
            }
            device.install(apk)
            installed = device.shell('pm','path',PACKAGE).strip().splitlines()
            if len(installed) != 1 or not installed[0].startswith('package:'):
                raise QAError('installed_apk_path_unverified')
            installed_hash = device.shell('sha256sum',installed[0][len('package:'):]).split()[0]
            if installed_hash != record['apkSha256']:
                raise QAError('installed_apk_bytes_differ')
            record['installedSha256'] = installed_hash
            device.allow_baseline_setup_touch = role == 'before'
            device.setup_limits = []
            device.import_source(args.source)
            total = json.loads(args.server_stats.read_text())['catalogueChannels']
            catalogue = device.wait_catalogue_count(total)
            if not catalogue or not catalogue['entire_catalogue_count_verified']:
                raise QAError('full_synthetic_catalogue_not_imported')
            record['catalogue'] = catalogue
            record['setup'] = 'passed'
            record['setupLimits'] = list(device.setup_limits)
            record['importPreparation'] = list(device.import_preparation)
            snapshot(role+'-import')
            for repetition in range(args.repetitions):
                row = {'repetition': repetition+1, 'timedSelectionExecuted': False}
                try:
                    device.choose((device.channel('QA Idle'),), activate=False)
                    time.sleep(.4)
                    roi = device.preview_box('QA Idle')
                    action = timed_action(device.selection('QA Witness B'), row)
                    row.update(observer.observe(action, roi, 'B', f'{role}-selection-{repetition+1:02d}'))
                    row['selectionVerified'] = selected('QA Witness B')
                    if not row['selectionVerified']:
                        row.update(status='failed', failure='wrong_selected_channel')
                except QAError as error:
                    row.update(status='blocked', failure=str(error))
                record['selection'].append(row)
                persist()
                print(json.dumps({'role': role,'trial': repetition+1,'status':row['status']}),flush=True)
            # Un zapping exige une chaîne déjà en mouvement. Un témoin qui
            # ne démarre jamais n'a pas un temps de zapping de zéro seconde.
            device.choose((device.channel('QA Witness A'),), activate=False)
            anchor = observe_existing('QA Witness A','A',role+'-zap-anchor')
            record['zappingAnchor'] = anchor
            if anchor['status'] == 'success':
                for repetition in range(args.repetitions):
                    target = 'B' if repetition % 2 == 0 else 'A'
                    current = 'A' if target == 'B' else 'B'
                    row = {'repetition':repetition+1,'target':target,'timedSelectionExecuted':False}
                    try:
                        # Un essai précédent en échec ne constitue pas un
                        # départ à chaud. Requalifier la chaîne courante avant
                        # CHAQUE chronomètre ; la préparation reste séparée.
                        device.choose((device.channel('QA Witness '+current),),activate=False)
                        warm = observe_existing('QA Witness '+current,current,
                            f'{role}-zap-{repetition+1:02d}-anchor')
                        row['warmAnchor'] = warm
                        if warm['status'] != 'success':
                            raise QAError('warm_anchor_has_no_video')
                        roi = device.preview_box('QA Witness '+current)
                        action = timed_action(device.selection('QA Witness '+target),row)
                        row.update(observer.observe(action,roi,target,f'{role}-zap-{repetition+1:02d}'))
                        row['selectionVerified'] = selected('QA Witness '+target)
                        if not row['selectionVerified']:
                            row.update(status='failed',failure='wrong_selected_channel')
                    except QAError as error:
                        row.update(status='blocked',failure=str(error))
                    record['zapping'].append(row); persist()
            else:
                record['zappingNotExecuted'] = 'No moving anchor; no valid warm-zapping measurement'
            # Même flux, même appareil : plein écran observé séparément.
            device.choose((device.channel('QA Witness B'),),activate=False)
            if args.profile == 'tv': device.key('KEYCODE_DPAD_CENTER')
            else: device.choose(FULL)
            time.sleep(2)
            width,height=Image.open(io.BytesIO(snapshot(role+'-fullscreen'))).size
            record['fullscreen'] = observer.observe(lambda:None,[0,0,width,height],'B',role+'-fullscreen-motion',allow_initial=True)
            device.key('KEYCODE_BACK')
        except QAError as error:
            record.update(setup='blocked',failure=str(error))
            snapshot(role+'-blocked')
        record['selectionSummary']=summarize(record['selection'])
        record['zappingSummary']=summarize(record['zapping'])
        record['serverAtEnd'] = {
            key: value for key, value in json.loads(args.server_stats.read_text()).items()
            if key in ('opens', 'rejectedOverlap')
        }
        persist()
    after=result['versions'].get('after',{})
    if after.get('setup') == 'passed':
        def case(name, action):
            try: result['checks'][name]=action()
            except QAError as error: result['checks'][name]={'status':'blocked','failure':str(error)}
            except Exception as error:
                result['checks'][name]={'status':'blocked','failure':'harness_'+type(error).__name__}
            persist()
        def journey():
            device.choose((device.channel('QA Idle'),),activate=False)
            roi=device.preview_box('QA Idle')
            screen_size=Image.open(io.BytesIO(snapshot('clip-before'))).size
            remote='/sdcard/emotion-consolidated-proof.mp4'
            device.shell('rm','-f',remote,check=False)
            proc=subprocess.Popen(['adb','-s',args.serial,'shell','screenrecord','--time-limit','150','--bit-rate','3000000',remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            time.sleep(1)
            proof={}
            try:
                proof['preview']=observer.observe(device.selection('QA Witness B'),roi,'B','clip-preview')
                time.sleep(4)
                if args.profile == 'tv': device.key('KEYCODE_DPAD_CENTER')
                else: device.choose(FULL)
                time.sleep(2)
                width,height=Image.open(io.BytesIO(snapshot('clip-fullscreen'))).size
                proof['fullscreen']=observer.observe(lambda:None,[0,0,width,height],'B','clip-fullscreen-motion',allow_initial=True)
                time.sleep(4)
                device.key('KEYCODE_BACK')
                proof['return']=observe_existing('QA Witness B','B','clip-return')
                proof['sameSelectedChannel']=selected('QA Witness B')
                time.sleep(4)
            finally:
                device.shell('pkill','-INT','screenrecord',check=False)
                try: proc.wait(timeout=20)
                except subprocess.TimeoutExpired: proc.kill();proc.wait()
                target=args.out/('Emotion-TV-preview-'+args.profile+'-AVD.mp4')
                device.adb('pull',remote,str(target))
                device.shell('rm','-f',remote,check=False)
                media=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(target)],text=True))
                proof['video']={'file':target.name,'sha256':sha256(target),'seconds':float(media['format']['duration']), 'physicalDevice':False}
                proof['video']['previewMotion'] = recorded_preview_motion(target,roi,screen_size,'B')
            proof['status']='passed' if proof.get('sameSelectedChannel') and all(proof.get(key,{}).get('status')=='success' for key in ('preview','fullscreen','return')) and proof['video']['previewMotion']['status']=='passed' else 'failed'
            return proof
        case('preview_fullscreen_return_video',journey)
        def rapid():
            device.choose((device.channel('QA Witness B'),),activate=False)
            if args.profile=='tv':
                for _ in range(4):
                    device.key('KEYCODE_DPAD_DOWN'); device.key('KEYCODE_DPAD_UP')
            else:
                tree=device.tree()
                a=device.center(device.bounds(device.matches(tree,(device.channel('QA Witness A'),))[0]))
                b=device.center(device.bounds(device.matches(tree,(device.channel('QA Witness B'),))[0]))
                for _ in range(4): device.tap(*a); device.tap(*b)
            motion=observe_existing('QA Witness B','B','rapid-zap-final')
            good=selected('QA Witness B')
            return {'status':'passed' if good and motion['status']=='success' else 'failed','finalSelection':good,'motion':motion,'limit':'final channel checked; transient intermediate frames not exhaustively sampled'}
        case('rapid_zap',rapid)
        def resume():
            device.key('KEYCODE_HOME');time.sleep(2)
            device.launch()
            motion=observe_existing('QA Witness B','B','background-resume')
            return {'status':'passed' if motion['status']=='success' and selected('QA Witness B') else 'failed','motion':motion,'scope':'Android HOME/background then resume; physical standby not tested'}
        case('background_resume',resume)
        if args.profile=='phone':
            def rotate():
                checks=[]
                for rotation in (0,1):
                    device.shell('settings','put','system','user_rotation',str(rotation));time.sleep(2)
                    raw=snapshot('rotation-'+str(rotation));width,height=Image.open(io.BytesIO(raw)).size
                    motion=observe_existing('QA Witness B','B','rotation-motion-'+str(rotation))
                    checks.append({'rotation':rotation,'width':width,'height':height,'shapeCorrect':(height>width if rotation==0 else width>height),'motion':motion})
                return {'status':'passed' if all(c['shapeCorrect'] and c['motion']['status']=='success' for c in checks) else 'failed','checks':checks}
            case('portrait_landscape',rotate)
        def error_retry():
            # Faire échouer puis rétablir LA MÊME URL : passer à une autre
            # chaîne valide ne prouverait pas le fonctionnement de Réessayer.
            device.choose((device.channel('QA Idle'),),activate=False)
            quiet()
            control = args.server_stats.parent/'control.json'
            try:
                write_json(control, {'offline': True})
                device.choose((device.channel('QA Witness B'),),activate=False)
                tree=device.wait(('Réessayer','Retry','Try again'),timeout=30)
                truthful=not device.matches(tree,('En direct','Live'))
                snapshot('error-retry')
                write_json(control, {'offline': False})
                device.choose(('Réessayer','Retry','Try again'))
                motion=observe_existing('QA Witness B','B','error-recovery-same-stream')
                tree=device.tree()
                row=device.matches(tree,(device.channel('QA Witness B'),))
                same=bool(row) and row[0].get('selected')=='true'
                return {'status':'passed' if truthful and same and motion['status']=='success' else 'failed',
                    'notFalseLive':truthful, 'sameSelectedChannel':same,
                    'sourceRestoredWithoutChangingUrl':True, 'motion':motion}
            finally:
                write_json(control, {'offline': False})
        case('error_retry_recovery',error_retry)
    result['server']={k:v for k,v in json.loads(args.server_stats.read_text()).items() if k in ('maxActive','opens','rejectedOverlap')}
    # maxActive=1 est une limite imposée par le serveur. Le compteur de
    # requêtes refusées doit aussi être nul pour démontrer l'exclusivité.
    start = after.get('serverAtStart', {}).get('rejectedOverlap')
    if start is not None:
        refused = result['server']['rejectedOverlap']-start
        result['checks']['exclusive_stream_requests'] = {
            'status':'passed' if refused == 0 else 'failed',
            'candidateRejectedOverlap':refused,
            'scope':'candidate setup, measurements and controls; baseline excluded; synthetic TS only',
        }
    candidate_ok=after.get('selectionSummary',{}).get('successes')==args.repetitions and after.get('zappingSummary',{}).get('successes')==args.repetitions
    candidate_ok=candidate_ok and bool(result['checks']) and all(c.get('status')=='passed' for c in result['checks'].values())
    result['status']='passed_on_emulator_only' if candidate_ok else 'blocked'
    persist();device.stop()
    return 0 if candidate_ok else 1

if __name__=='__main__':
    raise SystemExit(main())
