"""Chart patterns as numbers, for the Prediction Lab (added to every row by research_features.prepare).

What a chart reader looks for, turned into columns on one pair's candles. The model weighs every column itself;
the lab keeps them only if they beat the candidates without them.

BASIC (the checklist from Fidelity's "Identifying Chart Patterns", Kirkpatrick):
- levels: where the close sits in the recent range, breakouts and false breakouts of that range (a false
  breakout is also Wyckoff's spring / upthrust and SMC's liquidity sweep), the previous day's high and low, where
  the close sits in today's range so far;
- structure: confirmed swing highs/lows, higher or lower highs and lows (trend, SMC's BOS/CHoCH; triangle when
  they converge, broadening when they spread), equal highs or lows (double top/bottom, rectangle);
- quiet bars before a move: inside bar, NR4, NR7;
- candles: the two previous bodies, engulfing, pin bar (hammer / shooting star / hanging man), doji, two-bar
  reversal (pipe);
- flag/pennant: a sharp pole followed by a tight pause.
ADVANCED (the rest of the well-known patterns, each with one fixed, objective definition):
- read off the zigzag of confirmed swings: head & shoulders (and inverse) with the distance to its neckline,
  triple top/bottom, double top/bottom confirmed by breaking the swing between the peaks, rising/falling wedge,
  how much the swings are converging (triangles), the share of the last swing given back (Fibonacci
  retracement), the ratios of the last legs (Elliott / harmonic proportions), how many legs in a row the trend has
  made (Elliott wave count, roughly), Gartley / Bat / Butterfly / Crab completions, the distance to the trendlines
  through the last two rising lows and the last two falling highs;
- SMC zones still open: the latest fair value gap and order block in each direction not yet traded through;
- rounding top/bottom (the cup of cup & handle): the curve of a parabola through the last CURVE closes;
- Ichimoku: the close against the cloud, tenkan against kijun;
- candles: harami, morning/evening star, three soldiers/crows, piercing line / dark cloud, tweezers, marubozu,
  outside bar; the gap at the open (forex: the weekend, gold: the daily break).
Wyckoff phases and Elliott wave labels need a reader's judgement; only their measurable parts are here.

Distances are in ATR(14) units, so the three pairs and every interval share one scale. Every value uses only the
candles up to and including its own bar: a swing point counts only once SWING bars to its right have closed.
"""
import numpy as np
import pandas as pd

from .days import CUT_UTC_HOURS

LOOKBACK = 48        # bars in the "recent range" for range position and breakouts
SWING = 3            # bars on each side that make a swing high or low
EQUAL = 0.25         # two swings this many ATRs apart or closer are the same level
POLE, PAUSE = 12, 6  # flag: the pole's length and the pause after it, in bars
CURVE = 40           # bars in the rounding top/bottom fit
DISPLACEMENT = 2.0   # ATRs a three-bar move must cover to leave an order block behind
# Harmonic patterns: AB/XA, BC/AB and AD/XA ranges (the usual Fibonacci ratios, widened a little)
HARMONICS = {
    "gartley": ((.55, .68), (.382, .886), (.74, .83)),
    "bat": ((.382, .5), (.382, .886), (.85, .92)),
    "butterfly": ((.74, .83), (.382, .886), (1.2, 1.7)),
    "crab": ((.382, .618), (.382, .886), (1.55, 1.7)),
}

BASIC = [
    "range_pos", "breakout", "false_breakout", "prev_day_high_atr", "prev_day_low_atr", "day_pos",
    "swing_high_atr", "swing_low_atr", "higher_high", "higher_low", "equal_highs", "equal_lows",
    "inside_bar", "nr4", "nr7",
    "body_atr_1", "body_atr_2", "engulfing", "pin_bar", "doji", "two_bar_reversal",
    "pole_atr", "pause_atr",
]
SWING_PATTERNS = [
    "head_shoulders", "neckline_atr", "triple", "double_break", "wedge", "squeeze", "retrace",
    "leg_ratio_1", "leg_ratio_2", "trend_legs", "harmonic", "trendline_low_atr", "trendline_high_atr",
]
ZONES = ["fvg_bull_atr", "fvg_bear_atr", "ob_bull_atr", "ob_bear_atr"]
ADVANCED = SWING_PATTERNS + ZONES + [
    "curve_atr", "ichimoku_cloud", "tk_cross",
    "harami", "star", "three_soldiers", "piercing", "tweezer", "marubozu", "outside_bar", "gap_atr",
]
PATTERNS = BASIC + ADVANCED


