#!/usr/bin/env python3
"""Bounded daily work planning; never modifies DB or marks work successful."""
from datetime import date, timedelta

def plan_dates(today, successful_days, lookback=30, max_backfill_days=31):
    if not isinstance(today, date) or lookback < 1 or max_backfill_days < 1:
        raise ValueError('invalid planning arguments')
    yesterday = today - timedelta(days=1)
    floor = today - timedelta(days=max_backfill_days)
    days = [floor + timedelta(days=i) for i in range((yesterday-floor).days+1)]
    successful = {date.fromisoformat(x) for x in successful_days}
    overlap_floor = today - timedelta(days=lookback)
    return [{'date': d.isoformat(), 'reason': 'recent_recheck' if d >= overlap_floor else 'missing'} for d in days if d >= overlap_floor or d not in successful]
