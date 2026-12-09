"""The Upstox universe sync (radar/upstox_universe.py): the public gzipped instrument files, ISIN-keyed matching and seeding, the
benchmark keys. Nothing here touches the network: the files are built in memory. Every company, symbol and ISIN is invented."""
from __future__ import annotations

import ast
import gzip
import json
import re
from pathlib import Path

import pytest

from radar import upstox_universe as uu
from radar import watchlist_assets as wassets
from radar import watchlist_store as ws
from tests.test_watchlist_sync import MemStore
from tests.watchlist_fakes import FakeResp

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------------------------------------ the files ----

def isin(n: int, kind: str = "01") -> str:
    """An invented equity-share ISIN: INE + 4 characters + the '01' that marks a share + 3 more."""
    return f"INE{n:04d}{kind}{n % 1000:03d}"


def eq(segment, symbol, name, n, token, group, **kw):
    seg = segment.split("_")[0]
    return {"segment": segment, "name": name, "exchange": seg, "isin": kw.pop("isin", isin(n)), "instrument_type": group,
            "instrument_key": f"{segment}|{kw.pop('key_isin', isin(n))}", "trading_symbol": symbol, "exchange_token": str(token),
            "short_name": name, **kw}


def index(segment, name):
    seg = segment.split("_")[0]
    return {"segment": segment, "name": name, "exchange": seg, "instrument_type": "INDEX", "instrument_key": f"{segment}|{name}",
            "trading_symbol": name.upper(), "exchange_token": "26000"}


INDEX_NAMES_NSE = ["Nifty 50", "Nifty Next 50", "Nifty 100", "Nifty Midcap 100", "Nifty Smallcap 100", "India VIX", "Nifty Bank", "Nifty IT",
                   "Nifty Auto", "Nifty Pharma", "Nifty FMCG", "Nifty Metal", "Nifty Energy", "Nifty Realty", "Nifty PSU Bank",
                   "Nifty Financial Services", "Nifty Infra", "Nifty Media"]


def nse_file():
    rows = [
        eq("NSE_EQ", "ALPHA", "ALPHA INDUSTRIES LTD", 1, 111, "EQ"),                 # also on BSE (token 500001)
        eq("NSE_EQ", "BRAVO", "BRAVO BANK LTD", 2, 112, "EQ"),                       # also on BSE (token 500002)
        eq("NSE_EQ", "CHARLIE", "CHARLIE SME LTD", 3, 113, "SM"),                    # NSE SME, not on BSE
        eq("NSE_EQ", "ECHOSME", "ECHO SME ONLY LTD", 5, 115, "SM"),                  # NSE SME that is also on the BSE SME platform
        {**eq("NSE_EQ", "ZETA-BE", "ZETA LTD", 8, 118, "BE")},                       # a symbol written with its series
        {"segment": "NSE_EQ", "name": "A FUND", "isin": "INF000A01010", "instrument_type": "ETF", "instrument_key": "NSE_EQ|INF000A01010",
         "trading_symbol": "FUNDETF", "exchange_token": "9"},                         # not an equity share
        {"segment": "NSE_FO", "name": "ALPHA FUT", "instrument_type": "FUT", "instrument_key": "NSE_FO|55555", "trading_symbol": "ALPHA25DECFUT",
         "exchange_token": "55555", "underlying_symbol": "ALPHA"},
        *[index("NSE_INDEX", n) for n in INDEX_NAMES_NSE],
    ]
    return rows


def bse_file():
    return [
        eq("BSE_EQ", "ALPHAIND", "ALPHA INDUSTRIES LIMITED", 1, 500001, "A"),
        eq("BSE_EQ", "BRAVOBNK", "BRAVO BANK LIMITED", 2, 500002, "B"),
        eq("BSE_EQ", "DELTAMAIN", "DELTA MAIN ONLY LIMITED", 4, 500003, "A"),        # BSE-only, main board
        eq("BSE_EQ", "DELTAMAIN", "DELTA MAIN ONLY LIMITED", 4, 500004, "T"),        # the same ISIN under a second scrip: dropped
        eq("BSE_EQ", "SMEONLY", "SME ONLY LIMITED", 6, 544877, "M"),                 # BSE-only, SME platform
        eq("BSE_EQ", "SMETWO", "SME TWO LIMITED", 7, 544878, "MT"),                  # BSE-only, SME trade-for-trade
        eq("BSE_EQ", "MYSTERY", "MYSTERY GROUP LIMITED", 9, 500009, "QQ"),           # a group letter nobody knows: board left empty
        eq("BSE_EQ", "ECHOSME", "ECHO SME ONLY LIMITED", 5, 544900, "M"),            # dual-listed SME: ISIN is on the NSE list
        {"segment": "BSE_EQ", "name": "A BOND", "isin": "INE0BON07018", "instrument_type": "F", "instrument_key": "BSE_EQ|INE0BON07018",
         "trading_symbol": "BOND", "exchange_token": "700001"},                       # a bond: no equity-share ISIN
        eq("BSE_EQ", "BADCODE", "BAD CODE LIMITED", 10, "12345", "A"),                # a five-digit token: refused
        index("BSE_INDEX", "SENSEX"),
    ]


