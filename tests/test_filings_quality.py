"""The Filings list keeps itself tidy (radar/site.py): spellings of one company become one row, a name a source wrote in capitals is
cased properly, a missing exchange is read from where the company's own document is kept, official links come before aggregator
links, and a count of what is still wrong is written after every build. Every company and link is invented."""
from __future__ import annotations

import json

import pytest

from radar import run, site
from radar.site import build_companies, group_key, quality_report, tidy_name
from test_site import entry


@pytest.mark.parametrize("raw,want", [
    ("COMMTEL NETWORKS LIMITED", "Commtel Networks Limited"),
    ("S.R.G. NARROW FAB LIMITED", "S.R.G. Narrow Fab Limited"),
    ("TMC TRANSFORMERS (INDIA) LIMITED", "TMC Transformers (India) Limited"),
    ("BOMBAY COATED AND SPECIAL STEELS LIMITED", "Bombay Coated and Special Steels Limited"),
    ("ABC & SONS PVT. LTD.", "ABC & Sons Pvt. Ltd."),
    ("Oswal Cables Limited", "Oswal Cables Limited"),
    ("Mixed CASE Name Ltd", "Mixed CASE Name Ltd"),
    ("", ""),
])
def test_a_name_in_capitals_is_cased_and_a_mixed_case_name_is_never_touched(raw, want):
    assert tidy_name(raw) == want


def test_company_and_co_count_as_one_word_when_two_spellings_are_joined():
    assert group_key("Alpha State Power Distribution Co.Ltd.") == group_key("Alpha State Power Distribution Company Limited")
    assert group_key("Rediff.com India Limited") == group_key("Rediff com India Limited")
    assert group_key("Alpha Power Limited") != group_key("Alpha Power India Limited"), "a different name is not joined"


def test_a_detailed_review_title_prefix_joins_the_company_and_never_names_it():
    from radar.site import strip_noise
    assert strip_noise("Detailed Review VINIR Engineering Limited") == "VINIR Engineering Limited" and strip_noise("Vinir Detailed Review Ltd") == "Vinir Detailed Review Ltd"
    assert group_key("Detailed Review VINIR Engineering Limited") == group_key("VINIR Engineering Limited")
    state = {"seen": {
        "detailed review vinir engineering|drhp_filed": entry("Detailed Review VINIR Engineering Limited", "drhp_filed", exchange=""),
        "vinir engineering|drhp_filed": entry("VINIR ENGINEERING LIMITED", "drhp_filed", exchange=""),
    }}
    rows = build_companies(state)
    assert len(rows) == 1 and rows[0]["n"] == "VINIR Engineering Limited", rows
    only_noisy = build_companies({"seen": {"x|drhp_filed": entry("Detailed Review Solo Works Limited", "drhp_filed", exchange="")}})
    assert [r["n"] for r in only_noisy] == ["Solo Works Limited"], "a lone prefixed name is shown without the prefix"


def test_two_spellings_of_one_company_are_one_row_with_every_filing_kept():
    state = {"seen": {
        "alpha state power distribution co|drhp_filed": entry("Alpha State Power Distribution Co.Ltd.", "drhp_filed", exchange="SEBI"),
        "alpha state power distribution company|approval": entry("Alpha State Power Distribution Company Limited", "approval", exchange=""),
    }}
    rows = build_companies(state)
    assert len(rows) == 1 and rows[0]["n"] == "Alpha State Power Distribution Company Limited" and rows[0]["st"] == ["filed", "approved"]


def test_a_company_only_a_capitals_spelling_is_known_for_is_cased_on_the_page():
    rows = build_companies({"seen": {"commtel networks|drhp_filed": entry("COMMTEL NETWORKS LIMITED", "drhp_filed")}})
    assert rows[0]["n"] == "Commtel Networks Limited"


