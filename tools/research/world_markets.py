"""Research for docs/knowledge/08-dollar-index.md, 09-intermarket.md and 10-rates-yields.md: do markets around the
world (the dollar index, the yen, silver, stock indices, US Treasury ETF, US yields, real yields, VIX) or calendar
effects (fixes, month end, payrolls Friday) make the Prediction Lab's models better for XAUUSD, EURUSD and GBPUSD?

The owner asked for this on 2026-11-24 ("world wide kuch bhi mile ... sikhao humare modal ko"), which is the approval
08 and 09 were waiting for. Nothing here changes the app: the extra markets are read only by this script, into
<data folder>/research/world, and never reach the app's database or its live models.

fetch  MT5: USDJPY USDCHF USDCAD USDSEK (with EURUSD and GBPUSD, the ICE dollar index), XAGUSD, US500, DE40, UK100,
       JPN225, TLT (hourly bars, ONE YEAR PER ASK with a pause: on 2026-11-24 a single 99,000-bar ask kept the
       terminal busy for minutes and froze the server's live prices). FRED (no key): DFII10, DGS2, DGS10, T10YIE, VIXCLS.
test   The Prediction Lab protocol (research._partition: fit / selection / calibration / holdout, rollover window out)
       for the pair-context features alone and with each world group; then each new feature's rank correlation with
       the next bar's return, per pair, in both halves of history; then a leak test.
align  Which hour offset best lines XAUUSD's hourly bars up with EURUSD's, month by month.

Usage: python tools/research/world_markets.py fetch [fred] | test [1h|1d] | effects | align
"""
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from app import outbound, research  # noqa: E402
from app.config import MARKET_DIR  # noqa: E402
from app.features import FEATURES  # noqa: E402
from app.mt5_feed import utc_ms  # noqa: E402
from app.research_features import CONTEXT, prepare  # noqa: E402

CACHE = MARKET_DIR / "research" / "world"
MT5 = ["USDJPY", "USDCHF", "USDCAD", "USDSEK", "XAGUSD", "US500", "DE40", "UK100", "JPN225", "TLT"]
FRED = ["DFII10", "DGS2", "DGS10", "T10YIE", "VIXCLS"]
ASSETS = {"usdjpy": "USDJPY", "silver": "XAGUSD", "spx": "US500", "dax": "DE40", "ftse": "UK100",
          "nikkei": "JPN225", "tlt": "TLT"}
DXY = {"EURUSD": -0.576, "USDJPY": 0.136, "GBPUSD": -0.119, "USDCAD": 0.091, "USDSEK": 0.042, "USDCHF": 0.036}
# Return horizons in hourly bars for each interval the lab runs
HORIZONS = {"1h": (1, 4, 24, 120), "1d": (4, 24, 120, 480)}
HOUR = pd.Timedelta(hours=1)


def fetch(only: str = "") -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    if only != "fred":
        fetch_mt5()
    for series in FRED:
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
        for _ in range(3):
            try:
                with outbound.request("fred", "fredgraph_csv", "https://fred.stlouisfed.org", ticker=series) as audit:
                    # FRED answered curl's agent in 0.2 s and left browser-like or custom agents hanging (2026-11-24)
                    request = urllib.request.Request(url, headers={"User-Agent": "curl/8.4.0"})
                    body = urllib.request.urlopen(request, timeout=60).read()
                    days = audit["rows"] = body.count(b"\n") - 1
                break
            except OSError as exc:
                print(f"FRED {series}: {exc}; trying again", flush=True)
                time.sleep(10)
        else:
            raise SystemExit(f"FRED didn't answer for {series}")
        (CACHE / f"{series}.csv").write_bytes(body)
        print(f"FRED {series}: {days} days", flush=True)


