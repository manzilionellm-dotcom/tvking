"""Contrôles du banc d'essai hors Android, avec prises entièrement synthétiques."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from smoke import Smoke


def screenshot(color="black", *, preview=False, symbol=False):
    image = Image.new("RGB", (320, 180), "black")
    draw = ImageDraw.Draw(image)
    draw.rectangle((160 if preview else 0, 0, 319, 179), fill=color)
    if symbol:
        # Deux rectangles aux couleurs du logo pour tester le détecteur.
        draw.rectangle((135, 80, 175, 100), fill="#ff7500")
        draw.rectangle((145, 90, 165, 95), fill="#18dacb")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


class Proofs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.smoke = Smoke.__new__(Smoke)
        self.smoke.out = Path(temp.name)
        self.smoke.require_alive = Mock(return_value="42")
        self.smoke.media_count = Mock(return_value=1)
        self.smoke.adb = Mock()
        self.seconds = 0

    def sleep(self, seconds):
        self.seconds += seconds

    def prove(self, frames):
        self.smoke.adb.side_effect = frames
        with patch("smoke.time.monotonic", lambda: self.seconds), patch("smoke.time.sleep", self.sleep):
            return self.smoke.prove_media("direct.ts", 0, "test")

    def test_wait_for_two_frames_after_loading(self):
        red, blue = screenshot("red"), screenshot("blue")
        result = self.prove([screenshot(), screenshot(), red, blue])
        self.assertEqual((self.smoke.out / "test-1.png").read_bytes(), red)
        self.assertEqual((self.smoke.out / "test-2.png").read_bytes(), blue)
        self.assertGreater(result["changedPixelFraction"], .005)
        samples = json.loads((self.smoke.out / "test-observations.json").read_text())
        self.assertEqual([x["mire"] for x in samples], [False, False, True, True])
        self.assertAlmostEqual(samples[-1]["afterHttpObservationSeconds"] -
                                samples[-2]["afterHttpObservationSeconds"], 2)

    def test_black_then_static_color_is_not_movement(self):
        with self.assertRaisesRegex(RuntimeError, "non prouvées"):
            self.prove([screenshot()] + [screenshot("red")] * 20)

    def test_black_interrupts_the_pair(self):
        red, blue = screenshot("red"), screenshot("blue")
        with self.assertRaisesRegex(RuntimeError, "non prouvées"):
            self.prove([red, screenshot()] + [blue] * 20)

    def test_preview_not_fullscreen(self):
        raw = screenshot("red", preview=True)
        self.assertFalse(Smoke.media_sample(raw, None, True)[3])
        self.assertTrue(Smoke.media_sample(raw, (160, 0, 320, 180), False)[3])

    def test_no_http_no_video_proof(self):
        self.smoke.media_count.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "Aucune requête HTTP"):
            self.prove([])
        self.smoke.adb.assert_not_called()

    def test_logo_and_dark_background_are_different(self):
        dark = screenshot("#0E1840")
        self.assertGreater(Smoke.night_fraction(dark), .35)
        self.assertFalse(Smoke.connection_logo(dark))
        self.assertTrue(Smoke.connection_logo(screenshot("#0E1840", symbol=True)))

    def test_late_logo_still_documented_and_failed(self):
        dark = screenshot("#0E1840", symbol=True)
        frames = iter([screenshot(), screenshot(), dark, screenshot()])

        def capture(*args, **kwargs):
            self.sleep(.65)
            return next(frames)

        self.smoke.adb.side_effect = capture
        details = {"overlayClosedMs": 2000, "connexion-progressionNightFraction": 0,
                   "connexion-progression-2NightFraction": 0}
        with patch("smoke.time.monotonic", lambda: self.seconds), patch("smoke.time.sleep", self.sleep):
            self.smoke.observe_connection(0, details)
        self.assertFalse(details["logoProvenWithin1800ms"])
        self.assertGreater(details["logoCaptureAfterSeconds"], 1.8)
        self.assertEqual((self.smoke.out / "connexion-logo.png").read_bytes(), dark)
        self.assertEqual(len(Smoke.connection_errors(details)), 1)
        details["logoProvenWithin1800ms"] = True
        self.assertFalse(Smoke.connection_errors(details))
        for duration in (2001, None):
            details["overlayClosedMs"] = duration
            self.assertTrue(Smoke.connection_errors(details))

    def timed_launch(self, marks):
        self.smoke.component = "qa"
        self.smoke.package = "qa"
        self.smoke.ready = Mock(return_value=20)
        self.smoke.tree = Mock(return_value=(3000, ""))
        self.smoke.group_nodes = lambda n: [(None, None, n)]
        log = "\n".join(f"{t:.3f} 42 42 I flutter : EMOTION_TIMING {name}"
                        for t, name in marks)
        self.smoke.adb.side_effect = ["", "", "100.000", "", log]
        with patch("smoke.time.sleep", self.sleep):
            return self.smoke.timed_launch(3000)[1]

    def test_partial_list_and_full_load_are_independent(self):
        timing = self.timed_launch([(101.0, "first_frame"), (101.2, "local_page_ready channels=20"),
                                    (101.4, "overlay_closed"), (101.5, "channels_usable"),
                                    (104.0, "local_list_loaded channels=3000")])
        self.assertEqual(timing["firstObservedChannels"], 20)
        self.assertEqual(timing["firstFrameMs"], 1000)
        self.assertEqual(timing["localPageReadyMs"], 1200)
        self.assertEqual(timing["channelsUsableMs"], 1500)
        self.assertEqual(timing["legacyChannelsEstimateMs"], 4000)

    def test_old_build_requires_both_events(self):
        timing = self.timed_launch([(102.0, "overlay_closed"), (104.0, "local_list_loaded")])
        self.assertEqual(timing["channelsUsableMs"], 4000)
        self.assertEqual(timing["channelsUsableSource"], "legacy_estimate")
        self.assertIsNone(self.timed_launch([(102.0, "overlay_closed")])["channelsUsableMs"])


if __name__ == "__main__":
    unittest.main()
