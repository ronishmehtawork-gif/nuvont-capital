from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import bankers_history, cadence, chittorgarh_rhp, desk, diag, directories, flows, ipowatch, snapshots
from . import market as market_data
from . import state as st
from .documents import exchange_doc_label, find_pdf_links
from .http import Fetcher
from .models import ALERT_EVENTS, RHP_EVENTS, SEGMENT_RANK, SourceResult, label
from .sectors import fetch_sector_heatmap
from .site import build_site, load_symbols, quality_report, sector_match_report
from .watchlist_site import WatchlistSiteError, build_watchlist_site
from .sources import all_sources, ipoplatform

IST = ZoneInfo("Asia/Kolkata")
FAIL_THRESHOLD = 3  # failed runs in a row before a source is reported as having a problem
EMPTY_LIMIT = 16  # runs in a row with zero items, for a source that used to return items
DOC_LOOKUPS = 12  # new filings per run whose SEBI filing page is read for PDF links; the rest keep the page link
RHP_DOC_FETCHES = 12  # SEBI filing pages read per run to find RHP PDFs; the rest wait for the next run
_TRUNC_BANKERS = re.compile(r"\+\s*\d+\s*more\s*$", re.I)


def repair_bankers(state: dict, fetcher, today_iso: str, budget: int = 6) -> int:
    """Swap a cut-down lead-manager list ('A, B +3 more') for the full list on the company's own IPO Platform page. The
    page's list is used only when it has exactly as many firms as the card said there were (shown + the '+N'), and a
    company is asked once a day at most, so a page that changed shape cannot loop or put a wrong list in."""
    cache: dict[str, list] = {}
    fetched = fixed = 0
    for entry in state["seen"].values():
        info = entry.get("info") or {}
        cur = info.get("bankers") or ""
        more = _TRUNC_BANKERS.search(cur)
        if not more or info.get("bankers_checked") == today_iso:
            continue
        url = (entry.get("sources") or {}).get("ipoplatform") or ""
        if url not in cache:
            if fetched >= budget:
                continue
            cache[url] = ipoplatform.fetch_managers(fetcher, url)
            fetched += 1
        shown = [x for x in _TRUNC_BANKERS.sub("", cur).split(",") if x.strip()]
        expected = len(shown) + int(re.search(r"\d+", more.group(0)).group(0))
        names = cache[url]
        info["bankers_checked"] = today_iso
        if len(names) == expected:
            info["bankers"] = ", ".join(names)
            fixed += 1
        entry["info"] = info
    return fixed


def _run_source(name, fn, fetcher) -> SourceResult:
    try:
        return fn(fetcher)
    except Exception as e:  # one broken adapter must not stop the others
        return SourceResult(name, False, [], f"crashed: {type(e).__name__}")


def _note(text: str) -> None:
    """A line for the run log on GitHub. Nothing is sent anywhere."""
    print(text)


