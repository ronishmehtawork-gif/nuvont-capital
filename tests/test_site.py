"""The dashboard is a static page, so its safety rests on the CSP hash and on how links and names are written."""
import base64
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime

from radar import directories, site
from radar.run import IST
from radar.site import build_companies, build_site


def entry(company, event, **kw):
    base = {"company": company, "event": event, "segment": "mainboard", "exchange": "NSE", "filed_on": "2026-11-20",
            "first_seen": "2026-11-20T10:00:00+05:30", "sources": {}, "official_url": "", "documents": [], "info": {},
            "alerted": False, "baseline": False}
    base.update(kw)
    return base


def test_one_row_per_company_with_merged_status_and_documents():
    state = {"seen": {
        "acme limited|drhp_filed": entry("ACME LIMITED", "drhp_filed", documents=[{"label": "DRHP", "url": "https://x.test/a.zip"}],
                                         info={"sector": "Textiles", "city": "Surat", "bankers": "Axis Capital, ICICI Securities +3 more"}),
        "acme limited|approval": entry("Acme Limited", "approval"),
        "acme limited|addendum": entry("Acme Limited", "addendum", exchange="SEBI",
                                       documents=[{"label": "Addendum", "url": "https://x.test/add.pdf"}]),
    }}
    rows = build_companies(state)
    assert len(rows) == 1
    row = rows[0]
    assert row["n"] == "Acme Limited" and row["st"] == ["filed", "approved", "addendum"]
    assert row["x"] == "NSE" and row["b"] == ["Axis Capital", "ICICI Securities"]
    assert [d[0] for d in row["docs"]] == ["DRHP (ZIP)", "Addendum (PDF)"]


def test_only_web_links_reach_the_page_and_sebi_is_not_an_exchange():
    state = {"seen": {"x ltd|drhp_filed": entry("X Ltd", "drhp_filed", exchange="SEBI", official_url="javascript:alert(1)",
                                                 documents=[{"label": "DRHP", "url": "javascript:alert(2)"}],
                                                 sources={"sebi": "data:text/html,boom"})}}
    row = build_companies(state)[0]
    assert row["docs"] == [] and row["p"] == [] and row["x"] == ""


def test_csp_hash_matches_the_only_executable_script(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 2, 12, 0, tzinfo=IST))
    html = out.read_text()
    code = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
    assert f"script-src '{digest}'" in html
    assert "connect-src 'self'" in html and "default-src 'none'" in html  # the page may only ask its own site about new data
    assert "__DATA__" not in html and "__SCRIPT_HASH__" not in html
    assert len(re.findall(r"<script>", html)) == 1  # the data block is type=application/json, not executable


def test_market_and_ipo_data_travel_inside_the_page_without_breaking_it(tmp_path):
    market = {"asof": "2026-11-25", "universe": 1, "priced": 1, "horizons": ["1D"], "industries": ["Power"],
              "clusters": [{"n": "Power", "k": 1, "med": {"1D": 1.0}, "adv": 1.0}],
              "stocks": [["EVIL", "Evil </script><img src=x onerror=alert(1)> Ltd", 0, [1.0]]], "flow": None}
    ipos = {"items": [{"n": "Bad </script> IPO", "u": "https://ipowatch.in/x/", "sg": "M", "st": "open"}]}
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST), market=market, ipos=ipos)
    html = out.read_text()
    assert html.count("</script>") == 2 and "Evil <\\/script>" in html and "Bad <\\/script> IPO" in html
    assert "__DATA__" not in html and "onerror" in html  # present only as inert JSON text inside the data block
    code = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    assert "innerHTML" not in code and "document.write" not in code and "eval(" not in code and "outerHTML" not in code


def test_ipos_get_sector_and_lead_managers_from_the_same_companys_filings_when_the_table_has_none():
    companies = [{"n": "Foodlink F&B Holdings Limited", "sec": "Food and beverages", "b": ["Beeline Capital"],
                  "docs": [["DRHP (PDF)", "https://sebi.gov.in/x.pdf"]]}]
    items = [{"n": "Foodlink F&B Holdings Ltd", "u": "https://ipowatch.in/a/", "st": "open"},
             {"n": "Foodlink F&B Holdings Ltd", "sc": "Packaged food", "bk": ["Own Banker"], "st": "open"},
             {"n": "Somebody Else", "st": "open"}]
    got = site.enrich_ipos(items, companies)
    assert got[0]["sc"] == "Food and beverages" and got[0]["bk"] == ["Beeline Capital"] and got[0]["dl"][1].endswith("x.pdf")
    assert got[1]["sc"] == "Packaged food" and got[1]["bk"] == ["Own Banker"]  # what the issue page said wins
    assert "sc" not in got[2] and "dl" not in got[2]
    assert "sc" not in items[0]  # the input is not changed


