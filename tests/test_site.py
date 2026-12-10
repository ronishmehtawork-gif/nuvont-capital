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
    assert row["x"] == "NSE" and row["b"] == ["Axis Capital", "ICICI Securities"] and row["bm"] == 3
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
    assert html.count("</script>") == 3 and "Evil <\\/script>" in html and "Bad <\\/script> IPO" in html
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
    assert "bkm" not in got[0] and "bkm" not in got[1]   # nothing was hidden behind "+N more", so nothing is claimed
    hidden = site.enrich_ipos([{"n": "Foodlink F&B Holdings Ltd", "st": "open"}], [dict(companies[0], bm=3)])
    assert hidden[0]["bk"] == ["Beeline Capital"] and hidden[0]["bkm"] == 3   # but the count travels with the borrowed list
    assert got[1]["sc"] == "Packaged food" and got[1]["bk"] == ["Own Banker"]  # what the issue page said wins
    assert "sc" not in got[2] and "dl" not in got[2]
    assert "sc" not in items[0]  # the input is not changed


def test_four_sections_and_a_landing_gate_with_no_commodities_or_breadth_page(tmp_path):
    out = tmp_path / "index.html"
    flows = {"asof": "2026-11-25", "updated": "x", "days": [{"d": "2026-11-25", "fb": 1.0, "fs": 1.0, "fn": 0.0, "db": 1.0, "ds": 1.0, "dn": 0.0}]}
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST), flows=flows)
    html = out.read_text()
    tabs = re.findall(r'<button type="button" role="tab" id="tab-(\w+)"', html)
    assert tabs == ["filings", "desk", "research", "sectors"]
    assert re.findall(r'<a class="portal" href="#v=(\w+)"', html) == ["filings", "desk", "research", "sectors"]
    for pid in ("v-desk", "v-filings", "v-research", "v-sectors", "gate", "logo3d"):
        assert f'id="{pid}"' in html
    for gone in ("v-flow", "v-commodities", "v-ipos"):
        assert f'id="{gone}"' not in html
    assert 'id="v-breadth"' not in html and 'id="tab-breadth"' not in html  # sector breadth is a line on the tiles, not a page
    # Old bookmarks to the removed pages still land on a real page; nothing else mentions commodities.
    # (the Watchlist Desk card on the gate describes that team page, which does cover commodities; it is the only other mention)
    rest = re.sub(r'<a class="portal" id="portal-wl".*?</a>', "", re.sub(r"const LEGACY = [^\n]*", "", html), flags=re.S)
    assert "commodities" not in rest
    assert '"flows":{"asof":"2026-11-25"' in html
    assert '"commodities"' not in html


