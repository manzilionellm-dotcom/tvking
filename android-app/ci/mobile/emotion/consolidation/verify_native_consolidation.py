#!/usr/bin/env python3
"""Contrôle de la préparation sur une copie minimale d'un vrai arbre Android.

Ce contrôle protège le package/Gradle et vérifie que le bridge média hérité
est entièrement retiré. Ce n'est pas un test de lecture ni de récepteur.
"""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).resolve()
script = Path(__file__).with_name('prepare-native-consolidation.py')
plugin_rel = Path('packages/tvking_device/android/src/main/kotlin/com/manzilionellm/tvking_device/TvkingDevicePlugin.kt')
base = [Path('android/app/build.gradle.kts'), Path('android/app/src/main/AndroidManifest.xml'), plugin_rel]
bridges = [Path('android_overlay/google_cast/GoogleCastApi.kt')]
bridges += [p.relative_to(source) for p in (source / 'android/app/src/main/kotlin').rglob('GoogleCastApi.kt')]
assert len(bridges) >= 2, 'Arbre natif assemblé requis.'
marker = 'EMOTION_NATIVE_SYNTHETIC_9C41'
with tempfile.TemporaryDirectory(prefix='emotion-native-guard-') as name:
    temp = Path(name)
    for rel in base + bridges:
        dst = temp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, dst)
    # Le témoin ressemble à une ancienne trace HLS/TS contenant un identifiant.
    for rel in bridges:
        with (temp / rel).open('a') as f:
            f.write('\n// http://fiction:fiction@127.0.0.1/' + marker + '/stream.m3u8\n')
            f.write('// http://fiction:fiction@127.0.0.1/' + marker + '/stream.ts\n')
    gradle_before = (temp / base[0]).read_bytes()
    label_before = re.findall(r'android:label="[^"]*"', (temp / base[1]).read_text())
    result = subprocess.run([sys.executable, str(script), str(temp)], check=True, capture_output=True, text=True)
    assert (temp / base[0]).read_bytes() == gradle_before
    assert re.findall(r'android:label="[^"]*"', (temp / base[1]).read_text()) == label_before
    for rel in bridges:
        final = (temp / rel).read_text()
        assert marker not in final and 'http://' not in final
        assert 'call.arguments' not in final
        assert 'android.util.Log' not in final and 'Log.' not in final
        assert 'CastContext' not in final and 'RemoteMediaClient' not in final
        assert 'CAST_UNAVAILABLE' in final and 'result.success(false)' in final
    plugin = (temp / plugin_rel).read_text()
    assert 'emotionAtlasInstallationSecret' in plugin and 'SecureRandom().nextBytes(bytes)' in plugin
    assert 'kekWrap(bytes)' in plugin and 'kekUnwrap(wrapped)' in plugin
    assert 'emotion_atlas_backup' in (temp / base[1]).read_text()
    print(json.dumps({
        'scope': 'native source preparation only; no receiver or Android execution',
        'gradle_unchanged': True, 'labels_unchanged': True,
        'native_bridges_without_media_arguments_or_logs': len(bridges),
        'synthetic_hls_ts_marker_removed': True,
        'secure_installation_channel_present': True,
    }, ensure_ascii=False))
