"""Turns a dossier pack (data/research/<slug>.json) into the idempotent seed block of sql/research_desk.sql.

    python -m radar.research_seed            rewrite the seed blocks in sql/research_desk.sql
    python -m radar.research_seed --check    exit 1 if the SQL is out of date with the JSON (the tests run this)

The seed version is a hash of the pack, so editing the JSON and regenerating is all it takes to push a corrected seed; running the SQL again
without a change touches nothing, and an admin's later edits in the uploader are not overwritten.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from . import research_pack

ROOT = Path(__file__).resolve().parent.parent
SQL = ROOT / "sql" / "research_desk.sql"
PACKS = sorted((ROOT / "data" / "research").glob("*.json"))


def canonical(pack: dict) -> str:
    return json.dumps(pack, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pack_hash(pack: dict) -> str:
    return hashlib.sha256(canonical(pack).encode("utf-8")).hexdigest()


def _dollar(text: str) -> str:
    tag = "rd_seed"
    while f"${tag}$" in text:
        tag += "x"
    return f"${tag}$"


def _json(obj) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    q = _dollar(text)
    return f"{q}{text}{q}::jsonb"


def _lit(s) -> str:
    return "null" if s is None else "'" + str(s).replace("'", "''") + "'"


def seed_block(pack: dict) -> str:
    problems = research_pack.validate(pack)
    if problems:
        raise ValueError(f"{pack.get('slug')}: {problems[0]}")
    tier, why = research_pack.classify(pack)
    if pack.get("dossier_tier") not in (None, tier):
        raise ValueError(f"{pack['slug']}: asks for {pack['dossier_tier']} but earns {tier} ({'; '.join(why)})")
    h = pack_hash(pack)
    slug = pack["slug"]
    cols = "slug, name, stage, dossier_tier, sector, ticker, research, financials, peers, valuation, source, source_hash, seed_version"
    vals = ", ".join([_lit(slug), _lit(pack["name"]), _lit(pack["stage"]), _lit(tier), _lit(pack.get("sector")), _lit(pack.get("ticker")),
                      _json(pack.get("research", {})), _json(pack.get("financials", {})), _json(pack.get("peers", [])),
                      _json(pack.get("valuation", {})), _json(pack.get("source", {})), _lit(h), _lit(h[:12])])
    sets = ", ".join(f"{c} = excluded.{c}" for c in ("name", "stage", "dossier_tier", "sector", "ticker", "research", "financials",
                                                        "peers", "valuation", "source", "source_hash", "seed_version"))
    return (f"insert into public.research_dossiers ({cols})\nvalues ({vals})\n"
            f"on conflict (slug) do update set {sets}\n  where public.research_dossiers.seed_version is distinct from excluded.seed_version;\n")


def render(sql_text: str, packs: list[dict]) -> str:
    for pack in packs:
        slug = pack["slug"]
        pat = re.compile(rf"(-- BEGIN SEED {re.escape(slug)}\n).*?(-- END SEED {re.escape(slug)})", re.S)
        if not pat.search(sql_text):
            raise ValueError(f"no seed markers for {slug} in sql/research_desk.sql")
        block = seed_block(pack)
        sql_text = pat.sub(lambda m: m.group(1) + block + m.group(2), sql_text)
    return sql_text


def main(argv: list[str]) -> int:
    packs = [json.loads(p.read_text(encoding="utf-8")) for p in PACKS]
    old = SQL.read_text(encoding="utf-8")
    new = render(old, packs)
    if "--check" in argv:
        if new != old:
            print("sql/research_desk.sql is out of date: run python -m radar.research_seed", file=sys.stderr)
            return 1
        return 0
    SQL.write_text(new, encoding="utf-8")
    print(f"seeded {len(packs)} dossier(s), {len(new)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