def gz(rows) -> bytes:
    return gzip.compress(json.dumps(rows).encode("utf-8"))


def many(segment, count, group, start=20_000):
    """Padding for the size checks: `count` more invented equities."""
    base = 500_000 if segment == "BSE_EQ" else 100_000
    return [eq(segment, f"PAD{i}", f"PAD COMPANY {i}", i, base + i, group) for i in range(start, start + count)]


# ----------------------------------------------------------------------------------------------- the parser ----

def test_a_gzipped_file_a_plain_file_and_a_wrapped_file_all_read():
    rows = nse_file()
    assert uu.read_instruments(gz(rows)) == rows
    assert uu.read_instruments(json.dumps(rows).encode()) == rows          # a server that already unzipped it
    assert uu.read_instruments(gz({"data": rows})) == rows


def test_a_broken_file_reads_as_nothing_and_never_raises():
    for blob in (None, b"", b"not json at all", gzip.compress(b"{nope"), gzip.compress(b"42"), gzip.compress(b'"x"'), b"\x1f\x8b\x08garbage"):
        assert uu.read_instruments(blob) is None
    assert uu.read_instruments(gz([1, "x", {"a": 1}, None])) == [{"a": 1}]


def test_an_unzipped_size_over_the_cap_is_refused(monkeypatch):
    monkeypatch.setattr(uu, "MAX_RAW", 1000)
    assert uu.read_instruments(gz(many("NSE_EQ", 200, "EQ"))) is None


def test_only_equity_shares_are_kept_and_the_fields_are_cleaned():
    got = uu.equities(nse_file(), "NSE_EQ")
    assert {e.symbol for e in got} == {"ALPHA", "BRAVO", "CHARLIE", "ECHOSME", "ZETA-BE"}, "no fund, no derivative, no index"
    a = next(e for e in got if e.symbol == "ALPHA")
    assert (a.key, a.isin, a.token, a.group) == (f"NSE_EQ|{isin(1)}", isin(1), "111", "EQ")
    assert uu.equities([{"segment": "NSE_EQ", "isin": isin(1), "instrument_key": "bad key", "trading_symbol": "X", "name": "X"}], "NSE_EQ") == []
    messy = uu.equities([{"segment": "nse_eq", "isin": " ine000a01018 ", "instrument_key": "NSE_EQ|INE000A01018", "trading_symbol": " AB ", "name": "A   B"}], "NSE_EQ")
    assert [(e.isin, e.symbol, e.name) for e in messy] == [("INE000A01018", "AB", "A B")], "stray spaces and case are cleaned"
    for bad in ("INF000A01018", "INE000A07018", "INE000A0101", "", None):
        assert uu.equities([{"segment": "NSE_EQ", "isin": bad, "instrument_key": "NSE_EQ|X1", "trading_symbol": "AB", "name": "A B"}], "NSE_EQ") == []


@pytest.mark.parametrize("group,board", [("M", "SME"), ("MT", "SME"), ("MS", "SME"), ("A", "MAIN"), ("B", "MAIN"), ("T", "MAIN"), ("XT", "MAIN"),
                                         ("Z", "MAIN"), ("QQ", None), ("", None), ("EQ", None)])
def test_the_board_comes_from_the_bse_group_letter(group, board):
    assert uu.board_of({"instrument_type": group}) == board


def test_one_instrument_per_isin_and_the_plainer_group_wins():
    t2t = uu.equities([eq("BSE_EQ", "DELTAMAIN", "DELTA", 4, 500004, "T")], "BSE_EQ")
    plain = uu.equities([eq("BSE_EQ", "DELTAMAIN", "DELTA", 4, 500003, "A")], "BSE_EQ")
    for order in (t2t + plain, plain + t2t):
        assert uu.by_isin(order)[isin(4)].token == "500003"


