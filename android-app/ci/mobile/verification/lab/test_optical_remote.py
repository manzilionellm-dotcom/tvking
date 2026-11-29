import unittest
from optical_remote import four_glyphs
class FreshControlsTest(unittest.TestCase):
    def test_complete_sources_only(self):
        row=[{"previous":.91,"next":.62},{"pause":.92},{"stop":.98},{"next":.90}]
        self.assertTrue(four_glyphs(row))
        self.assertFalse(four_glyphs(row[2:]))
        self.assertFalse(four_glyphs([{},*row[1:]]))
        self.assertFalse(four_glyphs([{"next":.92},*row[1:]]))
        self.assertFalse(four_glyphs([*row[:2],{"stop":.76},row[3]]))
