"""Price and results history: the parsers, the row builders and the chart request (radar/watchlist_history.py)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from radar import watchlist_filings as wf
from radar import watchlist_history as wh
from radar import watchlist_net as wn
from tests.screener_pages import PERIODS_Q, PERIODS_Y, chart_json, company_info, results_html
from tests.test_watchlist_filings import num, ratio, screener_html
from tests.watchlist_fakes import FakeResp, FakeWeb

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def page(**kw):
    return screener_html().replace("</body>", company_info(2726) + results_html(**kw) + "</body>")


# ----------------------------------------------------------------------------------------------- company id ----

def test_the_company_id_is_read_from_the_page_and_only_when_it_is_a_number():
    assert wh.parse_company_id(page()) == 2726
    for bad in ("", "<html></html>", company_info("abc"), company_info("0"), company_info("12345678901"), company_info("-5")):
        assert wh.parse_company_id(bad) is None, bad


# ------------------------------------------------------------------------------------------------- results ----

def test_quarterly_and_annual_results_are_read_period_by_period():
    res = wh.parse_results(page())
    q, a = res["quarterly"], res["annual"]
    assert q["p"] == PERIODS_Q and a["p"] == PERIODS_Y
    assert q["r"]["Sales"] == [231886.0, 240100.0, 251000.0, 260500.5], "thousands separators, Indian grouping and decimals"
    assert q["r"]["OPM %"] == [18.0, 17.0, 18.0, 19.0] and q["r"]["Tax %"][2] == -3.0
    assert q["r"]["Other Income"] == [3000.0, None, 3400.0, 2900.0], "a blank cell is a gap, not a zero"
    assert q["r"]["EPS in Rs"] == [19.2, 18.85, 22.3, -0.5]
    assert a["r"]["Net Profit"][-1] == 85000.0 and a["r"]["Dividend Payout %"] == [10.0, 10.0, 11.0, None]


def test_labels_are_clean_and_the_growth_and_filing_rows_are_left_out():
    q = wh.parse_results(page())["quarterly"]["r"]
    assert list(q) == ["Sales", "Expenses", "Operating Profit", "OPM %", "Other Income", "Interest", "Depreciation",
                       "Profit before tax", "Tax %", "Net Profit", "EPS in Rs"]
    assert not any("growth" in k.lower() or "pdf" in k.lower() or k.endswith("+") for k in q)
    for series in q.values():
        assert len(series) == len(PERIODS_Q)


def test_money_is_stored_in_crore_even_if_a_table_were_ever_in_lakh():
    lakh = wh.parse_results(page(sub="Standalone Figures in Rs. Lakhs"))["quarterly"]["r"]
    assert lakh["Sales"][0] == 2318.86, "231,886 lakh is 2,318.86 crore"
    assert lakh["OPM %"][0] == 18.0 and lakh["EPS in Rs"][0] == 19.2 and lakh["Tax %"][0] == 25.0, "per cent and per-share rows are not money"
    crore = wh.parse_results(page())["quarterly"]["r"]
    assert crore["Sales"][0] == 231886.0


def test_a_page_with_no_results_tables_gives_nothing_to_store():
    res = wh.parse_results(screener_html())
    assert res == {"quarterly": None, "annual": None}
    assert wh.financials_row("X", res, "2026-12-02T00:00:00+00:00") is None
    only_annual = wh.parse_results(page(quarterly=[]))
    assert only_annual["quarterly"] is None and only_annual["annual"]["p"] == PERIODS_Y
    row = wh.financials_row("X", only_annual, "2026-12-02T00:00:00+00:00")
    assert row["ticker"] == "X" and row["quarterly"] is None and row["annual"]["p"] == PERIODS_Y


def test_a_table_that_is_not_a_results_table_is_refused():
    odd = ('<section id="quarters"><table><thead><tr><th></th><th>Not a period</th></tr></thead>'
           '<tbody><tr><td>Sales</td><td>1</td></tr></tbody></table></section>')
    assert wh.parse_results(odd)["quarterly"] is None
    short_row = ('<section id="quarters"><table><thead><tr><th></th><th>Mar 2025</th><th>Jun 2025</th></tr></thead>'
                 '<tbody><tr><td>Sales</td><td>1</td></tr></tbody></table></section>')
    assert wh.parse_results(short_row)["quarterly"] is None, "a row that does not line up with the periods is dropped"


def test_a_year_that_was_not_twelve_months_long_keeps_its_note_and_does_not_cost_the_table():
    def annual(heads):
        th = "".join(f"<th>{h}</th>" for h in heads)
        tds = "".join(f"<td>{i + 1}</td>" for i in range(len(heads)))
        return (f'<section id="profit-loss"><p class="sub">Figures in Rs. Crores</p><table><thead><tr><th></th>{th}</tr></thead>'
                f'<tbody><tr><td>Sales</td>{tds}</tr></tbody></table></section>')
    got = wh.parse_results(annual(["Mar 2015 15m", "Mar 2016", "Mar 2017 9m", "TTM"]))["annual"]
    assert got["p"] == ["Mar 2015 15m", "Mar 2016", "Mar 2017 9m", "TTM"] and got["r"]["Sales"] == [1.0, 2.0, 3.0, 4.0]
    assert wh.parse_results(annual(["Mar 2024*", "Mar 2025"]))["annual"]["p"] == ["Mar 2024*", "Mar 2025"]
    for bad in (["Mar 2015", "Not a period"], ["Mar 2015", "2016"], ["Mar 2015", "Mar 2016 a very long trailing note"]):
        assert wh.parse_results(annual(bad))["annual"] is None, bad


def test_a_very_long_table_is_cut_to_the_most_recent_forty_periods():
    periods = [f"{m} {y}" for y in range(2000, 2020) for m in ("Mar", "Jun", "Sep", "Dec")]
    head = "".join(f"<th>{p}</th>" for p in periods)
    body = "<tr><td>Sales</td>" + "".join(f"<td>{i}</td>" for i in range(len(periods))) + "</tr>"
    t = wh.parse_results_table(__import__("bs4").BeautifulSoup(f'<section><table><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></section>', "html.parser").section)
    assert len(t["p"]) == wh.MAX_PERIODS and t["p"][-1] == "Dec 2019" and t["r"]["Sales"][-1] == 79.0 and len(t["r"]["Sales"]) == wh.MAX_PERIODS


def test_the_richer_parse_keeps_everything_the_ordinary_parse_found():
    full = wh.parse_page(page())
    plain = wf.parse_screener(page())
    for k in ("recognised", "blank", "name", "sector", "industry", "bse_code", "ratios", "announcements"):
        assert full[k] == plain[k], k
    assert full["company_id"] == 2726 and full["results"]["annual"]["p"] == PERIODS_Y


# --------------------------------------------------------------------------------------------------- chart ----

PAIRS = [("2005-04-01", "64.14"), ("2005-04-08", "63.26"), ("2010-01-01", "900.5"), ("2026-11-27", "1382.60"), ("2026-12-02", "1349.10")]


def test_the_chart_becomes_compact_arrays_with_the_all_time_high_and_low():
    row = wh.parse_chart(chart_json(PAIRS))
    assert row["closes"] == {"d": [20050401, 20050408, 20100101, 20261127, 20261202], "c": [64.14, 63.26, 900.5, 1382.6, 1349.1]}
    assert row["points"] == 5 and row["first_on"] == "2005-04-01" and row["last_on"] == "2026-12-02"
    assert (row["ath"], row["ath_on"]) == (1382.6, "2026-11-27") and (row["atl"], row["atl_on"]) == (63.26, "2005-04-08")


def test_the_chart_ignores_bad_points_and_sorts_by_day():
    messy = [("2020-03-02", "10"), ("2020-03-01", "12"), ("2020-03-01", "11"), ("nope", "5"), ("2020-03-03", "abc"), ("2020-03-04", "0"),
             ("2020-03-05", "-3"), ("2020-03-06", None), ["2020-03-07"], ("2020-03-08", "1e99")]
    row = wh.parse_chart(chart_json(messy))
    assert row["closes"]["d"] == [20200301, 20200302] and row["closes"]["c"] == [11.0, 10.0], "the later of two same-day points wins"
    assert row["points"] == 2


def test_the_high_and_low_on_a_tie_are_dated_on_the_most_recent_day_that_reached_them():
    row = wh.parse_chart(chart_json([("2020-01-01", "5"), ("2020-01-02", "9"), ("2020-01-03", "9"), ("2020-01-04", "5")]))
    assert (row["ath"], row["ath_on"]) == (9.0, "2020-01-03") and (row["atl"], row["atl_on"]) == (5.0, "2020-01-04")


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}", '{"datasets": []}', '{"datasets": [{"metric": "EPS", "values": [["2020-01-01", "1"]]}]}',
                                  '{"datasets": [{"metric": "Price", "values": []}]}', '{"datasets": [{"metric": "Price", "values": "x"}]}',
                                  '{"datasets": "x"}', '{"datasets": [{"metric": "Price", "values": [["bad", "1"]]}]}'])
def test_an_answer_with_no_prices_gives_nothing(text):
    assert wh.parse_chart(text) is None


def test_a_history_over_the_table_limit_keeps_the_most_recent_points():
    start = date(2000, 1, 1).toordinal()
    pairs = [(date.fromordinal(start + i).isoformat(), str(10 + i % 7)) for i in range(wh.MAX_POINTS + 250)]
    row = wh.parse_chart(chart_json(pairs))
    assert row["points"] == wh.MAX_POINTS == len(row["closes"]["d"]) == len(row["closes"]["c"])
    assert row["last_on"] == pairs[-1][0] and row["first_on"] == pairs[250][0]


WEEKLY = [("2020-01-03", "100"), ("2020-01-10", "110"), ("2025-11-28", "300"), ("2025-12-05", "310"), ("2026-11-27", "999")]
DAILY = [("2025-12-02", "305"), ("2025-12-03", "306"), ("2026-11-27", "400"), ("2026-12-01", "410")]


def two_series(url, _headers):
    return FakeResp(200, chart_json(DAILY if "days=400" in url else WEEKLY))


def test_daily_prices_of_the_last_year_replace_the_weekly_ones_from_their_first_day():
    row = wh.parse_chart(chart_json(WEEKLY), chart_json(DAILY))
    assert row["closes"]["d"] == [20200103, 20200110, 20251128, 20251202, 20251203, 20261127, 20261201]
    assert row["closes"]["c"] == [100.0, 110.0, 300.0, 305.0, 306.0, 400.0, 410.0], "no weekly point survives inside the daily window"
    assert (row["ath"], row["ath_on"]) == (410.0, "2026-12-01") and (row["atl"], row["atl_on"]) == (100.0, "2020-01-03")
    assert wh.parse_chart(chart_json(WEEKLY), "not json")["points"] == 5, "an unusable daily answer leaves the weekly history alone"
    assert wh.parse_chart(chart_json(WEEKLY))["points"] == 5


def test_the_chart_is_asked_for_twice_the_long_history_and_the_recent_daily_one():
    sleepless = dict(sleep=lambda _x: None)
    web = FakeWeb({"/api/company/2726/chart/": two_series})
    row, outcome = wh.fetch_chart(wn.Net(web, **sleepless), 2726)
    assert outcome == "ok" and row["points"] == 7
    urls = [u for u, _ in web.calls]
    assert urls == ["https://www.screener.in/api/company/2726/chart/?q=Price&days=10000&consolidated=false",
                    "https://www.screener.in/api/company/2726/chart/?q=Price&days=400&consolidated=false"]
    assert web.calls[0][1]["Accept"] == "application/json"


def test_chart_outcomes_when_screener_has_nothing_refuses_or_fails():
    sleepless = dict(sleep=lambda _x: None)
    assert wh.fetch_chart(wn.Net(FakeWeb({"chart": FakeResp(404, "nf")}), **sleepless), 5) == (None, "empty")
    assert wh.fetch_chart(wn.Net(FakeWeb({"chart": FakeResp(200, '{"datasets": []}')}), **sleepless), 5) == (None, "empty")
    refused = wn.Net(FakeWeb({"chart": FakeResp(429, "slow")}), **sleepless)
    assert wh.fetch_chart(refused, 5) == (None, "failed") and wh.fetch_chart(refused, 6) == (None, "failed")
    assert wh.fetch_chart(wn.Net(FakeWeb({"chart": FakeResp(500, "oops")}), **sleepless), 5) == (None, "failed")
    # the long history arrives but the recent one is refused: not a stored half-answer, a try-again-later
    half = FakeWeb({"chart": lambda url, h: FakeResp(200, chart_json(WEEKLY)) if "days=10000" in url else FakeResp(500, "oops")})
    assert wh.fetch_chart(wn.Net(half, **sleepless), 5) == (None, "failed")
    # no recent daily history at all (a 404): the weekly one stands alone
    only_long = FakeWeb({"chart": lambda url, h: FakeResp(200, chart_json(WEEKLY)) if "days=10000" in url else FakeResp(404, "nf")})
    row, outcome = wh.fetch_chart(wn.Net(only_long, **sleepless), 5)
    assert outcome == "ok" and row["points"] == 5


def test_history_rows_carry_the_ticker_and_the_time():
    row = wh.history_row("ABC", wh.parse_chart(chart_json(PAIRS)), "2026-12-02T00:00:00+00:00")
    assert row["ticker"] == "ABC" and row["checked_at"] == "2026-12-02T00:00:00+00:00" and set(row) >= {"closes", "points", "ath", "atl"}


# ------------------------------------------------------------------------------------------- NSE, by day ----

def nse_rows(*items):
    return json.dumps([{"symbol": s, "desc": "Updates", "attchmntText": t, "sort_date": when, "attchmntFile": f"https://nsearchives.nseindia.in/corporate/{s}.pdf", "seq_id": sid}
                       for s, t, when, sid in items])


def test_one_nse_day_is_asked_for_each_index_and_kept_only_for_known_tickers():
    body = nse_rows(("RELIANCE", "Order win", "2026-01-05 10:00:00", "1"), ("UNKNOWN", "x", "2026-01-05 11:00:00", "2"), ("RELIANCE", "Old one", "2025-02-01 09:00:00", "3"))
    web = FakeWeb({"corporate-announcements": FakeResp(200, body)})
    net = wn.Net(web, sleep=lambda _x: None)
    rows, answered = wh.fetch_nse_day(net, NOW, date(2026, 1, 5), {"RELIANCE"}, "sme")
    assert answered and [r["title"] for r in rows] == ["Order win", "Old one"], "the date of a past filing is kept, not rejected as too old"
    url, _ = web.calls[0]
    assert "index=sme" in url and "from_date=05-01-2026" in url and "to_date=05-01-2026" in url
    with pytest.raises(ValueError):
        wh.fetch_nse_day(net, NOW, date(2026, 1, 5), {"X"}, "debt")
    assert wh.fetch_nse_day(wn.Net(FakeWeb({"corporate": FakeResp(403, "no")}), sleep=lambda _x: None), NOW, date(2026, 1, 5), {"X"}, "equities") == ([], False)


# ---- two notes in one heading: "(S)" (standalone figures shown) together with a short year ("15m", "6m") ----------------------------

TWO_NOTES = ["Mar 2015 (S) 15m", "Mar 2015 (S) 6m", "Mar 2015 15m (S)", "Mar 2016 (S)", "Mar 2017", "TTM"]


def test_a_heading_with_two_notes_is_a_period_and_a_malformed_one_still_is_not():
    for ok in TWO_NOTES + ["Mar 2016 15m", "Mar 2024*", "Mar 2012 9m"]:
        assert wh.PERIOD.fullmatch(ok), ok
    for bad in ("", "weird", "2016", "Mar 2015 a b c", "Mar 2015 (S) 15m extra", "Mar 2015 (S) 15m 18m", "Mar 2015 toolongnotehere", "Mar 2016 a very long trailing note",
                "Mar 2015 (S) toolongnotehere", "Mar  2015", "March 2015 (S) 15m"):
        assert not wh.PERIOD.fullmatch(bad), bad


def _table(section_id, heads, rows, unit="Consolidated Figures in Rs. Crores / View Standalone"):
    th = "".join(f"<th>{h}</th>" for h in heads)
    body = "".join(f"<tr><td>{label}</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>" for label, vals in rows)
    return (f'<section id="{section_id}"><p class="sub">{unit}</p><table><thead><tr><th></th>{th}</tr></thead><tbody>{body}</tbody></table></section>')


def test_the_annual_results_table_survives_a_two_note_first_year_and_a_non_bank_and_a_bank_layout_both_read():
    n = len(TWO_NOTES)
    nonbank = [("Sales", range(1, n + 1)), ("Operating Profit", range(2, n + 2)), ("Net Profit", range(3, n + 3)), ("EPS in Rs", [1.5] * n)]
    bank = [("Revenue", range(1, n + 1)), ("Financing Profit", range(2, n + 2)), ("Financing Margin %", [34] * n), ("Net Profit", range(3, n + 3))]
    for rows, first in ((nonbank, "Sales"), (bank, "Revenue")):
        got = wh.parse_results(_table("profit-loss", TWO_NOTES, rows))["annual"]
        assert got and got["p"] == TWO_NOTES and list(got["r"])[0] == first and got["r"]["Net Profit"][0] == 3.0
    assert wh.financials_row("X", wh.parse_results(_table("profit-loss", TWO_NOTES, nonbank)), "2026-12-03T00:00:00+00:00")["annual"]["p"] == TWO_NOTES


def test_the_quarterly_table_is_unaffected_and_one_malformed_heading_still_costs_the_table():
    n = len(TWO_NOTES)
    rows = [("Sales", range(1, n + 1)), ("Net Profit", range(2, n + 2))]
    assert wh.parse_results(_table("quarters", TWO_NOTES, rows))["quarterly"]["p"] == TWO_NOTES
    broken = TWO_NOTES[:3] + ["Mar 2015 (S) 15m extra"] + TWO_NOTES[4:]
    assert wh.parse_results(_table("profit-loss", broken, rows))["annual"] is None


def test_the_balance_sheet_and_the_cash_flow_tables_survive_two_note_headings_too():
    from radar import watchlist_profile as wp
    n = len(TWO_NOTES)
    html = ("<html><body>"
            + _table("balance-sheet", TWO_NOTES, [("Equity Capital", [196] * n), ("Reserves", range(100, 100 + n)), ("Borrowings +", range(10, 10 + n)), ("Total Liabilities", range(500, 500 + n))])
            + _table("cash-flow", TWO_NOTES, [("Cash from Operating Activity +", range(50, 50 + n)), ("Cash from Investing Activity +", [-5] * n),
                                              ("Cash from Financing Activity +", [-9] * n), ("Net Cash Flow", [1] * n)])
            + "</body></html>")
    got = wp.parse_profile(html)
    assert got["balance"]["p"] == TWO_NOTES and list(got["balance"]["r"]) == ["Equity Capital", "Reserves", "Borrowings", "Total Liabilities"]
    assert got["balance"]["r"]["Borrowings"][0] == 10.0
    assert got["cashflow"]["p"] == TWO_NOTES and got["cashflow"]["r"]["Operating"][0] == 50.0 and got["cashflow"]["r"]["Investing"] == [-5.0] * n
    bad = html.replace("Mar 2015 (S) 6m", "Mar 2015 (S) 6m 9m")
    assert "balance" not in wp.parse_profile(bad) and "cashflow" not in wp.parse_profile(bad), "a malformed heading still costs the table, never half of it"


def test_the_shareholding_tables_read_two_note_headings_as_well():
    from radar import watchlist_profile as wp
    heads = ["Mar 2015 (S) 15m", "Mar 2016 (S)", "Mar 2017"]
    q = f'<div id="quarterly-shp"><table><thead><tr><th></th>{"".join(f"<th>{h}</th>" for h in heads)}</tr></thead><tbody><tr><td>Promoters +</td><td>60%</td><td>61%</td><td>62%</td></tr></tbody></table></div>'
    html = f'<section id="shareholding">{q}</section>'
    assert wp.parse_profile(html)["shareholding"]["q"]["p"] == heads
