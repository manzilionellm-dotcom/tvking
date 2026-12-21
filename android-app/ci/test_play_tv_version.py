import unittest

from play_tv_version import validate_version


class PlayTvVersionTest(unittest.TestCase):
    def test_skip_old_handset_reservation_while_reserving_the_next(self):
        data = {"lastPublishedVersionCode": 11, "lastSignedApkVersionCode": 12,
                "previousReservedHandsetVersionCode": 13, "versionCode": 14,
                "reservedHandsetVersionCode": 15, "versionName": "126"}
        self.assertEqual(validate_version(data), (14, "126"))
        for key, bad in [("versionCode", 13), ("versionCode", 16),
                         ("previousReservedHandsetVersionCode", True),
                         ("previousReservedHandsetVersionCode", 15),
                         ("previousReservedHandsetVersionCode", 11)]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                validate_version({**data, key: bad})

    def test_handset_reserved_code_is_unavailable_to_next_auto_release(self):
        data = {"lastPublishedVersionCode": 10, "versionCode": 11,
                "versionName": "120", "reservedHandsetVersionCode": 12}
        self.assertEqual(validate_version(data), (11, "120"))
        next_release = {**data, "lastSignedApkVersionCode": 11}
        with self.assertRaises(ValueError):
            validate_version({**next_release, "versionCode": 12})
        self.assertEqual(validate_version({**next_release, "versionCode": 13}), (13, "120"))

    def test_handset_reservation_requires_a_valid_play_integer(self):
        for bad in (None, True, 0, 12.5, "12", 2_100_000_001):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_version({"lastPublishedVersionCode": 10, "versionCode": 11,
                                  "versionName": "120", "reservedHandsetVersionCode": bad})

    def test_play_update_also_exceeds_the_latest_signed_apk(self):
        # Run 41333117873, APK du 01/11 : même paquet, compteur supérieur
        # aux AAB 111/112. Il ne faut plus produire une mise à jour plus basse.
        data = {
            "lastPublishedVersionCode": 1791125397,
            "lastUploadedVersionCode": 1792394394,
            "lastSignedApkVersionCode": 1793555494,
            "versionCode": 1793555495,
            "versionName": "113",
        }
        self.assertEqual(validate_version(data), (1793555495, "113"))
        for code in (1792394395, 1793555494):
            with self.subTest(code=code), self.assertRaises(ValueError):
                validate_version({**data, "versionCode": code})

    def test_apk_reference_does_not_allow_an_arbitrary_counter(self):
        for apk in (-1, True, "20", 20.0, None, 2100000000):
            with self.subTest(apk=apk), self.assertRaises(ValueError):
                validate_version({"lastPublishedVersionCode": 10,
                                  "lastUploadedVersionCode": 11,
                                  "lastSignedApkVersionCode": apk,
                                  "versionCode": 21, "versionName": "113"})
        with self.assertRaises(ValueError):
            validate_version({"lastPublishedVersionCode": 10,
                              "lastUploadedVersionCode": 11,
                              "lastSignedApkVersionCode": 20,
                              "versionCode": 22, "versionName": "113"})

    def test_increment_from_existing_play_release(self):
        # Compatibilité d'un manifeste antérieur au suivi des imports.
        self.assertEqual(validate_version({
            "lastPublishedVersionCode": 1791125395,
            "versionCode": 1791125396, "versionName": "108",
        }), (1791125396, "108"))

    def test_uploaded_release_consumes_code_without_becoming_published(self):
        # La version 108 reste en examen : seule la référence d'import avance.
        data = {
            "lastPublishedVersionCode": 1791125395,
            "lastUploadedVersionCode": 1791125396,
            "versionCode": 1791125397,
            "versionName": "109",
        }
        self.assertEqual(validate_version(data), (1791125397, "109"))
        self.assertEqual(data["lastPublishedVersionCode"], 1791125395)

    def test_published_reference_still_sets_a_floor(self):
        self.assertEqual(validate_version({
            "lastPublishedVersionCode": 20,
            "lastUploadedVersionCode": 19,
            "versionCode": 21, "versionName": "109",
        }), (21, "109"))

    def test_inactive_higher_upload_still_sets_the_next_code(self):
        # Console vérifiée le 31/10/2026 : 109 est publiée, mais l'ancien
        # bundle 107 inactif a déjà consommé un code plus élevé. On ne le
        # réutilise pas et on ne prétend pas qu'il est devenu la production.
        data = {
            "lastPublishedVersionCode": 1791125397,
            "lastUploadedVersionCode": 1792394391,
            "versionCode": 1792394392,
            "versionName": "110",
        }
        self.assertEqual(validate_version(data), (1792394392, "110"))
        self.assertEqual(data["lastPublishedVersionCode"], 1791125397)

    def test_rejects_reuse_or_jump_after_unpublished_upload(self):
        for current in (1791125395, 1791125396, 1791125398):
            with self.subTest(current=current):
                with self.assertRaises(ValueError):
                    validate_version({
                        "lastPublishedVersionCode": 1791125395,
                        "lastUploadedVersionCode": 1791125396,
                        "versionCode": current, "versionName": "109",
                    })

    def test_rejects_non_integer_codes_in_each_reference(self):
        for field in ("lastPublishedVersionCode", "lastUploadedVersionCode", "versionCode"):
            for value in (True, False, "11", 11.0, None):
                with self.subTest(field=field, value=value):
                    data = {
                        "lastPublishedVersionCode": 10,
                        "lastUploadedVersionCode": 11,
                        "versionCode": 12, "versionName": "109",
                    }
                    data[field] = value
                    with self.assertRaises(ValueError):
                        validate_version(data)

    def test_rejects_invalid_upload_code_and_exhausted_range(self):
        for uploaded, current in ((0, 11), (-1, 11),
                                  (2100000000, 2100000001),
                                  (2100000001, 2100000002)):
            with self.subTest(uploaded=uploaded, current=current):
                with self.assertRaises(ValueError):
                    validate_version({
                        "lastPublishedVersionCode": 10,
                        "lastUploadedVersionCode": uploaded,
                        "versionCode": current, "versionName": "109",
                    })

    def test_rejects_timestamp_jump_reuse_downgrade_and_limit(self):
        for previous, current in [(1791125395, 1792394391), (10, 10),
                                  (10, 9), (2100000000, 2100000001),
                                  (True, 2), (0, 1), ("10", 11)]:
            with self.subTest(previous=previous, current=current):
                with self.assertRaises(ValueError):
                    validate_version({"lastPublishedVersionCode": previous,
                                      "versionCode": current, "versionName": "108"})

    def test_rejects_environment_injection(self):
        for name in ["108\nTV_BUILD_NUMBER=1", "108-test", 108, ""]:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    validate_version({"lastPublishedVersionCode": 10,
                                      "versionCode": 11, "versionName": name})


if __name__ == "__main__":
    unittest.main()
