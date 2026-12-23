"""IPO pipeline: reading the GMP table, the derived numbers, and keeping the last good data on a bad fetch."""
import json
from datetime import date, datetime

import pytest

from radar import ipowatch as w
from radar.http import FetchResult
from radar.market import IST

TODAY = date(2026, 11, 26)
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=IST)

HEAD = "<tr><th>IPO NAME</th><th>IPO GMP</th><th>TREND</th><th>PRICE BAND</th><th>DATE</th><th>TYPE</th><th>STATUS</th><th>LAST UPDATED</th></tr>"


def row(name, gmp, band, dates, typ, status, updated="25 Nov 2026", href=None):
    link = f'<a href="{href}">{name}</a>' if href else name
    return (f"<tr><td>{link}</td><td>{gmp}</td><td>↑</td><td>{band}</td><td>{dates}</td><td>{typ}</td>"
            f"<td>{status}</td><td>{updated}</td></tr>")


PAGE = "<html><body><table>" + HEAD + "".join([
    row("Mahanadi Coalfields", "₹0", "₹129 - ₹136", "19 Nov - 23 Nov", "Mainboard", "Closed",
        href="https://ipowatch.in/mahanadi-coalfields-ipo-details/"),
    row("Watrana Rentals", "+₹41", "₹232 - ₹245", "19 Nov - 23 Nov", "NSE Emerge", "Closed",
        href="https://ipowatch.in/watrana-rentals-ipo-details/"),
    row("Shree Siddhivinayak Greentech Industries", "+₹20", "₹130 - ₹142", "25 Nov - 27 Nov", "NSE Emerge", "Open",
        href="https://ipowatch.in/shree-siddhivinayak-ipo-details/"),
    row("Foodlink F&B Holdings", "+₹27", "₹181 - ₹191", "26 Nov - 30 Nov", "Mainboard", "Open",
        href="https://ipowatch.in/foodlink-ipo-details/"),
    row("A J Packaging", "--", "₹170 - ₹180", "1 Dec - 3 Dec", "NSE Emerge", "Upcoming",
        href="https://evil.example/ajp"),
    row("Old Listed Co", "+₹5", "₹90 - ₹95", "1 Oct - 5 Oct", "BSE SME", "Closed"),
    row("Broken Dates Co", "₹3", "₹90 - ₹95", "soon", "BSE SME", "Upcoming"),
    row("No Status Co", "₹3", "₹90 - ₹95", "1 Dec - 3 Dec", "BSE SME", "Withdrawn"),
]) + "</table></body></html>"


def test_field_parsers():
    assert [w.parse_money(t) for t in ("+₹41", "₹0", "-₹5", "₹ -12.5", "--", "", "−₹3")] == [41.0, 0.0, -5.0, -12.5, None, None, -3.0]
    assert w.parse_band("₹129 - ₹136") == (129.0, 136.0) and w.parse_band("₹1,136") == (1136.0, 1136.0)
    assert w.parse_band("--") == (None, None)
    assert w.parse_date_range("19 Nov - 23 Nov", TODAY) == ("2026-11-19", "2026-11-23")
    assert w.parse_date_range("29 Dec - 2 Jan", date(2026, 12, 20)) == ("2026-12-29", "2027-01-02")
    assert w.parse_date_range("5 Jan - 8 Jan", date(2026, 12, 28)) == ("2027-01-05", "2027-01-08")
    assert w.parse_date_range("tomorrow", TODAY) == ("", "")
    assert w.parse_full_date("25 Nov 2026") == "2026-11-25" == w.parse_full_date("Nov 25, 2026")
    assert w.parse_full_date("Wednesday, December 3, 2026") == "2026-12-03"


def test_money_units_all_become_crores():
    assert w.to_crore(175.5, "Crores") == 175.5
    assert w.to_crore(1500, "Lakhs") == 15.0
    assert w.to_crore(2500, "Million") == 250.0 or w.to_crore(2500, "Million") == 250
    assert w.to_crore(1.2, "Billion") == 120.0
    assert w.to_crore(5, "furlongs") is None


