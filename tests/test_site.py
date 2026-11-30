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


def test_three_sections_and_a_landing_gate_with_no_commodities_or_breadth(tmp_path):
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
    assert "breadth" not in html.lower()
    # Old bookmarks to the removed pages still land on a real page; nothing else mentions commodities.
    assert "commodities" not in re.sub(r"const LEGACY = [^\n]*", "", html)
    assert '"flows":{"asof":"2026-11-25"' in html
    assert '"commodities"' not in html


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
    # The one network call is the page asking its own site, headers only, whether newer data has been published.
    assert code.count("fetch(") == 1 and 'fetch(location.pathname, { method: "HEAD"' in code
    assert not re.search(r"fetch\(\s*[\"']https?:", code)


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
    assert 'id="b-wall"' in html and ">All time</button>" in html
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
    assert "safeUrl(r.u)" in code and "safeUrl(ipr.u)" in code        # IPO Platform links are only followed when they are web links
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


# ---------------------------------------------------------------- the JSON feeds behind the mobile app ---------------

def _embedded(html: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))


def _api_inputs():
    state = {"seen": {
        "acme limited|drhp_filed": entry("Acme Limited", "drhp_filed", segment="sme", exchange="BSE SME",
                                         documents=[{"label": "DRHP", "url": "https://x.test/a.pdf"}],
                                         info={"sector": "Textiles", "city": "Surat", "bankers": "Axis Capital, ICICI Securities"}),
        "beta industries|approval": entry("Beta Industries", "approval", segment="mainboard", sources={"sebi": "https://sebi.test/b"}),
        "gamma|drhp_filed": entry("Gamma", "drhp_filed", segment="unknown"),
    }, "sectors": {"updated": "30 Nov 2026, 3:30 PM IST", "groups": {"Banks": [{"n": "NIFTY BANK", "c": 1.2}]}},
        "push": {"since": "PUSHSENTINEL"}, "wa": {"tries": "WASENTINEL"}}
    day = {"d": "2026-11-27", "fb": 1.0, "fs": 2.0, "fn": -1.0, "db": 3.0, "ds": 1.0, "dn": 2.0}
    return dict(
        state=state,
        market={"asof": "2026-11-27", "updated": "27 Nov 2026", "universe": 1, "priced": 1, "horizons": ["1D"], "industries": ["Power"],
                "clusters": [{"n": "Power", "k": 1, "med": {"1D": 1.0}, "adv": 1.0}]},
        ipos={"items": [{"name": "Acme Limited", "status": "open"}], "updated": "x"},
        flows={"asof": "2026-11-27", "updated": "volatile-1", "days": [day], "all": None},
        listings={"updated": "volatile-2", "asof": "2026-11-27", "items": [{"n": "L1"}, {"n": "L2"}]},
        bankers={"asof": "2026-11-27", "rows": [{"n": "Axis Capital"}]},
        directories={"updated": "volatile-3", "asof": "2026-11-27", "mb": [{"n": "Axis"}], "ai": [{"n": "SBI MF"}]},
        whatsapp_join="https://wa.me/919999999999?text=Hi")


def _build(tmp_path, now=None, api=True, **over):
    inputs = {**_api_inputs(), **over}
    state = inputs.pop("state")
    out = tmp_path / "index.html"
    kw = {"api_dir": str(tmp_path / "api"), "site_url": "https://owner.github.io/nuvont-capital/"} if api else {}
    build_site(state, str(out), now or datetime(2026, 11, 30, 12, 0, tzinfo=IST), **inputs, **kw)
    return out


def _feed(tmp_path, name):
    raw = (tmp_path / "api" / f"{name}.json").read_bytes()
    doc = json.loads(raw)
    assert doc["schema"] == 1 and set(doc) == {"schema", "data"}
    return doc["data"]


def test_every_feed_carries_exactly_what_the_page_shows(tmp_path):
    payload = _embedded(_build(tmp_path).read_text())
    strip = lambda d: {k: v for k, v in d.items() if k != "updated"}  # noqa: E731 - fetch-time stamps are not content
    assert _feed(tmp_path, "market") == payload["market"] and _feed(tmp_path, "ipos") == payload["ipos"]
    assert _feed(tmp_path, "bankers") == payload["bankers"]
    for name in ("flows", "listings", "directories", "sectors"):
        assert _feed(tmp_path, name) == strip(payload[name]), name
    assert [c["n"] for c in payload["companies"]] == [f["name"] for f in _feed(tmp_path, "filings")]


