"""A pair's trading day, the same for every model, the Scorekeeper and Paper Trading.

A day runs from 09:30 IST (04:00 UTC) to 09:30 IST on the next weekday, so a call made in the morning covers hours
an Indian exchange can trade: NSE's currency futures and MCX's gold are both open at 09:30. (Hourly bars start on
the hour, so 09:30 is the nearest to the 09:00 open.) Friday's day runs to Monday 09:30. A day is dated
by the IST date it starts on. Its daily candle is built from the hourly ones (fetch.daily_from_hourly) and is final
at FINAL_AT on the next weekday, a quarter of an hour after the day's last hour has closed.

Each weekday:
- 09:45 (FINAL_AT): the last day is final. The Scorekeeper scores it; the Chart Model and the Pair Moves Model call
  the new day; the AI Analyst's prompt is ready to copy;
- until 11:00 (FREEZE_AT): pasted AI answers are taken and the Final Prediction may change;
- 11:00: the Final Prediction is fixed and Paper Trading's auto mode follows it;
- 15:30 (CALLS_UNTIL): no new call after this, the day is well under way.
"""
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
STARTS = time(9, 30)        # IST: a day starts (and the one before ends) at 09:30, 04:00 UTC
CUT_UTC_HOURS = 4           # STARTS in UTC, for grouping the hourly bars
FINAL_AT = time(9, 45)      # IST, next weekday: the day's last hourly bar is stored by then
FREEZE_AT = time(11, 0)     # IST: the Final Prediction is fixed; AI answers are taken until then
CALLS_UNTIL = time(15, 30)  # IST: no new call after this


def next_weekday(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def final_day(day: str, now: datetime) -> bool:
    """Whether the daily candle dated `day` is final: its close (the next weekday's 09:30 price) is in."""
    return now >= datetime.combine(next_weekday(date.fromisoformat(day)), FINAL_AT, IST)


def called_day(as_of: str) -> str:
    """The day a call made on the final day `as_of` is for: the next weekday."""
    return next_weekday(date.fromisoformat(as_of)).isoformat()


def freeze_time(as_of: str) -> datetime:
    """When the Final Prediction for the day after `as_of` is fixed, and AI answers for it stop being taken."""
    return datetime.combine(next_weekday(date.fromisoformat(as_of)), FREEZE_AT, IST)


def day_of(ts_ms: int) -> str:
    """The IST date a candle's timestamp falls on: for a daily candle, the day it is."""
    return datetime.fromtimestamp(ts_ms / 1000, IST).date().isoformat()


def calling(now: datetime) -> bool:
    """Whether the models make their calls now: weekdays from FINAL_AT until CALLS_UNTIL."""
    return now.weekday() < 5 and FINAL_AT <= now.time() < CALLS_UNTIL
