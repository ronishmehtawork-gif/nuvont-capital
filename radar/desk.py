"""The IPO ledger, the New Listings tracker and the Bankers record, refreshed in one fixed order.

The radar run and the daily market job both call this, so the two can never disagree about a debut: both feed the ledger,
both give the tracker the company list, both save the listing price the same way. (Before this, the market job skipped
the ledger update and the company list, so the two jobs built different pages from the same data.)"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from . import bankers, bhav, diag, listings
from .site import build_companies, enrich_ipos

IST = ZoneInfo("Asia/Kolkata")
PRICE_ALERT_AFTER = (10, 30)  # IST: a debut still without a price by now needs a look
SYMBOLS_PATH = "data/nse_symbols.json"
PRICE_FILE_AFTER = dtime(17, 0)  # NSE publishes the day's file in the evening


def refresh_desk(fetcher, now: datetime, state: dict, ipos: dict | None, ledger_path: str, seed_path: str,
                 listings_path: str):
    """Returns (listings payload, bankers record, listings info). Never raises."""
    today = now.astimezone(IST).date().isoformat()
    companies = build_companies(state)
    try:
        if ipos and ipos.get("items"):
            bankers.update_ledger(enrich_ipos(ipos["items"], companies), ledger_path, today)
    except Exception as e:  # noqa: BLE001 - the directory's record is optional; the page builds without it
        print(f"bankers ledger update failed: {type(e).__name__}", file=sys.stderr)
    listings_data, info = listings.refresh(fetcher, listings_path, now, ledger_path=ledger_path, ipos=ipos,
                                           companies=companies)
    diag.record("listings", info)
    print("listings:", info)
    try:
        if listings_data and listings_data.get("items"):
            bankers.record_listing_prices(listings_data["items"], ledger_path)
        try:
            refresh_prices(fetcher, now, ledger_path)
        except Exception as e:  # noqa: BLE001 - a price refresh that fails must not hide the rest of the record
            print(f"listed-issue prices failed: {type(e).__name__}", file=sys.stderr)
        bankers_data = bankers.record(ledger_path, seed_path)
    except Exception as e:  # noqa: BLE001
        print(f"bankers record failed: {type(e).__name__}", file=sys.stderr)
        bankers_data = None
    return listings_data, bankers_data, info


def refresh_prices(fetcher, now: datetime, ledger_path: str, symbols_path: str = SYMBOLS_PATH) -> int:
    """Latest official close for every listed issue in the ledger, with the date it is for (cp, cpd), so a since-listing
    return never rests on a missing or stale price. One NSE file covers every symbol; it is fetched only when some listed
    issue lacks the latest trading day's close. Returns how many rows were updated."""
    ist = now.astimezone(IST)
    today = ist.date()
    ledger = bankers.load_ledger(ledger_path)
    listed = [r for r in ledger["ipos"] if r.get("n") and r.get("ls") and r["ls"] <= today.isoformat()]
    if not listed:
        return 0
    d = today
    if d.weekday() >= 5 or ist.time() < PRICE_FILE_AFTER:
        d -= timedelta(days=1)
    nse_rows = None
    updated = 0
    for _ in range(5):
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        need = [r for r in listed if (r.get("cpd") or "") < d.isoformat() and r["ls"] <= d.isoformat()]
        if not need:
            break
        rows = bhav.fetch_day(fetcher, d)
        if rows:
            if nse_rows is None:
                nse_rows = listings._load_nse_master(fetcher, symbols_path, today.isoformat())
            for r in need:
                nsym = r.get("ns")
                if not nsym:
                    hit = listings._match_rows(r["n"], r["ls"], nse_rows)
                    nsym = hit[0]["s"] if hit else ""
                rec = rows.get(nsym) if nsym else None
                if rec and rec["c"] > 0:
                    r["ns"], r["cp"], r["cpd"] = nsym, rec["c"], d.isoformat()
                    updated += 1
            break
        d -= timedelta(days=1)
    if updated:
        Path(ledger_path).write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n")
    return updated


def price_alert(info: dict, state: dict, now: datetime) -> str:
    """Text for the admin chat when a debut that has already listed still has no price, once per day, from mid-morning on
    a weekday. Empty when there is nothing to say or it was already said today."""
    ist = now.astimezone(IST)
    names = (info or {}).get("awaiting_price") or []
    if not names or ist.weekday() >= 5 or (ist.hour, ist.minute) < PRICE_ALERT_AFTER:
        return ""
    day = ist.date().isoformat()
    if state.get("listing_alert") == day:
        return ""
    state["listing_alert"] = day
    shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
    return f"<b>New Listings: no price yet</b>\n{shown} listed before today and the tracker still has no price for them."