def _swings(price: pd.Series, confirmed: pd.Series) -> tuple[pd.Series, pd.Series]:
    """The last and the one-before-last confirmed swing values, as known at every bar."""
    points = price.shift(SWING).where(confirmed)
    before = points.dropna().shift(1).reindex(points.index)
    return points.ffill(), before.ffill()


def _signed(up: pd.Series, down: pd.Series) -> np.ndarray:
    """+1 where `up`, -1 where `down`, 0 otherwise (or where both)."""
    return up.astype(float).to_numpy() - down.astype(float).to_numpy()


def _curvature(price: pd.Series, window: int) -> pd.Series:
    """The x² coefficient of a least-squares parabola through the last `window` closes, x from -1 to 1: positive is
    a U (rounding bottom, the cup), negative an upside-down U (rounding top)."""
    x = np.linspace(-1, 1, window)
    weights = np.linalg.pinv(np.column_stack([np.ones(window), x, x * x]))[2]
    values = price.to_numpy(float)
    result = np.full(len(values), np.nan)
    if len(values) >= window:
        result[window - 1:] = np.lib.stride_tricks.sliding_window_view(values, window) @ weights
    return pd.Series(result, index=price.index)


def _harmonic(prices: list[float]) -> bool:
    """Whether the five swings X, A, B, C, D have one of the HARMONICS' proportions."""
    x, a, b, c, d = prices
    xa, ab = abs(a - x), abs(b - a)
    if xa <= 0 or ab <= 0:
        return False
    ratios = (ab / xa, abs(c - b) / ab, abs(d - a) / xa)
    return any(all(lo <= r <= hi for r, (lo, hi) in zip(ratios, ranges)) for ranges in HARMONICS.values())


