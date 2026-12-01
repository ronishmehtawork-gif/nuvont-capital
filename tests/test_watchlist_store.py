"""The Supabase client and the polite HTTP layer of the Team Watchlist workers."""
from __future__ import annotations

import pytest
import requests

from radar import watchlist_net as wn
from radar import watchlist_store as ws
from tests.watchlist_fakes import FakeResp, FakeSupabase, FakeWeb

URL = "https://abcdefghijklmnop.supabase.co"
KEY = "sb_secret_SENTINEL0123456789abcdef"


def store(answers=None, **kw):
    s = FakeSupabase(answers)
    return ws.Store(URL, KEY, session=s, sleep=lambda _x: None, **kw), s


# ------------------------------------------------------------------------------------------ identity and keys ----

def test_requests_use_the_dedicated_user_agent_and_the_apikey_header_only():
    st, fake = store()
    st.select("stocks", {"select": "ticker"})
    h = fake.calls[0]["headers"]
    assert h["User-Agent"] == "NuvontWatchlistSync/1.0"
    assert "mozilla" not in h["User-Agent"].lower()
    assert h["apikey"] == KEY
    assert not any(k.lower() == "authorization" for k in h), "a secret key is never sent as a Bearer token"


def test_the_scraper_user_agent_is_never_the_database_user_agent():
    from radar.http import USER_AGENT as scraper
    assert ws.USER_AGENT != scraper and "Mozilla" in scraper and "Mozilla" not in ws.USER_AGENT


def test_every_kind_of_request_carries_the_same_identity():
    st, fake = store()
    st.select("stocks")
    st.upsert("stocks", [{"ticker": "AAA"}], "ticker")
    st.delete("news_items", {"published_at": "lt.2026-01-01"})
    st.rpc("is_admin", {})
    assert len(fake.calls) == 4
    for c in fake.calls:
        assert c["headers"]["User-Agent"] == "NuvontWatchlistSync/1.0" and c["headers"]["apikey"] == KEY
        assert c["url"].startswith(URL + "/rest/v1/")


@pytest.mark.parametrize("url,key,why", [
    ("http://abcdefghijklmnop.supabase.co", KEY, "SUPABASE_URL"),
    ("https://example.com", KEY, "SUPABASE_URL"),
    ("https://abcdefghijklmnop.supabase.co/rest/v1", KEY, "SUPABASE_URL"),
    ("https://evil.supabase.co.attacker.io", KEY, "SUPABASE_URL"),
    (URL, "sb_publishable_abcdefghijklmnopqrstuv", "publishable"),
    (URL, "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def", "legacy"),
    (URL, "service_role_key_here", "not a secret key"),
    (URL, "sb_secret_short", "not a secret key"),
])
def test_bad_settings_are_refused_without_echoing_them(url, key, why):
    with pytest.raises(ws.StoreConfigError) as e:
        ws.Store(url, key)
    assert why in str(e.value)
    assert key not in str(e.value) and (url not in str(e.value) or url == "")


def test_from_env_is_a_clean_no_op_when_unset_and_strict_when_set():
    assert ws.Store.from_env({}) is None
    assert ws.Store.from_env({"SUPABASE_URL": URL}) is None
    assert ws.Store.from_env({"SUPABASE_SECRET_KEY": KEY}) is None
    assert ws.Store.from_env({"SUPABASE_URL": "  ", "SUPABASE_SECRET_KEY": KEY}) is None
    assert isinstance(ws.Store.from_env({"SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": KEY}), ws.Store)
    with pytest.raises(ws.StoreConfigError):
        ws.Store.from_env({"SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": "nope"})


def test_the_key_never_appears_in_repr_or_errors(capsys):
    st, _ = store([FakeResp(400, '{"code":"23505","message":"duplicate key value violates unique constraint","details":"Key (ticker)=(WATCHED) already exists."}')])
    assert KEY not in repr(st) and KEY not in str(st) and "SENTINEL" not in repr(st)
    with pytest.raises(ws.StoreError) as e:
        st.upsert("stocks", [{"ticker": "WATCHED"}], "ticker")
    text = str(e.value)
    assert "400" in text and "23505" in text
    assert "WATCHED" not in text and "duplicate" not in text and KEY not in text
    out = capsys.readouterr()
    assert KEY not in out.out + out.err


def test_the_scraper_client_refuses_to_talk_to_supabase():
    with pytest.raises(ValueError):
        wn.Net(FakeWeb()).get(URL + "/rest/v1/stocks")
    with pytest.raises(ValueError):
        wn.Net(FakeWeb()).get("https://x.supabase.co/anything")


# ------------------------------------------------------------------------------------------------ requests ----

def test_select_pages_until_a_short_page():
    page = FakeResp(200, "[" + ",".join('{"i":%d}' % i for i in range(ws.PAGE)) + "]")
    st, fake = store([page, FakeResp(200, '[{"i":1}]')])
    assert len(st.select("stocks", {"select": "i"})) == ws.PAGE + 1
    assert [c["params"]["offset"] for c in fake.calls] == [0, ws.PAGE]


