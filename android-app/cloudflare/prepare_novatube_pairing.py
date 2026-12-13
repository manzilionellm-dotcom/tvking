"""Ajouter le jumelage au Worker Atlas exporté sans écraser ses autres modules.

Usage : python3 prepare_novatube_pairing.py EXPORT_JS SORTIE_NEUVE
Puis : node novatube4k-pairing.workerd.mjs SORTIE_NEUVE/novatube4k-live-entry.js
Cette commande locale n'envoie rien. Conserver les bindings existants.
"""
from pathlib import Path
import argparse
import hashlib

# Empreinte de tous les modules JS de la version e1d27bee-7067-40c8-963f-44c87d608ef9.
BASE = '3b119f45c2f0cced59b659bff49c4873dbc425baa39c8d0bb92dcbbbe8d39b3b'
HERE = Path(__file__).resolve().parent


def change(text, before, after):
    if text.count(before) != 1:
        raise SystemExit('Version Atlas incompatible, vérifier les points d’intégration.')
    return text.replace(before, after, 1)


def prepare(src, dest):
    files = {f.name: f.read_bytes() for f in sorted(src.glob('*.js'))}
    manifest = ''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n'
                       for name, data in files.items())
    if hashlib.sha256(manifest.encode()).hexdigest() != BASE:
        raise SystemExit('Export différent du Worker vérifié. Réexaminer la version active.')
    # Ne pas réintroduire l’ancien bundle : il manquerait par exemple redeem,
    # les achats mobiles et scheduledQuality. On insère uniquement les deux routes.
    device = files['novatube4k.js'].decode()
    device = "import { issuePairingCode } from './novatube4k-pairing.js';\n" + device
    device = change(device, "'checkout', 'redeem']", "'checkout', 'redeem', 'pairing/code']")
    device = change(device, 'async function readBody(', 'export async function readNovatubeBody(')
    device = change(device, 'await readBody(', 'await readNovatubeBody(')
    device = change(device, 'const bucket = panelAction', """const pairing = action === 'pairing/code';
    const bucket = pairing ? 'novatube4k-pairing' : panelAction""")
    device = change(device, "const limit = action === 'orders-ack'",
                    "const limit = pairing ? 20 : action === 'orders-ack'")
    # Réutiliser les contrôles maintenus dans le module de développement.
    local = (HERE / 'novatube4k.js').read_text()
    checkout = "    if (action === 'checkout') {"
    guard = local[local.index('    if (pairing) {'):local.index(checkout)]
    if not guard or device.index('if (!sameHash(binding.device_key_hash, keyHash))') > device.index(checkout):
        raise SystemExit('Contrôle de la clé introuvable avant la demande de code.')
    device = change(device, checkout, guard + checkout)
    panel = files['novatube4k-wrapper.js'].decode()
    local = (HERE / 'novatube4k-wrapper.js').read_text()
    anchor = '      const ownerAlerts = await handlePanelAlertsApi'
    route = local[local.index("      if (url.pathname === '/api/v1/novatube4k/pairing/activate'"):local.index(anchor)]
    if not route:
        raise SystemExit('Route de jumelage absente.')
    panel = change(panel, anchor, route + anchor)
    panel = """import { readNovatubeBody } from './novatube4k.js';
import { handlePairingAdmin } from './novatube4k-pairing.js';
""" + panel
    files['novatube4k-wrapper.js'] = panel.encode()
    files['novatube4k.js'] = device.encode()
    for name in ['novatube4k-pairing.js', 'source_url.js', 'secret_box.js']:
        files[name] = (HERE / name).read_bytes()
    dest.mkdir(exist_ok=False)
    for name, data in files.items():
        (dest / name).write_bytes(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.export, args.destination)
