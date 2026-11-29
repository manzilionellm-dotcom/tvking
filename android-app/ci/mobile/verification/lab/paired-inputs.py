"""Download immutable LAB binaries from this repository and verify their compiled identities."""
import hashlib
import json
import os
import re
import subprocess
import sys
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
        archive = dest/(edition+'.zip')
        with archive.open('wb') as output:
            subprocess.run([*GH,'repos/'+REPO+'/actions/artifacts/'+str(artifact['id'])+'/zip'],
                           stdout=output, timeout=300, check=True)
        if artifact['digest'] != 'sha256:'+digest(archive):
            raise ValueError('GitHub artifact digest mismatch')
        with zipfile.ZipFile(archive) as bundle, bundle.open(where['member']) as handle, path.open('wb') as out:
            import shutil
            shutil.copyfileobj(handle,out,1024*1024)
        archive.unlink()
    value=digest(path)
    if value!=info['sha256']:
        raise ValueError(edition+' exact source APK digest mismatch')
    build_tools=Path(os.environ['ANDROID_HOME'])/'build-tools'
    versions=sorted([p for p in build_tools.iterdir() if (p/'aapt').exists() and (p/'apksigner').exists()],
                    key=lambda p:[int(i) for i in re.findall(r'\d+',p.name)])
    tools=versions[-1]
    manifest=subprocess.check_output([tools/'aapt','dump','badging',path],text=True)
    line=next(l for l in manifest.splitlines() if l.startswith("package: "))
    identity=dict(re.findall(r"(name|versionCode|versionName)='([^']+)'",line))
    if identity!={'name':PACKAGE,'versionCode':str(info['versionCode']),'versionName':info['versionName']}:
        raise ValueError(edition+' compiled identity mismatch')
    signature=subprocess.check_output([tools/'apksigner','verify','--print-certs',path],text=True)
    cert=re.search(r'Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})',signature)[1]
    if cert!=info['certificate_sha256']:
        raise ValueError(edition+' certificate mismatch')
    return dict(sha256=value,certificate_sha256=cert,source=where,**identity)


def main():
    plan=json.loads((ROOT/'paired-run.json').read_text())
    smoke=gh('actions/runs/'+str(int(plan['verified_smoke_run_id'])))
    if smoke['status']!='completed':
        raise ValueError('the preliminary device runs must have completed')
    # The approved config is committed only after inspection of raw per-APK moving frames.
    verified=plan['verified_preliminary_frames']
    if verified['sha256']!=plan['after']['sha256'] or int(verified['advancing_openings'])<1:
        raise ValueError('a witnessed preliminary opening on the candidate is required')
    dest=Path(sys.argv[1]);dest.mkdir(parents=True,exist_ok=True)
    results=Path(sys.argv[2]);results.mkdir(parents=True,exist_ok=True)
    record={k:get(k,plan[k],dest) for k in ('before','after')}
    if record['before']['sha256']==record['after']['sha256']:raise ValueError('both digests are equal')
    (results/'pair-identities.json').write_text(json.dumps(record,indent=2)+'\n')


if __name__=='__main__':
    main()
