"""Broker execution evidence. An acknowledgement is never a fill or protective stop.

OpenAlgo's generic placeorder endpoint creates a standalone order. This adapter has no
verified atomic entry/protection capability, so live entries stay disabled. Do not enable
that capability with a setting: a future adapter must verify fills, stops and exposure.
"""
import json
import math
import uuid
from datetime import datetime, timezone

from .days import IST

POLICY = "broker-protection-v1"
ENTRY_BLOCK = ("LIVE entries are disabled: the OpenAlgo adapter has no verified broker-held "
               "protective stop or live risk-budget enforcement. Paper trust and live_ok cannot "
               "override this. Existing positions can still be reduced or closed.")


def capabilities():
    return {"policy": POLICY, "live_entries_allowed": False, "broker_held_protection": False,
            "live_risk_budget_verified": False, "entry_block_reason": ENTRY_BLOCK,
            "analyze_risk_basis": "OpenAlgo simulation",
            "actual_costs": "Unmeasured until execution charges and decision quotes are reconciled"}


def whole(value, name="quantity", positive=False):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number")
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name} must be a whole number") from exc
    if not math.isfinite(n) or not n.is_integer() or abs(n) > 1_000_000_000 or (positive and n <= 0):
        raise ValueError(f"Invalid {name}")
    return int(n)


