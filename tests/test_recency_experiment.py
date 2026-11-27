"""Recency is a single training change, and its comparison must retain identical observations."""
import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from test_research import candles
from app import historical_replay as replay, recency_experiment as experiment, research


def predictions():
    result=[]
    for d in range(40):
        for i in range(10):
            for symbol in research.TICKERS:
                stamp=int(pd.Timestamp('2025-01-01',tz='UTC').timestamp()*1000)+d*86_400_000+i*60_000
                result.append({'symbol':symbol,'ts':stamp-3_600_000,'available_ts':stamp,'target_ts':stamp,
                               'label_end_ts':stamp+3_600_000,'close':100.,'next_ret':.002 if i<8 else -.002,
                               'label':float(i<8),'date':str(pd.Timestamp(stamp,unit='ms').date()),'prior_up':.5,
                               'session_20_to_23':True,'session_20_to_24':True,'prob_up':.5,
                               'prob_up_after_cost':.4,'prob_down_after_cost':.4})
    return pd.DataFrame(result)


class RecencyExperimentTests(unittest.TestCase):
    def test_recency_weights_have_declared_half_life_and_do_not_depend_on_labels(self):
        frame=pd.DataFrame({'date':['2024-01-01']*3+['2024-01-02']*3+['2024-01-03']*3,'label':[0]*9})
        actual=experiment.weights(frame,2)
        self.assertAlmostEqual(float(actual.mean()),1.)
        self.assertAlmostEqual(actual[0]/actual[-1],.5)
        self.assertEqual(actual[0],actual[1])
        frame.label=1
        np.testing.assert_array_equal(actual,experiment.weights(frame,2))
        with self.assertRaises(ValueError):
            experiment.weights(frame,0)
        with self.assertRaises(ValueError):
            experiment.weights(frame,float('nan'))

    def test_invalid_training_weights_are_rejected_before_training(self):
        frame=pd.DataFrame({'feature':[1,2,3],'label':[0,1,0]})
        for values in ([-1,1,1],[0,0,0],[1,float('nan'),1],[1,1],[[1,1,1]]):
            with self.assertRaisesRegex(ValueError,'weights'):
                research._fit(frame,['feature'],sample_weight=values)

    def test_future_values_cannot_choose_weights_fit_models_or_calibrate(self):
        raw=candles(320); cutoff=replay.boundary('2024-01-15'); config=research.validate_config(max_days=250)
        changed=raw.copy()
        changed.loc[changed.ts>=cutoff-3_600_000,['open','high','low','close']]*=2
        with tempfile.TemporaryDirectory() as temporary,patch.object(research,'ROUNDS',3):
            root=Path(temporary)
            baseline=replay.fit_frozen(raw,config,cutoff,root/'baseline')
            a=experiment.fit_challenger(raw,baseline,root/'a')
            b=experiment.fit_challenger(changed,baseline,root/'b')
            self.assertEqual(a['checksums'],b['checksums'])
            self.assertEqual(a['calibrator'],b['calibrator'])
            self.assertEqual(a['weighting'],b['weighting'])
            self.assertEqual(a['cost_target'],b['cost_target'])
            for key in ('features','params','rounds','training','calibration','prior_up','selection_split','config'):
                self.assertEqual(a[key],baseline[key])
            self.assertEqual(a['selected'],baseline['selected'])
            self.assertLess(a['calibration']['last_outcome_ms'],cutoff)
            self.assertLess(a['training']['last_outcome_ms'],cutoff)
            self.assertFalse(a['live_qualified'])
            wrong=copy.deepcopy(baseline); wrong['params']['num_leaves']+=1
            with self.assertRaisesRegex(ValueError,'parameters differ'):
                experiment.fit_challenger(raw,wrong,root/'wrong')

    def test_paired_comparison_rejects_missing_changed_duplicate_and_invalid_rows(self):
        old=predictions()
        for column in ('target_ts','next_ret','prior_up','date','session_20_to_23'):
            changed=old.copy()
            changed.loc[0,column]=('different' if column=='date' else False if column=='session_20_to_23' else old.loc[0,column]+1)
            with self.subTest(column=column),self.assertRaises(ValueError):
                experiment.matched(old,changed)
        for changed in (old.iloc[1:],pd.concat([old,old.iloc[[0]]]),old.assign(prob_up=float('nan'))):
            with self.assertRaises(ValueError):
                experiment.matched(old,changed)
        self.assertEqual(len(experiment.matched(old,old.sample(frac=1,random_state=7))),len(old))

    def test_significance_and_cost_gates_prevent_accuracy_only_acceptance(self):
        old=predictions(); new=old.copy()
        new.prob_up=.8; new.prob_up_after_cost=.8; new.prob_down_after_cost=.1
        result=experiment.compare(old,new,research.DEFAULT_COSTS)['all_hours']
        self.assertTrue(result['historical_screen_passed'])
        self.assertGreater(result['daily_brier_gain_ci'][0],0)
        same=experiment.compare(old,old,research.DEFAULT_COSTS)['all_hours']
        self.assertFalse(same['historical_screen_passed'])
        self.assertEqual(same['cost_policy']['new']['signals'],0)
        new.prob_up_after_cost=.4
        abstaining=experiment.compare(old,new,research.DEFAULT_COSTS)['all_hours']
        self.assertGreater(abstaining['mean_brier_gain'],0)
        self.assertFalse(abstaining['historical_screen_passed'])

    def test_end_to_end_reproduces_baseline_and_opens_test_after_plan_and_freeze(self):
        with tempfile.TemporaryDirectory() as temporary,patch.object(research,'ROUNDS',3):
            root=Path(temporary); db=root/'market.db'; records=root/'research'
            with closing(sqlite3.connect(db)) as conn:
                candles(320).assign(interval='1h').to_sql('candles',conn,index=False)
            digest=hashlib.sha256(db.read_bytes()).hexdigest()
            with patch.object(replay,'DB_PATH',db),patch.object(experiment,'DB_PATH',db),patch.object(research,'DIRECTORY',records):
                base_dir,base=replay.execute(train_before='2024-01-01',test_through='2024-03-15',max_days=250,progress=lambda _:None)
                old_bytes=(base_dir/'predictions.csv.gz').read_bytes()
                read_original=replay.read_until; calls=[]
                def read(conn,interval,end):
                    calls.append(end)
                    self.assertEqual(len(list(records.glob('comparisons/*/plan.json'))),1)
                    if len(calls)==2:
                        self.assertEqual(len(list(records.glob('comparisons/*/challenger/frozen-model.json'))),1)
                    return read_original(conn,interval,end)
                with patch.object(replay,'read_until',side_effect=read):
                    folder,result=experiment.execute(base['id'],progress=lambda _:None)
                self.assertEqual(calls,[base['frozen_model']['cutoff_ms'],base['end_ms']])
                self.assertTrue(result['baseline_reproduced'])
                self.assertEqual(result['status'],'completed')
                self.assertFalse(result['promotion_evidence'])
                self.assertFalse(result['live_qualified'])
                self.assertEqual(result['views']['all_hours']['n'],base['result']['views']['all_hours']['n'])
                self.assertEqual(old_bytes,(base_dir/'predictions.csv.gz').read_bytes())
                self.assertTrue((folder/'market-snapshot.csv.gz').is_file())
                self.assertTrue((folder/'summary.md').is_file())
                json.dumps(result,allow_nan=False)
                (base_dir/'direction.txt').write_text('corrupt')
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):
                    experiment.execute(base['id'],progress=lambda _:None)
                states=[json.loads(p.read_text())['status'] for p in records.glob('comparisons/*/report.json')]
                self.assertIn('failed',states)
            self.assertEqual(digest,hashlib.sha256(db.read_bytes()).hexdigest())
            self.assertFalse((root/'autopilot'/'automation.db').exists())


if __name__=='__main__':
    unittest.main()
