"""Trading activity for the Team Watchlist, offline: how NSE's end-of-day file is read (volume, traded value in crores, trades,
average price, delivery), how a year of sessions per stock is kept, and how the sync loads and tops it up. No network, no Supabase.
Every ticker and figure here is invented."""
from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

from radar import watchlist_activity as wa
from radar import watchlist_net as wn
from radar import watchlist_quotes as wq
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from radar.bhav import parse_bhav
from tests.test_watchlist_history_sync import HistStore, history_run, hist_routes
from tests.test_watchlist_sync import NOW, MemStore, Web, routes, run, stock, world
from tests.watchlist_fakes import FakeResp, FakeWeb

HEAD = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, "
        "TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER")
NEWEST = date(2026, 11, 30)            # the last session whose file is out when the clock reads Tuesday 1 December, 15:00
HOLIDAY = date(2026, 11, 16)           # a weekday NSE has no file for in these tests


def line(sym, day, v=50000, lacs="51.00", trades="300", dq="20000", dp="40.0", avg="102.00", series="EQ"):
    return f"{sym}, {series}, {day:%d-%b-%Y}, 100.00, 101.00, 105.00, 99.00, 104.00, 103.50, {avg}, {v}, {lacs}, {trades}, {dq}, {dp}"


def bhav_csv(day, names=None, filler=wq.MIN_BHAV_SYMBOLS + 5) -> str:
    """A file for `day`: unrelated securities (a real file has thousands) plus the named ones, each a dict of overrides."""
    rows = [line(f"S{i:04d}", day) for i in range(filler)]
    for sym, kw in (names or {}).items():
        rows.append(line(sym, day, **kw))
    return HEAD + "\n" + "\n".join(rows) + "\n"


def usual(day: date) -> dict:
    """A day's ordinary figures for a stock: volume follows the date so each session differs; traded value in lakhs, as NSE prints it."""
    v = 100_000 + day.day * 1000
    return {"v": v, "lacs": f"{v * 102 / 1e5:.2f}", "trades": str(v // 50), "dq": str(v // 2), "dp": "50.0", "avg": "102.00"}


def day_of(url) -> date:
    m = re.search(r"sec_bhavdata_full_(\d{2})(\d{2})(\d{4})", url)
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))


def file_server(symbols, holidays=(HOLIDAY,), broken=None, absent=None, per_day=None):
    """A route for every NSE daily file: the named symbols with usual figures (or `per_day(day, sym)` overrides), 404 on a holiday,
    and `broken` {day: status} for a day the site misbehaves on. `absent` {day: {symbols}} leaves a symbol out of that day's file."""
    def serve(url, _headers):
        d = day_of(url)
        if d in (broken or {}):
            return FakeResp(broken[d], "no")
        if d in holidays or d > NEWEST:
            return FakeResp(404, "not found")
        names = {s: {**usual(d), **((per_day or {}).get((d, s)) or {})} for s in symbols if s not in (absent or {}).get(d, ())}
        return FakeResp(200, bhav_csv(d, names), "text/csv")
    return serve


def files_asked(web) -> list[date]:
    return [day_of(u) for u, _ in web.calls if "sec_bhavdata_full_" in u]


# ================================================================================================ reading the file ===

def test_the_file_gives_traded_value_in_crores_from_lakhs_and_the_trade_count_average_price_and_delivery():
    day = date(2026, 11, 27)
    text = bhav_csv(day, {"AAA": {"v": 2_468_135, "lacs": "31245.67", "trades": "41287", "avg": "102.40", "dq": "1049237", "dp": "42.51"}})
    row = parse_bhav(text, day)["AAA"]
    assert row["v"] == 2_468_135
    assert row["t"] == 312.46 and row["t4"] == 312.4567, "lakhs become crores, once, here"
    assert row["trades"] == 41287 and row["vwap"] == 102.40 and row["dq"] == 1_049_237 and row["dp"] == 42.51


def test_a_thinly_traded_stock_keeps_its_few_lakhs_as_a_fraction_of_a_crore():
    day = date(2026, 11, 27)
    row = parse_bhav(bhav_csv(day, {"TINY": {"v": 100, "lacs": "0.30", "trades": "2", "dq": "40", "dp": "40.0", "avg": "102.00"}}), day)["TINY"]
    assert row["t"] == 0.0, "two places would round it away"
    assert row["t4"] == 0.003, "four places keep it"


