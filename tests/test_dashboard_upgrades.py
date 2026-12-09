"""The public dashboard's Commit 2 upgrades: the fourth Watchlist card on the opening gate, Filings triage, the IPO Desk demand bar,
debut marker and calendar file, and the Sector Outlook flow windows, breadth and DRHP badges.

The first half needs no browser. The second half opens the real page in Chrome (skipped, not failed, on a machine without one) with
invented companies and figures, and checks what a reader sees at desktop and phone width. Nothing here touches the network: the page
is served from a local folder and every request it makes is recorded."""
from __future__ import annotations

import base64
import json
import hashlib
import math
import re
import shutil
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import wl_backend as wb
from radar import market as mk
from radar import site
from radar.run import IST
from radar.site import build_companies, build_site, enrich_ipos
from test_site import entry

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=IST)
ENV_ON = {"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}


def script_of(html: str) -> str:
    return re.search(r"<script>(.*?)</script>", html, re.S).group(1)


def csp_script(html: str) -> str:
    return re.search(r"script-src '([^']+)'", html).group(1)


def sessions(last: date, count: int) -> list[date]:
    out, d = [], last
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


# ================================================================================================= test data ===

def state_fixture() -> dict:
    seen = {}

    def add(name, event, filed, seg="mainboard", sector="", bankers="", **kw):
        info = {k: v for k, v in (("sector", sector), ("bankers", bankers)) if v}
        seen[f"{name.lower()}|{event}|{filed}"] = entry(name, event, segment=seg, filed_on=filed, first_seen=filed + "T10:00:00+05:30", info=info, **kw)

    add("Fresh Engineering Limited", "drhp_filed", "2026-11-25", sector="Engineering")          # new, active, Capital Goods
    add("Fresh Pharma SME Limited", "drhp_filed", "2026-11-24", seg="sme", sector="Pharmaceutical")  # new, SME, Healthcare
    add("Old Steel Limited", "drhp_filed", "2026-08-01", sector="Steel")                         # active, Metals & Mining
    add("Rhp Steel Limited", "drhp_filed", "2026-09-01", sector="Steel")
    add("Rhp Steel Limited", "rhp_filed", "2026-11-20", sector="Steel")                          # at RHP: not an active DRHP
    add("Ancient Limited", "drhp_filed", "2024-01-01", sector="Engineering")                     # older than a year: not active
    add("Mystery Limited", "drhp_filed", "2026-10-01", sector="Zzz Unknown Sector")              # active, no NSE industry
    add("Foodlink F&B Holdings Limited", "drhp_filed", "2026-11-01", sector="Hotels", bankers="Axis Capital")
    add("Foodlink F&B Holdings Limited", "issue", "2026-11-20", sector="Hotels")                 # listed since: carries its ticker
    return {"seen": seen}


SYMBOLS = {"fetched": "2026-11-26", "seg": {"EQ": {"rows": [
    {"s": "FOODLINK", "n": "Foodlink F&B Holdings Limited", "ls": "2026-12-03"},
]}}}


def ipos_fixture() -> dict:
    base = {"u": "https://ipowatch.in/x/", "sg": "M", "x": "", "ex": "BSE, NSE", "sc": "Engineering", "bk": ["Axis Capital"], "rg": "Bigshare Services"}
    return {"items": [
        {**base, "n": "Alpha Open Ltd", "st": "open", "o": "2026-11-24", "c": "2026-11-27", "al": "2026-12-02", "ls": "2026-12-04", "lo": 90.0, "hi": 95.0,
         "gmp": 10.0, "pct": 10.53, "est": 105.0, "sz": 120.5, "lot": 150, "inv": 14250, "sub": {"q": 12.5, "n": 8.25, "r": 3.1, "t": 9.1, "asof": "2026-12-01"}},
        {**base, "n": "Bravo Hostile Ltd", "st": "open", "o": "2026-11-25", "c": "2026-11-28", "lo": 50.0, "hi": 52.0, "gmp": 2.0, "pct": 3.85, "est": 54.0,
         "sub": {"q": "<img src=x onerror=alert(1)>", "n": -4, "r": 1e9}},
        {**base, "n": "Charlie Upcoming Ltd", "st": "upcoming", "o": "2026-12-01", "c": "2026-12-03", "al": "2026-12-04", "ls": "2026-12-08", "lo": 100.0, "hi": 105.0,
         "sub": {"q": 99.0, "n": 99.0, "r": 99.0}},
        {**base, "n": "Evil, Co; Ltd\r\nBEGIN:VEVENT\r\nATTACH:http://x", "st": "upcoming", "o": "2026-12-02", "c": "2026-02-30", "al": "<2026-12-02>", "ls": 20261204,
         "lo": 10.0, "hi": 11.0},
        {**base, "n": "Delta, Closed; Ltd", "st": "closed", "o": "2026-11-20", "c": "2026-11-24", "al": "2026-11-27", "ls": "2026-11-30", "lo": 70.0, "hi": 74.0,
         "gmp": 0.0, "pct": 0.0, "est": 74.0, "sub": {"q": 1.5, "r": 2.25}},
    ]}


def listings_fixture() -> dict:
    sess = lambda d, o, c, n: {"d": d, "o": o, "h": max(o, c), "l": min(o, c), "c": c, "v": 1000, "src": "nse", "t": 1.0, "pc": o, "n": n, "chg": 0.0}
    one = {"x": "NSE", "sc": "Engineering", "bk": ["Axis Capital"], "sz": 100.0, "of_miss": {}, "pts": [], "trend": "Consolidating"}
    done = [sess(f"2026-11-{19 + i}", 110.0 + i, 111.0 + i, i + 1) for i in range(5)]
    derived = lambda ip, lo, ltp: {"off": True, "lo": lo, "ltp": ltp, "lg_rs": lo - ip, "lg_pct": round((lo / ip - 1) * 100, 2), "tg_pct": round((ltp / ip - 1) * 100, 2),
                                    "o2c_pct": round((ltp / lo - 1) * 100, 2), "gmp_diff": 0.0, "verdict": "Holding above open", "hi5": max(lo, ltp), "lo5": min(lo, ltp),
                                    "rpos": 50.0, "circ": "", "turn_cr": 1.0, "turn_off": True, "churn": 5.0, "vol_d1": None}
    return {"updated": "2026-11-26T01:00:00+05:30", "items": [
        {**one, **derived(100.0, 110.0, 115.0), "n": "Echo Completed", "sg": "M", "ls": "2026-11-19", "sym": "ECHO.NS", "nsym": "ECHO", "ip": 100.0, "gmp": 8.0,
         "gmp_pct": 8.0, "day": 5, "status": "completed", "sess": done, "d1": True},
        {**one, **derived(200.0, 201.0, 201.5), "n": "Foxtrot Active", "sg": "M", "ls": "2026-11-25", "sym": "FOX.NS", "nsym": "FOX", "ip": 200.0, "gmp": 0.0,
         "gmp_pct": 0.0, "day": 2, "status": "active", "sess": done[:2], "d1": False},
        {**one, "n": "Golf Bare", "sg": "S", "ls": "2026-11-26", "sym": "", "nsym": "", "ip": 80.0, "day": 0, "status": "awaiting", "sess": [], "d1": False},
    ]}


def flow_rows() -> list[dict]:
    rows = []
    for k, d in enumerate(sessions(date(2026, 11, 25), 22)):
        fn = -2000.0 - 10 * k if k % 2 == 0 else 500.0 + k          # FII sell on even sessions
        dn = {0: 3000.0, 1: -300.0, 2: 1000.0, 3: 200.0}[k % 4] + k     # DII: cover, none, part, none
        fb, db = max(fn, 0) + 10000.0, max(dn, 0) + 9000.0
        rows.append({"d": d.isoformat(), "fb": fb, "fs": fb - fn, "fn": fn, "db": db, "ds": db - dn, "dn": dn})
    return rows


def market_fixture() -> dict:
    hz = ["1D", "1W", "1M"]
    clusters = [
        {"n": "Capital Goods", "k": 40, "med": {"1D": 1.0, "1W": 4.0, "1M": 2.5}, "adv": 0.7, "b50": 62, "k50": 38},
        {"n": "Healthcare", "k": 30, "med": {"1D": -0.5, "1W": -1.0, "1M": 3.0}, "adv": 0.4, "b50": None, "k50": 0},       # no 50-day figure
        {"n": "Metals & Mining", "k": 25, "med": {"1D": 0.2, "1W": 2.0, "1M": 5.0}, "adv": 0.5, "b50": 48, "k50": 25},
        {"n": "Power", "k": 20, "med": {"1D": 0.1, "1W": 0.5, "1M": None}, "adv": 0.5, "b50": 10, "k50": 20},               # no 1M median: no shift
    ]
    stocks = [[f"S{i}", f"Stock {i} Ltd", i % 4, [0.1, 1.0, 2.0], 1] for i in range(8)]
    return {"asof": "2026-11-25", "updated": "2026-11-25T20:00:00+05:30", "live": False, "gaps": [], "universe": 115, "priced": 115, "horizons": hz,
            "industries": [c["n"] for c in clusters], "clusters": clusters, "stocks": stocks, "flow": None,
            "breadth": {"b50": 55, "k50": 83, "ma": 50}}


def build_index(path: Path, watchlist: bool, monkeypatch=None, **over) -> str:
    env = {}
    if watchlist:
        env = ENV_ON
    mp = pytest.MonkeyPatch()
    try:
        for k in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY"):
            mp.delenv(k, raising=False)
        for k, v in env.items():
            mp.setenv(k, v)
        kw = dict(market=market_fixture(), ipos=ipos_fixture(), listings=listings_fixture(), symbols=SYMBOLS,
                  flows={"asof": "2026-11-25", "updated": "x", "days": flow_rows()})
        kw.update(over)
        build_site(state_fixture(), str(path), NOW, force_open=True, **kw)
    finally:
        mp.undo()
    return path.read_text(encoding="utf-8")


# ================================================================================ the gate and the public boundary ===

def test_the_gate_card_for_the_watchlist_is_marked_up_hidden_and_the_payload_says_when_the_page_exists(tmp_path):
    off = build_index(tmp_path / "off.html", False)
    on = build_index(tmp_path / "on.html", True)
    assert '"watchlist":false' in off and '"watchlist":true' in on
    for html in (off, on):
        card = re.search(r'<a class="portal" id="portal-wl"[^>]*>.*?</a>', html, re.S).group(0)
        assert ' hidden' in card.split(">")[0], "hidden until the payload says the page exists, like the navbar link"
        assert 'href="watchlist.html"' in card and "Watchlist Desk" in card and "Team login" not in card
        assert "NSE and BSE equities, indices and commodities" in card
        assert "<svg" in card and card.index("<svg") > card.index('class="go"'), "the only icon is the arrow beside the link, none above the heading"
        for advice in ("buy", "sell", "target", "bullish", "bearish", "recommend"):
            assert advice not in re.sub(r"<[^>]+>", " ", card).lower().split(), advice
    # the four section portals keep their order (Research Desk is third) and the Watchlist card, the fifth, is not one of the section links
    assert re.findall(r'<a class="portal" href="#v=(\w+)"', on) == ["filings", "desk", "research", "sectors"]
    assert [m for m in re.findall(r'<a class="portal"[^>]*>', on)].index(re.search(r'<a class="portal" id="portal-wl"[^>]*>', on).group(0)) == 4


def test_an_open_page_never_learns_the_project_address_or_key_and_runs_one_hashed_script(tmp_path):
    for flag in (False, True):
        html = build_index(tmp_path / f"p{flag}.html", flag)
        low = html.lower()
        for secret in (wb.URL, wb.HOST, wb.PUBLISHABLE, "supabase", "createclient", "signinwithpassword", "sb_publishable", "sb_secret"):
            assert secret.lower() not in low, secret
        code = script_of(html)
        digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        assert csp_script(html) == digest and len(re.findall(r"<script>", html)) == 1
        assert "connect-src 'self'" in html and "default-src 'none'" in html
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "XMLHttpRequest", "sendBeacon", "WebSocket", "import("):
            assert banned not in code, banned
        assert not re.search(r"fetch\(\s*[\"']https?:", code)