def test_three_sections_and_a_landing_gate_with_no_commodities_or_breadth_page(tmp_path):
    out = tmp_path / "index.html"
    flows = {"asof": "2026-11-25", "updated": "x", "days": [{"d": "2026-11-25", "fb": 1.0, "fs": 1.0, "fn": 0.0, "db": 1.0, "ds": 1.0, "dn": 0.0}]}
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST), flows=flows)
    html = out.read_text()
    tabs = re.findall(r'<button type="button" role="tab" id="tab-(\w+)"', html)
    assert tabs == ["filings", "desk", "sectors"]
    assert re.findall(r'<a class="portal" href="#v=(\w+)"', html) == ["filings", "desk", "sectors"]
    for pid in ("v-desk", "v-filings", "v-sectors", "gate", "logo3d"):
        assert f'id="{pid}"' in html
    for gone in ("v-flow", "v-commodities", "v-ipos"):
        assert f'id="{gone}"' not in html
    assert 'id="v-breadth"' not in html and 'id="tab-breadth"' not in html  # sector breadth is a line on the tiles, not a page
    # Old bookmarks to the removed pages still land on a real page; nothing else mentions commodities.
    # (the Watchlist Desk card on the gate describes that team page, which does cover commodities; it is the only other mention)
    rest = re.sub(r'<a class="portal wl".*?</a>', "", re.sub(r"const LEGACY = [^\n]*", "", html), flags=re.S)
    assert "commodities" not in rest
    assert '"flows":{"asof":"2026-11-25"' in html
    assert '"commodities"' not in html


