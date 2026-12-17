"""When things run. GitHub's own schedule fires only a few times a day (it dropped most of the hourly runs), so the
radar keeps itself going: each run starts a small waiting job (tick.yml) that starts the next run after the pause
chosen here, so it runs day and night. The old hourly schedule stays as a backup that restarts the chain if it
ever breaks.

All times are IST. Nothing here makes a network call."""
from __future__ import annotations

import sys
from datetime import datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

SESSION_OPEN, SESSION_CLOSE = time(9, 15), time(15, 45)  # the second is when the day's bar is treated as final
BUSY_FROM, BUSY_TO = time(9, 0), time(16, 15)            # stock market hours plus a margin: check every 8 minutes

BUSY_EVERY = 8        # minutes between runs while the Indian market is open
EVENING_EVERY = 30    # minutes between runs on weekday evenings and nights (filings are still being published)
WEEKEND_EVERY = 60    # minutes between runs over the weekend
LIVE_EVERY = 7        # minutes between stock-price refreshes while the market is open; kept below the gap
                      # between runs (BUSY_EVERY plus about a minute of run time) so every run refreshes the prices
IDLE_REFRESH_HOURS = 12  # outside the session, stock data is refreshed at most this often


def _ist(now: datetime) -> datetime:
    return now.astimezone(IST)


def next_delay_minutes(now: datetime) -> int:
    """Pause before the next run. Short while the Indian market is open, moderate on weekday evenings and nights,
    slowest over the weekend."""
    t = _ist(now)
    if t.weekday() >= 5:
        return WEEKEND_EVERY
    return BUSY_EVERY if BUSY_FROM <= t.time() < BUSY_TO else EVENING_EVERY


def session_open(now: datetime) -> bool:
    t = _ist(now)
    return t.weekday() < 5 and SESSION_OPEN <= t.time() < SESSION_CLOSE


def _parse(iso: object) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=IST)


def market_due(now: datetime, saved: dict | None) -> bool:
    """Should this run fetch the stock prices again? Often while the market is open, once after the close to settle
    the day, and otherwise only now and then. A failed attempt leaves the saved file as it was, so it is retried."""
    if not saved:
        return True
    t = _ist(now)
    updated = _parse(saved.get("updated"))
    if updated is None:
        return True
    age = (t - _ist(updated)).total_seconds() / 60
    if session_open(t):
        return age >= LIVE_EVERY
    if saved.get("live"):
        return True  # saved while the session was running; the finished day has not been fetched yet
    if t.weekday() < 5 and t.time() >= SESSION_CLOSE and saved.get("asof") != t.date().isoformat():
        return True  # the day has ended and its final prices are not saved yet
    if t.weekday() >= 5:
        friday = (t - timedelta(days=t.weekday() - 4)).date().isoformat()
        if (saved.get("asof") or "") >= friday:
            return False  # the market is shut and Friday's finished prices are already saved
    return age >= IDLE_REFRESH_HOURS * 60


WATCHLIST_SESSION_EVERY = 15   # minutes between Team Watchlist syncs while the Indian market is open
WATCHLIST_DAY_EVERY = 30       # weekdays, 07:00 to 23:00 outside the session: filings and news keep arriving
WATCHLIST_IDLE_EVERY = 120     # nights and weekends


def watchlist_due(now: datetime, last_started: object, running: bool) -> bool:
    """Should the radar start a Team Watchlist sync now? Never while one is already queued or running, and otherwise
    when the pause for this time of day has passed since the last one started."""
    if running:
        return False
    last = _parse(last_started)
    if last is None:
        return True
    t = _ist(now)
    if t.weekday() < 5 and BUSY_FROM <= t.time() < BUSY_TO:
        every = WATCHLIST_SESSION_EVERY
    elif t.weekday() < 5 and time(7, 0) <= t.time() < time(23, 0):
        every = WATCHLIST_DAY_EVERY
    else:
        every = WATCHLIST_IDLE_EVERY
    return (now - last).total_seconds() / 60 >= every


LIVE_START_FROM, LIVE_START_TO = time(9, 10), time(15, 35)   # the live quotes job (watchlist-live.yml) is started in this window


