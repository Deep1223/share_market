"""Read-only multi-date smoke test on already cached prices; never starts trading."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import MARKET_DIR, ROOT
from app import auto_data_quality, auto_evaluation


def main():
    source=MARKET_DIR/'auto_trader.db'
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        rows=conn.execute("SELECT i.id,i.metadata,COUNT(*) n FROM market_bars b JOIN market_instruments i ON i.id=b.id WHERE b.interval='5min' AND i.asset_class='stock' AND i.segment='nse_cm' GROUP BY i.id ORDER BY n DESC,i.id LIMIT 3").fetchall()
        instruments={r['id']:json.loads(r['metadata']) for r in rows}
        series={}
        quality={}
        for ident,meta in instruments.items():
            bars=[dict(r) for r in conn.execute("SELECT open_ms,close_ms,open,high,low,close,volume FROM market_bars WHERE id=? AND interval='5min' ORDER BY open_ms",(ident,))]
            checked=auto_data_quality.analyze(bars,'5min','nse_cm',meta)
            series[ident]=checked.pop('bars')
            quality[ident]=checked
    result=auto_evaluation.evaluate(series,['2026-11-18','2026-11-19','2026-11-20'],instruments=instruments)
    report={'kind':'read-only cached-history smoke test','symbols':[i['symbol'] for i in instruments.values()],
            'quality':quality,'summary':result['summary'],'notes':result['notes'],
            'dates':[{'date':d['date'],'state':d['state'],'model_ready':d['training'].get('ready'),
                      'training_rows':d['training'].get('train_rows',0),'coverage':d['replay'].get('coverage'),
                      'net':d['replay'].get('net_if_liquidated'),'trades':d['replay'].get('trade_count'),
                      'reason':d['replay'].get('reason')} for d in result['dates']]}
    target=ROOT/'docs'/'auto-hardening-cached-dates.json'
    target.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({'report':str(target),'symbols':report['symbols'],'summary':report['summary'],'dates':report['dates']}))


if __name__=='__main__':main()