def test_the_page_has_no_new_network_call_and_no_class_called_res():
    code = Path(site.TEMPLATE).read_text(encoding="utf-8")
    assert sorted(c.strip() for c in re.findall(r"fetch\(([^,)]*)", code)) == ['"bankers_history.json"', "CFG.url + path", "location.pathname"]
    assert not re.search(r"""class=["'][^"']*\bres\b""", code) and not re.search(r"""el\("[a-z0-9]+",\s*"[^"]*\bres\b""", code)
    for neon in ("#00ff", "#0f0", "#ff00", "neon"):
        assert neon not in code.lower()


# ============================================================================================ python-side helpers ===

def test_subscription_figures_are_kept_exactly_and_everything_else_is_dropped():
    assert site._subscription({"q": 12.5, "n": 8.25, "r": 3.1}) == {"q": 12.5, "n": 8.25, "r": 3.1}
    assert site._subscription({"q": 0, "r": 100000}) == {"q": 0.0, "r": 100000.0}
    hostile = {"q": "<b>1</b>", "n": float("nan"), "r": float("inf")}
    assert site._subscription(hostile) is None
    assert site._subscription({"q": True, "n": -0.01, "r": 100000.01, "x": 5}) is None
    assert site._subscription({"q": "12", "n": None, "r": [1]}) is None
    assert site._subscription(None) is None and site._subscription([1, 2]) is None and site._subscription("5") is None
    assert site._subscription({"q": 2, "t": 3.456, "asof": "2026-12-09"}) == {"q": 2.0, "t": 3.46, "asof": "2026-12-09"}, "the overall total and the day it is from are kept"
    assert site._subscription({"q": 2, "asof": "2026-02-30"}) == {"q": 2.0}, "a day that does not exist is dropped"
    assert site._subscription({"asof": "2026-12-09"}) is None, "a date alone is not a reading"
    assert site._subscription({"q": 1.234567, "n": 2}) == {"q": 1.23, "n": 2.0}, "only the figures a source gave, never a made-up one"


def test_enrich_ipos_drops_dates_that_are_not_real_calendar_days():
    row = {"n": "A Ltd", "st": "open", "o": "2026-12-01", "c": "2026-02-30", "al": "<2026-12-02>", "ls": 20261204, "rf": "2026-12-3", "dc": None, "up": "2026-12-01"}
    got = enrich_ipos([row], [])[0]
    assert {k: got.get(k) for k in ("o", "c", "al", "ls", "rf", "dc", "up")} == {"o": "2026-12-01", "c": None, "al": None, "ls": None, "rf": None, "dc": None, "up": "2026-12-01"}
    assert row["c"] == "2026-02-30", "the caller's row is left as it was"


def test_enrich_ipos_cleans_the_subscription_without_touching_the_input():
    items = [{"n": "A Ltd", "st": "open", "sub": {"q": 3.0, "n": float("nan")}}, {"n": "B Ltd", "st": "open", "sub": {"q": "x"}}, {"n": "C Ltd", "st": "open"}]
    got = enrich_ipos(items, [])
    assert got[0]["sub"] == {"q": 3.0} and "sub" not in got[1] and "sub" not in got[2]
    assert "n" in items[0]["sub"] and math.isnan(items[0]["sub"]["n"]), "the caller's rows are left as they were"


