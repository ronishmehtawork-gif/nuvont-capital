"""The wording rules for Team call-outs: the page's copy (radar/watchlist_facts.js, WLFacts.CO) must say exactly what the database's does
(sql/watchlist_callouts.sql). Needs Node; the live comparison against PostgreSQL is in test_watchlist_callouts_sql.py."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_watchlist_callouts_sql import ADVICE, CAL, FACTS

NODE = shutil.which("node") or "/opt/node22/bin/node"
pytestmark = pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")
FACTS_JS = Path(__file__).resolve().parent.parent / "radar" / "watchlist_facts.js"


def node(expr: str, arg=None):
    code = f"const W = require({json.dumps(str(FACTS_JS))}); const arg = {json.dumps(arg)}; process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def sql_pattern() -> str:
    """The advice pattern as the SQL file writes it, with the database's word boundary (\\y) read as the page's (\\b)."""
    body = CAL.split("create or replace function public.callout_has_advice")[1].split("~* (", 1)[1].split("), false);")[0]
    parts = re.findall(r"'((?:[^']|'')*)'", body)
    assert len(parts) >= 15
    return "".join(parts).replace("''", "'").replace("|\\y", "|\\y").replace("\\y", "\\b").replace("||", "|").lstrip("|")


def test_the_page_and_the_database_use_the_same_advice_pattern():
    # the SQL strings are glued with || between them, each after the first starting with | : joined, they are the same alternatives
    assert node("W.CO.ADVICE_SRC") == sql_pattern()


def test_the_page_copy_refuses_the_same_phrases_and_allows_the_same_facts_as_the_database():
    got = node("arg.map(t => W.CO.adviceFound(t))", ADVICE + FACTS)
    n = len(ADVICE)
    assert got[:n] == [True] * n, [t for t, g in zip(ADVICE, got[:n]) if not g]
    assert got[n:] == [False] * len(FACTS), [t for t, g in zip(FACTS, got[n:]) if g]


def test_buyback_and_buy_side_are_facts():
    for t in ["Board approved a buyback of ₹250 crore", "Buy-back opens next week", "Block deal: BUY side", "Sell side was a mutual fund", "Time to buy back shares is 15 days"]:
        assert node("W.CO.noteIssue(arg)", t) == "", t


def test_a_note_is_judged_after_its_spaces_are_tidied_and_counted_in_characters():
    assert node("W.CO.tidy(arg)", "  Order   inflow\n\nnoted  ") == "Order inflow noted"
    assert node("W.CO.noteIssue(arg)", "  ab  ") == "short" and node("W.CO.noteIssue(arg)", "abc") == ""
    assert node("W.CO.noteIssue(arg)", "x" * 280) == "" and node("W.CO.noteIssue(arg)", "x" * 281) == "long"
    assert node("W.CO.noteIssue(arg)", "₹" * 280) == "", "280 characters, not 280 bytes"
    assert node("W.CO.noteIssue(arg)", "😀" * 280) == "", "an emoji is one character, as in the database"
    assert node("W.CO.noteIssue(arg)", "Sell     now") == "advice", "spaces cannot hide a phrase"
    assert node("W.CO.noteIssue(arg)", None) == "short"


def test_the_topic_list_is_the_one_the_table_allows():
    sql = re.search(r"topic\s+text not null check \(topic in \(([^)]*)\)\)", CAL).group(1)
    assert node("W.CO.TOPICS.map(t => t[0])") == re.findall(r"'([a-z]+)'", sql)
    assert node("W.CO.NOTE_MIN") == 3 and node("W.CO.NOTE_MAX") == 280 and node("W.CO.OPEN_MAX") == 30 and node("W.CO.KEEP_DAYS") == 180


def test_the_default_list_is_open_recent_and_newest_first_and_new_means_another_members_after_the_last_visit():
    now = 1_700_000_000_000
    day = 864e5
    rows = [
        {"id": 1, "user_id": "a", "created_at": now - 1 * day, "archived_at": None},
        {"id": 2, "user_id": "b", "created_at": now - 2 * day, "archived_at": None},
        {"id": 3, "user_id": "b", "created_at": now - 31 * day, "archived_at": None},      # older than 30 days
        {"id": 4, "user_id": "b", "created_at": now - 1 * day, "archived_at": now},         # archived
        {"id": 5, "user_id": "b", "created_at": now - 0.5 * day, "archived_at": None},
    ]
    # ISO strings, as the database sends them
    iso = lambda r: {**r, "created_at": __import__("datetime").datetime.fromtimestamp(r["created_at"] / 1000, __import__("datetime").timezone.utc).isoformat(),
                     "archived_at": None if r["archived_at"] is None else "2026-12-01T00:00:00+00:00"}
    arg = {"rows": [iso(r) for r in rows], "now": now}
    assert node("W.CO.visible(arg.rows, arg.now).map(r => r.id)", arg) == [5, 1, 2]
    arg["seen"] = now - 1.5 * day
    assert node("W.CO.fresh(arg.rows, 'a', arg.seen, arg.now).map(r => r.id)", arg) == [5], "mine never counts as new; 2 is older than the last visit"
    arg["seen"] = None
    assert node("W.CO.fresh(arg.rows, 'a', arg.seen, arg.now).map(r => r.id)", arg) == [5, 2], "never visited: every other member's open call-out is new"
