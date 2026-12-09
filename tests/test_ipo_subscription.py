"""Subscription figures on the IPO Desk (radar/ipowatch.py): read from the issue's own subscription page, kept per category, never filled
in with a zero, read on every run while an issue is open and until its last day is in once it has closed. Every name and number is invented."""
from __future__ import annotations

import json
from datetime import date, datetime

from radar import ipowatch as w
from radar.http import FetchResult
from radar.market import IST

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=IST)
TODAY = NOW.date()


def sub_page(rows, stamp="09 Dec 2026Latest"):
    body = "".join(f"<tr><td>{c}</td><td>{x}</td><td>1,00,000</td><td>2,00,000</td><td>1.20</td></tr>" for c, x in rows)
    return (f"<html><body><h2>Subscription Status</h2><span>{stamp}</span><table><tr><th>Category</th><th>Subscription (x)</th><th>Shares Offered</th>"
            f"<th>Shares bid for</th><th>Total Amount (₹ Cr)</th></tr>{body}</table>"
            "<table><tr><th>Investor Category</th><th>Shares Offered</th><th>% of Net Issue</th></tr><tr><td>QIB</td><td>5</td><td>50%</td></tr></table></body></html>")


FULL = [("QIB (Ex. Anchor)", "10.00x"), ("NII", "39.07x"), ("bNII &gt; ₹10L", "57.13x"), ("sNII &lt; ₹10L", "2.94x"), ("Retail", "0.82x"), ("Total", "10.47x")]


def test_the_subscription_page_gives_qib_nii_retail_and_total_in_times():
    got = w.parse_subscription(sub_page(FULL), TODAY)
    assert got == {"q": 10.0, "n": 39.07, "r": 0.82, "t": 10.47, "asof": "2026-12-09"}, "the bNII and sNII splits are not mistaken for the NII line"


def test_a_category_without_a_number_is_left_out_and_a_page_with_no_figures_gives_nothing():
    got = w.parse_subscription(sub_page([("QIB (Ex. Anchor)", "--"), ("NII", "NA"), ("Retail", "1.50x"), ("Total", "")]), TODAY)
    assert got == {"r": 1.5, "asof": "2026-12-09"}
    assert w.parse_subscription(sub_page([("QIB (Ex. Anchor)", "--"), ("Retail", "")]), TODAY) == {}
    assert w.parse_subscription("<html><body><p>Coming soon</p></body></html>", TODAY) == {}
    assert w.parse_subscription("", TODAY) == {}


def test_the_reading_is_stamped_with_the_day_the_page_gives_and_never_a_day_ahead_of_today():
    assert w.parse_subscription(sub_page(FULL, "08 Dec 2026Latest"), TODAY)["asof"] == "2026-12-08"
    assert w.parse_subscription(sub_page(FULL, "25 Dec 2026"), TODAY)["asof"] == "2026-12-09"
    assert w.parse_subscription(sub_page(FULL, "no date here"), TODAY)["asof"] == "2026-12-09"


def test_the_subscription_page_is_only_ever_the_issues_own_page_on_the_same_site():
    assert w.subscription_url("https://ipowatch.in/cloud-ipo-details/") == "https://ipowatch.in/cloud-ipo-subscription-status/"
    assert w.subscription_url("https://evil.example/cloud-ipo-details/") == ""
    assert w.subscription_url("https://ipowatch.in/some-other-page/") == "" and w.subscription_url("") == ""


def test_which_issues_are_read_this_run():
    link = "https://ipowatch.in/x-ipo-details/"
    assert w._wants_subscription({"st": "open", "u": link, "sub": {"q": 1, "asof": "2026-12-09"}}, TODAY), "open: every run"
    assert not w._wants_subscription({"st": "upcoming", "u": link}, TODAY), "not open yet: nothing to read"
    assert w._wants_subscription({"st": "closed", "u": link, "c": "2026-12-08"}, TODAY), "closed with no reading held"
    assert w._wants_subscription({"st": "closed", "u": link, "c": "2026-12-08", "sub": {"t": 3, "asof": "2026-12-07"}}, TODAY), "the last day is not in yet"
    assert not w._wants_subscription({"st": "closed", "u": link, "c": "2026-12-08", "sub": {"t": 3, "asof": "2026-12-08"}}, TODAY), "the last day is in: final"
    assert not w._wants_subscription({"st": "open", "u": ""}, TODAY)