@pytest.mark.parametrize("sector,want", [("Engineering", "Capital Goods"), ("engineering - EPC", "Construction"), ("Engineering - Auto Parts", "Capital Goods"),
                                         ("  STEEL ", "Metals & Mining"), ("Pharmaceutical", "Healthcare"), ("", ""), ("Zzz Unknown Sector", ""), (None, "")])
def test_a_drhp_sector_maps_to_an_nse_industry_only_when_the_match_is_clear(sector, want):
    assert site.industry_of(sector) == want


def test_a_ticker_is_attached_only_for_an_unambiguous_name_that_listed_after_the_first_filing():
    rows = {r["n"]: r for r in build_companies(state_fixture(), SYMBOLS)}
    assert rows["Foodlink F&B Holdings Limited"]["t"] == "FOODLINK"
    assert all("t" not in r for n, r in rows.items() if not n.startswith("Foodlink"))
    assert rows["Fresh Engineering Limited"]["ind"] == "Capital Goods" and "ind" not in rows["Mystery Limited"]
    assert all("t" not in r for r in build_companies(state_fixture(), None)), "no symbol file, no tickers"
    # an older listing that only shares the name is not this company; a name two listed companies share is never guessed
    old = {"seg": {"EQ": {"rows": [{"s": "FOODLINK", "n": "Foodlink F&B Holdings Limited", "ls": "2010-01-01"}]}}}
    assert all("t" not in r for r in build_companies(state_fixture(), old))
    twin = {"seg": {"EQ": {"rows": [{"s": "FOODLINK", "n": "Foodlink F&B Holdings Limited", "ls": "2026-12-03"},
                                    {"s": "FOODLNK", "n": "Foodlink F&B Holdings Ltd", "ls": "2026-12-03"}]}}}
    assert all("t" not in r for r in build_companies(state_fixture(), twin))


def test_above_average_needs_enough_closes_and_never_fills_a_gap():
    rising = [100.0 + i for i in range(60)]
    assert mk.above_average(rising) == 1
    assert mk.above_average(list(reversed(rising))) == 0
    assert mk.above_average([100.0] * 60) == 0, "equal to its average is not above it"
    assert mk.above_average(rising[-44:]) is None and mk.above_average(rising[-45:]) == 1
    assert mk.above_average([None] * 10 + rising[:44]) is None, "44 real closes in the window is too few"
    assert mk.above_average(rising[:-1] + [None]) is None, "no latest close, no answer"
    gappy = rising[:30] + [None] * 5 + rising[35:]
    assert mk.above_average(gappy) == 1 and mk.above_average([]) is None


def test_the_market_build_reports_breadth_per_sector_and_overall():
    def mutate(series, cal):
        for i in range(0, 420, 5):                         # every Financial Services stock closes the last day well above its average
            series[f"STK{i:03d}"][cal[-1]] = 150.0
        for i in range(1, 420, 5):                         # every Healthcare stock closes it well below
            series[f"STK{i:03d}"][cal[-1]] = 60.0
    from test_market import make_market, NOW as MNOW
    uni, series, nifty, cal = make_market(mutate=mutate)
    out = mk.build_market(uni, series, MNOW)
    fin = next(c for c in out["clusters"] if c["n"] == "Financial Services")
    health = next(c for c in out["clusters"] if c["n"] == "Healthcare")
    other = next(c for c in out["clusters"] if c["n"] not in ("Financial Services", "Healthcare"))
    assert (fin["b50"], fin["k50"]) == (100, 84) and (health["b50"], health["k50"]) == (0, 84) and (other["b50"], other["k50"]) == (0, 84)
    assert out["breadth"] == {"b50": 20, "k50": 420, "ma": 50}
    row = next(s for s in out["stocks"] if s[0] == "STK000")
    assert row[4] == 1 and len(row) == 5


# ======================================================================================================= browser ===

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


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    root = tmp_path_factory.mktemp("dash")
    for name, flag in (("on", True), ("off", False)):
        d = root / name
        d.mkdir()
        build_index(d / "index.html", flag)
        (d / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    yield url
    server.shutdown()


@pytest.fixture
def open_page(chrome, origin):
    made = []

    def make(where="on", hash_="", viewport=(1440, 900)):
        ctx = chrome.new_context(viewport={"width": viewport[0], "height": viewport[1]}, timezone_id="Asia/Kolkata", accept_downloads=True)
        made.append(ctx)
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.problems, page.requests = [], []
        page.on("console", lambda m: page.problems.append(m.text) if m.type in ("error", "warning") and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: page.problems.append("PAGEERROR " + str(e)))
        page.on("request", lambda r: page.requests.append((r.method, r.url)))
        page.clock.set_fixed_time(NOW)
        page.goto(f"{origin}/{where}/index.html{hash_}")
        page.wait_for_load_state("load")
        return page

    yield make
    for c in made:
        c.close()


def open_gate(page):
    """The landing mark is clicked to open the section cards; the cards then ease in."""
    page.click("#logo3d")
    page.wait_for_selector("#gate.opened")
    page.wait_for_timeout(1400)


def no_overflow(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")


def shoot(page, name):
    import os
    folder = os.environ.get("WL_SHOTS")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(folder) / f"{name}.png"), full_page=False)


def nums(text: str) -> list[float]:
    return [float(x.replace(",", "").replace("−", "-")) for x in re.findall(r"[−+-]?\d[\d,]*\.?\d*", text)]


# ----- the gate