@pytest.mark.parametrize("field", ["lacs", "trades", "avg", "dq", "dp"])
def test_a_dash_or_a_blank_in_the_file_is_a_missing_figure_never_a_zero(field):
    day = date(2026, 11, 27)
    for blank in ("-", ""):
        row = parse_bhav(bhav_csv(day, {"AAA": {field: blank}}), day)["AAA"]
        key = {"lacs": "t4", "trades": "trades", "avg": "vwap", "dq": "dq", "dp": "dp"}[field]
        assert row[key] is None, (field, blank)
        assert row["v"] == 50000, "the rest of the row is unharmed"


def test_figures_that_cannot_be_true_are_missing_not_kept():
    day = date(2026, 11, 27)
    got = parse_bhav(bhav_csv(day, {
        "ZERO": {"trades": "0"},                              # a traded session has at least one trade
        "OFFRANGE": {"avg": "250.00"},                        # an average price outside the day's low and high
        "MOREDEL": {"dq": "90000", "dp": "180.0"},            # more delivered than traded, and over 100 per cent
        "NEGATIVE": {"lacs": "-5.00", "avg": "-1"},
    }), day)
    assert got["ZERO"]["trades"] is None
    assert got["OFFRANGE"]["vwap"] is None
    assert got["MOREDEL"]["dq"] is None and got["MOREDEL"]["dp"] is None
    assert got["NEGATIVE"]["t4"] is None and got["NEGATIVE"]["t"] is None and got["NEGATIVE"]["vwap"] is None


def test_a_security_with_no_traded_quantity_is_not_in_the_day_at_all():
    day = date(2026, 11, 27)
    got = parse_bhav(bhav_csv(day, {"IDLE": {"v": "-"}, "ZEROV": {"v": 0}, "BUSY": {}}), day)
    assert "IDLE" not in got and "ZEROV" not in got and "BUSY" in got


# =========================================================================================== the activity module ===

def full(**kw):
    return {"v": 50000, "t4": 0.51, "trades": 300, "vwap": 102.0, "dq": 20000, "dp": 40.0, **kw}


def test_a_record_is_the_six_figures_or_nothing_when_nothing_traded():
    assert wa.record(full()) == {"v": 50000, "t": 0.51, "n": 300, "w": 102.0, "q": 20000, "p": 40.0}
    assert wa.record(full(trades=None, vwap=None, dq=None, dp=None, t4=None)) == {"v": 50000, "t": None, "n": None, "w": None, "q": None, "p": None}
    for bad in (None, {}, full(v=0), full(v=None), full(v=True), full(v="5")):
        assert wa.record(bad) is None


def sessions(days, **cols):
    out = {"d": [wa.day_int(d) for d in days]}
    for f in wa.FIELDS:
        out[f] = list(cols.get(f, [None] * len(days)))
    return out


def test_stored_sessions_are_trusted_only_when_they_are_whole():
    ok = sessions([date(2026, 11, 26), date(2026, 11, 27)], v=[1, 2])
    assert wa.parse_sessions(ok) == ok
    assert wa.parse_sessions(None) is None and wa.parse_sessions([]) is None and wa.parse_sessions("x") is None
    short = {**ok, "t": [None]}
    assert wa.parse_sessions(short) is None, "arrays of different lengths"
    assert wa.parse_sessions({**ok, "d": [20261127, 20261126]}) is None, "dates must ascend"
    assert wa.parse_sessions({**ok, "d": [20261127, 20261127]}) is None, "and not repeat"
    assert wa.parse_sessions({**ok, "d": [20261301, 20261302]}) is None, "and be real days"
    assert wa.parse_sessions({**ok, "d": [True, 20261127]}) is None
    big = sessions([date(2026, 1, 1) + timedelta(days=i) for i in range(wa.MAX_SESSIONS + 1)])
    assert wa.parse_sessions(big) is None, "more than a year held is not something this code wrote"
    missing = {k: v for k, v in ok.items() if k != "p"}
    assert wa.parse_sessions(missing) is None