# ----------------------------------------------------------------------------- the job

HEAD = "<tr><th>IPO NAME</th><th>IPO GMP</th><th>TREND</th><th>PRICE BAND</th><th>DATE</th><th>TYPE</th><th>STATUS</th><th>LAST UPDATED</th></tr>"


def table(*rows):
    cells = "".join(f'<tr><td><a href="https://ipowatch.in/{slug}-ipo-details/">{name}</a></td><td>{gmp}</td><td>↑</td><td>{band}</td><td>{dates}</td><td>Mainboard</td><td>{status}</td><td>09 Dec 2026</td></tr>'
                    for slug, name, gmp, band, dates, status in rows)
    return "<html><body><table>" + HEAD + cells + "</table></body></html>"


class Site:
    def __init__(self, tbl, subs):
        self.tbl, self.subs, self.sub_calls = tbl, subs, []

    def get(self, name, url):
        if name == "ipowatch_subscription":
            self.sub_calls.append(url)
            page = self.subs.get(url)
            return FetchResult(True, 200, page, "") if page is not None else FetchResult(False, 503, "", "HTTP 503")
        if name == "ipowatch_detail":
            return FetchResult(True, 200, "<p>Issue Size ₹54.00 Crores</p><p>Lot Size 800 Shares</p>", "")
        return FetchResult(True, 200, self.tbl, "")


TBL = table(("alpha", "Alpha Open Ltd", "₹5", "₹60 - ₹64", "7 Dec - 11 Dec", "Open"),
            ("bravo", "Bravo Shut Ltd", "₹0", "₹90 - ₹95", "3 Dec - 8 Dec", "Closed"),
            ("charlie", "Charlie Soon Ltd", "--", "₹90 - ₹95", "12 Dec - 16 Dec", "Upcoming"))
A = "https://ipowatch.in/alpha-ipo-subscription-status/"
B = "https://ipowatch.in/bravo-ipo-subscription-status/"


def test_the_job_reads_open_and_closed_issues_and_leaves_upcoming_ones_alone(tmp_path):
    path = str(tmp_path / "ipos.json")
    site = Site(TBL, {A: sub_page(FULL), B: sub_page([("QIB (Ex. Anchor)", "3.00x"), ("NII", "4.00x"), ("Retail", "2.00x"), ("Total", "3.10x")], "08 Dec 2026Latest")})
    payload, info = w.refresh(site, path, NOW)
    by = {i["n"]: i for i in payload["items"]}
    assert by["Alpha Open Ltd"]["sub"]["q"] == 10.0 and by["Bravo Shut Ltd"]["sub"]["t"] == 3.1
    assert "sub" not in by["Charlie Soon Ltd"], "an issue that has not opened has no subscription, and none is made up"
    assert sorted(site.sub_calls) == [A, B] and info["with_subscription"] == 2 and info["subscription_read"] == 2
    again = Site(TBL, {A: sub_page(FULL), B: sub_page(FULL)})
    w.refresh(again, path, NOW)
    assert again.sub_calls == [A], "the closed issue's last day is in, so it is not read again; the open one is"


def test_an_unreachable_or_unreadable_page_keeps_the_last_reading_and_is_counted(tmp_path):
    path = str(tmp_path / "ipos.json")
    w.refresh(Site(TBL, {A: sub_page(FULL), B: sub_page(FULL, "08 Dec 2026")}), path, NOW)
    down = Site(TBL, {A: "<html>maintenance</html>"})
    payload, info = w.refresh(down, path, NOW)
    alpha = next(i for i in payload["items"] if i["n"].startswith("Alpha"))
    assert alpha["sub"]["q"] == 10.0, "the last good reading stays; it is not replaced by zeros or dropped"
    assert info["subscription_unreadable"] >= 1 and info["ok"] is True
    assert json.loads((tmp_path / "ipos.json").read_text())["items"][0]["sub"]["q"] == 10.0


def test_no_more_than_the_cap_of_subscription_pages_are_read_in_one_run(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "MAX_SUB_FETCHES", 1)
    site = Site(TBL, {A: sub_page(FULL), B: sub_page(FULL)})
    w.refresh(site, str(tmp_path / "ipos.json"), NOW)
    assert len(site.sub_calls) == 1
