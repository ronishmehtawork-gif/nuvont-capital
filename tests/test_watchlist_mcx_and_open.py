"""The MCX front-month selector and its rollover, an MCX quote row, Yahoo's chart answer read without its multi-day previous close, Screener's expandable
balance sheet lines, and a missing opening price shown as a dash everywhere the day's change is shown.

Pure tests, then one real-Chrome test against the offline stand-in (tests/wl_backend.py). Every company and figure is invented."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from radar import upstox_quotes as uq
from radar import upstox_universe as uu
from radar import watchlist_assets as wassets
from radar import watchlist_profile as wp
from radar import watchlist_quotes as wq
from test_watchlist_quotes import D, epoch, yahoo
from test_watchlist_site import chrome, open_page, origin  # noqa: F401  (fixtures)

NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)


def fut(under: str, days: float, key: str | None = None, **over) -> dict:
    """An MCX future as Upstox's file lists it: its underlying, its kind and its expiry in epoch milliseconds."""
    exp = NOW + timedelta(days=days)
    return {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": under, "instrument_key": key or f"MCX_FO|{under[:3]}{int(days)}", "expiry": int(exp.timestamp() * 1000), **over}


# ----- the front month of each commodity -----------------------------------------------------------------------------------------

def test_every_commodity_the_page_lists_on_mcx_gets_its_nearest_live_contract():
    rows = [fut(u, d, f"MCX_FO|{u[:4]}{i}") for u, _ in wassets.MCX.values() for i, d in enumerate((40, 10, 70))]
    got = uu.mcx_front(rows, NOW)
    assert set(got) == set(wassets.MCX) and len(got) == 7, "Gold, Silver, Crude Oil, Natural Gas, Copper, Aluminium and Cotton"
    assert all(k.endswith("1") for k in got.values()), "the one expiring in 10 days, not the 40- or 70-day one"
    assert all(uu.KEY_RE.match(k) for k in got.values())


def test_a_contract_in_its_last_two_days_is_passed_over_for_the_next_month():
    rows = [fut("GOLD", 1.5, "MCX_FO|GOLDNEAR"), fut("GOLD", 33, "MCX_FO|GOLDNEXT"), fut("GOLD", 64, "MCX_FO|GOLDFAR")]
    assert uu.mcx_front(rows, NOW)["CMD-GOLD"] == "MCX_FO|GOLDNEXT"
    rows[0] = fut("GOLD", 2.5, "MCX_FO|GOLDNEAR")
    assert uu.mcx_front(rows, NOW)["CMD-GOLD"] == "MCX_FO|GOLDNEAR", "with two and a half days left it is still the front month"


def test_the_key_rolls_by_itself_as_the_days_pass():
    rows = [fut("SILVER", 20, "MCX_FO|SILMAR"), fut("SILVER", 50, "MCX_FO|SILMAY")]
    picks = [uu.mcx_front(rows, NOW + timedelta(days=d)).get("CMD-SILVER") for d in (0, 17, 18.5, 19.5, 21, 30)]
    assert picks == ["MCX_FO|SILMAR", "MCX_FO|SILMAR", "MCX_FO|SILMAY", "MCX_FO|SILMAY", "MCX_FO|SILMAY", "MCX_FO|SILMAY"], "daily syncs move it on at the last two days; an expired one is never picked"


def test_the_underlying_must_match_exactly_so_a_mini_or_petal_contract_is_never_taken():
    rows = [fut("GOLDM", 5, "MCX_FO|MINI"), fut("GOLDPETAL", 5, "MCX_FO|PETAL"), fut("GOLD GUINEA", 5, "MCX_FO|GUINEA"), fut("GOLD", 30, "MCX_FO|REAL")]
    assert uu.mcx_front(rows, NOW)["CMD-GOLD"] == "MCX_FO|REAL"
    assert "CMD-GOLD" not in uu.mcx_front(rows[:3], NOW)


def test_options_expired_contracts_other_segments_and_unreadable_rows_are_left_out():
    rows = [fut("GOLD", 10, "MCX_FO|OPT", instrument_type="CE"), fut("GOLD", -3, "MCX_FO|GONE"), fut("GOLD", 10, "NSE_FO|WRONGSEG", segment="NSE_FO"),
            fut("GOLD", 10, "bad key with spaces"), {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "GOLD", "instrument_key": "MCX_FO|NOEXP"},
            fut("GOLD", 12, "MCX_FO|OK")]
    assert uu.mcx_front(rows, NOW) == {"CMD-GOLD": "MCX_FO|OK"}
    assert uu.mcx_front([], NOW) == {} and uu.mcx_front(None, NOW) == {}


def test_an_expiry_may_be_a_number_a_string_of_digits_or_a_date():
    ms = int((NOW + timedelta(days=9)).timestamp() * 1000)
    for form in (ms, str(ms), ms // 1000, (NOW + timedelta(days=9)).isoformat()):
        assert uu._expiry({"expiry": form}).date() == (NOW + timedelta(days=9)).date(), form
    assert uu._expiry({"expiry": "soon"}) is None and uu._expiry({}) is None and uu._expiry({"expiry": 0}) is None


# ----- an MCX quote is a rupee quote and its chart is left alone ------------------------------------------------------------------------------

STOCK = {"ticker": "CMD-GOLD", "quote_asof": "2026-12-03T10:00:00+00:00", "sparkline_json": [2600.0, 2610.0], "prev_close": 2590.0}
Q = {"ltp": 76210.0, "day_open": 76000.0, "day_high": 76400.0, "day_low": 75800.0, "volume": 900, "vwap": 1.0, "upper": 1.0, "lower": 1.0, "prev_close": None, "traded_at": None}


def test_an_mcx_commodity_row_carries_its_rupee_unit_and_never_touches_the_dollar_chart():
    row = uq.to_row(STOCK, Q, NOW + timedelta(hours=4), bench=True, unit="₹/10 g")
    assert row["unit_label"] == "₹/10 g" and row["ltp"] == 76210.0 and row["day_open"] == 76000.0
    assert "sparkline_json" not in row, "the chart is a US-dollar series: it is left exactly as stored"
    assert row["volume"] is None and row["vwap"] is None and row["upper_circuit"] is None, "an index or a commodity has no company figures"
    assert row["prev_close"] is None, "a previous close from an earlier day is cleared, never kept beside today's price"


def test_an_index_row_has_no_unit_change_and_keeps_its_chart_moving():
    row = uq.to_row({**STOCK, "ticker": "IDX-NIFTY50"}, Q, NOW + timedelta(hours=4), bench=True)
    assert "unit_label" not in row and row["sparkline_json"][-1] == 76210.0


# ----- Yahoo's answer: yesterday's close is the close of yesterday, and nothing else is ------------------------------------------------------------

def test_the_multi_day_chart_previous_close_is_never_the_previous_close():
    q = wq.parse_yahoo(yahoo(D[:3], [346.75, 364.00, 379.95], live=379.95, chartPreviousClose=346.75))
    assert q["prev_close"] == 364.00, "the last close before today's session, not the close before the first bar of the range"
    assert q["day_open"] == 378.95, "today's own first price"
    q2 = wq.parse_yahoo(yahoo(D[:1], [379.95], live=379.95, chartPreviousClose=346.75))
    assert q2["prev_close"] is None, "one bar and nothing before it: no previous close is made up from the field"


def test_a_second_bar_for_the_same_day_replaces_the_first_but_the_open_stays_the_days_first():
    closes = [350.0, 364.0, 370.5, 379.95]
    text = yahoo([D[0], D[1], D[2], D[2]], closes, live=379.95, session=D[2])
    data = json.loads(text)
    data["chart"]["result"][0]["timestamp"][3] = data["chart"]["result"][0]["timestamp"][2] + 3600     # the same day, an hour later
    data["chart"]["result"][0]["indicators"]["quote"][0]["open"][3] = 377.0
    q = wq.parse_yahoo(json.dumps(data))
    assert q["prev_close"] == 364.0 and q["day_open"] == 369.5, "today's open is the first bar's (370.5 - 1), not the later bar's 377"
    assert q["sparkline"] == [350.0, 364.0, 379.95], "one point a day"


# ----- Screener's expandable balance sheet lines ------------------------------------------------------------------------------------------

RAW = {
    "Borrowings": {"Long term Borrowings": {"Mar 2025": 30, "Mar 2026": 25.5}, "Short term Borrowings": {"Mar 2025": "30.50", "Mar 2026": "27"}},
    "Other Liabilities": {"Trade Payables": {"Mar 2025": 90, "Mar 2026": 95}, "Advance from Customers": {"Mar 2026": 5}},
    "Fixed Assets": {"Gross Block": {"Mar 2025": 800, "Mar 2026": 860}},
    "Other Assets": {"Cash Equivalents": {"Mar 2025": 60, "Mar 2026": 70}, "Trade receivables": {"Mar 2025": 150, "Mar 2026": 160}, "Inventories": {"Mar 2025": 120, "Mar 2026": 130}},
}


def test_the_breakdown_lines_are_kept_by_name_in_period_order_and_nothing_else():
    got = wp.build_schedules(RAW)
    assert got["p"] == ["Mar 2025", "Mar 2026"]
    assert got["r"] == {"Long-Term Borrowings": [30.0, 25.5], "Short-Term Borrowings": [30.5, 27.0], "Trade Payables": [90.0, 95.0], "Gross Block": [800.0, 860.0],
                        "Cash & Equivalents": [60.0, 70.0], "Trade Receivables": [150.0, 160.0], "Inventories": [120.0, 130.0]}, "Advance from Customers is not a line the page shows"


def test_a_breakdown_in_lakhs_becomes_crore_and_a_period_without_a_figure_is_blank():
    got = wp.build_schedules({"Other Assets": {"Inventories": {"Mar 2025": 1250, "Mar 2026": None}, "Trade receivables": {"Mar 2026": 300}}}, "Consolidated Figures in Rs. Lakhs")
    assert got == {"p": ["Mar 2025", "Mar 2026"], "r": {"Inventories": [12.5, None], "Trade Receivables": [None, 3.0]}}


@pytest.mark.parametrize("raw", [None, {}, [], "x", {"Borrowings": None}, {"Borrowings": {"Long term Borrowings": {"not a period": 5}}}, {"Borrowings": {"Long term Borrowings": {"Mar 2026": True}}},
                                 {"Borrowings": {"Long term Borrowings": {"Mar 2026": 1e40}}}, {"Borrowings": {"Unknown line": {"Mar 2026": 5}}}])
def test_an_answer_that_holds_nothing_usable_is_nothing(raw):
    assert wp.build_schedules(raw) is None


def test_when_the_breakdowns_are_read_again():
    bal = {"p": ["Mar 2025", "Mar 2026"], "r": {"Borrowings": [1, 2]}}
    stored = {"p": ["Mar 2025", "Mar 2026"], "r": {}}
    due = lambda stored_, day, today, bal_=bal: wp.schedules_due(stored_, day, bal_, today, 90)  # noqa: E731
    assert due(None, None, "2026-12-04") is True, "never read"
    assert due(stored, "2026-12-01", "2026-12-04") is False, "read three days ago, same year"
    assert due(stored, "2026-08-01", "2026-12-04") is True, "older than 90 days"
    newer = {"p": ["Mar 2025", "Mar 2026", "Mar 2027"], "r": {"Borrowings": [1, 2, 3]}}
    assert due(stored, "2027-05-01", "2027-05-10", newer) is True, "the sheet has a newer year and the breakdowns are over a week old"
    assert due(stored, "2027-05-08", "2027-05-10", newer) is False, "but not asked for again within the week"
    assert wp.schedules_due(None, None, None, "2026-12-04", 90) is False and wp.schedules_due(None, None, {"p": [], "r": {}}, "2026-12-04", 90) is False, "no sheet, nothing to break down"


def test_a_profile_refresh_keeps_the_breakdowns_inside_the_sheet_it_writes():
    block = {"p": ["Mar 2026"], "r": {"Trade Payables": [95.0]}}
    fresh = lambda: {"balance": {"p": ["Mar 2026"], "r": {"Borrowings": [52.0]}}}  # noqa: E731
    got = wp.with_schedules(fresh(), block, "2026-12-03")
    assert got["balance"] == {"p": ["Mar 2026"], "r": {"Borrowings": [52.0]}, "s": block, "sd": "2026-12-03"}
    assert wp.with_schedules({"cashflow": {}}, block, "2026-12-03") == {"cashflow": {}}, "a profile with no sheet gets nothing"
    assert wp.with_schedules(fresh(), None, "2026-12-03") == fresh(), "no breakdowns to keep: the sheet is as it was"
    assert "sd" not in wp.with_schedules(fresh(), block, None)["balance"], "no day, no day stored"


# ----- a missing previous close is a dash wherever the day's change is shown ----------------------------------------------------------------------------------

def test_a_stock_or_index_with_no_previous_close_shows_a_dash_and_never_a_change_from_the_open(open_page):
    def nulls(be):
        for t in ("DEMOFORGE", "IDX-NIFTY50"):
            be.stocks[t]["prev_close"] = None
    page, be = open_page(setup=nulls)
    strip = [" ".join(x.split()) for x in page.locator("#strip > *").all_inner_texts()]
    nifty = next(x for x in strip if x.startswith("NIFTY 50 "))
    assert nifty.endswith("—") and "%" not in nifty, "the Nifty 50 on the pinned strip"
    assert any("+307.55 (+0.38%)" in x for x in strip), "an index with a previous close still shows both"
    movers = page.inner_text(".movers")
    assert "DEMOFORGE" not in movers, "a stock with no previous close cannot be a mover from the previous close"
    text = page.inner_text("#work").split("\n")
    i = next(k for k, line in enumerate(text) if line.startswith("DEMOFORGE ·"))
    head = [x.strip() for x in text[i:i + 6]]
    assert head[head.index("₹ 1,284.55") + 1] == "—", "the Market Digest card header shows a dash beside the price"
    page.click("#rail-list li.row:has-text('DEMOFORGE') .row-main")
    page.wait_for_selector(".co-h")
    assert "—" in page.inner_text(".co-px") and "%" not in page.inner_text(".co-px .mv2")
    assert page.problems == []


# ----- an MCX commodity: the rupee price is never set against the US-dollar series --------------------------------------------------------------------------

def mcx_gold(be):
    g = be.stocks["CMD-GOLD"]
    g.update(ltp=76210.0, day_open=76000.0, day_high=76400.0, day_low=75800.0, prev_close=75900.0, unit_label="₹/10 g", quote_source="upstox")


def test_an_mcx_gold_says_its_chart_and_averages_are_the_dollar_series_and_never_compares_them_with_the_rupee_price(open_page):
    from test_watchlist_terminal import cells, open_instrument, pivot_table
    page, be = open_page(setup=mcx_gold)
    open_instrument(page, "Gold", "Key Commodities")
    head = " ".join(page.inner_text(".co-px").split())
    assert head.startswith("76,210.00₹/10 g") and "+₹" not in head and "+310.00 (+0.41%)" in head, "the day's move is the rupee price against the previous rupee close, in the unit's own figure"
    note = "The live price is MCX's rupee quote (₹/10 g)"
    work = page.inner_text("#work")
    assert work.count(note) >= 2 and "US-dollar futures series (USD/oz)" in work, "said on the chart and again on the technicals"
    g = cells(page, "#co-technicals .tk-g")
    assert all("Price is" not in v[1] for k, v in g.items() if k.endswith("DMA")), "no gap between a rupee price and a dollar average"
    assert all("USD/oz" in v[0] for k, v in g.items() if k.endswith("DMA") and v[0] != "—"), "each average names its unit"
    assert page.locator("table.piv thead th").count() == 2 and "Price now" not in page.inner_text("table.piv"), "no distance column, no price row in the dollar pivots"
    assert "USD/oz" in page.inner_text("#co-technicals .tk-piv") and set(pivot_table(page)) >= {"R1", "Pivot", "S1"}
    rng = page.inner_text(".range >> nth=1")
    assert "52 weeks (USD/oz)" in rng and "Now" not in rng and page.locator(".range:nth-of-type(2) .track i").count() == 0, "no rupee marker on a dollar range"
    assert "Today" in page.inner_text(".range >> nth=0") and "Now" in page.inner_text(".range >> nth=0"), "today's range is all rupees and keeps its marker"
    assert page.problems == []


def test_a_commodity_quoted_in_its_own_dollar_unit_keeps_the_plain_labels(open_page):
    from test_watchlist_terminal import cells, open_instrument
    page, be = open_page()
    open_instrument(page, "Gold", "Key Commodities")
    work = page.inner_text("#work")
    assert "MCX's rupee quote" not in work and "52 weeks (" not in work
    g = cells(page, "#co-technicals .tk-g")
    assert any("Price is" in v[1] for k, v in g.items() if k.endswith("DMA")), "a dollar price is compared with the dollar averages as before"
    assert page.locator("table.piv thead th").count() == 3
