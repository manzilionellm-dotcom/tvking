"""Vérifier la corrélation PID/paquet et la minimisation avec des diagnostics fictifs."""
import unittest

from observe import PKG, exit_records, last_anr, package_events, process_stacks


class Diagnostics(unittest.TestCase):
    def test_exit_and_reason_are_package_scoped(self):
        text = f"""ApplicationExitInfo #0:
      timestamp=2026-11-28 17:02:00.125 pid=1234 process={PKG}
      reason=6 (ANR) subreason=0 (UNKNOWN)
      description=Input dispatching timed out (waited 5000ms for FocusEvent) state=empty
    ApplicationExitInfo #1:
      timestamp=2026-11-28 17:02:01.198 pid=9876 process={PKG}.catalog reason=6 (ANR)
"""
        rows = exit_records(text)
        self.assertEqual([r['pid'] for r in rows], [1234])
        self.assertEqual(rows[0]['device_time'], '2026-11-28 17:02:00.125')
        self.assertIn('5000ms', rows[0]['description'])
        event = f'1700000000.555  100  105 I am_anr : [0,1234,{PKG},0,Input timeout, in FocusEvent]'
        self.assertEqual(package_events(event)[0]['reason'], 'Input timeout, in FocusEvent')
        self.assertEqual(package_events(event.replace(PKG, PKG + '.other')), [])
        details = f'ANR in {PKG}\nPID: 1234\nReason: Input dispatching timed out'
        self.assertIsNone(last_anr(details, {9876}))
        self.assertEqual(last_anr(details, {1234})['reason'], 'Input dispatching timed out')

    def test_keep_every_main_frame_for_the_exact_pair(self):
        def section(pid, name):
            return (f'----- pid {pid} at 2026-11-28 17:02:00 -----\nCmd line: {name}\n'
                    + '"main" prio=5 tid=1 Runnable\n'
                    + ''.join(f'  at java.fake.Frame{n}.run(Frame.java:7)\n' for n in range(70))
                    + '  - waiting on https://example.invalid/private\n\n'
                    + '"other" prio=5 tid=2\n  at java.fake.Unrelated.run(File.java:9)\n\n')
        blocks = process_stacks(section(9999, PKG) + section(1234, PKG+'.catalog') + section(1234,PKG), {1234})
        self.assertEqual(len(blocks), 1)
        threads = blocks[0]['threads']
        self.assertEqual(list(threads), ['main'])
        self.assertEqual(len(threads['main']), 71)
        self.assertNotIn('example.invalid', str(blocks))


if __name__ == '__main__':
    unittest.main()