def test_table_rows_become_clean_items():
    items = w.parse_table(PAGE, TODAY)
    by = {i["n"]: i for i in items}
    assert len(items) == 8
    foodlink = by["Foodlink F&B Holdings"]
    assert foodlink == {"n": "Foodlink F&B Holdings", "u": "https://ipowatch.in/foodlink-ipo-details/", "sg": "M", "x": "",
                        "st": "open", "o": "2026-11-26", "c": "2026-11-30", "lo": 181.0, "hi": 191.0, "gmp": 27.0,
                        "up": "2026-11-25"}
    assert by["Watrana Rentals"]["sg"] == "S" and by["Watrana Rentals"]["x"] == "NSE Emerge"
    assert by["A J Packaging"]["u"] == "" and by["A J Packaging"]["gmp"] is None  # outside link dropped, '--' is no quote
    assert by["Broken Dates Co"]["o"] == "" and by["No Status Co"]["st"] == ""


def test_checks_drop_rows_that_cannot_be_right():
    items = w.validate_items(w.parse_table(PAGE, TODAY))
    names = {i["n"] for i in items}
    assert "No Status Co" not in names and "Foodlink F&B Holdings" in names
    bad = dict(items[0], lo=300.0, hi=100.0)
    assert w.validate_items([bad]) == []
    assert w.validate_items([dict(items[0], o="2026-12-05", c="2026-12-01")]) == []


def test_selection_order_and_closed_cutoff():
    items = w.validate_items(w.parse_table(PAGE, TODAY))
    shown = [i["n"] for i in w.select(items, TODAY)]
    # open (earliest close first), then upcoming (earliest open first, undated last), then closed (latest first)
    assert shown == ["Shree Siddhivinayak Greentech Industries", "Foodlink F&B Holdings", "A J Packaging",
                     "Broken Dates Co", "Watrana Rentals", "Mahanadi Coalfields"]
    assert "Old Listed Co" not in shown  # closed in October


def test_derived_numbers():
    it = w.derive({"hi": 191.0, "gmp": 27.0, "lot": 78})
    assert it["pct"] == 14.14 and it["est"] == 218.0 and it["inv"] == 14898
    assert w.derive({"hi": 100.0, "gmp": -4.0})["pct"] == -4.0
    nope = w.derive({"hi": 100.0, "gmp": 900.0})              # a 9x premium is a parsing slip
    assert nope["gmp"] is None and nope["pct"] is None and nope["est"] is None
    assert w.derive({"hi": None, "gmp": 5.0})["pct"] is None and w.derive({"hi": 50.0, "gmp": None})["est"] is None


def test_detail_page_facts_in_crores():
    html = ("<html><body><h1>Foodlink IPO</h1><table><tr><td>Issue Size</td><td>₹360.76 Crores</td></tr>"
            "<tr><td>Lot Size</td><td>78 Shares</td></tr><tr><td>Listing Date</td><td>Wednesday, December 3, 2026</td></tr>"
            "</table></body></html>")
    assert w.parse_details(html) == {"sz": 360.76, "lot": 78, "ls": "2026-12-03"}
    lakhs = "<p>Issue Size: ₹1,500 Lakhs</p><p>Market Lot 1,200 shares</p>"
    assert w.parse_details(lakhs) == {"sz": 15.0, "lot": 1200}
    assert w.parse_details("<p>nothing useful</p>") == {}


