"""The "What changed" facts, in a real browser: the panel on a company, the short lines on an overview card, and the optional
read-only database view behind the overview's volume and delivery lines.

The rules themselves (every threshold, n.m., bank layouts, hostile numbers) are tested one by one in test_watchlist_facts.py, on the
very file the page carries. This file checks that the page hands the rules the right figures and draws the answer safely, on a laptop and
on a phone. Every company, figure and filing is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in India."""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

import wl_backend as wb
from radar import watchlist_site as ws
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    ENV, TEMPLATE_JS, ann_row, built, chrome, csp_of, dayfmt, indian, open_company, open_page, origin, panel_text, reqs, row, script_of, show_all, wait_until)

FACTS_JS = Path(ws.FACTS)


def shot(page, name):
    folder = os.environ.get("WL_SHOTS")
    if folder:
        os.makedirs(folder, exist_ok=True)
        page.screenshot(path=os.path.join(folder, name + ".png"))
RES_TITLE = "Demo: financial results for the quarter"
BANNED = re.compile(r"\b(recommend\w*|advice|advis\w*|target\w*|strong\w*|weak\w*|beat|beats|miss|missed|record|outperform\w*|underperform\w*|bullish|bearish|upgrade\w*|downgrade\w*|"
                    r"surge\w*|plunge\w*|plummet\w*|soar\w*|crash\w*|rally|rallies|buy now|sell now|should|must|expect\w*|likely|momentum|breakout|lakh\w*|thousand\w*|"
                    r"good|bad|great|poor|healthy|worrying|concern\w*)\b", re.I)


# ---------- helpers ----------
def facts(page):
    """Each card in the panel as {id, head, hero, herok, tone, ctx, badge, lines, note, src, link}. `lines` are the figures in the card's closed drawer
    (results and block deals) and otherwise the card's one context line; `src` is the source pill, `link` the filing link beside it."""
    return page.eval_on_selector_all("#work .fc-grid .fc", """lis => lis.map(li => ({
        id: li.dataset.f, head: li.dataset.head,
        hero: li.querySelector('.fc-v').textContent, herok: li.querySelector('.fc-k').textContent,
        tone: ['up', 'down', 'flat'].find(t => li.classList.contains('fc-' + t)),
        ctx: li.querySelector('.fc-ctx').textContent,
        badge: li.querySelector('.fact-new') ? li.querySelector('.fact-new').textContent : '',
        lines: li.querySelector('details') ? [...li.querySelectorAll('details .fact-l')].map(x => x.textContent) : [li.querySelector('.fc-ctx').textContent],
        note: li.querySelector('.fact-note') ? li.querySelector('.fact-note').textContent : '',
        src: li.querySelector('.fc-pill').textContent,
        link: li.querySelector('.fc-src a') ? li.querySelector('.fc-src a').getAttribute('href') : ''
    }))""")


def heads(page):
    return [f["head"] for f in facts(page)]


def panels(page):
    return page.eval_on_selector_all("#work .panel > .ph h2", "els => els.map(e => e.textContent)")


def to_overview(page):
    """Back to the overview: the Watchlist button on a phone, the digest switch (hidden on a laptop) otherwise."""
    if page.locator("button.back").is_visible():
        to_overview(page)
    else:
        page.evaluate("document.querySelector('#msw button[data-m=\"digest\"]').click()")
    page.wait_for_selector("#work .card")


def card_lines(page, ticker):
    return page.locator("#work .card", has_text=ticker).first.locator(".c-fact").all_inner_texts()


def stock(be, ticker, **kw):
    """The day move is measured from today's open, so a fixture that sets the base of the move (`prev_close`) sets the open to match."""
    if "prev_close" in kw and "day_open" not in kw:
        kw["day_open"] = kw["prev_close"]
    be.stocks[ticker].update(kw)


def results_filing(be, ticker, minutes=60 * 5, title=RES_TITLE, i=900):
    be.anns.append(ann_row(i, ticker, title, "Result", minutes, pdf="https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-res.pdf", source="bse"))


def block(q, rows):
    return wb._block(q, rows)