def test_the_gate_gets_a_fourth_watchlist_card_only_when_the_watchlist_page_exists(tmp_path, monkeypatch):
    from radar import watchlist_site as ws
    off, on = tmp_path / "off.html", tmp_path / "on.html"
    for var in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    build_site({"seen": {}}, str(off), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    monkeypatch.setenv("SUPABASE_URL", "https://abcdefghijkl.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_" + "A" * 24)
    assert ws.configured()
    build_site({"seen": {}}, str(on), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    off_html, on_html = off.read_text(), on.read_text()
    assert '"watchlist":false' in off_html and '"watchlist":true' in on_html
    for html in (off_html, on_html):  # the card is always inert markup, hidden until the payload says the page exists
        card = re.search(r'<a class="portal wl"[^>]*id="portal-wl"[^>]*>', html).group(0)
        assert "hidden" in card and 'href="watchlist.html"' in card
        assert "Team login" in html and "NSE and BSE equities, indices and commodities" in html
        assert re.findall(r'<a class="portal" href="#v=(\w+)"', html) == ["filings", "desk", "sectors"]
    assert 'if (wp && DATA.watchlist === true) { wp.hidden = false;' in on_html
    for html in (off_html, on_html):  # the public page never learns the private project
        assert "abcdefghijkl" not in html and "sb_publishable_" not in html and "supabase" not in html.lower()


def test_the_page_builds_without_any_fii_dii_history(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    assert '"flows":null' in out.read_text()


def test_page_script_has_no_inline_handlers_or_network_calls(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    html = out.read_text()
    head, _, _ = html.partition('<script type="application/json"')
    assert not re.search(r"\son[a-z]+\s*=", head)  # no inline event attributes
    assert re.findall(r"<link[^>]*>", head) == ['<link rel="icon" type="image/png" href="assets/favicon.png">']  # only the local icon
    assert not re.search(r"<(img|script|iframe)[^>]*(src)=\"https?:", html, re.I)
    code = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    for banned in ("XMLHttpRequest", "WebSocket", "import(", "localStorage", "sendBeacon"):
        assert banned not in code, banned
    # The page talks only to its own site, and only twice: a headers-only check whether newer data has been published, and the
    # banker track record file, fetched by a relative name when a banker's tear-sheet opens. Never an absolute address.
    calls = re.findall(r"fetch\(([^,)]*)", code)
    assert sorted(c.strip() for c in calls) == ['"bankers_history.json"', "location.pathname"]
    assert 'fetch(location.pathname, { method: "HEAD"' in code
    assert 'fetch("bankers_history.json", { cache: "no-cache" })' in code
    assert not re.search(r"fetch\(\s*[\"']https?:", code) and not re.search(r"fetch\(\s*[\"']//", code)
    assert "connect-src 'self'" in html


def test_site_address_follows_the_repository_name_unless_one_is_set():
    from radar.run import site_address
    assert site_address({"GITHUB_REPOSITORY": "Owner-X/nuvont-capital"}) == "https://owner-x.github.io/nuvont-capital/"
    assert site_address({"GITHUB_REPOSITORY": "o/r", "RADAR_SITE_URL": "https://example.com/x/"}) == "https://example.com/x/"
    assert site_address({}) == ""


def test_the_tab_is_named_nuvont_capital(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    assert "<title>Nuvont Capital</title>" in out.read_text()
    assert "Click the mark to enter" not in out.read_text()


def test_brand_is_nuvont_capital_only_and_the_landing_has_no_radar_label(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    html = out.read_text()
    low = html.lower()
    assert "ashmavir" not in low and "afc |" not in low and "afc-ashmavir" not in low
    assert "IPO Filing Radar" not in html and "gate-name" not in html
    assert 'id="gate-skip">Skip to Filings' in html


def test_filings_page_has_a_filter_on_every_column_and_a_lead_managers_directory(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    html = out.read_text()
    for fid in ("c-q", "c-s", "c-k", "c-l", "c-r", "c-b", "c-d", "f-mode", "b-split", "b-main", "b-kpis", "d-cal", "d-kpis"):
        assert f'id="{fid}"' in html, fid
    # the summary rail comes before the table in the Filings page, and the calendar sits after the issues on the Desk
    assert html.index('aria-label="Filings summary"') < html.index('id="tbl"')
    assert html.index('id="d-body"') < html.index('id="d-cal"')


def test_site_uses_the_brand_book_palette_with_instrument_serif_and_plex(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    html = out.read_text()
    for hexcode in ("#063631", "#044f48", "#427872", "#64908b", "#f4eee6"):
        assert hexcode in html.lower()
    assert '"Instrument Serif"' in html and '"IBM Plex Sans"' in html
    for old in ("Jost", "#203058", "#b8a880", "#3a64b5"):
        assert old not in html
    fonts = {m for m in re.findall(r"assets/fonts/([\w.-]+\.woff2)", html)}
    assert fonts and all((Path(__file__).resolve().parents[1] / "docs" / "assets" / "fonts" / f).exists() for f in fonts)


def _page_code(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST))
    html = out.read_text()
    return html, re.search(r"<script>(.*?)</script>", html, re.S).group(1)


def test_every_verdict_the_tracker_can_write_has_a_label_colour_and_explanation_on_the_page(tmp_path):
    html, code = _page_code(tmp_path)
    written = set(re.findall(r'verdict = "([^"]+)"', Path("radar/listings.py").read_text()))
    assert written == {"Holding above open", "Fading from pop", "Recovering below issue", "Broken issue price"}
    block = re.search(r"const VERDICT = \{(.*?)\n\};", code, re.S).group(1)
    for verdict in written:
        assert f'"{verdict}": ["' in block, verdict


def test_listing_cards_say_when_day_one_is_missing_and_whether_figures_are_official_or_estimated(tmp_path):
    _, code = _page_code(tmp_path)
    tracker = Path("radar/listings.py").read_text()
    for field in ("d1", "off", "turn_off"):  # the tracker writes them and the cards read them
        assert f'"{field}"' in tracker and f"i.{field}" in code, field
    assert "Day 1 not captured" in code and "rather than worked out from a later open" in code
    assert '"Official close "' in code and '"LTP "' in code          # official close once NSE has published it, LTP before
    assert '(i.turn_off ? "" : "~")' in code                          # estimated turnover is marked with ~
    assert "Est. 5D turnover" not in code and "5D low" not in code    # the old wording that hid the estimate and the day span


def test_price_chart_has_one_hover_zone_per_bar_one_scale_and_clear_axis_labels(tmp_path):
    _, code = _page_code(tmp_path)
    chart = code[code.index("function debutTrajectory(i)"):code.index("function listingCard(i)")]
    assert "const step" not in chart and "idx += step" not in chart  # no bars skipped under a hover zone
    assert "i.hi5" in chart and "i.lo5" in chart                     # the chart spans the same 5-day low and high shown above it
    assert '"Day " + n' in chart and "dayNo[" in chart               # each day is labelled with its trading-day number
    assert "tickY" in chart                                          # the issue-price label steps clear of the high/low labels
    assert "innerHTML" not in chart


def test_merchant_bankers_replace_lead_managers_and_join_ipo_platform_to_the_filings(tmp_path):
    html, code = _page_code(tmp_path)
    assert re.search(r"const DEF = \{[^}]*\bbw: \"all\"", code) and re.search(r"const DEF = \{[^}]*\bbz: \"i\"", code)
    assert 'data-v="bankers">Merchant bankers</button>' in html and ">Lead managers</button>" not in html
    assert 'data-v="anchors">Anchor investors</button>' in html
    assert 'id="b-wall"' not in html and 'id="b-w"' in html          # one "Filed in" control; its list already ends with All time
    assert '["365", "Last year"], ["all", "All time"]]' in code      # one name for the open window in Filings and the directories
    assert "for (const e of DMB) { const r = BKEY.get(e.k) || bankEntry(e.n); r.ipr = e; }" in code   # joined on the cleaned firm name
    assert "Match Filings" in code and "Desk-only" not in code
    for col in ("IPOs managed", "Funds raised (₹ Cr)", "Avg listing gain", "Avg subscription"):
        assert f'"{col}"' in code
    assert "withFilings = rows.filter(r => r.t > 0).length" in code   # firms with no filings are not counted as active filers


def test_the_page_never_speaks_in_lakhs_and_shows_the_two_crore_figures_for_anchor_investors(tmp_path):
    html, code = _page_code(tmp_path)
    assert "lakh" not in html.lower()
    assert '"Invested (₹ Cr)"' in code and '"Current value (₹ Cr)"' in code and '"Gain (₹ Cr)"' in code
    assert "a.v > 0 ? (a.cv / a.v - 1) * 100 : null" in code          # nothing invested: no return is shown, never a division by zero
    assert "safeUrl(r.u)" in code and "safeUrl(r.ipr.u)" in code        # IPO Platform links are only followed when they are web links
    assert 'id="a-split"' in html and 'id="a-main"' in html


def test_ipo_platform_tables_travel_inside_the_page_and_stay_under_the_csp_hash(tmp_path):
    saved = {"updated": "2026-11-30T12:00:00+05:30", "mb": {"S": {"asof": "2026-11-30", "rows": [
                 {"n": "Evil </script><img src=x> Advisors Private Limited", "u": "", "i": 3, "r": 30.0, "a": 10.0, "g": 5.0, "x": 2.0, "c": "Pune"}]},
             "M": {"asof": "2026-11-30", "rows": []}},
             "ai": {"asof": "2026-11-30", "rows": [{"n": "Fund </script> One", "u": "", "t": 1, "s": 0, "m": 1, "v": 10.0, "cv": 12.0}]}}
    path = tmp_path / "d.json"
    path.write_text(json.dumps(saved))
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), directories=directories.load(str(path)))
    html = out.read_text()
    assert html.count("</script>") == 2 and "Evil <\\/script>" in html and "Fund <\\/script> One" in html
    assert '"directories":{"updated"' in html or '"directories": {"updated"' in html
    code = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    assert "innerHTML" not in code and "outerHTML" not in code and "eval(" not in code
    digest = base64.b64encode(hashlib.sha256(code.encode("utf-8")).digest()).decode()
    assert f"'sha256-{digest}'" in html
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST))
    assert '"directories":null' in out.read_text().replace('"directories": null', '"directories":null')


def test_the_fii_dii_panel_has_an_all_time_view_built_from_the_saved_months_and_says_where_it_starts(tmp_path):
    days = [{"d": d, "fb": 10.0, "fs": 9.0, "fn": 1.0, "db": 12.0, "ds": 10.0, "dn": 2.0} for d in ("2026-10-30", "2026-11-02")]
    flows = {"asof": "2026-11-02", "updated": "x", "days": days,
             "all": {"since": "2026-10-30", "sessions": 2, "months": [
                 {"m": "2026-10", "n": 1, "fb": 10.0, "fs": 9.0, "fn": 1.0, "db": 12.0, "ds": 10.0, "dn": 2.0},
                 {"m": "2026-11", "n": 1, "fb": 10.0, "fs": 9.0, "fn": 1.0, "db": 12.0, "ds": 10.0, "dn": 2.0}]}}
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), flows=flows)
    html = out.read_text()
    assert '"all":{"since":"2026-10-30","sessions":2' in html
    assert 'data-v="20">Last 20 sessions</button><button type="button" data-v="all">All time</button>' in html
    code = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    assert "nothing earlier is included or estimated" in code            # the start date is stated, never implied away
    assert '"Sessions"' in code and "plural(d.n, \"session\")" in code    # a part-covered month shows how many sessions it holds
    assert "lakh" not in html.lower()
    digest = base64.b64encode(hashlib.sha256(code.encode("utf-8")).digest()).decode()
    assert f"'sha256-{digest}'" in html
    flows.pop("all")                                                      # an older saved file without the roll-up still renders
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), flows=flows)
    assert "FLX.all && FLX.all.months.length" in out.read_text()


