"""IPO Platform's merchant-banker and anchor-investor tables: read exactly, kept when a page breaks, merged by firm."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from radar import bankers, directories
from radar.http import FetchResult

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=IST)

MB_HEAD = ('<tr><th>Merchant Banker</th><th>No of IPOs so far</th><th>Total funds raised (Cr.)</th><th>Avg IPO size (Cr.)</th>'
           '<th>Avg Listing Gain (%)</th><th>Avg Subscription (X)</th>{loc}<th></th></tr>')


def mb_row(name, ipos, raised, avg, gain, sub, city=None, link=True, grouped=None):
    shown = grouped if grouped is not None else f"{raised:,.2f}"
    name_cell = (f'<a href="https://www.ipoplatform.com/merchant-banker/{name.lower().replace(" ", "-")}/9" class="font-bold">{name}</a>'
                 if link else name)
    loc = f"<td>{city}</td>" if city is not None else ""
    return (f'<tr><td>{name_cell}</td><td data-order="{ipos}">{ipos}</td><td data-order="{raised}">{shown} </td>'
            f'<td data-order="{avg}">{avg:,.2f} </td><td>{gain} </td><td>{sub}</td>{loc}'
            '<td><a href="https://www.ipoplatform.com/ipo-enquiry?source=x" class="btn">Connect</a></td></tr>')


def mb_page(rows, sme=False):
    head = MB_HEAD.format(loc="<th>Location</th>" if sme else "")
    return f'<html><body><table id="pe-based">{head}{"".join(rows)}</table></body></html>'


def filler(n, sme=False):
    return [mb_row(f"Filler Firm {i}", 3, 30.0 + i, 10.0, 5.5, 4.2, city="Pune" if sme else None) for i in range(n)]


AI_HEAD = ('<tr><th>Investor Name</th><th>Total IPOs</th><th>SME IPOs</th><th>Mainboard IPOs</th>'
           '<th>Total Amount Invested (Cr.)</th><th>Current Value (Cr.)</th></tr>')


def ai_row(name, total, sme, main, invested, current, ret="27%", link="https://www.ipoplatform.com/investors/x"):
    return (f'<tr><td><a href="{link}" class="font-bold">{name}</a></td><td data-order="{total}">{total}</td>'
            f'<td data-order="{sme}">{sme}</td><td data-order="{main}">{main}</td>'
            f'<td data-order="{invested}">{invested:,.2f}</td>'
            f'<td data-order="{current}"> {current:,.2f} <span class="aiy-return text-success"> ({ret}) </span> </td></tr>')


def ai_page(rows):
    return f'<html><body><table id="pe-based">{AI_HEAD}{"".join(rows)}</table></body></html>'


def ai_filler(n):
    return [ai_row(f"Fund {i}", 4, 0, 4, 100.0 + i, 120.0 + i) for i in range(n)]


# ------------------------------------------------------------------------------------------------------- parsing


def test_mainboard_row_is_read_from_the_plain_numbers_not_the_indian_grouping():
    html = mb_page([mb_row("Axis Capital Limited", 204, 547949.37, 2686.03, 246.43, 32.74, grouped="5,47,949.37")])
    (r,) = directories.parse_merchant_bankers(html, "M")
    assert r["n"] == "Axis Capital Limited"
    assert r["u"] == "https://www.ipoplatform.com/merchant-banker/axis-capital-limited/9"
    assert (r["i"], r["r"], r["a"], r["g"], r["x"], r["c"]) == (204, 547949.37, 2686.03, 246.43, 32.74, "")


def test_sme_row_carries_the_city_and_a_negative_listing_gain_keeps_its_sign():
    html = mb_page([mb_row("Hem Securities Limited", 155, 5412.39, 34.92, -12.5, 88.35, city="Jaipur")], sme=True)
    (r,) = directories.parse_merchant_bankers(html, "S")
    assert r["c"] == "Jaipur" and r["g"] == -12.5 and r["r"] == 5412.39


def test_a_blank_subscription_stays_blank_and_is_never_worked_out():
    html = mb_page([mb_row("Quiet Firm", 2, 20.0, 10.0, 3.0, "", city="Surat")], sme=True)
    (r,) = directories.parse_merchant_bankers(html, "S")
    assert r["x"] is None and r["g"] == 3.0


def test_a_link_that_is_not_an_ipoplatform_page_is_dropped_and_a_missing_one_is_skipped():
    bad = mb_row("Evil Firm", 2, 20.0, 10.0, 3.0, 4.0).replace("https://www.ipoplatform.com/merchant-banker/evil-firm/9", "javascript:alert(1)")
    html = mb_page([bad, mb_row("Plain Firm", 2, 20.0, 10.0, 3.0, 4.0, link=False)])
    rows = directories.parse_merchant_bankers(html, "M")
    assert [r["n"] for r in rows] == ["Evil Firm"] and rows[0]["u"] == ""


def test_a_row_without_ipos_or_funds_is_not_a_row():
    html = mb_page([mb_row("Empty Firm", 0, 0.0, 0.0, 0, 0)])
    assert directories.parse_merchant_bankers(html, "M") == []


def test_anchor_investor_row_keeps_both_crore_figures_and_not_the_return():
    (r,) = directories.parse_anchor_investors(ai_page([ai_row("ICICI Group", 162, 0, 162, 12341.1656039, 15714.849785058)]))
    assert r == {"n": "ICICI Group", "u": "https://www.ipoplatform.com/investors/x", "t": 162, "s": 0, "m": 162,
                 "v": 12341.17, "cv": 15714.85}


def test_a_loss_making_investor_is_kept_with_its_two_figures():
    (r,) = directories.parse_anchor_investors(ai_page([ai_row("Keiretsu Forum India", 11, 0, 11, 1144.80, 1126.66, ret="-2%")]))
    assert r["v"] == 1144.8 and r["cv"] == 1126.66


def test_a_page_without_the_table_is_an_error_not_an_empty_list():
    with pytest.raises(directories.DirectoryError):
        directories.parse_merchant_bankers("<html><body>Maintenance</body></html>", "M")
    with pytest.raises(directories.DirectoryError):
        directories.parse_anchor_investors("")


def test_a_table_that_lost_a_required_column_is_an_error():
    html = mb_page([mb_row("X", 1, 1.0, 1.0, 1, 1)]).replace("Total funds raised (Cr.)", "Money")
    with pytest.raises(directories.DirectoryError):
        directories.parse_merchant_bankers(html, "M")


# ---------------------------------------------------------------------------------------------------------- refresh


class Pages:
    """A fetcher that answers each IPO Platform page from a dict; a value of None is a failed fetch."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, name, url):
        self.calls.append(url)
        text = self.pages.get(url)
        return FetchResult(text is not None, 200 if text is not None else 500, text or "", "" if text is not None else "HTTP 500")