def test_the_page_is_byte_for_byte_the_same_with_or_without_the_feeds(tmp_path):
    with_api, plain = tmp_path / "with", tmp_path / "plain"
    with_api.mkdir(), plain.mkdir()
    a = _build(with_api).read_bytes()
    b = _build(plain, api=False).read_bytes()
    assert a == b and (with_api / "api" / "meta.json").exists() and not (plain / "api").exists()


def test_filings_have_readable_keys_stable_ids_and_only_web_links(tmp_path):
    _build(tmp_path)
    items = {f["name"]: f for f in _feed(tmp_path, "filings")}
    acme = items["Acme Limited"]
    assert set(acme) == {"id", "name", "segment", "exchange", "date", "status", "sector", "city", "managers", "managers_hidden",
                         "documents", "page", "new_on"}
    assert acme["id"] == "acme-limited" and acme["segment"] == "sme" and acme["exchange"] == "BSE SME"
    assert acme["documents"] == [{"title": "DRHP (PDF)", "url": "https://x.test/a.pdf"}] and acme["managers"] == ["Axis Capital", "ICICI Securities"]
    assert items["Beta Industries"]["page"]["url"] == "https://sebi.test/b" and items["Gamma"]["page"] is None
    assert items["Gamma"]["segment"] == "unknown" and items["Beta Industries"]["segment"] == "mainboard"
    assert all(re.fullmatch(r"[a-z0-9-]+", f["id"]) for f in items.values())


def test_a_company_keeps_its_id_when_others_are_added_and_lookalike_names_stay_distinct(tmp_path):
    first = {f["name"]: f["id"] for f in (_build(tmp_path), _feed(tmp_path, "filings"))[1]}
    inputs = _api_inputs()
    inputs["state"]["seen"]["delta|drhp_filed"] = entry("Delta", "drhp_filed")
    _build(tmp_path, **inputs)
    after = {f["name"]: f["id"] for f in _feed(tmp_path, "filings")}
    assert all(after[n] == i for n, i in first.items())
    ids = site.api.company_ids(["acme industries", "acme-industries", "acme_industries", ""])
    assert len(set(ids.values())) == 4 and all(re.fullmatch(r"[a-z0-9-]+", v) for v in ids.values())
    assert ids == site.api.company_ids(["", "acme_industries", "acme-industries", "acme industries"])  # order never matters


def test_meta_describes_each_feed_and_its_hash_is_that_files_hash(tmp_path):
    _build(tmp_path)
    meta = json.loads((tmp_path / "api" / "meta.json").read_text())
    assert set(meta) == {"schema", "site", "feeds", "health", "whatsapp"} and meta["site"] == "https://owner.github.io/nuvont-capital/"
    assert set(meta["feeds"]) == {"filings", "ipos", "listings", "market", "flows", "bankers", "directories", "sectors"}
    for name, f in meta["feeds"].items():
        raw = (tmp_path / "api" / f["file"]).read_bytes()
        assert f["file"] == f"{name}.json" and f["bytes"] == len(raw) and f["sha"] == hashlib.sha256(raw).hexdigest()[:16]
    assert meta["feeds"]["filings"]["count"] == 3 and meta["feeds"]["listings"]["count"] == 2 and meta["feeds"]["flows"]["asof"] == "2026-11-27"
    assert meta["whatsapp"] == {"join": "https://wa.me/919999999999?text=Hi"} and isinstance(meta["health"], list)


def test_the_site_address_in_meta_is_https_or_empty(tmp_path):
    for url, want in (("http://plain.test/", ""), ("javascript:alert(1)", ""), ("", ""), ("https://ok.test/x/", "https://ok.test/x/")):
        state = _api_inputs().pop("state")
        build_site(state, str(tmp_path / "i.html"), datetime(2026, 11, 30, tzinfo=IST), api_dir=str(tmp_path / "api"), site_url=url)
        assert json.loads((tmp_path / "api" / "meta.json").read_text())["site"] == want


def test_feeds_are_minified_utf8_json_with_one_trailing_newline(tmp_path):
    _build(tmp_path, flows={"asof": "2026-11-27", "updated": "x", "days": [], "all": {"note": "₹ crore"}})
    for f in (tmp_path / "api").glob("*.json"):
        text = f.read_text(encoding="utf-8")
        assert text.endswith("}\n") and "\n" not in text[:-1] and '": ' not in text and ", " not in text.replace("₹ crore", "")
    assert "₹ crore" in (tmp_path / "api" / "flows.json").read_text(encoding="utf-8")  # real characters, not \u escapes
    assert not list((tmp_path / "api").glob("*.tmp"))


