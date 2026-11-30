"""The merchant banker track record: reading IPO Platform's banker pages, keeping one record per IPO, fetching politely, and
merging with the IPO Desk without ever letting weaker data replace stronger data."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from radar import bankers
from radar import bankers_history as bh
from radar.http import FetchResult

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 30, 21, 7, tzinfo=IST)
TODAY = "2026-11-30"

# The real markup and data of https://www.ipoplatform.com/merchant-banker/batlivala-karani-securities-india-private-limited/119
# (three mainboard IPOs), trimmed to the two parts the reader uses. Note the published listing-gain column ("lg"): for
# Heranba and Neogen it repeats the listing price instead of a percentage.
BATLIVALA = r'''<html><head><title>Batlivala and Karani - Merchant Banker for IPOs</title></head><body>
<div class="mbd-hero-body"><h1 class="mbd-hero-title">Batlivala &amp; Karani Securities India Private Limited</h1>
<ul class="mbd-hero-meta"> <li><i class="fas fa-chart-line"></i> Total IPOs: <b>3</b></li> <li><i class="fas fa-rupee-sign"></i> Fund Raised: <b>2,757.59 Cr.</b></li> <li><i class="fas fa-building"></i> Incorporation Year : <b>1998</b></li> </ul></div>
<script id="mbd-data" type="application/json">
        {"sme":[],"mainboard":[{"n":"Travel Food Services Limited","u":"https:\/\/www.ipoplatform.com\/ipo\/travel-food-services-limited\/3883","y":"2025-07-10","sz":2000,"pe":"37.89","op":1100,"lp":1125,"lg":"2.27","sub":"3.03","sec":"Hotels and Resorts - QSR","city":"Mumbai","ex":"MainBoard","mig":"No","cmp":1108.1,"fv1":1,"fv2":1,"cat":"Very Large (>50 Cr)","pec":"Very High (30-50)","type":"mainboard"},{"n":"Heranba Industries Limited","u":"https:\/\/www.ipoplatform.com\/ipo\/heranba-industries-ipo\/3154","y":"2021-03-05","sz":625.24,"pe":"18.91","op":627,"lp":812.25,"lg":"812.25","sub":"83.29","sec":"Chemical - Pesticides","city":"Valsad","ex":"MainBoard","mig":"No","cmp":145.29,"fv1":10,"fv2":10,"cat":"Very Large (>50 Cr)","pec":"Average (10-20)","type":"mainboard"},{"n":"Neogen Chemicals Limited","u":"https:\/\/www.ipoplatform.com\/ipo\/neogen-chemicals-ipo\/3188","y":"2019-05-08","sz":132.35,"pe":"31.00","op":215,"lp":263.55,"lg":"263.55","sub":"41.07","sec":"Chemical - Speciality","city":"Mumbai","ex":"MainBoard","mig":"No","cmp":2870.9,"fv1":10,"fv2":10,"cat":"Very Large (>50 Cr)","pec":"Very High (30-50)","type":"mainboard"}]}
    </script></body></html>'''


def url(bid, slug="x"):
    return f"https://www.ipoplatform.com/merchant-banker/{slug}/{bid}"


def raw(iid, name="Co", y="2025-01-10", sz=100.0, op=100, lp=110, cmp=120, sub="5.00", fv=(10, 10), sec="Engineering", ex="MainBoard"):
    return {"n": name, "u": f"https:\\/\\/www.ipoplatform.com\\/ipo\\/{name.lower().replace(' ', '-')}\\/{iid}".replace("\\/", "/"),
            "y": y, "sz": sz, "op": op, "lp": lp, "lg": "0.00", "sub": sub, "sec": sec, "ex": ex, "cmp": cmp, "fv1": fv[0], "fv2": fv[1]}


def page(main=(), sme=(), count=None, funds=None):
    rows = list(main) + list(sme)
    count = len(rows) if count is None else count
    funds = round(sum(r["sz"] for r in rows), 2) if funds is None else funds
    data = json.dumps({"sme": list(sme), "mainboard": list(main)}).replace("/", "\\/")
    return (f'<ul class="mbd-hero-meta"><li>Total IPOs: <b>{count}</b></li><li>Fund Raised: <b>{funds:,.2f} Cr.</b></li></ul>'
            f'<script id="mbd-data" type="application/json">{data}</script>')


class FakeSite:
    """Answers banker page requests from a dict {url: html or (status, '')}; remembers what was asked, in order."""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, name, address):
        self.asked.append(address)
        got = self.pages.get(address, (404, ""))
        if isinstance(got, tuple):
            return FetchResult(False, got[0], got[1], f"HTTP {got[0]}")
        return FetchResult(True, 200, got, "")


def tables(*rows):
    """A saved IPO Platform directory: rows are (segment, name, url, ipos, funds_in_crores)."""
    out = {"mb": {"S": {"rows": []}, "M": {"rows": []}}}
    for seg, name, address, i, r in rows:
        out["mb"][seg]["rows"].append({"n": name, "u": address, "i": i, "r": r, "a": 0, "g": 0, "x": 0, "c": ""})
    return out


def run(tmp_path, site, directories_raw, limit=40, now=NOW, pauses=None):
    d = tmp_path / "dirs.json"
    d.write_text(json.dumps(directories_raw))
    return bh.refresh(site, str(tmp_path / "h.json"), str(d), now, limit=limit, pause=3.0, sleep=(pauses.append if pauses is not None else lambda s: None))


# ---------------------------------------------------------------------------------------------------------- reading a page


def test_a_real_banker_page_is_read_and_agrees_with_its_own_header():
    got = bh.parse_page(BATLIVALA)
    assert got["count"] == 3 and got["funds"] == 2757.59 and bh.check(got) == ""
    assert sorted(got["deals"]) == ["3154", "3188", "3883"]
    heranba = got["deals"]["3154"]
    assert heranba == {"n": "Heranba Industries Limited", "sg": "M", "y": "2021-03-05", "sz": 625.24, "op": 627.0, "lp": 812.25,
                       "cmp": 145.29, "sub": 83.29, "sec": "Chemical - Pesticides", "ex": "MainBoard", "fc": 1}


def test_the_published_listing_gain_column_is_never_kept():
    got = bh.parse_page(BATLIVALA)
    assert all("lg" not in d for d in got["deals"].values())


def test_zeros_and_blanks_mean_not_published():
    p = bh.parse_page(page(main=[raw(1, "Old Co", sub="0.00", cmp=0, lp=None), raw(2, "Other Co", sub=None, fv=(10, 2))]))
    old, other = p["deals"]["1"], p["deals"]["2"]
    assert "sub" not in old and "cmp" not in old and "lp" not in old
    assert "sub" not in other and other["fc"] == 0  # a changed face value: the CMP no longer compares with the issue price


def test_a_page_without_deal_data_or_with_broken_data_is_refused():
    for html in ("<html><body>nothing</body></html>", '<script id="mbd-data" type="application/json">{oops</script>',
                 '<script id="mbd-data" type="application/json">[1,2]</script>', '<script id="mbd-data" type="application/json">{"sme":5}</script>'):
        with pytest.raises(bh.HistoryError):
            bh.parse_page(html)


def test_a_page_that_disagrees_with_its_header_is_not_trusted():
    assert "4" in bh.check(bh.parse_page(page(main=[raw(1)], count=4)))                  # header says four deals, three found
    assert "Cr" in bh.check(bh.parse_page(page(main=[raw(1, sz=100.0)], funds=250.0)))   # funds do not add up
    assert "header" in bh.check(bh.parse_page('<script id="mbd-data" type="application/json">{"sme":[],"mainboard":[]}</script>'))
    bad = raw(3)
    bad["u"] = "https://example.com/ipo/x/3"
    assert "unusable" in bh.check(bh.parse_page(page(main=[raw(1), bad], count=2)))


def test_a_missing_issue_size_cannot_hide_a_wrong_total():
    ok = bh.parse_page(page(main=[raw(1, sz=100.0), raw(2, sz=None)], funds=150.0))
    assert bh.check(ok) == ""                                                          # the total can still be at most the header's
    assert bh.check(bh.parse_page(page(main=[raw(1, sz=100.0), raw(2, sz=None)], funds=50.0))) != ""


def test_the_same_ipo_twice_on_one_page_is_one_deal_and_flagged():
    got = bh.parse_page(page(main=[raw(1, "Dup Co"), raw(1, "Dup Co")], count=2))
    assert list(got["deals"]) == ["1"] and got["skipped"] == 1 and bh.check(got)


# ------------------------------------------------------------------------------------------------ one record per IPO


def store_with(*, banks, deals=None):
    st = bh.empty()
    for bid, key, name, fetched in banks:
        st["banks"][bid] = {"n": name, "u": url(bid), "k": key, "cn": name, "exp": 5, "expr": 1.0, "fetched": fetched, "fexp": 5}
    st["deals"].update(deals or {})
    return st


def test_an_ipo_two_bankers_managed_is_stored_once_with_both(tmp_path):
    st = store_with(banks=[("1", "alpha", "Alpha", ""), ("2", "beta", "Beta", "")])
    shared = raw(10, "Shared Co")
    bh.ingest(st, "1", bh.parse_page(page(main=[shared, raw(11, "Alpha Only")])), "2026-11-30")
    bh.ingest(st, "2", bh.parse_page(page(main=[shared])), "2026-11-30")
    assert sorted(st["deals"]) == ["10", "11"] and st["deals"]["10"]["bk"] == ["1", "2"] and st["deals"]["11"]["bk"] == ["1"]


def test_reading_a_banker_again_replaces_its_list_and_keeps_the_others(tmp_path):
    st = store_with(banks=[("1", "alpha", "Alpha", ""), ("2", "beta", "Beta", "")])
    bh.ingest(st, "1", bh.parse_page(page(main=[raw(10, "Shared Co"), raw(11, "Alpha Only")])), "2026-11-01")
    bh.ingest(st, "2", bh.parse_page(page(main=[raw(10, "Shared Co")])), "2026-11-01")
    bh.ingest(st, "1", bh.parse_page(page(main=[raw(10, "Shared Co", cmp=130)])), "2026-11-30")
    assert "11" not in st["deals"]                                          # no longer on its only banker's page
    assert st["deals"]["10"]["bk"] == ["1", "2"] and st["deals"]["10"]["cmp"] == 130 and st["deals"]["10"]["cd"] == "2026-11-30"
    bh.ingest(st, "1", bh.parse_page(page(main=[])), "2026-12-01")
    bh.ingest(st, "2", bh.parse_page(page(main=[])), "2026-12-01")
    assert st["deals"] == {}


def test_the_saved_file_round_trips_and_a_quiet_run_does_not_rewrite_it(tmp_path):
    st = store_with(banks=[("1", "alpha", "Alpha", "2026-11-30")])
    bh.ingest(st, "1", bh.parse_page(BATLIVALA), "2026-11-30")
    path = str(tmp_path / "h.json")
    assert bh.save(path, st) is True
    assert bh.load(path) == json.loads(json.dumps(st))
    assert bh.save(path, st) is False                                        # same bytes: nothing written, no commit
    text = (tmp_path / "h.json").read_text()
    assert text.count("\n") > 4 and text.endswith("}\n")                      # one line per banker and per deal
    (tmp_path / "bad.json").write_text("{not json")
    assert bh.load(str(tmp_path / "bad.json")) is None and bh.load(str(tmp_path / "missing.json")) is None


# ------------------------------------------------------------------------------------------------- fetching politely


def two_banks():
    return tables(("S", "Alpha Advisors Limited", url(1, "alpha"), 2, 60.0), ("M", "Beta Capital Limited", url(2, "beta"), 1, 30.0),
                  ("M", "Alpha Advisors Limited", url(1, "alpha"), 1, 30.0))


def site_for_two():
    return FakeSite({url(1, "alpha"): page(main=[raw(10, "Main Co", sz=30.0)], sme=[raw(11, "Sme One", sz=20.0), raw(12, "Sme Two", sz=40.0)]),
                     url(2, "beta"): page(main=[raw(10, "Main Co", sz=30.0)])})


def test_the_first_run_reads_every_page_once_and_registers_each_banker(tmp_path):
    site, pauses = site_for_two(), []
    info = run(tmp_path, site, two_banks(), pauses=pauses)
    assert info["ok"] and info["tried"] == 2 and info["saved"] == 2 and info["complete"] == 2 and info["pending"] == 0
    assert site.asked == [url(1, "alpha"), url(2, "beta")]                    # the banker with more IPOs first; a firm in both tables is one page
    assert pauses == [3.0]                                                     # a pause between pages, none before the first
    st = bh.load(str(tmp_path / "h.json"))
    assert sorted(st["deals"]) == ["10", "11", "12"] and st["deals"]["10"]["bk"] == ["1", "2"] and st["banks"]["1"]["exp"] == 3


def test_a_quiet_day_asks_for_nothing(tmp_path):
    run(tmp_path, site_for_two(), two_banks())
    again = FakeSite({})
    info = run(tmp_path, again, two_banks(), now=NOW + timedelta(days=1))
    assert again.asked == [] and info["tried"] == 0 and info["ok"]


def test_a_changed_published_count_brings_that_banker_back_and_a_month_brings_back_the_rest(tmp_path):
    run(tmp_path, site_for_two(), two_banks())
    grown = tables(("S", "Alpha Advisors Limited", url(1, "alpha"), 2, 60.0), ("M", "Beta Capital Limited", url(2, "beta"), 2, 80.0),
                   ("M", "Alpha Advisors Limited", url(1, "alpha"), 1, 30.0))
    site = FakeSite({url(2, "beta"): page(main=[raw(10, "Main Co", sz=30.0), raw(13, "New Co", sz=50.0)])})
    run(tmp_path, site, grown, now=NOW + timedelta(days=1))
    assert site.asked == [url(2, "beta")]
    site = site_for_two()
    run(tmp_path, site, grown, now=NOW + timedelta(days=bh.REFETCH_DAYS + 1))
    assert sorted(site.asked) == [url(1, "alpha"), url(2, "beta")]


def test_each_run_takes_a_few_pages_and_the_next_run_carries_on(tmp_path):
    rows = [("M", f"Bank {c} Limited", url(i, f"bank-{c}"), 10 - i, 10.0) for i, c in enumerate("abcde", start=1)]
    pages = {url(i, f"bank-{c}"): page(main=[raw(100 + i, f"Co {c}", sz=10.0)]) for i, c in enumerate("abcde", start=1)}
    site = FakeSite(pages)
    first = run(tmp_path, site, tables(*rows), limit=2)
    assert first["tried"] == 2 and first["pending"] == 3 and first["queued"] == 5
    second = run(tmp_path, site, tables(*rows), limit=2, now=NOW + timedelta(days=1))
    third = run(tmp_path, site, tables(*rows), limit=2, now=NOW + timedelta(days=2))
    assert len(set(site.asked)) == 5 and len(site.asked) == 5               # nothing read twice
    assert second["pending"] == 1 and third["pending"] == 0 and third["complete"] == 5


def test_a_refusal_ends_the_run_at_once_and_is_never_retried(tmp_path):
    site = FakeSite({url(1, "alpha"): (429, ""), url(2, "beta"): page(main=[raw(10)])})
    info = run(tmp_path, site, two_banks())
    assert info["blocked"] and not info["ok"] and "429" in info["note"] and info["tried"] == 1 and site.asked == [url(1, "alpha")]
    st = bh.load(str(tmp_path / "h.json"))
    assert st["banks"]["1"].get("fail", 0) == 0                                # a refusal is not that banker's fault
    assert not run(tmp_path, FakeSite({url(1, "alpha"): (403, "")}), two_banks(), now=NOW + timedelta(days=1))["ok"]


def test_a_page_that_fails_its_check_keeps_the_last_good_copy_and_backs_off(tmp_path):
    run(tmp_path, site_for_two(), two_banks())
    before = bh.load(str(tmp_path / "h.json"))
    grown = tables(("S", "Alpha Advisors Limited", url(1, "alpha"), 9, 60.0), ("M", "Beta Capital Limited", url(2, "beta"), 1, 30.0),
                   ("M", "Alpha Advisors Limited", url(1, "alpha"), 1, 30.0))
    broken = FakeSite({url(1, "alpha"): page(main=[raw(10, "Main Co")], count=9)})
    info = run(tmp_path, broken, grown, now=NOW + timedelta(days=1))
    after = bh.load(str(tmp_path / "h.json"))
    assert not info["ok"] and info["failed"] == 1 and "says 9" in info["note"]
    assert after["deals"] == before["deals"] and after["banks"]["1"]["fetched"] == before["banks"]["1"]["fetched"]
    assert after["banks"]["1"]["fail"] == 1 and after["banks"]["1"]["fexp"] == 3 != after["banks"]["1"]["exp"]  # still counted as changed, so it is tried again
    same_day = FakeSite({})
    run(tmp_path, same_day, grown, now=NOW + timedelta(days=1, hours=1))
    next_day = FakeSite({url(1, "alpha"): page(main=[raw(10, "Main Co")], sme=[raw(11, "Sme One", sz=20.0), raw(12, "Sme Two", sz=40.0)], count=3, funds=90.0)})
    run(tmp_path, next_day, grown, now=NOW + timedelta(days=2))
    assert next_day.asked == [url(1, "alpha")]                                       # tried again the next day, and this time it checks out
    assert same_day.asked == []                                                      # not again the same day


def test_pages_that_keep_failing_are_tried_less_and_less_often(tmp_path):
    st = store_with(banks=[("1", "alpha", "Alpha", "")])
    st["banks"]["1"].update({"fail": 3, "tried": "2026-11-28"})
    assert bh.queue(st, date(2026, 11, 30)) == []                                # 3 failures: wait 4 days
    assert bh.queue(st, date(2026, 12, 2)) == ["1"]
    st["banks"]["1"].update({"fail": 9})
    assert bh.queue(st, date(2026, 12, 10)) == [] and bh.queue(st, date(2026, 12, 12)) == ["1"]  # never longer than two weeks


def test_five_failures_in_a_row_end_the_run(tmp_path):
    rows = [("M", f"Bank {i} Limited", url(i, f"b{i}"), 9 - i, 1.0) for i in range(1, 8)]
    site = FakeSite({})
    info = run(tmp_path, site, tables(*rows))
    assert info["tried"] == 5 and info["failed"] == 5 and not info["ok"] and "in a row" in info["note"]


def test_no_directory_yet_is_reported_not_crashed(tmp_path):
    info = bh.refresh(FakeSite({}), str(tmp_path / "h.json"), str(tmp_path / "none.json"), NOW)
    assert not info["ok"] and "not been fetched" in info["note"]


def test_a_cut_off_run_keeps_the_pages_it_finished(tmp_path, monkeypatch):
    rows = [("M", f"Bank {i} Limited", url(i, f"b{i}"), 20 - i, 10.0) for i in range(1, 8)]
    pages = {url(i, f"b{i}"): page(main=[raw(100 + i, f"Co {i}", sz=10.0)]) for i in range(1, 8)}
    calls = []

    class Dies(FakeSite):
        def get(self, name, address):
            calls.append(address)
            if len(calls) == 7:
                raise KeyboardInterrupt
            return super().get(name, address)

    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, Dies(pages), tables(*rows))
    st = bh.load(str(tmp_path / "h.json"))
    assert st and len([b for b in st["banks"].values() if b.get("fetched")]) == 5     # saved at the checkpoint after page five


# ---------------------------------------------------------------------------------------- meeting the IPO Desk record


def deal_store(**over):
    st = store_with(banks=[("1", "alpha", "Alpha", TODAY), ("2", "beta", "Beta", TODAY)])
    h = {"n": "Mahanadi Coalfields Limited", "sg": "M", "y": "2026-11-27", "sz": 8981.12, "op": 136.0, "lp": 133.0, "cmp": 140.0,
         "cd": "2026-11-20", "fc": 1, "sec": "Minerals", "bk": ["1", "2"]}
    h.update(over)
    st["deals"]["4797"] = h
    return st


def desk(**over):
    r = {"n": "Mahanadi Coalfields", "sg": "M", "bk": ["Alpha", "Gamma"], "sz": 8981.0, "ip": 136.0, "ls": "2026-11-27", "o": "2026-11-19",
         "lp": 134.0, "lps": "nse", "cp": 132.5, "cpd": "2026-11-27", "src": "desk"}
    r.update(over)
    return {"since": "2026-11-26", "ipos": [r]}


def one(deals, **match):
    (d,) = [d for d in deals if all(d[k] == v for k, v in match.items())] if match else deals
    return d


def test_the_desk_issue_and_the_history_deal_are_one_record_found_by_name_and_date():
    deals = bh.merge(deal_store(), desk())
    assert len(deals) == 1
    d = deals[0]
    assert d["id"] == "4797" and d["desk"] == 1 and d["o"] == "2026-11-19" and d["bk"] == ["alpha", "beta", "gamma"]


def test_the_same_name_a_year_apart_is_a_different_ipo():
    deals = bh.merge(deal_store(y="2025-05-02"), desk())
    assert len(deals) == 2 and sorted(d["desk"] for d in deals) == [0, 1]


def test_nse_verified_prices_beat_ipo_platform_and_ipo_platform_beats_a_first_feed_price():
    d = bh.merge(deal_store(), desk())[0]
    assert (d["lp"], d["lps"]) == (134.0, "nse")                              # NSE's official Day-1 open, not IPO Platform's 133
    d = bh.merge(deal_store(), desk(lps="feed"))[0]
    assert (d["lp"], d["lps"]) == (133.0, "pub")                              # a first-seen feed price never replaces a published one
    d = bh.merge(deal_store(lp=None), desk(lps="feed"))[0]
    assert (d["lp"], d["lps"]) == (134.0, "feed")                             # but it fills a gap
    d = bh.merge(deal_store(lp=None), desk(lp=None, lps=None))[0]
    assert d["lp"] is None and d["lps"] == ""                                 # nothing is made up


def test_a_hand_typed_seed_row_is_never_replaced():
    d = bh.merge(deal_store(), desk(lp=130.0, lps="seed", ip=135.5, sz=9000.0, seeded=["ip", "lp", "sz"], src="seed"))[0]
    assert (d["lp"], d["lps"], d["ip"], d["sz"]) == (130.0, "seed", 135.5, 9000.0)
    d = bh.merge(deal_store(), desk())[0]
    assert (d["ip"], d["sz"]) == (136.0, 8981.12)                             # without a seed, the published figures lead


def test_the_newer_current_price_wins_and_says_where_it_came_from():
    d = bh.merge(deal_store(), desk())[0]
    assert (d["cp"], d["cps"], d["cpd"]) == (132.5, "nse", "2026-11-27")      # NSE's close of the 27th is newer than the 20th
    d = bh.merge(deal_store(cd="2026-11-30"), desk())[0]
    assert (d["cp"], d["cps"], d["cpd"]) == (140.0, "pub", "2026-11-30")      # IPO Platform's is newer
    d = bh.merge(deal_store(), desk(cp=150.0, cpd="", seeded=["cp"]))[0]
    assert (d["cp"], d["cps"]) == (150.0, "seed")


def test_a_desk_issue_not_yet_in_the_history_is_still_listed_without_a_listing_price():
    deals = bh.merge(bh.empty(), {"ipos": [{"n": "Upcoming Ltd", "sg": "S", "bk": ["Alpha"], "sz": 55.0, "ip": 100.0, "o": "2026-12-03"}]})
    (d,) = deals
    assert d["id"] == "" and d["desk"] == 1 and d["lp"] is None and d["ls"] == "" and d["sz"] == 55.0 and d["bk"] == ["alpha"]


def test_an_open_issue_matches_a_history_deal_only_if_it_listed_within_a_month():
    deals = bh.merge(deal_store(y="2026-12-02"), desk(ls=None, lp=None, lps=None))
    assert len(deals) == 1
    deals = bh.merge(deal_store(y="2027-02-01"), desk(ls=None, lp=None, lps=None))
    assert len(deals) == 2


# ------------------------------------------------------------------------------------------------ the league table


def axis_store():
    """Two pages that clean to one firm (Axis Capital 116 and Axis Bank 115) sharing an IPO, and one separate banker."""
    st = store_with(banks=[("116", "axiscapital", "Axis Capital", TODAY), ("115", "axiscapital", "Axis Capital", TODAY),
                           ("9", "solo", "Solo Advisors", TODAY)])
    parsed = {"116": [raw(1, "Shared", sz=1000.0, op=100, lp=120, sub="10.00"), raw(2, "Cap Only", sz=500.0, op=200, lp=190, sub="0.00")],
              "115": [raw(1, "Shared", sz=1000.0, op=100, lp=120, sub="10.00"), raw(3, "Bank Only", sz=50.0, op=50, lp=50, sub="2.00")],
              "9": [raw(4, "Small Co", sz=20.0, op=10, lp=15, sub="30.00", ex="NSE EMERGE")]}
    for bid, rows in parsed.items():
        sme = [r for r in rows if r["ex"] != "MainBoard"]
        bh.ingest(st, bid, bh.parse_page(page(main=[r for r in rows if r["ex"] == "MainBoard"], sme=sme)), TODAY)
    return st


def test_counts_use_unique_ipos_so_an_ipo_two_pages_share_is_counted_once():
    st = axis_store()
    agg = bh.aggregate(bh.merge(st, None), TODAY)
    m = agg["axiscapital"]["M"]
    assert m["i"] == 3 and m["r"] == 1550.0 and m["a"] == 516.67              # 1,550 Cr, not 2,550: the shared IPO is not added twice
    assert agg["axiscapital"]["S"] is None
    assert m["g"] == round(((120 / 100 - 1) + (190 / 200 - 1) + (50 / 50 - 1)) / 3 * 100, 2) == 5.0
    assert m["w"] == 33.3 and m["gc"] == 3                                    # one of three listed above its issue price (one flat)
    assert m["x"] == 6.0 and m["xc"] == 2                                     # the IPO with no published subscription is left out, not counted as 0
    s = agg["solo"]["S"]
    assert s["i"] == 1 and s["g"] == 50.0 and s["w"] == 100.0 and agg["solo"]["M"] is None


def test_an_issue_that_has_not_listed_yet_is_not_an_ipo_managed_yet():
    deals = bh.merge(axis_store(), {"ipos": [{"n": "Soon Ltd", "sg": "M", "bk": ["Axis Capital"], "sz": 999.0, "ip": 10.0, "ls": "2026-12-09", "o": "2026-12-01"}]})
    assert bh.aggregate(deals, TODAY)["axiscapital"]["M"]["i"] == 3
    assert bh.aggregate(deals, "2026-12-09")["axiscapital"]["M"]["i"] == 4


def league(*entries):
    mb = [{"n": n, "k": k, "u": "", "c": "", "S": s, "M": m} for n, k, s, m in entries]
    return {"updated": "x", "asof": "2026-11-30", "mb": mb, "ai": []}


PUBLISHED = {"i": 232, "r": 606630.87, "a": 2614.8, "g": 250.4, "x": 31.6}


def test_the_league_table_shows_worked_out_figures_once_every_page_of_a_firm_is_read():
    st = axis_store()
    out = bh.apply(league(("Axis Capital", "axiscapital", None, dict(PUBLISHED)), ("Solo Advisors", "solo", dict(PUBLISHED), None)), st, bh.merge(st, None), TODAY)
    axis, solo = out["mb"]
    assert axis["M"]["i"] == 3 and axis["M"]["g"] == 5.0 and axis["M"]["v"] == 1 and axis["S"] is None
    assert solo["S"]["i"] == 1 and solo["M"] is None


def test_a_firm_with_an_unread_page_keeps_its_published_counts_but_loses_the_wrong_listing_gain():
    st = axis_store()
    st["banks"]["115"]["fetched"] = ""                                         # the Axis Bank page has not been read yet
    out = bh.apply(league(("Axis Capital", "axiscapital", None, dict(PUBLISHED))), st, bh.merge(st, None), TODAY)
    m = out["mb"][0]["M"]
    assert (m["i"], m["r"], m["x"]) == (232, 606630.87, 31.6) and m["g"] is None and "v" not in m


def test_with_no_history_at_all_the_published_listing_gain_is_still_not_shown():
    out = bh.apply(league(("Axis Capital", "axiscapital", None, dict(PUBLISHED))), None, [], TODAY)
    assert out["mb"][0]["M"]["g"] is None and out["mb"][0]["M"]["i"] == 232
    assert bh.apply(None, None, [], TODAY) is None
    assert PUBLISHED["g"] == 250.4                                              # the input rows were not changed in place


def test_the_summary_tells_the_page_how_complete_the_record_is():
    st = axis_store()
    st["banks"]["9"]["fetched"] = ""
    s = bh.summary(st, TODAY)
    assert s == {"asof": TODAY, "banks": 2, "of": 3, "deals": 4, "file": "bankers_history.json"}
    assert bh.summary(bh.empty(), TODAY) is None and bh.summary(None, TODAY) is None


# ---------------------------------------------------------------------------------------------- the lazy file


def test_the_lazy_file_lists_each_ipo_once_with_every_field_in_a_fixed_order(tmp_path):
    st = axis_store()
    deals = bh.merge(st, None)
    text = bh.public(st, None, deals)
    blob = json.loads(text)
    assert blob["f"] == bh.FIELDS and blob["v"] == 1 and blob["asof"] == TODAY
    assert len(blob["d"]) == 4 and len({row[0] for row in blob["d"]}) == 4
    row = next(r for r in blob["d"] if r[1] == "Shared")
    named = dict(zip(blob["f"], row))
    assert named["sg"] == "M" and named["sz"] == 1000.0 and named["ip"] == 100.0 and named["lp"] == 120.0 and named["lps"] == bh.SRC["pub"]
    assert [blob["b"][i] for i in named["bk"]] == ["Axis Capital"] and blob["bk"][named["bk"][0]] == "axiscapital"
    assert blob["s"][named["sec"]] == "Engineering" and "\n" not in text.strip()


def test_the_lazy_file_is_rewritten_only_when_something_changed(tmp_path):
    st = axis_store()
    path = str(tmp_path / "docs" / "bankers_history.json")
    assert bh.write_public(path, st, None, bh.merge(st, None)) is True
    assert bh.write_public(path, st, None, bh.merge(st, None)) is False
    assert bh.write_public(str(tmp_path / "none.json"), bh.empty(), None, []) is False and not (tmp_path / "none.json").exists()


def test_the_lazy_file_stays_small(tmp_path):
    st = bh.empty()
    st["banks"] = {str(i): {"n": f"Bank {i}", "u": url(i), "k": f"bank{i}", "cn": f"Bank {i}", "fetched": TODAY} for i in range(1, 182)}
    for n in range(2300):
        st["deals"][str(1000 + n)] = {"n": f"Company Number {n} Limited", "sg": "S" if n % 2 else "M", "y": f"20{10 + n % 17}-0{1 + n % 9}-1{n % 9}",
                                      "sz": 123.45, "op": 245.0, "lp": 262.35, "cmp": 301.2, "cd": TODAY, "sub": 12.34, "sec": "Engineering - Capital Goods", "fc": 1,
                                      "bk": [str(1 + n % 181), str(1 + (n * 7) % 181)]}
    text = bh.public(st, None, bh.merge(st, None))
    assert len(text.encode()) < 330_000                                           # about 2,300 IPOs: a few hundred KB, fetched only when a tear-sheet opens


# ---------------------------------------------------------------------------------------------------- seed marks


def test_the_record_remembers_which_figures_a_seed_row_supplied(tmp_path):
    led = tmp_path / "rec.json"
    led.write_text(json.dumps({"since": "2026-11-26", "ipos": [{"n": "Alpha Ltd", "sg": "M", "bk": ["Axis Capital"], "sz": 100.0, "ip": 50.0,
                                                                 "ls": "2026-11-27", "lp": 51.0, "lps": "nse", "cp": 55.0, "cpd": "2026-11-27"}]}))
    seed = tmp_path / "seed.csv"
    seed.write_text("company,segment,lead_managers,issue_size_cr,issue_price,listing_date,listing_price,current_price\n"
                    "Alpha Ltd,mainboard,Axis Capital,120.5,52,2026-11-27,53,60\n")
    (row,) = bankers.record(str(led), str(seed))["ipos"]
    assert row["seeded"] == ["cp", "ip", "ls", "lp", "sz"] or sorted(row["seeded"]) == ["cp", "ip", "lp", "ls", "sz"]
    assert row["lp"] == 53.0 and row["lps"] == "seed" and row["cp"] == 60.0 and "cpd" not in row
    (plain,) = bankers.record(str(led), str(tmp_path / "none.csv"))["ipos"]
    assert "seeded" not in plain and plain["lps"] == "nse" and plain["cpd"] == "2026-11-27"


# ----------------------------------------------------------------------------------------------- the daily job


def test_the_daily_job_saves_the_store_and_leaves_publishing_to_the_page_build(tmp_path, monkeypatch):
    d = tmp_path / "dirs.json"
    d.write_text(json.dumps(two_banks()))
    monkeypatch.setenv("RADAR_HISTORY", str(tmp_path / "h.json"))
    monkeypatch.setenv("RADAR_DIRECTORIES", str(d))
    monkeypatch.setenv("RADAR_HISTORY_PAGES", "5")
    monkeypatch.setenv("RADAR_DIAG", str(tmp_path / "diag.json"))
    monkeypatch.setenv("RADAR_HISTORY_PAUSE", "0")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bh, "Fetcher", site_for_two)
    monkeypatch.setattr(bh, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))
    bh.main()
    assert sorted(bh.load(str(tmp_path / "h.json"))["deals"]) == ["10", "11", "12"]
    assert not (tmp_path / "docs").exists()                                        # nothing published from here
    monkeypatch.setattr(bh, "Fetcher", lambda: FakeSite({}))
    monkeypatch.setenv("RADAR_HISTORY", str(tmp_path / "other.json"))
    with pytest.raises(SystemExit):
        bh.main()                                                                    # every page failed: the run goes red