# ---- the merchant banker track record ---------------------------------------------------------------------------


def _history_store():
    from radar import bankers_history as bh
    st = bh.empty()
    st["banks"]["7"] = {"n": "Alpha Advisors Limited", "u": "https://www.ipoplatform.com/merchant-banker/alpha/7", "k": "alphaadvisors", "cn": "Alpha Advisors",
                        "exp": 1, "expr": 10.0, "fetched": "2026-11-29", "fexp": 1}
    st["deals"]["50"] = {"n": "Beta </script><b>x</b> Limited", "sg": "M", "y": "2026-05-02", "sz": 10.0, "op": 100.0, "lp": 120.0, "cmp": 130.0,
                         "cd": "2026-11-29", "sub": 5.5, "sec": "Engineering", "fc": 1, "bk": ["7"]}
    return st


def _directory():
    row = {"n": "Alpha Advisors", "k": "alphaadvisors", "u": "", "c": "", "S": None, "M": {"i": 9, "r": 900.0, "a": 100.0, "g": 250.4, "x": 12.0}}
    other = {"n": "Gamma Capital", "k": "gammacapital", "u": "", "c": "", "S": None, "M": {"i": 4, "r": 400.0, "a": 100.0, "g": 99.0, "x": 3.0}}
    return {"updated": "x", "asof": "2026-11-29", "mb": [row, other], "ai": []}