def test_an_identical_rebuild_rewrites_nothing_even_when_fetch_times_move(tmp_path):
    _build(tmp_path)
    stamp = lambda: {f.name: f.stat().st_mtime_ns for f in (tmp_path / "api").glob("*.json")}  # noqa: E731
    first, meta = stamp(), (tmp_path / "api" / "meta.json").read_bytes()
    later = datetime(2026, 11, 30, 18, 0, tzinfo=IST)
    inputs = _api_inputs()
    for name in ("flows", "listings", "directories"):
        inputs[name] = {**inputs[name], "updated": "a later fetch"}
    inputs["state"]["sectors"] = {**inputs["state"]["sectors"], "updated": "a later fetch"}
    _build(tmp_path, now=later, **inputs)
    assert stamp() == first and (tmp_path / "api" / "meta.json").read_bytes() == meta


def test_only_the_feed_whose_content_changed_is_rewritten_and_meta_records_when(tmp_path):
    _build(tmp_path)
    before = {f.name: f.stat().st_mtime_ns for f in (tmp_path / "api").glob("*.json")}
    meta1 = json.loads((tmp_path / "api" / "meta.json").read_text())
    day = {"d": "2026-11-30", "fb": 5.0, "fs": 1.0, "fn": 4.0, "db": 1.0, "ds": 2.0, "dn": -1.0}
    _build(tmp_path, now=datetime(2026, 11, 30, 19, 0, tzinfo=IST), flows={"asof": "2026-11-30", "updated": "z", "days": [day], "all": None})
    after = {f.name: f.stat().st_mtime_ns for f in (tmp_path / "api").glob("*.json")}
    assert {n for n in after if after[n] != before[n]} == {"flows.json", "meta.json"}
    meta2 = json.loads((tmp_path / "api" / "meta.json").read_text())
    assert meta2["feeds"]["flows"]["changed"] == "2026-11-30T19:00:00+05:30" and meta2["feeds"]["flows"]["sha"] != meta1["feeds"]["flows"]["sha"]
    assert meta2["feeds"]["filings"] == meta1["feeds"]["filings"]  # untouched feeds keep their hash and their time


def test_nothing_from_the_alert_channels_state_reaches_the_feeds(tmp_path):
    _build(tmp_path)
    blob = "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "api").glob("*.json"))
    assert "PUSHSENTINEL" not in blob and "WASENTINEL" not in blob and "message_id" not in blob and "first_seen" not in blob


def test_a_problem_writing_the_feeds_never_stops_the_page(tmp_path, capsys):
    blocker = tmp_path / "api"
    blocker.write_text("a file, not a folder")  # the feed folder cannot be created here
    out = _build(tmp_path)
    err = capsys.readouterr().err.strip()
    assert "</html>" in out.read_text() and re.fullmatch(r"api export failed: \w+Error", err)  # the class only, never a path


def test_empty_data_gives_valid_feeds_the_app_can_read(tmp_path):
    build_site({"seen": {}}, str(tmp_path / "i.html"), datetime(2026, 11, 30, tzinfo=IST), api_dir=str(tmp_path / "api"))
    assert _feed(tmp_path, "filings") == [] and _feed(tmp_path, "market") is None and _feed(tmp_path, "flows") is None
    meta = json.loads((tmp_path / "api" / "meta.json").read_text())
    assert meta["site"] == "" and meta["whatsapp"] is None and meta["feeds"]["filings"]["count"] == 0


def test_the_same_data_in_a_different_key_order_is_the_same_file_so_the_two_jobs_never_rewrite_each_other(tmp_path):
    inputs = _api_inputs()
    inputs["state"]["sectors"] = {"updated": "a", "groups": {"B": [{"name": "n", "returns": {"1D": 1, "1M": 2, "1W": 3}}],
                                                              "A": [{"symbol": "s", "name": "m", "returns": {"1W": 3, "1D": 1, "1M": 2}}]}}
    _build(tmp_path, **inputs)
    before = {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in (tmp_path / "api").glob("*.json")}
    g = inputs["state"]["sectors"]["groups"]  # what state.json hands back: keys sorted, not in fetch order
    inputs["state"]["sectors"] = {"groups": {k: [dict(sorted(i.items())) for i in g[k]] for k in sorted(g)}, "updated": "b"}
    inputs["market"] = dict(reversed(list(inputs["market"].items())))
    _build(tmp_path, **inputs)
    after = {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in (tmp_path / "api").glob("*.json")}
    assert after == before
    assert (tmp_path / "api" / "sectors.json").read_text().startswith('{"schema":1,"data":{"groups":{"A":[{"name":"m","returns"')
