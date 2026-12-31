"""Livraison APK : faux outils, fichiers temporaires et secrets de test seulement."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from sign_universal import (DeliveryError, digest, sign_universal,
                            signing_properties, verify_signing_certificate)


# Ici apksigner est simulé : ces octets représentent le DER qu'il a déjà
# vérifié. Les essais réels 36/37 utilisent une clé et un certificat jetables.
CERTIFICATE = b'fixture-certificate-der'
CERTIFICATE_SHA256 = hashlib.sha256(CERTIFICATE).hexdigest()


def certificate_output(der=CERTIFICATE, *, label='Signer #1', signers=1):
    encoded = base64.encodebytes(der).decode('ascii')
    checksum = hashlib.sha256(der).hexdigest()
    return (f'Number of signers: {signers}\n'
            f'{label} certificate SHA-256 digest: {checksum}\n'
            f'-----BEGIN CERTIFICATE-----\n{encoded}-----END CERTIFICATE-----\n')


class UniversalApkTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.build = self.root / 'build/play'
        self.build.mkdir(parents=True)
        self.bundle = self.build / 'ZUNO-auto-120.aab'
        self.apk = self.root / 'universal.apk'
        self.output = self.bundle.with_suffix('.apk')
        self.tools = self.root / 'build-tools'
        self.abis = ['arm64-v8a', 'armeabi-v7a', 'x86_64']
        self.archive(self.bundle, 'base/lib/')
        self.archive(self.apk, 'lib/')
        self.environment = {
            'SIGNING': 'release', 'EXPECTED_CERT': CERTIFICATE_SHA256,
            'SOURCE_SHA': 'c0' * 20, 'ZUNO_EDITION': 'auto',
            'PLAY_VERSION_CODE': '1794559153', 'PLAY_VERSION_NAME': '120',
        }
        self.report = {
            'edition': 'auto', 'package': 'com.sevenmotion.tv.seven_tv',
            'version_code': 1794559153, 'version_name': '120', 'min_sdk': 24,
            'source_sha': self.environment['SOURCE_SHA'], 'file': self.bundle.name,
            'sha256': digest(self.bundle), 'sender_device_scope': 'handset-only',
        }
        self.bundle.with_suffix('.json').write_text(json.dumps(self.report))
        self.properties = self.root / 'android/key.properties'
        self.properties.parent.mkdir()
        (self.properties.parent / 'app').mkdir()
        (self.properties.parent / 'app/release.jks').write_bytes(b'not-a-real-key')
        self.properties.write_text(
            'storeFile=release.jks\nstorePassword=fixture-store-secret\n'
            'keyAlias=fixture\nkeyPassword=fixture-key-secret\n', encoding='ascii',
        )
        self.badging = (
            "package: name='com.sevenmotion.tv.seven_tv' versionCode='1794559153' versionName='120'\n"
            "sdkVersion:'24'\ntargetSdkVersion:'36'\n"
        )
        self.certificates = certificate_output()
        self.signing_failure = False
        self.calls = []

    def archive(self, path, prefix, abis=None):
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('AndroidManifest.xml', b'fixture-manifest')
            for abi in self.abis if abis is None else abis:
                for library in ('libapp.so', 'libflutter.so'):
                    archive.writestr(f'{prefix}{abi}/{library}', b'fixture-native-payload')

    def tool(self, arguments, **kwargs):
        # Copier l'environnement tout de suite : le code nettoie sa copie à
        # la sortie de sign(). Aucune valeur de test n'est passée à un vrai outil.
        env = dict(kwargs['env']) if kwargs.get('env') is not None else None
        self.calls.append((arguments, env))
        if arguments[1:3] == ['dump', 'badging']:
            return subprocess.CompletedProcess(arguments, 0, self.badging, '')
        if arguments[1] == 'sign':
            if self.signing_failure:
                return subprocess.CompletedProcess(
                    arguments, 1, 'fixture-store-secret', 'fixture-key-secret',
                )
            shutil.copyfile(arguments[-1], arguments[arguments.index('--out') + 1])
            return subprocess.CompletedProcess(arguments, 0, '', '')
        if arguments[1] == 'verify':
            return subprocess.CompletedProcess(arguments, 0, self.certificates, '')
        self.fail('Outil inattendu')

    def deliver(self):
        with patch('sign_universal.subprocess.run', side_effect=self.tool):
            return sign_universal(self.apk, self.bundle, self.tools,
                                  self.properties, self.environment)

    def test_delivers_verified_apk_and_public_provenance_without_secret_arguments(self):
        original_environment = dict(os.environ)
        original_bundle_report = self.bundle.with_suffix('.json').read_bytes()
        self.assertEqual(self.deliver(), self.output)
        self.assertEqual(os.environ, original_environment)
        signed_call, = [(args, env) for args, env in self.calls if args[1] == 'sign']
        args, env = signed_call
        self.assertIn('env:ZUNO_APK_STORE_PASSWORD', args)
        self.assertIn('env:ZUNO_APK_KEY_PASSWORD', args)
        self.assertEqual(env['ZUNO_APK_STORE_PASSWORD'], 'fixture-store-secret')
        self.assertEqual(env['ZUNO_APK_KEY_PASSWORD'], 'fixture-key-secret')
        self.assertNotIn('fixture-store-secret', ' '.join(args))
        self.assertNotIn('fixture-key-secret', ' '.join(args))
        self.assertTrue(all(env is None for args, env in self.calls if args[1] != 'sign'))
        verify_args, = [args for args, _ in self.calls if args[1] == 'verify']
        self.assertIn('--print-certs-pem', verify_args)
        self.assertNotIn('ZUNO_APK_STORE_PASSWORD', self.environment)
        provenance_text = self.output.with_suffix('.apk.json').read_text()
        provenance = json.loads(provenance_text)
        self.assertEqual(provenance['sha256'], digest(self.output))
        self.assertEqual(provenance['bundle_sha256'], digest(self.bundle))
        self.assertEqual(provenance['signing_certificate_sha256'], CERTIFICATE_SHA256)
        self.assertEqual(provenance['source_sha'], self.environment['SOURCE_SHA'])
        self.assertEqual(provenance['sender_device_scope'], 'handset-only')
        self.assertEqual(provenance['abis'], self.abis)
        self.assertEqual(len(provenance['native_libraries_sha256']), 6)
        self.assertNotIn('fixture-', provenance_text)
        self.assertEqual(self.output.with_suffix('.apk.sha256').read_text(),
                         f'{digest(self.output)}  {self.output.name}\n')
        self.assertEqual(self.bundle.with_suffix('.json').read_bytes(), original_bundle_report)
        self.assertEqual(self.apk.read_bytes(), self.output.read_bytes())
        self.assertFalse(list(self.build.glob('.zuno-apk-*')))

    def test_wrong_or_additional_certificate_never_enters_delivery(self):
        other = certificate_output(b'other-certificate-der')
        for certificates in [
            other,
            # Un bon digest dans le texte humain ne remplace pas le vrai DER.
            other.replace(hashlib.sha256(b'other-certificate-der').hexdigest(), CERTIFICATE_SHA256),
            certificate_output(signers=2),
            self.certificates + self.certificates,
            '',
        ]:
            with self.subTest(certificates=bool(certificates)):
                self.certificates = certificates
                with self.assertRaisesRegex(DeliveryError, 'certificat officiel'):
                    self.deliver()
                self.assertFalse(self.output.exists())
                self.assertFalse(self.output.with_suffix('.apk.json').exists())
                self.assertFalse(list(self.build.glob('.zuno-apk-*')))

    def test_real_36_and_37_certificate_labels_use_the_same_der(self):
        # Libellés effectivement observés sur les outils Google 36.0.0/37.0.0.
        for version, label in [('36.0.0', 'Signer #1'), ('37.0.0', 'V3.0 Signer:')]:
            with self.subTest(version=version):
                self.certificates = certificate_output(label=label)
                self.tools = self.root / 'build-tools' / version
                self.deliver()
                self.assertEqual(json.loads(self.output.with_suffix('.apk.json').read_text())
                                 ['signing_certificate_sha256'], CERTIFICATE_SHA256)

    def test_missing_duplicate_or_malformed_pem_and_signer_count_fail_closed(self):
        valid = certificate_output(label='V3.0 Signer:')
        pem = valid[valid.index('-----BEGIN CERTIFICATE-----'):]
        encoded = base64.encodebytes(CERTIFICATE).decode('ascii')
        for output in [
            valid.replace(pem, ''),
            valid + pem,
            valid + '-----BEGIN CERTIFICATE-----\n',
            valid.replace('-----END CERTIFICATE-----', ''),
            valid.replace(encoded, 'invalid!base64\n'),
            valid.replace(encoded, ''),
            valid.replace('Number of signers: 1\n', ''),
            valid + 'Number of signers: 1\n',
            valid.replace('Number of signers: 1', 'Number of signers: 2'),
        ]:
            with self.subTest(output=output):
                with self.assertRaises(DeliveryError):
                    verify_signing_certificate(output, CERTIFICATE_SHA256, self.tools)

    def test_certificate_failure_diagnostic_contains_only_public_measurements(self):
        sensitive = 'fixture-store-secret /private/signing-key.jks CN=private-name'
        with self.assertRaises(DeliveryError) as failure:
            verify_signing_certificate(sensitive + '\nNumber of signers: 2\n',
                                       CERTIFICATE_SHA256, Path('/sdk/37.0.0'))
        message = str(failure.exception)
        self.assertIn('build-tools=37.0.0', message)
        self.assertIn('signataires=2', message)
        self.assertIn('PEM=0', message)
        self.assertNotIn(sensitive, message)
        self.assertNotIn('signing-key', message)
        self.assertNotIn('private-name', message)

    def test_signer_error_is_generic_and_preserves_previous_delivery(self):
        self.output.write_bytes(b'previous-verified-delivery')
        self.signing_failure = True
        with self.assertRaises(DeliveryError) as failure:
            self.deliver()
        self.assertNotIn('fixture-', str(failure.exception))
        self.assertEqual(self.output.read_bytes(), b'previous-verified-delivery')
        self.assertFalse(list(self.build.glob('.zuno-apk-*')))

    def test_wrong_identity_sdk_debug_or_architectures_refused_before_signing(self):
        original = self.badging
        for badging in [
            original.replace('seven_tv', 'another_app'),
            original.replace('1794559153', '1794559152'),
            original.replace("versionName='120'", "versionName='119'"),
            original.replace("sdkVersion:'24'", "sdkVersion:'21'"),
            original.replace("targetSdkVersion:'36'", "targetSdkVersion:'35'"),
            original + 'application-debuggable\n',
        ]:
            with self.subTest(badging=badging):
                self.badging = badging
                with self.assertRaises(DeliveryError):
                    self.deliver()
        self.badging = original
        self.archive(self.apk, 'lib/', ['arm64-v8a'])
        with self.assertRaisesRegex(DeliveryError, 'architectures'):
            self.deliver()
        self.assertFalse(any(args[1] == 'sign' for args, _ in self.calls))
        self.assertFalse(self.output.exists())

    def test_same_identity_with_different_compiled_code_is_rejected(self):
        with zipfile.ZipFile(self.apk, 'w') as archive:
            for abi in self.abis:
                archive.writestr(f'lib/{abi}/libapp.so', b'other-compiled-code')
                archive.writestr(f'lib/{abi}/libflutter.so', b'fixture-native-payload')
        with self.assertRaisesRegex(DeliveryError, 'bibliothèques'):
            self.deliver()
        self.assertFalse(any(args[1] == 'sign' for args, _ in self.calls))
        self.assertFalse(self.output.exists())

    def test_bundle_hash_and_build_origin_must_match_existing_provenance(self):
        original = self.report.copy()
        for key, value in [('sha256', '0' * 64), ('source_sha', 'd0' * 20),
                           ('edition', 'tv'), ('version_code', 1)]:
            with self.subTest(field=key):
                self.bundle.with_suffix('.json').write_text(json.dumps({**original, key: value}))
                with self.assertRaisesRegex(DeliveryError, 'provenance'):
                    self.deliver()
        self.assertFalse(self.calls)

    def test_missing_official_signing_guard_fails_before_reading_key(self):
        self.properties.unlink()
        self.environment['SIGNING'] = 'controle'
        with self.assertRaisesRegex(DeliveryError, 'Signature officielle'):
            self.deliver()
        self.assertFalse(self.calls)

    def test_properties_follow_java_escaping_without_shell_interpretation(self):
        self.properties.write_bytes(
            b'storeFile=release.jks\nstorePassword=space\\ value\\\\token\\u00e9\n'
            b'keyAlias=fixture\nkeyPassword=$literal`text`=unchanged\n',
        )
        fields = signing_properties(self.properties)
        self.assertEqual(fields['storePassword'], 'space value\\token\u00e9')
        self.assertEqual(fields['keyPassword'], '$literal`text`=unchanged')
        with self.properties.open('ab') as output:
            output.write(b'keyAlias=duplicate\n')
        with self.assertRaises(DeliveryError):
            signing_properties(self.properties)


if __name__ == '__main__':
    unittest.main()
