"""Intègre les routes source au module Atlas réellement déployé, sans rebundler."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

BASE_SHA256 = '05b33866ad16cf2302dc896fddc9a3cd39421f5af428cf3978c9929a4fccb96c'
HERE = Path(__file__).resolve().parent


def route_block(filename, start, end):
    source = (HERE / filename).read_text()
    return source[source.index(start):source.index(end, source.index(start))]


def build(original):
    if sha256(original).hexdigest() != BASE_SHA256:
        raise ValueError('La version Atlas a changé. Vérifier le nouveau code avant intégration.')
    source = original.decode()
    admin = route_block('api_v1.js', "  if (parts.length === 2 && parts[0] === 'zuno-mobile'", "  if (parts[0] === 'pricing')")
    public = route_block('worker.js', "    if (segments[0] === 'api' && segments[1] === 'zuno-mobile'", "    if (segments[0] === 'api' && segments[1] === 'pricing'")
    for anchor, addition in [
        ('  if (parts[0] === "pricing")', admin),
        ('  if (segments[0] === "api" && segments[1] === "pricing"', public.replace('ensureAppConfigTable(env)', 'ensureAppConfigTable2(env)')),
    ]:
        if source.count(anchor) != 1:
            raise ValueError('Point d’intégration ambigu dans Atlas')
        source = source.replace(anchor, addition + anchor, 1)
    imports = ('import { CommerceError, commerceBody, readMobileCommerce, verifyMobilePurchase, '
               'fetchMobilePrices, saveMobileMode, saveMobilePrice } from "./zuno_mobile_commerce.js";\n')
    return (imports + source).encode()


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('original', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    args.destination.write_bytes(build(args.original.read_bytes()))