ISSUE_PAGE = """<html><body>
<nav><a href="https://ipowatch.in/sectors/banking/">Banking</a></nav>
<h1>Foodlink F&amp;B Holdings IPO Details</h1><div>MainboardOpen</div>
<div><a href="https://ipowatch.in/sectors/hotels-and-resorts/">Hotels &amp; Resorts</a> &middot; Listed on BSE , NSE &middot; 26 Nov 2026 - 30 Nov 2026</div>
<div>Issue Size</div><div>360.76 Cr</div><div>Lot Size</div><div>78 Shares</div>
<div>26 Nov 2026</div><div>IPO Opens</div><div>ACTIVE</div><div>30 Nov 2026</div>
<div>Lead Managers</div>
<div><a href="https://ipowatch.in/lead-managers/equirus-capital-pvt-ltd/">Equirus Capital Pvt Ltd</a></div>
<div><a href="https://ipowatch.in/lead-managers/jm-financial-ltd/">JM Financial Ltd</a></div>
<div>Registrar</div><div><a href="https://ipowatch.in/registrar/mufg-intime-india-pvt-ltd/">MUFG Intime India Pvt Ltd</a></div>
<h2>IPO Timeline</h2>
<div>IPO Opens</div><div>ACTIVE</div><div>26 Nov 2026</div>
<div>IPO Closes</div><div>PENDING</div><div>30 Nov 2026</div>
<div>Basis of Allotment</div><div>PENDING</div><div>01 Dec 2026</div>
<div>Refunds</div><div>PENDING</div><div>02 Dec 2026</div>
<div>Demat Credit</div><div>PENDING</div><div>02 Dec 2026</div>
<div>Listing</div><div>PENDING</div><div>03 Dec 2026</div>
<div><a href="https://ipowatch.in/lead-managers/someone-else-ltd/">Someone Else Ltd</a></div>
</body></html>"""


def test_issue_page_gives_dates_bankers_registrar_and_sector():
    got = w.parse_details(ISSUE_PAGE)
    assert got["sc"] == "Hotels & Resorts"                       # not the 'Banking' link in the menu
    assert got["ex"] == "BSE, NSE"
    assert got["bk"] == ["Equirus Capital", "JM Financial"]      # stops at the Registrar label
    assert got["rg"] == "MUFG Intime India"
    assert (got["al"], got["rf"], got["dc"], got["ls"]) == ("2026-12-01", "2026-12-02", "2026-12-02", "2026-12-03")
    assert (got["o2"], got["c2"]) == ("2026-11-26", "2026-11-30")
    assert got["sz"] == 360.76 and got["lot"] == 78


def test_dates_are_kept_only_where_the_issue_process_puts_them():
    item = {"o": "2026-11-26", "c": "2026-11-30", "al": "2026-12-01", "rf": "2026-12-02", "dc": "2026-12-02", "ls": "2026-12-03"}
    assert w.check_dates(dict(item)) == item
    bad = w.check_dates(dict(item, al="2026-12-25", rf="2026-12-01", ls="2027-01-20"))
    assert "al" not in bad and "ls" not in bad and bad["rf"] == "2026-12-01" and bad["dc"] == "2026-12-02"
    backwards = w.check_dates(dict(item, rf="2026-12-01", al="2026-12-02"))
    assert "rf" not in backwards and backwards["al"] == "2026-12-02"
    no_close = w.check_dates({"o": "2026-11-26", "c": "", "al": "2026-12-01"})
    assert "al" not in no_close


def test_banker_names_are_tidied_so_the_same_bank_matches_across_issues():
    assert w.clean_banker("Equirus Capital Pvt Ltd") == "Equirus Capital"
    assert w.clean_banker("Anand Rathi Advisors Limited") == "Anand Rathi Advisors"
    assert w.clean_banker("JM Financial Ltd.") == "JM Financial"
    assert w.clean_banker("Ambit Private Limited") == "Ambit"


# ----------------------------------------------------------------------------- the job