def fetch_mt5() -> None:
    import MetaTrader5 as mt5
    if not mt5.initialize(timeout=60_000):
        raise SystemExit(f"MetaTrader 5 isn't ready: {mt5.last_error()}")
    try:
        for symbol in MT5:
            mt5.symbol_select(symbol, True)
            parts = []
            for year in range(2010, datetime.now(timezone.utc).year + 1):
                with outbound.request("mt5_market_data", "copy_rates_range", symbol, symbol=symbol, interval="1h",
                                      period=str(year)) as audit:
                    got = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_H1, datetime(year, 1, 1), datetime(year + 1, 1, 8))
                    audit["rows"] = 0 if got is None else len(got)
                if got is not None and len(got):
                    parts.append(pd.DataFrame({"ts": utc_ms(got["time"]), "close": got["close"]}))
                time.sleep(1)  # leave the terminal free for the server's own asks
            if parts:
                df = pd.concat(parts).drop_duplicates("ts", keep="last").sort_values("ts")
                df.to_csv(CACHE / f"{symbol}_1h.csv", index=False)
                print(f"{symbol}: {len(df)} hourly bars from {pd.to_datetime(df.ts.iloc[0], unit='ms').date()}", flush=True)
    finally:
        mt5.shutdown()


def hourly_closes() -> dict[str, pd.Series]:
    """Every hourly close, indexed by the bar's CLOSE time (when it is known), the three pairs from the app DB."""
    out = {}
    for symbol, g in research.read_candles("1h").groupby("symbol"):
        out[symbol] = pd.Series(g.close.to_numpy(), index=pd.to_datetime(g.ts, unit="ms", utc=True) + HOUR)
    for symbol in MT5:
        path = CACHE / f"{symbol}_1h.csv"
        if path.is_file():
            g = pd.read_csv(path)
            out[symbol] = pd.Series(g.close.to_numpy(), index=pd.to_datetime(g.ts, unit="ms", utc=True) + HOUR)
    return {k: v[~v.index.duplicated()].sort_index() for k, v in out.items()}


def world_features(closes: dict, horizons) -> tuple[pd.DataFrame, list[str]]:
    series = {"eur": closes["EURUSD"], "gbp": closes["GBPUSD"], "gold": closes["XAUUSD"]}
    if all(k in closes for k in DXY):
        legs = pd.concat({k: closes[k] for k in DXY}, axis=1).sort_index().ffill(limit=1).dropna()
        series["usd"] = np.exp(sum(w * np.log(legs[k]) for k, w in DXY.items()))
        # The dollar without the euro: the broad move the euro's own news can't explain
        rest = {k: w for k, w in DXY.items() if k != "EURUSD"}
        series["usd_ex_eur"] = np.exp(sum(w * np.log(legs[k]) for k, w in rest.items()) / sum(abs(w) for w in rest.values()))
    series.update({key: closes[symbol] for key, symbol in ASSETS.items() if symbol in closes})
    cols = {}
    for key, s in series.items():
        logp = np.log(s)
        for h in horizons:
            # Clock-time horizons: a market shut for the weekend is not "one bar ago"
            cols[f"{key}_r{h}"] = pd.Series(logp.to_numpy() - logp.reindex(s.index - h * HOUR).to_numpy(), index=s.index)
        cols[f"{key}_vol"] = logp.diff().rolling(horizons[2]).std()
    if "silver" in series:
        ratio = np.log(series["gold"] / series["silver"]).dropna()
        cols["gold_silver_z"] = (ratio - ratio.rolling(horizons[3]).mean()) / ratio.rolling(horizons[3]).std()
    if "spx" in series and "dax" in series:
        def month_to_date(s):
            return np.log(s / s.groupby([s.index.year, s.index.month]).transform("first"))
        # Melvin & Prins (2015): US stocks beating foreign ones over the month -> dollar selling into month end
        cols["rebalance"] = month_to_date(series["spx"]) - month_to_date(series["dax"])
    world = pd.DataFrame(cols).sort_index()
    world.insert(0, "known_ms", world.index.as_unit("ms").asi8)
    return world.reset_index(drop=True), [c for c in world.columns if c != "known_ms"]