def good_pages():
    return {
        directories.MB_PAGES["S"]: mb_page(filler(65, sme=True), sme=True),
        directories.MB_PAGES["M"]: mb_page(filler(65)),
        directories.AI_PAGE: ai_page(ai_filler(310)),
    }


def test_first_good_run_saves_all_three_tables(tmp_path):
    path = str(tmp_path / "d.json")
    data, info = directories.refresh(Pages(good_pages()), path, NOW)
    assert info["ok"] and info["rows"] == {"S": 65, "M": 65, "A": 310}
    saved = json.loads((tmp_path / "d.json").read_text())
    assert saved["unit"] == "Rs crore" and saved["mb"]["S"]["asof"] == "2026-11-30" and len(saved["ai"]["rows"]) == 310
    assert data == saved


def test_a_fresh_copy_is_not_fetched_again_until_it_is_twelve_hours_old(tmp_path):
    path = str(tmp_path / "d.json")
    directories.refresh(Pages(good_pages()), path, NOW)
    quiet = Pages({})
    _, info = directories.refresh(quiet, path, NOW + timedelta(hours=11))
    assert quiet.calls == [] and info["skipped"]
    again = Pages(good_pages())
    directories.refresh(again, path, NOW + timedelta(hours=12, minutes=1))
    assert len(again.calls) == 3


def test_one_broken_page_leaves_its_old_table_and_still_updates_the_others(tmp_path):
    path = str(tmp_path / "d.json")
    directories.refresh(Pages(good_pages()), path, NOW)
    pages = good_pages()
    pages[directories.MB_PAGES["M"]] = None
    pages[directories.AI_PAGE] = ai_page(ai_filler(320))
    data, info = directories.refresh(Pages(pages), path, NOW + timedelta(days=1))
    assert not info["ok"] and "merchant bankers M" in info["note"]
    assert len(data["mb"]["M"]["rows"]) == 65 and data["mb"]["M"]["asof"] == "2026-11-30"
    assert len(data["ai"]["rows"]) == 320 and data["ai"]["asof"] == "2026-12-01"


def test_a_stub_page_with_far_fewer_rows_never_replaces_a_good_table(tmp_path):
    path = str(tmp_path / "d.json")
    directories.refresh(Pages(good_pages()), path, NOW)
    pages = good_pages()
    pages[directories.AI_PAGE] = ai_page(ai_filler(5))
    data, info = directories.refresh(Pages(pages), path, NOW + timedelta(days=1))
    assert "only 5 rows" in info["note"] and len(data["ai"]["rows"]) == 310


