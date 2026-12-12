#!/usr/bin/env python3
"""Prépare seulement le natif du candidat Emotion déjà assemblé.

Aucun nom, package, clé, configuration Gradle ou source d'une autre application
n'est changé. Les deux canaux sont propres à ce répertoire de préparation.
"""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1]).resolve()
gradle = root / 'android/app/build.gradle.kts'
gradle_text = gradle.read_text()
assert 'applicationId = "com.manzilionellm.tvking.emotionreview3"' in gradle_text, 'Package Emotion de revue attendu ; aucune identité Play n’est inventée.'

# Le secours de lecture du verrou hérité est limité à review2. Sur review3,
# un délai du plugin SharedPreferences le rendait donc injoignable. On ne
# change que ce garde, dans les deux copies propres à cet assemblage Emotion.
# Vérifier les points exacts AVANT toute écriture : aucune adaptation aveugle
# si l'overlay historique ou le canal ont changé depuis la recette auditée.
startup_anchor = (
    '        if (packageName == "com.manzilionellm.tvking.emotionreview2") {\n'
    '            MethodChannel(messenger, "emotiontv/review-startup").setMethodCallHandler { call, result ->'
)
startup_replacement = startup_anchor.replace('emotionreview2', 'emotionreview3')
startup_paths = [root / 'android_overlay/google_cast/MainActivity.kt']
startup_paths.extend((root / 'android/app/src/main/kotlin').rglob('MainActivity.kt'))
assert len(startup_paths) >= 2, 'Appliquer l’overlay Android historique avant le secours de verrou.'
startup_sources = []
for path in startup_paths:
    original = path.read_text()
    assert original.count(startup_anchor) == 1, f'Garde du secours de verrou différent : {path.name}'
    assert original.count('"emotiontv/review-startup"') == 1, f'Canal de verrou ambigu : {path.name}'
    startup_sources.append((path, original.replace(startup_anchor, startup_replacement, 1)))

plugin = root / 'packages/tvking_device/android/src/main/kotlin/com/manzilionellm/tvking_device/TvkingDevicePlugin.kt'
source = plugin.read_text()
if 'emotionAtlasChannel' in source:
    raise SystemExit('La préparation native Atlas a déjà été appliquée.')

source = source.replace(
    '    private var appContext: Context? = null',
    '    private var emotionAtlasChannel: MethodChannel? = null\n'
    '    private var appContext: Context? = null',
    1,
)
anchor = '        schedulerChannel?.setMethodCallHandler(ScheduledRecordingBridge(binding.applicationContext))'
assert anchor in source
source = source.replace(anchor, anchor + '''
        // Canal propre à l'APK d'essai : aucun handler Cast n'est remplacé.
        emotionAtlasChannel = MethodChannel(
            binding.binaryMessenger, "com.manzilionellm.tvking/emotion_atlas",
        )
        emotionAtlasChannel?.setMethodCallHandler { call, result ->
            when (call.method) {
                "getInstallationSecret" -> {
                    try {
                        result.success(emotionAtlasInstallationSecret())
                    } catch (_: Exception) {
                        // Aucun détail crypto ni secret dans les logs/erreurs.
                        result.error("secure_storage_unavailable", "Stockage sécurisé indisponible", null)
                    }
                }
                "isTelevision" -> result.success(
                    binding.applicationContext.packageManager.hasSystemFeature(
                        android.content.pm.PackageManager.FEATURE_LEANBACK,
                    ) || binding.applicationContext.packageManager.hasSystemFeature(
                        "android.hardware.type.television",
                    ),
                )
                else -> result.notImplemented()
            }
        }
''', 1)
source = source.replace(
    '        appContext = null',
    '        emotionAtlasChannel?.setMethodCallHandler(null)\n'
    '        emotionAtlasChannel = null\n'
    '        appContext = null',
    1,
)
anchor = '    private val keyAlias = "tvking.cred.kek.v1"'
assert anchor in source
source = source.replace(anchor, '''    /**
     * Preuve d'installation distincte de l'alias affiché et de la clé de
     * chiffrement. Réutilise les primitives Keystore déjà présentes. Le secret
     * ne quitte le stockage interne qu'en mémoire pour authentifier l'app.
     * En cas de corruption, on échoue : jamais de rotation silencieuse qui
     * usurperait une autre installation ni de repli ANDROID_ID/en clair.
     */
    @Synchronized
    private fun emotionAtlasInstallationSecret(): String {
        check(Build.VERSION.SDK_INT >= Build.VERSION_CODES.M)
        val prefs = securePrefs()
        val field = "emotion_atlas_secret_wrapped_v1"
        val wrapped = prefs.getString(field, null)
        val secret = if (wrapped != null) {
            kekUnwrap(wrapped).also { check(it.size == 32) }
        } else {
            ByteArray(32).also { bytes ->
                SecureRandom().nextBytes(bytes)
                // commit avant de répondre : un arrêt immédiat ne perd pas
                // la preuve déjà envoyée au serveur.
                check(prefs.edit().putString(field, kekWrap(bytes)).commit())
            }
        }
        return secret.joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }

''' + anchor, 1)
plugin.write_text(source)
for path, prepared in startup_sources:
    path.write_text(prepared)