def test_select_in_chunks_and_quotes():
    st, fake = store()
    st.select_in("stocks", "ticker", [f"T{i}" for i in range(250)] + ["A&B", "WEIRD,ONE"], params={"select": "ticker"})
    assert len(fake.calls) == 3
    assert fake.calls[0]["params"]["ticker"].startswith("in.(") and "A&B" in fake.calls[0]["params"]["ticker"]
    assert '"WEIRD,ONE"' in "".join(c["params"]["ticker"] for c in fake.calls)


def test_upsert_groups_by_columns_and_chunks_and_never_writes_null_for_a_missing_column():
    st, fake = store()
    rows = [{"ticker": "A", "ltp": 1}, {"ticker": "B"}, {"ticker": "C", "ltp": 3}] + [{"ticker": f"X{i}", "ltp": i} for i in range(ws.CHUNK)]
    assert st.upsert("stocks", rows, "ticker") == len(rows)
    bodies = [(c["params"]["columns"], len(c["body"])) for c in fake.calls]
    assert ("ticker", 1) in bodies and sum(n for cols, n in bodies if cols == "ltp,ticker") == ws.CHUNK + 2
    assert all(n <= ws.CHUNK for _c, n in bodies)
    assert all(c["params"]["on_conflict"] == "ticker" for c in fake.calls)
    assert all(c["headers"]["Prefer"] == "resolution=merge-duplicates,return=minimal" for c in fake.calls)


def test_ignore_duplicates_for_filings():
    st, fake = store()
    st.upsert("announcements", [{"source_hash": "x"}], "source_hash", ignore_duplicates=True)
    assert fake.calls[0]["headers"]["Prefer"] == "resolution=ignore-duplicates,return=minimal"


def test_delete_needs_a_filter():
    st, fake = store()
    with pytest.raises(ValueError):
        st.delete("news_items", {})
    assert not fake.calls


def test_retries_a_busy_server_then_succeeds_and_gives_up_cleanly():
    st, fake = store([FakeResp(503, "busy"), requests.ConnectionError("boom"), FakeResp(200, "[]")])
    assert st.select("stocks") == [] and len(fake.calls) == 3
    st2, fake2 = store([FakeResp(503, "busy")] * 3)
    with pytest.raises(ws.StoreError) as e:
        st2.select("stocks")
    assert e.value.status == 503 and len(fake2.calls) == 3


def test_a_refusal_is_not_retried():
    st, fake = store([FakeResp(401, '{"message":"Invalid API key","hint":"secret"}')])
    with pytest.raises(ws.StoreError) as e:
        st.select("stocks")
    assert e.value.status == 401 and len(fake.calls) == 1 and "secret" not in str(e.value)


# ------------------------------------------------------------------------------------------------- the web ----

def test_each_host_is_paced_and_a_refusal_closes_that_host_for_the_run():
    clock = [0.0]
    naps: list[float] = []

    def sleep(x):
        naps.append(x)
        clock[0] += x

    web = FakeWeb({"screener.in/company/A": FakeResp(200, "ok", "text/html"), "screener.in/company/B": FakeResp(429, "slow down", "text/html"),
                   "example.org": FakeResp(200, "fine", "text/html")})
    net = wn.Net(web, sleep=sleep, clock=lambda: clock[0])
    assert net.get("https://www.screener.in/company/A/", gap=4).ok
    assert net.get("https://www.screener.in/company/A/", gap=4).ok and naps and abs(naps[-1] - 4) < 1e-6
    r = net.get("https://www.screener.in/company/B/", gap=4)
    assert r.status == 429 and not r.ok
    n = len(web.calls)
    skipped = net.get("https://www.screener.in/company/A/", gap=4)
    assert skipped.status is None and "refused" in skipped.error and len(web.calls) == n, "no request after a refusal"
    assert net.get("https://example.org/", gap=0).ok, "another host is unaffected"
    assert "screener.in" in net.summary() and "429x1" in net.summary()


def test_a_server_error_is_retried_once_and_an_oversize_answer_is_dropped():
    web = FakeWeb({"flaky.example": [FakeResp(500, "x"), FakeResp(200, "back", "text/plain")], "big.example": FakeResp(200, "z" * 50)})
    net = wn.Net(web, sleep=lambda _x: None, max_bytes=20)
    assert net.get("https://flaky.example/").text == "back"
    big = net.get("https://big.example/")
    assert not big.ok and "large" in big.error


def test_a_network_error_never_raises():
    class Boom(FakeWeb):
        def get(self, *a, **k):
            raise requests.ConnectTimeout("t")
    r = wn.Net(Boom(), sleep=lambda _x: None).get("https://anything.example/")
    assert r.status is None and r.error == "ConnectTimeout"
