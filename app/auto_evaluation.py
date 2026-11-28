"""Predeclared chronological date tests; no cross-date tuning or optimistic pooling."""
from datetime import date, timedelta, datetime
import hashlib
import json
from . import auto_model, auto_execution


def dates_between(start, end):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b<a or (b-a).days>45:
        raise ValueError("Choose an ordered date range of at most 45 days.")
    days = []
    while a<=b:
        if a.weekday()<5: days.append(a.isoformat())
        a += timedelta(days=1)
    if not 2<=len(days)<=20:
        raise ValueError("Choose between 2 and 20 weekdays.")
    if date.fromisoformat(days[-1]) >= datetime.now(auto_model.IST).date():
        raise ValueError("Multi-date tests require completed past dates.")
    return days


def evaluate(series, test_days, strategy="intraday", capital=10000, cost_bps=20, instruments=None, execution_profile=None, progress=None):
    days = sorted(set(test_days))
    if len(days)!=len(test_days) or not 2<=len(days)<=20:
        raise ValueError("Supply 2 to 20 distinct test dates.")
    for day in days: auto_model._day(day)
    profile = auto_execution.validate_profile(execution_profile)
    config = {"dates":days,"strategy":strategy,"capital":capital,"cost_bps":cost_bps,"profile":profile,"model_version":auto_model.VERSION}
    fingerprint = hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:20]
    reports, seen, curve = [], set(), []
    total, realized, costs, peak, drawdown, trades, wins = 0.,0.,0.,0.,0.,0,0
    for index, day in enumerate(days):
        if progress: progress(index,len(days),day)
        # Each fit has its own strict cutoff. Later dates may train on earlier dates,
        # as in an actual rolling model; the settings remain frozen for this batch.
        model = auto_model.train(series,day,strategy,cost_bps)
        end = min(date.fromisoformat(day)+timedelta(days=5),datetime.now(auto_model.IST).date()-timedelta(days=1)).isoformat() if strategy=="swing" else day
        replay = auto_model.replay(model,series,day,capital,cost_bps,instruments,profile,end_day=end)
        report = {"date":day,"training":model,"replay":replay}
        report["state"] = "complete" if replay.get("status")=="complete" else "blocked"
        reports.append(report)
        if report["state"]!="complete": continue
        total += replay.get("net_if_liquidated", replay.get("net",0))
        realized += replay.get("realized",0)
        costs += replay.get("costs",0)
        trades += replay.get("trade_count",0); wins += replay.get("wins",0)
        peak = max(peak,total); drawdown=max(drawdown,peak-total)
        curve.append({"date":day,"cumulative_independent_net":total})
        seen.update(replay.get("coverage",{}).keys())
    complete = [r for r in reports if r["state"]=="complete"]
    loss_days = sum(r["replay"].get("net_if_liquidated",0)<0 for r in complete)
    return {"config":config,"fingerprint":fingerprint,"dates":reports,
            "summary":{"requested_dates":len(days),"completed_dates":len(complete),"blocked_dates":len(days)-len(complete),
                "net_after_estimated_exit_costs":total,"realized":realized,"paid_costs":costs,"finished_trades":trades,
                "win_rate":100*wins/trades if trades else None,"losing_dates":loss_days,
                "worst_date_net":min((r["replay"].get("net_if_liquidated",0) for r in complete),default=None),
                "largest_single_test_drawdown":max((r["replay"].get("max_drawdown",0) for r in complete),default=0),
                "cash_baseline_net":0,"unclosed_positions":sum(len(r["replay"].get("positions",[])) for r in complete)},
            "curve":curve,"notes":[
                "Each date starts with separate virtual capital. Summed P/L is an experiment total, not one continuous portfolio or compounded return.",
                "For swing tests, entries occur only on the chosen date; exits may use the following five calendar days. Overlapping date tests are correlated.",
                "Parameters are frozen for this batch. Every fit uses only labels completed before its own test date. Earlier test dates may enter later training windows.",
                "Historical depth is unavailable; prior completed volume caps fills and adverse slippage is estimated. Label costs remain a 20-bps proxy; replay uses the saved profile.",
                "Current catalogue selection has survivorship bias; incomplete bars, corporate actions and expired-contract availability limit these results.",
                "Historical news/Claude are excluded. Reusing inspected dates is not a fresh holdout."]}