def test_merging_adds_new_days_in_order_lets_a_repeated_day_take_the_new_figures_and_keeps_the_newest_year():
    old = sessions([date(2026, 11, 25), date(2026, 11, 27)], v=[10, 30], t=[0.1, 0.3])
    rec = lambda v: {"v": v, "t": v / 100, "n": None, "w": None, "q": None, "p": None}  # noqa: E731
    got = wa.merge(old, [(date(2026, 11, 26), rec(20)), (date(2026, 11, 27), rec(33))])
    assert got["d"] == [20261125, 20261126, 20261127] and got["v"] == [10, 20, 33] and got["t"] == [0.1, 0.2, 0.33]
    assert got["n"] == [None, None, None], "a figure that was never known stays unknown"
    assert wa.merge(None, [(date(2026, 11, 27), rec(5))])["v"] == [5]
    many = wa.merge(None, [(date(2026, 1, 1) + timedelta(days=i), rec(i + 1)) for i in range(wa.MAX_SESSIONS + 40)])
    assert len(many["d"]) == wa.MAX_SESSIONS and many["v"][-1] == wa.MAX_SESSIONS + 40 and many["v"][0] == 41
    assert all(len(many[f]) == wa.MAX_SESSIONS for f in wa.FIELDS), "every array the same length"


def test_the_row_says_which_sessions_it_holds_and_how_far_the_files_have_been_read():
    s = sessions([date(2026, 11, 26), date(2026, 11, 27)], v=[1, 2])
    row = wa.row_for("AAA", s, date(2026, 11, 30), "2026-12-01T09:30:00+00:00")
    assert row == {"ticker": "AAA", "sessions": s, "points": 2, "first_on": "2026-11-26", "last_on": "2026-11-27",
                   "through_on": "2026-11-30", "checked_at": "2026-12-01T09:30:00+00:00"}, "read through Monday although it last traded on Friday"
    quiet = wa.row_for("AAA", wa.merge(None, []), date(2026, 11, 30), "x")
    assert quiet["points"] == 0 and quiet["first_on"] is None and quiet["last_on"] is None and quiet["through_on"] == "2026-11-30"


def test_weekdays_leave_out_the_weekend_and_both_ends_count():
    assert wa.weekdays(date(2026, 11, 27), date(2026, 12, 1)) == [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]
    assert wa.weekdays(date(2026, 11, 28), date(2026, 11, 29)) == [] and wa.weekdays(date(2026, 12, 2), date(2026, 12, 1)) == []


def test_one_days_file_is_ok_missing_or_failed_and_a_failure_is_never_taken_for_a_holiday():
    day = date(2026, 11, 27)
    net = lambda web: wn.Net(web, sleep=lambda _x: None)  # noqa: E731
    got, how = wa.fetch_day(net(FakeWeb({"sec_bhavdata_full": FakeResp(200, bhav_csv(day), "text/csv")})), day)
    assert how == "ok" and got and "S0000" in got
    assert wa.fetch_day(net(FakeWeb({"sec_bhavdata_full": FakeResp(404, "no")})), day) == (None, "missing")
    for status in (403, 429, 500, 503):
        assert wa.fetch_day(net(FakeWeb({"sec_bhavdata_full": FakeResp(status, "no")})), day) == (None, "failed"), status
    thin = FakeWeb({"sec_bhavdata_full": FakeResp(200, bhav_csv(day, filler=10), "text/csv")})
    assert wa.fetch_day(net(thin), day) == (None, "missing"), "a file of a handful of securities is a broken one"
    other = FakeWeb({"sec_bhavdata_full": FakeResp(200, bhav_csv(date(2026, 11, 26)), "text/csv")})
    assert wa.fetch_day(net(other), day) == (None, "missing"), "a file dated for another day is not this day's"


# ====================================================================================================== the sync ===

class ActStore(HistStore):
    """The history database plus the activity table, with the table's own foreign key (a row needs its stock) from MemStore."""
    KEYS = {**HistStore.KEYS, "stock_activity": ("ticker",)}

    def __init__(self, table=True):
        super().__init__()
        if table:
            self.t["stock_activity"] = {}


