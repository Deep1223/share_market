"""Shared holding rules for training labels, replay and running paper positions."""
STRATEGIES = {
    "intraday": {"threshold": .60, "holding_bars": 3},
    "scalping": {"threshold": .65, "holding_bars": 1},
    "options": {"threshold": .65, "holding_bars": 1},
    "futures": {"threshold": .62, "holding_bars": 3},
    "commodities": {"threshold": .62, "holding_bars": 3},
    "forex": {"threshold": .62, "holding_bars": 3},
    "swing": {"threshold": .60, "holding_bars": 5},
}


def interval_ms(strategy):
    return 3600000 if strategy == "swing" else 60000 if strategy == "scalping" else 300000


def full_bar(row, strategy):
    return row["close_ms"] - row["open_ms"] == interval_ms(strategy) if strategy == "swing" else row["close_ms"] > row["open_ms"]


def exit_index(rows, entry_index, strategy):
    count = 0
    for i in range(entry_index, len(rows)):
        if full_bar(rows[i], strategy):
            count += 1
        if count >= STRATEGIES[strategy]["holding_bars"]:
            return i + 1
    return len(rows)


def completed_holding_bars(rows, opened_ms, as_of_ms, strategy):
    return len({r["open_ms"] for r in rows if r["open_ms"] >= opened_ms and r["close_ms"] <= as_of_ms and full_bar(r, strategy)})


def holding_due(rows, opened_ms, as_of_ms, strategy):
    return completed_holding_bars(rows, opened_ms, as_of_ms, strategy) >= STRATEGIES[strategy]["holding_bars"]


def rules_view(strategy):
    return {**STRATEGIES[strategy], "interval_ms": interval_ms(strategy), "version": "completed-bars-v1",
            "description": "Exit after %s completed %s-minute candles, at the next available executable price. Market closures and missing candles do not count." % (STRATEGIES[strategy]["holding_bars"], interval_ms(strategy)//60000)}
