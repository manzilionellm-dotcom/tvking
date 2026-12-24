"""Transposer les corrections d'accusés sur un export Atlas vérifié.

python3 prepare_sync.py EXPORT_JS SORTIE_NEUVE
node verify_sync_export.mjs SORTIE_NEUVE

Traitement local sans déploiement. Conserver les deux dossiers hors Git.
"""
import argparse
import hashlib
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = {
    'atlas-live.js': 'd6db7ce9c086f7e6956fa1b71ea2634c7bc07b9efc31d4f1e115f3a00982caa3',
    'novatube4k-panel.js': 'a12e6dab3fd37c0f63cd6eb29d6f317c6b5e1c78fee741a266928a15dcfb24f8',
    'novatube4k.js': '0407021138658d09611d3cd7bde8d0eab8b3964d3042d8726a2337f7a5a45f2a',
}


def change(text, before, after):
    if not before or text.count(before) != 1:
        raise SystemExit('Point de raccordement Atlas absent ou ambigu.')
    return text.replace(before, after, 1)


def function(text, name):
    # Les fonctions de premier niveau des fichiers contrôlés se terminent
    # toutes par une accolade seule en première colonne.
    found = re.findall(r'^(?:export )?(?:async )?function ' + name + r'\(.*?^\}$',
                       text, re.MULTILINE | re.DOTALL)
    if len(found) != 1:
        raise SystemExit('Définition Atlas absente ou ambiguë : ' + name)
    return found[0]


def prepare(src, dest):
    files = {f.name: f.read_bytes() for f in src.glob('*.js') if f.is_file() and not f.is_symlink()}
    for name, digest in EXPECTED.items():
        if hashlib.sha256(files.get(name, b'')).hexdigest() != digest:
            raise SystemExit('Version différente, vérifier avant transposition : ' + name)
    if 'novatube4k-live-entry.js' not in files:
        raise SystemExit('Export incomplet.')
    orders = (HERE / 'box_orders.js').read_text()
    channel = (HERE / 'box_channel.js').read_text()
    local_panel = (HERE / 'novatube4k-panel.js').read_text()
    bundle = files['atlas-live.js'].decode()
    for name in ['recordAck', 'redactError', 'validateAck', 'eventsAfter', 'createMacMailbox']:
        origin = channel if name in ['eventsAfter', 'createMacMailbox'] else orders
        bundle = change(bundle, function(bundle, name), function(origin, name).removeprefix('export '))

    # Garder le début du notifyBox actif qui sait réutiliser l'identifiant
    # déjà enregistré par le jumelage. Le remplacer en entier le perdrait.
    active = function(bundle, 'notifyBox')
    local = function(channel, 'notifyBox')
    prefix = active[:active.index('    await publishDeviceEvent(')]
    if 'persistedOrderId' not in prefix:
        raise SystemExit('Référence de jumelage introuvable.')
    bundle = change(bundle, active, function(channel, 'postBoxSignal') + '\n'
                    + prefix + local[local.index('    if (realtimePushOff(env))'):])

    # La fonction json du canal s'appelle json2 dans ce bundle.
    active = function(bundle, 'handleBoxRoute')
    local = function(channel, 'handleBoxRoute')
    start = '    const list = payload'
    end = '  if (realtimePushOff(env)'
    bundle = change(bundle, active[active.index(start):active.index(end)],
                    local[local.index(start):local.index(end)].replace('return json(', 'return json2('))
    start, end = '  async #notify(', '  #sendAll('
    bundle = change(bundle, bundle[bundle.index(start):bundle.index(end)],
                    channel[channel.index(start):channel.index(end)].replace('return json(', 'return json2('))

    panel = files['novatube4k-panel.js'].decode()
    ttl = next(s for s in orders.splitlines() if s.startswith('export const ORDER_TTL_MS = '))
    panel = change(panel, function(panel, 'commands'),
                   ttl.removeprefix('export ') + '\n' + function(local_panel, 'commands'))
    # Ne pas remplacer le contrôle de clé ni les étapes de jumelage du
    # serveur actif. Une confirmation de sauvegarde n'horodate pas la TV.
    device = change(files['novatube4k.js'].decode(),
                    "result: 'config_saved', received_at: now, applied_at: now, app_version: appVersion,",
                    "result: 'config_saved', app_version: appVersion,")
    files.update({'atlas-live.js': bundle.encode(), 'novatube4k-panel.js': panel.encode(),
                  'novatube4k.js': device.encode()})
    dest.mkdir(mode=0o700, exist_ok=False)
    for name, data in files.items():
        (dest / name).write_bytes(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.export, args.destination)