def act_world(table=True):
    db = ActStore(table)
    db.stock("RELIANCE", "Reliance Industries Limited", "M", listed_on="1977-01-01").stock("SMARTEN", "Smarten Power Systems Limited", "S", listed_on="2026-11-24")
    db.stock("ABC", "Abc Limited", "M").stock("XYZ", "Xyz Limited", "S")
    db.stock("543210", "543210", "B", "BSE")
    db.watch("RELIANCE").watch("SMARTEN")
    return db


def act_routes(symbols=("RELIANCE", "SMARTEN", "ABC", "XYZ"), **kw):
    r = {k: v for k, v in hist_routes().items() if "sec_bhavdata_full" not in k}
    r["sec_bhavdata_full_"] = file_server(symbols, **kw)
    return r


def put_rows(db):
    return [row for table, rows, _ in db.puts if table == "stock_activity" for row in rows]


def stored(db, t):
    return db.t["stock_activity"][t]


@pytest.fixture
def short_window(monkeypatch):
    monkeypatch.setattr(wa, "WINDOW_DAYS", 21)       # three weeks: Monday 9 to Monday 30 November
    return 21


def test_without_the_activity_table_the_run_carries_on_as_before_and_the_daily_run_says_so_once(capsys):
    db = act_world(table=False)
    web = Web(routes())
    code, _ = run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and "activity_off=1" in out and "trading activity is off" not in out, "the frequent run stays quiet"
    assert stock(db, "SMARTEN")["ltp"] == 85.0, "prices still arrive"
    assert "stock_activity" not in db.t and not [1 for t, _, _ in db.puts if t == "stock_activity"]
    code, _ = run(db, Web(routes()), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and out.count("trading activity is off") == 1 and "sql/watchlist_volume.sql" in out


def test_without_the_activity_table_the_history_load_still_loads_history_and_says_why_activity_waits(capsys, short_window):
    db = act_world(table=False)
    web = Web(act_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and out.count("trading activity is off") == 1 and not files_asked(web), "no daily file is asked for"
    assert stock(db, "RELIANCE").get("history_checked_at"), "the history it came for was loaded"


def test_a_watched_stock_with_a_row_is_topped_up_from_the_file_the_price_step_already_read(capsys):
    db = act_world()
    db.t["stock_activity"]["SMARTEN"] = wa.row_for("SMARTEN", wa.merge(None, [(date(2026, 11, 26), wa.record(full(v=777)))]), date(2026, 11, 27), "2026-11-27T12:00:00+00:00")
    web = Web(routes())
    code, _ = run(db, web)
    out = capsys.readouterr().out
    assert code == 0
    row = stored(db, "SMARTEN")
    s = wa.parse_sessions(row["sessions"])
    assert s and s["d"] == [20261126, 20261130] and s["v"] == [777, 12000], "Monday joins Thursday's session"
    assert s["t"][1] == 0.1 and s["n"][1] == 80 and s["w"][1] == 83.0 and s["q"][1] == 5000 and s["p"][1] == 41.6, "ten lakhs is a tenth of a crore"
    assert row["through_on"] == "2026-11-30" and row["points"] == 2 and row["first_on"] == "2026-11-26" and row["last_on"] == "2026-11-30"
    assert len([u for u, _ in web.calls if "sec_bhavdata_full_30112026" in u]) == 1, "the file was not asked for twice"
    assert "activity_rows=1" in out and "SMARTEN" not in out and "RELIANCE" not in out, "counts only"
    assert "stock_activity" not in {t for t, _, _ in db.puts if t != "stock_activity"}


def test_a_watched_stock_without_a_row_waits_for_the_history_load_and_a_bse_stock_never_gets_one():
    db = act_world()
    code, web = run(db, Web(routes()))
    assert code == 0 and not put_rows(db), "a few days is not a year: the history load does that"
    assert "RELIANCE" not in db.t["stock_activity"] and "543210" not in db.t["stock_activity"]


def test_a_stock_up_to_date_is_not_touched_and_no_file_is_asked_for():
    db = act_world()
    db.t["stock_activity"]["SMARTEN"] = wa.row_for("SMARTEN", wa.merge(None, [(NEWEST, wa.record(full()))]), NEWEST, "x")
    code, web = run(db, Web(routes()))
    assert code == 0 and not put_rows(db)


def test_the_history_load_reads_a_year_of_files_for_every_nse_stock_and_only_nse(capsys, short_window):
    db = act_world()
    web = Web(act_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0
    assert set(db.t["stock_activity"]) == {"RELIANCE", "SMARTEN", "ABC", "XYZ"}, "every NSE stock; the BSE-only one has no daily file to read"
    asked = files_asked(web)
    assert asked == wa.weekdays(date(2026, 11, 9), NEWEST) and len(asked) == len(set(asked)), "each weekday once, oldest first, none repeated"
    abc = stored(db, "ABC")
    assert abc["points"] == 15 and abc["first_on"] == "2026-11-09" and abc["last_on"] == "2026-11-30" and abc["through_on"] == "2026-11-30", "the holiday has no session"
    assert HOLIDAY not in [wa.int_day(d) for d in abc["sessions"]["d"]]
    assert stored(db, "SMARTEN")["first_on"] == "2026-11-24" and stored(db, "SMARTEN")["points"] == 5, "no stock is given days before it was listed"
    assert wa.parse_sessions(abc["sessions"]) == abc["sessions"], "what is stored is what the table's own check would accept"
    assert "activity_todo=4" in out and "activity_rows=4" in out
    assert not re.search(r"\b(RELIANCE|SMARTEN|ABC|XYZ)\b", out), "counts only, never a ticker"
    for r in put_rows(db):
        assert set(r) == {"ticker", "sessions", "points", "first_on", "last_on", "through_on", "checked_at"}


def test_with_the_real_window_a_year_means_at_most_260_sessions_in_under_300_files(short_window, monkeypatch):
    monkeypatch.setattr(wa, "WINDOW_DAYS", 372)
    db = act_world()
    web = Web(act_routes(symbols=("RELIANCE", "SMARTEN", "ABC", "XYZ"), holidays=(HOLIDAY, date(2026, 1, 26), date(2026, 3, 3))))
    code, _ = history_run(db, web)
    assert code == 0
    assert len(files_asked(web)) <= sync.HISTORY.activity_files <= 300
    assert stored(db, "ABC")["points"] == wa.MAX_SESSIONS and stored(db, "ABC")["last_on"] == "2026-11-30", "the newest year is the one kept"


def test_a_second_history_run_has_nothing_to_load_and_asks_for_no_file(short_window):
    db = act_world()
    history_run(db, Web(act_routes()))
    web = Web(act_routes())
    code, _ = history_run(db, web)
    assert code == 0 and not files_asked(web) and not web.calls


def test_a_figure_the_file_left_out_is_stored_as_missing_and_a_stock_missing_from_a_file_just_has_no_session_that_day(short_window):
    db = act_world()
    d1, d2 = date(2026, 11, 18), date(2026, 11, 24)
    server = file_server(("RELIANCE", "SMARTEN", "ABC", "XYZ"), per_day={(d1, "ABC"): {"trades": "-", "avg": "-", "dq": "-", "dp": "-", "lacs": "-"}},
                         absent={d2: {"ABC"}})
    code, _ = history_run(db, Web({**act_routes(), "sec_bhavdata_full_": server}))
    assert code == 0
    s = wa.parse_sessions(stored(db, "ABC")["sessions"])
    i = s["d"].index(wa.day_int(d1))
    assert s["v"][i] == usual(d1)["v"], "the volume is there"
    assert [s[f][i] for f in ("t", "n", "w", "q", "p")] == [None] * 5, "everything the file left out is missing, none of it zero"
    assert wa.day_int(d2) not in s["d"], "a session in which it did not appear is not invented"
    assert stored(db, "ABC")["through_on"] == "2026-11-30", "and it is not asked about again"
    assert stored(db, "XYZ")["points"] == 15


def test_a_fault_stops_the_load_at_that_day_marks_only_what_was_read_and_the_next_run_carries_on(short_window, monkeypatch):
    db = act_world()
    bad = date(2026, 11, 18)
    web = Web(act_routes(broken={bad: 500}))
    code, _ = history_run(db, web)
    assert code == 0
    assert max(files_asked(web)) == bad, "nothing after the failing day was asked for"
    row = stored(db, "ABC")
    assert row["through_on"] == "2026-11-17" and row["last_on"] == "2026-11-17", "no day is marked read that was not"
    assert bad not in [wa.int_day(d) for d in row["sessions"]["d"]]
    monkeypatch.setattr(sync, "ACTIVITY_STALE_DAYS", 7)       # a stock nobody watches is topped up once its row is this old
    web2 = Web(act_routes())
    history_run(db, web2)
    assert files_asked(web2)[0] == bad, "it carried on from the day it stopped at"
    row = stored(db, "ABC")
    assert row["through_on"] == "2026-11-30" and row["points"] == 15
    days = [wa.int_day(d) for d in row["sessions"]["d"]]
    assert days == sorted(set(days)), "no day twice, in order"


def test_a_refusal_by_nse_stops_every_further_request_to_it(short_window):
    db = act_world()
    web = Web(act_routes(broken={date(2026, 11, 12): 403}))
    code, _ = history_run(db, web)
    assert code == 0
    assert max(files_asked(web)) == date(2026, 11, 12) and len(files_asked(web)) == 4
    assert stored(db, "ABC")["through_on"] == "2026-11-11"


def test_a_newest_file_that_is_not_out_yet_is_not_marked_read_and_is_picked_up_next_time(short_window):
    db = act_world()
    web = Web(act_routes(broken={NEWEST: 404}))
    history_run(db, web)
    assert stored(db, "ABC")["through_on"] == "2026-11-27", "Monday's file was missing, so Friday is where the files have been read to"
    web2 = Web(act_routes())
    code, _ = run(db, web2)      # a regular run tops up the watched stocks
    assert code == 0 and stored(db, "RELIANCE")["through_on"] == "2026-11-30"
    s = wa.parse_sessions(stored(db, "RELIANCE")["sessions"])
    assert s["d"].count(wa.day_int(NEWEST)) == 1 and s["d"][-1] == wa.day_int(NEWEST)


def test_a_run_out_of_time_stops_cleanly_and_the_next_run_continues(short_window):
    db = act_world()
    ticks = iter(range(0, 10**9, 400))          # every look at the clock is 400 seconds later: the 3,000-second activity budget lasts a few files
    web = Web(act_routes())
    history_run(db, web, clock=lambda: next(ticks))
    row = db.t["stock_activity"].get("ABC")
    assert len(files_asked(web)) < 15, "it stopped before the end of the window"
    assert row is None or row["through_on"] < "2026-11-30", "and marked nothing it had not read"


def test_a_database_without_listing_dates_still_gets_the_whole_window_for_everyone(short_window):
    db = act_world()
    real = db.select

    def select(table, params=None):
        if table == "stocks" and "listed_on" in (params or {}).get("select", ""):
            raise ws.StoreError(400, "42703")
        rows = real(table, params)
        return [{k: v for k, v in r.items() if k != "listed_on"} for r in rows] if table == "stocks" else rows   # the column is not there
    db.select = select
    code, _ = history_run(db, Web(act_routes()))
    assert code == 0 and stored(db, "SMARTEN")["points"] == 15 and stored(db, "ABC")["points"] == 15


def test_a_stock_row_is_never_written_by_the_activity_step_so_no_required_column_can_be_left_out(short_window):
    db = act_world()
    history_run(db, Web(act_routes()))
    for table, rows, _ in db.puts:
        if table == "stock_activity":
            assert all("name" not in r and "exchange" not in r for r in rows), "only activity rows, keyed by ticker"
    assert set(db.t["stocks"]) == {"RELIANCE", "SMARTEN", "ABC", "XYZ", "543210"}, "no stock appeared or went missing"


def test_the_table_refusing_a_write_does_not_stop_the_rest_of_the_run(capsys, short_window):
    db = act_world()
    real = db.upsert

    def upsert(table, rows, on_conflict, ignore_duplicates=False):
        if table == "stock_activity":
            raise ws.StoreError(400, "23514")
        return real(table, rows, on_conflict, ignore_duplicates)
    db.upsert = upsert
    code, _ = history_run(db, Web(act_routes()))
    out = capsys.readouterr().out
    assert code == 0 and stock(db, "RELIANCE").get("history_checked_at"), "the price history still loaded"
    assert not re.search(r"\b(RELIANCE|SMARTEN|ABC|XYZ)\b", out)
