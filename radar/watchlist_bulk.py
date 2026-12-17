"""NSE bulk deals for the Team Watchlist: one client's trades in one stock that together pass half of one per cent of the company's shares in a session.

Where it comes from
  NSE's public daily archive file for bulk deals, `bulk.csv`, next to the block-deal file (radar/watchlist_blocks.py) on the same archive
  host. It holds the newest session only, so the history is built by reading it once a day and keeping what it lists (the same way
  block deals are kept). NSE's dated report (Historical Data > Bulk Deals, see radar/watchlist_blocks.py: fetch_history) lists any range of
  days in the same layout, and the daily run reads the last HISTORY_DAYS of it, so the week and the month are filled in from it and a session
  a run missed is put back. The page still says how many sessions it holds rather than implying a full month.

  The file's layout was checked against a live file (15 December 2026): a heading row, then one row per client line with
  Date, Symbol, Security Name, Client Name, Buy/Sell, Quantity Traded, Trade Price / Wght. Avg. Price and Remarks. It is read by the same
  careful parser as block deals, which finds columns by their heading words and stores nothing from a file it cannot recognise.

What is kept, per row (table `bulk_deals`, sql/watchlist_bulk.sql)
  ticker, security name, deal date, client, side as the exchange reports it ("BUY" or "SELL"), quantity (shares), trade price (the
  weighted average, rupees per share) and deal value in rupees CRORE = quantity x price / 1,00,00,000, worked out here with exact decimals.
  A client's trades in one stock are listed as lines, and one deal can appear once for its buyer and once for its seller: rows are kept as
  listed, buy and sell are totalled separately and never netted or added together.

Nothing here talks to the database: radar/watchlist_sync.py decides when to ask and what to write.
"""
from __future__ import annotations

from datetime import date

from . import watchlist_blocks as wb
from .watchlist_net import Net

BULK_URL = "https://nsearchives.nseindia.com/content/equities/bulk.csv"
KEEP_DAYS = wb.KEEP_DAYS          # as long as block deals are kept; older rows are deleted by the daily run
HISTORY_DAYS = 35                 # the daily run reads this many days of NSE's dated report: the page's month (30 days) plus a margin


def parse_bulk(text: str, today: date) -> wb.Parsed:
    return wb.parse_blocks(text, today, kind="bulk")


def fetch(net: Net, today: date) -> tuple[wb.Parsed | None, str]:
    """(parsed file, outcome), outcomes as for block deals: ok, empty, missing, layout, failed."""
    return wb.fetch(net, today, url=BULK_URL, kind="bulk")


def fetch_history(net: Net, today: date, days: int = HISTORY_DAYS) -> wb.History:
    return wb.fetch_history(net, today, days, kind="bulk")