def test_the_gate_gets_a_fifth_watchlist_card_only_when_the_watchlist_page_exists(tmp_path, monkeypatch):
    from radar import watchlist_site as ws
    off, on = tmp_path / "off.html", tmp_path / "on.html"
    for var in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RADAR_REQUIRE_GATE"):
        monkeypatch.delenv(var, raising=False)
    build_site({"seen": {}}, str(off), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    monkeypatch.setenv("SUPABASE_URL", "https://abcdefghijkl.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_" + "A" * 24)
    assert ws.configured()
    built = build_site({"seen": {}}, str(on), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    off_html, on_html = off.read_text(), on.read_text()
    assert '"watchlist":false' in off_html, "an open page tells itself there is no Watchlist Desk"
    assert built.mode == "gated" and built.payload["watchlist"] is True, "the data the workers publish says the Desk exists"
    assert '"watchlist"' not in on_html, "a gated page carries no data, not even this flag"
    for html in (off_html, on_html):  # the card is always inert markup, hidden until the payload says the page exists
        card = re.search(r'<a class="portal" id="portal-wl"[^>]*>', html).group(0)
        assert "hidden" in card and 'href="watchlist.html"' in card
        assert "Team login" not in html and "NSE and BSE equities, indices and commodities" in html
        assert re.findall(r'<a class="portal" href="#v=(\w+)"', html) == ["filings", "desk", "research", "sectors"], "the Research Desk is the third card"
    assert 'if (wp && DATA.watchlist === true) { wp.hidden = false;' in on_html
    # the open page never learns the private project; the gated page knows two public values and nothing else of it
    assert "abcdefghijkl" not in off_html and "sb_publishable_" not in off_html and "supabase" not in off_html.lower()
    assert on_html.count("sb_publishable_") == 1 and on_html.count("abcdefghijkl") == 2   # the key once, the address in the CSP and the config
    assert not re.search(r"sb_secret_|eyJ[A-Za-z0-9_-]{10,}", on_html)


def test_the_watchlist_card_and_nav_link_look_like_the_other_sections_not_like_a_private_corner(tmp_path):
    """The whole site is behind the sign-in now, so nothing on the gate or in the bar needs to say 'private': no lock, no
    'Team login' badge, no dashed bar, no separate outlined button. The card is the last of five equal cards and the
    Watchlist link is the last item of the one navigation pill."""
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST), force_open=True)
    html = out.read_text(encoding="utf-8")
    css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)

    # --- the five portal cards: same parts in the same order, so the titles start on one line
    cards = re.findall(r'<a class="portal"[^>]*>.*?</a>', html, re.S)
    assert len(cards) == 5 and 'id="portal-wl"' in cards[4] and "Watchlist Desk" in cards[4] and "Research Desk" in cards[2]
    cards = [cards[0], cards[1], cards[2], cards[3], cards[4]]
    shapes = [re.findall(r'<span class="(pn|pd|ps|go)"', c) for c in cards]
    assert shapes[0] == ["pn", "pd", "ps", "go"] and all(sh == shapes[0] for sh in shapes), "no extra badge row above any title"
    for c in cards:
        assert "<svg" not in c.split('class="go"')[0], "no icon above or beside a title; the arrow after the link is the only one"
    wl = cards[4]
    assert "Team login" not in html and "Team login" not in wl and not re.search(r"\block\b", wl, re.I)
    assert 'class="portal wl"' not in html and "portal.wl" not in css and ".portal .tl" not in css, "no special-case rules for the fourth card"
    # one solid 3px bar for every card, coloured by the card's own --c, taken from the Nuvont accents; nothing dashed or dotted
    assert re.search(r"\.portal::before\{[^}]*height:3px;background:var\(--c\)", css)
    colours = [re.search(r'--c:(#[0-9a-f]{6})', c).group(1) for c in cards]
    assert set(colours) <= {"#f4eee6", "#64908b", "#427872", "#044f48"}, colours
    assert colours[4] in {"#64908b", "#427872"}, "the deeper #044f48 would vanish on the dark card: the last bar takes a muted tone that reads as a bar"
    portal_rules = " ".join(re.findall(r"\.portal[^{]*\{[^}]*\}", css))
    assert "repeating-linear-gradient" not in portal_rules and "dashed" not in portal_rules and "dotted" not in portal_rules

    # --- the bar: Filings, IPO Desk, Research Desk, Sector Outlook and Watchlist are five items of one pill; no padlock, no second outlined box
    pill = re.search(r'<nav class="seg-nav" aria-label="Sections">.*?</nav>', html, re.S).group(0)
    longform = re.sub(r'<span class="l-s">.*?</span>', "", pill)   # the short names are for narrow screens only
    assert [re.sub(r"<[^>]+>", "", m) for m in re.findall(r"<(?:button|a)\b[^>]*>(.*?)</(?:button|a)>", longform, re.S)] == ["Filings", "IPO Desk", "Research Desk", "Sector Outlook", "Watchlist"]
    link = re.search(r'<a id="wl-link"[^>]*>.*?</a>', pill, re.S).group(0)
    assert 'href="watchlist.html"' in link and " hidden" in link.split(">")[0], "still shown only when the Watchlist page exists"
    assert "<i></i>" in link and "--dot:" in link and "<svg" not in link
    tabs = re.search(r'<div class="seg-tabs" role="tablist">.*?</div>', pill, re.S).group(0)
    assert tabs.count('role="tab"') == 4 and "wl-link" not in tabs, "a link to another page is not one of the page's tabs"
    assert "wl-tab" not in html, "the separate bordered Watchlist button is gone"
    assert re.search(r"\.seg-nav button,\.seg-nav a\{", css), "the link takes the tabs' own rule: same dot, spacing, type"
    assert re.search(r"\.seg-nav button:hover,\.seg-nav a:hover\{", css), "and the same hover"
    assert re.search(r'<div class="bar-right">.*?id="signout"', html, re.S), "Sign out stays on the right of the bar"
    # the page keeps its security shape
    assert not re.search(r"\.innerHTML|\beval\(|new Function|document\.write", html)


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
    for banned in ("XMLHttpRequest", "WebSocket", "import(", "sendBeacon", "innerHTML", "outerHTML", "document.write", "eval(", "new Function", "insertAdjacentHTML"):
        assert banned not in code, banned
    # The page asks only three things, and never an absolute address written into the script: the project's own address from the
    # config block (the sign-in and the data, after a team member signs in), a headers-only check whether this site has a newer page
    # (open mode only), and the banker record by a relative name (open mode only).
    calls = re.findall(r"fetch\(([^,)]*)", code)
    assert sorted(c.strip() for c in calls) == ['"bankers_history.json"', "CFG.url + path", "location.pathname"], calls
    assert 'fetch(location.pathname, { method: "HEAD"' in code
    assert 'fetch("bankers_history.json", { cache: "no-cache" })' in code
    assert not re.search(r"fetch\(\s*[\"']https?:", code) and not re.search(r"fetch\(\s*[\"']//", code)
    assert "connect-src 'self'" in html and "supabase" not in html.lower()
    # the only thing the page keeps on the device is the shared sign-in key
    stored = set(re.findall(r"(?:localStorage|sessionStorage)\.(?:get|set|remove)Item\(([A-Za-z_\"]+)", code))
    assert stored == {"SESSION_KEY"}, stored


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