class FakeSite:
    def __init__(self, table=PAGE, detail=None, ok=True):
        self.table, self.ok = table, ok
        self.detail = detail or ("<p>Issue Size ₹54.00 Crores</p><p>Lot Size 800 Shares</p>"
                                 "<p>Listing Date 8 Dec 2026</p>")
        self.detail_calls = 0

    def get(self, name, url):
        if not self.ok:
            return FetchResult(False, 503, "", "HTTP 503")
        if name == "ipowatch_detail":
            self.detail_calls += 1
            return FetchResult(True, 200, self.detail, "")
        return FetchResult(True, 200, self.table, "")


def test_job_saves_enriches_and_caches_details(tmp_path):
    path = str(tmp_path / "ipos.json")
    site = FakeSite()
    payload, info = w.refresh(site, path, NOW)
    assert info["ok"] and info["shown"] == 6 and info["with_size"] == 4 and info["with_gmp"] == 5
    foodlink = next(i for i in payload["items"] if i["n"].startswith("Foodlink"))
    assert foodlink["sz"] == 54.0 and foodlink["lot"] == 800 and foodlink["inv"] == 152_800 and foodlink["ls"] == "2026-12-08"
    first_calls = site.detail_calls
    assert first_calls == 4                                   # four issues have their own page
    w.refresh(site, path, NOW)
    assert site.detail_calls == first_calls                   # details are cached for the day


def test_job_keeps_last_good_data_when_the_site_fails_or_changes(tmp_path):
    path = str(tmp_path / "ipos.json")
    good, _ = w.refresh(FakeSite(), path, NOW)
    saved = (tmp_path / "ipos.json").read_text()
    down, info = w.refresh(FakeSite(ok=False), path, NOW)
    assert not info["ok"] and "HTTP 503" in info["note"] and down == good
    changed, info2 = w.refresh(FakeSite(table="<html><table><tr><th>A</th><th>B</th></tr></table></html>"), path, NOW)
    assert not info2["ok"] and "no table" in info2["note"] and changed == good
    assert (tmp_path / "ipos.json").read_text() == saved


def test_first_run_with_a_bad_site_has_nothing_to_show(tmp_path):
    payload, info = w.refresh(FakeSite(ok=False), str(tmp_path / "ipos.json"), NOW)
    assert payload is None and not info["ok"] and w.load(str(tmp_path / "ipos.json")) is None


# ------------------------------------------------------------------ rows on later pages of the table

def _flight(records, split=0):
    """The way the live page carries its rows: a JSON string inside self.__next_f.push([1, "..."]), possibly cut in two."""
    text = "22:T41c," + json.dumps(records, ensure_ascii=False)
    chunks = [text[:split], text[split:]] if split else [text]
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(c, ensure_ascii=False)}])</script>" for c in chunks)


def rec(name, slug, gmp, band, dates, typ, status, updated="01 Dec, 11:00"):
    return {"id": 1, "ipoName": name, "ipo_slug": slug, "ipoGmp": gmp, "trendIcon": "up", "trendColor": "#28A745",
            "priceBand": band, "estListing": "₹523 (10.57%)", "IPODate": dates, "Type": typ, "Status": status, "LastUpdated": updated}


NOW1 = datetime(2026, 12, 1, 12, 30, tzinfo=IST)
TODAY1 = date(2026, 12, 1)
PAGE1 = "<html><body><table>" + HEAD + "".join([
    row("Tmc Transformers", "+₹85", "₹611 - ₹642", "4 Dec - 8 Dec", "Mainboard", "Upcoming", "1 Dec 2026",
        href="/tmc-transformers-ipo-details/"),
    row("A J Packaging", "+₹26", "₹175 - ₹180", "1 Dec - 3 Dec", "NSE Emerge", "Open", "1 Dec 2026", href="/aj-packaging-ipo-details/"),
]) + "</table>"
PAGE2_ROWS = [
    rec("Tmc Transformers", "tmc-transformers-ipo-details", "₹999", "₹1 - ₹2", "4 Dec - 8 Dec", "Mainboard", "Upcoming"),
    rec("Integris Medtech", "integris-medtech-ipo-details", "₹50", "₹450 - ₹473", "04 Dec - 08 Dec", "Mainboard", "Upcoming"),
    rec("Shreyas Fabtech", "shreyas-fabtech-ipo-details", "₹0", "₹66 - ₹70", "7 Dec - 9 Dec", "NSE Emerge", "Upcoming"),
    rec("Odd Slug Co", "../evil", "₹4", "₹10 - ₹12", "5 Dec - 9 Dec", "BSE SME", "Upcoming"),
    rec("No Quote Co", "no-quote-ipo-details", "—", "₹10 - ₹12", "5 Dec - 9 Dec", "BSE SME", "Upcoming"),
]