def reducing(held, wanted):
    return abs(wanted) < abs(held) and (wanted == 0 or (wanted > 0) == (held > 0))


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS broker_execution_intents (
      id TEXT PRIMARY KEY, created_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL,
      mode TEXT NOT NULL, pair TEXT NOT NULL, symbol TEXT NOT NULL, exchange TEXT NOT NULL,
      side TEXT NOT NULL, quantity INTEGER NOT NULL, opening INTEGER NOT NULL,
      reason TEXT NOT NULL, state TEXT NOT NULL, orderid TEXT, filled_quantity INTEGER,
      average_price REAL, provider_ms INTEGER, risk_snapshot TEXT NOT NULL,
      actual_cost_status TEXT NOT NULL, message TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_broker_intent_symbol ON broker_execution_intents(symbol,state)")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_unresolved_broker_order ON broker_execution_intents(symbol,mode)
                    WHERE state NOT IN ('complete','rejected','cancelled')""")
    conn.execute("""CREATE TABLE IF NOT EXISTS broker_actual_charges (
                    intent_id TEXT PRIMARY KEY REFERENCES broker_execution_intents(id),
                    charges_inr REAL NOT NULL, statement_ref TEXT NOT NULL)""")


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def pending(conn, symbol, mode):
    ensure(conn)
    return conn.execute("SELECT id,orderid,state FROM broker_execution_intents WHERE symbol=? AND mode=? "
                        "AND state NOT IN ('complete','rejected','cancelled') ORDER BY created_ms",
                        (symbol, mode)).fetchall()


def create_intent(conn, mode, contract, side, quantity, opening, reason, snapshot):
    ensure(conn)
    quantity = whole(quantity, positive=True)
    if mode not in ('live', 'analyze') or side not in ('BUY', 'SELL'):
        raise ValueError('Invalid order mode or side')
    stamp, key = now_ms(), uuid.uuid4().hex
    with conn:
        conn.execute("INSERT INTO broker_execution_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (key, stamp, stamp, mode, contract['pair'], contract['symbol'], contract['exchange'], side,
                      quantity, int(opening), reason, 'intent', None, None, None, None,
                      json.dumps(snapshot, allow_nan=False), 'unmeasured', ''))
    return key


def acknowledge(conn, key, orderid):
    if not isinstance(orderid, str) or not orderid.strip():
        raise ValueError('Provider acknowledgement omitted the order ID; reconcile before retrying')
    with conn:
        conn.execute("UPDATE broker_execution_intents SET state='acknowledged',orderid=?,updated_ms=? WHERE id=?",
                     (orderid.strip(), now_ms(), key))


def uncertain(conn, key, message):
    with conn:
        conn.execute("UPDATE broker_execution_intents SET state='unknown',message=?,updated_ms=? WHERE id=?",
                     (str(message)[:300], now_ms(), key))


def reconcile(conn, key, data, stamp=None):
    """Validate official orderstatus fields; partial/cancelled fills require explicit quantity.

    https://docs.openalgo.in/api-documentation/v1/orders-api/orderstatus
    The provider only populates average_price on complete orders. No invented fees,
    slippage, partial-fill prices, or guaranteed stop execution are recorded here.
    """
    ensure(conn)
    columns = [r[1] for r in conn.execute('PRAGMA table_info(broker_execution_intents)')]
    record = conn.execute('SELECT * FROM broker_execution_intents WHERE id=?', (key,)).fetchone()
    if not record:
        raise ValueError('Unknown execution intent')
    row = dict(zip(columns, record))
    stamp = now_ms() if stamp is None else whole(stamp, 'receipt timestamp', positive=True)
    for field, expected in [('orderid', row['orderid']), ('symbol', row['symbol']),
                            ('exchange', row['exchange']), ('action', row['side']), ('product', 'NRML')]:
        if data.get(field) != expected or expected is None:
            raise ValueError(f'Order reconciliation {field} mismatch')
    quantity = whole(data.get('quantity'), positive=True)
    if quantity != row['quantity']:
        raise ValueError('Order reconciliation quantity mismatch')
    try:
        provider = datetime.strptime(data['timestamp'], '%d-%b-%Y %H:%M:%S').replace(tzinfo=IST)
        provider_ms = int(provider.timestamp() * 1000)
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError('Missing or invalid provider order timestamp') from exc
    if not row['created_ms'] - 120_000 <= provider_ms <= stamp + 5000:
        raise ValueError('Provider order timestamp outside the intent/receipt window')
    state = data.get('order_status')
    if state not in ('complete', 'open', 'pending', 'rejected', 'cancelled'):
        raise ValueError('Unknown broker order status')
    filled, price = None, None
    if state == 'complete':
        filled = quantity
        price = float(data.get('average_price') or 0)
        if not math.isfinite(price) or price <= 0:
            raise ValueError('A complete order needs a finite positive execution price')
    elif state in ('cancelled', 'rejected'):
        # Generic orderstatus does not guarantee whether a cancelled order partly filled.
        filled = whole(data.get('filled_quantity'), 'filled quantity')
        if filled != 0:
            raise ValueError('Cancelled/rejected partial fill requires trade-book reconciliation')
    stored = state if state in ('complete', 'cancelled', 'rejected') else 'acknowledged'
    with conn:
        conn.execute("UPDATE broker_execution_intents SET state=?,filled_quantity=?,average_price=?,provider_ms=?,"
                     "updated_ms=?,message='',actual_cost_status=? WHERE id=?",
                     (stored, filled, price, provider_ms, stamp,
                      'simulated_fill_costs_unmeasured' if row['mode'] == 'analyze' and filled else
                      'fill_confirmed_costs_unmeasured' if filled else 'unmeasured', key))
    return stored


def recent(conn, limit=30):
    ensure(conn)
    cursor = conn.execute("SELECT id,created_ms,mode,pair,symbol,side,quantity,state,orderid,filled_quantity,"
                          "average_price,provider_ms,actual_cost_status,message,risk_snapshot,charges_inr "
                          "FROM broker_execution_intents LEFT JOIN broker_actual_charges ON intent_id=id "
                          "ORDER BY created_ms DESC LIMIT ?", (limit,))
    names = [c[0] for c in cursor.description]
    rows = [dict(zip(names, row)) for row in cursor]
    for row in rows:
        snap = json.loads(row.pop("risk_snapshot"))
        price = snap.get("ask" if row["side"] == "BUY" else "bid")
        row["slippage_bps"] = None
        if row["average_price"] and price:
            side = 1 if row["side"] == "BUY" else -1
            row["slippage_bps"] = side * (row["average_price"] / price - 1) * 10000
        if row["charges_inr"] is not None:
            row["actual_cost_status"] = "charges_from_statement"
    return rows


def record_charges(conn, orderid, symbol, charges_inr, statement_ref):
    """Attach a final contract-note charge to a matched live fill, idempotently."""
    ensure(conn)
    if not math.isfinite(charges_inr) or charges_inr < 0 or not statement_ref.strip():
        raise ValueError("Supply finite nonnegative INR charges and a statement reference")
    rows = conn.execute("SELECT id FROM broker_execution_intents WHERE orderid=? AND symbol=? "
                        "AND mode='live' AND state='complete'", (orderid, symbol)).fetchall()
    if len(rows) != 1:
        raise ValueError("A unique reconciled live fill is required")
    with conn:
        key = rows[0][0]
        conn.execute("INSERT OR IGNORE INTO broker_actual_charges VALUES(?,?,?)", (key, charges_inr, statement_ref))
        stored = conn.execute("SELECT charges_inr,statement_ref FROM broker_actual_charges WHERE intent_id=?", (key,)).fetchone()
        if tuple(stored) != (charges_inr, statement_ref):
            raise ValueError("A different charge was already recorded for this fill")


if __name__ == "__main__":
    import argparse
    from contextlib import closing
    from .db import connect
    parser = argparse.ArgumentParser(description="Record broker contract-note charges against a confirmed live fill.")
    parser.add_argument("orderid")
    parser.add_argument("symbol")
    parser.add_argument("charges_inr", type=float)
    parser.add_argument("statement_ref")
    args = parser.parse_args()
    with closing(connect()) as conn:
        record_charges(conn, args.orderid, args.symbol, args.charges_inr, args.statement_ref)
