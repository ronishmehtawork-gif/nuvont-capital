"""NSE block deals for the Team Watchlist, offline: how the daily file is read (client, side, quantity, price, value in crore),
how a deal is kept once, and how the sync fetches, stores, corrects and prunes them. No network, no Supabase. Every symbol, client
and figure here is invented."""
from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from radar import watchlist_blocks as wb
from radar import watchlist_net as wn
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_sync import IST, NOW, MemStore, Web, routes, run, world
from tests.watchlist_fakes import FakeResp, FakeWeb

TODAY = date(2026, 12, 1)
EVENING = datetime(2026, 12, 1, 19, 0, tzinfo=IST)          # after NSE's evening publish
HEAD = "Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks"
URL_FRAGMENT = "nsearchives.nseindia.com/content/equities/block.csv"


def deal(sym="RELIANCE", day="01-DEC-2026", client="Demo Fund A", side="BUY", qty="1250000", price="612.35", name="Demo Name Ltd"):
    return f'{day},{sym},{name},"{client}",{side},{qty},{price},-'


def blk(*rows, head=HEAD) -> str:
    return head + "\n" + "\n".join(rows) + "\n"


def net_for(body=None, status=200):
    web = FakeWeb({URL_FRAGMENT: FakeResp(status, body if body is not None else "", "text/csv")})
    return wn.Net(web, sleep=lambda _x: None), web


# ================================================================================================ reading the file ===

def test_a_deal_is_read_with_client_side_quantity_price_and_its_value_in_crore():
    p = wb.parse_blocks(blk(deal()), TODAY)
    assert p.layout and p.rejected == 0 and len(p.rows) == 1
    r = p.rows[0]
    assert (r["ticker"], r["deal_on"], r["client"], r["side"], r["quantity"], r["price"]) == ("RELIANCE", "2026-12-01", "Demo Fund A", "BUY", 1_250_000, 612.35)
    assert r["value_cr"] == 76.5438, "12,50,000 shares x Rs 612.35 = Rs 76,54,37,500 = 76.54375 crore, rounded half-up"
    assert re.fullmatch(r"[0-9a-f]{64}", r["source_hash"])


@pytest.mark.parametrize("qty,price,crore", [
    ("500000", "20.00", 1.0),                    # exactly one crore
    ("100", "50.00", 0.0005),                    # Rs 5,000 stays a fraction of a crore, not zero
    ("2500000", "1200.50", 300.125),
    ("1", "0.05", 0.0),                          # below a ten-thousandth of a crore: zero crore, but a real deal
    ("33333", "10.25", 0.0342),                  # 0.03416... rounds to 0.0342
])
def test_the_value_is_quantity_times_price_in_crore_to_four_places(qty, price, crore):
    assert wb.parse_blocks(blk(deal(qty=qty, price=price)), TODAY).rows[0]["value_cr"] == crore


def test_every_value_matches_exact_half_up_arithmetic_for_hundreds_of_random_deals_and_the_ties():
    rng = random.Random(11)
    cases = [(5, "100.01"), (500, "1.00"), (250, "2.00"), (12_345, "0.05"), (3_333_333, "299.99"), (99_999_999_999, "9999999.99")]
    cases += [(rng.randint(1, 80_000_000), f"{rng.uniform(0.05, 9_999):.2f}") for _ in range(500)]
    for q, price in cases:
        paise = int(Decimal(price) * 100)
        exact = (q * paise * 2 + 100_000) // 200_000           # q x paise / 1e9 crore, to four places, half-up, in integers
        assert wb.value_cr(q, Decimal(price)) == Decimal(exact) / 10_000, (q, price)


def test_a_price_beyond_two_places_is_rounded_half_up_once_before_the_value_is_worked_out():
    r = wb.parse_blocks(blk(deal(price="612.345")), TODAY).rows[0]
    assert r["price"] == 612.35 and r["value_cr"] == 76.5438


@pytest.mark.parametrize("price", ["-", "", "  ", "NA", "n/a", "NIL", "abc", "1e5", "-5", "0", "0.00", "99999999999"])
def test_a_missing_or_unreadable_price_is_null_and_so_is_the_value_never_zero(price):
    r = wb.parse_blocks(blk(deal(price=price)), TODAY).rows[0]
    assert r["price"] is None and r["value_cr"] is None


