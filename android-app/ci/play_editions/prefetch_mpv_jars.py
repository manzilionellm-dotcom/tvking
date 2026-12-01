"""Seed the existing media_kit Gradle cache for the official ZUNO handset build."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from http.client import HTTPException
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

PACKAGE = 'media_kit_libs_android_video'
PLUGIN_VERSION = '1.3.8'
TAG = 'v1.1.7'
REPO = 'media-kit/libmpv-android-video-build'
# GitHub's published SHA-256 for each asset of this exact release.
ASSETS = {
    'arm64-v8a': (300465119, '4363dfa5d3d415b91c1f16f6fb90c3fe59a77dfd3f9b824d2b24b492d6b09df9'),
    'armeabi-v7a': (300465118, '8ead114fc5a43348d89dc0eb8f41823e549b15115c29f73ee26973f973620995'),
    'x86_64': (300465116, '90268cd15f0766e07fb8e427388c621161177c9eb343c544f327bd63232bb236'),
    'x86': (300465120, '94c13cb6188b774710e5e487afff6e500c4af504df74b2494d7b12cf9be8a66a'),
}


def active_plugin(app):
    config = app / '.dart_tool/package_config.json'
    packages = json.loads(config.read_text())['packages']
    item = next((p for p in packages if p['name'] == PACKAGE), None)
    if item is None:
        return False
    uri = urlparse(urljoin(config.as_uri(), item['rootUri']))
    if uri.scheme != 'file':
        return False
    plugin = Path(unquote(uri.path))
    version = re.search(r'^version:\s*(\S+)\s*$', (plugin / 'pubspec.yaml').read_text(), re.M)
    return version is not None and version.group(1) == PLUGIN_VERSION


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def populate(build_dir, abi, asset_id, expected):
    jar = f'default-{abi}.jar'
    dest = build_dir / jar
    if dest.is_file() and sha256(dest) == expected:
        print(f'{jar}: cache verified')
        return
    api = f'https://api.github.com/repos/{REPO}/releases/assets/{asset_id}'
    release = f'https://github.com/{REPO}/releases/download/{TAG}/{jar}'
    for attempt, endpoint in enumerate((api, release, api, release), start=1):
        build_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build_dir, prefix='.download-') as staging:
            tmp = Path(staging) / jar
            # A unique public request avoids replaying a cached, expired redirect.
            url = f'{endpoint}?zuno_download={time.time_ns()}'
            req = Request(url, headers={'Accept': 'application/octet-stream', 'User-Agent': 'ZUNO-build'})
            try:
                with urlopen(req, timeout=45) as source, tmp.open('wb') as output:
                    shutil.copyfileobj(source, output)
                if sha256(tmp) != expected:
                    raise ValueError('SHA-256 mismatch')
                os.replace(tmp, dest)
                print(f'{jar}: verified {expected}')
                return
            except (OSError, HTTPException, ValueError) as error:
                # Never log release-asset redirect URLs or their transient query strings.
                reason = getattr(error, 'code', type(error).__name__)
                print(f'{jar}: attempt {attempt}/4 failed ({reason})', flush=True)
                if attempt == 4:
                    raise SystemExit(f'Could not obtain the verified {jar}') from None
        time.sleep(attempt)


def main():
    app = Path.cwd().resolve()
    if not active_plugin(app):
        print(f'{PACKAGE} {PLUGIN_VERSION} is not selected, using the installed plugin build.')
        return
    # android/build.gradle.kts puts every Gradle subproject under app/build/<name>.
    cache = app / 'build' / PACKAGE / TAG
    for abi, (asset_id, expected) in ASSETS.items():
        populate(cache, abi, asset_id, expected)


if __name__ == '__main__':
    main()
