"""Adapter hors ligne les seules fonctions relues de l'export privé Atlas.

python3 prepare_reliability.py EXPORT_JS SORTIE_NEUVE
Aucun accès réseau. Une révision inconnue arrête la préparation.
"""
import argparse
import hashlib
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
EXPECTED = {
    'redact': '3171169c7657fc433efdc393593e1527a2c1cd8c55377e5368acd576d4777197',
    'safeRoute': '3128ad67def343e9fcfd4f576f81852f45b5476027769489bc8c8d06d3dba901',
    'logAudit': '70f3483884594c7a7f8c494328c1ff6a8cba335eefad8798c1f825416e9d0478',
    'readBlackBox': '943b8f67fba6b0a7b3c35fca288d836ea02d22151a6092759aebba81fab1868e',
    'redactBlackBox': 'dd89fa102011d73dd73a1a2c0b90f079c8fa743df0e7e4d4cf36525c0e77d913',
    'handleBackup': '6fba19eec1178c117a26bf354b13fb886158da502efed4dfabadea368f848869',
    'handleAuditLogsList': 'b5abce5208ef332eb0599b73cc7c7c69fad26501b6f0c529264f71ced24cedb9',
    'timelineScrub': '9211710257fef8cb4a235862e11c5451030a766d0c8070ad8d6b96817c309a63',
    'apiV1': '9e6518ca6ef2cebfd3dfc9093a8ab8843dc050bb7e8f520b8c6c85be0dfe2280',
    'handleTimeline': '22b1fa85e8533ad060bc14d378c4b4b2249e34da086521c8f3d5f250ec1d7668',
}


def function(text, name):
    hits = re.findall(r'^(?:export )?((?:async )?function ' + name + r'\(.*?^})', text, re.M | re.S)
    if len(hits) != 1:
        raise SystemExit('Fonction absente ou ambiguë : ' + name)
    return hits[0]


def change(text, before, after):
    if text.count(before) != 1:
        raise SystemExit('Point d’intégration absent ou ambigu.')
    return text.replace(before, after, 1)


def prepare(src, dest):
    files = {f.name: f.read_bytes() for f in src.glob('*.js') if f.is_file() and not f.is_symlink()}
    if not all(name in files for name in ['atlas-live.js', 'novatube4k-live-entry.js']):
        raise SystemExit('Export incomplet.')
    bundle = files['atlas-live.js'].decode()
    api = (HERE / 'api_v1.js').read_text()
    for name, digest in EXPECTED.items():
        old = function(bundle, name)
        if hashlib.sha256(old.encode()).hexdigest() != digest:
            raise SystemExit('Révision différente, vérifier avant transposition : ' + name)
        if name == 'handleTimeline':
            # Conserver les autres enrichissements du journal déployé.
            new = change(old, 'if (targets.length || traces.length)',
                         'const allowTrace = user?.role !== "reseller";\n  if (targets.length || (allowTrace && traces.length))')
            new = change(new, 'if (traces.length) {', 'if (allowTrace && traces.length) {')
        else:
            local = api
            if name in ['redact', 'safeRoute']:
                local = (HERE / 'page_query.js').read_text()
            if name in ['redactBlackBox', 'readBlackBox']:
                local = (HERE / 'blackbox_journal.js').read_text()
            new = function(local, name)
            if name == 'logAudit':
                helpers = ['auditFacts', 'readAuditFacts', 'auditReference', 'auditCorrelation']
                new = '\n'.join(function(api, helper) for helper in helpers) + '\n' + new
        bundle = change(bundle, old, new)
    for code in ['gold.history_failed', 'gold.audit_failed', 'gold.hook_failed']:
        bundle = change(bundle, f'console.log("{code}", String(e && e.message));', f'console.log("{code}");')
    for code in ['[backup] put failed', '[ai] error']:
        bundle = change(bundle, f'console.error("{code}", String(e && e.stack ? e.stack : e));',
                        f'console.error("{code}");')
    bundle = change(bundle, 'console.error(e);', 'console.error("[admin] refresh_failed");')
    bundle = change(bundle, 'requestId,\n          e && e.stack ? e.stack : String(e)', 'requestId')
    files['atlas-live.js'] = bundle.encode()
    dest.mkdir(mode=0o700, exist_ok=False)
    for name, data in files.items():
        (dest / name).write_bytes(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.source, args.destination)
