import os
from pathlib import Path

# Paths are relative to the project folder, so the pendrive works under any drive letter.
ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = Path(os.environ.get("CANDLECAST_MODELS_DIR") or ROOT / "models")
BACKUP_DIR = Path(os.environ.get("CANDLECAST_BACKUP_DIR") or ROOT / "backups")

# Every database lives in one data folder on this laptop's own disk: the app DB, the lessons database and the
# models' shared memory. Cloudflare R2 can hold a copy that outlives the laptop (app/cloud.py). The 2 TB external
# disk (E:) that held it until 2026-11-22 is gone; its data was not carried over. CANDLECAST_MARKET_DIR overrides it.
# Preview (CANDLECAST_PREVIEW=1): the website only, with no background work and no Health Monitor fixes (app.server)
PREVIEW = os.environ.get("CANDLECAST_PREVIEW") == "1"
LOCAL_DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "candlecast" / "data"
MARKET_DIR = Path(os.environ.get("CANDLECAST_MARKET_DIR") or LOCAL_DATA)
# The app DB: candles of the three pairs, trained model records, predictions and paper trades
DB_PATH = MARKET_DIR / "trading.db"
# The lessons the AI Analyst's prompt quotes (app/lessons_db.py). Same folder.
KNOWLEDGE_DB_PATH = MARKET_DIR / "knowledge.db"
# Shared memory of the models: their calls (signals), the Scorekeeper's scores, the AI Analyst's prompts and pasted
# answers, the Health Monitor's log. Same folder.
MEMORY_DB_PATH = MARKET_DIR / "memory.db"

# Daily AI Analyst answers are pasted manually. Hourly paper reviews use local AI clients when enabled.

# The three pairs CandleCast predicts -> their names in the MetaTrader 5 terminal (app/mt5_feed.py), the source of
# every candle and live price since 2026-11-23 (Yahoo before: its candles stay in the DB as intervals ending in
# _yahoo). They are the 24-hour over-the-counter rates, Monday to Friday, bid prices, with tick counts for volume.
# XAUUSD is spot gold in dollars. A pair's daily candle is built from its hourly ones as a 09:30-09:30 IST day
# (app/days.py), final at 09:45 IST on the next weekday. In India, EURUSD and GBPUSD trade as NSE/BSE cross-currency
# futures and options; no Indian exchange lists XAUUSD, so Paper Trading trades it as MCX gold.
FOREX = {
    "XAUUSD": "XAUUSD",
    "EURUSD": "EURUSD",
    "GBPUSD": "GBPUSD",
}
# The MT5 server's clock (bars and ticks are stamped in it): MetaQuotes-Demo runs on Cyprus time. Another broker's
# server may differ: set CANDLECAST_MT5_TZ to its IANA zone.
MT5_SERVER_TZ = os.environ.get("CANDLECAST_MT5_TZ", "Asia/Nicosia")
# What each pair is, for the AI Analyst's prompt
FOREX_KIND = {
    "XAUUSD": "spot gold in US dollars per troy ounce, a 24-hour over-the-counter market",
    "EURUSD": "a major dollar pair: the euro in US dollars, a 24-hour interbank market",
    "GBPUSD": "a major dollar pair: the pound in US dollars, a 24-hour interbank market",
}
TICKERS = FOREX
# The Chart Model trains one model per market and interval; the models table keeps the market's name
MARKET = "forex"
MARKETS = {MARKET: FOREX}

# History kept per interval: all MT5 serves (up to mt5_feed.MAX_BARS bars: about 4 years of 15m, 16 of 1h); a
# pair's daily candles are built from its hourly ones.
INTERVALS = {"15m": "max", "1h": "max", "1d": "max"}

for d in (MODELS_DIR, BACKUP_DIR):
    d.mkdir(parents=True, exist_ok=True)