def fred_features() -> tuple[pd.DataFrame | None, list[str]]:
    frames = []
    for series in FRED:
        path = CACHE / f"{series}.csv"
        if path.is_file():
            d = pd.read_csv(path, na_values=".")
            frames.append(pd.Series(d.iloc[:, 1].to_numpy(), index=pd.to_datetime(d.iloc[:, 0]), name=series))
    if len(frames) < len(FRED):
        return None, []
    macro = pd.concat(frames, axis=1).dropna(how="all").ffill(limit=5)
    m = pd.DataFrame({"real10_chg1": macro.DFII10.diff(), "real10_chg5": macro.DFII10.diff(5),
                      "us2y_chg5": macro.DGS2.diff(5), "curve": macro.DGS10 - macro.DGS2,
                      "breakeven_chg5": macro.T10YIE.diff(5), "vix": macro.VIXCLS, "vix_chg5": macro.VIXCLS.diff(5)})
    # FRED was 2-3 weekdays behind on 2026-11-23: a value dated D counts as known 2 weekdays later, 23:00 UTC
    known = (m.index + pd.offsets.BDay(2)).tz_localize("UTC") + pd.Timedelta(hours=23)
    names = list(m.columns)
    m = m.reset_index(drop=True)
    m.insert(0, "known_ms", known.as_unit("ms").asi8)
    return m, names


def calendar_features(frame: pd.DataFrame) -> list[str]:
    at = pd.to_datetime(frame.available_ts, unit="ms", utc=True)
    for name, tz, minute in (("ldn_fix", "Europe/London", 960), ("ecb_fix", "Europe/Berlin", 855), ("tky_fix", "Asia/Tokyo", 595)):
        local = at.dt.tz_convert(tz)
        frame[f"to_{name}"] = (minute - (local.dt.hour * 60 + local.dt.minute)) % 1440
    london = at.dt.tz_convert("Europe/London").dt.tz_localize(None)
    month_end = london.dt.normalize() + pd.offsets.BMonthEnd(0)
    frame["bdays_to_month_end"] = np.busday_count(london.dt.date.to_numpy().astype("datetime64[D]"),
                                                  month_end.dt.date.to_numpy().astype("datetime64[D]"))
    frame["first_friday"] = ((london.dt.day_of_week == 4) & (london.dt.day <= 7)).astype(int)  # US payrolls, usually
    return ["to_ldn_fix", "to_ecb_fix", "to_tky_fix", "bdays_to_month_end", "first_friday"]


def build(interval: str, closes=None, now_ms=None) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    closes = closes or hourly_closes()
    frame, _ = prepare(research.read_candles(interval), interval, now_ms)
    frame = frame.sort_values("available_ts").reset_index(drop=True)
    frame["available_ts"] = frame.available_ts.astype("int64")
    world, names = world_features(closes, HORIZONS[interval])
    tolerance = 6 * 3_600_000 if interval == "1h" else 4 * 86_400_000
    frame = pd.merge_asof(frame, world, left_on="available_ts", right_on="known_ms", direction="backward",
                          tolerance=tolerance).drop(columns="known_ms")
    macro, macro_names = fred_features()
    if macro is not None:
        frame = pd.merge_asof(frame, macro.sort_values("known_ms"), left_on="available_ts", right_on="known_ms",
                              direction="backward", tolerance=7 * 86_400_000).drop(columns="known_ms")
    groups = {
        "+dollar": [c for c in names if c.startswith(("usd_", "usd_ex_eur_", "usdjpy_", "eur_", "gbp_", "gold_r", "gold_vol"))],
        "+risk": [c for c in names if c.startswith(("spx_", "dax_", "ftse_", "nikkei_", "tlt_", "rebalance"))],
        "+silver": [c for c in names if c.startswith(("silver_", "gold_silver"))],
        "+rates_fred": macro_names,
        "+calendar": calendar_features(frame),
    }
    groups["+all_world"] = [c for g in groups.values() for c in g]
    return frame, groups