manifest = root / 'android/app/src/main/AndroidManifest.xml'
text = manifest.read_text()
assert 'android:allowBackup="false"' in text
assert re.search(r'android:label="Emotion TV[^"]*"', text), 'Identité Emotion attendue.'
text = text.replace(
    'android:allowBackup="false"',
    'android:allowBackup="false" android:fullBackupContent="@xml/emotion_atlas_backup" '
    'android:dataExtractionRules="@xml/emotion_atlas_extraction"',
    1,
)
manifest.write_text(text)
xml = root / 'android/app/src/main/res/xml'
xml.mkdir(parents=True, exist_ok=True)
domains = ['root', 'file', 'database', 'sharedpref', 'external', 'device_root', 'device_file', 'device_database', 'device_sharedpref']
exclusions = '\n'.join(f'        <exclude domain="{domain}" path="." />' for domain in domains)
(xml / 'emotion_atlas_backup.xml').write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n<full-backup-content>\n' + exclusions + '\n</full-backup-content>\n'
)
(xml / 'emotion_atlas_extraction.xml').write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n<data-extraction-rules>\n'
    '    <cloud-backup disableIfNoEncryptionCapabilities="true">\n' + exclusions + '\n    </cloud-backup>\n'
    '    <device-transfer>\n' + exclusions + '\n    </device-transfer>\n</data-extraction-rules>\n'
)


# Le Cast reste indisponible : aucun récepteur réel n'a encore été validé.
# Ce bridge ne lit jamais call.arguments, n'initialise aucun SDK, n'ouvre
# aucun réseau et n'écrit aucun log. Une ancienne surface Dart ne peut donc
# lui faire journaliser ou transmettre une URL de média.
stub = (Path(__file__).parent / 'GoogleCastApi.disabled.kt').read_text()
paths = [root / 'android_overlay/google_cast/GoogleCastApi.kt']
paths.extend((root / 'android/app/src/main/kotlin').rglob('GoogleCastApi.kt'))
assert len(paths) >= 2, 'Appliquer l’overlay Android historique avant ce garde.'
for path in paths:
    old = path.read_text()
    package = re.search(r'^package ([^;\s]+)', old, re.M)
    assert package, f'Package Kotlin introuvable : {path.name}'
    path.write_text(stub.replace('package emotion.consolidation.placeholder', 'package ' + package.group(1)))
assert gradle.read_text() == gradle_text, 'La préparation ne doit pas changer Gradle.'
print('Secours de verrou review3, canal Atlas sécurisé et Cast indisponible appliqués ; identité et signature inchangées.')
