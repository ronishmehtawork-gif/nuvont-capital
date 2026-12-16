"""NSE bulk deals for the Team Watchlist, offline: the real file's layout, how a line is kept once (with the security name it prints), how the sync
reads, stores, corrects and prunes them beside block deals, and the table's rules. No network, no Supabase. Every symbol, client and figure here is invented."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from radar import watchlist_blocks as wb
from radar import watchlist_bulk as wk
from radar import watchlist_net as wn
from radar import watchlist_store as ws
from tests.test_watchlist_blocks import BlkStore, HEAD, TODAY, EVENING, blk, deal
from tests.test_watchlist_sync import MemStore, Web, routes, run
from tests.watchlist_fakes import FakeResp, FakeWeb

FRAG = "nsearchives.nseindia.com/content/equities/bulk.csv"
BLOCK_FRAG = "nsearchives.nseindia.com/content/equities/block.csv"
SQL = Path(__file__).resolve().parent.parent / "sql" / "watchlist_bulk.sql"


def bulk(sym="RELIANCE", day="01-DEC-2026", client="Demo Fund A", side="BUY", qty="540000", price="36.81", name="Demo Name Ltd"):
    return f'{day},{sym},{name},"{client}",{side},{qty},{price},-'


class BulkStore(BlkStore):
    """BlkStore plus a bulk_deals table with the rules the real one has."""
    KEYS = {**BlkStore.KEYS, "bulk_deals": ("source_hash",)}

    def __init__(self, block=True, table=True):
        super().__init__(block)
        if table:
            self.t["bulk_deals"] = {}

    def _check(self, table, row):
        if table == "bulk_deals":
            MemStore._check(self, table, row)
            ok = (row["side"] in ("BUY", "SELL") and re.fullmatch(r"[0-9a-f]{64}", row["source_hash"]) and 0 < row["quantity"] <= 100_000_000_000
                  and (row["price"] is None) == (row["value_cr"] is None) and (row.get("name") is None or 1 <= len(row["name"]) <= 160))
            if ok and row["price"] is not None:
                ok = Decimal(str(row["value_cr"])) == wb.value_cr(row["quantity"], Decimal(str(row["price"])))
            if not ok:
                raise ws.StoreError(400, "23514")
            return
        super()._check(table, row)

    def delete(self, table, params):
        if table == "bulk_deals":
            if not params:
                raise ValueError("a delete needs a filter")
            self.deleted.append((table, dict(params)))
            for h in {r["source_hash"] for r in self._filter(self.rows(table), params)}:
                del self.t[table][h]
            return
        super().delete(table, params)


def world(table=True, block=True) -> BulkStore:
    db = BulkStore(block=block, table=table)
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S").stock("ABC", "Abc Limited", "M")
    for t in ("RELIANCE", "SMARTEN"):
        db.watch(t)
    return db


def web(text, block=HEAD + "\n", status=200) -> Web:
    return Web(routes(**{FRAG: FakeResp(status, text, "text/csv"), BLOCK_FRAG: FakeResp(200, block, "text/csv")}))


def asked(w, frag="equities/bulk.csv") -> int:
    return len([1 for u, _ in w.calls if frag in u])


def stored(db) -> list[dict]:
    return sorted(db.t["bulk_deals"].values(), key=lambda r: (r["ticker"], r["side"], r["quantity"]))


FILE = blk(bulk(), bulk(side="SELL", client="Demo Fund B", qty="540000", price="36.79"), bulk(sym="SMARTEN", client="Demo Fund C", qty="80000", price="145.50", name="Smarten Power Systems Limited"),
           bulk(sym="ABC", client="Demo Fund D", qty="10000", price="10.00"), bulk(sym="NOSUCH", client="Demo Fund E"))


# ================================================================================================ reading the file ===
def test_the_live_files_layout_is_read_with_the_security_name_and_a_hash_of_its_own():
    p = wk.parse_bulk(FILE, TODAY)
    assert p.layout and p.rejected == 0 and len(p.rows) == 5
    r = p.rows[0]
    assert (r["ticker"], r["name"], r["deal_on"], r["side"], r["quantity"], r["price"], r["value_cr"], r["client"]) == ("RELIANCE", "Demo Name Ltd", "2026-12-01", "BUY", 540_000, 36.81, 1.9877, "Demo Fund A")
    as_block = wb.parse_blocks(FILE, TODAY).rows[0]
    assert "name" not in as_block and as_block["source_hash"] != r["source_hash"], "a bulk line and a block line can never collide"


def test_the_empty_day_the_exchange_prints_is_an_empty_file_not_a_deal():
    net = wn.Net(FakeWeb({FRAG: FakeResp(200, HEAD + "\nNO RECORDS,,,,,,,\n", "text/csv")}), sleep=lambda _x: None)
    parsed, outcome = wk.fetch(net, TODAY)
    assert outcome == "empty" and not parsed.rows


def test_fetch_reads_the_bulk_file_with_one_request_and_names_the_outcomes():
    w = FakeWeb({FRAG: FakeResp(200, FILE, "text/csv")})
    parsed, outcome = wk.fetch(wn.Net(w, sleep=lambda _x: None), TODAY)
    assert outcome == "ok" and len(parsed.rows) == 5 and len(w.calls) == 1 and "equities/bulk.csv" in w.calls[0][0]
    for status, text, want in ((404, "", "missing"), (403, "", "failed"), (200, "", "empty"), (200, "a,b\n1,2\n", "layout")):
        net = wn.Net(FakeWeb({FRAG: FakeResp(status, text, "text/csv")}), sleep=lambda _x: None)
        assert wk.fetch(net, TODAY)[1] == want


# ================================================================================================== the database ===
def test_the_daily_run_stores_each_bulk_line_of_a_stock_we_hold_with_its_name_and_crore_value(capsys):
    db = world()
    code, w = run(db, web(FILE), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and asked(w) == 1
    assert [(r["ticker"], r["name"], r["side"], r["quantity"], r["value_cr"]) for r in stored(db)] == [
        ("ABC", "Demo Name Ltd", "BUY", 10_000, 0.01), ("RELIANCE", "Demo Name Ltd", "BUY", 540_000, 1.9877), ("RELIANCE", "Demo Name Ltd", "SELL", 540_000, 1.9867),
        ("SMARTEN", "Smarten Power Systems Limited", "BUY", 80_000, 1.164)]
    assert "bulk_rows=4" in out and "bulk_unmatched=1" in out and "bulk_ok=1" in out


def test_bulk_and_block_deals_are_two_tables_read_from_two_files():
    db = world()
    block = blk(deal(sym="RELIANCE", client="Demo Fund Z", qty="1250000", price="612.35"))
    code, w = run(db, web(FILE, block=block), argv=["--daily"])
    assert asked(w) == 1 and asked(w, "equities/block.csv") == 1 and len(db.t["block_deals"]) == 1 and len(db.t["bulk_deals"]) == 4


def test_a_second_run_with_the_same_file_changes_nothing():
    db = world()
    run(db, web(FILE), argv=["--daily"])
    before = stored(db)
    run(db, web(FILE), argv=["--daily"])
    assert stored(db) == before


def test_a_regular_run_waits_for_the_evening_publish_then_asks_once_while_it_holds_the_newest_day():
    db = world()
    _, w = run(db, web(FILE))                                         # Tuesday 15:00
    assert asked(w) == 0 and not db.t["bulk_deals"]
    _, w = run(db, web(FILE), now=EVENING)
    assert asked(w) == 1 and len(stored(db)) == 4
    _, w = run(db, web(FILE), now=EVENING)
    assert asked(w) == 0, "the newest session is held, so nothing more is requested"


def test_the_next_evenings_file_adds_a_new_session_and_keeps_the_earlier_one():
    db = world()
    run(db, web(FILE), now=EVENING)
    nxt = blk(bulk(day="02-DEC-2026", client="Demo Fund N", qty="20000", price="50.00"))
    run(db, web(nxt), now=EVENING + timedelta(days=1))
    assert sorted({r["deal_on"] for r in stored(db)}) == ["2026-12-01", "2026-12-02"]


def test_a_corrected_day_replaces_the_lines_it_corrects_and_a_short_file_removes_nothing():
    db = world()
    run(db, web(blk(bulk(qty="100000", price="10.00"), bulk(side="SELL", client="Demo Fund B", qty="100000", price="10.00"))), argv=["--daily"])
    assert len(stored(db)) == 2
    run(db, web(blk(bulk(qty="100000", price="10.05"), bulk(side="SELL", client="Demo Fund B", qty="100000", price="10.05"))), argv=["--daily"])
    assert sorted(r["price"] for r in stored(db)) == [10.05, 10.05], "the revised lines replace the old ones; nothing is counted twice"
    run(db, web(blk(bulk(qty="100000", price="10.05"))), argv=["--daily"])
    assert len(stored(db)) == 2, "a file that merely lacks a line removes nothing"


def test_a_line_with_no_price_is_stored_with_no_value():
    db = world()
    run(db, web(blk(bulk(price="-"))), argv=["--daily"])
    (r,) = stored(db)
    assert r["price"] is None and r["value_cr"] is None


def test_without_the_table_the_run_carries_on_and_the_daily_run_says_so_once(capsys):
    db = world(table=False)
    code, w = run(db, web(FILE), now=EVENING)
    out = capsys.readouterr().out
    assert code == 0 and "bulk_off=1" in out and "bulk deals are off" not in out and asked(w) == 0
    code, w = run(db, web(FILE), argv=["--daily"])
    out = capsys.readouterr().out
    assert out.count("bulk deals are off") == 1 and "sql/watchlist_bulk.sql" in out and asked(w) == 0


def test_a_missing_refused_or_unrecognised_file_stores_nothing_and_the_run_carries_on(capsys):
    for status, text, note in ((404, "", "bulk_missing=1"), (403, "", "bulk_failed=1"), (200, "x,y\n1,2\n", "bulk_layout=1")):
        db = world()
        code, _ = run(db, web(text, status=status), argv=["--daily"])
        out = capsys.readouterr().out
        assert code == 0 and note in out and not db.t["bulk_deals"] and db.t["stocks"]["RELIANCE"].get("ltp") is not None
    assert "columns were not recognised" in out


def test_the_logs_name_no_stock_no_client_and_no_amount(capsys):
    run(world(), web(FILE), argv=["--daily"])
    out = capsys.readouterr().out
    for word in ("RELIANCE", "SMARTEN", "Demo Fund", "Demo Name", "1.9877", "540000"):
        assert word not in out


def test_the_daily_run_deletes_bulk_deals_older_than_one_hundred_and_eighty_days_and_only_those():
    db = world()
    cut = TODAY - timedelta(days=wk.KEEP_DAYS)
    for i, d in enumerate((cut - timedelta(days=40), cut - timedelta(days=1), cut, cut + timedelta(days=1), TODAY - timedelta(days=1))):
        db.upsert("bulk_deals", [{"ticker": "RELIANCE", "name": None, "deal_on": d.isoformat(), "client": f"Old {i}", "side": "BUY", "quantity": 1000 + i, "price": 10.0,
                                  "value_cr": 0.001, "source_hash": f"{i:064x}"}], "source_hash", ignore_duplicates=True)
    run(db, web(HEAD + "\n"), argv=["--daily"])
    assert sorted(r["deal_on"] for r in db.t["bulk_deals"].values()) == [cut.isoformat(), (cut + timedelta(days=1)).isoformat(), (TODAY - timedelta(days=1)).isoformat()]


def test_a_regular_run_never_prunes_and_the_history_load_does_not_read_bulk_deals():
    db = world()
    db.upsert("bulk_deals", [{"ticker": "RELIANCE", "name": None, "deal_on": "2026-01-02", "client": "Old", "side": "BUY", "quantity": 1000, "price": 10.0, "value_cr": 0.001,
                              "source_hash": "a" * 64}], "source_hash", ignore_duplicates=True)
    run(db, web(HEAD + "\n"), now=EVENING)
    assert len(db.t["bulk_deals"]) == 1
    _, w = run(world(), web(FILE), argv=["--history"])
    assert asked(w) == 0


# ====================================================================================================== the table ===
CODE = "\n".join(re.sub(r"--.*", "", ln) for ln in SQL.read_text(encoding="utf-8").splitlines())


def test_the_table_is_read_only_for_members_and_closed_to_everyone_else():
    assert "create table if not exists public.bulk_deals " in CODE
    assert "alter table public.bulk_deals enable row level security" in CODE
    assert not re.search(r"create policy \w+ on public\.bulk_deals for (insert|update|delete|all)", CODE)
    assert "revoke all on public.bulk_deals from anon, authenticated" in CODE
    assert "grant select on public.bulk_deals to authenticated" in CODE and "grant select, insert, update, delete on public.bulk_deals to service_role" in CODE


def test_the_table_refuses_a_value_that_is_not_quantity_times_price_and_a_bad_side_or_hash():
    assert "check (side in ('BUY', 'SELL'))" in CODE and "check (value_cr is not distinct from round(quantity * price / 10000000, 4))" in CODE
    assert "source_hash ~ '^[0-9a-f]{64}$'" in CODE and "unique" in CODE


def test_every_statement_can_be_run_again_and_nothing_existing_is_touched():
    for stmt in re.findall(r"(?:create|drop|alter)[^;]*;", CODE, re.I):
        if re.match(r"create policy (\w+) ", stmt, re.I):               # a policy has no "if not exists": the drop before it makes it safe to repeat
            assert re.search(rf"drop policy if exists {re.match(r'create policy (\w+)', stmt, re.I).group(1)} on public\.bulk_deals;", CODE, re.I), stmt
            continue
        assert re.search(r"if not exists|if exists|enable row level security", stmt, re.I), stmt
    assert "block_deals" not in CODE and not re.search(r"\bdelete from\b|\btruncate\b|\bdrop table\b", CODE, re.I)
