"""NSE corporate-action archive for data-quality exclusions, never price fabrication."""
import hashlib
import json
import urllib.parse
import urllib.request
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_corporate_actions(id TEXT PRIMARY KEY,symbol TEXT,ex_date TEXT,observed_at INTEGER,data TEXT);
CREATE TABLE IF NOT EXISTS market_action_coverage(from_date TEXT,to_date TEXT,observed_at INTEGER,state TEXT,detail TEXT,PRIMARY KEY(from_date,to_date,observed_at));
"""
SOURCE = "https://www.nseindia.com/companies-listing/corporate-filings-actions"


def parse(body, observed_at):
    raw=json.loads(body)
    raw=raw.get('data') if isinstance(raw,dict) else raw
    if not isinstance(raw,list):raise ValueError('Corporate-action schema unavailable')
    output=[]
    for row in raw:
        symbol=row.get('symbol');ex=row.get('exDate');purpose=row.get('subject') or row.get('purpose')
        if not symbol or not ex or not purpose:raise ValueError('Corporate-action fields missing')
        parsed=None
        for fmt in ('%d-%b-%Y','%d-%m-%Y','%Y-%m-%d'):
            try:parsed=datetime.strptime(ex,fmt).date().isoformat();break
            except ValueError:pass
        if not parsed:raise ValueError('Corporate-action date invalid')
        record={'symbol':str(symbol),'ex_date':parsed,'purpose':str(purpose)[:500],'source':SOURCE,'observed_at':observed_at}
        record['id']=hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!='observed_at'},sort_keys=True).encode()).hexdigest()[:24]
        output.append(record)
    return output


def refresh(conn,from_date,to_date,now,fetcher=None):
    start,end=datetime.fromisoformat(from_date),datetime.fromisoformat(to_date)
    if end<start or (end-start).days>366:raise ValueError('Corporate-action window must be at most one year')
    conn.executescript(SCHEMA)
    recent=conn.execute('SELECT state FROM market_action_coverage WHERE from_date<=? AND to_date>=? AND observed_at>? ORDER BY observed_at DESC LIMIT 1',(from_date,to_date,now-86400000)).fetchone()
    if recent:return {'state':recent[0],'cached':True}
    query=urllib.parse.urlencode({'index':'equities','from_date':start.strftime('%d-%m-%Y'),'to_date':end.strftime('%d-%m-%Y')})
    url='https://www.nseindia.com/api/corporates-corporateActions?'+query
    try:
        if fetcher:body=fetcher(url)
        else:
            req=urllib.request.Request(url,headers={'User-Agent':'CandleCast/1.0 personal research','Accept':'application/json'})
            with urllib.request.urlopen(req,timeout=15) as response:body=response.read(2000001)
        if len(body)>2000000:raise ValueError('Corporate-action response too large')
        rows=parse(body,now)
        for row in rows:
            conn.execute('INSERT OR IGNORE INTO market_corporate_actions VALUES(?,?,?,?,?)',(row['id'],row['symbol'],row['ex_date'],now,json.dumps(row)))
        state,detail='available',f'{len(rows)} official action records received; no adjusted prices were invented.'
    except Exception as exc:
        state,detail='unavailable',f'Corporate-action source unavailable ({type(exc).__name__}). Adjustments remain unverified.'
    conn.execute('INSERT OR REPLACE INTO market_action_coverage VALUES(?,?,?,?,?)',(from_date,to_date,now,state,detail))
    return {'state':state,'detail':detail}


def known(conn,symbol,from_date,to_date,as_of):
    conn.executescript(SCHEMA)
    rows=[json.loads(r[0]) for r in conn.execute('SELECT data FROM market_corporate_actions WHERE symbol=? AND ex_date>=? AND ex_date<=? AND observed_at<=? ORDER BY ex_date',(symbol.removesuffix('-EQ'),from_date,to_date,as_of))]
    coverage=conn.execute('SELECT state FROM market_action_coverage WHERE from_date<=? AND to_date>=? AND observed_at<=? ORDER BY observed_at DESC LIMIT 1',(from_date,to_date,as_of)).fetchone()
    return {'corporate_actions':rows,'corporate_actions_verified':False,'action_calendar_covered':bool(coverage and coverage[0]=='available'),
            'adjustment_note':'Known ex-dates split training windows; economic total-return adjustments and historical membership remain unverified.'}