def test_the_page_speaks_in_crore_and_in_lakh_only_for_amounts_under_one_crore_and_shows_the_two_crore_figures_for_anchor_investors(tmp_path):
    html, code = _page_code(tmp_path)
    lakh_lines = [ln for ln in html.splitlines() if "lakh" in ln.lower()]
    assert all("under one crore" in ln or "too small to read in crore" in ln or "< 1" in ln or "small(" in ln for ln in lakh_lines), "lakh appears only where an amount under one crore is shown"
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
    assert html.count("</script>") == 3 and "Evil <\\/script>" in html and "Fund <\\/script> One" in html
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
    assert all("under one crore" in ln or "too small to read in crore" in ln or "< 1" in ln or "small(" in ln for ln in html.splitlines() if "lakh" in ln.lower()), "lakh appears only for an amount under one crore"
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
    assert html.count("</script>") == 3 and "<b>x</b>" not in html                           # the page script, its config and the data block, nothing from a name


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


# ======================================================================================================================
# The gate: the public page carries no data, and the sign-in on the opening screen is what lets it fetch any
# ======================================================================================================================
import os
import shutil
import time
from types import SimpleNamespace

import pytest

import wl_backend as wb

GATE_NOW = datetime(2026, 11, 26, 12, 0, tzinfo=IST)
GATE_ENV = {"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}
SESSION_KEY = "nuvont.wl.session"


def _fixture_kwargs():
    # the same invented companies, issues, listings and flows the page tests use (imported here, not at the top, so the two files stay independent)
    import test_dashboard_upgrades as up
    return up, dict(market=up.market_fixture(), ipos=up.ipos_fixture(), listings=up.listings_fixture(), symbols=up.SYMBOLS,
                    flows={"asof": "2026-11-25", "updated": "x", "days": up.flow_rows()})


def _gated(tmp_path, env=None, **over):
    up, kw = _fixture_kwargs()
    kw.update(over)
    out = tmp_path / "index.html"
    built = build_site(up.state_fixture(), str(out), up.NOW, env=GATE_ENV if env is None else env, **kw)
    return built, out.read_text(encoding="utf-8")


def _code(html):
    return re.search(r"<script>(.*?)</script>", html, re.S).group(1)


def test_a_gated_page_ships_with_zero_market_ipo_or_filings_data(tmp_path):
    built, html = _gated(tmp_path)
    up, _ = _fixture_kwargs()
    assert built.mode == "gated"
    # what the workers publish behind the sign-in is the whole dashboard ...
    published = json.dumps(built.payload)
    for name in ("Fresh Engineering Limited", "Alpha Open Ltd", "Echo Completed", "Capital Goods"):
        assert name in published, name
    assert set(built.payload) >= {"companies", "sectors", "market", "ipos", "listings", "flows", "bankers", "health"}
    # ... and none of it, nor any field name of it, is in the page
    for name in ("Fresh Engineering Limited", "Fresh Pharma SME Limited", "Old Steel Limited", "Foodlink F&B", "Alpha Open Ltd", "Bravo Hostile", "Echo Completed",
                 "Golf Bare", "FOODLINK", "ECHO.NS", "Stock 3 Ltd", "Axis Capital", "Bigshare Services", "https://ipowatch.in/x/"):
        assert name not in html, name
    for key in ('"companies":', '"ipos":', '"listings":', '"flows":', '"clusters":', '"stocks":', '"sectors":', '"directories":', '"bankers":', '"market":', '"generated":'):
        assert key not in html, key     # no JSON of the dashboard's shape, under any key
    assert 'id="data"' not in html and "__DATA" not in html and "__CONFIG__" not in html and "__CONNECT__" not in html
    blocks = re.findall(r'<script type="application/json" id="(\w+)">(.*?)</script>', html, re.S)
    assert [b[0] for b in blocks] == ["cfg"]
    assert json.loads(blocks[0][1]) == {"mode": "gated", "url": wb.URL, "key": wb.PUBLISHABLE}   # the project address and the publishable key, nothing else
    open_out = tmp_path / "o.html"
    build_site(up.state_fixture(), str(open_out), up.NOW, env={}, force_open=True, **_fixture_kwargs()[1])
    assert len(open_out.read_text(encoding="utf-8")) - len(html) > 0.9 * len(json.dumps(built.payload, separators=(",", ":"))), "the open build carries the data; the gated one does not"
    assert "sb_secret" not in html and not re.search(r"eyJ[A-Za-z0-9_-]{10,}", html)


def test_a_gated_page_keeps_the_strict_script_hash_and_has_no_way_to_write_markup_or_run_text(tmp_path):
    _, html = _gated(tmp_path)
    code = _code(html)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
    csp = dict(d.split(" ", 1) for d in re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1).split("; "))
    assert csp["script-src"] == f"'{digest}'" and "unsafe-inline" not in csp["script-src"] and "unsafe-eval" not in html
    assert csp["default-src"] == "'none'" and csp["form-action"] == "'none'" and csp["base-uri"] == "'none'"
    assert csp["connect-src"] == f"'self' {wb.URL}"
    assert len(re.findall(r"<script>", html)) == 1
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setTimeout(\"", "setInterval(\"", "XMLHttpRequest",
                   "WebSocket", "sendBeacon", "import(", "service_role", "sb_secret"):
        assert banned not in code, banned
    assert not re.search(r"\son[a-z]+\s*=", html.partition("<script")[0])
    assert 'name="referrer" content="no-referrer"' in html and "noindex" in html
    # every request the script can make is to the project from the config block, with the publishable key and the member's own token
    assert sorted(c.strip() for c in re.findall(r"fetch\(([^,)]*)", code)) == ['"bankers_history.json"', "CFG.url + path", "location.pathname"]