def test_nothing_is_saved_when_the_very_first_fetch_fails(tmp_path):
    path = tmp_path / "d.json"
    data, info = directories.refresh(Pages({}), str(path), NOW)
    assert data is None and not info["ok"] and not path.exists()
    assert directories.load(str(path)) is None


def test_a_corrupt_saved_file_is_treated_as_missing(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("{not json")
    data, info = directories.refresh(Pages(good_pages()), str(path), NOW)
    assert info["ok"] and len(data["ai"]["rows"]) == 310


# ----------------------------------------------------------------------------------------------------------- merge


def saved(sme=(), main=(), anchors=()):
    return {"updated": NOW.isoformat(), "mb": {"S": {"asof": "2026-11-30", "rows": list(sme)}, "M": {"asof": "2026-11-29", "rows": list(main)}},
            "ai": {"asof": "2026-11-28", "rows": list(anchors)}}


def row(n, i, r, g=None, x=None, c="", u=""):
    return {"n": n, "u": u, "i": i, "r": r, "a": round(r / i, 2), "g": g, "x": x, "c": c}


def test_one_firm_in_both_segments_becomes_one_row_with_both_sets_of_figures():
    out = directories.merge_merchant_bankers(saved(
        sme=[row("Pantomath Capital Advisors Private Limited", 104, 1680.48, 10.6, 8.86, "Mumbai", "https://www.ipoplatform.com/merchant-banker/p/6")],
        main=[row("Pantomath Capital Advisors Private Limited", 12, 3000.0, 4.0, 20.0)]))
    (e,) = out
    assert e["n"] == "Pantomath Capital Advisors" and e["c"] == "Mumbai" and e["u"].endswith("/6")
    assert e["S"]["i"] == 104 and e["M"]["i"] == 12 and e["M"]["r"] == 3000.0


def test_a_bank_and_its_capital_markets_arm_add_up_exactly_in_one_segment():
    out = directories.merge_merchant_bankers(saved(main=[
        row("Axis Capital Limited", 200, 500000.0, 10.0, 30.0), row("Axis Bank Limited", 8, 4000.0, 20.0, 10.0)]))
    (e,) = out
    assert e["n"] == "Axis Capital" and e["M"]["i"] == 208 and e["M"]["r"] == 504000.0
    assert e["M"]["g"] == 10.38  # (10 x 200 + 20 x 8) / 208, weighted by IPOs managed
    assert e["M"]["a"] == round(504000.0 / 208, 2)


def test_a_combined_average_only_uses_the_rows_that_publish_it():
    out = directories.merge_merchant_bankers(saved(main=[
        row("Axis Capital Limited", 100, 1000.0, g=10.0, x=None), row("Axis Bank Limited", 100, 1000.0, g=30.0, x=5.0)]))
    assert out[0]["M"]["g"] == 20.0 and out[0]["M"]["x"] == 5.0


def test_firm_names_land_on_the_same_cleaned_name_the_filings_use():
    out = directories.merge_merchant_bankers(saved(
        sme=[row("DandA Financial Services Private Limited", 3, 30.0), row("kunvarji finstock private limited", 2, 20.0)],
        main=[row("IIFL Securities Limited", 40, 4000.0)]))
    names = {e["n"] for e in out}
    assert names == {"D&A Financial Services", "Kunvarji Finstock", "IIFL Capital Services"}
    assert bankers.canon("DandA Financial Services Private Limited") == "D&A Financial Services"


def test_firms_are_ordered_by_ipos_managed_then_name():
    out = directories.merge_merchant_bankers(saved(sme=[row("Bravo Advisors Limited", 5, 50.0), row("Alpha Advisors Limited", 5, 50.0), row("Zed Advisors Limited", 9, 90.0)]))
    assert [e["n"] for e in out] == ["Zed Advisors", "Alpha Advisors", "Bravo Advisors"]


def test_load_hands_the_page_merged_firms_anchors_and_the_newest_date(tmp_path):
    path = tmp_path / "d.json"
    path.write_text(json.dumps(saved(sme=[row("Hem Securities Limited", 155, 5412.39)], anchors=[{"n": "ICICI Group", "u": "", "t": 1, "s": 0, "m": 1, "v": 1.0, "cv": 2.0}])))
    got = directories.load(str(path))
    assert got["asof"] == "2026-11-30" and [e["n"] for e in got["mb"]] == ["Hem Securities"] and got["ai"][0]["n"] == "ICICI Group"
