"""Daily market job: refresh stock-level data, then rebuild the dashboard. Run by the market workflow."""
from __future__ import annotations

import os
import sys
from datetime import datetime

from . import desk, diag, directories, flows, ipowatch, market
from . import state as st
from .http import Fetcher
from .push import Push
from .run import IST, site_address
from .site import build_site
from .telegram import Telegram, esc
from .whatsapp import join_link


def main() -> None:
    now = datetime.now(IST)
    market_path = os.getenv("RADAR_MARKET", "data/market.json")
    universe_path = os.getenv("RADAR_UNIVERSE", "data/universe.json")
    payload, info = market.refresh(lambda: Fetcher(), market_path, universe_path, now)
    diag.record("market", info)
    print("market:", {k: v for k, v in info.items() if k != "dropped"})

    tg = Telegram(os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHANNEL", ""),
                  os.getenv("TELEGRAM_ADMIN_CHAT_ID", ""))
    if not info["ok"]:
        # One short note to the private admin chat; the dashboard keeps showing the last good data.
        if tg.enabled:
            tg.send_admin(f"<b>Market data problem</b>\n{esc(info['note'])[:400]}")

    flows_path = os.getenv("RADAR_FLOWS", "data/flows.json")
    _, flow_info = flows.refresh(Fetcher(), flows_path, now, os.getenv("RADAR_FLOWS_SEED", "data/flows_seed.csv"))
    diag.record("flows", flow_info)
    print("flows:", flow_info)

    state_path = os.getenv("RADAR_STATE", "data/state.json")
    state = st.load(state_path)
    # The evening FII/DII report is the one mobile alert this job can be first to see. state.json is written only when
    # the push marker actually moves, so an ordinary tick leaves it alone. The market job never sends filing alerts.
    flows_page = flows.load(flows_path)
    push = Push.from_env()
    push_info = push.deliver_flows(state, flows_page, now, admin=tg, checkpoint=lambda: st.save(state_path, state))
    diag.record("push", push_info, merge=push.configured, drop=("down", "error"))
    print("push:", push_info)
    ipos = ipowatch.load(os.getenv("RADAR_IPOS", "data/ipos.json"))
    ledger_path, seed_path = os.getenv("RADAR_BANKERS", "data/bankers_record.json"), os.getenv("RADAR_BANKERS_SEED", "data/bankers_seed.csv")
    listings_data, bankers_data, _ = desk.refresh_desk(
        Fetcher(), now, state, ipos, ledger_path, seed_path, os.getenv("RADAR_LISTINGS", "data/listings.json"))
    build_site(state, os.getenv("RADAR_SITE", "docs/index.html"), now, market=payload, ipos=ipos,
               flows=flows_page, whatsapp_join=join_link(), bankers=bankers_data,
               listings=listings_data, directories=directories.load(os.getenv("RADAR_DIRECTORIES", "data/directories.json")),
               api_dir=os.getenv("RADAR_API", "docs/api"), site_url=site_address())
    if not info["ok"] and not payload:
        sys.exit(1)  # nothing to show at all: fail the run so it is noticed


if __name__ == "__main__":
    main()
