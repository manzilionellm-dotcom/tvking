#!/usr/bin/env python3
"""Vérifie LOAD et GNU_RELRO des ELF 64 bits, sans prétendre les exécuter."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

PAGE_SIZE = 16384
REFERENCE = 'https://developer.android.com/guide/practices/page-sizes'


def program_headers(output: str) -> list[dict]:
    """Lit le format large de GNU/LLVM readelf, y compris les flags « R E »."""
    headers = []
    for line in output.splitlines():
        fields = line.split()
        if not fields or fields[0] not in ('LOAD', 'GNU_RELRO'):
            continue
        if len(fields) < 8 or not all(re.fullmatch(r'0x[0-9a-fA-F]+', value)
                                      for value in fields[1:6] + fields[-1:]):
            raise ValueError('En-tête ELF illisible : ' + fields[0])
        headers.append({
            'type': fields[0], 'offset': int(fields[1], 16),
            'vaddr': int(fields[2], 16), 'filesz': int(fields[4], 16),
            'memsz': int(fields[5], 16), 'flags': ''.join(fields[6:-1]),
            'alignment': int(fields[-1], 16),
        })
    if not any(header['type'] == 'LOAD' for header in headers):
        raise ValueError('Aucun segment LOAD dans la bibliothèque ELF')
    return headers


def evaluate_headers(headers: list[dict]) -> dict:
    """Applique séparément les conditions LOAD et RELRO publiées par Android."""
    loads = [header for header in headers if header['type'] == 'LOAD']
    relros = [header for header in headers if header['type'] == 'GNU_RELRO']
    load_ok = bool(loads) and all(header['alignment'] >= PAGE_SIZE for header in loads)
    checked_relros = []
    for relro in relros:
        end = relro['vaddr'] + relro['memsz']
        containing = [load for load in loads
                      if load['vaddr'] <= relro['vaddr'] < load['vaddr'] + load['memsz']]
        following = [load for load in containing
                     if 'W' in load['flags'] and load['vaddr'] + load['memsz'] > end]
        aligned = end % PAGE_SIZE == 0
        # Un RELRO non aligné est sûr s'il termine son LOAD : il ne reste
        # aucune donnée modifiable qui partagerait sa dernière page protégée.
        no_following = bool(containing) and not following
        compliant = aligned or no_following
        checked_relros.append({
            **relro, 'endAddress': end, 'end16kAligned': aligned,
            'followingWritableLoadCount': len(following),
            'compliant': compliant,
            'reason': ('aligned_end' if aligned else
                       'no_following_writable_data' if no_following else
                       'unaligned_end_followed_by_writable_data' if following else
                       'containing_load_not_found'),
        })
    relro_ok = all(relro['compliant'] for relro in checked_relros)
    return {
        'loadSegments': loads, 'loadAlignment16k': load_ok,
        'relroSegments': checked_relros, 'relro16kCompatible': relro_ok,
        'relroStatus': 'absent' if not relros else 'checked',
        'compliant': load_ok and relro_ok,
    }


def verify_apk_native_alignment(apk: Path, readelf: str = 'readelf') -> dict:
    """Extrait une bibliothèque à la fois dans /tmp ; l'APK reste inchangé."""
    executable = shutil.which(readelf)
    if not executable:
        raise RuntimeError('readelf introuvable ; conformité ELF non établie')
    environment = {**os.environ, 'LC_ALL': 'C'}
    version = subprocess.check_output([executable, '--version'], text=True, env=environment).splitlines()[0]
    checked = []
    skipped = []
    errors = []
    with apk.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    with zipfile.ZipFile(apk) as archive, tempfile.TemporaryDirectory(prefix='emotion-elf-') as name:
        native_entries = sorted(info for info in archive.namelist()
                                if info.startswith('lib/') and info.endswith('.so'))
        if len(native_entries) != len(set(native_entries)):
            raise ValueError('Bibliothèques dupliquées dans l’APK')
        for entry in native_entries:
            with archive.open(entry) as source:
                ident = source.read(5)
            if ident[:4] != b'\x7fELF':
                errors.append({'library': entry, 'error': 'Bibliothèque sans en-tête ELF'})
                continue
            abi = entry.split('/')[1]
            if ident[4] != 2:
                if ident[4] == 1 and abi not in ('arm64-v8a', 'x86_64'):
                    skipped.append(entry)
                else:
                    errors.append({'library': entry, 'error': 'Classe ELF incompatible avec l’ABI 64 bits'})
                continue
            extracted = Path(name) / 'library.so'
            library_digest = hashlib.sha256()
            with archive.open(entry) as source, extracted.open('wb') as target:
                while block := source.read(1024 * 1024):
                    target.write(block)
                    library_digest.update(block)
            try:
                result = subprocess.run([executable, '-W', '-l', str(extracted)],
                                        capture_output=True, text=True, env=environment, timeout=60)
                if result.returncode:
                    raise ValueError('readelf a refusé la bibliothèque')
                checked.append({'library': entry, 'abi': abi, 'elfClass': 64,
                                'sha256': library_digest.hexdigest(),
                                **evaluate_headers(program_headers(result.stdout))})
            except (ValueError, subprocess.TimeoutExpired) as error:
                errors.append({'library': entry, 'error': str(error)})
    failures = [item['library'] for item in checked if not item['compliant']]
    return {
        'scope': 'Static ELF program-header inspection only; no Android runtime or Play validation',
        'reference': REFERENCE, 'pageSizeBytes': PAGE_SIZE,
        'apk': apk.name, 'apkBytes': apk.stat().st_size, 'apkSha256': digest,
        'checkerSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'readelfVersion': version, 'checked64BitLibraries': len(checked),
        'skipped32BitLibraries': skipped, 'libraries': checked,
        'failures': failures, 'errors': errors,
        'elf64Bit16kAlignment': bool(checked) and not failures and not errors,
        'runtime16kPageSizeTested': False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--readelf', default='readelf')
    args = parser.parse_args()
    result = verify_apk_native_alignment(args.apk, args.readelf)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in (
        'apkSha256', 'checked64BitLibraries', 'elf64Bit16kAlignment',
        'failures', 'errors', 'runtime16kPageSizeTested', 'checkerSha256')}))
    if not result['elf64Bit16kAlignment']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