def test_issues_on_later_pages_of_the_table_are_read_too():
    items = w.parse_table(PAGE1 + _flight(PAGE2_ROWS, split=300) + "</body></html>", TODAY1)
    by = {i["n"]: i for i in items}
    assert [i["n"] for i in items] == ["Tmc Transformers", "A J Packaging", "Integris Medtech", "Shreyas Fabtech", "Odd Slug Co", "No Quote Co"]
    assert by["Integris Medtech"] == {"n": "Integris Medtech", "u": "https://ipowatch.in/integris-medtech-ipo-details/", "sg": "M", "x": "",
                                      "st": "upcoming", "o": "2026-12-04", "c": "2026-12-08", "lo": 450.0, "hi": 473.0, "gmp": 50.0,
                                      "up": "2026-12-01"}
    assert by["Shreyas Fabtech"]["gmp"] == 0.0 and by["Shreyas Fabtech"]["x"] == "NSE Emerge" and by["Shreyas Fabtech"]["sg"] == "S"
    assert by["Tmc Transformers"]["gmp"] == 85.0 and by["Tmc Transformers"]["hi"] == 642.0   # the table row wins; no duplicate
    assert by["Odd Slug Co"]["u"] == ""                                                        # a link that is not a clean slug is dropped
    assert by["No Quote Co"]["gmp"] is None                                                    # no published GMP stays empty, never a zero


def test_unreadable_script_data_changes_nothing():
    broken = '<script>self.__next_f.push([1,"{\\"ipoName\\":\\"Half Co"])</script><script>self.__next_f.push([1,"oops \\u00zz"])</script>'
    assert [i["n"] for i in w.parse_table(PAGE1 + broken, TODAY1)] == ["Tmc Transformers", "A J Packaging"]


def test_short_dates_without_a_year_land_in_the_right_year():
    assert w.parse_short_date("01 Dec, 11:00", date(2026, 12, 1)) == "2026-12-01"
    assert w.parse_short_date("30 Dec, 10:00", date(2027, 1, 2)) == "2026-12-30"
    assert w.parse_short_date("2 Jan, 09:00", date(2026, 12, 29)) == "2027-01-02"
    assert w.parse_short_date("soon", TODAY1) == ""


def test_job_shows_cards_for_every_page(tmp_path):
    page = PAGE1 + _flight(PAGE2_ROWS) + "</body></html>"
    payload, info = w.refresh(FakeSite(table=page), str(tmp_path / "ipos.json"), NOW1)
    names = [i["n"] for i in payload["items"]]
    assert info["ok"] and info["rows"] == 6 and "Integris Medtech" in names and "Shreyas Fabtech" in names
    integris = next(i for i in payload["items"] if i["n"] == "Integris Medtech")
    assert integris["gmp"] == 50.0 and integris["pct"] == 10.57 and integris["est"] == 523.0


# ------------------------------------------------------------------ the dashboard layout (ipowatch.in/all-ipo/, from Dec 2026)

TODAY2 = date(2026, 12, 23)
NOW2 = datetime(2026, 12, 23, 14, 49, tzinfo=IST)