def _swing_patterns(h, l, c, atr, peak, trough) -> dict:
    """Patterns read off the zigzag of swing points, bar by bar, from the swings confirmed by that bar."""
    H, L, C, A = (s.to_numpy(float) for s in (h, l, c, atr))
    PEAK, TROUGH = peak.to_numpy(bool), trough.to_numpy(bool)
    n = len(C)
    out = {name: np.full(n, np.nan) for name in SWING_PATTERNS}
    zigzag = []  # alternating (kind, price, bar): kind +1 for a swing high, -1 for a swing low
    for t in range(n):
        for kind, hit, prices in ((1, PEAK[t], H), (-1, TROUGH[t], L)):
            if not hit:
                continue
            point = (kind, prices[t - SWING], t - SWING)
            if zigzag and zigzag[-1][0] == kind:  # two highs (lows) in a row: the more extreme one stays
                if kind * point[1] > kind * zigzag[-1][1]:
                    zigzag[-1] = point
            else:
                zigzag.append(point)
                del zigzag[:-12]
        a, x = A[t], C[t]
        if len(zigzag) < 2 or not a > 0:
            continue
        prices = [p for _, p, _ in zigzag]
        legs = np.abs(np.diff(prices))
        out["retrace"][t] = (prices[-1] - x) / (prices[-1] - prices[-2]) if prices[-1] != prices[-2] else np.nan
        if len(legs) >= 2 and legs[-2] > 0:
            out["leg_ratio_1"][t] = legs[-1] / legs[-2]
        if len(legs) >= 3 and legs[-3] > 0:
            out["leg_ratio_2"][t] = legs[-2] / legs[-3]
        highs = [(p, i) for k, p, i in zigzag if k == 1]
        lows = [(p, i) for k, p, i in zigzag if k == -1]
        rising = next((m for m in range(len(highs) - 1) if highs[-1 - m][0] <= highs[-2 - m][0]), len(highs) - 1)
        falling = next((m for m in range(len(lows) - 1) if lows[-1 - m][0] >= lows[-2 - m][0]), len(lows) - 1)
        out["trend_legs"][t] = rising - falling
        out["triple"][t] = (float(len(lows) >= 3 and np.ptp([p for p, _ in lows[-3:]]) <= EQUAL * a)
                            - float(len(highs) >= 3 and np.ptp([p for p, _ in highs[-3:]]) <= EQUAL * a))
        if len(highs) >= 2 and len(lows) >= 2:
            (h1, j1), (h2, j2) = highs[-2:]
            (l1, m1), (l2, m2) = lows[-2:]
            before, now = h1 - l1, h2 - l2
            out["squeeze"][t] = now / before if before > 0 else np.nan
            converging = before > 0 and now < .8 * before
            out["wedge"][t] = float(converging and h2 < h1 and l2 < l1) - float(converging and h2 > h1 and l2 > l1)
            if l2 > l1:  # rising support through the last two lows, carried to this bar
                out["trendline_low_atr"][t] = (x - (l1 + (l2 - l1) * (t - m1) / (m2 - m1))) / a
            if h2 < h1:  # falling resistance through the last two highs
                out["trendline_high_atr"][t] = ((h1 + (h2 - h1) * (t - j1) / (j2 - j1)) - x) / a
            dip = min((p for k, p, i in zigzag if k == -1 and j1 < i < j2), default=np.nan)
            pop = max((p for k, p, i in zigzag if k == 1 and m1 < i < m2), default=np.nan)
            out["double_break"][t] = (float(abs(l2 - l1) <= EQUAL * a and x > pop)
                                      - float(abs(h2 - h1) <= EQUAL * a and x < dip))
        out["head_shoulders"][t] = 0.
        for kind in (1, -1):  # 1: head & shoulders top; -1: inverse, at a bottom
            end = max((e for e in range(len(zigzag)) if zigzag[e][0] == kind), default=-1)
            if end < 4:
                continue
            (_, s1, _), (_, n1, i1), (_, head, _), (_, n2, i2), (_, s2, _) = zigzag[end - 4:end + 1]
            if (kind * head > kind * s1 + .5 * a and kind * head > kind * s2 + .5 * a and abs(s1 - s2) <= a
                    and i2 > i1):
                out["head_shoulders"][t] = -kind
                out["neckline_atr"][t] = (x - (n1 + (n2 - n1) * (t - i1) / (i2 - i1))) / a
        out["harmonic"][t] = -zigzag[-1][0] if len(zigzag) >= 5 and _harmonic(prices[-5:]) else 0.
    return out


def _zones(o, h, l, c, atr) -> dict:
    """The latest fair value gap and order block in each direction that price has not traded through yet, as the
    distance from the close to the zone's near edge, in ATRs (negative: the close is inside or past it)."""
    O, H, L, C, A = (s.to_numpy(float) for s in (o, h, l, c, atr))
    n = len(C)
    out = {name: np.full(n, np.nan) for name in ZONES}
    gap_up = gap_down = block_up = block_down = None  # (low, high) of each zone
    for t in range(n):
        if gap_up and L[t] < gap_up[0]:
            gap_up = None
        if gap_down and H[t] > gap_down[1]:
            gap_down = None
        if block_up and L[t] < block_up[0]:
            block_up = None
        if block_down and H[t] > block_down[1]:
            block_down = None
        if t >= 2 and L[t] > H[t - 2]:  # bullish FVG: candle 3's low above candle 1's high
            gap_up = (H[t - 2], L[t])
        if t >= 2 and H[t] < L[t - 2]:
            gap_down = (H[t], L[t - 2])
        a = A[t]
        if t >= 3 and a > 0:
            move = C[t] - O[t - 2]  # a strong three-bar move leaves its last opposite candle as the order block
            if move >= DISPLACEMENT * a:
                k = next((k for k in range(t - 3, max(t - 9, -1), -1) if C[k] < O[k]), None)
                if k is not None:
                    block_up = (L[k], H[k])
            elif move <= -DISPLACEMENT * a:
                k = next((k for k in range(t - 3, max(t - 9, -1), -1) if C[k] > O[k]), None)
                if k is not None:
                    block_down = (L[k], H[k])
        if not a > 0:
            continue
        if gap_up:
            out["fvg_bull_atr"][t] = (C[t] - gap_up[1]) / a
        if gap_down:
            out["fvg_bear_atr"][t] = (gap_down[0] - C[t]) / a
        if block_up:
            out["ob_bull_atr"][t] = (C[t] - block_up[1]) / a
        if block_down:
            out["ob_bear_atr"][t] = (block_down[0] - C[t]) / a
    return out


