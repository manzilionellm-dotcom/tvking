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
activities = [Path('android_overlay/google_cast/MainActivity.kt')]
activities += [p.relative_to(source) for p in (source / 'android/app/src/main/kotlin').rglob('MainActivity.kt')]
assert len(activities) >= 2, 'Activités natives assemblées requises.'
startup_old = (
    '        if (packageName == "com.manzilionellm.tvking.emotionreview2") {\n'
    '            MethodChannel(messenger, "emotiontv/review-startup").setMethodCallHandler { call, result ->'
)
startup_expected = startup_old.replace('emotionreview2', 'emotionreview3')
marker = 'EMOTION_NATIVE_SYNTHETIC_9C41'
with tempfile.TemporaryDirectory(prefix='emotion-native-guard-') as name:
    temp = Path(name)
    for rel in base + bridges + activities:
        dst = temp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, dst)
    # Une version inconnue du garde doit arrêter la préparation, avant que
    # l'Atlas, le manifeste ou une autre activité ne soient écrits.
    changed = temp / activities[-1]
    known_source = changed.read_text()
    assert known_source.count(startup_old) == 1
    changed.write_text(known_source.replace(startup_old, startup_old.replace('emotionreview2', 'unexpected'), 1))
    unchanged = {rel: (temp / rel).read_bytes() for rel in base + bridges + activities}
    rejected = subprocess.run([sys.executable, str(script), str(temp)], capture_output=True, text=True)
    assert rejected.returncode != 0 and 'Garde du secours de verrou différent' in rejected.stderr
    assert all((temp / rel).read_bytes() == before for rel, before in unchanged.items())
    changed.write_text(known_source)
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
    for rel in activities:
        final = (temp / rel).read_text()
        assert final.count(startup_expected) == 1 and startup_old not in final
        assert final.count('"emotiontv/review-startup"') == 1
        assert 'call.method != "readLockOnOpen"' in final
        assert 'prefs.getBoolean("flutter.security.lock_on_open", false)' in final
        original = (source / rel).read_text()
        assert final == original.replace(startup_old, startup_expected, 1)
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
        'lock_fallback_guard_matches_review3': len(activities),
        'unexpected_lock_guard_rejected_before_writes': True,
    }, ensure_ascii=False))