def drec(rid, slug, name, typ, status, band, lot, size, opens, closes, gmp_display, gmp=0, sub_display="—", sub=0,
         sector="Specialty Chemicals", listing="2026-12-30T00:00:00", allot="2026-12-28T00:00:00"):
    return {"id": rid, "slug": slug, "name": name, "abbr": "", "logo": f"https://ipowatch.in/documents//CompanyLogo/{rid}/{slug}.jpg",
            "type": typ, "issueStatus": status, "sector": sector, "issuePrice": 0, "estPrice": 0, "premiumPct": 0, "priceBand": band,
            "lotSize": lot, "issueSize": size, "openDate": opens, "closeDate": closes, "allotmentDate": allot, "listingDate": listing,
            "applyUrl": None, "dates": f"{opens} – {closes}", "gmp": gmp, "gmpGL": 1, "minLots": 1, "gmpDisplay": gmp_display,
            "gmpClass": "", "subscription": sub, "subDisplay": sub_display, "subClass": "text-success", "listPrice": None}


DASH_RECORDS = [
    drec(2647, "supreet-chemicals-ipo-details", "Supreet Chemicals", "Mainboard", "Open", "₹134.00 - ₹142.00", "105 shares", "400.00 Cr",
         "22 Dec 2026", "24 Dec 2026", "₹0.00", sub_display="1.64x", sub=1.64),
    drec(2653, "maharaja-polyfab-ipo-details", "Maharaja Polyfab", "BSE SME", "Open", "₹84.00", "1,600 shares", "47.47 Cr",
         "22 Dec 2026", "24 Dec 2026", "—", sub_display="0.83x", sub=0.83, sector="Packaging"),
    drec(2655, "transline-technologies-ipo-details", "Transline Technologies", "Mainboard", "Upcoming", "₹252.00 - ₹265.00", "56 shares",
         "429.07 Cr", "28 Dec 2026", "30 Dec 2026", "₹7.00", gmp=7, sector="Information Technology", listing="2027-01-04T00:00:00",
         allot="2026-12-31T00:00:00"),
    drec(2656, "conceptia-technologies-ipo-details", "Conceptia Technologies", "NSE Emerge", "Upcoming", "₹77.00 - ₹81.00", "1,600 shares",
         "21.07 Cr", "28 Dec 2026", "30 Dec 2026", "—", listing="2027-01-04T00:00:00", allot="2026-12-31T00:00:00"),
    drec(2660, "hindustan-coca-cola-ipo-details", "Hindustan Coca Cola", "Mainboard", "Upcoming", "TBA", "0 shares", "0.00 Cr", "", "", "—",
         sector="FMCG", listing="", allot=""),
    drec(2640, "appl-containers-ipo-details", "Appl Containers", "Mainboard", "Closed", "₹774.00 - ₹819.00", "18 shares", "306.72 Cr",
         "17 Dec 2026", "21 Dec 2026", "₹26.00", gmp=26, sub_display="8.55x", sub=8.55, listing="2026-12-24T00:00:00", allot="2026-12-22T00:00:00"),
    drec(2650, "ndr-invit-trust-ipo-details", "NDR InvIT Trust ", "Mainboard", "Closed", "₹144.00 - ₹145.00", "103 shares", "750.00 Cr",
         "18 Dec 2026", "22 Dec 2026", "₹0.00", sub_display="1.29x", sub=1.29, listing="2026-12-31T00:00:00", allot="2026-12-28T00:00:00"),
    drec(2601, "old-listed-co-ipo-details", "Old Listed Co", "Mainboard", "Listed", "₹90.00 - ₹95.00", "100 shares", "10.00 Cr",
         "1 Dec 2026", "3 Dec 2026", "₹5.00", gmp=5, listing="2026-12-08T00:00:00"),
]