def test_a_page_built_where_the_gate_is_required_but_cannot_be_set_up_opens_nothing(tmp_path):
    for env in ({"RADAR_REQUIRE_GATE": "1"}, {"RADAR_REQUIRE_GATE": "1", "SUPABASE_URL": "http://evil.example", "SUPABASE_PUBLISHABLE_KEY": "nope"}):
        built, html = _gated(tmp_path, env=env)
        assert built.mode == "locked"
        assert json.loads(re.search(r'id="cfg">(.*?)</script>', html, re.S).group(1)) == {"mode": "locked"}
        assert 'id="data"' not in html and "Fresh Engineering Limited" not in html and "evil.example" not in html
        assert csp_connect(html) == "'self'"


def csp_connect(html):
    return re.search(r"connect-src ([^;\"]+)", html).group(1)


def test_a_protected_build_removes_the_public_banker_file_an_open_build_left_behind(tmp_path):
    up, kw = _fixture_kwargs()
    out, lazy = tmp_path / "docs" / "index.html", tmp_path / "docs" / "bankers_history.json"
    lazy.parent.mkdir()
    lazy.write_text('{"old": true}')
    build_site({"seen": {}}, str(out), GATE_NOW, env=GATE_ENV, history_out=str(lazy))
    assert not lazy.exists(), "behind the gate nothing about a deal is a file anyone can fetch"