def run_once(sources, fetcher, state, now, alert_segments) -> list:
    first_run = not state["started"]
    stamp = now.isoformat(timespec="seconds")
    results = [_run_source(n, fn, fetcher) for n, fn in sources]
    # A source's first-ever batch of items is a baseline: stored silently, never alerted.
    boot_sources = {
        r.name for r in results if r.records and not state["health"].get(r.name, {}).get("ever_parsed")
    }

    known_companies = {k.split("|")[0] for k in state["seen"]}  # on the radar before this run
    today = now.astimezone(IST).date()
    merged: dict = {}
    for res in results:
        for rec in res.records:
            merged.setdefault(_record_key(rec, state), []).append(rec)

    new_entries = []
    for key, recs in merged.items():
        entry = state["seen"].get(key)
        is_new = entry is None
        baseline = all(r.source in boot_sources for r in recs)
        if is_new:
            first = recs[0]
            entry = {
                "company": first.company,
                "event": first.event,
                "segment": first.segment,
                "exchange": first.exchange,
                "filed_on": "",
                "first_seen": stamp,
                "sources": {},
                "official_url": "",
                "alerted": False,
                "baseline": baseline,
            }
            state["seen"][key] = entry
        for rec in recs:
            entry["company"] = _better_name(entry["company"], rec.company)
            entry["sources"].setdefault(rec.source, rec.url)
            if SEGMENT_RANK[rec.segment] > SEGMENT_RANK[entry["segment"]]:
                entry["segment"] = rec.segment
            entry["exchange"] = entry["exchange"] or rec.exchange
            entry["filed_on"] = entry["filed_on"] or rec.filed_on
            if rec.official and not entry["official_url"]:
                entry["official_url"] = rec.url
            for k, v in rec.info.items():
                if not v:
                    continue
                cur = entry.get("info", {}).get(k, "")
                if not cur or (k == "bankers" and _TRUNC_BANKERS.search(cur) and not _TRUNC_BANKERS.search(v)):
                    entry.setdefault("info", {})[k] = v
            if rec.doc_url and all(d["url"] != rec.doc_url for d in entry.get("documents", [])):
                entry.setdefault("documents", []).append(
                    {"label": exchange_doc_label(rec.doc_url), "url": rec.doc_url}
                )
        if is_new and not baseline and _is_backfill(entry, key, known_companies, today):
            entry["backfill"] = True  # kept for the dashboard, never alerted
        elif is_new and not baseline and entry["segment"] in alert_segments and entry["event"] in ALERT_EVENTS:
            new_entries.append((key, entry))

    # "alerted" marks a filing as news (the page uses it to decide which new filings count as fresh). Nothing is pushed anywhere:
    # a filing is passed on by hand with the "Share on WhatsApp" link on its row.
    for _, entry in new_entries:
        entry["alerted"] = True
    for _, entry in new_entries[:DOC_LOOKUPS]:
        _attach_documents(entry, fetcher)
    _attach_rhp_documents(state, fetcher)
    try:   # an SME issue whose RHP sits on a host GitHub can read, found through Chittorgarh's page for it; never allowed to stop a run
        chittorgarh_rhp.attach_rhps(state, fetcher, now)
    except Exception as e:  # noqa: BLE001
        _note(f"RHP link step skipped: {type(e).__name__}")

    _update_health(results, state, stamp)

    if first_run:
        for r in results:
            _note(f"{label(r.name)}: " + (f"FAILED ({r.note})" if not r.ok else f"{len(r.records)} items"))
        state["started"] = True
    elif boot_sources:
        parts = [f"{label(r.name)} ({len(r.records)} items)" for r in results if r.name in boot_sources]
        _note("Baseline saved. First data received from: " + ", ".join(parts)
              + ". Existing items were stored silently; only new ones count as alerts.")
    return results


# A filing older than this is history, not news. It is saved for the dashboard but never flagged as an alert.
MAX_AGE_DAYS = int(os.getenv("ALERT_MAX_AGE_DAYS", "45") or 45)


def _is_backfill(entry: dict, key: str, known_companies: set, today: date) -> bool:
    """True when the radar is only now noticing something that is not new.

    Aggregator pages keep adding older companies to their lists, so 'not seen before' is not the same as
    'just filed'. A filing is news only if its date is recent. An approval is news only if the company was
    already on the radar before it showed up as approved (a real status change), not when it first appears
    with the approval already attached."""
    if entry["event"] == "approval":
        return key.split("|")[0] not in known_companies
    try:
        filed = date.fromisoformat(entry["filed_on"])
    except ValueError:
        return False  # no usable date: cannot call it old
    return (today - filed).days > MAX_AGE_DAYS


def _record_key(rec, state) -> str:
    """Normally company|event. A later addendum from the same company is a new filing with its own page,
    so it gets its own key instead of being swallowed as a duplicate of the first one."""
    key = rec.key
    if rec.event in ("addendum", "rhp_addendum"):
        old = state["seen"].get(key)
        if old and old.get("sources", {}).get(rec.source, rec.url) != rec.url:
            m = re.search(r"_(\d+)\.html", rec.url)
            key = f"{key}|{m.group(1) if m else rec.url}"
    return key


def _name_score(name: str) -> int:
    return (0 if name.isupper() else 2) + (1 if name.rstrip(". ").lower().endswith("limited") else 0)


def _better_name(old: str, new: str) -> str:
    """Prefer 'Zadley India Limited' over 'ZADLEY INDIA LTD.' when sources spell a company differently."""
    return new if _name_score(new) > _name_score(old) else old


