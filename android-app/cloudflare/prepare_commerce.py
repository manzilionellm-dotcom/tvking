"""Transposer les lectures commerciales dans une copie locale du Worker.

Utilisation : python3 prepare_commerce.py EXPORT_PRIVE DESTINATION_NEUVE
Le programme n'effectue ni lecture réseau, ni migration, ni publication.
Les empreintes ciblent les seules fonctions modifiées pour autoriser
l'assemblage de lots indépendants dans une copie de travail privée.
"""
import argparse
import hashlib
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MODULES = {
    'insights.js': 'b505344159d3f729df62a11cfa6ec67263ddff096d4cdfb9add10ac3eef4059c',
    'page_query.js': '6b3b2d352ee886e700da552c921bf72ffc0452f8333753822e0276b48876a806',
}
FUNCTIONS = {
    'handleStatsOverview': '2531a6f527213955a4139fd75e1718f05f9e152976c4339b433d67f815e9b9c9',
    'handleLicensesList': '2b9a43e84719e8cdd249fa47fdef7ea89953a8507f7e9ee8ed91cca85ee00532',
    'liveLicenseStatus': 'e694dc6107fc294d6c3cc18a32f09756cc7fe5f5bef1385369533fd3a10bc0ab',
}


def verify(data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit('Version des lectures commerciales différente. Réexaminer cet export.')


def function(js, name):
    hits = re.findall(r'^(?:export )?((?:async )?function ' + name + r'\(.*?^})', js, re.M | re.S)
    if len(hits) != 1:
        raise SystemExit('Fonction absente ou ambiguë : ' + name)
    return hits[0]


def prepare(src, dest):
    files = {f.name: f.read_bytes() for f in src.glob('*.js') if not f.is_symlink()}
    if not all(name in files for name in ['atlas-live.js', *MODULES]) or 'commerce_metrics.js' in files:
        raise SystemExit('Export incomplet ou lot déjà présent.')
    for name, digest in MODULES.items():
        verify(files[name], digest)
        files[name] = (HERE / name).read_bytes()
    files['commerce_metrics.js'] = (HERE / 'commerce_metrics.js').read_bytes()

    bundle = files['atlas-live.js'].decode()
    for name, digest in FUNCTIONS.items():
        old = function(bundle, name)
        verify(old.encode(), digest)
        source = 'page_query.js' if name == 'liveLicenseStatus' else 'api_v1.js'
        bundle = bundle.replace(old, function((HERE / source).read_text(), name))
    before = 'liveLicenseStatus(lic.status, lic.expires_at, now)'
    if bundle.count(before) != 1:
        raise SystemExit('La fiche de licence a changé.')
    bundle = bundle.replace(before, 'liveLicenseStatus(lic.status, lic.expires_at, now, lic.plan)')
    imports = "import { LICENSE_STATE, licenseCounters, paymentMetrics } from './commerce_metrics.js';\n"
    files['atlas-live.js'] = (imports + bundle).encode()

    dest.mkdir(mode=0o700, exist_ok=False)
    for name, content in files.items():
        (dest / name).write_bytes(content)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.source, args.destination)