# ----------------------------------------------------------------------------------------------------- the browser ---

@pytest.fixture(scope="module")
def chrome():
    sync_api = pytest.importorskip("playwright.sync_api")
    p = sync_api.sync_playwright().start()
    try:
        try:
            b = p.chromium.launch()
        except Exception:
            b = p.chromium.launch(executable_path=shutil.which("google-chrome") or "/usr/bin/google-chrome")
    except Exception:
        p.stop()
        pytest.skip("no browser is available on this machine")
    yield b
    b.close()
    p.stop()


def _wide_market(up):
    """The market file the way the worker writes it: every return period the Sector Outlook offers, not just three."""
    m = up.market_fixture()
    hz = ["1D", "1W", "1M", "3M", "6M", "1Y", "2Y", "YTD"]
    m["horizons"] = hz
    for c in m["clusters"]:
        base = c["med"]
        c["med"] = {h: base.get(h, round((i - 3) * 1.7, 1)) for i, h in enumerate(hz)}
    m["stocks"] = [[s[0], s[1], s[2], [round((i - 2) * 1.3 + j * 0.4, 1) for i in range(8)]] + s[4:] for j, s in enumerate(m["stocks"])]
    return m


@pytest.fixture(scope="module")
def gate_site(tmp_path_factory):
    up, kw = _fixture_kwargs()
    kw["market"] = _wide_market(up)
    root = wb.stage(tmp_path_factory.mktemp("gate"))          # watchlist.html and the fonts, laid out as docs/ is
    built = build_site(up.state_fixture(), str(root / "index.html"), up.NOW, env=GATE_ENV, **kw)
    server, url = wb.serve(root)
    yield SimpleNamespace(url=url, built=built)
    server.shutdown()


def _shoot(page, name):
    folder = os.environ.get("WL_SHOTS")
    if folder:
        os.makedirs(folder, exist_ok=True)
        page.screenshot(path=os.path.join(folder, name + ".png"), full_page=False)