def _dash_page(records=DASH_RECORDS, split=0):
    """The way the live page carries its records: compact JSON inside self.__next_f.push([1, "..."]), possibly cut in two."""
    text = "1a:[\"$\",\"div\",null,{\"items\":" + json.dumps(records, ensure_ascii=False, separators=(",", ":")) + "}]"
    chunks = [text[:split], text[split:]] if split else [text]
    scripts = "".join(f"<script>self.__next_f.push([1,{json.dumps(c, ensure_ascii=False)}])</script>" for c in chunks)
    return "<html><body><h1>IPO Dashboard</h1>" + scripts + "</body></html>"


def test_dashboard_records_become_clean_items():
    items = w.parse_dashboard(_dash_page(split=700), TODAY2)
    by = {i["n"]: i for i in items}
    assert len(items) == len(DASH_RECORDS)
    supreet = by["Supreet Chemicals"]
    assert supreet == {"n": "Supreet Chemicals", "u": "https://ipowatch.in/supreet-chemicals-ipo-details/", "sg": "M", "x": "", "st": "open",
                       "o": "2026-12-22", "c": "2026-12-24", "lo": 134.0, "hi": 142.0, "gmp": 0.0, "up": "2026-12-23",
                       "sz": 400.0, "lot": 105, "ls": "2026-12-30", "al": "2026-12-28", "sc": "Specialty Chemicals", "_sub": 1.64}
    assert by["Maharaja Polyfab"]["gmp"] is None and by["Maharaja Polyfab"]["x"] == "BSE SME" and by["Maharaja Polyfab"]["lo"] == 84.0
    assert by["Maharaja Polyfab"]["lot"] == 1600 and by["Maharaja Polyfab"]["sz"] == 47.47
    assert by["Transline Technologies"]["gmp"] == 7.0 and by["Transline Technologies"]["st"] == "upcoming" and "_sub" not in by["Transline Technologies"]
    assert by["Conceptia Technologies"]["x"] == "NSE Emerge" and by["Conceptia Technologies"]["sg"] == "S"
    tba = by["Hindustan Coca Cola"]
    assert tba["o"] == "" and tba["lo"] is None and tba["hi"] is None and not {"sz", "lot", "ls", "al"} & set(tba)   # nothing published, nothing invented
    assert by["NDR InvIT Trust"]["st"] == "closed" and by["Appl Containers"]["gmp"] == 26.0 and by["Appl Containers"]["_sub"] == 8.55
    assert by["Old Listed Co"]["st"] == ""                                                                              # 'Listed' is not an issue to show


def test_page_reader_prefers_the_dashboard_and_falls_back_to_the_old_table():
    assert [i["n"] for i in w.parse_page(_dash_page(), TODAY2)][:2] == ["Supreet Chemicals", "Maharaja Polyfab"]
    assert len(w.parse_page(PAGE, TODAY)) == 8                                  # the old GMP table layout still reads
    with pytest.raises(w.IpoError, match="no table"):
        w.parse_page("<html><body><h1>Track Every IPO</h1><p>Upcoming IPOs</p></body></html>", TODAY2)
    assert w.parse_dashboard('<script>self.__next_f.push([1,"{\\"id\\":1,\\"slug\\":\\"x-ipo-details\\",\\"name\\":\\"Half"])</script>', TODAY2) == []


def test_a_dashboard_link_must_be_a_clean_slug():
    odd = [drec(1, "../evil", "Odd Slug Co", "BSE SME", "Upcoming", "₹10.00 - ₹12.00", "1,000 shares", "5.00 Cr", "5 Dec 2026", "9 Dec 2026", "₹4.00", gmp=4)]
    # the record pattern only accepts [a-z0-9-] slugs, so a path trick never becomes a link or a card
    assert w.parse_dashboard(_dash_page(odd), TODAY2) == []


