#!/usr/bin/env python3
"""Conserve l'APK universel du bundle validé, avec sa même clé officielle.

Ce script ne compile ni ne publie rien. Les mots de passe de key.properties
restent en mémoire et ne sont transmis qu'à l'environnement enfant d'apksigner.
Les sorties des outils sont capturées : une erreur ne doit pas les divulguer.
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

from prepare import PACKAGES


class DeliveryError(Exception):
    """Message de livraison public, sans sortie brute ni contenu de clé."""


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def _property_value(value):
    # Gradle utilise Properties.load(InputStream) : ISO-8859-1 et échappements
    # Java, pas les règles de shell. Ne jamais « source » key.properties.
    result = []
    index = 0
    while index < len(value):
        char = value[index]
        index += 1
        if char == '\\':
            if index == len(value):
                raise DeliveryError('Continuation de propriété inattendue.')
            char = value[index]
            index += 1
            if char == 'u':
                code = value[index:index + 4]
                if not re.fullmatch('[0-9a-fA-F]{4}', code):
                    raise DeliveryError('Échappement de propriété invalide.')
                char = chr(int(code, 16))
                index += 4
            else:
                char = {'t': '\t', 'r': '\r', 'n': '\n', 'f': '\f'}.get(char, char)
        result.append(char)
    return ''.join(result)


def signing_properties(path):
    # Format exact écrit par l'étape de signature existante. Refuser les
    # doublons et les lignes ambiguës plutôt que choisir une autre identité.
    fields = {}
    required = {'storeFile', 'storePassword', 'keyAlias', 'keyPassword'}
    for raw in path.read_bytes().decode('iso-8859-1').split('\n'):
        line = raw.rstrip('\r').lstrip(' \t\f')
        if not line or line.startswith(('#', '!')):
            continue
        key, separator, value = line.partition('=')
        if not separator or key not in required or key in fields:
            raise DeliveryError('Propriétés de signature inattendues.')
        fields[key] = _property_value(value.lstrip(' \t\f'))
    if fields.keys() != required or any(not value for value in fields.values()):
        raise DeliveryError('Propriétés de signature incomplètes.')
    if any('\x00' in value for value in fields.values()):
        raise DeliveryError('Propriétés de signature invalides.')
    # file(sf) est relatif au module android/app dans le Gradle existant.
    keystore = path.parent / 'app' / fields['storeFile']
    if not keystore.is_file():
        raise DeliveryError('Fichier de signature attendu absent.')
    fields['storeFile'] = str(keystore.resolve())
    return fields


def run_tool(arguments, *, env=None):
    try:
        result = subprocess.run(
            [str(value) for value in arguments], env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding='utf-8',
            errors='replace', timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise DeliveryError('Outil Android indisponible ou délai dépassé.') from None
    if result.returncode:
        # apksigner peut inclure un détail de keystore dans stderr. Seul le
        # statut compte ici ; ni stdout, ni stderr, ni la commande ne sont logués.
        raise DeliveryError('Un contrôle Android ou la signature a échoué.')
    return result.stdout


def read_provenance(bundle, environment):
    report = json.loads(bundle.with_suffix('.json').read_text(encoding='utf-8'))
    edition = environment.get('ZUNO_EDITION')
    version_code = environment.get('PLAY_VERSION_CODE', '')
    version_name = environment.get('PLAY_VERSION_NAME', '')
    source_sha = environment.get('SOURCE_SHA', '')
    if (edition not in PACKAGES or not version_code.isdecimal() or
            not re.fullmatch(r'[1-9][0-9]*(?:\.[0-9]+){0,2}', version_name) or
            not re.fullmatch('[0-9a-f]{40}', source_sha)):
        raise DeliveryError('Métadonnées de construction absentes ou invalides.')
    expected = {
        'edition': edition, 'package': PACKAGES[edition],
        'version_code': int(version_code), 'version_name': version_name,
        'source_sha': source_sha, 'min_sdk': 24, 'file': bundle.name,
        'sha256': digest(bundle),
    }
    if (not isinstance(report, dict) or
            any(report.get(key) != value for key, value in expected.items()) or
            bundle.name != f'ZUNO-{edition}-{version_name}.aab'):
        raise DeliveryError('La provenance ne correspond pas au bundle validé.')
    return report


def native_libraries(path, *, bundle=False):
    prefix = 'base/lib/' if bundle else 'lib/'
    libraries = {}
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            if (not name.startswith(prefix) or not name.endswith('.so') or
                    len(name[len(prefix):].split('/')) != 2):
                continue
            relative = name[len(prefix):]
            if relative in libraries:
                raise DeliveryError('Bibliothèque native dupliquée.')
            checksum = hashlib.sha256()
            with archive.open(entry) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    checksum.update(chunk)
            libraries[relative] = checksum.hexdigest()
    abis = {name.split('/')[0] for name in libraries}
    if not abis or any(f'{abi}/{library}' not in libraries
                       for abi in abis for library in ('libapp.so', 'libflutter.so')):
        raise DeliveryError('Bibliothèques Flutter incomplètes.')
    return dict(sorted(libraries.items()))


def verify_apk(apk, tools, report, libraries):
    badging = run_tool([tools / 'aapt', 'dump', 'badging', apk])
    package_line = next((line for line in badging.splitlines()
                         if line.startswith('package: ')), '')
    fields = dict(re.findall(r"([A-Za-z]+)='([^']*)'", package_line))
    min_sdk = re.search(r"^sdkVersion:'([0-9]+)'$", badging, re.MULTILINE)
    target_sdk = re.search(r"^targetSdkVersion:'([0-9]+)'$", badging, re.MULTILINE)
    if (fields.get('name') != report['package'] or
            fields.get('versionCode') != str(report['version_code']) or
            fields.get('versionName') != report['version_name'] or
            min_sdk is None or int(min_sdk[1]) != report['min_sdk'] or
            target_sdk is None or int(target_sdk[1]) < 36 or
            re.search(r'^application-debuggable(?:\s|$)', badging, re.MULTILINE)):
        raise DeliveryError('Identité, SDK ou mode release de l’APK incorrect.')
    # Comparaison des octets décompressés : le code Dart compilé (libapp.so),
    # Flutter et tous les plugins natifs doivent venir du bundle déjà contrôlé.
    if native_libraries(apk) != libraries:
        raise DeliveryError('Les bibliothèques ou architectures APK et AAB diffèrent.')


def verify_signing_certificate(output, expected_cert, tools):
    # Depuis build-tools 37, « Signer #1 » est devenu « V3.0 Signer: ».
    # L'identité vient du certificat DER exporté par apksigner, jamais de ce
    # libellé humain. Son succès est déjà imposé par run_tool ; on exige aussi
    # un signataire déclaré, un seul PEM complet et l'empreinte officielle.
    counts = re.findall(r'^Number of signers: ([0-9]+)\r?$', output, re.MULTILINE)
    begin = r'^[ \t]*-----BEGIN CERTIFICATE-----[ \t]*\r?$'
    end = r'^[ \t]*-----END CERTIFICATE-----[ \t]*\r?$'
    blocks = re.findall(begin + r'\n(.*?)' + end, output, re.MULTILINE | re.DOTALL)
    begins = len(re.findall(begin, output, re.MULTILINE))
    ends = len(re.findall(end, output, re.MULTILINE))
    hashes = []
    invalid = False
    for block in blocks:
        try:
            der = base64.b64decode(re.sub(r'\s+', '', block), validate=True)
            if not der:
                raise ValueError()
            hashes.append(hashlib.sha256(der).hexdigest())
        except (ValueError, binascii.Error):
            invalid = True
    if (counts != ['1'] or begins != 1 or ends != 1 or len(blocks) != 1 or
            invalid or hashes != [expected_cert]):
        # Diagnostic public et borné : pas de DN, PEM, sortie brute, commande
        # ni chemin de clé. Le nom de dossier SDK suffit à distinguer 36/37
        # (apksigner version annonce 0.9 pour les deux).
        sdk = tools.name if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-rc[0-9]+)?', tools.name) else 'inconnue'
        declared = ','.join(counts[:2]) or 'inconnu'
        observed = ','.join(hashes[:2]) or 'indisponible'
        raise DeliveryError(
            'L’APK ne porte pas l’unique certificat officiel attendu '
            f'(build-tools={sdk}; signataires={declared}; PEM={len(blocks)}; SHA-256={observed}).'
        )


def sign_universal(apk, bundle, tools, properties, environment):
    expected_cert = environment.get('EXPECTED_CERT', '')
    if (environment.get('SIGNING') != 'release' or
            not re.fullmatch('[0-9a-f]{64}', expected_cert)):
        raise DeliveryError('Signature officielle et certificat attendu requis.')
    report = read_provenance(bundle, environment)
    libraries = native_libraries(bundle, bundle=True)
    abis = sorted({name.split('/')[0] for name in libraries})
    verify_apk(apk, tools, report, libraries)
    settings = signing_properties(properties)
    output = bundle.with_suffix('.apk')
    # Rien n'entre dans l'artefact final avant validation de la signature et
    # de l'identité. Le temporaire est supprimé, même lorsque l'outil échoue.
    with tempfile.TemporaryDirectory(prefix='.zuno-apk-', dir=bundle.parent) as staging:
        signed = Path(staging) / output.name
        signing_env = dict(environment)
        signing_env['ZUNO_APK_STORE_PASSWORD'] = settings['storePassword']
        signing_env['ZUNO_APK_KEY_PASSWORD'] = settings['keyPassword']
        try:
            run_tool([
                tools / 'apksigner', 'sign', '--ks', settings['storeFile'],
                '--ks-key-alias', settings['keyAlias'],
                '--ks-pass', 'env:ZUNO_APK_STORE_PASSWORD',
                '--key-pass', 'env:ZUNO_APK_KEY_PASSWORD',
                '--debuggable-apk-permitted', 'false',
                '--alignment-preserved', 'true', '--v4-signing-enabled', 'false',
                '--out', signed, apk,
            ], env=signing_env)
        finally:
            signing_env.pop('ZUNO_APK_STORE_PASSWORD', None)
            signing_env.pop('ZUNO_APK_KEY_PASSWORD', None)
            settings.clear()
        certificate = run_tool([
            tools / 'apksigner', 'verify', '--verbose', '--print-certs',
            '--print-certs-pem', signed,
        ])
        verify_signing_certificate(certificate, expected_cert, tools)
        verify_apk(signed, tools, report, libraries)
        checksum = digest(signed)
        provenance = {
            **report, 'file': output.name, 'sha256': checksum,
            'artifact_type': 'universal-apk', 'abis': abis,
            'native_libraries_sha256': libraries,
            'signing_certificate_sha256': expected_cert,
            'bundle_file': bundle.name, 'bundle_sha256': report['sha256'],
        }
        public_json = signed.with_suffix('.apk.json')
        public_json.write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')
        public_hash = signed.with_suffix('.apk.sha256')
        public_hash.write_text(f'{checksum}  {output.name}\n', encoding='ascii')
        signed.replace(output)
        public_json.replace(output.with_suffix('.apk.json'))
        public_hash.replace(output.with_suffix('.apk.sha256'))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--build-tools', type=Path, required=True)
    parser.add_argument('--properties', type=Path, default=Path('android/key.properties'))
    args = parser.parse_args()
    try:
        output = sign_universal(args.apk, args.bundle, args.build_tools,
                                args.properties, os.environ)
    except DeliveryError as error:
        parser.exit(1, f'Livraison APK refusée : {error}\n')
    except (OSError, ValueError, zipfile.BadZipFile):
        # Ni les chemins de clé ni les données lues ne remontent dans un traceback.
        parser.exit(1, 'Livraison APK refusée : fichiers de construction invalides.\n')
    print(f'APK officiel vérifié : {output.name} (SHA-256 et provenance conservés).')


if __name__ == '__main__':
    main()