def _no_overflow(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def _wait(page, expr, timeout=6000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        try:
            if page.evaluate(expr):
                return
        except Exception:      # the page is in the middle of a reload
            pass
        page.wait_for_timeout(50)
    raise AssertionError("timed out waiting for: " + expr)


@pytest.fixture
def gate(chrome, gate_site):
    contexts = []

    def context(viewport=(1440, 900), backend=None):
        be = backend
        if be is None:
            be = wb.Backend()
            be.publish(gate_site.built.payload)
        ctx = chrome.new_context(viewport={"width": viewport[0], "height": viewport[1]}, timezone_id="Asia/Kolkata")
        contexts.append(ctx)
        return ctx, be

    def page_in(ctx, be, path="index.html"):
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.problems = []
        page.on("console", lambda m: page.problems.append(m.text) if m.type in ("error", "warning") and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: page.problems.append("PAGEERROR " + str(e)))
        page.clock.set_fixed_time(wb.NOW)
        wb.attach(page, be, gate_site.url)
        page.goto(f"{gate_site.url}/{path}")
        page.wait_for_load_state("load")
        return page

    def make(viewport=(1440, 900), backend=None, path="index.html"):
        ctx, be = context(viewport, backend)
        return page_in(ctx, be, path), be

    make.context, make.page_in = context, page_in
    yield make
    for c in contexts:
        c.close()


def _rest(be):
    return [r for r in be.log if r["path"].startswith("/rest/")]


def _grants(be, kind):
    return [r for r in be.log if r["path"] == "/auth/v1/token" and r["query"].get("grant_type") == kind]


def _sign_in(page, user=wb.ANALYST, keep=True):
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate.signin #gate-login:not([hidden])")
    page.fill("#gl-em", user["email"])
    page.fill("#gl-pw", user["password"])
    if not keep:
        page.uncheck("#gl-keep")
    page.click("#gl-go")
    page.wait_for_selector("#gate.opened")
    page.wait_for_timeout(1400)      # the cards ease in


VIEWPORTS = [(1440, 900), (390, 844), (320, 640)]


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_signed_out_the_logo_opens_the_team_login_on_the_gate_and_nothing_is_fetched(gate, viewport):
    page, be = gate(viewport)
    assert page.locator("#gate").is_visible() and page.locator("#logo3d").is_visible()
    assert page.locator("#gate-login").is_hidden() and page.locator("#signout").is_hidden() and page.locator("#gate-signout").is_hidden()
    assert page.locator("#tbl tbody tr").count() == 0 and page.locator("#kpis").inner_text().strip() == "", "the page holds no data before sign-in"
    _shoot(page, f"gate-{viewport[0]}")
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate.signin #gate-login:not([hidden])")
    page.wait_for_timeout(700)
    assert "opened" not in page.get_attribute("#gate", "class")
    card = page.locator("#gate-login").bounding_box()
    assert card["x"] >= 0 and card["x"] + card["width"] <= viewport[0], "the card fits the screen"
    for sel in ("#gl-em", "#gl-pw", "#gl-keep", "#gl-go"):
        assert page.locator(sel).is_visible(), sel
    assert page.locator("h2#gl-h").inner_text() == "Nuvont team sign-in"
    assert _no_overflow(page), "no sideways scroll on the gate"
    _shoot(page, f"gate-login-{viewport[0]}")
    assert _rest(be) == [] and _grants(be, "password") == [] and be.foreign == [], "signed out, the page asks the database for nothing"
    assert page.problems == []


def test_a_wrong_password_keeps_the_card_open_says_so_and_still_loads_nothing(gate):
    page, be = gate()
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate-login:not([hidden])")
    page.fill("#gl-em", wb.ANALYST["email"])
    page.fill("#gl-pw", "not the password")
    page.click("#gl-go")
    _wait(page, "document.querySelector('#gl-msg').textContent.length > 0")
    assert page.locator("#gl-msg").inner_text() == "That email and password don't match an account."
    assert page.locator("#gate-login").is_visible() and "opened" not in page.get_attribute("#gate", "class")
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')") is None
    assert _rest(be) == [] and len(_grants(be, "password")) == 1
    page.click("#gl-go")                                                # an empty password is refused here, without asking the database again
    page.fill("#gl-pw", "")
    page.click("#gl-go")
    assert page.locator("#gl-msg").inner_text() == "Enter your email and password." and len(_grants(be, "password")) == 2
    assert page.problems == []


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_signing_in_fetches_the_snapshot_and_unfolds_all_five_cards(gate, viewport):
    page, be = gate(viewport)
    _sign_in(page)
    assert page.locator("#portals a.portal:visible").count() == 5
    text = page.locator("#portals").inner_text()
    for card in ("Filings", "IPO Desk", "Research Desk", "Sector Outlook", "Watchlist Desk"):
        assert card in text, card
    assert page.locator("#portal-wl").get_attribute("href") == "watchlist.html"
    assert page.locator("#gate-signout").is_visible() and page.locator("#login-card, #gate-login").first.is_hidden()
    snap = [r for r in _rest(be) if r["path"].endswith("/dashboard_snapshots")]
    assert snap and snap[0]["query"]["id"] == "eq.latest" and snap[0]["apikey"] == wb.PUBLISHABLE and snap[0]["auth"].startswith("Bearer eyJfake.")
    assert [r["path"] for r in _rest(be)] == ["/rest/v1/dashboard_snapshots"], "one request, and only for the snapshot"
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')").startswith("rt_") and page.evaluate(f"sessionStorage.getItem('{SESSION_KEY}')") is None
    assert _no_overflow(page)
    _shoot(page, f"portal-5-cards-{viewport[0]}")
    assert page.problems == [] and be.foreign == []


def test_a_signed_in_member_reads_the_filings_and_a_ticked_box_off_keeps_the_sign_in_to_this_tab(gate):
    page, be = gate()
    _sign_in(page, keep=False)
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')") is None and page.evaluate(f"sessionStorage.getItem('{SESSION_KEY}')").startswith("rt_")
    page.click('#portals a[href="#v=filings"]')
    page.wait_for_selector("#v-filings:not([hidden])")
    page.wait_for_selector("#tbl tbody tr")
    body = page.locator("#tbl").inner_text()
    assert "Fresh Engineering Limited" in body and "Last 30 days" in body, body[:600]   # the default window shows the recent filing
    assert page.locator("#signout").is_visible()
    assert page.problems == []


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_sector_outlook_never_scrolls_sideways_at_any_width(gate, viewport):
    page, be = gate(viewport)
    _sign_in(page)
    page.click('#portals a[href="#v=sectors"]')
    page.wait_for_selector("#v-sectors:not([hidden])")
    page.wait_for_timeout(600)
    assert page.locator("#v-sectors").is_visible()
    over = page.evaluate("""() => {
      const w = document.documentElement.clientWidth, out = [];
      for (const e of document.querySelectorAll('#v-sectors *')) { const r = e.getBoundingClientRect(); if (r.width > 0 && (r.right > w + 0.5 || r.left < -0.5)) out.push(e.tagName + '.' + (e.className && e.className.baseVal === undefined ? e.className : '') + '#' + e.id); }
      return [document.documentElement.scrollWidth - w, out.slice(0, 8)];
    }""")
    _shoot(page, f"sector-outlook-{viewport[0]}")
    assert over[0] <= 0, over
    assert page.problems == []


@pytest.mark.parametrize("section", ["filings", "desk", "sectors"])
def test_every_section_fits_a_320_pixel_phone_without_sideways_scroll(gate, section):
    page, be = gate((320, 640))
    _sign_in(page)
    page.click(f'#portals a[href="#v={section}"]')
    page.wait_for_selector(f"#v-{section}:not([hidden])")
    page.wait_for_timeout(600)
    _shoot(page, f"{section}-320")
    gap = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert gap <= 0, f"{section} is {gap}px wider than the screen"
    assert page.problems == []


def test_one_sign_in_opens_both_pages_in_either_order(gate, gate_site):
    # signed in on the gate -> the Watchlist Desk opens straight in
    ctx, be = gate.context()
    main = gate.page_in(ctx, be)
    _sign_in(main)
    desk = gate.page_in(ctx, be, "watchlist.html")
    desk.wait_for_selector("#app:not([hidden])")
    assert desk.locator("#login").is_hidden() and len(_grants(be, "password")) == 1 and len(_grants(be, "refresh_token")) >= 1
    assert desk.evaluate(f"localStorage.getItem('{SESSION_KEY}')").startswith("rt_")
    # signed in on the Watchlist Desk -> the gate opens straight into the five cards
    ctx2, be2 = gate.context()
    desk2 = gate.page_in(ctx2, be2, "watchlist.html")
    desk2.fill("#em", wb.ANALYST["email"])
    desk2.fill("#pw", wb.ANALYST["password"])
    desk2.click("#login-go")
    desk2.wait_for_selector("#app:not([hidden])")
    main2 = gate.page_in(ctx2, be2)
    main2.click("#logo3d", force=True)
    main2.wait_for_selector("#gate.opened")
    assert main2.locator("#gate-login").is_hidden() and main2.locator("#portals a.portal:visible").count() == 5
    assert len(_grants(be2, "password")) == 1, "the password was typed once, on the other page"
    assert main2.problems == [] and desk.problems == [] and desk2.problems == []


def test_signing_out_on_either_page_signs_out_the_other(gate):
    ctx, be = gate.context()
    main = gate.page_in(ctx, be)
    _sign_in(main)
    desk = gate.page_in(ctx, be, "watchlist.html")
    desk.wait_for_selector("#app:not([hidden])")
    main.bring_to_front()
    main.click("#gate-signout")                                   # the top-bar control on the opening screen
    main.wait_for_selector("#gate:not(.opened):not(.signin)")
    assert main.evaluate(f"localStorage.getItem('{SESSION_KEY}')") is None and main.locator("#tbl tbody tr").count() == 0
    _wait(desk, "!document.querySelector('#login').hidden")
    assert "signed out" in desk.locator("#login-msg").inner_text().lower()
    # and the other way round: sign in again on the gate, sign out on the Desk
    _sign_in(main)
    desk.reload()
    desk.wait_for_selector("#app:not([hidden])")
    desk.click("#signout")
    _wait(main, f"!document.querySelector('#gate').classList.contains('opened') && localStorage.getItem('{SESSION_KEY}') === null")
    assert main.locator("#tbl tbody tr").count() == 0 and be.foreign == []


def test_the_appbar_sign_out_ends_the_session_and_returns_to_a_clean_gate(gate):
    page, be = gate()
    _sign_in(page)
    page.click('#portals a[href="#v=desk"]')
    page.wait_for_selector("#v-desk:not([hidden])")
    page.click("#signout")
    page.wait_for_selector("#gate:not(.opened)")
    _wait(page, "document.querySelector('#signout').hidden")
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')") is None
    assert [r for r in be.log if r["path"] == "/auth/v1/logout"], "the database is told, not just the browser"
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate-login:not([hidden])")


def test_a_dead_saved_session_goes_back_to_the_login_and_an_offline_one_is_kept(gate, gate_site):
    be = wb.Backend()
    be.publish(gate_site.built.payload)
    ctx, be = gate.context(backend=be)
    ctx.add_init_script(f"try {{ if (!localStorage.getItem('{SESSION_KEY}')) localStorage.setItem('{SESSION_KEY}', 'rt_dead'); }} catch (e) {{}}")
    page = gate.page_in(ctx, be)
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate-login:not([hidden])")                    # the refresh was refused: signed out, login card
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')") is None and _rest(be) == []
    _sign_in(page)
    page.reload()
    be.offline = True
    page.click("#logo3d", force=True)
    _wait(page, "document.querySelector('#gate-say').textContent.length > 0")
    assert "reach the database" in page.locator("#gate-say").inner_text()
    assert page.evaluate(f"localStorage.getItem('{SESSION_KEY}')").startswith("rt_"), "no connection is not a sign-out"
    assert page.locator("#gate-login").is_hidden()
    be.offline = False
    page.click("#logo3d", force=True)
    page.wait_for_selector("#gate.opened")


def test_nothing_published_yet_is_said_plainly_and_the_gate_stays_shut(gate):
    be = wb.Backend()
    be.snapshots = {}
    page, be = gate(backend=be)
    page.click("#logo3d", force=True)
    page.fill("#gl-em", wb.ANALYST["email"])
    page.fill("#gl-pw", wb.ANALYST["password"])
    page.click("#gl-go")
    _wait(page, "document.querySelector('#gate-say').textContent.length > 0")
    assert "not been published" in page.locator("#gate-say").inner_text()
    assert "opened" not in page.get_attribute("#gate", "class") and page.problems == []


def test_a_newer_snapshot_is_picked_up_when_the_tab_comes_back_to_the_front(gate):
    page, be = gate()
    _sign_in(page)
    first = len([r for r in _rest(be)])
    be.snapshot_at = "2026-12-01T09:30:00+00:00"
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    _wait(page, "!document.querySelector('#gate').classList.contains('opened')")     # the page reloaded to take the new data
    assert len(_rest(be)) > first


def test_the_locked_page_never_asks_anyone_for_anything(chrome, tmp_path):
    built, _ = _gated(tmp_path, env={"RADAR_REQUIRE_GATE": "1"})
    (tmp_path / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(tmp_path)
    try:
        ctx = chrome.new_context(viewport={"width": 390, "height": 800})
        page = ctx.new_page()
        asked = []
        page.on("request", lambda r: asked.append(r.url) if not r.url.startswith(url) else None)
        page.goto(url + "/index.html")
        page.click("#logo3d", force=True)
        _wait(page, "document.querySelector('#gate-say').textContent.length > 0")
        assert "not set up" in page.locator("#gate-say").inner_text() and asked == []
        assert page.locator("#gate-login").is_hidden() and "opened" not in page.get_attribute("#gate", "class")
        ctx.close()
    finally:
        server.shutdown()


def test_the_health_list_carries_the_last_good_day_and_how_long_a_failing_source_has_been_silent():
    from radar.site import _health
    state = {"health": {"ipoplatform": {"failures": 4, "last_ok": "2026-12-04"},
                        "sebi": {"failures": 0, "last_ok": "2026-12-09"},
                        "never_worked": {"failures": 2, "last_ok": ""}}}
    got = {h["last_ok"]: h for h in _health(state, "2026-12-09")}
    assert len(got) == 2, "a source that has never answered is switched off, not broken, so it is not listed"
    assert got["2026-12-04"]["ok"] is False and got["2026-12-04"]["days"] == 5
    assert got["2026-12-09"]["ok"] is True and got["2026-12-09"]["days"] == 0
    assert all(h["days"] == 0 for h in _health(state)), "with no date to count from the silence is not guessed"
    assert _health({"health": {"x": {"failures": 1, "last_ok": "garbage"}}}, "2026-12-09")[0]["days"] == 0, "an unreadable date never breaks the build"
