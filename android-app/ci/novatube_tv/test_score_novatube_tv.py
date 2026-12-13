import unittest
from score_novatube_tv import first_pair, physical, summarize


def shots(motion):
    return [dict(capture_pts_s=i/50, channel=motion(i), status='ok' if motion(i) else 'unknown',
                 source_frame=i//2) for i in range(150)]


def gesture(kind='zap', **kwargs):
    return dict(id='test',kind=kind,channel='B',start_s=1,end_s=2.5,**kwargs)


class OpticalTests(unittest.TestCase):
    def test_move(self):
        frames = shots(lambda i:'A' if i < 55 else 'B')
        row = physical([gesture()],frames)['observations'][0]
        self.assertAlmostEqual(row['first_s'],.1)
        self.assertAlmostEqual(row['confirmed_s'],.12)

    def test_prior_channel_cannot_count(self):
        frames = shots(lambda i:'B')
        row = physical([gesture()],frames)['observations'][0]
        self.assertEqual(row['issue'],'target_already_visible')
        self.assertIsNone(row['first_s'])

    def test_gap(self):
        frames = shots(lambda i:'A' if i < 55 else 'B')
        del frames[53:56]
        self.assertEqual(physical([gesture()],frames)['observations'][0]['issue'],'capture_gap')

    def test_still_and_dropouts(self):
        self.assertIsNone(first_pair([(.1,'A',6),(.2,'A',6),(.3,None,None),(.4,'A',8)],'A')['first_s'])
        self.assertIsNone(first_pair([(.1,'A',6),(.2,'A',5)],'A')['first_s'])
        self.assertEqual(first_pair([(.1,'A',2**20-1),(.2,'A',0)],'A')['first_s'],.1)

    def test_panel(self):
        g = gesture('panel',validated_s=.1,ack_s=.2,grid_s=.7,without_refresh='1')
        frames = shots(lambda i:None if i<55 else 'B')
        row = physical([g],frames)['observations'][0]
        self.assertAlmostEqual(row['ack_s'],.1)
        self.assertAlmostEqual(row['usable_s'],.6)
        g['without_refresh']='0'
        self.assertIsNone(physical([g],frames)['observations'][0]['usable_s'])
        g['without_refresh']='1'
        self.assertIsNone(physical([g],shots(lambda i:None))['observations'][0]['usable_s'])

    def test_panel_without_grid(self):
        g = gesture('panel',validated_s=1,ack_s=1.1,grid_s='',without_refresh='0')
        data = physical([g],shots(lambda i:None if i<55 else 'B'))
        self.assertEqual(data['panel']['usable_s']['failures'],1)
        self.assertIsNone(data['observations'][0]['first_s'])

    def test_failures_in_tail(self):
        x=[{'t':i} for i in range(1,20)]+[{}]
        self.assertEqual(summarize(x,'t')['p95_s'],19)
        x[0]={}
        self.assertIsNone(summarize(x,'t')['p95_s'])

    def test_double_count(self):
        with self.assertRaises(ValueError):
            physical([gesture(),gesture()],shots(lambda i:'A' if i<55 else 'B'))


if __name__=='__main__':
    unittest.main()