# ------------------------------------------------------------------------------------------------- the plan ----

def stored():
    """What `stocks` holds before the sync: the NSE list as the symbol refresh seeded it, nothing from BSE, and the 28 benchmarks."""
    rows = [
        {"ticker": "ALPHA", "name": "Alpha Industries Limited", "exchange": "NSE", "segment": "M"},
        {"ticker": "BRAVO", "name": "Bravo Bank Limited", "exchange": "NSE", "segment": "M"},
        {"ticker": "CHARLIE", "name": "Charlie Sme Limited", "exchange": "NSE", "segment": "S"},
        {"ticker": "ECHOSME", "name": "Echo Sme Only Limited", "exchange": "NSE", "segment": "S"},
        {"ticker": "ZETA", "name": "Zeta Limited", "exchange": "NSE", "segment": "M"},
        {"ticker": "GONE", "name": "Gone Limited", "exchange": "NSE", "segment": "M"},             # not in the file any more
    ]
    return [{**r, "asset_class": "EQUITY"} for r in rows] + [{**r, "exchange": "BENCH", "segment": "X"} for r in wassets.rows()]


def plan(stocks=None, nse=None, bse=None):
    return uu.build_plan(stored() if stocks is None else stocks, nse_file() if nse is None else nse, bse_file() if bse is None else bse)


def by_ticker(rows):
    return {r["ticker"]: r for r in rows}


def test_stored_nse_stocks_get_their_isin_and_key_and_the_bse_listing_of_a_dual_listed_one():
    p = plan()
    up = by_ticker(p.updates)
    a = up["ALPHA"]
    assert (a["isin"], a["upstox_key"], a["bse_code"], a["bse_symbol"]) == (isin(1), f"NSE_EQ|{isin(1)}", "500001", "ALPHAIND")
    assert a["name"] == "Alpha Industries Limited" and a["exchange"] == "NSE" and a["segment"] == "M", "every write carries the columns the table checks first"
    assert up["BRAVO"]["bse_code"] == "500002"
    c = up["CHARLIE"]
    assert c["isin"] == isin(3) and "bse_code" not in c, "an NSE-only stock gets no BSE columns"
    assert up["ZETA"]["isin"] == isin(8), "a symbol the file writes with its series (ZETA-BE) still matches"
    assert "GONE" not in up
    assert p.count["nse_rows_unmatched"] == 1


def test_a_dual_listed_company_is_one_row_never_two():
    p = plan()
    seeded = {r["isin"] for r in p.seeds}
    assert not seeded & {isin(1), isin(2), isin(5)}, "ALPHA, BRAVO and ECHOSME are on both exchanges: no BSE-only duplicate"
    assert p.count["dual_listed"] == 3
    echo = by_ticker(p.updates)["ECHOSME"]
    assert echo["bse_code"] == "544900" and echo["upstox_key"].startswith("NSE_EQ|"), "the NSE row takes the BSE SME scrip and keeps the NSE key"


def test_every_bse_only_company_is_seeded_once_by_isin_with_the_right_board():
    p = plan()
    seeds = by_ticker(p.seeds)
    assert set(seeds) == {"500003", "544877", "544878", "500009"}, "a duplicate scrip, a bond and a five-digit token are not seeded"
    sme = seeds["544877"]
    assert sme == {"ticker": "544877", "exchange": "BSE", "segment": "B", "name": "SME ONLY LIMITED", "bse_code": "544877", "bse_symbol": "SMEONLY",
                   "isin": isin(6), "upstox_key": f"BSE_EQ|{isin(6)}", "screener_url": "https://www.screener.in/company/544877/", "board": "SME"}
    assert seeds["544878"]["board"] == "SME"
    assert seeds["500003"]["board"] == "MAIN" and seeds["500003"]["ticker"] == "500003", "the preferred scrip of a repeated ISIN is kept"
    assert "board" not in seeds["500009"], "an unknown group leaves the board for the Screener step"
    assert len({r["isin"] for r in p.seeds}) == len(p.seeds)
    c = p.count
    assert (c["bse_only_new"], c["bse_only_sme"], c["bse_only_main"], c["bse_only_board_unknown"]) == (4, 2, 1, 1)
    assert c["bse_duplicate_isin_dropped"] == 1 and c["bse_bad_scrip_code"] == 1