def trading_day(ts: pd.Series, interval: str) -> pd.Series:
    """CandleCast's day of every bar (09:30 IST to 09:30 IST; the weekend belongs to Friday), as a sortable number.
    A daily bar is its own day."""
    if interval == "1d":
        return pd.Series(np.arange(len(ts)), index=ts.index)
    day = (ts.astype("int64") // 3_600_000 - CUT_UTC_HOURS) // 24  # days since 1970-01-01 04:00 UTC
    weekday = (day + 3) % 7                                          # 1970-01-01 was a Thursday; Monday = 0
    return day - (weekday - 4).clip(lower=0)                         # Saturday -> Friday, Sunday -> Friday


def add(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """One pair's candles (ts, open, high, low, close), sorted by ts, with the PATTERNS columns added."""
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().replace(0, np.nan)
    span = h - l
    body = c - o
    top, bottom = np.maximum(o, c), np.minimum(o, c)
    out = {}

    # Levels: the recent range, and breaking out of it (on the close) or only poking through it (false breakout)
    high_n, low_n = h.rolling(LOOKBACK).max(), l.rolling(LOOKBACK).min()
    out["range_pos"] = (c - low_n) / (high_n - low_n).replace(0, np.nan)
    before_high, before_low = h.shift().rolling(LOOKBACK).max(), l.shift().rolling(LOOKBACK).min()
    known = before_high.notna()
    out["breakout"] = pd.Series(_signed(c > before_high, c < before_low), index=df.index).where(known)
    out["false_breakout"] = pd.Series(_signed((l < before_low) & (c > before_low),     # failed break down: bullish
                                              (h > before_high) & (c < before_high)),  # failed break up: bearish
                                      index=df.index).where(known)

    # The previous day's high and low (complete before today starts), and today's range so far
    day = trading_day(df["ts"], interval)
    keys = day.to_numpy()
    prev_high = day.map(h.groupby(keys).max().shift())
    prev_low = day.map(l.groupby(keys).min().shift())
    out["prev_day_high_atr"] = (prev_high - c) / atr
    out["prev_day_low_atr"] = (c - prev_low) / atr
    run_high, run_low = h.groupby(keys).cummax(), l.groupby(keys).cummin()
    out["day_pos"] = (c - run_low) / (run_high - run_low).replace(0, np.nan)

    # Structure: a swing high is above the SWING bars on its left and not below the SWING bars on its right
    peak = (h.shift(SWING) > h.shift(SWING + 1).rolling(SWING).max()) & (h.shift(SWING) >= h.rolling(2 * SWING + 1).max())
    trough = (l.shift(SWING) < l.shift(SWING + 1).rolling(SWING).min()) & (l.shift(SWING) <= l.rolling(2 * SWING + 1).min())
    swing_high, high_before = _swings(h, peak)
    swing_low, low_before = _swings(l, trough)
    out["swing_high_atr"] = (swing_high - c) / atr
    out["swing_low_atr"] = (c - swing_low) / atr
    out["higher_high"] = np.sign(swing_high - high_before)
    out["higher_low"] = np.sign(swing_low - low_before)
    out["equal_highs"] = ((swing_high - high_before).abs() <= EQUAL * atr).astype(float).where(high_before.notna())
    out["equal_lows"] = ((swing_low - low_before).abs() <= EQUAL * atr).astype(float).where(low_before.notna())

    # Quiet bars, after which a move often starts
    out["inside_bar"] = ((h <= h.shift()) & (l >= l.shift())).astype(float)
    out["nr4"] = (span <= span.rolling(4).min()).astype(float)
    out["nr7"] = (span <= span.rolling(7).min()).astype(float)

    # Candles: the last two bodies (the model combines them with this candle's own body and wicks)
    out["body_atr_1"] = body.shift(1) / atr
    out["body_atr_2"] = body.shift(2) / atr
    engulfs = (top >= top.shift()) & (bottom <= bottom.shift()) & (body.abs() > body.shift().abs())
    out["engulfing"] = _signed(engulfs & (body > 0) & (body.shift() < 0), engulfs & (body < 0) & (body.shift() > 0))
    upper, lower = h - top, bottom - l
    out["pin_bar"] = _signed((lower >= 2 * body.abs()) & (lower >= 0.6 * span),   # hammer: rejected lower prices
                             (upper >= 2 * body.abs()) & (upper >= 0.6 * span))   # shooting star: rejected higher
    out["doji"] = (body.abs() <= 0.1 * span).astype(float)
    where_closed = (c - l) / span.replace(0, np.nan)  # 0 = closed at the low, 1 = at the high
    usual = span.shift(2).rolling(8).mean()
    wide = (span > usual) & (span.shift() > usual)
    out["two_bar_reversal"] = _signed(wide & (where_closed.shift() <= .25) & (where_closed >= .5),
                                      wide & (where_closed.shift() >= .75) & (where_closed <= .5))

    # Flag/pennant: how far the pole ran, and how tight the pause after it is
    out["pole_atr"] = (c.shift(PAUSE) - c.shift(PAUSE + POLE)) / atr
    out["pause_atr"] = (h.rolling(PAUSE).max() - l.rolling(PAUSE).min()) / atr

    # ADVANCED: swing patterns, SMC zones, rounding, Ichimoku
    out.update(_swing_patterns(h, l, c, atr, peak, trough))
    out.update(_zones(o, h, l, c, atr))
    out["curve_atr"] = _curvature(c, CURVE) / atr
    tenkan = (h.rolling(9).max() + l.rolling(9).min()) / 2
    kijun = (h.rolling(26).max() + l.rolling(26).min()) / 2
    span_a = ((tenkan + kijun) / 2).shift(26)  # the cloud drawn 26 bars ahead, so today's cloud is 26 bars old
    span_b = ((h.rolling(52).max() + l.rolling(52).min()) / 2).shift(26)
    cloud_top, cloud_bottom = np.maximum(span_a, span_b), np.minimum(span_a, span_b)
    out["ichimoku_cloud"] = ((c - cloud_top).clip(lower=0) + (c - cloud_bottom).clip(upper=0)) / atr  # 0: inside
    out["tk_cross"] = (tenkan - kijun) / atr

    # ADVANCED candles ("big" and "small" bodies measured in ATRs)
    b1, b2 = body.shift(1), body.shift(2)
    big, small = .6 * atr, .3 * atr
    inside_body = (top <= top.shift()) & (bottom >= bottom.shift())
    out["harami"] = _signed((b1 < -big) & (body > 0) & inside_body, (b1 > big) & (body < 0) & inside_body)
    first_mid = (o.shift(2) + c.shift(2)) / 2
    out["star"] = _signed((b2 < -big) & (b1.abs() < small) & (body > big) & (c > first_mid),   # morning star
                          (b2 > big) & (b1.abs() < small) & (body < -big) & (c < first_mid))   # evening star
    firm = .4 * atr
    out["three_soldiers"] = _signed((body > firm) & (b1 > firm) & (b2 > firm) & (c > c.shift()) & (c.shift() > c.shift(2)),
                                    (body < -firm) & (b1 < -firm) & (b2 < -firm) & (c < c.shift()) & (c.shift() < c.shift(2)))
    last_mid = (o.shift() + c.shift()) / 2
    out["piercing"] = _signed((b1 < -big) & (body > 0) & (c > last_mid) & (c < o.shift()),   # piercing line
                              (b1 > big) & (body < 0) & (c < last_mid) & (c > o.shift()))    # dark cloud cover
    near = .05 * atr
    out["tweezer"] = _signed(((l - l.shift()).abs() <= near) & (b1 < 0) & (body > 0),   # tweezer bottom
                             ((h - h.shift()).abs() <= near) & (b1 > 0) & (body < 0))   # tweezer top
    out["marubozu"] = np.sign(body).where((body.abs() >= .9 * span) & (span >= .5 * atr), 0.)
    out["outside_bar"] = np.sign(body).where((h > h.shift()) & (l < l.shift()), 0.)
    out["gap_atr"] = (o - c.shift()) / atr
    return df.assign(**out)