Q = ["Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]


def spike_everything(be):
    """DEMOFORGE with every kind of change at once: a new results filing, a 6% day move within 1% of the 52-week high, 5x volume and
    20 points more delivery than usual. (Block deals, results and the rest are already in the demo data.)"""
    results_filing(be, "DEMOFORGE", 60 * 5)
    stock(be, "DEMOFORGE", prev_close=1200.0, ltp=1272.0, w52_high=1280.0, w52_low=800.0)
    s = be.activity["DEMOFORGE"]["sessions"]
    s["p"][-6] = 41.5          # the demo file leaves one delivery % blank (as the real one sometimes does): with it blank there is, rightly, no 20-session average
    s["v"][-1] = int(sum(s["v"][-21:-1]) / 20 * 5)
    s["p"][-1] = round(sum(s["p"][-21:-1]) / 20 + 20, 2)


# ============================================================================================================ the panel ===

def test_the_panel_sits_directly_below_results_and_shows_what_the_stored_data_says(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    assert panels(page)[:6] == ["Executive Snapshot", "Price history", "Technicals & Pivot Levels", "AI Market Brief", "Results", "What changed"]
    assert page.evaluate("""() => { const h = [...document.querySelectorAll('#work .panel')].find(p => p.querySelector('h2').textContent === 'What changed'), r = document.querySelector('#co-results');
        return h.parentElement === r.parentElement && r.nextElementSibling === h; }"""), "the same column, the very next panel after Results"
    assert page.locator("#work .panel:has(h2:text-is('What changed')) .sub").inner_text() == "Stored data · information only"
    got = facts(page)
    assert [f["head"] for f in got] == ["Results for the quarter ended Sep 2026", "Block deals in the last 7 days · latest 30 Nov 2026"]
    res, blk = got
    # results: both amounts in crores, year on year and quarter on quarter from the same quarter's label, the margin in points
    assert res["lines"] == [
        "Sales ₹ 402 Cr · YoY 14.2% higher (₹ 352 Cr, Sep 2025) · QoQ 3.3% higher (₹ 389 Cr, Jun 2026)",
        "Net profit ₹ 43.90 Cr · YoY 33.4% higher (₹ 32.90 Cr, Sep 2025) · QoQ 8.9% higher (₹ 40.30 Cr, Jun 2026)",
        "OPM 17.7% · YoY 1.2 percentage points higher (16.5%, Sep 2025) · QoQ 0.5 percentage points higher (17.2%, Jun 2026)"]
    assert res["src"] == "Screener quarterly results · updated 30 Nov 2026" and res["badge"] == "" and res["note"] == ""
    # block deals in the last 7 days: the 20 Nov sell and the older ones are outside; buy and sell are totalled apart, in crores
    assert blk["lines"] == ["Buy side: 2 deals · 16,50,000 shares · ₹ 207.79 Cr", "Sell side: 1 deal · 12,50,000 shares · ₹ 158.19 Cr"]
    assert "one trade can be listed" in blk["note"] and blk["src"] == "NSE block deals file"
    assert "No fact met" not in page.inner_text("#work")
    assert page.problems == []


def test_no_fact_met_its_rule_is_said_in_words_with_the_rules_and_never_as_nothing_changed(open_page):
    page, be = open_page()
    open_company(page, "DEMOTEXT")                         # no history, results, activity or deals stored, a small move
    assert facts(page) == []
    text = " ".join(page.locator("#work .panel:has(h2:text-is('What changed'))").inner_text().split())
    assert "No fact met its rule on the data held for this stock." in text
    assert "nothing changed" not in text.lower() and "no change" not in text.lower()
    rules = page.locator("#work .panel:has(h2:text-is('What changed')) .hist-note").inner_text()
    for part in ("a day move of 5% or more", "within 1% of its 52-week high or low", "volume 2 times or more", "delivery 15 percentage points or more", "previous 20 sessions",
                 "block deals in the last 7 days", "Up to 3 are shown."):
        assert part in rules, part


def test_at_most_three_facts_are_shown_in_a_fixed_order_with_the_rest_left_out(open_page):
    page, be = open_page(setup=spike_everything)
    open_company(page, "DEMOFORGE")
    got = facts(page)
    assert [f["head"] for f in got] == ["Results filing dated 1 Dec 2026", "Results for the quarter ended Sep 2026", "Day move: 6.0% higher than today's open"]
    assert got[0]["badge"] == "Newly reported" and got[0]["lines"] == [RES_TITLE]
    assert got[0]["src"] == "BSE filing · 1 Dec 2026" and got[0]["link"] == "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-res.pdf"
    assert got[2]["lines"] == ["Latest price ₹ 1,272.00 against today's open of ₹ 1,200.00."] and got[2]["src"] == "Quote · ~15 min delayed · 1 Dec 2026"
    assert page.locator("#work .fc").count() == 3
    # the facts beyond the third are not shown anywhere on the page
    body = page.inner_text("#work")
    assert "52-week high of" not in body and "End-of-day volume" not in body and "End-of-day delivery" not in body


@pytest.mark.parametrize("hide", [["resnew"], ["resnew", "results"], ["resnew", "results", "move"]])
def test_each_fact_appears_when_the_ones_before_it_are_not_there(open_page, hide):
    """Walk down the priority list by taking the leading facts away one at a time."""
    def setup(be):
        spike_everything(be)
        if "resnew" in hide:
            be.anns[:] = [a for a in be.anns if a["id"] != 900]
        if "results" in hide:
            be.financials.pop("DEMOFORGE")
        if "move" in hide:
            stock(be, "DEMOFORGE", prev_close=1270.0)
    page, be = open_page(setup=setup)
    open_company(page, "DEMOFORGE")
    want = {1: ["Results for the quarter ended Sep 2026", "Day move: 6.0% higher than today's open", "Within 1% of its 52-week high of ₹ 1,280.00"],
            2: ["Day move: 6.0% higher than today's open", "Within 1% of its 52-week high of ₹ 1,280.00"],
            3: ["Within 1% of its 52-week high of ₹ 1,280.00"]}[len(hide)]
    got = heads(page)
    assert got[:len(want)] == want[:len(got)] and len(got) <= 3
    if len(hide) == 3:
        got = heads(page)
        assert got[1].startswith("End-of-day volume 5.0 times the average of the previous 20 sessions")
        assert got[2].startswith("End-of-day delivery 20.0 percentage points higher than its average of the previous 20 sessions")


def test_volume_and_delivery_say_end_of_day_and_use_the_previous_20_sessions_only(open_page):
    def setup(be):
        s = be.activity["DEMOFORGE"]["sessions"]
        s["p"][-6] = 41.5
        s["v"][-1] = int(sum(s["v"][-21:-1]) / 20 * 3)
        s["p"][-1] = round(sum(s["p"][-21:-1]) / 20 + 18, 2)
        be.financials.pop("DEMOFORGE"); be.blocks[:] = [d for d in be.blocks if d["ticker"] != "DEMOFORGE"]
    page, be = open_page(setup=setup)
    s = be.activity["DEMOFORGE"]["sessions"]
    avg_v, avg_p = sum(s["v"][-21:-1]) / 20, sum(s["p"][-21:-1]) / 20
    open_company(page, "DEMOFORGE")
    vol, dlv = facts(page)
    assert vol["head"] == "End-of-day volume 3.0 times the average of the previous 20 sessions"
    assert vol["lines"] == [f"Volume on 30 Nov 2026 was {indian(s['v'][-1])} shares against an average of {indian(avg_v)} shares over the previous 20 sessions."]
    assert vol["src"] == "NSE end-of-day file · End of day · 30 Nov 2026"
    assert dlv["head"] == "End-of-day delivery 18.0 percentage points higher than its average of the previous 20 sessions"
    assert dlv["lines"] == [f"Delivery on 30 Nov 2026 was {s['p'][-1]:.1f}% of traded shares against an average of {avg_p:.1f}% over the previous 20 sessions."]
    assert dlv["src"] == "NSE end-of-day file · End of day · 30 Nov 2026"
    assert "lakh" not in page.inner_text("#work").lower()


def test_a_company_with_too_few_or_stale_sessions_gets_no_volume_fact(open_page):
    def setup(be):
        s = be.activity["DEMOPHARMA"]["sessions"]
        s["v"][-1] = 10**9
        be.activity["DEMOCHEM"]["sessions"] = {k: v[:-1] for k, v in be.activity["DEMOFORGE"]["sessions"].items()}   # ends a session earlier, still current
        for k in be.activity["DEMOCHEM"]["sessions"]:
            be.activity["DEMOCHEM"]["sessions"][k] = be.activity["DEMOCHEM"]["sessions"][k][:20]                      # but only 20 sessions: no 20-session average
        be.stocks["DEMOPHARMA"]["ltp"] = 851.95
    page, be = open_page(setup=setup)
    open_company(page, "DEMOPHARMA")
    assert any(h.startswith("End-of-day volume") for h in heads(page)), "52 stored sessions are enough"
    to_overview(page)
    open_company(page, "DEMOCHEM")
    assert not any("End-of-day" in h for h in heads(page))


def test_a_new_high_in_the_stored_history_is_said_once_and_a_peak_older_than_the_series_blocks_it(open_page):
    def setup(be):
        h = be.history["DEMOFORGE"]
        h["closes"]["c"][-1] = 2000.0; h["ath"] = 2000.0; h["ath_on"] = "2026-12-01"
        stock(be, "DEMOFORGE", ltp=1995.0, prev_close=1990.0, w52_high=2000.0, w52_low=900.0)       # also within 1% of its 52-week high: said once, as the longer record
        be.financials.pop("DEMOFORGE")
    page, be = open_page(setup=setup)
    open_company(page, "DEMOFORGE")
    got = facts(page)
    assert got[0]["head"] == "Latest close is the highest close in the stored price history"
    assert got[0]["lines"] == ["Latest close ₹ 2,000.00 on 1 Dec 2026, against every earlier stored close from 4 Dec 2015."]
    assert got[0]["src"] == "Stored price history · 4 Dec 2015 to 1 Dec 2026"
    assert not any(f["head"].startswith("Within 1% of its 52-week high") for f in got)
    # the stored all-time high is above the latest close (an old peak the weekly closes no longer hold): no claim
    page2, be2 = open_page(setup=lambda b: (setup(b), b.history["DEMOFORGE"].update(ath=2600.0)))
    open_company(page2, "DEMOFORGE")
    assert not any("highest close" in h for h in heads(page2))
    assert any(h.startswith("Within 1% of its 52-week high") for h in heads(page2))


def test_a_stale_or_unusable_quote_gives_no_price_facts(open_page):
    def setup(be):
        stock(be, "DEMOTEXT", prev_close=300.0, ltp=330.0, w52_high=331.0, w52_low=200.0, quote_asof=wb._iso(60 * 24 * 8))
        stock(be, "DEMOAUTO", prev_close=2000.0, ltp="2200", w52_high={"a": 1}, w52_low=[], quote_asof="not a date")
    page, be = open_page(setup=setup)
    for t in ("DEMOTEXT", "DEMOAUTO"):
        open_company(page, t)
        assert facts(page) == [], t
        to_overview(page)
    assert page.problems == []


def test_the_quote_label_is_the_pages_own_freshness_wording(open_page):
    page, be = open_page(setup=lambda b: (stock(b, "DEMOPACK", prev_close=100.0, ltp=108.0, w52_high=300.0, w52_low=50.0)))
    open_company(page, "DEMOPACK")                          # an end-of-day (bhavcopy) quote
    assert facts(page)[0]["src"] == "Quote · End of day · 1 Dec 2026"


def test_a_bank_shows_revenue_and_financing_margin_and_a_recent_results_filing_is_newly_reported(open_page):
    page, be = open_page()
    open_company(page, "DEMOBANK")
    got = facts(page)
    assert [f["head"] for f in got] == ["Results filing dated 28 Nov 2026", "Results for the quarter ended Sep 2026"]
    assert got[0]["badge"] == "Newly reported" and got[0]["lines"] == ["Demo: Financial results for the quarter"] and got[0]["src"] == "BSE filing · 28 Nov 2026"
    assert got[0]["link"].startswith("https://www.bseindia.com/")
    # only four quarters are stored, so there is no Sep 2025 column: no year-on-year figure is made up
    assert got[1]["lines"] == ["Revenue ₹ 1,342 Cr · QoQ 2.8% higher (₹ 1,305 Cr, Jun 2026)", "Net profit ₹ 148 Cr · QoQ 5.7% higher (₹ 140 Cr, Jun 2026)",
                               "Financing margin 34.0% · QoQ unchanged (34.0%, Jun 2026)"]


def test_not_meaningful_bases_show_both_amounts_and_n_m_with_the_reason(open_page):
    def setup(be):
        be.financials["DEMOFORGE"]["quarterly"] = block(Q, {"Sales": [0, 0, 0, 0, 0, 0, None, 402], "Net Profit": [0, 0, 0, -4.1, 0, 0, 40.3, -5], "OPM %": [0, 0, 0, 9, 0, 0, 8, 8]})
    page, be = open_page(setup=setup)
    open_company(page, "DEMOFORGE")
    res = facts(page)[0]
    assert res["lines"][0] == "Sales ₹ 402 Cr · YoY n.m. (₹ 0.00 Cr, Sep 2025) · QoQ n.m. (—, Jun 2026)"
    assert res["lines"][1] == "Net profit ₹ −5.00 Cr · YoY n.m. (₹ −4.10 Cr, Sep 2025) · QoQ n.m. (₹ 40.30 Cr, Jun 2026)"
    assert res["lines"][2] == "OPM 8.0% · YoY 1.0 percentage points lower (9.0%, Sep 2025) · QoQ unchanged (8.0%, Jun 2026)"
    assert res["note"].startswith("YoY compares with the same quarter a year earlier") and "n.m. means the comparison is not meaningful" in res["note"]


def test_a_layout_the_page_cannot_compare_says_so_and_a_missing_table_says_nothing(open_page):
    def setup(be):
        be.financials["DEMOFORGE"]["quarterly"] = block(Q, {"Premium Earned": [1] * 8, "Claims": [2] * 8})
    page, be = open_page(setup=setup)
    open_company(page, "DEMOFORGE")
    res = facts(page)[0]
    assert res["head"] == "Results layout not supported yet" and res["ctx"] == "Results layout not supported yet" and res["hero"] == "—" and res["src"].startswith("Screener quarterly results")
    to_overview(page)
    open_company(page, "DEMOTEXT")                         # no financials row at all
    assert not any("Results" in h for h in heads(page))


def test_a_company_view_that_could_not_load_its_details_still_shows_what_the_overview_holds_and_says_it_may_be_incomplete(open_page):
    page, be = open_page()
    be.fail["news_items"] = 500
    open_company(page, "DEMOFORGE")
    assert facts(page) == []
    assert "Some stored data could not be loaded, so this list may be incomplete." in page.locator("#work .panel:has(h2:text-is('What changed'))").inner_text()
    assert page.problems == []


def test_the_panel_reads_what_is_already_loaded_and_adds_no_request_and_no_write(open_page):
    page, be = open_page(setup=spike_everything)
    be.log.clear()
    open_company(page, "DEMOFORGE")
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert all(r["method"] == "GET" for r in rest)
    for t in ("stock_history", "stock_financials", "stock_activity", "block_deals"):
        assert len([r for r in rest if r["path"].endswith("/" + t)]) == 1, t
    assert {r["path"].rsplit("/", 1)[-1] for r in rest} <= {"announcements", "news_items", "stock_briefs", "stock_history", "stock_financials", "stock_activity", "block_deals", "stocks"}


# ====================================================================================================== overview cards ===

def test_an_overview_card_shows_at_most_two_facts_under_its_own_line_and_keeps_the_block_cue(open_page):
    page, be = open_page(setup=spike_everything)
    card = page.locator("#work .card", has_text="DEMOFORGE").first
    lines = card_lines(page, "DEMOFORGE")
    # six things changed; a card holds two, in the fixed order. The card's own line is the order-win filing (the newest important item), not the results filing.
    assert lines == ["Newly reported: results filing dated 1 Dec 2026", "Day move: 6.0% higher than today's open"]
    assert card.locator(".ai").inner_text().startswith("Demo: Outcome of board meeting")
    assert card.locator(".c-blk").count() == 1 and card.locator(".c-blk").inner_text().startswith("Block deals in the last 7 days · latest 30 Nov")
    order = card.evaluate("e => [...e.children].map(c => c.className.split(' ')[0])")
    assert order.index("ai") < order.index("ai-src") < order.index("c-facts") < order.index("c-blk")
    assert "Block deals" not in " ".join(lines), "the block deal cue keeps its own line"
    label = card.get_attribute("aria-label")
    assert label.startswith("Open Demo Forge Industries Ltd. Newly reported: results filing dated 1 Dec 2026. Day move: 6.0% higher") and "Block deals in the last 7 days" in label
    # when the results filing is the newest important item it is the card's own line, so it is not said twice and the next facts move up
    page2, be2 = open_page(setup=lambda b: (spike_everything(b), b.anns.__setitem__(slice(None), [a for a in b.anns if a["id"] != 900]), results_filing(b, "DEMOFORGE", 20)))
    assert card_lines(page2, "DEMOFORGE") == ["Day move: 6.0% higher than today's open", "Within 1% of its 52-week high of ₹ 1,280.00"]
    assert page2.locator("#work .card", has_text="DEMOFORGE").locator(".ai").inner_text() == RES_TITLE


def test_a_results_filing_is_newly_reported_on_a_card_when_it_is_not_the_cards_own_line(open_page):
    def setup(be):
        results_filing(be, "DEMOTEXT", 60 * 10)
        be.anns.append(ann_row(901, "DEMOTEXT", "Demo: Disclosure of order received", "Company Update", 60 * 2, pdf=None))      # newer, and the card's line
        stock(be, "DEMOTEXT", prev_close=300.0, ltp=330.0, w52_high=400.0, w52_low=250.0)
    page, be = open_page(setup=setup)
    assert card_lines(page, "DEMOTEXT") == ["Newly reported: results filing dated 1 Dec 2026", "Day move: 10.0% higher than today's open"]
    # and when the filing IS the card's line, it is left out of the facts
    page2, be2 = open_page()
    assert card_lines(page2, "DEMOBANK") == []
    assert "Demo: Financial results for the quarter" in page2.locator("#work .card", has_text="DEMOBANK").inner_text()


def test_a_card_shows_no_results_or_stored_history_fact_because_the_overview_does_not_load_them(open_page):
    def setup(be):
        h = be.history["DEMOFORGE"]; h["closes"]["c"][-1] = 5000.0; h["ath"] = 5000.0
        be.financials["DEMOFORGE"]["quarterly"] = block(Q, {"Sales": [1] * 8, "Net Profit": [1] * 8})
    page, be = open_page(setup=setup)
    text = page.locator("#work .card", has_text="DEMOFORGE").inner_text()
    assert "Results for the quarter" not in text and "highest close" not in text
    assert [r for r in be.log if r["path"].endswith("/stock_financials") or r["path"].endswith("/stock_history")] == []


def test_cards_without_a_change_have_no_facts_block_at_all(open_page):
    page, be = open_page()
    assert page.locator("#work .card").count() >= 8
    assert page.locator("#work .c-facts").count() == 0


# ------------------------------------------------------------------------------------------ the optional database view ---

SIG = {"ticker": "DEMOAUTO", "session_on": "2026-11-30", "volume": 2_400_000, "avg_volume_20": 1_000_000, "delivery_pct": 70.0, "avg_delivery_20": 40.0}


def test_the_overview_shows_volume_and_delivery_lines_from_the_view_and_asks_for_it_once_by_ticker_with_named_columns(open_page):
    page, be = open_page(setup=lambda b: b.signals.append(dict(SIG)))
    assert card_lines(page, "DEMOAUTO") == ["End-of-day volume 2.4 times the average of the previous 20 sessions (30 Nov 2026)",
                                            "End-of-day delivery 30.0 percentage points higher than its average of the previous 20 sessions (30 Nov 2026)"]
    asked = [r for r in be.log if r["path"].endswith("/watchlist_signals")]
    assert len(asked) == 1 and asked[0]["method"] == "GET"
    assert asked[0]["query"]["select"] == "ticker,session_on,volume,avg_volume_20,delivery_pct,avg_delivery_20" and asked[0]["query"]["ticker"].startswith("in.(")
    assert asked[0]["query"]["limit"] == "1000"


def test_without_the_view_or_with_bad_rows_the_overview_simply_has_no_such_line(open_page):
    page, be = open_page(setup=lambda b: b.fail.update({"watchlist_signals": 404}))
    assert page.locator("#work .c-facts").count() == 0 and page.locator("#work .card").count() >= 8 and page.problems == []
    bad = [{**SIG, "session_on": "soon"}, {**SIG, "ticker": 5}, {**SIG, "volume": "@@", "avg_volume_20": 0, "delivery_pct": "n/a"}]
    page2, be2 = open_page(setup=lambda b: b.signals.extend(bad))
    assert card_lines(page2, "DEMOAUTO") == [] and page2.problems == []
    # a row that is good in one figure and bad in the other keeps the good one: a delivery figure over 100% or a negative average is dropped, the volume line stays
    page3, be3 = open_page(setup=lambda b: b.signals.append({**SIG, "delivery_pct": 140, "avg_delivery_20": -3}))
    assert card_lines(page3, "DEMOAUTO") == ["End-of-day volume 2.4 times the average of the previous 20 sessions (30 Nov 2026)"]


def test_a_session_that_is_a_week_old_in_the_view_is_not_shown(open_page):
    page, be = open_page(setup=lambda b: b.signals.append({**SIG, "session_on": "2026-11-20"}))
    assert card_lines(page, "DEMOAUTO") == []


# ========================================================================================== hostile values and wording ===

HOSTILE = '<img src=x onerror="window.__pwned=1"> Results <b onmouseover="window.__pwned=1">for the quarter</b>'


def test_hostile_text_and_numbers_are_shown_as_plain_text_or_dropped_and_never_run(open_page):
    def setup(be):
        results_filing(be, "DEMOFORGE", 60 * 5, title=HOSTILE + " " + "x" * 600)
        be.financials["DEMOFORGE"]["quarterly"] = block(Q[:-1] + ["<script>window.__pwned=1</script>" + "y" * 5000],
                                                        {"Sales": ["1e999", "x", None, "<b>", 5, 6, 7, 402], "Net Profit": [{"a": 1}, [2], 3, 4, 5, 6, 7, 8]})
        stock(be, "DEMOFORGE", ltp="1e999", prev_close="-1", w52_high="<b>", w52_low=None, quote_asof="<img src=x>")
        be.activity["DEMOFORGE"]["sessions"]["v"][-1] = "<img src=x onerror=window.__pwned=1>"
        be.blocks.append({"id": 99, "ticker": "DEMOFORGE", "deal_on": "2026-11-30", "client": HOSTILE, "side": "BUY", "quantity": "1e999", "price": "<b>", "value_cr": {"a": 1}})
    page, be = open_page(setup=setup)
    open_company(page, "DEMOFORGE")
    got = facts(page)
    assert got and got[0]["badge"] == "Newly reported"
    assert got[0]["lines"][0].startswith('<img src=x onerror="window.__pwned=1"> Results <b onmouseover="window.__pwned=1">for the quarter</b>') and len(got[0]["lines"][0]) <= 160
    res = [f for f in got if f["head"].startswith("Results for") or f["head"].startswith("Results layout")]
    assert res and all(len(f["head"]) < 80 for f in got)
    assert page.evaluate("window.__pwned === undefined")
    assert page.locator("#work .panel:has(h2:text-is('What changed')) img, #work .panel:has(h2:text-is('What changed')) b, #work .panel:has(h2:text-is('What changed')) script").count() == 0
    assert page.problems == []
    to_overview(page)
    assert page.evaluate("window.__pwned === undefined") and page.problems == []


def test_every_fact_on_every_company_and_card_is_plain_neutral_wording(open_page):
    page, be = open_page(setup=lambda b: (spike_everything(b), b.signals.append(dict(SIG))))
    seen = []
    seen += page.eval_on_selector_all("#work .c-fact", "els => els.map(e => e.textContent)")
    for t in ("DEMOFORGE", "DEMOBANK", "DEMOPHARMA", "DEMOTEXT"):
        open_company(page, t)
        seen.append(page.locator("#work .panel:has(h2:text-is('What changed'))").inner_text())
    text = " ".join(seen)
    assert text.strip() and not BANNED.search(text), BANNED.search(text)
    assert not re.search(r"\b(buy|sell)\b", re.sub(r"Buy side|Sell side|Buy and sell sides", "", text), re.I)


# ============================================================================================ design and the phone ===

def test_the_cards_use_the_brand_colours_type_and_tabular_numerals_and_never_the_results_class(open_page):
    page, be = open_page(setup=spike_everything)
    open_company(page, "DEMOFORGE")
    css = page.evaluate("""() => {
        const q = s => getComputedStyle(document.querySelector(s));
        return { hero: q('.fc-v').fontFamily, heron: q('.fc-v').fontVariantNumeric, herocol: q('.fc-v').color, key: q('.fc-k').color, ctx: q('.fc-ctx').fontFamily, ctxn: q('.fc-ctx').fontVariantNumeric,
                 pill: q('.fc-pill').backgroundColor, pillb: q('.fc-pill').borderTopColor, pillr: q('.fc-pill').borderRadius, card: q('.fc').backgroundColor, cardb: q('.fc').borderTopColor,
                 edge: q('.fc-up').borderLeftColor, edgew: q('.fc-up').borderLeftWidth, flat: q('.fc-flat').borderLeftColor, badge: q('.fact-new').backgroundColor, badgec: q('.fact-new').color,
                 panel: q('#work .panel').backgroundColor, page: q('body').backgroundColor }
    }""")
    assert "Instrument Serif" in css["hero"] and "tabular-nums" in css["heron"] and css["herocol"] == "rgb(6, 54, 49)"
    assert "IBM Plex Sans" in css["ctx"] and "tabular-nums" in css["ctxn"]
    assert css["card"] == "rgb(255, 255, 255)" and css["cardb"] == "rgb(226, 218, 205)" and css["pill"] == "rgb(244, 238, 230)" and css["pillb"] == "rgb(226, 218, 205)"
    assert css["edge"] == "rgb(6, 54, 49)" and css["edgew"] == "4px" and css["flat"] == "rgb(226, 218, 205)" and css["page"] == "rgb(244, 238, 230)"
    assert css["badge"] == "rgb(231, 238, 235)" and css["badgec"] == "rgb(4, 79, 72)"
    classes = page.eval_on_selector_all("#work .panel:has(h2:text-is('What changed')) *", "els => [...new Set(els.flatMap(e => [...e.classList]))]")
    allowed = {"panel", "ph", "pb", "sub", "mut", "hist-note", "fc-wrap", "fc-grid", "fc", "fc-up", "fc-down", "fc-flat", "fc-hero", "fc-v", "fc-k", "fc-ctx", "fc-more", "fc-src", "fc-pill",
               "fact-new", "fact-l", "fact-note"}
    assert "res" not in classes and set(classes) <= allowed, set(classes) - allowed
    cards = page.eval_on_selector_all("#work .card .c-facts *", "els => [...new Set(els.flatMap(e => [...e.classList]))]")
    assert set(cards) <= {"c-fact"}
    assert page.evaluate("[...document.styleSheets].every(s => [...s.cssRules].every(r => !/gradient|neon|box-shadow:[^;]*rgba\\(0, 255/.test(r.cssText)))")


def card_boxes(page):
    return page.eval_on_selector_all("#work .fc-grid .fc", "els => els.map(e => { const b = e.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.top), Math.round(b.width), Math.round(b.height)]; })")


def test_at_1440_the_cards_sit_two_across_in_the_left_column_in_equal_widths_with_a_serif_hero_and_a_closed_drawer(open_page):
    page, be = open_page(viewport=(1440, 900), setup=spike_everything)
    open_company(page, "DEMOFORGE")
    cards = card_boxes(page)
    assert len(cards) == 3, "the three facts the rules allow"
    assert cards[0][1] == cards[1][1] and cards[0][0] < cards[1][0], "two across in the first row (the column is narrower than the full width)"
    assert cards[2][1] > cards[0][1] and cards[2][0] == cards[0][0], "the third wraps under the first"
    assert max(c[2] for c in cards) - min(c[2] for c in cards) <= 2, "equal widths"
    assert cards[0][0] + cards[0][2] <= cards[1][0], "no card overlaps the next"
    assert cards[0][3] == cards[1][3], "the cards in a row are the same height"
    for f in page.locator("#work .fc").all():
        css = f.evaluate("""e => { const v = getComputedStyle(e.querySelector('.fc-v')), p = getComputedStyle(e.querySelector('.fc-pill'));
            return { ff: v.fontFamily, fs: parseFloat(v.fontSize), tn: v.fontVariantNumeric, pill: p.backgroundColor, drawer: [...e.querySelectorAll('details.fc-more')].map(d => d.open) }; }""")
        assert "Instrument Serif" in css["ff"] and css["fs"] >= 26 and "tabular-nums" in css["tn"] and css["pill"] == "rgb(244, 238, 230)" and not any(css["drawer"]), css
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []
    shot(page, "changed_1440")


def test_the_left_edge_follows_the_direction_deep_green_up_terracotta_down_hairline_for_a_range_or_a_deal(open_page):
    page, be = open_page(viewport=(1440, 900), setup=spike_everything)
    open_company(page, "DEMOFORGE")
    got = page.eval_on_selector_all("#work .fc", "els => els.map(e => [getComputedStyle(e).borderLeftColor, getComputedStyle(e).borderLeftWidth])")
    want = {"up": "rgb(6, 54, 49)", "down": "rgb(164, 84, 63)", "flat": "rgb(226, 218, 205)"}
    tones = [f["tone"] for f in facts(page)]
    assert len(got) == len(tones) == 3 and all(tone in want for tone in tones), tones
    assert [g[0] for g in got] == [want[tone] for tone in tones] and all(g[1] == "4px" for g in got), (got, tones)
    assert {"up", "flat"} <= set(tones) or {"down", "flat"} <= set(tones) or len(set(tones)) >= 2, "the demo data shows more than one direction"
    for f in facts(page):
        assert f["hero"] and f["herok"], "every card names its figure in words as well as the sign and the edge"


def test_at_390_the_cards_stack_in_one_full_width_column_with_nothing_sideways(open_page):
    page, be = open_page(viewport=(390, 844), setup=spike_everything)
    open_company(page, "DEMOFORGE")
    cards = card_boxes(page)
    assert len(cards) == 3 and len({c[0] for c in cards}) == 1 and len({c[2] for c in cards}) == 1, "one column, one width"
    assert [c[1] for c in cards] == sorted(c[1] for c in cards) and all(cards[i][1] + cards[i][3] <= cards[i + 1][1] for i in range(2)), "stacked in the fixed order, none overlapping"
    assert cards[0][2] >= 300 and cards[0][0] + cards[0][2] <= 390
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []
    shot(page, "changed_390")


def test_on_a_laptop_the_panel_is_inside_the_work_area_and_does_not_overflow(open_page):
    page, be = open_page(viewport=(1280, 800), setup=spike_everything)
    open_company(page, "DEMOFORGE")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    pb = page.locator("#work .panel:has(h2:text-is('What changed'))").bounding_box()
    wk = page.locator("#work").bounding_box()
    assert pb["x"] >= wk["x"] and pb["x"] + pb["width"] <= wk["x"] + wk["width"] + 1
    assert page.locator("#work .fc").evaluate_all("els => els.every(e => e.scrollWidth <= e.clientWidth + 1)")


def test_on_a_phone_the_panel_and_the_card_lines_fit_the_screen(open_page):
    page, be = open_page(viewport=(390, 844), setup=lambda b: (spike_everything(b), results_filing(b, "DEMOBANK", 60 * 3, title="Demo: " + "very long results filing title " * 12, i=902)))
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .card .c-fact")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []
    for c in page.locator("#work .c-facts").all():
        b = c.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 390
        assert c.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    for line in page.locator("#work .c-fact").all():
        assert line.evaluate("e => e.getBoundingClientRect().height <= 2 * parseFloat(getComputedStyle(e).lineHeight) + 1"), "a card line is held to two lines"
    page.locator("#work .card", has_text="DEMOFORGE").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    panel = page.locator("#work .panel:has(h2:text-is('What changed'))")
    panel.scroll_into_view_if_needed()
    pb = panel.bounding_box()
    assert pb["x"] >= 0 and pb["x"] + pb["width"] <= 390 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for f in page.locator("#work .fc").all():
        b = f.bounding_box()
        assert b["x"] >= pb["x"] and b["x"] + b["width"] <= pb["x"] + pb["width"] + 1
        assert f.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "no card spills out sideways"
    assert page.problems == []


def test_a_long_label_and_a_long_filing_title_wrap_inside_the_panel_on_a_phone(open_page):
    def setup(be):
        results_filing(be, "DEMOFORGE", 60 * 5, title="Demo: " + "x" * 400)
        be.financials["DEMOFORGE"]["quarterly"] = block(Q[:-1] + ["z" * 200], {"Sales": [1] * 8, "Net Profit": [1] * 8})
    page, be = open_page(viewport=(390, 844), setup=setup)
    page.click('#msw button[data-m="digest"]')
    page.locator("#work .card", has_text="DEMOFORGE").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for f in page.locator("#work .fc").all():
        assert f.evaluate("e => e.scrollWidth <= e.clientWidth + 1")


# ===================================================================================================== the built page ===

def test_the_engine_ships_inside_the_one_hashed_script_ahead_of_the_page_script(tmp_path):
    html = built(tmp_path)
    raw = script_of(html)
    code = raw.strip("\n")
    assert len(re.findall(r"<script\b", html)) == 2, "one executable script and the JSON configuration"
    assert code.startswith(FACTS_JS.read_text(encoding="utf-8").rstrip("\n")) and "const WLFacts = (() => {" in code
    assert code.index("const WLFacts") < code.index("const FX = WLFacts")
    assert code.endswith(TEMPLATE_JS.read_text(encoding="utf-8").strip("\n"))
    import base64, hashlib
    digest = "sha256-" + base64.b64encode(hashlib.sha256(raw.encode("utf-8")).digest()).decode()
    assert csp_of(html)["script-src"] == "'" + digest + "'"
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setTimeout(\"", "importScripts"):
        assert bad not in code, bad
    assert "lakh" not in code.lower() and "thousand" not in code.lower()


def test_the_build_fails_loudly_if_the_engine_ever_contained_markup_that_ends_a_script(tmp_path, monkeypatch):
    bad = tmp_path / "facts.js"
    bad.write_text('const WLFacts = { x: "</script><script>alert(1)</script>" };\n', encoding="utf-8")
    monkeypatch.setattr(ws, "FACTS", bad)
    with pytest.raises(ws.WatchlistSiteError):
        ws.render(wb.URL, wb.PUBLISHABLE)