def test_every_seed_row_passes_the_tables_own_rules():
    for r in plan().seeds:
        assert re.fullmatch(r"[0-9]{6}", r["ticker"]) and r["exchange"] == "BSE" and r["segment"] == "B"
        assert re.fullmatch(r"[A-Z0-9]{12}", r["isin"]) and uu.KEY_RE.match(r["upstox_key"])
        assert 1 <= len(r["name"]) <= 160 and 1 <= len(r["bse_symbol"]) <= 40
        assert r.get("board") in (None, "SME", "MAIN")


def test_a_second_run_finds_nothing_left_to_do():
    first = plan()
    now = {r["ticker"]: dict(r) for r in stored()}
    for r in first.updates + first.seeds + first.bench:
        now.setdefault(r["ticker"], {"asset_class": "EQUITY"}).update(r)
    again = uu.build_plan(list(now.values()), nse_file(), bse_file())
    assert again.updates == [] and again.seeds == [] and again.bench == []


def test_a_bse_row_a_member_added_by_hand_is_filled_in_not_duplicated():
    stocks = stored() + [{"ticker": "544877", "name": "Sme Only Ltd (member)", "exchange": "BSE", "segment": "B", "asset_class": "EQUITY", "bse_code": "544877"}]
    p = plan(stocks)
    assert "544877" not in by_ticker(p.seeds)
    row = by_ticker(p.updates)["544877"]
    assert row["isin"] == isin(6) and row["bse_symbol"] == "SMEONLY" and row["board"] == "SME" and row["name"] == "Sme Only Ltd (member)"


def test_a_stored_isin_blocks_a_second_row_for_the_same_company():
    stocks = stored() + [{"ticker": "700001", "name": "Delta (added earlier)", "exchange": "BSE", "segment": "B", "asset_class": "EQUITY", "isin": isin(4)}]
    assert "500003" not in by_ticker(plan(stocks).seeds)


def test_a_dual_listed_company_with_no_nse_row_yet_is_counted_not_seeded():
    stocks = [s for s in stored() if s["ticker"] != "BRAVO"]
    p = plan(stocks)
    assert isin(2) not in {r["isin"] for r in p.seeds}
    assert p.count["dual_listed_without_nse_row"] == 1


def test_the_benchmark_indices_are_keyed_and_the_commodities_are_not():
    p = plan()
    keys = {r["ticker"]: r["upstox_key"] for r in p.bench}
    assert keys["IDX-NIFTY50"] == "NSE_INDEX|Nifty 50" and keys["IDX-SENSEX"] == "BSE_INDEX|SENSEX" and keys["IDX-INDIAVIX"] == "NSE_INDEX|India VIX"
    assert keys["IDX-NIFTYFINSERV"] == "NSE_INDEX|Nifty Financial Services", "an alias name Upstox uses still maps"
    assert len(keys) == wassets.INDEX_COUNT == 19 and p.count["index_keys_mapped"] == 19
    assert not any(t.startswith("CMD-") for t in keys) and p.count["commodities_mapped"] == 0
    for r in p.bench:                                     # a benchmark row must say what it is on every write
        assert r["exchange"] == "BENCH" and r["segment"] == "X" and r["asset_class"] == "INDEX" and r["unit_label"] == "pts"
        assert uu.KEY_RE.match(r["upstox_key"])


def test_the_yahoo_symbols_stay_exactly_as_they_were():
    before = [(a.ticker, a.yahoo, a.alt) for a in wassets.CATALOG]
    plan()
    assert [(a.ticker, a.yahoo, a.alt) for a in wassets.CATALOG] == before
    assert wassets.BY_TICKER["IDX-NIFTYMID100"].alt == "NIFTY_MIDCAP_100.NS" and wassets.BY_TICKER["IDX-NIFTYFINSERV"].alt == "NIFTY_FIN_SERVICE.NS"
    for r in wassets.rows():
        assert "yahoo" not in r and "^" not in json.dumps(r), "a Yahoo symbol never reaches the database"