def test_columns_are_found_by_their_headings_not_their_position():
    head = "Remarks,Trade Price / Wght. Avg. Price,Quantity Traded,Buy/Sell,Client Name,Security Name,Symbol,Date"
    body = '-,612.35,"12,50,000",SELL,"Demo Fund B",Demo Ltd,SMARTEN,01-DEC-2026'
    r = wb.parse_blocks(head + "\n" + body + "\n", TODAY).rows[0]
    assert (r["ticker"], r["side"], r["quantity"], r["price"], r["client"]) == ("SMARTEN", "SELL", 1_250_000, 612.35, "Demo Fund B")


def test_a_title_line_above_the_headings_and_a_byte_order_mark_are_tolerated():
    text = "﻿Block Deals\n\n" + blk(deal())
    assert len(wb.parse_blocks(text, TODAY).rows) == 1


@pytest.mark.parametrize("text", ["", "Date,Symbol\n01-DEC-2026,ABC\n", "Foo,Bar,Baz\n1,2,3\n", "<html><body>Access Denied</body></html>", "\n\n\n"])
def test_a_file_whose_columns_are_not_recognised_stores_nothing_and_says_so(text):
    p = wb.parse_blocks(text, TODAY)
    assert not p.layout and not p.rows


def test_a_heading_row_with_no_deals_is_a_real_file_with_nothing_in_it():
    p = wb.parse_blocks(HEAD + "\n", TODAY)
    assert p.layout and not p.rows and p.rejected == 0


def test_rows_that_cannot_be_read_as_a_deal_are_counted_and_the_rest_are_kept():
    rows = [deal(), deal(side="HOLD"), deal(qty="0"), deal(qty="-5"), deal(qty="1e9"), deal(qty="abc"), deal(day="31-FEB-2026"), deal(day="not a date"),
            deal(day="01-DEC-2027"), deal(day="01-JAN-2020"), deal(sym="500325"), deal(sym="bad symbol!"), deal(sym=""), deal(qty="100000000001"),
            deal(client="Demo Fund C", qty="3000")]
    p = wb.parse_blocks(blk(*rows), TODAY)
    assert [r["client"] for r in p.rows] == ["Demo Fund A", "Demo Fund C"] and p.rejected == 13


def test_a_lowercase_symbol_and_the_usual_date_spellings_are_accepted():
    rows = [deal(sym="reliance", day="01-Dec-2026"), deal(sym="ABC", day="01-12-2026", client="B"), deal(sym="XYZ", day="2026-12-01", client="C")]
    assert [(r["ticker"], r["deal_on"]) for r in wb.parse_blocks(blk(*rows), TODAY).rows] == [("RELIANCE", "2026-12-01"), ("ABC", "2026-12-01"), ("XYZ", "2026-12-01")]


def test_the_exchange_reported_side_is_kept_as_buy_or_sell():
    rows = [deal(side="buy", client="A"), deal(side=" SELL ", client="B"), deal(side="B", client="C"), deal(side="S", client="D")]
    assert [r["side"] for r in wb.parse_blocks(blk(*rows), TODAY).rows] == ["BUY", "SELL", "BUY", "SELL"]


def test_two_identical_lines_are_two_deals_and_reading_a_file_twice_gives_the_same_hashes():
    text = blk(deal(), deal(), deal(client="Demo Fund B"))
    a, b = wb.parse_blocks(text, TODAY), wb.parse_blocks(text, TODAY)
    hashes = [r["source_hash"] for r in a.rows]
    assert len(set(hashes)) == 3 and hashes == [r["source_hash"] for r in b.rows]


def test_a_changed_quantity_or_price_is_a_different_deal():
    a = wb.parse_blocks(blk(deal()), TODAY).rows[0]["source_hash"]
    assert a != wb.parse_blocks(blk(deal(qty="1250001")), TODAY).rows[0]["source_hash"]
    assert a != wb.parse_blocks(blk(deal(price="612.36")), TODAY).rows[0]["source_hash"]
    assert a != wb.parse_blocks(blk(deal(side="SELL")), TODAY).rows[0]["source_hash"]


# -------------------------------------------------------------------------------------------- hostile inputs ----

