"""Contrats de mise à jour et compatibilité du paquet Play existant."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from prepare import (A, APP, CAST_KEY, CAST_SERVICE, EDITION_KEY, PACKAGES,
                     RESTRICTED_RESIZABILITY, T, edition_manifest, load_module, version_for)
from verify import verify_dvr_bridge, verify_manifest
from io import BytesIO
import zipfile


class EditionTests(unittest.TestCase):
    def test_auto_requires_rec_bridge_per_abi(self):
        complete = b'recordingTap startRecording stopRecording zuno/dvr'
        def artifact(arm):
            output = BytesIO()
            with zipfile.ZipFile(output, 'w') as archive:
                archive.writestr('base/lib/x86_64/libapp.so', complete)
                archive.writestr('base/lib/arm64-v8a/libapp.so', arm)
            return output
        verify_dvr_bridge(artifact(complete))
        with self.assertRaisesRegex(AssertionError, 'recordingTap'):
            verify_dvr_bridge(artifact(complete.replace(b'recordingTap', b'')))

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
            ET.SubElement(app, 'service', {A + 'name': CAST_SERVICE, A + 'exported': 'false',
                                          A + 'foregroundServiceType': 'mediaPlayback'})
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

    def test_auto_updates_handset_124_without_losing_the_tv_launcher(self):
        root = self.merged('auto')
        app = root.find('application')
        self.assertGreater(version_for('auto')[0], 1794999783)
        self.assertEqual(root.get('package'), PACKAGES['handset'])
        self.assertIsNone(app.find('activity').get(A + 'screenOrientation'))
        self.assertTrue(app.get(A + 'banner'))
        self.assertEqual({c.get(A + 'name') for c in app.findall('activity/intent-filter/category')
                          if c.get(A + 'name', '').endswith('LAUNCHER')},
                         {'android.intent.category.LAUNCHER', 'android.intent.category.LEANBACK_LAUNCHER'})

    def test_auto_rejects_an_orientation_lock_or_a_missing_tv_banner(self):
        root = self.merged('auto')
        app = root.find('application')
        activity = app.find('activity')
        activity.set(A + 'screenOrientation', 'landscape')
        with self.assertRaisesRegex(AssertionError, 'Orientation'):
            verify_manifest(ET.tostring(root), 'auto')
        del activity.attrib[A + 'screenOrientation']
        prop = ET.SubElement(app, 'property', {A + 'name': RESTRICTED_RESIZABILITY, A + 'value': 'true'})
        with self.assertRaisesRegex(AssertionError, 'redimensionnement'):
            verify_manifest(ET.tostring(root), 'auto')
        app.remove(prop)
        del app.attrib[A + 'banner']
        with self.assertRaisesRegex(AssertionError, 'Bannière'):
            verify_manifest(ET.tostring(root), 'auto')

    def test_official_phone_and_auto_editions_upgrade_the_signed_116_build(self):
        # Run 44290318883, artefact 14421901870. Le manifeste de l'APK 116
        # signé le 18 novembre a un compteur supérieur aux premiers APK 120.
        signed_code = 1794999776
        for edition in ('auto', 'handset'):
            with self.subTest(edition=edition):
                self.assertGreater(version_for(edition)[0], signed_code)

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

    def test_handset_keeps_the_official_identity_and_native_mobile_capabilities(self):
        root = self.merged('handset')
        app = root.find('application')
        activity = app.find('activity')
        self.assertEqual(root.get('package'), 'com.sevenmotion.tv.seven_tv')
        auto_code, auto_name = version_for('auto')
        handset_code, handset_name = version_for('handset')
        self.assertGreater(handset_code, auto_code)
        # Les deux éditions du même package peuvent être livrées séparément.
        self.assertGreaterEqual(int(handset_name), int(auto_name))
        self.assertEqual(app.get(A + 'label'), 'ZUNO')
        metadata = {m.get(A + 'name'): m.get(A + 'value') for m in app.findall('meta-data')}
        self.assertEqual(metadata[EDITION_KEY], 'mobile')
        self.assertIsNone(activity.get(A + 'screenOrientation'))
        self.assertIsNone(app.get(A + 'banner'))
        self.assertEqual({c.get(A + 'name') for c in activity.findall('intent-filter/category')},
                         {'android.intent.category.LAUNCHER'})
        features = {f.get(A + 'name'): f.get(A + 'required') for f in root.findall('uses-feature')}
        self.assertEqual(features['android.hardware.touchscreen'], 'true')
        self.assertEqual(features['android.software.leanback'], 'false')
        report = verify_manifest(ET.tostring(root), 'handset')
        self.assertEqual(report['edition'], 'handset')
        self.assertTrue(report['cast_sender'])
        self.assertTrue(report['picture_in_picture'])

    def test_handset_rejects_tv_restrictions_from_manifest_merging(self):
        root = self.merged('handset')
        app = root.find('application')
        activity = app.find('activity')
        activity.set(A + 'screenOrientation', '0')
        with self.assertRaisesRegex(AssertionError, 'Orientation'):
            verify_manifest(ET.tostring(root), 'handset')
        del activity.attrib[A + 'screenOrientation']
        prop = ET.SubElement(app, 'property', {A + 'name': RESTRICTED_RESIZABILITY, A + 'value': 'true'})
        with self.assertRaisesRegex(AssertionError, 'redimensionnement'):
            verify_manifest(ET.tostring(root), 'handset')
        app.remove(prop)
        alias = ET.SubElement(app, 'activity-alias', {A + 'name': '.TvAlias'})
        intent = ET.SubElement(alias, 'intent-filter')
        ET.SubElement(intent, 'category', {A + 'name': 'android.intent.category.LEANBACK_LAUNCHER'})
        with self.assertRaisesRegex(AssertionError, 'Launcher TV'):
            verify_manifest(ET.tostring(root), 'handset')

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
            } for x in root.findall('uses-permission') if x.get(T + 'node') != 'remove'))

    def test_auto_rejects_unexpected_fgs_in_merged_bundle(self):
        root = self.merged('auto')
        ET.SubElement(root, 'uses-permission',
                      {A + 'name': 'android.permission.FOREGROUND_SERVICE_MEDIA_PROCESSING'})
        with self.assertRaisesRegex(AssertionError, 'Permissions FGS'):
            verify_manifest(ET.tostring(root), 'auto')
        root = self.merged('auto')
        service = next(x for x in root.findall('application/service')
                       if x.get(A + 'name', '').endswith('.ZunoDvrService'))
        service.set(A + 'foregroundServiceType', 'dataSync|mediaProcessing')
        with self.assertRaisesRegex(AssertionError, 'Types DVR'):
            verify_manifest(ET.tostring(root), 'auto')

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
        # Le DVR et le Cast déclarent chacun leur service.
        app.remove(next(service for service in app.findall('service')
                        if service.get(A + 'name') == CAST_SERVICE))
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
