import csv
import tempfile
import unittest
from pathlib import Path
from evaluate_accuracy import evaluate


class AccuracyTests(unittest.TestCase):
    def run_case(self, rows, truth):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);trial=root/'trial';trial.mkdir()
            with (trial/'estimates.csv').open('w',newline='') as f:
                w=csv.writer(f);w.writerow(['audio_time_s','status','estimated_percent','completion_event']);w.writerows(rows)
            with (root/'truth.csv').open('w',newline='') as f:
                w=csv.writer(f);w.writerow(['trial','time_s','true_percent']);w.writerows(truth)
            return evaluate(root,root/'truth.csv',root/'scores')

    def test_scoring_and_missing_output(self):
        result=self.run_case([(1,'Tracking',22,0),(2,'Predicted',45,0),(3,'Uncertain','',0)],
            [('trial',1,20),('trial',2,40),('trial',3,60)])
        self.assertEqual(result['mae_pp'],3.5)
        self.assertEqual(result['signed_bias_pp'],3.5)
        self.assertEqual(result['max_absolute_error_pp'],5)
        self.assertEqual(result['unavailable_checkpoints'],1)
        self.assertEqual(result['checkpoints_within_10_pp'],2)

    def test_warning_is_not_extrapolated(self):
        result=self.run_case([(1,'Tracking',20,0),(2,'Tracking',40,0),(4,'Tracking',90,1)],
            [('trial',1,20),('trial',2,40)])
        self.assertIsNone(result['warnings'][0]['true_fill_at_warning'])
        self.assertEqual(result['warnings'][0]['method'],'unverified')

    def test_warning_interpolation_is_labeled(self):
        result=self.run_case([(1,'Tracking',80,0),(2,'Tracking',90,1),(3,'Tracking',100,0)],
            [('trial',1,80),('trial',3,100)])
        self.assertEqual(result['warnings'][0]['true_fill_at_warning'],90)
        self.assertIn('constant_flow',result['warnings'][0]['method'])

    def test_blank_times_do_not_create_fake_accuracy(self):
        with self.assertRaisesRegex(ValueError,'blank'):
            self.run_case([(1,'Tracking',20,0)],[('trial','',20)])

    def test_distant_frame_is_unavailable(self):
        result=self.run_case([(1,'Tracking',20,0)],[('trial',3,60)])
        self.assertEqual(result['available_checkpoints'],0)
        self.assertIsNone(result['mae_pp'])


if __name__=='__main__': unittest.main()