@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_the_gate_shows_five_aligned_cards_when_the_watchlist_exists(open_page, viewport):
    page = open_page("on", "", viewport)
    open_gate(page)
    cards = page.locator("#portals a.portal")
    assert cards.count() == 5 and page.locator("#portal-wl").is_visible()
    assert "n5" in page.get_attribute("#portals", "class")
    boxes = [cards.nth(i).bounding_box() for i in range(5)]
    assert all(b and b["width"] > 100 and b["height"] > 60 for b in boxes)
    if viewport[0] > 820:
        assert max(b["y"] for b in boxes) - min(b["y"] for b in boxes) < 2, "five across on a wide screen"
        assert max(b["height"] for b in boxes) - min(b["height"] for b in boxes) < 2, "same height"
    else:
        assert len({round(b["x"]) for b in boxes}) == 1 and len({round(b["width"]) for b in boxes}) == 1, "a single aligned column on a phone"
        assert all(b["x"] >= 0 and b["x"] + b["width"] <= viewport[0] for b in boxes)
    assert no_overflow(page)
    link = page.locator("#portal-wl")
    assert link.get_attribute("href") == "watchlist.html" and "Watchlist Desk" in link.inner_text() and "Team login" not in link.inner_text()
    shoot(page, f"gate-5-cards-{viewport[0]}")
    link.click()                                       # an ordinary link: it leaves the page instead of opening a section
    page.wait_for_url("**/watchlist.html")
    assert page.problems == []


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_the_five_gate_cards_share_one_title_line_and_one_solid_top_bar(open_page, viewport):
    page = open_page("on", "", viewport)
    open_gate(page)
    rows = page.evaluate("""() => [...document.querySelectorAll('#portals a.portal')].map(a => {
      const cs = getComputedStyle(a), bar = getComputedStyle(a, '::before'), pn = a.querySelector('.pn'), r = a.getBoundingClientRect();
      return { title: pn.getBoundingClientRect().top - r.top, titleY: pn.getBoundingClientRect().top, first: a.firstElementChild.className,
               pad: cs.padding, radius: cs.borderRadius, border: cs.borderTopStyle + ' ' + cs.borderTopWidth, bg: cs.backgroundImage,
               barH: bar.height, barImg: bar.backgroundImage, barRadius: bar.borderRadius, barOpacity: bar.opacity,
               font: getComputedStyle(pn).font, go: a.querySelector('.go').getBoundingClientRect().bottom - r.top, h: r.height };
    })""")
    assert len(rows) == 5
    assert all(r["first"] == "pn" for r in rows), "the heading is the first thing in every card: no badge row"
    assert max(r["title"] for r in rows) - min(r["title"] for r in rows) < 0.5, "titles sit the same distance below every card top"
    if viewport[0] > 820:
        assert max(r["titleY"] for r in rows) - min(r["titleY"] for r in rows) < 1, "one baseline across the five cards"
    for key in ("pad", "radius", "border", "bg", "barH", "barImg", "barRadius", "barOpacity", "font"):
        assert len({r[key] for r in rows}) == 1, (key, [r[key] for r in rows])
    assert rows[0]["barH"] == "3px" and rows[0]["barImg"] == "none" and rows[0]["barOpacity"] == "1", "a plain solid bar, no dashes, no fade"
    assert max(r["go"] for r in rows) - min(r["go"] for r in rows) < 1.5 or viewport[0] <= 820, "the link row sits at the same height in each card"
    colours = page.evaluate("[...document.querySelectorAll('#portals a.portal')].map(a => getComputedStyle(a, '::before').backgroundColor.match(/\\d+/g).slice(0, 3).map(Number))")
    lum = [sum(c) for c in colours]
    assert lum[4] >= min(lum[:4]), "the Watchlist bar is at least as visible as the faintest of the other four (a #044f48 bar disappears on the card)"
    assert "Team login" not in page.inner_text("#portals") and page.locator("#portals svg").count() == 5, "only the five link arrows"
    shoot(page, f"gate-unified-{viewport[0]}")


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844), (360, 780), (320, 700)])
def test_watchlist_is_the_fifth_item_of_the_one_nav_pill_with_no_padlock(open_page, viewport):
    page = open_page("on", "#v=filings", viewport)
    link, pill = page.locator("#wl-link"), page.locator(".seg-nav")
    assert link.is_visible() and link.locator("svg").count() == 0 and link.locator("i").count() == 1
    assert page.locator(".wl-tab").count() == 0 and page.locator("#bar svg").count() <= 1, "no padlock in the bar (the share icon is the only one allowed)"
    names = page.evaluate("[...document.querySelectorAll('.seg-nav > .seg-tabs > button, .seg-nav > a')].map(e => e.innerText.trim())")
    assert names == (["Filings", "IPO Desk", "Research Desk", "Sector Outlook", "Watchlist"] if viewport[0] > 1180 else ["Filings", "IPO Desk", "Research", "Sectors", "Watchlist"])
    pb, lb, tb = pill.bounding_box(), link.bounding_box(), page.locator("#tab-sectors").bounding_box()
    assert pb["x"] <= lb["x"] and lb["x"] + lb["width"] <= pb["x"] + pb["width"] + 0.5, "inside the pill, not beside it"
    assert pb["y"] <= lb["y"] and lb["y"] + lb["height"] <= pb["y"] + pb["height"] + 0.5
    assert abs(lb["y"] - tb["y"]) < 1 and abs(lb["height"] - tb["height"]) < 1, "same height and line as the three tabs"
    assert lb["x"] >= tb["x"] + tb["width"] - 0.5 and lb["x"] - (tb["x"] + tb["width"]) < 8, "right after Sector Outlook with the tabs' own 2px gap"
    same = page.evaluate("""() => { const f = e => { const c = getComputedStyle(e); return [c.fontFamily, c.fontSize, c.fontWeight, c.lineHeight, c.color, c.borderTopWidth, c.borderRadius, c.backgroundColor].join('|'); };
      return [f(document.querySelector('#tab-desk')), f(document.querySelector('#wl-link'))]; }""")
    assert same[0] == same[1], "typography, colour, no border of its own, the same rounded shape"
    page.locator("#wl-link").hover()
    page.wait_for_timeout(350)                          # the colour eases over .15s
    link_hover = page.evaluate("getComputedStyle(document.querySelector('#wl-link')).color")
    page.locator("#tab-desk").hover()
    page.wait_for_timeout(350)
    assert link_hover == page.evaluate("getComputedStyle(document.querySelector('#tab-desk')).color"), "the tabs' own hover colour"
    assert link_hover != same[1].split("|")[4], "and it does change on hover"
    assert page.evaluate("(() => { const n = document.querySelector('.seg-nav'); return n.scrollWidth <= n.clientWidth })()"), "all five fit whole inside the pill"
    assert no_overflow(page)
    assert page.locator("#bar .bar-right #signout").count() == 1 and page.locator("#bar .bar-right #fresh").is_visible()
    shoot(page, f"filings-nav-{viewport[0]}")
    assert page.problems == []


def test_the_nav_pill_link_stays_hidden_when_there_is_no_watchlist_page(open_page):
    page = open_page("off", "#v=filings", (1440, 900))
    assert page.locator("#wl-link").is_hidden() and page.locator(".seg-nav a:visible").count() == 0
    assert page.locator(".seg-nav button").count() == 4


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_the_gate_keeps_four_cards_when_there_is_no_watchlist(open_page, viewport):
    page = open_page("off", "", viewport)
    open_gate(page)
    assert page.locator("#portals a.portal:visible").count() == 4 and not page.locator("#portal-wl").is_visible()
    assert "n5" not in page.get_attribute("#portals", "class")
    assert no_overflow(page)
    shoot(page, f"gate-4-cards-{viewport[0]}")


def test_the_gate_section_cards_still_open_their_page(open_page):
    page = open_page("on")
    open_gate(page)
    page.locator('#portals a[data-v="desk"]').click()
    assert page.evaluate("location.hash").endswith("v=desk") and page.locator("#v-desk").is_visible()
    assert page.problems == []


# ----- filings

