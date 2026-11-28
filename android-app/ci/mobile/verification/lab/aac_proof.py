"""Test whether the marked source's encoded AAC reaches the private/public MP4 unchanged."""
import hashlib,json,subprocess

def hashes(path):
    code=['ffprobe','-v','error','-select_streams','a:0','-show_packets','-show_data_hash','sha256',
          '-show_entries','packet=data_hash','-of','json',str(path)]
    return [p['data_hash'] for p in json.loads(subprocess.check_output(code,timeout=75))['packets']if 'data_hash' in p]

def cyclic_source(reference,recorded):
    a,b=hashes(reference),hashes(recorded)
    if not a or not b:return {'available':False}
    original=set(a);rolling=a+a[:2]
    triples=set(zip(rolling,rolling[1:],rolling[2:]))
    pairs=list(zip(b,b[1:],b[2:]))
    return dict(available=True,reference_packets=len(a),recorded_packets=len(b),reference_unique=len(original),
                matching_packets=sum(v in original for v in b),triples=len(pairs),matching_ordered_triples=sum(v in triples for v in pairs),
                ordered_hash_sha256=hashlib.sha256(''.join(b).encode('ascii')).hexdigest())