def leak_test(interval: str) -> None:
    """Features at a decision time must not change when every price after it changes."""
    closes = hourly_closes()
    frame, groups = build(interval, closes)
    cut = frame.available_ts.iloc[int(len(frame) * .8)]
    changed = {k: v.where(v.index.as_unit("ms").asi8 <= cut, v * 1.05) for k, v in closes.items()}
    later, _ = build(interval, changed)
    columns = groups["+all_world"]
    a = frame[frame.available_ts <= cut].set_index(["symbol", "available_ts"])[columns]
    b = later.set_index(["symbol", "available_ts"]).reindex(a.index)[columns]
    moved = int((~np.isclose(a.to_numpy(float), b.to_numpy(float), equal_nan=True)).sum())
    print(f"leak test: {moved} feature values before the cut moved when later prices changed (must be 0)")


def test(interval: str) -> None:
    frame, groups = build(interval)
    print("coverage %:", {c: round(100 * float(frame[c].notna().mean())) for c in groups["+all_world"]})
    rows = frame.dropna(subset=["label", "label_end_ts", "ret_12", "volatility_12", "ret_96"])
    if interval == "1h":
        rows = rows[rows.date.isin(sorted(rows.date.unique())[-1260:])]  # the lab's default history
    blocks, split = research._partition(rows)
    print("split:", {k: f"{v['from']}..{v['until']} ({v['rows']} rows)" for k, v in split.items()})
    base = FEATURES + CONTEXT
    train = pd.concat([blocks["fit"], blocks["selection"]])
    prior = float(train.label.mean())
    test_rows, y = blocks["holdout"], blocks["holdout"].next_ret.to_numpy()
    for name, extra in {"pair_context": [], **groups}.items():
        features = base + extra
        p_sel = research._fit(blocks["fit"], features).predict(blocks["selection"][features])
        sel_prior = np.mean((blocks["fit"].label.mean() - blocks["selection"].label) ** 2)
        model = research._fit(train, features)
        cal = research.fit_calibrator(blocks["calibration"].label, model.predict(blocks["calibration"][features]))
        h = research.metrics(test_rows, research.calibrated(model.predict(test_rows[features]), cal), prior,
                             research.DEFAULT_COSTS)
        low, high = (research._fit(train, features, "quantile", a).predict(test_rows[features]) for a in (.1, .9))
        pinball = np.mean([np.mean(np.maximum(a * (y - q), (a - 1) * (y - q))) for a, q in ((.1, low), (.9, high))])
        print(f"{name:13s} selection skill {100 * (1 - np.mean((p_sel - blocks['selection'].label) ** 2) / sel_prior):+.2f}%"
              f"  holdout skill {100 * h['brier_skill']:+.2f}% CI(e-4) {[round(x * 1e4, 1) for x in h['brier_gain_ci']]}"
              f"  hit {h['accuracy']:.1f}%  trades {h['trades']}  range pinball {1e4 * pinball:.3f} bps", flush=True)
    # One feature at a time: rank correlation with the next bar's return, per pair, in each half of history
    out = []
    for symbol, g in frame.dropna(subset=["next_ret"]).groupby("symbol"):
        for c in groups["+all_world"]:
            x = g[[c, "next_ret"]].dropna()
            if len(x) < 300 or x[c].nunique() < 3:
                continue
            halves = [h[c].rank().corr(h.next_ret.rank()) for h in (x.iloc[:len(x) // 2], x.iloc[len(x) // 2:])]
            ic = x[c].rank().corr(x.next_ret.rank())
            q = pd.qcut(x[c].rank(method="first"), 5, labels=False)
            out.append((symbol, c, len(x), ic, ic * np.sqrt(len(x)), *halves,
                        1e4 * (x.next_ret[q == 4].mean() - x.next_ret[q == 0].mean())))
    ics = pd.DataFrame(out, columns=["pair", "feature", "n", "ic", "t", "ic_1st_half", "ic_2nd_half", "top_minus_bottom_bps"])
    ics = ics.reindex(ics.t.abs().sort_values(ascending=False).index)
    print(ics.head(12).round(3).to_string(index=False))
    steady = ics[(ics.t.abs() > 3) & (np.sign(ics.ic_1st_half) == np.sign(ics.ic_2nd_half))]
    print(f"{len(ics)} tests; |t| > 3 with the same sign in both halves: {len(steady)}; largest top-minus-bottom-fifth "
          f"move among them: {steady.top_minus_bottom_bps.abs().max() if len(steady) else 0:.2f} bps (costs: 2-3 bps)")
    leak_test(interval)


def align() -> None:
    closes = hourly_closes()
    r = pd.DataFrame({k: np.log(closes[k]).diff() for k in ("XAUUSD", "EURUSD")})
    for year, g in r.groupby(r.index.year):
        best = [max(range(-2, 3), key=lambda lag, m=m: m.XAUUSD.corr(m.EURUSD.shift(lag)))
                for _, m in g.groupby(g.index.month)]
        print(year, " ".join(f"{b:+d}" for b in best))


def _at(s: pd.Series, when: pd.Timestamp) -> float:
    """The last close known at `when`, if it is at most 3 hours old."""
    i = s.index.searchsorted(when, side="right") - 1
    return float(s.iloc[i]) if i >= 0 and when - s.index[i] <= 3 * HOUR else np.nan


def _row(label: str, bps: pd.Series, cost: float) -> str:
    bps = bps.dropna()
    t = bps.mean() / bps.std() * np.sqrt(len(bps))
    years = bps.groupby(bps.index.year).mean()
    return (f"{label:44s} n {len(bps):5d}  mean {bps.mean():+6.2f} bps  t {t:+5.2f}  years up {int((years > 0).sum())}/"
            f"{len(years)}  after cost {bps.mean() - cost:+6.2f} bps")


def effects() -> None:
    """Published effects as plain trades: gold's Asian-hours rise (Blose, Gondhalekar & Kort 2018), the session
    drifts of the two currency pairs, and month-end rebalancing (Melvin & Prins 2015)."""
    closes = hourly_closes()
    days = pd.bdate_range("2010-12-13", pd.Timestamp.now(tz="UTC").date() - pd.Timedelta(days=1), tz="UTC")
    for symbol in ("XAUUSD", "EURUSD", "GBPUSD"):
        for name, start, end in (("Asia 00-07 UTC", 0, 7), ("London 07-13 UTC", 7, 13), ("New York 13-19 UTC", 13, 19)):
            moves = pd.Series([1e4 * (_at(closes[symbol], d + end * HOUR) / _at(closes[symbol], d + start * HOUR) - 1)
                               for d in days], index=days)
            print(_row(f"{symbol} {name}", moves, research.DEFAULT_COSTS[symbol]))
    # Last weekday of each month: month-to-date US500 minus DE40, read at 09:00 London; trade 09:00-16:00 London
    # in the direction the paper predicts (US stocks ahead -> dollar sold -> the pair rises).
    last = pd.Series(days).groupby([days.year, days.month]).max()
    for symbol in ("EURUSD", "GBPUSD", "XAUUSD"):
        signed = {}
        for day in last:
            nine = pd.Timestamp(day.date()).tz_localize("Europe/London") + 9 * HOUR
            first = pd.Timestamp(day.year, day.month, 1, tz="Europe/London") + 9 * HOUR
            signal = np.log(_at(closes["US500"], nine) / _at(closes["US500"], first)) \
                - np.log(_at(closes["DE40"], nine) / _at(closes["DE40"], first))
            move = 1e4 * (_at(closes[symbol], nine + 7 * HOUR) / _at(closes[symbol], nine) - 1)
            signed[day] = np.sign(signal) * move
        print(_row(f"{symbol} month end, with the rebalancing signal", pd.Series(signed), research.DEFAULT_COSTS[symbol]))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "test"
    if command == "fetch":
        fetch(sys.argv[2] if len(sys.argv) > 2 else "")
    elif command == "align":
        align()
    elif command == "effects":
        effects()
    else:
        test(sys.argv[2] if len(sys.argv) > 2 else "1h")
