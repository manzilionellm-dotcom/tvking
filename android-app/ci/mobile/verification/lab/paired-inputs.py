"""Download immutable LAB binaries from this repository and verify their compiled identities."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path

REPO = 'manzilionellm-dotcom/tvking'
PACKAGE = 'com.manzilionellm.tvking.lab'
ROOT = Path(__file__).parent
GH = ['gh', 'api']


def gh(path):
    return json.loads(subprocess.check_output([*GH, 'repos/'+REPO+'/'+path], timeout=90))


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def get(edition, info, dest):
    if not re.fullmatch('[a-f0-9]{64}', info['sha256']):
        raise ValueError('a full final APK digest is required')
    path = dest/(edition+'.apk')
    where = info['source']
    if 'release_url' in where:
        prefix = 'https://github.com/'+REPO+'/releases/download/'
        if not where['release_url'].startswith(prefix+'7motion-') or not where['release_url'].endswith('.apk'):
            raise ValueError('the release must belong to 7 MOTION')
        subprocess.run(['curl','-fsSL','--retry','4','--max-time','200',where['release_url'],'-o',path], check=True)
    else:
        artifact = gh('actions/artifacts/'+str(int(where['artifact_id'])))
        if artifact['workflow_run']['id'] != int(where['run_id']) or artifact.get('expired'):
            raise ValueError('artifact belongs to a different build or is expired')
        archive = dest/('build-'+str(artifact['id'])+'.zip')
        if not archive.exists():
            with archive.open('wb') as output:
                subprocess.run([*GH,'repos/'+REPO+'/actions/artifacts/'+str(artifact['id'])+'/zip'],
                               stdout=output, timeout=300, check=True)
        if artifact['digest'] != 'sha256:'+digest(archive):
            raise ValueError('GitHub artifact digest mismatch')
        with zipfile.ZipFile(archive) as bundle, bundle.open(where['member']) as handle, path.open('wb') as out:
            import shutil
            shutil.copyfileobj(handle,out,1024*1024)
    value=digest(path)
    if value!=info['sha256']:
        raise ValueError(edition+' exact source APK digest mismatch')
    build_tools=Path(os.environ['ANDROID_HOME'])/'build-tools'
    versions=sorted([p for p in build_tools.iterdir() if (p/'aapt').exists() and (p/'apksigner').exists()],
                    key=lambda p:[int(i) for i in re.findall(r'\d+',p.name)])
    tools=versions[-1]
    manifest=subprocess.check_output([tools/'aapt','dump','badging',path],text=True)
    line=next(l for l in manifest.splitlines() if l.startswith("package: "))
    identity=dict(re.findall(r"(?:^|\s)(name|versionCode|versionName)='([^']+)'",line))
    if identity!={'name':PACKAGE,'versionCode':str(info['versionCode']),'versionName':info['versionName']}:
        raise ValueError(edition+' compiled identity mismatch')
    signature=subprocess.check_output([tools/'apksigner','verify','--print-certs','--print-certs-pem',path],
                                      text=True,stderr=subprocess.STDOUT)
    certificates=re.findall(r'-----BEGIN CERTIFICATE-----\s*([A-Za-z0-9+/=\s]+?)\s*-----END CERTIFICATE-----',signature)
    der={hashlib.sha256(base64.b64decode(''.join(p.split()),validate=True)).hexdigest() for p in certificates}
    if len(der)!=1:
        details=[line[:180] for line in signature.splitlines() if 'certificate' in line.lower()][:12]
        raise ValueError('Expected a single verified public DER certificate: '+str(details))
    cert=next(iter(der))
    if cert!=info['certificate_sha256']:
        raise ValueError(edition+' certificate mismatch')
    return dict(sha256=value,certificate_sha256=cert,source=where,**identity)


def require_smoke(plan):
    smoke=gh('actions/runs/'+str(int(plan['verified_smoke_run_id'])))
    if smoke['status']!='completed':
        raise ValueError('the preliminary device runs must have completed')
    # The approved config is committed only after inspection of raw per-APK moving frames.
    verified=plan['verified_preliminary_frames']
    if int(verified['advancing_openings'])<1:raise ValueError('no preliminary moving frames')
    if verified['sha256']!=plan['after']['sha256']:
        pending=plan.get('parallel_exact_candidate',{})
        if pending.get('sha256')!=plan['after']['sha256'] or not pending.get('explicitly_approved'):
            raise ValueError('the distinct preliminary binary requires explicit approval for an exact-byte parallel test')
        exact=gh('actions/runs/'+str(int(pending['run_id'])))
        if not exact.get('head_sha'):raise ValueError('No exact-candidate device run')
def final_plan():
    branch='qa/7motion-regression-paire-20261129'
    ref=urllib.parse.quote(branch,safe='')
    deadline=time.monotonic()+4800
    while time.monotonic()<deadline:
        try:
            commit=gh('commits/'+ref)
            if '[mesurer-paire]' in commit['commit']['message']:
                content=gh('contents/android-app/ci/mobile/verification/lab/paired-run.json?ref='+commit['sha'])
                plan=json.loads(base64.b64decode(content['content'],validate=False))
                require_smoke(plan)
                return commit['sha'],plan
        except (ValueError,KeyError,subprocess.SubprocessError): pass
        time.sleep(30)
    raise TimeoutError('No reviewed pair was approved during the 80-minute handover window')


def main():
    dest=Path(sys.argv[1]);dest.mkdir(parents=True,exist_ok=True)
    results=Path(sys.argv[2]);results.mkdir(parents=True,exist_ok=True)
    mode=sys.argv[3] if len(sys.argv)>3 else 'full'
    record_file=results/'pair-identities.json'
    if mode=='before-only':
        old=dict(sha256='d0048789f0194b25537feab1099ec0e3cc8bd56672fd7b20ac5c583d867d63ce',
                 certificate_sha256='6bff285acfe9dbae32b21fbf900cc1763d95f9ab64eb48b46ac15caa3b40e800',
                 versionCode=1795900017,versionName='0.4.11-lab',source={'release_url':
                 'https://github.com/'+REPO+'/releases/download/7motion-mobile-lab-46201410182-1/7MOTION-LAB.apk'})
        record_file.write_text(json.dumps({'before':get('before',old,dest)},indent=2)+'\n')
        return
    if mode=='wait-approved':
        revision,plan=final_plan()
        record=json.loads(record_file.read_text())
        if plan['before']['sha256']!=record['before']['sha256'] or digest(dest/'before.apk')!=record['before']['sha256']:
            raise ValueError('the approved pair does not match the baseline already measured')
        record['after']=get('after',plan['after'],dest)
        (results/'approved-pair-commit.txt').write_text(revision+'\n')
    elif mode=='full':
        plan=json.loads((ROOT/'paired-run.json').read_text())
        require_smoke(plan)
        baseline='upgrade_before' if os.environ.get('SUITE')=='pair-upgrade-ab' else 'before'
        record={'before':get('before',plan[baseline],dest),'after':get('after',plan['after'],dest)}
        if baseline=='upgrade_before' and (record['before']['certificate_sha256']!=record['after']['certificate_sha256']
                or int(record['before']['versionCode'])>=int(record['after']['versionCode'])):
            raise ValueError('the upgrade requires an older binary signed with the same certificate')
        for archive in dest.glob('build-*.zip'):archive.unlink()
    else:raise ValueError('Unknown intake mode')
    if record['before']['sha256']==record['after']['sha256']:raise ValueError('both digests are equal')
    (results/'pair-identities.json').write_text(json.dumps(record,indent=2)+'\n')


if __name__=='__main__':
    main()