def live_due(now: datetime, running: bool) -> bool:
    """Should the radar start the live-quotes job now? Only on a weekday between just before the open and just after the close, and never
    while one is already queued or running. The job asks Upstox for prices every five minutes until the close and then ends; the radar
    starts the next one. The radar calls this only when the optional UPSTOX_ANALYTICS_TOKEN secret exists; without it the watchlist keeps
    its usual pace (a full sync about every 15 minutes while the market is open) and prices come from Yahoo."""
    if running:
        return False
    t = _ist(now)
    return t.weekday() < 5 and LIVE_START_FROM <= t.time() < LIVE_START_TO


# NSE publishes the day's bulk and block deals after the close (the watchlist sync treats 18:30 as the earliest). The deals job
# (watchlist-deals.yml) is started at a few fixed points on weekday evenings: the first a little after the usual publish, then
# a few more for a late file. A run that finds the newest session already stored ends in seconds without asking NSE anything,
# and nothing is started after the last point, so a late night or the weekend costs nothing. The daily run is the safety net.
DEALS_SLOTS = (time(18, 50), time(19, 25), time(20, 15), time(21, 30))


def deals_due(now: datetime, last_started: object, running: bool) -> bool:
    """Should the radar start the bulk and block deals job now? Only on a weekday evening, once for each of DEALS_SLOTS that has passed
    (the last run started before that slot), and never while one is already queued or running."""
    if running:
        return False
    t = _ist(now)
    if t.weekday() >= 5:
        return False
    passed = [slot for slot in DEALS_SLOTS if t.time() >= slot]
    if not passed:
        return False
    last = _parse(last_started)
    return last is None or _ist(last) < datetime.combine(t.date(), passed[-1], IST)


RESEARCH_EVERY = 240                 # minutes between Research Desk drain runs (research-drain.yml)
RESEARCH_RESET = time(13, 30)        # the free Gemini quota resets at 08:00 UTC; one run is started just after it


def research_due(now: datetime, last_started: object, running: bool) -> bool:
    """Should the radar start the Research Desk drain now? GitHub's own schedule for research-drain.yml fires only now and
    then (one scheduled run on 14 Dec instead of six), so the radar starts it, like the watchlist sync. Never while a
    research run (drain or manual backfill) is queued or running; otherwise every four hours, plus once just after the
    daily quota reset when the last run started before it. A run with the quota spent ends in seconds."""
    if running:
        return False
    last = _parse(last_started)
    if last is None:
        return True
    t, l = _ist(now), _ist(last)
    reset = datetime.combine(t.date(), RESEARCH_RESET, IST)
    if t >= reset + timedelta(minutes=10) and l < reset:
        return True
    return (now - last).total_seconds() / 60 >= RESEARCH_EVERY


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    now = datetime.now(IST)
    if argv[:1] == ["watchlist"]:
        # python -m radar.cadence watchlist "<when the last sync started, ISO or empty>" <1 if one is running, else 0>
        last = argv[1] if len(argv) > 1 else ""
        running = len(argv) > 2 and argv[2] == "1"
        print("yes" if watchlist_due(now, last, running) else "no")
        return 0
    if argv[:1] == ["research"]:
        # python -m radar.cadence research "<when the last drain started, ISO or empty>" <1 if a research run is queued or running, else 0>
        last = argv[1] if len(argv) > 1 else ""
        running = len(argv) > 2 and argv[2] == "1"
        print("yes" if research_due(now, last, running) else "no")
        return 0
    if argv[:1] == ["deals"]:
        # python -m radar.cadence deals "<when the last deals job started, ISO or empty>" <1 if one is queued or running, else 0>
        last = argv[1] if len(argv) > 1 else ""
        running = len(argv) > 2 and argv[2] == "1"
        print("yes" if deals_due(now, last, running) else "no")
        return 0
    if argv[:1] == ["live"]:
        # python -m radar.cadence live <1 if the live job is queued or running, else 0>
        print("yes" if live_due(now, len(argv) > 1 and argv[1] == "1") else "no")
        return 0
    print(next_delay_minutes(now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