def test_markup_control_characters_and_endless_names_become_plain_short_text():
    rows = [deal(client="<script>alert(1)</script>Demo Fund"), deal(client="Demo​\x07 Fund\x00 X", qty="2"), deal(client="N" * 5000, qty="3"),
            deal(client="=SUM(A1:A9)", qty="4"), deal(client="Line one\nline two", qty="5")]
    clients = [r["client"] for r in wb.parse_blocks(blk(*rows), TODAY).rows]
    assert len(clients) == 5
    assert "<" not in clients[0] and ">" not in clients[0] and clients[0].endswith("Demo Fund")
    assert not re.search(r"[\x00-\x08\x0b-\x1f​]", clients[1])
    assert len(clients[2]) <= wb.MAX_CLIENT
    assert clients[3].startswith("="), "kept as text: the page writes it with textContent and never as a formula"
    assert "\n" not in clients[4]


@pytest.mark.parametrize("name", ["-", "", "  ", "NA"])
def test_a_missing_client_name_is_none_not_a_dash(name):
    assert wb.parse_blocks(blk(deal(client=name)), TODAY).rows[0]["client"] is None


def test_a_deal_worth_more_than_the_largest_possible_is_a_typing_error_and_is_left_out():
    p = wb.parse_blocks(blk(deal(qty="99999999999", price="9999999.00"), deal(client="ok")), TODAY)
    assert [r["client"] for r in p.rows] == ["ok"] and p.rejected == 1


def test_only_the_first_few_thousand_rows_of_any_file_are_read():
    rows = [deal(client=f"Fund {i}", qty=str(i + 1)) for i in range(wb.MAX_ROWS + 500)]
    p = wb.parse_blocks(blk(*rows), TODAY)
    assert len(p.rows) + p.rejected == wb.MAX_ROWS


def test_quoting_tricks_do_not_shift_the_columns():
    row = '01-DEC-2026,ABC,"Name, with comma ""quoted""","Fund, Ltd ""A""",BUY,"1,000",50.5,-'
    r = wb.parse_blocks(HEAD + "\n" + row + "\n", TODAY).rows[0]
    assert (r["client"], r["quantity"], r["price"], r["value_cr"]) == ('Fund, Ltd "A"', 1000, 50.5, 0.0051)


def test_a_short_row_is_a_rejected_row_not_a_crash():
    p = wb.parse_blocks(HEAD + "\n01-DEC-2026,ABC\n" + deal(client="ok") + "\n", TODAY)
    assert [r["client"] for r in p.rows] == ["ok"] and p.rejected == 1


# ------------------------------------------------------------------------------------------------ fetching ----

def test_fetch_reads_one_file_with_one_request():
    net, web = net_for(blk(deal(), deal(side="SELL", client="Demo Fund B")))
    parsed, outcome = wb.fetch(net, TODAY)
    assert outcome == "ok" and len(parsed.rows) == 2 and [u for u, _ in web.calls] == [wb.BLOCK_URL]
    assert wb.BLOCK_URL.startswith("https://nsearchives.nseindia.com/"), "the host the end-of-day price file already comes from"


def test_fetch_outcomes_for_an_empty_file_a_missing_file_an_unknown_layout_and_a_site_that_refuses():
    net, _ = net_for(HEAD + "\n")
    assert wb.fetch(net, TODAY)[1] == "empty"
    net, _ = net_for("")
    assert wb.fetch(net, TODAY)[1] == "empty"
    net, _ = net_for("not found", 404)
    assert wb.fetch(net, TODAY) == (None, "missing")
    net, _ = net_for("<html>nothing like it</html>")
    assert wb.fetch(net, TODAY) == (None, "layout")
    for status in (403, 429, 500, 503):
        net, _ = net_for("x", status)
        assert wb.fetch(net, TODAY) == (None, "failed"), status


def test_a_refusal_is_final_for_the_run_and_is_not_worked_around():
    net, web = net_for("Access Denied", 403)
    assert wb.fetch(net, TODAY)[1] == "failed"
    assert wb.fetch(net, TODAY)[1] == "failed"
    assert len(web.calls) == 1, "the host is not asked again after a refusal"
    assert all(not any(h.lower() in ("cookie", "authorization") for h in hdr) for _, hdr in web.calls), "no cookie or login is sent"


# ================================================================================================== the database ===