def test_job_reads_the_dashboard_and_keeps_its_figures_over_older_ones(tmp_path):
    path = str(tmp_path / "ipos.json")
    site = FakeSite(table=_dash_page(),
                    detail="<p>Issue Size ₹99.00 Crores</p><p>Lot Size 7 Shares</p><p>Listing Date 8 Jan 2027</p>")
    payload, info = w.refresh(site, path, NOW2)
    names = [i["n"] for i in payload["items"]]
    assert info["ok"] and info["rows"] == 7 and "Old Listed Co" not in names
    assert names == ["Maharaja Polyfab", "Supreet Chemicals", "Conceptia Technologies", "Transline Technologies", "Hindustan Coca Cola",
                     "NDR InvIT Trust", "Appl Containers"]      # open (closing first), upcoming (opening first), then closed (latest first)
    by = {i["n"]: i for i in payload["items"]}
    supreet = by["Supreet Chemicals"]
    assert supreet["sz"] == 400.0 and supreet["lot"] == 105 and supreet["ls"] == "2026-12-30"    # the issue page does not override the dashboard
    assert supreet["inv"] == 14_910 and supreet["gmp"] == 0.0 and supreet["pct"] == 0.0
    assert by["Transline Technologies"]["pct"] == 2.64 and by["Transline Technologies"]["est"] == 272.0
    assert by["Maharaja Polyfab"]["gmp"] is None and by["Maharaja Polyfab"]["pct"] is None
    assert supreet["sub"] == {"t": 1.64, "asof": "2026-12-23"} and by["Appl Containers"]["sub"]["t"] == 8.55
    assert "sub" not in by["Transline Technologies"]
    assert not any("_sub" in i for i in payload["items"]) and "_sub" not in (tmp_path / "ipos.json").read_text()
    assert [i["st"] for i in payload["items"]] == ["open", "open", "upcoming", "upcoming", "upcoming", "closed", "closed"]
    assert all(i["up"] == "2026-12-23" for i in payload["items"])


def test_a_fuller_subscription_reading_is_kept_over_the_dashboard_total(tmp_path):
    path = str(tmp_path / "ipos.json")
    sub_page = ("<table><tr><th>Category</th><th>Subscription (x)</th></tr><tr><td>QIB (Ex. Anchor)</td><td>1.69x</td></tr>"
                "<tr><td>NII</td><td>2.36x</td></tr><tr><td>Retail</td><td>1.30x</td></tr><tr><td>Total</td><td>1.64x</td></tr></table>")

    class Site(FakeSite):
        def get(self, name, url):
            if name == "ipowatch_subscription":
                return FetchResult(True, 200, sub_page, "")
            return super().get(name, url)

    payload, info = w.refresh(Site(table=_dash_page()), path, NOW2)
    supreet = next(i for i in payload["items"] if i["n"] == "Supreet Chemicals")
    assert supreet["sub"]["q"] == 1.69 and supreet["sub"]["r"] == 1.3 and supreet["sub"]["t"] == 1.64
    again, _ = w.refresh(FakeSite(table=_dash_page(), ok=True), path, NOW2)                       # a later run that cannot read the page keeps it
    assert next(i for i in again["items"] if i["n"] == "Supreet Chemicals")["sub"]["q"] == 1.69


def test_two_pages_of_the_source_that_disagree_leave_one_headline_and_no_split(tmp_path):
    sub_page = ("<table><tr><th>Category</th><th>Subscription (x)</th></tr><tr><td>QIB (Ex. Anchor)</td><td>0.33x</td></tr>"
                "<tr><td>Retail</td><td>0.33x</td></tr><tr><td>Total</td><td>0.30x</td></tr></table>")   # the dashboard says 1.64x

    class Site(FakeSite):
        def get(self, name, url):
            if name == "ipowatch_subscription":
                return FetchResult(True, 200, sub_page, "")
            return super().get(name, url)

    payload, info = w.refresh(Site(table=_dash_page()), str(tmp_path / "ipos.json"), NOW2)
    supreet = next(i for i in payload["items"] if i["n"] == "Supreet Chemicals")
    assert supreet["sub"] == {"t": 1.64, "asof": "2026-12-23"} and info["subscription_conflicts"] >= 1