def _attach_documents(entry: dict, fetcher) -> None:
    """For SEBI filings, read the filing page once and put its direct PDF links first. Never blocks an alert."""
    url = entry.get("official_url") or ""
    if "sebi.gov.in" not in url or entry.get("sebi_checked"):
        return
    try:
        res = fetcher.get("sebi_filing_page", url)
        if res.ok:
            pdfs = find_pdf_links(res.text, url)
            if entry.get("event") in RHP_EVENTS:
                pdfs = [_rhp_doc(d, entry["event"]) for d in pdfs]
            have = [d for d in entry.get("documents", []) if all(d["url"] != p["url"] for p in pdfs)]
            if pdfs or have:
                entry["documents"] = pdfs + have
            entry["sebi_checked"] = True
    except Exception:  # the alert must still go out with the filing-page link
        pass


def _rhp_doc(doc: dict, event: str) -> dict:
    """A file on an RHP page is the RHP itself (or its addendum), not a draft. The abridged prospectus keeps its name."""
    if "abridged" in doc["label"].lower():
        return doc
    return {**doc, "label": "RHP addendum (PDF)" if event == "rhp_addendum" else "RHP (PDF)"}


def _attach_rhp_documents(state: dict, fetcher, limit: int = RHP_DOC_FETCHES) -> None:
    """RHPs are shown on the site but never alerted, so their PDF links are read here instead of at alert time.
    A few filing pages per run, newest first, so the first run after this source appears does not hammer SEBI."""
    todo = [
        e for e in state["seen"].values()
        if e.get("event") in RHP_EVENTS and not e.get("sebi_checked") and "sebi.gov.in" in (e.get("official_url") or "")
    ]
    todo.sort(key=lambda e: e.get("filed_on") or "", reverse=True)
    for entry in todo[:limit]:
        _attach_documents(entry, fetcher)


def _update_health(results, state, stamp) -> None:
    # a source that is switched off (or was taken out) is no longer watched: leaving its old entry would show it as broken for ever
    state["health"] = {k: v for k, v in state["health"].items() if k in {r.name for r in results}}
    for res in results:
        h = state["health"].setdefault(
            res.name,
            {"failures": 0, "down_alerted": False, "empty_streak": 0, "ever_parsed": False,
             "last_ok": "", "last_note": ""},
        )
        h["last_note"] = res.note
        if res.ok and res.records:
            h["ever_parsed"], h["empty_streak"] = True, 0
        elif res.ok:
            h["empty_streak"] += 1
        bad = (not res.ok) or (h["ever_parsed"] and h["empty_streak"] >= EMPTY_LIMIT)
        if not bad:
            was_down = h["down_alerted"]
            # date only: a full timestamp would change state.json (and cause a commit) every run
            h.update(failures=0, down_alerted=False, last_ok=stamp[:10])
            if was_down:
                _note(f"Source recovered: {label(res.name)} is answering again.")
            continue
        h["failures"] += 1
        if h["failures"] >= FAIL_THRESHOLD and not h["down_alerted"]:
            h["down_alerted"] = True
            _note(f"Source problem: {label(res.name)} has failed {h['failures']} runs "
                  f"in a row ({res.note}). Other sources are still running.")
    diag.record("sources", {r.name: {"ok": bool(state["health"][r.name]["failures"] == 0), "note": (r.note or "")[:160],
                                      "failures": state["health"][r.name]["failures"], "last_ok": state["health"][r.name]["last_ok"]}
                            for r in results})


def refresh_market(market_path: str, now: datetime) -> None:
    """Refresh the stock prices behind the heatmap and sector flow when they are due (see cadence.market_due):
    every few minutes while the market is open, once after the close, and now and then otherwise.
    A failure keeps the last good data and is written to the run log."""
    try:
        if not cadence.market_due(now, market_data.load(market_path)):
            print("market: not due")
            return
        _, info = market_data.refresh(lambda: Fetcher(), market_path, os.getenv("RADAR_UNIVERSE", "data/universe.json"), now)
        diag.record("market", info)
        print("market:", {k: v for k, v in info.items() if k not in ("dropped", "bars_per_date", "missing_prev_examples")})
        if not info["ok"]:
            _note(f"Market data problem: {info['note'][:400]}")
    except Exception as e:  # noqa: BLE001 - the stock pages must never stop filings, alerts or the page build
        print(f"market refresh failed: {type(e).__name__}", file=sys.stderr)