def test_the_page_carries_the_league_table_summary_and_publishes_the_deal_file_beside_it(tmp_path):
    out = tmp_path / "docs" / "index.html"
    lazy = tmp_path / "docs" / "bankers_history.json"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 21, 7, tzinfo=IST), directories=_directory(), history=_history_store(), history_out=str(lazy))
    html = out.read_text()
    payload = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
    assert payload["history"] == {"asof": "2026-11-29", "banks": 1, "of": 1, "deals": 1, "file": "bankers_history.json"}
    alpha, gamma = payload["directories"]["mb"]
    assert alpha["M"]["i"] == 1 and alpha["M"]["g"] == 20.0 and alpha["M"]["v"] == 1       # worked out from the deal: 120 against 100
    assert gamma["M"]["i"] == 4 and gamma["M"]["g"] is None                                  # not read yet: counts kept, the wrong gain dropped
    assert "Beta" not in html                                                                # the deals travel in the lazy file, never inside the page
    blob = json.loads(lazy.read_text())
    assert blob["v"] == 1 and len(blob["d"]) == 1 and blob["d"][0][1].startswith("Beta ")


def test_deal_names_cannot_break_out_of_the_page_data(tmp_path):
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), directories=_directory(), history=_history_store(), history_out=str(tmp_path / "h.json"))
    html = out.read_text()
    assert html.count("</script>") == 2 and "<b>x</b>" not in html                           # the page script and the data block, nothing from a name


def test_a_page_without_a_track_record_builds_as_before(tmp_path):
    out = tmp_path / "docs" / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), directories=_directory())
    html = out.read_text()
    assert '"history":null' in html and not (tmp_path / "docs" / "bankers_history.json").exists()
    assert '"g":250.4' not in html                                                           # IPO Platform's listing-gain column is never shown


def test_a_failing_track_record_file_does_not_stop_the_page(tmp_path):
    out = tmp_path / "index.html"
    blocker = tmp_path / "blocked"
    blocker.write_text("a file, not a folder")
    build_site({"seen": {}}, str(out), datetime(2026, 11, 30, 12, 0, tzinfo=IST), history=_history_store(), history_out=str(blocker / "x" / "h.json"))
    assert out.exists()
