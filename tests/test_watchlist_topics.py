"""The relevance rules: which filings, headlines and block deals the desk calls Important, and which are routine.

Every title, label and company name below is invented ("Demo ..."); nothing here comes from the live database.
The same cases are run through the page in tests/test_watchlist_site.py, so the Python and browser engines cannot drift apart.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from radar import watchlist_topics as wt

# (NSE category label, title, detail, expected topic)
ANNOUNCEMENTS = [
    # Results
    ("Integrated Filing- Financial", "Demo Forge: integrated filing for the quarter", "", "results"),
    ("Clarification - Financial Results", "Demo Forge: clarification", "", "results"),
    ("Reply to Clarification- Financial results", "Demo Forge: reply", "", "results"),
    ("Reasons for Delayed/Non-submission of Financial Results", "Demo Forge: reasons", "", "results"),
    ("Voluntary Revision of Financial statements or Report", "Demo Forge: revised statements", "", "results"),
    ("Outcome of Board Meeting", "Demo Forge: outcome, unaudited financial results for the quarter ended 30 Sep", "", "results"),
    ("Press Release", "Demo Forge: results for the half year ended 30 Sep", "", "results"),
    ("", "Demo Forge: audited financial results for the year ended 31 Mar", "", "results"),
    # Orders and capex
    ("Bagging/Receiving of orders/contracts", "Demo Forge: receipt of an order", "", "orders"),
    ("Awarding of order(s)/contract(s)", "Demo Forge: awarded a contract", "", "orders"),
    ("Capacity Addition", "Demo Forge: capacity addition", "", "orders"),
    ("Commencement of Commercial Production", "Demo Forge: commercial production begins", "", "orders"),
    ("Agreements", "Demo Forge: supply agreement", "", "orders"),
    ("Press Release", "Demo Forge: wins order from Demo Rail", "", "orders"),
    ("General Updates", "Demo Forge: letter of award received", "", "orders"),
    # Concall and presentation
    ("Investor Presentation", "Demo Forge: investor presentation", "", "concall"),
    ("Analysts/Institutional Investor Meet/Con. Call Updates", "Demo Forge: transcript of the earnings call", "", "concall"),
    ("Analysts/Institutional Investor Meet/Con. Call Updates", "Demo Forge: audio recording of the call", "", "concall"),
    ("Analysts/Institutional Investor Meet/Con. Call Updates", "Demo Forge: presentation for the analyst meet", "", "concall"),
    ("Analysts/Institutional Investor Meet/Con. Call Updates", "Demo Forge: schedule of analyst meet", "", "routine"),
    ("Analysts/Institutional Investor Meet/Con. Call Updates", "Demo Forge: intimation of earnings call on 12 Nov", "", "routine"),
    # Governance and legal
    ("Resignation of Director", "Demo Forge: resignation of an independent director", "", "governance"),
    ("Change in Auditors", "Demo Forge: change in statutory auditor", "", "governance"),
    ("Action(s) initiated or orders passed", "Demo Forge: order passed by an authority", "", "governance"),
    ("Fraud/Default by Promoter or KMP or Director or Subsidiary", "Demo Forge: default notice", "", "governance"),
    ("Appointment", "Demo Forge: appointment of Chief Financial Officer", "", "governance"),
    ("Resignation", "Demo Forge: resignation of Managing Director", "", "governance"),
    ("Change in Management", "Demo Forge: change of CEO", "", "governance"),
    ("General Updates", "Demo Forge: penalty imposed by the GST authority", "", "governance"),
    ("Press Release", "Demo Forge: show cause notice received", "", "governance"),
    # Corporate action
    ("Dividend", "Demo Forge: interim dividend", "", "action"),
    ("Buy Back", "Demo Forge: buy-back of shares", "", "action"),
    ("Acquisition", "Demo Forge: acquires a stake in Demo Rail", "", "action"),
    ("Scheme of Arrangement", "Demo Forge: scheme filed", "", "action"),
    ("Record Date", "Demo Forge: record date for dividend", "", "action"),
    ("Allotment of Securities", "Demo Forge: allotment on preferential basis", "", "action"),
    ("Outcome of Board Meeting", "Demo Forge: board approves a rights issue", "", "action"),
    # Adjustment A
    ("Credit Rating", "Demo Forge: credit rating update", "", "rating"),
    ("Price Movement", "Demo Forge: clarification sought by the exchange", "", "clarify"),
    ("Clarification sought from Demo Forge - Spurt in Volume", "Demo Forge: reply", "", "clarify"),
    ("News Verification", "Demo Forge: reply on a news item", "", "clarify"),
    # the exchange's own catch-all labels: the words decide
    ("Result", "Demo Forge: financial results for the quarter", "", "results"),
    ("Corporate Action", "Demo Forge: intimation of dividend record date", "", "action"),
    ("Board Meeting", "Demo Forge: outcome, order inflow update", "", "orders"),
    ("Company Update", "Demo Forge: opens a new office", "", "routine"),
    ("Company Update", "Demo Forge: disclosure of order received", "", "orders"),
    # Routine
    ("Loss of Share Certificates", "Demo Forge: duplicate certificates", "", "routine"),
    ("Trading Window", "Demo Forge: closure of trading window", "", "routine"),
    ("Shareholders meeting", "Demo Forge: notice of the annual general meeting", "", "routine"),
    ("Newspaper Publication", "Demo Forge: newspaper advertisement", "", "routine"),
    ("Updates", "Demo Forge: certificate under SEBI regulations", "", "routine"),
    ("", "Demo Forge: general notice", "", "routine"),
    ("Press Release", "Demo Forge: opens a new office", "", "routine"),
]

# (headline, snippet, expected topic)
HEADLINES = [
    ("Demo Forge Q2 net profit rises on higher volumes", "", "results"),
    ("Demo Forge bags Rs 120 crore order from Demo Rail", "", "orders"),
    ("Demo Forge board approves buyback", "", "action"),
    ("Demo Forge CFO resigns", "", "governance"),
    ("CRISIL upgrades Demo Forge rating", "", "rating"),
    ("Demo Forge earnings call: management outlines plans", "", "concall"),
    ("Demo Forge shares trade higher in a firm market", "", "news"),
    ("Sector watch: forging companies in focus", "", "news"),
    # Derivatives chatter uses the word "contract" for a traded instrument: never Orders and capex (it stays an ordinary headline)
    ("Demo Forge call contracts see heavy open interest at the 500 strike", "", "news"),
    ("Demo Forge put contracts added as the stock slips", "", "news"),
    ("Demo Forge futures contracts: long build-up seen in the near month", "", "news"),
    ("Demo Forge option chain shows highest open interest at 480 strike price", "", "news"),
    ("F&O watch: Demo Forge sees fresh additions", "", "news"),
    ("Demo Forge: futures and options expiry today", "", "news"),
    ("Demo Forge index contracts rolled over ahead of expiry", "", "news"),
    # Genuine work stays Important, even when the same headline mentions the market
    ("Demo Forge wins EPC contract worth Rs 300 crore", "", "orders"),
    ("Demo Forge receives work order from Demo Rail; shares in F&O ban list", "", "orders"),
    ("Demo Forge bags order worth Rs 75 crore, futures contracts see build-up", "", "orders"),
    ("Demo Forge secures road construction contract from Demo Highways", "", "orders"),
    ("Demo Forge gets a defence supply contract", "", "orders"),
    ("Demo Forge signs a contract with Demo Rail", "", "orders"),
    ("Demo Forge letter of award received", "", "orders"),
]


@pytest.mark.parametrize("category,title,detail,expected", ANNOUNCEMENTS)
def test_every_kind_of_filing_gets_its_topic(category, title, detail, expected):
    assert wt.topic_for_announcement(category, title, detail) == expected


@pytest.mark.parametrize("title,snippet,expected", HEADLINES)
def test_headlines_are_important_only_when_their_own_words_say_so(title, snippet, expected):
    assert wt.topic_for_headline(title, snippet) == expected


def test_important_is_exactly_the_eight_topics_the_desk_asked_for():
    assert wt.IMPORTANT == {"results", "orders", "concall", "governance", "action", "rating", "clarify", "block"}
    assert not wt.is_important("routine") and not wt.is_important("news") and wt.is_important("block")
    assert wt.LABELS["rating"] == "Credit rating" and wt.LABELS["clarify"] == "Exchange clarification"
    assert wt.LABELS["concall"] == "Concall and presentation" and wt.LABELS["governance"] == "Governance and legal"


def test_a_schedule_notice_stays_routine_but_a_transcript_or_recording_is_important():
    label = "Analysts/Institutional Investor Meet/Con. Call Updates"
    for title in ("schedule of analyst meet", "intimation of concall", "meeting with institutional investors on 5 Dec", "invite to the call"):
        assert wt.topic_for_announcement(label, "Demo Forge: " + title) == "routine", title
    for title in ("transcript of the call", "audio recording", "video recording of the call", "presentation shared with analysts"):
        assert wt.topic_for_announcement(label, "Demo Forge: " + title) == "concall", title


def test_the_category_decides_first_and_wording_only_helps_a_generic_label():
    # a specific label is never overridden by words in the title
    assert wt.topic_for_announcement("Loss of Share Certificates", "Demo Forge: order for duplicate certificates") == "routine"
    assert wt.topic_for_announcement("Trading Window", "Demo Forge: results period trading window") == "routine"
    # a generic label (or none) lets the words decide
    for generic in ("Press Release", "General Updates", "Updates", "Others", "", None):
        assert wt.topic_for_announcement(generic, "Demo Forge: wins order from Demo Rail") == "orders", generic
        assert wt.topic_for_announcement(generic, "Demo Forge: opens a new canteen") == "routine", generic


def test_priority_is_results_then_concall_governance_action_orders_rating_clarify():
    order = [rule[0] for rule in wt.ANNOUNCEMENT_RULES]
    first = {t: order.index(t) for t in dict.fromkeys(order)}
    assert first["results"] < first["concall"] < first["governance"] < first["action"] < first["orders"] < first["rating"] < first["clarify"]
    # a results filing that also mentions an order is still a results filing
    assert wt.topic_for_announcement("Outcome of Board Meeting", "Demo Forge: unaudited financial results; order book noted") == "results"


def test_missing_and_odd_values_never_raise():
    for cat, title, detail in [(None, None, None), ("", "", ""), (5, 6, 7), ("x" * 5000, "y" * 5000, "z" * 5000), ("\n\t", "\u0000 ‮", "éü")]:
        assert wt.topic_for_announcement(cat, title, detail) in wt.LABELS
    for title, snippet in [(None, None), ("", ""), (5, 6), ("y" * 5000, "z" * 5000)]:
        assert wt.topic_for_headline(title, snippet) in wt.LABELS


def test_only_the_start_of_a_very_long_text_is_read():
    filler = "word " * (wt.MAX_TEXT // 5 + 20)
    assert wt.topic_for_announcement("Press Release", filler + "wins order") == "routine"
    assert wt.topic_for_announcement("Press Release", "wins order " + filler) == "orders"


def test_text_is_lower_cased_and_white_space_collapsed_before_matching():
    assert wt.norm("  Wins\n\tORDER  ") == "wins order"
    assert wt.topic_for_announcement("press   RELEASE", "DEMO FORGE:\n WINS ORDER") == "orders"


def test_a_rule_pattern_never_uses_anything_python_and_the_browser_do_not_share():
    for _, cat, txt in wt.ANNOUNCEMENT_RULES:
        for pattern in (cat, txt):
            assert "(?<" not in pattern and "(?P" not in pattern and "(?i" not in pattern and "\\A" not in pattern and "\\Z" not in pattern, pattern
            re.compile(pattern)
    for _, pattern in wt.HEADLINE_RULES:
        assert "(?<" not in pattern and "(?P" not in pattern and "(?i" not in pattern
        re.compile(pattern)


def test_the_page_configuration_is_plain_json_and_matches_the_rules():
    cfg = wt.page_config()
    assert json.loads(json.dumps(cfg)) == cfg
    assert [t[0] for t in cfg["topics"]] == [t for t, _, _ in wt.TOPICS]
    assert len(cfg["ann"]) == len(wt.ANNOUNCEMENT_RULES) and len(cfg["news"]) == len(wt.HEADLINE_RULES)
    assert cfg["blockDays"] == 7 and cfg["max"] == wt.MAX_TEXT
    text = json.dumps(cfg).lower()
    for word in ("lakh", "thousand", "recommend", "buy", "sell", "target", "strong", "weak", "beat", "miss", "record"):
        assert not re.search(r"\b" + word + r"\b", " ".join(label for _, label, _ in wt.TOPICS).lower()), word
    assert "</script" not in text


@pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")
def test_every_pattern_compiles_in_javascript_and_gives_the_same_answers():
    """The browser compiles each pattern with `new RegExp(p, "i")`: run the same cases through that and compare."""
    node = shutil.which("node") or "/opt/node22/bin/node"
    script = r"""