def main() -> None:
    path = os.getenv("RADAR_STATE", "data/state.json")
    segments = {s.strip() for s in os.getenv("ALERT_SEGMENTS", "sme,unknown,mainboard").split(",") if s.strip()}
    fetcher = Fetcher(snapshot_dir=os.getenv("RADAR_SNAPSHOTS", "snapshots"))
    state = st.load(path)
    now = datetime.now(IST)
    run_once(all_sources(), fetcher, state, now, segments)
    st.save(path, state)  # save first: whatever the run flagged as news is on disk before the slower steps below start
    try:
        idx_report: dict = {}
        sectors = fetch_sector_heatmap(fetcher, now, idx_report)
        diag.record("sector_indices", idx_report)
        if sectors["groups"]:
            state["sectors"] = sectors
            st.save(path, state)
    except Exception as e:  # noqa: BLE001 - the index strip is optional; alerts and the page go on without it
        print(f"sector index fetch failed: {type(e).__name__}", file=sys.stderr)
    ipos, ipo_info = ipowatch.refresh(fetcher, os.getenv("RADAR_IPOS", "data/ipos.json"), now)
    diag.record("ipo_pipeline", ipo_info)
    print("ipo pipeline:", ipo_info)
    flows_path = os.getenv("RADAR_FLOWS", "data/flows.json")
    _, flow_info = flows.refresh(fetcher, flows_path, now, os.getenv("RADAR_FLOWS_SEED", "data/flows_seed.csv"))
    diag.record("flows", flow_info)
    print("flows:", flow_info)
    dir_path = os.getenv("RADAR_DIRECTORIES", "data/directories.json")
    dir_data, dir_info = directories.refresh(fetcher, dir_path, now)
    diag.record("directories", dir_info)
    print("directories:", dir_info)
    market_path = os.getenv("RADAR_MARKET", "data/market.json")
    refresh_market(market_path, now)
    ledger_path, seed_path = os.getenv("RADAR_BANKERS", "data/bankers_record.json"), os.getenv("RADAR_BANKERS_SEED", "data/bankers_seed.csv")
    try:
        if repair_bankers(state, fetcher, now.date().isoformat()):
            st.save(path, state)
    except Exception as e:  # noqa: BLE001 - a repair that fails leaves the list as it was
        print(f"manager repair failed: {type(e).__name__}", file=sys.stderr)
    listings_data, bankers_data, _ = desk.refresh_desk(
        fetcher, now, state, ipos, ledger_path, seed_path, os.getenv("RADAR_LISTINGS", "data/listings.json"))
    built = build_site(state, os.getenv("RADAR_SITE", "docs/index.html"), now,
               market=market_data.load(market_path), ipos=ipos,
               flows=flows.load(flows_path), bankers=bankers_data,
               listings=listings_data, directories=directories.load(dir_path),
               history=bankers_history.load(os.getenv("RADAR_HISTORY", "data/bankers_history.json")),
               history_out=os.getenv("RADAR_HISTORY_PUBLIC", "docs/bankers_history.json"),
               symbols=load_symbols(os.getenv("RADAR_SYMBOLS", "data/nse_symbols.json")))
    try:
        diag.record("filings_quality", quality_report(built.payload["companies"]))
        diag.record("sector_match", sector_match_report(built.payload["companies"], now.astimezone(IST).date().isoformat()))
    except Exception as e:  # noqa: BLE001 - a count that cannot be made never stops the page
        print(f"filings quality report failed: {type(e).__name__}", file=sys.stderr)
    snapshots.publish(built)  # the data behind the sign-in; a no-op until the secret key is set, and never allowed to stop the run
    try:  # the private Team Watchlist page; a no-op until SUPABASE_URL is set, and never allowed to stop the main page
        if build_watchlist_site():
            print("watchlist page built")
    except WatchlistSiteError as e:
        print(f"watchlist page skipped: {e}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"watchlist page failed: {type(e).__name__}", file=sys.stderr)


if __name__ == "__main__":
    main()
