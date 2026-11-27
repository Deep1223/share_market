"""A reconstructed replay must not learn its test period or become prospective evidence."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from test_research import candles
from app import historical_replay as replay, research


class HistoricalReplayTests(unittest.TestCase):
    def test_future_prices_and_cutoff_crossing_labels_cannot_change_frozen_models(self):
        raw=candles(320)
        cutoff=int(pd.Timestamp('2024-01-15T12:00:00Z').timestamp()*1000)
        changed=raw.copy()
        # Include the bar whose CLOSE is exactly the cutoff, despite its pre-cutoff open timestamp.
        changed.loc[changed.ts>=cutoff-3_600_000,['open','high','low','close']]*=2
        config=research.validate_config(max_days=250)
        with tempfile.TemporaryDirectory() as tmp,patch.object(research,'ROUNDS',3):
            first=replay.fit_frozen(raw,config,cutoff,Path(tmp)/'first')
            second=replay.fit_frozen(changed,config,cutoff,Path(tmp)/'second')
            self.assertEqual(first['checksums'],second['checksums'])
            self.assertEqual(first['calibrator'],second['calibrator'])
            self.assertEqual(first['cost_target']['calibrators'],second['cost_target']['calibrators'])
            self.assertEqual(first['candidates'],second['candidates'])
            for name in ('training','calibration'):
                self.assertLess(first[name]['last_outcome_ms'],cutoff)
            self.assertLess(first['training']['last_outcome_ms'],
                            pd.Timestamp(first['calibration']['from'],tz='UTC').timestamp()*1000)

    def test_session_requires_the_target_to_finish_before_shutdown_with_quote_buffer(self):
        stamps=pd.to_datetime(['2025-01-02T15:00Z','2025-01-02T17:00Z','2025-01-02T18:00Z',
                               '2025-01-02T13:00Z','2025-01-02T16:00Z'])
        ms=stamps.as_unit('ms').asi8
        rows=pd.DataFrame({'available_ts':ms,'label_end_ts':ms+3_600_000})
        self.assertEqual(replay.session_mask(rows,23).tolist(),[True,False,False,False,True])
        self.assertEqual(replay.session_mask(rows,24).tolist(),[True,True,False,False,True])
        # Even an outcome exactly at shutdown misses the 90-second observation buffer.
        rows.loc[0,'label_end_ts']=replay.boundary('2025-01-02')+23*3_600_000
        self.assertFalse(replay.session_mask(rows,23).iloc[0])

    def test_execute_opens_test_only_after_freeze_and_never_changes_market_or_live_registry(self):
        raw=candles(320)
        with tempfile.TemporaryDirectory() as tmp,patch.object(research,'ROUNDS',3):
            root=Path(tmp); db=root/'market.db'; research_root=root/'research'
            with closing(sqlite3.connect(db)) as conn:
                raw.assign(interval='1h').to_sql('candles',conn,index=False)
            before=hashlib.sha256(db.read_bytes()).hexdigest()
            original=replay.read_until
            calls=[]
            def checked(conn,interval,end):
                calls.append(end)
                if len(calls)==2:
                    self.assertEqual(len(list(research_root.glob('replays/*/frozen-model.json'))),1)
                return original(conn,interval,end)
            with patch.object(replay,'DB_PATH',db),patch.object(research,'DIRECTORY',research_root),\
                    patch.object(replay,'read_until',side_effect=checked):
                folder,result=replay.execute(train_before='2024-01-01',test_through='2024-03-15',
                                             max_days=250,progress=lambda _:None)
            self.assertEqual(result['status'],'completed')
            self.assertEqual(calls[0],replay.boundary('2024-01-01'))
            self.assertGreater(calls[1],calls[0])
            self.assertEqual(before,hashlib.sha256(db.read_bytes()).hexdigest())
            self.assertFalse((root/'autopilot'/'automation.db').exists())
            self.assertFalse(result['result']['live_qualified'])
            self.assertFalse(result['result']['untouched_holdout'])
            self.assertFalse(result['result']['promotion_evidence'])
            predictions=pd.read_csv(folder/'predictions.csv.gz')
            self.assertTrue((predictions.available_ts>=calls[0]).all())
            self.assertTrue((predictions.label_end_ts<=calls[1]).all())
            self.assertEqual(len(predictions),result['result']['views']['all_hours']['n'])
            self.assertEqual(set(predictions.evidence_type),{'historical_reconstruction'})
            json.dumps(result,allow_nan=False)
            self.assertTrue((folder/'summary.md').is_file())
            (folder/'direction.txt').write_text('tampered')
            with self.assertRaisesRegex(ValueError,'checksum mismatch'):
                replay.replay(raw,result['frozen_model'],folder,calls[1])


if __name__=='__main__':
    unittest.main()