def test_a_missing_exchange_is_read_from_the_document_host_and_a_sebi_link_does_not_name_one():
    nse = entry("Beta One Limited", "drhp_filed", exchange="", documents=[{"label": "DRHP", "url": "https://nsearchives.nseindia.com/corporate/Beta_DRHP.zip"}])
    emerge = entry("Beta Two Limited", "drhp_filed", exchange="", documents=[{"label": "DRHP", "url": "https://nsearchives.nseindia.com/emerge/corporates/content/Beta_DRHP.zip"}])
    bse = entry("Beta Three Limited", "drhp_filed", exchange="", documents=[{"label": "DRHP", "url": "https://www.bsesme.com/download/1/DRHP.zip"}])
    sebi = entry("Beta Four Limited", "drhp_filed", exchange="SEBI", documents=[{"label": "DRHP", "url": "https://www.sebi.gov.in/sebi_data/attachdocs/x.pdf"}])
    named = entry("Beta Five Limited", "drhp_filed", exchange="BSE", documents=[{"label": "DRHP", "url": "https://nsearchives.nseindia.com/corporate/x.zip"}])
    rows = {r["n"]: r["x"] for r in build_companies({"seen": {f"b{i}|drhp_filed": e for i, e in enumerate([nse, emerge, bse, sebi, named])}})}
    assert rows == {"Beta One Limited": "NSE", "Beta Two Limited": "NSE Emerge", "Beta Three Limited": "BSE SME", "Beta Four Limited": "", "Beta Five Limited": "BSE"}


def test_the_page_link_is_official_first_and_an_aggregator_is_called_unofficial():
    official = entry("Gamma One Limited", "drhp_filed", official_url="https://www.sebi.gov.in/filings/public-issues/gamma.html", sources={"chittorgarh": "https://www.chittorgarh.com/x"})
    doc_only = entry("Gamma Two Limited", "drhp_filed", sources={"ipoplatform": "https://www.ipoplatform.com/ipo/gamma-two/1"},
                     documents=[{"label": "DRHP", "url": "https://www.sebi.gov.in/sebi_data/attachdocs/g2.pdf"}])
    third = entry("Gamma Three Limited", "drhp_filed", sources={"chittorgarh": "https://www.chittorgarh.com/y"})
    rows = {r["n"]: r["p"] for r in build_companies({"seen": {f"g{i}|drhp_filed": e for i, e in enumerate([official, doc_only, third])}})}
    assert rows["Gamma One Limited"][0] == "SEBI page"
    assert rows["Gamma Two Limited"] == ["SEBI document", "https://www.sebi.gov.in/sebi_data/attachdocs/g2.pdf"]
    assert rows["Gamma Three Limited"][0] == "Chittorgarh (unofficial)"


def test_the_quality_report_counts_what_is_still_wrong():
    rows = [{"n": "Alpha Co Ltd", "x": "NSE", "docs": [["DRHP (PDF)", "https://www.sebi.gov.in/a.pdf"]], "p": []},
            {"n": "Alpha Company Limited", "x": "", "docs": [], "p": ["Chittorgarh (unofficial)", "https://www.chittorgarh.com/a"]},
            {"n": "SHOUTING LIMITED", "x": "BSE", "docs": [], "p": ["SEBI page", "https://www.sebi.gov.in/p.html"]}]
    assert quality_report(rows) == {"companies": 3, "duplicate_names": 1, "all_caps_names": 1, "no_venue": 1, "no_official_link": 1}


def test_a_clean_list_reports_nothing_wrong_and_the_counts_reach_the_diagnostics_file(tmp_path, monkeypatch):
    diag = tmp_path / "diag.json"
    monkeypatch.setenv("RADAR_DIAG", str(diag))
    from radar import diag as d
    rows = build_companies({"seen": {"a|drhp_filed": entry("Delta Limited", "drhp_filed", official_url="https://www.sebi.gov.in/d.html")}})
    d.record("filings_quality", quality_report(rows))
    assert json.loads(diag.read_text())["filings_quality"] == {"companies": 1, "duplicate_names": 0, "all_caps_names": 0, "no_venue": 0, "no_official_link": 0}