class BlkStore(MemStore):
    """MemStore plus the block_deals table with the rules the real table has (a stock must exist, a well-formed hash, a side that
    is BUY or SELL, and a value that is quantity x price in crore), and filters and deletes that really filter and delete."""
    KEYS = {**MemStore.KEYS, "block_deals": ("source_hash",)}

    def __init__(self, table=True):
        super().__init__()
        if table:
            self.t["block_deals"] = {}

    def _filter(self, rows, params):
        out = list(rows)
        for k, v in (params or {}).items():
            if k in ("select", "order", "limit", "offset"):
                continue
            op, _, val = v.partition(".")
            if op == "eq":
                out = [r for r in out if str(r[k]) == val]
            elif op == "in":
                wanted = set(val.strip("()").split(","))
                out = [r for r in out if str(r[k]) in wanted]
            elif op == "gte":
                out = [r for r in out if str(r[k]) >= val]
            elif op == "lt":
                out = [r for r in out if str(r[k]) < val]
        order = (params or {}).get("order")
        if order:
            col, _, way = order.partition(".")
            out.sort(key=lambda r: str(r[col]), reverse=way == "desc")
        if (params or {}).get("limit"):
            out = out[: int(params["limit"])]
        return out

    def _check(self, table, row):
        super()._check(table, row)
        if table == "block_deals":
            ok = (row["side"] in ("BUY", "SELL") and re.fullmatch(r"[0-9a-f]{64}", row["source_hash"]) and 0 < row["quantity"] <= 100_000_000_000
                  and (row["price"] is None) == (row["value_cr"] is None) and (row["client"] is None or 1 <= len(row["client"]) <= 160))
            if ok and row["price"] is not None:
                ok = Decimal(str(row["value_cr"])) == wb.value_cr(row["quantity"], Decimal(str(row["price"])))
            if not ok:
                raise ws.StoreError(400, "23514")

    def delete(self, table, params):
        if not params:
            raise ValueError("a delete needs a filter")
        self.deleted.append((table, dict(params)))
        if table == "block_deals":
            gone = {r["source_hash"] for r in self._filter(self.rows(table), params)}
            for h in gone:
                del self.t[table][h]


def blk_world(table=True) -> BlkStore:
    db = BlkStore(table)
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S").stock("ABC", "Abc Limited", "M")
    db.stock("500325", "500325", "B", "BSE")
    for t in ("RELIANCE", "SMARTEN", "500325"):
        db.watch(t)
    return db


def blk_web(text, status=200, **kw) -> Web:
    return Web(routes(**{URL_FRAGMENT: FakeResp(status, text, "text/csv"), **kw}))


def asked(web) -> int:
    return len([1 for u, _ in web.calls if "equities/block.csv" in u])


def stored(db) -> list[dict]:
    return sorted(db.t["block_deals"].values(), key=lambda r: (r["ticker"], r["side"], r["quantity"]))


BOOK = blk(deal(), deal(side="SELL", client="Demo Fund B", qty="1250000", price="612.35"), deal(sym="SMARTEN", client="Demo Fund C", qty="80000", price="145.50"),
           deal(sym="ABC", client="Demo Fund D", qty="10000", price="10.00"), deal(sym="NOSUCH", client="Demo Fund E"))