def test_filings_triage_chips_new_badge_and_deep_links(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#triage button")
    labels = page.eval_on_selector_all("#triage button", "els => els.map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
    assert [re.sub(r"\s*\d+$", "", l) for l in labels] == ["All Filings", "Fresh 72h", "RHP / Price Band", "SME Only", "Mainboard Only"]
    assert page.locator("#triage").evaluate("el => el.compareDocumentPosition(document.querySelector('#tbl')) & Node.DOCUMENT_POSITION_FOLLOWING") > 0
    rows = lambda: page.eval_on_selector_all("#tbl tbody tr", "els => els.map(e => e.querySelector('td').textContent.trim())")
    assert len(rows()) == 5, "the last 90 days: the August and 2024 filings are older than that"
    page.click('#triage button:has-text("Fresh 72h")')
    assert sorted(r.split("\n")[0].strip()[:24] for r in rows()) == ["Fresh Engineering Limite", "Fresh Pharma SME Limited"]
    page.click('#triage button:has-text("SME Only")')
    assert len(rows()) == 1 and "Fresh Pharma" in rows()[0]
    page.click('#triage button:has-text("Mainboard Only")')
    assert len(rows()) == 4 and not any("Fresh Pharma" in r for r in rows())
    page.click('#triage button:has-text("RHP / Price Band")')
    assert len(rows()) == 2 and any("Rhp Steel" in r for r in rows()) and any("Foodlink" in r for r in rows())
    page.click('#triage button:has-text("All Filings")')
    assert len(rows()) == 5
    # the badge marks the filings of the last three days and no others
    badges = page.eval_on_selector_all("#tbl .new", "els => els.map(e => e.closest('tr').querySelector('td').textContent)")
    assert len(badges) == 2 and all("Fresh" in b for b in badges)
    # a ticker we know gets the quiet hand-off; nobody else does
    links = page.eval_on_selector_all("#tbl a.wl-go", "els => els.map(e => [e.getAttribute('href'), e.closest('tr').querySelector('td').textContent.trim()])")
    assert len(links) == 1 and links[0][0] == "watchlist.html#t=FOODLINK" and "Foodlink" in links[0][1]
    assert page.problems == []


def test_lead_manager_filings_carry_the_same_quiet_watchlist_link(open_page):
    page = open_page("on", "#v=filings&m=bankers&bn=Axis%20Capital")
    page.wait_for_selector("section.panel table.dt tbody tr")
    rows = page.eval_on_selector_all("section.panel table.dt tbody tr", "els => els.map(e => e.querySelector('td').textContent.trim())")
    assert any("Foodlink" in r for r in rows)
    links = page.eval_on_selector_all("section.panel table.dt a.wl-go", "els => els.map(e => [e.getAttribute('href'), e.closest('tr').querySelector('td').textContent])")
    assert len(links) == 1 and links[0][0] == "watchlist.html#t=FOODLINK" and "Foodlink" in links[0][1], "only the listed company, only when its ticker is known"
    assert page.problems == []


def test_the_filings_rail_shows_the_12_week_pace_and_the_capital_split(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#vel-body .vc")
    bars = page.locator("#vel-body .vc")
    assert bars.count() == 12
    label = page.get_attribute("#vel-body .vel", "aria-label")
    totals = [int(x) for x in re.findall(r"\d+", label.split("weeks:")[1])]
    assert len(totals) == 12 and sum(totals) == 5 and totals[-2:] == [2, 2], "five filings fall in the last 12 weeks; the August and 2024 ones do not"
    cap = page.inner_text("#cap-body")
    assert "Mainboard 1 issue" in cap and "₹120.5 Cr" in cap and "SME 0 issues" in cap and "4 with no stated size left out" in cap
    assert "lakh" not in cap.lower() and "thousand" not in cap.lower()
    assert no_overflow(page)
    assert page.problems == []


def test_the_filings_page_fits_a_phone(open_page):
    page = open_page("on", "#v=filings", (390, 844))
    page.wait_for_selector("#triage button")
    assert no_overflow(page)
    box = page.locator("#triage").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 391
    shoot(page, "filings-390")
    page.set_viewport_size({"width": 1440, "height": 900})
    shoot(page, "filings-1440")


def test_a_hostile_hash_for_the_new_filter_falls_back_to_all(open_page):
    page = open_page("on", "#v=filings&ch=%3Cscript%3E")
    page.wait_for_selector("#triage button")
    assert page.locator('#triage button[aria-pressed="true"]').inner_text().startswith("All Filings")
    assert page.problems == []


# ----- IPO desk

def test_the_demand_bar_shows_only_real_figures_and_never_on_upcoming_cards(open_page):
    page = open_page("on", "#v=desk")
    page.wait_for_selector("#d-body .card")
    cards = page.locator("#d-body .card")
    by = {cards.nth(i).locator("h3").inner_text(): cards.nth(i) for i in range(cards.count())}
    alpha = by["Alpha Open Ltd"]
    assert alpha.locator(".sub").count() == 1
    assert alpha.locator(".sub-r").all_inner_texts() == ["QIB\n\n12.50x", "NII\n\n8.25x", "Retail\n\n3.10x"] or \
        [re.sub(r"\s+", " ", t) for t in alpha.locator(".sub-r").all_inner_texts()] == ["QIB 12.50x", "NII 8.25x", "Retail 3.10x"]
    widths = alpha.locator(".sub-r i").evaluate_all("els => els.map(e => parseFloat(e.style.width))")
    assert widths[0] == pytest.approx(100.0) and widths[1] == pytest.approx(8.25 / 12.5 * 100) and widths[2] == pytest.approx(3.1 / 12.5 * 100)
    assert "Grey market premium" in alpha.inner_text() and "10.53%" in alpha.inner_text()
    assert "Overall 9.10x, as of 1 Dec" in alpha.locator(".sub").inner_text()
    assert by["Bravo Hostile Ltd"].locator(".sub").count() == 0, "text, a negative and a huge value are all refused"
    assert "img" not in page.inner_html("#d-body").lower().replace("<img", "<img", 0) or page.locator("#d-body img").count() == 0
    assert by["Charlie Upcoming Ltd"].locator(".sub").count() == 0, "an issue that has not opened has nothing to show"
    closed = by["Delta, Closed; Ltd"]
    assert "No premium quoted" in closed.locator(".gmp").inner_text() and "0.00%" not in closed.locator(".gmp").inner_text(), "a zero premium is said in words"
    assert "Overall" not in closed.locator(".sub").inner_text() and "as of" not in closed.locator(".sub").inner_text(), "no total or day is shown when the source gave none"
    assert [re.sub(r"\s+", " ", t) for t in closed.locator(".sub-r").all_inner_texts()] == ["QIB 1.50x", "Retail 2.25x"] and "Only QIB and Retail" in closed.inner_text()
    assert page.problems == []


def test_add_dates_downloads_a_calendar_file_without_any_request(open_page, tmp_path):
    page = open_page("on", "#v=desk")
    page.wait_for_selector("#d-body .card")
    before = len(page.requests)
    card = page.locator("#d-body .card", has_text="Alpha Open Ltd")
    with page.expect_download() as dl:
        card.get_by_role("button", name="Add dates (.ics)").click()
    d = dl.value
    path = tmp_path / d.suggested_filename
    d.save_as(str(path))
    raw = path.read_bytes().decode("utf-8")
    assert d.suggested_filename.endswith(".ics") and "alpha" in d.suggested_filename.lower()
    assert raw.startswith("BEGIN:VCALENDAR\r\n") and raw.endswith("END:VCALENDAR\r\n") and "\n" not in raw.replace("\r\n", "")
    assert raw.count("BEGIN:VEVENT") == 4 == raw.count("END:VEVENT")
    for want in ("DTSTART;VALUE=DATE:20261124", "DTSTART;VALUE=DATE:20261127", "DTSTART;VALUE=DATE:20261202", "DTSTART;VALUE=DATE:20261204",
                 "DTEND;VALUE=DATE:20261125", "UID:", "DTSTAMP:", "VERSION:2.0", "PRODID:"):
        assert want in raw, want
    assert "Alpha Open Ltd" in raw and "opens" in raw.lower() and "allotment" in raw.lower() and "listing" in raw.lower()
    assert all(len(line.encode("utf-8")) <= 75 for line in raw.split("\r\n")), "folded at 75 bytes"
    assert len(page.requests) == before, "building the file makes no network request"
    assert page.problems == []
    # no button on a closed issue, one on the open and upcoming ones
    assert page.locator("#d-body .card", has_text="Delta").get_by_role("button", name="Add dates (.ics)").count() == 0
    assert page.locator("#d-body .card", has_text="Charlie").get_by_role("button", name="Add dates (.ics)").count() == 1


def test_the_calendar_agenda_exports_the_dates_it_lists(open_page, tmp_path):
    page = open_page("on", "#v=desk")
    page.wait_for_selector("#d-cal .cal-ics")
    before = len(page.requests)
    with page.expect_download() as dl:
        page.click("#d-cal .cal-ics")
    path = tmp_path / "agenda.ics"
    dl.value.save_as(str(path))
    raw = path.read_bytes().decode("utf-8")
    assert raw.startswith("BEGIN:VCALENDAR\r\n") and raw.split("\r\n").count("BEGIN:VEVENT") >= 4
    assert "DTSTART;VALUE=DATE:20261127" in raw and "Alpha Open Ltd IPO closes" in raw.replace("\r\n ", "")
    assert dl.value.suggested_filename == "nuvont-ipo-dates-agenda.ics" and len(page.requests) == before
    assert page.problems == []


def test_calendar_file_text_is_escaped_and_cannot_inject_lines(open_page, tmp_path):
    page = open_page("on", "#v=desk")
    page.wait_for_selector("#d-body .card")
    card = page.locator("#d-body .card", has_text="Evil, Co")
    with page.expect_download() as dl:
        card.get_by_role("button", name="Add dates (.ics)").click()
    path = tmp_path / "evil.ics"
    dl.value.save_as(str(path))
    raw = path.read_bytes().decode("utf-8")
    assert raw.split("\r\n").count("BEGIN:VEVENT") == 1, "the one real date; an impossible day, a tagged string and a number never reach the page"
    assert "DTSTART;VALUE=DATE:20261202" in raw and "2026-02" not in raw and "20261204" not in raw
    assert "SUMMARY:Evil\\, Co\\; Ltd BEGIN:VEVENT ATTACH:http://x IPO opens" in raw.replace("\r\n ", ""), "commas and semicolons escaped, line breaks flattened"
    assert not re.search(r"(^|\r\n)(BEGIN:VEVENT\r\nATTACH|ATTACH:)", raw)
    assert all(len(line.encode("utf-8")) <= 75 for line in raw.split("\r\n"))
    assert re.fullmatch(r"nuvont-ipo-dates-[a-z0-9-]*\.ics", dl.value.suggested_filename), "the file name cannot carry anything but letters, digits and dashes"


def test_new_listings_cards_compare_three_points_and_hand_off_after_five_sessions(open_page):
    page = open_page("on", "#v=desk")
    page.wait_for_selector("#d-body .card")
    page.click("#d-mode-list")
    page.wait_for_selector(".dm")
    cards = page.locator("article.card", has_text="Echo Completed")
    echo = cards.first
    rows = [re.sub(r"\s+", " ", t) for t in echo.locator(".dm-r").all_inner_texts()]
    assert len(rows) == 3
    assert rows[0].startswith("Issue price") and "₹100" in rows[0]
    assert rows[1].startswith("Last GMP estimate") and "₹108" in rows[1] and "+8.0%" in rows[1], "issue price plus the quoted premium of ₹8"
    assert rows[2].startswith("Day-1 open") and "₹110" in rows[2] and "+10.0%" in rows[2]
    fox = page.locator("article.card", has_text="Foxtrot Active").first
    fox_rows = [re.sub(r"\s+", " ", t) for t in fox.locator(".dm-r").all_inner_texts()]
    assert len(fox_rows) == 3 and fox_rows[2].startswith("Latest close") and "₹201.5" in fox_rows[2], "before Day 1 is captured the third point is the latest close"
    assert page.locator("article.card", has_text="Golf Bare").first.locator(".dm").count() == 0, "fewer than two real points: no marker"
    handoffs = page.eval_on_selector_all("article.card a.wl-go", "els => els.map(e => [e.getAttribute('href'), e.closest('article').querySelector('h3').textContent])")
    assert handoffs == [["watchlist.html#t=ECHO", "Echo Completed"]], "only a listing that completed its five sessions, and only when the page exists"
    shoot(page, "desk-listings-1440")
    assert page.problems == []


def test_there_is_no_watchlist_hand_off_when_the_page_is_not_built(open_page):
    page = open_page("off", "#v=desk")
    page.wait_for_selector("#d-body .card")
    assert page.locator("a.wl-go").count() == 0
    page.goto(page.url.replace("#v=desk", "#v=filings"))
    page.wait_for_selector("#tbl tbody tr")
    assert page.locator("a.wl-go").count() == 0


def test_the_issues_page_fits_a_phone(open_page):
    page = open_page("on", "#v=desk", (390, 844))
    page.wait_for_selector("#d-body .card")
    assert no_overflow(page)
    for sel in (".duo", ".sub", ".dm"):
        for box in page.locator(f"#d-body {sel}").evaluate_all("els => els.map(e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; })"):
            assert box[0] >= 0 and box[1] <= 391, sel
    shoot(page, "desk-issues-390")


# ----- sector outlook

def test_flow_windows_add_up_1_5_and_20_sessions_and_mark_where_dii_covered_fii_selling(open_page):
    page = open_page("on", "#v=sectors")
    page.wait_for_selector("#in-win .win-c")
    rows = flow_rows()
    cards = page.locator("#in-win .win-c")
    assert cards.count() == 3
    for idx, w in enumerate((1, 5, 20)):
        fn, dn = sum(r["fn"] for r in rows[-w:]), sum(r["dn"] for r in rows[-w:])
        text = cards.nth(idx).inner_text()
        got = nums(re.sub(r"\d+ [A-Z][a-z]{2}( to \d+ [A-Z][a-z]{2})?", "", text.split("\n", 1)[1]))
        assert got[0] == pytest.approx(round(fn), abs=0.6) and got[1] == pytest.approx(round(dn), abs=0.6), (w, text)
    last = rows[-20:]
    full = sum(1 for r in last if r["fn"] < 0 and r["dn"] >= -r["fn"])
    part = sum(1 for r in last if r["fn"] < 0 and 0 < r["dn"] < -r["fn"])
    assert page.locator("#in-win .win-s i.f").count() == full > 0 and page.locator("#in-win .win-s i.p").count() == part > 0
    assert page.locator("#in-win .win-s i").count() == 20
    assert "covered in %d, partly in %d" % (full, part) in page.inner_text("#in-win")
    text = page.inner_text("#in-win").lower()
    assert not re.search(r"\b(bullish|bearish|buy|sell|target|recommend\w*)\b", text), text
    assert no_overflow(page)
    assert page.problems == []


def test_a_short_flow_history_shows_its_gap_instead_of_a_total(chrome, origin, tmp_path):
    root = tmp_path / "short"
    root.mkdir()
    build_index(root / "index.html", True, flows={"asof": "2026-11-25", "updated": "x", "days": flow_rows()[-7:]})
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#in-win .win-c")
        cards = page.locator("#in-win .win-c")
        assert "–" not in cards.nth(0).inner_text() and "–" not in cards.nth(1).inner_text()
        twenty = cards.nth(2).inner_text()
        assert "–" in twenty and "7 of 20 sessions saved" in twenty
        assert page.locator("#in-win .win-s i").count() == 20 and page.locator("#in-win .win-s i.x").count() == 13, "twenty slots, the thirteen not saved yet left empty"
        ctx.close()
    finally:
        server.shutdown()


def test_sector_tiles_show_breadth_the_1w_vs_1m_shift_and_the_active_drhp_badge(open_page):
    page = open_page("on", "#v=sectors")
    page.wait_for_selector("#sx-tiles .tile")
    tiles = {}
    for i in range(page.locator("#sx-tiles .tile").count()):
        t = page.locator("#sx-tiles .tile").nth(i)
        tiles[t.locator(".n").inner_text()] = t
    cap, health, metals, power = (tiles[n] for n in ("Capital Goods", "Healthcare", "Metals & Mining", "Power"))
    assert "62% above 50-DMA" in cap.inner_text() and "1W +4.0% vs 1M +2.5% (+1.5 pp)" in cap.inner_text()
    assert "above 50-DMA" not in health.inner_text(), "no 50-day figure for that sector: nothing is shown instead of a guess"
    assert "1W −1.0% vs 1M +3.0% (−4.0 pp)" in health.inner_text()
    assert "48% above 50-DMA" in metals.inner_text() and "(−3.0 pp)" in metals.inner_text()
    assert "1W" not in power.inner_text() and "10% above 50-DMA" in power.inner_text(), "no 1M median for that sector, so no shift line"
    assert [cap.locator(".dr").inner_text(), health.locator(".dr").inner_text(), metals.locator(".dr").inner_text()] == ["1 active DRHP"] * 3
    assert power.locator(".dr").count() == 0
    for t in (cap, health, metals):
        r, d, m = (t.locator(sel).first.bounding_box() for sel in (".r", ".dr", ".m"))
        assert d["x"] >= r["x"] + r["width"] - 1 and d["y"] + d["height"] <= m["y"] + 2, "the badge shares the return row and never covers a text line"
        tb = t.bounding_box()
        assert d["x"] + d["width"] <= tb["x"] + tb["width"] and all(c["x"] + c["width"] <= tb["x"] + tb["width"] + 1 for c in (m,))
    sub = page.inner_text("#tl-sub")
    assert "55% of the 83 stocks" in sub and "50-day average" in sub
    assert "4 draft prospectuses still active" in sub and "3 sit on a tile" in sub and "1 has a sector with no matching NSE industry" in sub
    assert "(Zzz Unknown Sector 1)" in sub, "the sector words that keep a draft off the tiles are named, so the gap can be closed"
    assert "Rhp Steel" not in sub
    assert no_overflow(page)
    assert page.problems == []


def test_the_tiles_say_breadth_is_pending_when_the_market_file_predates_it(chrome, tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    old = market_fixture()
    old.pop("breadth")
    for c in old["clusters"]:
        c.pop("b50"), c.pop("k50")
    build_index(root / "index.html", True, market=old)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.problems = []
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#sx-tiles .tile")
        assert "appears after the next market update" in page.inner_text("#tl-sub")
        assert "50-DMA" not in page.inner_text("#sx-tiles") and page.locator("#sx-tiles .tile").count() == 4
        assert page.problems == []
        ctx.close()
    finally:
        server.shutdown()


def test_sector_outlook_says_which_day_each_block_belongs_to(open_page):
    page = open_page("on", "#v=sectors")
    page.wait_for_selector("#sx-tiles .tile")
    line = page.inner_text("#sx-dates")
    assert "Stock prices close of 25 Nov 2026" in line and "FII / DII session of" in line
    assert "incomplete" not in line and "left out" not in line, "no warning when the feed is complete"
    assert page.problems == []


def test_a_gap_in_the_price_history_and_left_out_stocks_are_said_on_the_page(chrome, tmp_path):
    root = tmp_path / "gap"
    root.mkdir()
    m = market_fixture()
    m["gaps"] = ["2026-11-24"]
    m["dropped"] = {"no_data": 0, "stale": 0, "short": 1, "outlier": ["AAA", "BBB"]}
    build_index(root / "index.html", True, market=m)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.problems = []
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#sx-tiles .tile")
        line = page.inner_text("#sx-dates")
        assert "Price history for 24 Nov 2026 is incomplete" in line and "official end-of-day file" in line
        assert "3 stocks left out of the sector medians" in line
        assert "AAA" not in line and "BBB" not in line, "counts only, never tickers"
        assert page.problems == []
        ctx.close()
    finally:
        server.shutdown()


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_the_sector_page_fits_both_screens(open_page, viewport):
    page = open_page("on", "#v=sectors", viewport)
    page.wait_for_selector("#sx-tiles .tile")
    assert no_overflow(page)
    for sel in ("#sx-tiles .tile", "#in-win .win-c"):
        for l, r in page.locator(sel).evaluate_all("els => els.map(e => { const b = e.getBoundingClientRect(); return [b.left, b.right]; })"):
            assert l >= -1 and r <= viewport[0] + 1, sel
    for tile in page.locator("#sx-tiles .tile").all():
        tb = tile.bounding_box()
        for part in tile.locator(".dr, .r, .m, .n").all():
            b = part.bounding_box()
            assert b["x"] >= tb["x"] - 0.5 and b["x"] + b["width"] <= tb["x"] + tb["width"] + 0.5, (viewport, tile.locator(".n").inner_text())
    shoot(page, f"sectors-{viewport[0]}")
    page.locator("#in-win").scroll_into_view_if_needed()
    shoot(page, f"sectors-flows-{viewport[0]}")


def test_tile_text_from_hostile_names_stays_text(chrome, tmp_path):
    mkt = market_fixture()
    mkt["clusters"][0]["n"] = "<img src=x onerror=window.__pwn=1>"
    mkt["industries"][0] = mkt["clusters"][0]["n"]
    root = tmp_path / "evil"
    root.mkdir()
    build_index(root / "index.html", True, market=mkt)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#sx-tiles .tile")
        time.sleep(0.2)
        assert page.evaluate("window.__pwn") is None and page.locator("#sx-tiles img").count() == 0
        ctx.close()
    finally:
        server.shutdown()


def _open_with_health(chrome, tmp_path, health, name):
    """The Filings page built as usual, with its health list swapped for the one given (the page only reads DATA.health)."""
    root = tmp_path / name
    root.mkdir()
    html = build_index(root / "index.html", True)
    swapped = re.sub(r'"health":\[.*?\],"market"', '"health":' + json.dumps(health, separators=(",", ":")) + ',"market"', html, count=1, flags=re.S)
    assert swapped != html or health == json.loads(re.search(r'"health":(\[.*?\]),"market"', html, re.S).group(1))
    (root / "index.html").write_text(swapped, encoding="utf-8")
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
    page = ctx.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.clock.set_fixed_time(NOW)
    page.goto(url + "/index.html#v=filings")
    page.wait_for_selector("#src .pill")
    return page, ctx, server


def test_a_feed_silent_for_two_days_is_said_at_the_top_of_filings_with_its_last_good_day(chrome, tmp_path):
    health = [{"name": "SEBI", "ok": True, "last_ok": "2026-11-25", "days": 0},
              {"name": "IPO Platform", "ok": False, "last_ok": "2026-11-20", "days": 5},
              {"name": "Chittorgarh", "ok": False, "last_ok": "2026-11-25", "days": 1}]
    page, ctx, server = _open_with_health(chrome, tmp_path, health, "late")
    try:
        assert page.is_visible("#feed-alert")
        text = " ".join(page.inner_text("#feed-alert").split())
        assert "IPO Platform has not answered since 20 Nov 2026 (5 days)" in text
        assert "SEBI" not in text and "Chittorgarh" not in text, "a feed that answered, or has been quiet for a day, is not in the banner"
        assert page.evaluate("document.querySelector('#feed-alert').getBoundingClientRect().top") < page.evaluate("document.querySelector('main').getBoundingClientRect().top")
        assert page.problems == []
    finally:
        ctx.close()
        server.shutdown()


def test_the_feed_banner_stays_hidden_while_every_feed_is_answering_or_only_just_missed(chrome, tmp_path):
    health = [{"name": "SEBI", "ok": True, "last_ok": "2026-11-25", "days": 0}, {"name": "IPO Platform", "ok": False, "last_ok": "2026-11-24", "days": 1}]
    page, ctx, server = _open_with_health(chrome, tmp_path, health, "fine")
    try:
        assert not page.is_visible("#feed-alert")
    finally:
        ctx.close()
        server.shutdown()


def test_the_filing_tiles_give_a_weekly_pace_against_the_usual_pace_and_never_a_percentage_change(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#kpis .kpi")
    tiles = {page.locator("#kpis .kpi").nth(i).locator(".k").inner_text(): page.locator("#kpis .kpi").nth(i).locator(".d").inner_text() for i in range(page.locator("#kpis .kpi").count())}
    filed, addenda = tiles["Companies filed"], tiles["Addendums and refilings"]
    for text in (filed, addenda):
        assert "%" not in text and "▲" not in text and "▼" not in text and "vs previous" not in text and "up from" not in text, text
        assert re.fullmatch(r"\d+(\.\d)? a week, (busier than usual|quieter than usual|in line with usual|none lately) \(usual \d+(\.\d)? a week\)", text), text
    # the fixture's 90 days hold five companies (5 / 90 x 7 = 0.4 a week); the 12 weeks before them hold one (1 / 12 = 0.1 a week)
    assert filed == "0.4 a week, busier than usual (usual 0.1 a week)"
    assert page.problems == []


def test_the_filing_tiles_say_all_time_for_every_window_and_give_only_the_pace_when_history_is_thin(open_page):
    page = open_page("on", "#v=filings&r=all")
    page.wait_for_selector("#kpis .kpi")
    assert page.locator("#kpis .kpi").first.locator(".d").inner_text() == "All time"
    page = open_page("on", "#v=filings&r=7")
    page.wait_for_selector("#kpis .kpi")
    text = page.locator("#kpis .kpi").first.locator(".d").inner_text()
    assert re.fullmatch(r"\d+(\.\d)? a week, (busier than usual|quieter than usual|in line with usual|none lately) \(usual \d+(\.\d)? a week\)", text), text


def test_a_draft_whose_company_has_since_listed_is_no_longer_counted_as_active(chrome, tmp_path):
    root = tmp_path / "listed"
    root.mkdir()
    symbols = {"fetched": "2026-11-26", "seg": {"EQ": {"rows": [{"s": "FOODLINK", "n": "Foodlink F&B Holdings Limited", "ls": "2026-12-03"},
                                                                {"s": "FRESHENG", "n": "Fresh Engineering Limited", "ls": "2026-12-03"}]}}}
    build_index(root / "index.html", True, symbols=symbols)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#sx-tiles .tile")
        sub = page.inner_text("#tl-sub")
        assert "3 draft prospectuses still active" in sub and "2 sit on a tile" in sub, sub
        cap = page.locator("#sx-tiles .tile", has_text="Capital Goods")
        assert cap.locator(".dr").count() == 0, "the one engineering draft has listed, so the tile no longer carries an active DRHP"
        ctx.close()
    finally:
        server.shutdown()


def test_the_sector_match_report_counts_what_sits_on_a_tile_and_names_what_does_not():
    rows = [{"n": "A Ltd", "st": ["filed"], "d": "2026-11-01", "ind": "Capital Goods", "sec": "Engineering"},
            {"n": "B Ltd", "st": ["filed", "approved"], "d": "2026-10-01", "ind": "", "sec": "Paper and Stationery"},
            {"n": "C Ltd", "st": ["filed"], "d": "2026-10-01", "ind": "", "sec": ""},
            {"n": "D Ltd", "st": ["filed", "rhp"], "d": "2026-11-01", "ind": "", "sec": "Rhp Sector"},
            {"n": "E Ltd", "st": ["filed"], "d": "2024-01-01", "ind": "", "sec": "Ancient"},
            {"n": "F Ltd", "st": ["filed"], "d": "2026-11-01", "ind": "", "sec": "Listed", "t": "FFF"}]
    assert site.sector_match_report(rows, "2026-12-09") == {"active_drhps": 3, "on_a_tile": 1, "unmatched": 2,
                                                            "top_unmatched": {"Paper and Stationery": 1, "no sector stated": 1}}
    assert site.sector_match_report([], "not a date") == {"active_drhps": 0, "on_a_tile": 0, "unmatched": 0, "top_unmatched": {}}


@pytest.mark.parametrize("sector,want", [("Agro", "FMCG"), ("Agro - Sugar", "FMCG"), ("Plastic and Polymer", "Capital Goods"), ("Glass", "Construction Materials"),
                                         ("Corporate Solutions", "Services"), ("Data Centre", "Information Technology"), ("Recycling - Metal", "Metals & Mining"),
                                         ("Paper and Stationery", "")])
def test_the_sectors_that_used_to_fall_off_the_tiles_now_map_where_the_match_is_clear(sector, want):
    assert site.industry_of(sector) == want


def test_an_industry_with_fewer_than_three_stocks_is_not_drawn_as_a_tile_and_the_page_says_so(chrome, tmp_path):
    mk = market_fixture()
    mk["clusters"].append({"n": "Diversified", "k": 1, "med": {"1D": 9.0, "1W": 9.0, "1M": 9.0}, "adv": 1.0, "b50": 100, "k50": 1})
    mk["clusters"].append({"n": "Textiles", "k": 2, "med": {"1D": -8.0, "1W": -8.0, "1M": -8.0}, "adv": 0.0, "b50": 0, "k50": 2})
    mk["industries"] = [c["n"] for c in mk["clusters"]]
    root = tmp_path / "thin"
    root.mkdir()
    build_index(root / "index.html", True, market=mk)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=sectors")
        page.wait_for_selector("#sx-tiles .tile")
        names = page.locator("#sx-tiles .tile").all_inner_texts()
        assert not any("Diversified" in n or "Textiles" in n for n in names), "a one or two stock industry is a stock's move, not a sector's"
        assert page.locator("#sx-tiles .tile", has_text="Capital Goods").count() == 1
        sub = page.inner_text("#tl-sub")
        assert "Diversified (1 stock)" in sub and "Textiles (2 stocks)" in sub and "left off the tiles" in sub and "fewer than 3 stocks" in sub, sub
        ctx.close()
    finally:
        server.shutdown()


def test_a_lead_manager_list_the_source_cut_short_ends_in_plus_n_more_on_filings_the_desk_and_the_shared_message(chrome, tmp_path):
    seen = {"acme ltd|drhp_filed": entry("Acme Limited", "drhp_filed", filed_on="2026-11-24", first_seen="2026-11-24T10:00:00+05:30",
                                         info={"sector": "Engineering", "bankers": "Axis Capital, ICICI Securities +3 more"}),
            "full ltd|drhp_filed": entry("Full Limited", "drhp_filed", filed_on="2026-11-23", first_seen="2026-11-23T10:00:00+05:30",
                                         info={"sector": "Engineering", "bankers": "Beeline Capital"})}
    root = tmp_path / "more"
    root.mkdir()
    ipos = ipos_fixture()
    ipos["items"] = [dict(i, n="Acme Limited", bk=[]) if idx == 0 else i for idx, i in enumerate(ipos["items"])]
    mp = pytest.MonkeyPatch()
    try:
        for k in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY"):
            mp.delenv(k, raising=False)
        build_site({"seen": seen}, str(root / "index.html"), NOW, force_open=True, market=market_fixture(), ipos=ipos, listings=listings_fixture(),
                   symbols=SYMBOLS, flows={"asof": "2026-11-25", "updated": "x", "days": flow_rows()})
    finally:
        mp.undo()
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=filings")
        page.wait_for_selector("#tb tr")
        acme = page.locator("#tb tr", has_text="Acme Limited")
        assert acme.locator("td.bks .lm").all_inner_texts() == ["Axis Capital", "ICICI Securities"]
        assert acme.locator("td.bks .lm-more").inner_text() == "+3 more"
        assert "not spelled out" in acme.locator("td.bks .lm-more").get_attribute("title")
        assert page.locator("#tb tr", has_text="Full Limited").locator(".lm-more").count() == 0, "a complete list claims nothing hidden"
        page.goto(url + "/index.html#v=desk")
        page.wait_for_selector("#v-desk .meta", state="attached")
        lines = page.locator("#v-desk .meta").all_text_contents()
        assert any("Axis Capital, ICICI Securities +3 more" in t for t in lines), "the borrowed list keeps its '+3 more' on the IPO Desk card"
        ctx.close()
    finally:
        server.shutdown()


def test_on_a_phone_every_view_fits_the_screen_and_the_controls_are_big_enough_to_tap(chrome, tmp_path):
    root = tmp_path / "phone"
    root.mkdir()
    build_index(root / "index.html", True)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2, is_mobile=True, has_touch=True, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        page.clock.set_fixed_time(NOW)
        for view in ("filings", "desk", "sectors"):
            page.goto(f"{url}/index.html#v={view}")
            page.wait_for_timeout(500)
            assert page.evaluate("document.documentElement.scrollWidth") <= 393, view + " scrolls sideways on a phone"
            small = page.evaluate(
                """() => [...document.querySelectorAll("button, a[href], select, input")].filter(e => {
                  const b = e.getBoundingClientRect(), cs = getComputedStyle(e);
                  return cs.display !== "none" && cs.visibility !== "hidden" && b.width > 0 && b.height > 0 && b.height < 32 && !e.closest("[hidden]") && !e.closest(".sr");
                }).map(e => e.tagName.toLowerCase() + "." + (typeof e.className === "string" ? e.className : "") + " " + Math.round(e.getBoundingClientRect().height))""")
            assert small == [], f"{view}: controls under 32px tall on a touch screen: {small}"
        ctx.close()
    finally:
        server.shutdown()
