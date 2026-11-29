"""Régression du sélecteur 4 -> 2 et des preuves d’arrêt réellement acquises."""
import threading
import time
import unittest
from types import SimpleNamespace
from xml.etree.ElementTree import Element

from labui import PACKAGE
from strict_cast import decision, live_row, proven_return, wait_stop


def current_nodes(count):
    nodes = [Element("node", {"package": PACKAGE, "text": "Playback continues on the TV"})]
    for i in range(count):
        x = 65+155*i
        nodes.append(Element("node", {
            "package": PACKAGE, "bounds": f"[{x},810][{x+115},925]", "enabled": "true", "clickable": "true"
        }))
    return nodes


class CastControlsTest(unittest.TestCase):
    def test_next_layout_then_two_buttons_are_refused_then_real_stop(self):
        bounds = lambda n: tuple(box for box, _ in live_row(current_nodes(n), (720,1280)))
        four = bounds(4)
        self.assertEqual(len(four), 4)
        glyphs = [{"stop": .2, "next": .3}] * 4
        self.assertEqual(decision("next", glyphs, four, None), "Next by four-control layout")
        two = bounds(2)
        self.assertEqual(two, ())
        self.assertIsNone(decision("stop", [{"stop": 1, "next": .2}] * 2, two, four))
        glyphs = [*glyphs[:2], {"stop": .95, "next": .4}, {"stop": .3, "next": .9}]
        self.assertEqual(decision("stop", glyphs, bounds(4), four), "fresh Stop and Next glyphs")
        self.assertIsNone(decision("stop", glyphs, four[::-1], four))

    def test_stop_error_is_logged_and_phone_is_not_measured(self):
        now = time.monotonic()
        source = [{"event": "soap", "t": now+1, "action": "Stop"},
                  {"event": "slot-close", "t": now+1, "id": 6, "actor": "receiver", "letter": "A"}]
        renderer = SimpleNamespace(events=source, active={7}, lock=threading.RLock())
        rows = []
        def log(stage, **fields):
            rows.append({"stage": stage, **fields})
        with self.assertRaisesRegex(RuntimeError, "active receiver B stream"):
            wait_stop(renderer, "off", now, 7, log, limit=0)
        self.assertEqual([r["stage"] for r in rows], ["remote-stop", "phone-return-not-measured"])
        self.assertTrue(rows[0]["soap_stop"])
        self.assertFalse(rows[0]["receiver_closed"])
        self.assertEqual(rows[0]["remaining_slots"], 1)

    def test_missing_stop_or_record_from_another_window_rejected(self):
        trace = [
            dict(stage="receiver-zap", channel="B", mode="off", t=2),
            dict(stage="remote-stop", mode="off", t=5, stop_touch=3, receiver_B_slot=7,
                 remaining_slots=0, soap_stop=True, receiver_closed=True),
            dict(stage="local-play-touch", mode="off", t=7.1, touch_clock=7, focused=True,
                 method="visible signed Material play_arrow_rounded", iou=.95),
            dict(stage="phone-after-stop", mode="off", t=10, ok=True, visible_button_tapped=True,
                 letter="B", frames=[254,1], server_phone_open_id=8)
        ]
        row = [box for box, _ in live_row(current_nodes(4), (720,1280))]
        trace.extend([
            dict(stage="remote-control", action="next", index=3, row=row, button_count=4, t=1),
            dict(stage="remote-control", action="stop", index=2, row=row, button_count=4,
                 stop_iou=.98, next_iou=.89, t=2.5)
        ])
        source = [dict(event="slot-close", t=4, id=7, actor="receiver", letter="B"),
                  dict(event="soap", t=4.1, action="Stop"),
                  dict(event="slot-open", t=8, id=8, actor="phone", letter="B")]
        self.assertTrue(proven_return(trace, source))
        self.assertFalse(proven_return(trace[:-1], source))
        self.assertFalse(proven_return(trace, source[:1]+source[2:]))
        self.assertFalse(proven_return(trace, [*source[:2], dict(source[2], t=6)]))
        self.assertFalse(proven_return(trace, [*source[:2], dict(source[2], letter="A")]))
        self.assertFalse(proven_return([*trace[:3], dict(trace[3], frames=[4,4]), *trace[4:]], source))
        self.assertFalse(proven_return([*trace[:2], dict(trace[2], method="double tap"), *trace[3:]], source))


if __name__ == "__main__":
    unittest.main()
