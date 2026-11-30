"""Contrats de mise à jour et compatibilité du paquet Play existant."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from prepare import (A, APP, CAST_KEY, CAST_SERVICE, EDITION_KEY, PACKAGES, T,
                     edition_manifest, load_module, version_for)
from verify import verify_manifest


class EditionTests(unittest.TestCase):
    def source(self, edition):
        patcher = load_module('manifest_test', APP / 'ci/tv/patch_manifest.py')
        original = (APP / 'android/app/src/main/AndroidManifest.xml').read_text()
        return edition_manifest(patcher.patch(original), edition)

    def merged(self, edition):
        # Le vrai manifeste fusionné sera ensuite contrôlé dans chaque AAB.
        root = ET.fromstring(self.source(edition))
        for parent in root.iter():
            for child in list(parent):
                if child.get(T + 'node') == 'remove':
                    parent.remove(child)
        root.set('package', PACKAGES[edition])
        code, name = version_for(edition)
        root.set(A + 'versionCode', str(code))
        root.set(A + 'versionName', name)
        sdk = root.find('uses-sdk')
        sdk.set(A + 'minSdkVersion', '24')
        sdk.set(A + 'targetSdkVersion', '36')
        if edition != 'tv':
            app = root.find('application')
            ET.SubElement(app, 'meta-data', {A + 'name': CAST_KEY, A + 'value': 'provider'})
            ET.SubElement(app, 'service', {A + 'name': CAST_SERVICE})
        return root

    def test_distinct_packages_and_version_sequences(self):
        self.assertNotEqual(PACKAGES['tv'], PACKAGES['mobile'])
        self.assertEqual(PACKAGES['tv'], 'com.sevenmotion.tv.seven_tv')
        self.assertEqual(version_for('mobile'), (1, '1.0.0'))
        self.assertGreater(version_for('tv')[0], 1)

    def test_launcher_and_pip_are_specific_to_each_edition(self):
        for edition in PACKAGES:
            root = self.merged(edition)
            report = verify_manifest(ET.tostring(root), edition)
            self.assertEqual(report['cast_sender'], edition != 'tv')
            self.assertEqual(report['picture_in_picture'], edition != 'tv')

    def test_auto_updates_existing_package_without_excluding_phone_or_tv(self):
        root = self.merged('auto')
        self.assertEqual(root.get('package'), 'com.sevenmotion.tv.seven_tv')
        self.assertEqual(version_for('auto'), version_for('tv'))
        features = {x.get(A + 'name'): x.get(A + 'required')
                    for x in root.findall('uses-feature')}
        self.assertEqual(features['android.software.leanback'], 'false')
        self.assertEqual(features['android.hardware.touchscreen'], 'false')
        report = verify_manifest(ET.tostring(root), 'auto')
        self.assertEqual(report['sender_device_scope'], 'handset-only')

    def test_auto_upgrades_the_officially_signed_117_test_release(self):
        # L’APK zuno-tv-test 117-test.621 utilise le paquet et la clé officiels.
        # Android compare son code interne, même si le nom « 120 » paraît supérieur.
        signed_test_code = 1794577504
        self.assertGreater(version_for('auto')[0], signed_test_code)

    def test_auto_cannot_silently_filter_out_existing_phone_installs(self):
        root = self.merged('auto')
        for feature in root.findall('uses-feature'):
            if feature.get(A + 'name') == 'android.software.leanback':
                feature.set(A + 'required', 'true')
        with self.assertRaises(AssertionError):
            verify_manifest(ET.tostring(root), 'auto')

    def test_mobile_has_no_tv_launcher(self):
        self.assertNotIn('LEANBACK_LAUNCHER', self.source('mobile'))
        self.assertIn('LEANBACK_LAUNCHER', self.source('tv'))

    def test_only_zuno_registers_single_video_share_receiver(self):
        component = 'com.example.tv_king.gallery.ReceiveVideoActivity'
        original = (APP / 'android/app/src/main/AndroidManifest.xml').read_text()
        self.assertNotIn(component, original)
        for edition in PACKAGES:
            raw = self.source(edition)
            # La préparation peut être relancée sans dupliquer l'activité ni le filtre.
            root = ET.fromstring(edition_manifest(raw, edition))
            receivers = [x for x in root.findall('application/activity') if x.get(A + 'name') == component]
            self.assertEqual(len(receivers), 1)
            receiver = receivers[0]
            self.assertEqual(receiver.get(A + 'exported'), 'true')
            intent, = receiver.findall('intent-filter')
            self.assertEqual([x.get(A + 'name') for x in intent.findall('action')],
                             ['android.intent.action.SEND'])
            self.assertEqual([x.get(A + 'name') for x in intent.findall('category')],
                             ['android.intent.category.DEFAULT'])
            self.assertEqual([x.get(A + 'mimeType') for x in intent.findall('data')], ['video/*'])
            self.assertFalse(any(x.get(A + 'name') in {
                'android.permission.MANAGE_EXTERNAL_STORAGE', 'android.permission.READ_MEDIA_VIDEO'
            } for x in root.findall('uses-permission')))

    def test_package_collision_is_rejected(self):
        root = self.merged('mobile')
        root.set('package', PACKAGES['tv'])
        with self.assertRaisesRegex(AssertionError, 'package'):
            verify_manifest(ET.tostring(root), 'mobile')

    def test_tv_with_cast_configuration_is_rejected(self):
        root = self.merged('tv')
        ET.SubElement(root.find('application'), 'meta-data', {A + 'name': CAST_KEY})
        with self.assertRaisesRegex(AssertionError, 'Cast'):
            verify_manifest(ET.tostring(root), 'tv')

    def test_mobile_without_sender_service_is_rejected(self):
        root = self.merged('mobile')
        app = root.find('application')
        app.remove(app.find('service'))
        with self.assertRaisesRegex(AssertionError, 'Cast'):
            verify_manifest(ET.tostring(root), 'mobile')

    def test_mismatched_native_edition_is_rejected(self):
        root = self.merged('tv')
        for item in root.find('application').findall('meta-data'):
            if item.get(A + 'name') == EDITION_KEY:
                item.set(A + 'value', 'mobile')
        with self.assertRaisesRegex(AssertionError, 'Édition'):
            verify_manifest(ET.tostring(root), 'tv')

    def test_unknown_edition_is_rejected(self):
        with self.assertRaises(ValueError):
            edition_manifest('<manifest/>', 'typo')


if __name__ == '__main__':
    unittest.main()