const cfg = JSON.parse(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const norm = v => String(v == null ? "" : v).toLowerCase().replace(/\s+/g, " ").trim();
const ann = cfg.ann.map(([t, c, x]) => [t, c ? new RegExp(c, "i") : null, x ? new RegExp(x, "i") : null]);
const news = cfg.news.map(([t, x]) => [t, new RegExp(x, "i")]);
const topicA = (cat, title, detail) => {
  const c = norm(cat), text = norm((String(title == null ? "" : title) + " " + String(detail == null ? "" : detail)).slice(0, cfg.max));
  for (const [t, cr, xr] of ann) { if (cr && !cr.test(c)) continue; if (xr && !xr.test(text)) continue; return t; }
  return "routine";
};
const topicN = (title, snip) => {
  const text = norm((String(title == null ? "" : title) + " " + String(snip == null ? "" : snip)).slice(0, cfg.max));
  for (const [t, xr] of news) if (xr.test(text)) return t;
  return "news";
};
console.log(JSON.stringify({ann: cases.ann.map(c => topicA(...c)), news: cases.news.map(c => topicN(...c))}));
"""
    cases = {"ann": [[c, t, d] for c, t, d, _ in ANNOUNCEMENTS], "news": [[t, s] for t, s, _ in HEADLINES]}
    out = subprocess.run([node, "-e", script, json.dumps(wt.page_config()), json.dumps(cases)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["ann"] == [e for *_, e in ANNOUNCEMENTS]
    assert got["news"] == [e for *_, e in HEADLINES]
