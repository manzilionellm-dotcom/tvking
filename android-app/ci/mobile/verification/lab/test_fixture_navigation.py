import unittest
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement

import labui


class FixtureNavigationTest(unittest.TestCase):
    def test_exact_app_button_only(self):
        root = Element("hierarchy")
        attrs = {"package": labui.PACKAGE, "enabled": "true", "clickable": "true"}
        for overrides in ({"package": "android"}, {"clickable": "false"}, {"text": "LAB00000AB"}):
            SubElement(root, "node", {"text": "LAB00000A", **attrs, **overrides})
        target = SubElement(root, "node", {**attrs, "content-desc": "Lab00000a\nLive"})
        with patch.object(labui, "tree", return_value=root):
            self.assertIs(labui._fixture_button("LAB00000A"), target)

    def test_clear_route_to_exact_fixture(self):
        group, channel = Element("node"), Element("node")
        with patch.object(labui, "_wait_fixture_button", side_effect=[group, channel]) as wait, \
                patch.object(labui, "activate_fixture_control") as activate, \
                patch.object(labui, "_scroll_fixture_list") as scroll:
            self.assertIs(labui.open_fixture_group("LABGROUP000", "LAB00000A"), channel)
            activate.assert_called_once_with(group)
            self.assertEqual(wait.call_args.args[0], "LAB00000A")
            scroll.assert_not_called()

    def test_coordinate_fallback_when_category_click_did_not_navigate(self):
        group, channel = Element("node"), Element("node")
        with patch.object(labui, "_wait_fixture_button", side_effect=[group, None, group, channel]), \
                patch.object(labui, "activate_fixture_control"), \
                patch.object(labui, "hit_visible") as hit:
            self.assertIs(labui.open_fixture_group("LABGROUP000", "LAB00000A"), channel)
            hit.assert_called_once_with(group, dock=True)

    def test_does_not_pass_when_exact_fixture_is_absent(self):
        group = Element("node")
        with patch.object(labui, "_wait_fixture_button", side_effect=[group] + [None] * 6), \
                patch.object(labui, "activate_fixture_control"), \
                patch.object(labui, "_scroll_fixture_list") as scroll:
            with self.assertRaisesRegex(TimeoutError, "LAB00000A"):
                labui.open_fixture_group("LABGROUP000", "LAB00000A")
            self.assertEqual(scroll.call_count, 4)
            self.assertTrue(all(call.kwargs == {"up": True} for call in scroll.call_args_list))
