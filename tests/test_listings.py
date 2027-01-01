"""New Listings tracker: the debut must stay whole across runs, official NSE figures must replace feed ones, and nothing
may be guessed. The fixtures replay the shapes the live endpoints returned for the 27 Nov 2026 debuts (Mahanadi Coalfields,
Watrana Rentals)."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from radar import bhav, listings
from radar.http import FetchResult

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(autouse=True)
def small_masters(monkeypatch):
    # the fixtures are a few rows long; the real floors only exist to reject stub files
    monkeypatch.setattr(listings, "MIN_MAIN_ROWS", 1)
    monkeypatch.setattr(listings, "MIN_SME_ROWS", 1)


def ist(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=IST)


def epoch(y, mo, d, h, mi):
    return int(ist(y, mo, d, h, mi).timestamp())


def yahoo(bars):
    """bars: [(epoch, o, h, l, c, v)] -> a Yahoo chart response body."""
    return json.dumps({"chart": {"result": [{
        "timestamp": [b[0] for b in bars],
        "indicators": {"quote": [{
            "open": [b[1] for b in bars], "high": [b[2] for b in bars], "low": [b[3] for b in bars],
            "close": [b[4] for b in bars], "volume": [b[5] for b in bars]}]},
    }]}})


def quarter_hours(y, mo, d, prices, vol=1000, start=(9, 15)):
    out, h, mi = [], *start
    for p in prices:
        out.append((epoch(y, mo, d, h, mi), p, p + 0.5, p - 0.5, p, vol))
        mi += 15
        if mi == 60:
            h, mi = h + 1, 0
    return out


BHAV_HEAD = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, "
             "TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER")
BHAV_27 = "\n".join([
    BHAV_HEAD,
    "20MICRONS, EQ, 27-Nov-2026, 176.43, 176.00, 180.00, 176.00, 180.00, 178.83, 178.53, 28814, 51.44, 948, 17672, 61.33",
    "MAHACOAL, EQ, 27-Nov-2026, 136.00, 134.00, 137.89, 130.75, 132.77, 132.50, 135.14, 138286234, 186879.28, 330394, 78425084, 56.71",
    "WATRANA, ST, 27-Nov-2026, 245.00, 243.00, 254.50, 230.90, 250.20, 251.00, 244.86, 2337000, 5722.45, 2217, 2299200, 98.38",
])
BANDS = "Symbol,Series,Security Name,Band,Remarks\nWATRANA,ST,WATRANA RENTALS LIMITED,5,\"-\"\nMAHACOAL,EQ,MAHANADI COALFIELDS LIMITED,20,\"-\"\n"
MAIN_CSV = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\nMAHACOAL,Mahanadi Coalfields Limited,EQ,27-NOV-2026,2,1,INE03K401026,2\n"
SME_CSV = ("SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE,\n"
           "WATRANA,Watrana Rentals Limited,ST,27-Nov-26,10,INE11NS01011,10,\n"
           "IEML-RE1,Indian Emulsifiers Limited-RE,ST,16-Nov-26,10,INE0RRU20024,10,\n")
SME_STUB = "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\nTHEJO,Thejo Engineering Limited,SM,18-SEP-2012,10,300,INE121N01019,10\n"


class Net:
    """Answers by URL fragment. `daily` / `m15` map a Yahoo symbol to a response body; `bhav` maps ddmmyyyy to a file."""

    def __init__(self, daily=None, m15=None, bhav_days=None, bands=None, sme=SME_CSV, main=MAIN_CSV):
        self.daily, self.m15, self.bhav_days, self.bands = daily or {}, m15 or {}, bhav_days or {}, bands or {}
        self.sme, self.main = sme, main
        self.calls = []

    def get(self, name, url):
        self.calls.append(url)
        if "EQUITY_L.csv" in url and "SME" not in url:
            return FetchResult(True, 200, self.main, "")
        if "SME_EQUITY_L" in url:
            if "emerge" in url:
                return FetchResult(True, 200, self.sme, "")
            return FetchResult(True, 200, SME_STUB, "")
        if "sec_bhavdata_full_" in url:
            key = url.rsplit("_", 1)[1].split(".")[0]
            body = self.bhav_days.get(key)
            return FetchResult(True, 200, body, "") if body else FetchResult(False, 404, "", "HTTP 404")
        if "sec_list_" in url:
            key = url.rsplit("_", 1)[1].split(".")[0]
            body = self.bands.get(key)
            return FetchResult(True, 200, body, "") if body else FetchResult(False, 404, "", "HTTP 404")
        if "chart/" in url:
            sym = url.split("chart/")[1].split("?")[0].replace("%2F", "/")
            table = self.m15 if "interval=15m" in url else self.daily
            body = table.get(sym)
            return FetchResult(True, 200, body, "") if body else FetchResult(False, 404, "", "HTTP 404")
        return FetchResult(False, 404, "", "HTTP 404")


def setup(tmp_path, name="Mahanadi Coalfields Limited", seg="M", ip=136.0, sz=8981.12, ls="2026-11-27"):
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"since": "2026-11-26", "ipos": [
        {"n": name, "sg": seg, "bk": ["SBI Capital Markets"], "sz": sz, "ip": ip, "ls": ls}]}))
    return dict(path=str(tmp_path / "listings.json"), ledger_path=str(ledger),
                overrides_path=str(tmp_path / "ov.json"), symbols_path=str(tmp_path / "syms.json"))


def run(net, kw, now):
    payload, info = listings.refresh(net, now=now, **kw)
    return payload, info


def test_a_session_the_daily_feed_dropped_is_rebuilt_from_the_15_minute_bars(tmp_path):
    # Probe: Yahoo's daily series for the debut held only Monday, while the 15-minute window still held Friday.
    fri = quarter_hours(2026, 11, 27, [134.0, 133.0, 132.0, 131.0, 132.5], vol=2_000_000)
    mon = quarter_hours(2026, 11, 30, [131.6, 131.9, 132.0], vol=500_000)
    net = Net(daily={"MAHACOAL.NS": yahoo([(epoch(2026, 11, 30, 12, 6), 131.6, 134.68, 129.0, 131.95, 17_432_269)])},
              m15={"MAHACOAL.NS": yahoo(fri + mon)})
    payload, info = run(net, setup(tmp_path), ist(2026, 11, 30, 12, 10))
    item = payload["items"][0]
    assert [s["d"] for s in item["sess"]] == ["2026-11-27", "2026-11-30"]
    assert [s["n"] for s in item["sess"]] == [1, 2] and item["day"] == 2 and item["d1"] is True
    assert item["sess"][0]["src"] == "agg" and item["sess"][1]["src"] == "yh"
    assert item["lo"] == 134.0 and item["lg_pct"] == round((134.0 / 136.0 - 1) * 100, 2)
    assert item["status"] == "live"


def test_stored_sessions_and_15_minute_points_survive_the_feed_window_rolling_forward(tmp_path):
    kw = setup(tmp_path)
    fri = quarter_hours(2026, 11, 27, [134.0, 133.0, 132.0], vol=1_000_000)
    net1 = Net(m15={"MAHACOAL.NS": yahoo(fri)}, daily={"MAHACOAL.NS": yahoo([(epoch(2026, 11, 27, 15, 29), 134.0, 137.0, 130.0, 132.5, 3_000_000)])})
    first, _ = run(net1, kw, ist(2026, 11, 27, 16, 0))
    assert first["items"][0]["day"] == 1 and len(first["items"][0]["pts"]) == 3
    # next week the feed has moved on and no longer returns Friday at all
    mon = quarter_hours(2026, 11, 30, [131.6, 131.9], vol=400_000)
    net2 = Net(m15={"MAHACOAL.NS": yahoo(mon)}, daily={"MAHACOAL.NS": yahoo([(epoch(2026, 11, 30, 10, 15), 131.6, 133.0, 131.0, 131.9, 800_000)])})
    second, _ = run(net2, kw, ist(2026, 11, 30, 10, 30))
    item = second["items"][0]
    assert [s["d"] for s in item["sess"]] == ["2026-11-27", "2026-11-30"] and item["day"] == 2
    assert len(item["pts"]) == 5 and item["pts"][0][0] == "27 Nov, 09:15"
    assert all(len(p) == 4 for p in item["pts"])


def test_official_nse_figures_replace_the_feed_after_the_close_and_never_get_replaced(tmp_path):
    kw = setup(tmp_path)
    fri = quarter_hours(2026, 11, 27, [134.0, 133.0, 132.5], vol=1_000_000)
    net = Net(m15={"MAHACOAL.NS": yahoo(fri)}, bhav_days={"27112026": BHAV_27}, bands={"27112026": BANDS})
    payload, info = run(net, kw, ist(2026, 11, 27, 19, 10))
    item = payload["items"][0]
    s = item["sess"][0]
    assert s["src"] == "nse" and (s["o"], s["h"], s["l"], s["c"], s["v"]) == (134.0, 137.89, 130.75, 132.5, 138286234)
    assert s["t"] == 1868.79                      # TURNOVER_LACS 186879.28 lakh, shown in crore
    assert item["off"] is True and item["ltp"] == 132.5 and item["turn_cr"] == 1868.79 and item["turn_off"] is True
    assert info["official"] == 1
    # a later feed that disagrees must not touch the official session
    net2 = Net(m15={"MAHACOAL.NS": yahoo(quarter_hours(2026, 11, 27, [1.0, 1.0]))}, bhav_days={"27112026": BHAV_27})
    again, _ = run(net2, kw, ist(2026, 11, 27, 19, 40))
    assert again["items"][0]["sess"][0]["c"] == 132.5 and again["items"][0]["sess"][0]["src"] == "nse"


def test_today_is_not_asked_for_an_official_file_until_the_evening(tmp_path):
    kw = setup(tmp_path)
    net = Net(m15={"MAHACOAL.NS": yahoo(quarter_hours(2026, 11, 27, [134.0, 133.0]))}, bhav_days={"27112026": BHAV_27})
    run(net, kw, ist(2026, 11, 27, 11, 0))
    assert not any("sec_bhavdata_full_27112026" in u for u in net.calls)
    run(net, kw, ist(2026, 11, 27, 17, 30))
    assert any("sec_bhavdata_full_27112026" in u for u in net.calls)


def test_a_missed_day_one_is_backfilled_from_the_official_file_and_numbering_follows_the_listing_date(tmp_path):
    kw = setup(tmp_path, name="Watrana Rentals Limited", seg="S", ip=245.0, sz=75.0)
    mon = quarter_hours(2026, 11, 30, [238.45, 243.2], vol=100_000)
    net = Net(m15={"WATRANA-SM.NS": yahoo(mon)}, daily={"WATRANA-SM.NS": yahoo([(epoch(2026, 11, 30, 11, 49), 238.45, 252.0, 238.45, 243.2, 565200)])},
              bhav_days={"27112026": BHAV_27}, bands={"27112026": BANDS})
    payload, _ = run(net, kw, ist(2026, 11, 30, 11, 55))
    item = payload["items"][0]
    assert item["sym"] == "WATRANA-SM.NS" and item["nsym"] == "WATRANA"
    assert [(s["d"], s["n"], s["src"]) for s in item["sess"]] == [("2026-11-27", 1, "nse"), ("2026-11-30", 2, "yh")]
    assert item["lo"] == 243.0 and item["d1"] is True      # the listing price is Day 1's open, not Monday's 238.45


def test_without_day_one_nothing_is_anchored_on_a_later_open(tmp_path):
    kw = setup(tmp_path, name="Watrana Rentals Limited", seg="S", ip=245.0, sz=75.0)
    mon = quarter_hours(2026, 11, 30, [238.45, 243.2], vol=100_000)
    net = Net(m15={"WATRANA-SM.NS": yahoo(mon)}, daily={"WATRANA-SM.NS": yahoo([(epoch(2026, 11, 30, 11, 49), 238.45, 252.0, 238.45, 243.2, 565200)])})
    payload, info = run(net, kw, ist(2026, 11, 30, 11, 55))
    item = payload["items"][0]
    assert item["d1"] is False and item["day"] == 2          # Monday is the second trading day since Friday's listing
    assert item["lo"] is None and item["lg_pct"] is None and item["o2c_pct"] is None and item["vol_d1"] is None
    assert info["day1_missing"] == ["Watrana Rentals Limited"]


def test_a_ledger_price_that_was_not_an_official_open_is_not_trusted(tmp_path):
    kw = setup(tmp_path, name="Watrana Rentals Limited", seg="S", ip=245.0, sz=75.0)
    ledger = json.loads(open(kw["ledger_path"]).read())
    ledger["ipos"][0]["lp"] = 238.45                          # the old tracker wrote Monday's open here
    open(kw["ledger_path"], "w").write(json.dumps(ledger))
    mon = quarter_hours(2026, 11, 30, [238.45, 243.2])
    net = Net(m15={"WATRANA-SM.NS": yahoo(mon)}, daily={"WATRANA-SM.NS": yahoo([(epoch(2026, 11, 30, 11, 49), 238.45, 252.0, 238.45, 243.2, 565200)])})
    item = run(net, kw, ist(2026, 11, 30, 11, 55))[0]["items"][0]
    assert item["lo"] is None


def test_the_sme_master_in_its_new_layout_is_read_and_a_stub_is_never_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(listings, "MIN_SME_ROWS", 1)
    monkeypatch.setattr(listings, "MIN_MAIN_ROWS", 1)
    rows = listings._parse_nse_csv(SME_CSV, "S")
    assert rows[0] == {"s": "WATRANA", "n": "Watrana Rentals Limited", "sg": "S", "ls": "2026-11-27", "se": "ST"}
    monkeypatch.setattr(listings, "MIN_SME_ROWS", 50)
    cache = str(tmp_path / "syms.json")
    got = listings._load_nse_master(Net(sme=SME_STUB), cache, "2026-11-30")
    assert [r["s"] for r in got] == ["MAHACOAL"]               # the one-row SME stub is rejected, main list kept
    assert "S" not in json.loads(open(cache).read())["seg"]


def test_ancillary_lines_are_never_matched_as_the_equity():
    rows = listings._parse_nse_csv(SME_CSV, "S")
    assert [r["s"] for r in listings._match_rows("Indian Emulsifiers Limited", "2026-11-16", rows)] == []
    assert [r["s"] for r in listings._match_rows("Watrana Rentals Limited", "2026-11-27", rows)] == ["WATRANA"]


def test_the_official_files_are_parsed_in_crore_and_by_their_own_dates():
    rows = bhav.parse_bhav(BHAV_27, date(2026, 11, 27))
    assert rows["WATRANA"]["t"] == 57.22 and rows["MAHACOAL"]["t"] == 1868.79 and rows["WATRANA"]["pc"] == 245.0
    assert bhav.parse_bhav(BHAV_27, date(2026, 11, 26)) == {}   # a file dated for another day is not this day's
    assert bhav.parse_bands(BANDS) == {"WATRANA": 5.0, "MAHACOAL": 20.0}


def test_circuit_flags_use_the_published_band_and_say_nothing_without_one():
    sess = [{"n": 2, "o": 251.0, "h": 251.0, "l": 238.45, "c": 238.45, "pc": 251.0}]
    assert listings._circuit_flag(sess, 245.0, 5.0) == "lower_lock"      # 251 x 0.95 = 238.45
    assert listings._circuit_flag(sess, 245.0, None) == ""
    up = [{"n": 1, "o": 250.0, "h": 257.25, "l": 249.0, "c": 257.25, "pc": 245.0}]
    assert listings._circuit_flag(up, 245.0, 5.0) == "upper_lock"
    assert listings._circuit_flag([{"n": 1, "o": 134.0, "h": 137.89, "l": 130.75, "c": 132.5, "pc": 136.0}], 136.0, 20.0) == ""


def test_churn_counts_shares_traded_against_shares_offered(tmp_path):
    kw = setup(tmp_path)
    net = Net(m15={"MAHACOAL.NS": yahoo(quarter_hours(2026, 11, 27, [134.0, 133.0]))}, bhav_days={"27112026": BHAV_27})
    item = run(net, kw, ist(2026, 11, 27, 19, 0))[0]["items"][0]
    issue_shares = 8981.12 * 1e7 / 136.0
    assert item["churn"] == round(138286234 / issue_shares * 100, 1)


def test_a_holiday_is_recognised_after_repeated_missing_files_and_does_not_shift_day_numbers(tmp_path):
    kw = setup(tmp_path, ls="2026-11-25")
    ledger = json.loads(open(kw["ledger_path"]).read())
    ledger["ipos"][0]["ls"] = "2026-11-25"
    open(kw["ledger_path"], "w").write(json.dumps(ledger))
    bh25 = BHAV_27.replace("27-Nov-2026", "25-Nov-2026")
    bh27 = BHAV_27
    net = Net(bhav_days={"25112026": bh25, "27112026": bh27})   # 26 Nov: no file (holiday)
    for minute in range(3):
        item = run(net, kw, ist(2026, 11, 30, 18, minute))[0]["items"][0]
    assert [(s["d"], s["n"]) for s in item["sess"]] == [("2026-11-25", 1), ("2026-11-27", 2)]


def test_a_failed_feed_keeps_the_last_good_debut(tmp_path):
    kw = setup(tmp_path)
    net = Net(m15={"MAHACOAL.NS": yahoo(quarter_hours(2026, 11, 27, [134.0, 133.0]))}, bhav_days={"27112026": BHAV_27})
    run(net, kw, ist(2026, 11, 27, 19, 0))
    dead = Net()
    payload, info = run(dead, kw, ist(2026, 11, 27, 19, 30))
    item = payload["items"][0]
    assert item["sess"] and item["sess"][0]["src"] == "nse" and item["sym"] == "MAHACOAL.NS"


def test_status_follows_the_clock_even_when_nothing_new_arrives(tmp_path):
    kw = setup(tmp_path)
    net = Net(m15={"MAHACOAL.NS": yahoo(quarter_hours(2026, 11, 30, [131.0, 131.5]))},
              daily={"MAHACOAL.NS": yahoo([(epoch(2026, 11, 30, 10, 0), 131.0, 132.0, 130.5, 131.5, 100000)])})
    assert run(net, kw, ist(2026, 11, 30, 11, 0))[0]["items"][0]["status"] == "live"
    assert run(Net(), kw, ist(2026, 11, 30, 16, 30))[0]["items"][0]["status"] == "active"


def test_nothing_is_invented_when_no_price_exists(tmp_path):
    kw = setup(tmp_path)
    payload, info = run(Net(), kw, ist(2026, 11, 30, 11, 0))
    item = payload["items"][0]
    assert item["sess"] == [] and item["status"] == "awaiting" and "ltp" not in item and "turn_cr" not in item
    assert info["awaiting_price"] == ["Mahanadi Coalfields Limited"]


def test_a_listing_is_not_measured_against_a_grey_market_premium_of_exactly_zero():
    """The source writes ₹0 both for a flat issue and for one with no grey market deals, so a zero is 'no quote', never a number to beat."""
    sess = [{"d": "2026-11-27", "n": 1, "o": 150.0, "h": 160.0, "l": 148.0, "c": 155.0, "v": 1000, "t": 1.5, "chg": 3.3, "src": "nse"}]
    now = ist(2026, 11, 27, 18, 0)

    def entry(gmp_pct):
        base = {"n": "Quiet Issue Limited", "sg": "M", "ls": "2026-11-27", "ip": 100.0, "sz": 50.0, "gmp": 0.0 if gmp_pct == 0 else 5.0, "gmp_pct": gmp_pct}
        return listings._build_entry(base, "QUIET", "QUIET", sess, [], True, None, now)

    assert entry(0.0)["lg_pct"] == 50.0 and entry(0.0)["gmp_diff"] is None
    assert entry(None)["gmp_diff"] == 45.0, "a quote worked out from the rupee premium is still measured"
    assert entry(8.0)["gmp_diff"] == 42.0


# ---- wrong tickers: the 1 Jan 2027 audit found five debuts tracking another company's price (EMS Ltd for Ecofuel Systems, ITI Ltd
# for Harit Industries and Govindah Nutrition, Aptech for Paptech Corp, T T Ltd for NDR InvIT Trust) ----

def test_a_short_name_is_never_found_inside_a_longer_one():
    for ipo, nse in (("Ecofuel Systems", "EMS Limited"), ("Govindah Nutrition", "ITI Limited"), ("Harit Industries", "ITI Limited"),
                     ("Paptech Corp", "Aptech Limited"), ("NDR InvIT Trust", "T T Limited")):
        assert not listings._names_match(ipo, nse), (ipo, nse)
    for ipo, nse in (("Eco Fuel Systems (India) Limited", "Ecofuel Systems"), ("Hotel Polo Towers IPO", "Hotel Polo Towers Limited"),
                     ("Harit Industries", "Harit Industries Limited"), ("Anjali Labtech", "Anjali LabTech Limited")):
        assert listings._names_match(ipo, nse), (ipo, nse)


def test_a_stock_that_has_traded_for_years_is_not_the_debut_even_with_a_similar_name():
    rows = [{"s": "ITI", "n": "ITI Limited", "sg": "M", "ls": "2003-09-15", "se": "EQ"},
            {"s": "HARITIND", "n": "Harit Industries Limited", "sg": "S", "ls": "2026-12-24", "se": "ST"},
            {"s": "HARITOLD", "n": "Harit Industries Limited", "sg": "M", "ls": "2011-05-02", "se": "EQ"}]
    assert [r["s"] for r in listings._match_rows("Harit Industries", "2026-12-24", rows)] == ["HARITIND"]
    assert listings._match_rows("Harit Industries", "2026-12-24", rows[:1]) == []
    assert [r["s"] for r in listings._match_rows("Harit Industries", "2026-12-24", rows, skip={"HARITIND"})] == []


def test_a_company_named_with_and_without_ipo_is_one_debut(tmp_path):
    assert listings._strict_key("Hotel Polo Towers IPO") == listings._strict_key("Hotel Polo Towers Limited")
    assert listings._strict_key("IPO Trading Limited") != listings._strict_key("Trading Limited")   # only a trailing IPO is dropped


def test_a_symbol_first_traded_years_ago_is_refused_by_the_chart_itself():
    old = json.dumps({"chart": {"result": [{"meta": {"firstTradeDate": epoch(2003, 9, 15, 9, 15)}}]}})
    new = json.dumps({"chart": {"result": [{"meta": {"firstTradeDate": epoch(2026, 11, 27, 9, 15)}}]}})
    assert listings._traded_long_before(old, date(2026, 11, 27)) is True
    assert listings._traded_long_before(new, date(2026, 11, 27)) is False
    assert listings._traded_long_before("not json", date(2026, 11, 27)) is False      # a feed that does not say is not an accusation


def test_the_first_official_previous_close_must_be_the_issue_price():
    ok = [{"d": "2026-11-27", "src": "nse", "pc": 136.0}]
    assert listings._debut_consistent(ok, 136.0) and listings._debut_consistent(ok, 140.0)        # a price set a little under the band is fine
    assert not listings._debut_consistent([{"d": "2026-11-27", "src": "nse", "pc": 176.43}], 136.0)
    assert listings._debut_consistent([{"d": "2026-11-27", "src": "yh"}], 136.0)                   # a feed session has no previous close: cannot be told
    assert listings._debut_consistent([], 136.0) and listings._debut_consistent(ok, None)


def test_a_wrong_ticker_kept_from_an_earlier_run_is_dropped_and_the_right_one_found(tmp_path):
    kw = setup(tmp_path)
    wrong = {"n": "Mahanadi Coalfields Limited", "sg": "M", "ls": "2026-11-27", "ip": 136.0, "sym": "20MICRONS.NS", "nsym": "20MICRONS",
             "sc": "Coal", "x": "NSE", "status": "live",
             "sess": [{"d": "2026-11-27", "o": 176.0, "h": 180.0, "l": 176.0, "c": 178.83, "v": 28814, "src": "nse", "pc": 176.43, "n": 1, "t": 0.5}]}
    (tmp_path / "listings.json").write_text(json.dumps({"updated": "x", "items": [wrong]}))
    fri = quarter_hours(2026, 11, 27, [134.0, 133.0, 132.5], vol=1_000_000)
    net = Net(m15={"MAHACOAL.NS": yahoo(fri)}, daily={"MAHACOAL.NS": yahoo([(epoch(2026, 11, 27, 15, 29), 134.0, 137.0, 130.0, 132.5, 3_000_000)])})
    payload, info = run(net, kw, ist(2026, 11, 27, 16, 0))
    item = payload["items"][0]
    assert item["nsym"] == "MAHACOAL" and item["sym"] == "MAHACOAL.NS"
    assert item["sess"][0]["c"] == 132.5 and item["sess"][0]["src"] != "nse"        # the other company's official session is gone
    assert "20MICRONS" in item["bad"] and "20MICRONS.NS" in item["bad"]
    assert item["sc"] == "Coal"                                                       # what the debut kept about itself survives
    assert info["wrong_symbols_dropped"] == 1


def test_a_debut_with_no_trustworthy_ticker_shows_awaiting_not_another_price(tmp_path):
    kw = setup(tmp_path, name="Govindah Nutrition Limited", seg="S", ip=178.0)
    net = Net(daily={"ITI.NS": yahoo([(epoch(2026, 11, 27, 15, 29), 247.0, 250.0, 245.0, 248.0, 900_000)])})
    payload, info = run(net, kw, ist(2026, 11, 27, 16, 0))
    item = payload["items"][0]
    assert item["sess"] == [] and item["status"] == "awaiting" and not item.get("ltp")
    assert info["priced"] == 0


def test_an_unmatched_debut_makes_the_symbol_lists_be_read_again_but_not_every_run(tmp_path):
    kw = setup(tmp_path, name="Brand New Listing Limited", ip=100.0)
    net = Net()
    run(net, kw, ist(2026, 11, 27, 9, 0))
    first = sum(1 for u in net.calls if "EQUITY_L" in u)
    run(net, kw, ist(2026, 11, 27, 9, 30))            # 30 minutes later: the lists were read a moment ago
    assert sum(1 for u in net.calls if "EQUITY_L" in u) == first
    run(net, kw, ist(2026, 11, 27, 11, 0))            # two hours later: read again, in case the company is in the file by now
    assert sum(1 for u in net.calls if "EQUITY_L" in u) > first


def test_a_missing_issue_price_is_taken_from_the_exchanges_day_one_base_price(tmp_path):
    kw = setup(tmp_path, ip=None)
    fri = quarter_hours(2026, 11, 27, [134.0, 133.0, 132.5], vol=1_000_000)
    net = Net(m15={"MAHACOAL.NS": yahoo(fri)}, bhav_days={"27112026": BHAV_27}, bands={"27112026": BANDS})
    payload, _ = run(net, kw, ist(2026, 11, 27, 19, 10))
    item = payload["items"][0]
    assert item["ip"] == 136.0 and item["lg_pct"] == round((134.0 / 136.0 - 1) * 100, 2)      # the listing gain can be measured now
    # with no official session there is nothing to take it from: it stays unknown, never guessed
    net2 = Net(m15={"MAHACOAL.NS": yahoo(fri)})
    again, _ = run(net2, setup(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ip=None), ist(2026, 11, 27, 11, 0))
    assert again["items"][0]["ip"] is None