def test_the_daily_run_stores_each_deal_of_a_known_stock_with_its_crore_value_and_counts_the_rest(capsys):
    db = blk_world()
    code, web = run(db, blk_web(BOOK), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and asked(web) == 1
    rows = stored(db)
    assert [(r["ticker"], r["side"], r["quantity"], r["value_cr"]) for r in rows] == [
        ("ABC", "BUY", 10_000, 0.01), ("RELIANCE", "BUY", 1_250_000, 76.5438), ("RELIANCE", "SELL", 1_250_000, 76.5438), ("SMARTEN", "BUY", 80_000, 1.164)]
    assert "blocks_rows=4" in out and "blocks_unmatched=1" in out and "blocks_ok=1" in out
    assert all(r["deal_on"] == "2026-12-01" and r["price"] is not None for r in rows)


def test_a_deal_for_a_stock_nobody_watches_is_still_kept_because_it_is_a_stock_we_hold():
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    assert any(r["ticker"] == "ABC" for r in stored(db)) and "ABC" not in {i["ticker"] for i in db.t["watchlist_items"]}


def test_a_second_daily_run_with_the_same_file_changes_nothing():
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    before = stored(db)
    run(db, blk_web(BOOK), argv=["--daily"])
    assert stored(db) == before and not [1 for t, k in db.deleted if t == "block_deals" and "source_hash" in k]


def test_the_logs_name_no_stock_no_client_and_no_amount(capsys):
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    out = capsys.readouterr().out
    for needle in ("RELIANCE", "SMARTEN", "Demo Fund", "612.35", "NOSUCH"):
        assert needle not in out, needle


# ---------------------------------------------------------------------------------------------- when it asks ----

def test_a_regular_run_before_the_evening_publish_does_not_ask_at_all():
    db = blk_world()
    code, web = run(db, blk_web(BOOK))                                    # Tuesday 15:00
    assert code == 0 and asked(web) == 0 and not db.t["block_deals"]


def test_a_regular_run_after_the_evening_publish_asks_once_and_then_stops_asking_while_it_holds_the_newest_day():
    db = blk_world()
    _, web = run(db, blk_web(BOOK), now=EVENING)
    assert asked(web) == 1 and len(stored(db)) == 4
    _, web = run(db, blk_web(BOOK), now=EVENING)
    assert asked(web) == 0, "the newest session's deals are held, so nothing more is requested"


def test_a_regular_run_asks_again_the_next_evening():
    db = blk_world()
    run(db, blk_web(BOOK), now=EVENING)
    nxt = EVENING + timedelta(days=1)
    _, web = run(db, blk_web(blk(deal(day="02-DEC-2026", client="Demo Fund Z"))), now=nxt)
    assert asked(web) == 1 and any(r["deal_on"] == "2026-12-02" for r in stored(db)) and len(stored(db)) == 5


def test_the_daily_run_always_asks_even_when_it_holds_the_newest_day():
    db = blk_world()
    run(db, blk_web(BOOK), now=EVENING)
    _, web = run(db, blk_web(BOOK), argv=["--daily"], now=EVENING)
    assert asked(web) == 1


def test_plans_the_history_load_does_not_read_block_deals():
    assert sync.REGULAR.blocks and sync.DAILY.blocks and not sync.HISTORY.blocks


# --------------------------------------------------------------------------------------- when NSE changes a day ----

def test_a_corrected_day_replaces_the_deals_it_corrects_and_does_not_count_them_twice():
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    fixed = blk(deal(qty="1300000"), deal(side="SELL", client="Demo Fund B", qty="1300000"), deal(sym="SMARTEN", client="Demo Fund C", qty="80000", price="145.50"),
                deal(sym="ABC", client="Demo Fund D", qty="10000", price="10.00"))
    run(db, blk_web(fixed), argv=["--daily"])
    rel = [r["quantity"] for r in stored(db) if r["ticker"] == "RELIANCE"]
    assert rel == [1_300_000, 1_300_000] and len(stored(db)) == 4


def test_a_file_that_merely_lacks_rows_removes_nothing():
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    run(db, blk_web(blk(deal())), argv=["--daily"])                      # an early or partial file: one of the four lines
    assert len(stored(db)) == 4


def test_a_later_file_with_extra_deals_adds_them_and_removes_nothing(capsys):
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    more = BOOK + deal(sym="ABC", client="Demo Fund F", qty="20000", price="11.00") + "\n"
    run(db, blk_web(more), argv=["--daily"])
    assert len(stored(db)) == 5


def test_a_deal_with_no_price_is_stored_with_no_value():
    db = blk_world()
    run(db, blk_web(blk(deal(price="-"))), argv=["--daily"])
    r = stored(db)[0]
    assert r["price"] is None and r["value_cr"] is None


# --------------------------------------------------------------------------------------------- when it goes wrong ----

@pytest.mark.parametrize("status,text,note", [(404, "not found", "blocks_missing=1"), (403, "Access Denied", "blocks_failed=1"), (500, "oops", "blocks_failed=1"),
                                              (200, HEAD + "\n", "blocks_empty=1"), (200, "", "blocks_empty=1")])
def test_a_missing_refused_or_empty_file_stores_nothing_and_the_rest_of_the_run_carries_on(capsys, status, text, note):
    db = blk_world()
    code, _ = run(db, blk_web(text, status), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and note in out and not db.t["block_deals"]
    assert db.t["stocks"]["RELIANCE"].get("ltp") is not None, "prices and the other steps still ran"


def test_a_file_in_a_layout_nobody_recognises_stores_nothing_and_says_so_without_naming_anything(capsys):
    db = blk_world()
    code, _ = run(db, blk_web("<html><body>Please enable JavaScript</body></html>"), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and not db.t["block_deals"] and "block deals: the file's columns were not recognised" in out and "blocks_layout=1" in out


def test_without_the_table_the_run_carries_on_as_before_and_the_daily_run_says_so_once(capsys):
    db = blk_world(table=False)
    code, web = run(db, blk_web(BOOK), now=EVENING)
    out = capsys.readouterr().out
    assert code == 0 and "blocks_off=1" in out and "block deals are off" not in out and asked(web) == 0, "the frequent run stays quiet and does not ask NSE"
    assert db.t["stocks"]["RELIANCE"].get("ltp") is not None
    code, web = run(db, blk_web(BOOK), argv=["--daily"])
    out = capsys.readouterr().out
    assert out.count("block deals are off") == 1 and "sql/watchlist_blocks.sql" in out and asked(web) == 0


def test_a_database_that_refuses_the_whole_batch_costs_only_the_bad_rows(capsys):
    db = blk_world()
    rows = [deal(client="Demo Fund A"), deal(client="Demo Fund B", side="SELL")]
    orig = db._check
    def picky(table, row):
        orig(table, row)
        if table == "block_deals" and row["client"] == "Demo Fund A":
            raise ws.StoreError(400, "23514")
    db._check = picky
    run(db, blk_web(blk(*rows)), argv=["--daily"])
    assert [r["client"] for r in stored(db)] == ["Demo Fund B"] and "rows_rejected=1" in capsys.readouterr().out


def test_a_database_outage_during_the_step_is_reported_and_the_run_continues(capsys):
    db = blk_world()
    run(db, blk_web(BOOK), argv=["--daily"])
    before = stored(db)
    capsys.readouterr()
    db.fail = ws.StoreError(503, "PGRST000")
    code, _ = run(db, blk_web(BOOK), argv=["--daily"])
    out = capsys.readouterr().out
    assert code in (0, 1) and stored(db) == before
    for needle in ("RELIANCE", "SMARTEN", "Demo Fund", "612.35"):
        assert needle not in out, needle


# ------------------------------------------------------------------------------------------------ keeping it small ---

def test_the_daily_run_deletes_deals_older_than_one_hundred_and_eighty_days_and_only_those():
    db = blk_world()
    cut = TODAY - timedelta(days=wb.KEEP_DAYS)
    for i, d in enumerate((cut - timedelta(days=40), cut - timedelta(days=1), cut, cut + timedelta(days=1), TODAY - timedelta(days=1))):
        db.upsert("block_deals", [{"ticker": "RELIANCE", "deal_on": d.isoformat(), "client": f"Old {i}", "side": "BUY", "quantity": 1000 + i, "price": 10.0, "value_cr": 0.001,
                                   "source_hash": f"{i:064x}"}], "source_hash", ignore_duplicates=True)
    run(db, blk_web(HEAD + "\n"), argv=["--daily"])
    assert sorted(r["deal_on"] for r in db.t["block_deals"].values()) == [cut.isoformat(), (cut + timedelta(days=1)).isoformat(), (TODAY - timedelta(days=1)).isoformat()]


def test_a_regular_run_never_prunes():
    db = blk_world()
    db.upsert("block_deals", [{"ticker": "RELIANCE", "deal_on": "2026-01-02", "client": "Old", "side": "BUY", "quantity": 1000, "price": 10.0, "value_cr": 0.001, "source_hash": "a" * 64}],
              "source_hash", ignore_duplicates=True)
    run(db, blk_web(HEAD + "\n"), now=EVENING)
    assert len(db.t["block_deals"]) == 1


def test_deals_of_a_day_are_corrected_in_chunks_a_request_can_carry():
    db = blk_world()
    many = [deal(client=f"Fund {i}", qty=str(1000 + i), price="10.00") for i in range(180)]
    run(db, blk_web(blk(*many)), argv=["--daily"])
    assert len(stored(db)) == 180
    run(db, blk_web(blk(*[deal(client=f"Fund {i}", qty=str(2000 + i), price="10.00") for i in range(180)])), argv=["--daily"])
    assert len(stored(db)) == 180 and all(r["quantity"] >= 2000 for r in stored(db))
    deletes = [k for t, k in db.deleted if t == "block_deals" and "source_hash" in k]
    assert len(deletes) == 4 and all(len(k["source_hash"].removeprefix("in.(").rstrip(")").split(",")) <= sync.BLOCK_DELETE_CHUNK for k in deletes)