def test_mcx_is_counted_and_never_mapped():
    rows = [{"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "GOLD", "instrument_key": "MCX_FO|1"},
            {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "GOLD", "instrument_key": "MCX_FO|2"},
            {"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": "SILVER", "instrument_key": "MCX_FO|3"},
            {"segment": "MCX_FO", "instrument_type": "CE", "underlying_symbol": "GOLD", "instrument_key": "MCX_FO|4"}]
    assert uu.mcx_counts(rows) == {"mcx_futures": 3, "mcx_underlyings": 2}
    assert uu.mcx_counts(None) == {}


# ------------------------------------------------------------------------------------------------- the run ----

class UStore(MemStore):
    broker = True

    def has_rows(self, table, column, where=None):
        if "upstox_key" in column and not self.broker:
            raise ws.StoreError(400, "42703")
        return True


def session(files):
    class S:
        calls: list = []

        def get(self, url, headers=None, timeout=None, stream=False):
            S.calls.append((url, dict(headers or {})))
            name = url.rsplit("/", 1)[-1].split(".")[0]
            blob = files.get(name)
            return Resp(blob) if blob is not None else Resp(b"", 404)
    S.calls = []
    return S()


class Resp:
    def __init__(self, blob, status=200):
        self.status_code, self.blob = status, blob

    def iter_content(self, size):
        for i in range(0, len(self.blob), size):
            yield self.blob[i:i + size]

    def close(self):
        pass


@pytest.fixture(autouse=True)
def small_limits(monkeypatch):
    monkeypatch.setattr(uu, "MIN_NSE_EQUITIES", 3)
    monkeypatch.setattr(uu, "MIN_BSE_EQUITIES", 3)


def world(**kw):
    db = UStore()
    for r in stored():
        if r["exchange"] == "NSE":
            db.stock(r["ticker"], r["name"], r["segment"])
    for r in wassets.rows():
        db.stock(r["ticker"], r["name"], "X", "BENCH", asset_class=r["asset_class"], unit_label=r["unit_label"])
    return db


MCX = [{"segment": "MCX_FO", "instrument_type": "FUT", "underlying_symbol": u, "instrument_key": f"MCX_FO|{i}"} for i, u in enumerate(("GOLD", "GOLD", "SILVER"))]


def run(db, files=None, argv=(), capsys=None):
    files = files if files is not None else {"NSE": gz(nse_file()), "BSE": gz(bse_file()), "MCX": gz(MCX)}
    sess = session(files)
    code = uu.main(list(argv), env={"SUPABASE_URL": "https://abcdefgh.supabase.co", "SUPABASE_SECRET_KEY": "sb_secret_" + "x" * 30}, store=db, session=sess)
    return code, sess


def test_a_run_seeds_the_bse_universe_and_fills_the_nse_rows(capsys):
    db = world()
    code, _ = run(db)
    assert code == 0
    rows = db.t["stocks"]
    assert rows["ALPHA"]["isin"] == isin(1) and rows["ALPHA"]["bse_code"] == "500001" and rows["ALPHA"]["upstox_key"] == f"NSE_EQ|{isin(1)}"
    assert rows["544877"]["board"] == "SME" and rows["544877"]["exchange"] == "BSE" and rows["500003"]["board"] == "MAIN"
    assert rows["IDX-NIFTY50"]["upstox_key"] == "NSE_INDEX|Nifty 50" and "upstox_key" not in rows["CMD-GOLD"]
    assert sum(1 for r in rows.values() if r["exchange"] == "BSE") == 4
    out = capsys.readouterr().out
    for part in ("bse_rows_seeded=4", "rows_filled=5", "benchmarks_keyed=19", "mcx_futures=3", "mcx_underlyings=2"):
        assert part in out, part


def test_a_second_run_writes_nothing_more(capsys):
    db = world()
    run(db)
    before = json.dumps(db.t["stocks"], sort_keys=True)
    puts = len(db.puts)
    assert run(db)[0] == 0
    assert json.dumps(db.t["stocks"], sort_keys=True) == before and len(db.puts) == puts, "idempotent: no write the second time"


def test_the_log_holds_counts_only(capsys):
    run(world())
    out = capsys.readouterr().out
    for word in ("ALPHA", "BRAVO", "SMEONLY", "544877", "500003", "INE000", "NSE_EQ", "BSE_EQ", "Nifty", "SENSEX", "sb_secret", "supabase.co"):
        assert word not in out, word


def test_a_dry_run_writes_nothing(capsys):
    db = world()
    code, _ = run(db, argv=["--dry-run"])
    assert code == 0 and db.puts == []
    assert "dry run" in capsys.readouterr().out


def test_nothing_is_written_when_the_nse_or_the_bse_file_is_missing_or_broken(capsys):
    for files in ({"BSE": gz(bse_file())}, {"NSE": gz(nse_file())}, {"NSE": b"junk", "BSE": gz(bse_file())}, {"NSE": gz(nse_file()), "BSE": gz([])}):
        db = world()
        assert run(db, files)[0] == 1 and db.puts == []
    assert "nothing was written" in capsys.readouterr().out


def test_a_file_far_smaller_than_expected_writes_nothing(monkeypatch, capsys):
    monkeypatch.setattr(uu, "MIN_BSE_EQUITIES", 50)
    db = world()
    assert run(db)[0] == 1 and db.puts == []
    assert "far smaller" in capsys.readouterr().out


def test_the_mcx_file_is_optional(capsys):
    db = world()
    assert run(db, {"NSE": gz(nse_file()), "BSE": gz(bse_file())})[0] == 0
    assert "mcx_file_missing=1" in capsys.readouterr().out and "544877" in db.t["stocks"]


def test_a_database_without_the_broker_columns_is_told_what_to_run(capsys):
    db = world()
    db.broker = False
    assert run(db)[0] == 1 and db.puts == []
    assert "sql/watchlist_broker_and_gate.sql" in capsys.readouterr().out


def test_a_refused_key_stops_the_run_without_printing_it(capsys):
    db = world()
    db.fail = ws.StoreError(401, "")
    with pytest.raises(SystemExit) as e:
        run(db)
    assert "secret key" in str(e.value) and "sb_secret_" not in str(e.value)


def test_one_bad_row_costs_only_itself():
    class Picky(UStore):
        def _check(self, table, row):
            if row.get("ticker") == "544878":
                raise ws.StoreError(400, "23514")
            super()._check(table, row)
    db = Picky()
    for r in stored():
        if r["exchange"] == "NSE":
            db.stock(r["ticker"], r["name"], r["segment"])
    code, _ = run(db)
    assert code == 0 and "544877" in db.t["stocks"] and "544878" not in db.t["stocks"] and "500003" in db.t["stocks"]


def test_it_does_nothing_without_the_settings(capsys):
    assert uu.main([], env={}) == 0
    assert "off" in capsys.readouterr().out


# ----------------------------------------------------------------------------------------------- the fetch ----

def test_the_files_are_fetched_from_upstoxs_public_address_with_no_token():
    sess = session({"BSE": gz(bse_file())})
    assert uu.read_instruments(uu.fetch_file("BSE", sess)) == bse_file()
    (url, headers), = sess.calls
    assert url == "https://assets.upstox.com/market-quote/instruments/exchange/BSE.json.gz"
    assert not any(k.lower() in ("authorization", "cookie", "x-api-key") for k in headers)


def test_a_failed_or_oversized_download_is_none(monkeypatch):
    assert uu.fetch_file("NSE", session({})) is None
    monkeypatch.setattr(uu, "MAX_PACKED", 100)
    assert uu.fetch_file("NSE", session({"NSE": gz(many("NSE_EQ", 300, "EQ"))})) is None

    class Boom:
        def get(self, *a, **k):
            import requests
            raise requests.ConnectionError("down")
    assert uu.fetch_file("NSE", Boom()) is None
    with pytest.raises(ValueError):
        uu.fetch_file("../etc/passwd", session({}))


def test_the_module_needs_nothing_beyond_the_standard_library_and_requests():
    tree = ast.parse((ROOT / "radar" / "upstox_universe.py").read_text(encoding="utf-8"))
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and not n.level:
            mods.add((n.module or "").split(".")[0])
    import sys
    allowed = set(sys.stdlib_module_names) | {"requests", "__future__"}
    assert mods <= allowed, mods - allowed
    assert {"gzip", "json", "requests"} <= mods
    reqs = [re.split(r"[<>=~! ]", line.strip())[0].lower() for line in (ROOT / "requirements.txt").read_text().splitlines() if line.strip() and not line.startswith("#")]
    assert reqs == ["requests", "beautifulsoup4", "pypdf"], "no new package beyond pypdf, which the Research Desk worker reads offer documents with"


def test_the_universe_module_never_sends_a_token():
    tree = ast.parse((ROOT / "radar" / "upstox_universe.py").read_text(encoding="utf-8"))
    doc = ast.get_docstring(tree, clean=False)
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != doc]
    assert not [s for s in strings if re.search(r"UPSTOX_ANALYTICS_TOKEN|authorization|bearer", s, re.I)], "the public files are fetched with no credential"
