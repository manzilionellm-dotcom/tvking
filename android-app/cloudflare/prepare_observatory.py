"""Adapter l'observatoire exporté hors ligne. Jamais de publication."""
import argparse
from hashlib import sha256
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("export", type=Path)
parser.add_argument("destination", type=Path)
args = parser.parse_args()
items = {p.name: p.read_bytes() for p in args.export.glob("*.js") if p.is_file() and not p.is_symlink()}
name = "online_support.js"
if (sha256(items.get(name, b"")).hexdigest() != "93d7bdfd05d2a8a37947296ecf4082678fbcc594ade84fc00b2b68d0dd4ea2cf"
        or "observatory_identity.js" in items):
    raise SystemExit("Vérifier la révision de l'observatoire.")


def change(source, before, after):
    if source.count(before) != 1:
        raise SystemExit("Point de montage ambigu ou absent.")
    return source.replace(before, after)


s = "import { identitySql } from './observatory_identity.js';\n" + items[name].decode()
s = change(s, "PACKAGES.values(), 'Non identifiée'", "PACKAGES.values(), 'Emotion TV', 'Non identifiée'")
s = change(s, "/* Une panne de télémétrie ne doit pas interrompre l'application. */",
           "console.warn('[atlas] support_signal_write_failed');")
s = change(s, "AND name='novatube4k_devices'", "AND name IN ('novatube4k_devices','zuno125_devices','emotiontv_devices')")
s = change(s, "nova: result[2].results.length > 0", "tables: fields(result[2])")
s = s[:s.index('  const novaJoin =')] + s[s.index('  const sourceQuality ='):]
s = s[:s.index('  // NovaTube signe')] + s[s.index('  const appCases'):]
s = change(s, "WHEN ${nova} THEN ${sourceQuality}", "WHEN ${nova} AND trim(COALESCE(p.channel,''))<>'' THEN ${sourceQuality}")
s = change(s, "  return `WITH devices_view AS (",
           "  const { joins, product, nova } = identitySql(layout.tables, appCases);\n  return `WITH devices_view AS (")
s = change(s, "layout.nova ?", "layout.tables.has('novatube4k_devices') ?")
s = change(s, "${novaJoin}", "${joins}")
s = s[:s.index('      CASE WHEN ${nova} THEN')] + '      ${product}' + s[s.index(' AS app_name\n'):]
items[name] = s.encode()
items["observatory_identity.js"] = Path(__file__).with_name("observatory_identity.js").read_bytes()
# La présence du lecteur et les contrôles de licence sont deux signaux
# différents. Protéger la mesure fraîche sans repousser sa date.
device = items["novatube4k.js"].decode()
items["novatube4k.js"] = change(device, "slice(0, 8), now, '');",
                              "slice(0, 8), now, '', null, now - 90_000);").encode()
bundle = items["atlas-live.js"].decode()
bundle = change(bundle, 'async function recordPresence(env, mac, ip, country, now, channel) {',
                'async function recordPresence(env, mac, ip, country, now, channel, quality, preserveSince = 0) {')
bundle = change(bundle, 'last_seen = excluded.last_seen, channel = excluded.channel"',
                """last_seen = excluded.last_seen, channel = excluded.channel WHERE presence.last_seen IS NULL OR (presence.last_seen <= excluded.last_seen AND (? = 0 OR COALESCE(presence.channel,'') = '' OR presence.last_seen <= ?))" """.rstrip())
bundle = change(bundle, ').bind(mac, ip, country, now, chan).run();',
                ').bind(mac, ip, country, now, chan, preserveSince, preserveSince).run();')
items["atlas-live.js"] = bundle.encode()

args.destination.mkdir(mode=0o700, exist_ok=False)
for filename, data in items.items():
    (args.destination / filename).write_bytes(data)
