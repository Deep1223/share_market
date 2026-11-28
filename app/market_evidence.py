"""Observed bid/ask context and versioned economic events. Quotes are samples, never broker fills."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from . import autopilot_store as store
from .config import TICKERS

MAX_QUOTE_AGE = 90_000
SLIPPAGE_BPS = 1.0  # round-trip assumption, frozen with each decision; not a measured fill
COMMISSION_BPS = 0.0  # explicitly assumed; spread is taken from observed bid/ask on both sides


def record_quote(symbol, quote, received_at=None):
    received_at = store.now_ms() if received_at is None else received_at
    bid, ask, stamp = float(quote['bid']), float(quote['ask']), int(quote['time'])
    if symbol not in TICKERS or not all(math.isfinite(x) for x in (bid, ask)) or not 0 < bid <= ask:
        raise ValueError('Invalid bid/ask quote')
    if not 0 <= received_at - stamp <= MAX_QUOTE_AGE:
        raise ValueError('Quote clock mismatch or stale quote')
    with store.connect() as conn:
        conn.execute('INSERT OR IGNORE INTO market_quotes(symbol,quote_ts,received_at,bid,ask,source) VALUES (?,?,?,?,?,?)',
                     (symbol, stamp, received_at, bid, ask, 'mt5_observed'))
        store.put(conn, 'bidask_last_received', received_at)


def microstructure_context(conn, symbol, now):
    """Point-in-time features from sampled quotes, clearly separated from a true tick tape."""
    rows = conn.execute(
        "SELECT quote_ts,bid,ask FROM market_quotes WHERE symbol=? AND quote_ts<=? AND received_at<=? "
        "AND quote_ts>=? ORDER BY quote_ts,id", (symbol, now, now, now - 15 * 60_000)).fetchall()
    if not rows:
        return {"state": "missing", "as_of": now, "source": "sampled_quotes_not_tick_tape"}
    stamps = np.array([int(row["quote_ts"]) for row in rows], dtype=np.int64)
    bid = np.array([float(row["bid"]) for row in rows])
    ask = np.array([float(row["ask"]) for row in rows])
    mid = (bid + ask) / 2
    spread = (ask / bid - 1) * 10000
    def count(minutes):
        return int(np.sum(stamps >= now - minutes * 60_000))
    def speed(minutes):
        eligible = np.flatnonzero(stamps >= now - minutes * 60_000)
        if not len(eligible) or mid[eligible[0]] <= 0:
            return None
        return float(abs(mid[-1] / mid[eligible[0]] - 1) * 10000 / minutes)
    spread_std = float(spread.std())
    return {"state": "current" if now - int(stamps[-1]) <= MAX_QUOTE_AGE else "stale", "as_of": now,
            "last_quote_ts": int(stamps[-1]), "source": "sampled_quotes_not_tick_tape",
            "spread_bps": float(spread[-1]), "spread_mean_15m_bps": float(spread.mean()),
            "spread_z_15m": float((spread[-1] - spread.mean()) / spread_std) if spread_std > 0 else 0.,
            "quote_count_1m": count(1), "quote_count_5m": count(5), "quote_count_15m": count(15),
            "price_speed_1m_bps_per_min": speed(1), "price_speed_5m_bps_per_min": speed(5)}


def _finite(value):
    """JSON-safe copy: NaN or infinite numbers become None instead of failing the decision record."""
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, np.integer):
        return int(value)
    return value


def calendar_features(context):
    """Numeric release timing/surprise summary from vintages already available at the decision time."""
    upcoming = context.get("upcoming", [])
    released = context.get("released", [])
    high = [row for row in upcoming if int(row.get("importance") or 0) >= 3]
    surprise = []
    for row in released:
        actual, forecast = row.get("actual"), row.get("forecast")
        if actual is None or forecast is None:
            continue
        scale = max(abs(float(forecast)), abs(float(row.get("previous") or 0)), 1e-9)
        surprise.append((float(actual) - float(forecast)) / scale)
    return {"minutes_to_high_impact": min(((row["scheduled_at"] - context["as_of"]) / 60_000 for row in high),
                                           default=None),
            "recent_release_count": len(released), "recent_surprise_count": len(surprise),
            "recent_surprise_mean": float(np.mean(surprise)) if surprise else None,
            "recent_surprise_max_abs": float(np.max(np.abs(surprise))) if surprise else None}


def calendar_file():
    return Path(os.environ.get('CANDLECAST_CALENDAR_FILE') or
                Path(os.environ.get('APPDATA', str(Path.home()))) / 'MetaQuotes/Terminal/Common/Files/candlecast_calendar_live.csv')


def ingest_calendar(path=None, now=None):
    """First local receipt is availability. A historical/revised export is never backdated to its event time."""
    now = store.now_ms() if now is None else now
    path = Path(path or calendar_file())
    if not path.is_file():
        with store.connect() as conn:
            store.put(conn, 'calendar_feed', {'state': 'awaiting_bridge', 'at': now, 'file': path.name})
        return 0
    def number(value):
        if not value:
            return None
        value = float(value)
        if not math.isfinite(value):
            raise ValueError('Non-finite calendar value')
        return value
    rows = []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream, delimiter=';'):
            if row['currency'] not in ('USD', 'EUR', 'GBP'):
                continue
            observed = int(row['observed_utc_ms'])
            if observed > now + 5000 or observed <= 0:
                raise ValueError('Invalid calendar observation clock')
            if 'scheduled_utc_ms' not in row:
                from .mt5_feed import utc_ms
                row['scheduled_utc_ms']=str(int(utc_ms([int(row['scheduled_server_seconds'])])[0]))
            # The stable content hash ignores poll time; only actual changes create a new vintage.
            body = {k:v for k,v in row.items() if k != 'observed_utc_ms'}
            digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
            rows.append((row['value_id'], row['event_id'], int(row['scheduled_utc_ms']), row['currency'],
                         row['event'], int(row['importance']), now, observed, number(row['actual']),
                         number(row['forecast']), number(row['previous']), row.get('revision',''), digest))
    with store.connect() as conn:
        count = 0
        for row in rows:
            last_row=conn.execute('SELECT fingerprint FROM calendar_vintages WHERE value_id=? ORDER BY id DESC LIMIT 1',(row[0],)).fetchone()
            if last_row and last_row[0].split(':')[0]==row[-1]:
                continue
            versioned=(*row[:-1],row[-1]+':'+str(now))
            conn.execute('INSERT INTO calendar_vintages(value_id,event_id,scheduled_at,currency,name,importance,'
                         'observed_at,provider_observed_at,actual,forecast,previous,revision,fingerprint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',versioned)
            count += 1
        last = max((r[7] for r in rows), default=0)
        store.put(conn, 'calendar_feed', {'state': 'current' if now-last < 180_000 else 'stale',
                                        'at': now, 'provider_observed_at': last, 'new_vintages': count, 'file': path.name})
    return count


def event_context(conn, symbol, now):
    currencies = ('USD', 'EUR' if symbol == 'EURUSD' else 'GBP' if symbol == 'GBPUSD' else 'USD')
    rows = conn.execute('SELECT * FROM calendar_vintages WHERE id IN (SELECT MAX(id) FROM calendar_vintages '
                        'WHERE observed_at<=? AND currency IN (?,?) GROUP BY value_id)', (now, *currencies)).fetchall()
    upcoming = [dict(r) for r in rows if now <= r['scheduled_at'] <= now + 3_600_000]
    recent = [dict(r) for r in rows if now - 3_600_000 <= r['scheduled_at'] <= now and r['actual'] is not None]
    context = {'as_of': now, 'feed': store.get(conn,'calendar_feed',{'state':'awaiting_bridge'}),
               'upcoming': upcoming, 'released': recent}
    context['features'] = calendar_features(context)
    return context


def context(conn, row, interval, frame, now):
    old = conn.execute('SELECT * FROM decision_context WHERE symbol=? AND interval=? AND source_ts=?',
                       (row.symbol, interval, int(row.ts))).fetchone()
    if old:
        return old
    quote = conn.execute('SELECT * FROM market_quotes WHERE symbol=? AND quote_ts>=? AND quote_ts<=? '
                         'AND received_at<=? ORDER BY quote_ts DESC,id DESC LIMIT 1',
                         (row.symbol, max(int(row.available_ts), now-MAX_QUOTE_AGE), now, now)).fetchone()
    if not quote:
        return None
    past = frame[(frame.symbol == row.symbol) & (frame.label_end_ts <= row.available_ts)].label.dropna().tail(1000)
    prior = float(past.mean()) if len(past) else .5
    calendar = event_context(conn, row.symbol, now)
    # Collection-only context. A failure here is recorded as such and never stops the forecast it accompanies.
    try:
        calendar["microstructure"] = _finite(microstructure_context(conn, row.symbol, now))
    except Exception as exc:
        calendar["microstructure"] = {"state": "error", "as_of": now, "error": type(exc).__name__}
    try:
        from . import external_context
        calendar["external"] = _finite(external_context.asof(conn, now))
    except Exception as exc:
        calendar["external"] = {"state": "error", "as_of": now, "error": type(exc).__name__}
    conn.execute('INSERT OR IGNORE INTO decision_context VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                 (row.symbol, interval, int(row.ts), now, quote['quote_ts'], quote['received_at'], quote['bid'], quote['ask'],
                  prior, SLIPPAGE_BPS, COMMISSION_BPS, json.dumps(_finite(calendar), allow_nan=False)))
    return conn.execute('SELECT * FROM decision_context WHERE symbol=? AND interval=? AND source_ts=?',
                        (row.symbol,interval,int(row.ts))).fetchone()


def execution(conn, forecast, now):
    context_row = conn.execute('SELECT * FROM decision_context WHERE symbol=? AND interval=? AND source_ts=? '
                         'AND recorded_at<=?', (forecast['symbol'],forecast['interval'],forecast['source_ts'],forecast['issued_at'])).fetchone()
    # All compared models enter on the same first observed quote AFTER the last forecast was issued.
    # A pre-inference context quote is information, not an executable entry price.
    last_issue = conn.execute('SELECT MAX(issued_at) FROM forecasts WHERE symbol=? AND interval=? AND source_ts=?',
                             (forecast['symbol'],forecast['interval'],forecast['source_ts'])).fetchone()[0]
    entry = conn.execute('SELECT * FROM market_quotes WHERE symbol=? AND quote_ts>=? AND quote_ts<=? '
                         'AND received_at<=? ORDER BY quote_ts,id LIMIT 1',
                         (forecast['symbol'],last_issue,min(last_issue+MAX_QUOTE_AGE,forecast['target_end']-1),now)).fetchone()
    exit_quote = conn.execute('SELECT * FROM market_quotes WHERE symbol=? AND quote_ts>=? AND quote_ts<=? '
                              'AND received_at<=? ORDER BY quote_ts,id LIMIT 1',
                              (forecast['symbol'],forecast['target_end'],min(now,forecast['target_end']+MAX_QUOTE_AGE),now)).fetchone()
    net = stress = None
    status = 'missing_decision_context' if context_row is None else 'missing_entry_quote' if entry is None else 'missing_exit_quote' if exit_quote is None else 'verified_quote_estimate'
    if status == 'verified_quote_estimate':
        side = 1 if forecast['prob_up'] >= .5 else -1
        start = entry['ask'] if side == 1 else entry['bid']
        end = exit_quote['bid'] if side == 1 else exit_quote['ask']
        gross = side * (end / start - 1) * 10000
        extra = context_row['slippage_bps'] + context_row['commission_bps']
        net = gross - extra
        entry_mid, exit_mid = (entry['bid']+entry['ask'])/2, (exit_quote['bid']+exit_quote['ask'])/2
        spread_cost = max(0., side * (exit_mid/entry_mid-1)*10000 - gross)
        stress = net - spread_cost - extra
        conn.execute('INSERT OR IGNORE INTO execution_entries VALUES (?,?,?,?,?)',
                     (forecast['id'],entry['bid'],entry['ask'],entry['quote_ts'],entry['received_at']))
    conn.execute('INSERT OR IGNORE INTO execution_results VALUES (?,?,?,?,?,?,?,?)',
                 (forecast['id'], exit_quote['bid'] if exit_quote else None, exit_quote['ask'] if exit_quote else None,
                  exit_quote['quote_ts'] if exit_quote else None, exit_quote['received_at'] if exit_quote else None, net, stress, status))


def status(conn):
    now = store.now_ms()

    def safe(read):
        try:
            return _finite(read())
        except Exception as exc:
            return {'state': 'error', 'as_of': now, 'error': type(exc).__name__}
    from . import external_context
    return {'bidask_last_received':store.get(conn,'bidask_last_received'),
            'quotes':conn.execute('SELECT COUNT(*) FROM market_quotes').fetchone()[0],
            'microstructure':{symbol:safe(lambda symbol=symbol: microstructure_context(conn,symbol,now)) for symbol in TICKERS},
            'calendar':store.get(conn,'calendar_feed',{'state':'awaiting_bridge'}),
            'external':safe(lambda: external_context.asof(conn,now)),
            'event_vintages':conn.execute('SELECT COUNT(*) FROM calendar_vintages').fetchone()[0],
            'slippage_bps_assumed':SLIPPAGE_BPS,'commission_bps_assumed':COMMISSION_BPS,
            'scope':'Observed bid/ask samples; slippage and commission assumptions are not actual fills'}
