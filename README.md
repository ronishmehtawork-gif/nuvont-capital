# Nuvont Capital: IPO Filing Radar

Built by the Nuvont Capital research desk.

Watches official and news sources for new SME / mainboard IPO filings (DRHP and related updates) and shows them on
the dashboard. Runs free on GitHub Actions, day and night (every 8 minutes while the Indian market is open), so nothing depends on a laptop.

## What it watches

| Source | Role |
|---|---|
| BSE SME DRHP page | Official, but its site never answers GitHub's servers, so it is off by default. Set `RADAR_ENABLE_BSE_SME=1` when running from a machine with an Indian IP |
| Chittorgarh IPO pages (RHP links only) | Not an official source, so nothing is taken from it except a link. Once an SME issue is open for bidding, its RHP usually sits on bseindia.com or nseindia.com, which GitHub's servers can read, and Chittorgarh's page for the issue links to it. Every radar run reads Chittorgarh's front page (at most every 30 minutes), opens the pages of SME companies already on the radar that have no RHP yet (at most 6 per run, each at most every 3 hours), and keeps an RHP link only when it is on an exchange or SEBI host (`radar/chittorgarh_rhp.py`). The company then gets an RHP entry, and the Research Desk worker reads that file instead of the BSE SME draft it cannot reach. A company's own website is never followed |
| SEBI "Draft Offer Documents" | Official. Mainboard filings; entries carry direct PDF links read from the filing page |
| SEBI "Red Herring Documents filed with ROC" | Official. The RHP (and its addenda) filed just before an issue opens. Shown on the Filings tab with the RHP PDF; never flagged as an alert |
| IPO Platform "DRHP filed" lists (SME and mainboard) | Reads company, exchange (BSE SME / NSE Emerge), filing date, status and the exchange-hosted DRHP file link. Covers NSE Emerge and BSE SME. A status change to "approved" is flagged as an approval update |
| Chittorgarh IPO news | News trigger only. The wording shown is written by this tool and links to the source |
| Any RSS feed named in `RADAR_FEEDS` | News trigger. None is set by default: IPOCentral, the one used before, refused GitHub's servers (HTTP 403) from 26 Nov 2026 and was removed |
| NSE Emerge page and BSE notices API | Not used. Both refuse GitHub's servers (HTTP 403 / no answer) and this tool does not work around blocks. The NSE adapter stays off unless `RADAR_ENABLE_NSE=1` |

A company seen first in news and later in an official source keeps one entry, and the official link is added to it.

## One-time setup

1. **Optional variables** (repo Settings, Secrets and variables, Actions, Variables):
   - `ALERT_SEGMENTS`: default `sme,unknown,mainboard` (all filings are flagged as alerts). Set it to `sme,unknown` to leave mainboard filings out
   - `ALERT_MAX_AGE_DAYS`: default `45`. A filing dated older than this is saved quietly and never flagged (see below)
2. **Web page.** Settings, Pages, deploy from branch `main`, folder `/docs`.
3. **First run.** Actions tab, "radar", Run workflow. The first run saves everything currently listed as a baseline, and the run log shows which sources answered.

No secrets are needed for the dashboard.

## Sharing a filing on WhatsApp

There are no automatic alerts: nothing is sent to anyone from GitHub Actions. Every filing row on the dashboard has a
**Share on WhatsApp** link that opens WhatsApp with a ready message (company, date, sector, merchant banker, the document
and a link back to the page), so whoever spots a filing can pass it on in one tap. The text is written in the page itself
(`waShare` in `radar/dashboard.html`); no token, number or secret is involved.

## How a run behaves

- **First run** saves everything currently listed as a baseline and flags nothing. The run log lists which sources
  worked.
- **A source that starts working later** is baselined silently the same way, so you never get a flood of old items.
- **Only fresh filings alert.** Aggregators such as IPO Platform keep adding older companies to their lists, so
  "not seen before" does not mean "just filed". A filing dated more than `ALERT_MAX_AGE_DAYS` ago is stored with
  `backfill: true`, shown on the dashboard, and never flagged. An approval alerts only when a company the radar already
  tracks gets approved, not when it first appears already approved.
- **A burst of new filings** is flagged in full. Only the first 12 in a run have their SEBI filing page read for PDF
  links; the others keep the filing-page link.
- **A source failing 3 runs in a row** writes one line to the run log, then one more when it recovers. The state of
  every source is also on the dashboard footer.

## How often it runs

GitHub's own cron schedule is unreliable: in three days it fired only a handful of the hourly runs and none of the
market ones. So the radar no longer waits for GitHub's clock. Each `radar` run ends by starting a small waiting job
(`tick`, `.github/workflows/tick.yml`) that starts the next run after a pause set in `radar/cadence.py`:

| When (IST) | Pause between runs |
|---|---|
| Weekdays 09:00 to 16:15, Indian market open | 8 minutes (a new run roughly every 9, counting the run itself) |
| Rest of the weekday, evenings and nights | 30 minutes |
| Saturday and Sunday | 60 minutes |

What a run refreshes: filings and IPO data every time; stock prices (the sector map and money flow) on every run
while the market is open, once after 15:45 to settle the day, and otherwise at most every 12 hours; the FII and DII
report at most once an hour, and every 15 minutes on a weekday evening (16:00 to 22:00 IST) until that day's figures
are saved. The page itself is rebuilt after each run, and an open page checks its own site every couple of minutes and
reloads when a newer one is published. Yahoo's feeds run about 10 to 15 minutes behind the exchange.

- Only one waiting job exists at a time, so the chain cannot multiply. A run that fails still starts the next one.
- An hourly schedule, day and night, stays as a backup. If the chain ever breaks, the next scheduled run starts it
  again. (Before the chain was added, on 26 Nov, the page relied on GitHub's schedule alone and went hours without a
  run; the chain is what fixed that.)
- **To stop the chain**, add a repository variable `RADAR_CHAIN` set to `off` (Settings, Secrets and variables,
  Actions, Variables). Delete it to start again by running `radar` once from the Actions tab.
- Each run uses a few minutes of Actions time. This is a public repository, so that is free.
- A date the price feed has only half filled (for example 25 Nov 2026, with prices for 309 of 495 stocks) is skipped
  and listed under `gaps` in `data/diagnostics.json`, instead of holding the whole page back.

## If a source fails

Run the **connectivity** workflow (Actions tab, Run workflow). It prints only an HTTP status and timing for each
source, so you can tell "the site blocks this server" apart from "the parser is wrong". BSE SME in particular
may refuse connections from GitHub's US servers; that needs a different host, not a parser change.

## Tuning the parsers

The parsers were written without seeing the live pages. Each run keeps what it fetched under `snapshots/` and
uploads it as a workflow artifact for 3 days. If a source reports "0 items" or fails, download the artifact from the
run page and the parser for that source can be fixed against the real page.

## Rules this tool follows

- It does not bypass blocks, CAPTCHAs or logins. A blocked source is reported, not worked around.
- One polite request per source per run, with an honest user agent (set `RADAR_USER_AGENT` to change it).
- Chittorgarh's terms restrict reusing its content, so it is used only as a trigger: the alert wording is this
  tool's own, with a link to the original. Check each site's terms before widening use.
- Information only. Not investment advice and not a recommendation to subscribe to any issue.

## Local test

```
pip install -r requirements.txt pytest
python -m pytest -q
python -m radar.run   # reads the sources, updates data/ and rebuilds docs/index.html
```

## Dashboard

`docs/index.html` is rebuilt on every run and served by GitHub Pages. The page is one static file: it makes no network
calls when opened. Each filing has a **Share on WhatsApp** link (see above).

The site opens on a landing screen: the Nuvont Capital mark in light 3D that tilts with the pointer (or sways on its
own on a touch screen). Click the mark and it steps back to show three sections in this order, **Filings**,
**IPO Desk** and **Sector Outlook**, each with a live one-line status. A tab bar at the top moves between them, and the
browser's back button returns to the landing screen. The 3D is plain CSS, with no outside library, and it stands still
for visitors who ask their device for reduced motion. Addresses look like `#v=filings`, `#v=desk` and `#v=sectors`;
old links to `#v=ipos`, `#v=flow` and `#v=commodities` still open a real page.

**Filings** puts the filings table first (three quarters of the width) and the summary on the left (one quarter):
counts, filings over time, listing venues, sectors, lead managers and cities. One wide search bar sits over the table and
stays in view while the rows scroll (press `/` to jump to it, `Esc` to put the suggestions away and then clear it). Every word
typed has to be found, in any order, in the company, sector, city, lead manager or exchange, and the words are picked out in the
rows. Suggestions are grouped as companies, sectors, cities and lead managers; choosing a sector or a lead manager sets that
filter. A line under the bar counts the matches and, when the period (90 days by default) hides more, offers them in one click.
Chips name every filter that is on and each takes its own filter off. Every table column keeps its own filter (sector, status,
listing, latest filing, lead manager, documents), plus a CSV download. The **Lead managers**
switch opens the directory: every lead manager the radar has found, SME and mainboard, ranked by filings, with the
split, approvals noted, recent activity, IPOs seen on the IPO Desk and their size in crores. Opening one shows its
IPO record, sectors, exchanges, co-managers and every filing.

**IPO Desk** shows the issue cards or table with summary tiles on the left and, in the right quarter, a month
calendar of key dates (opens, closes, allotment and refunds, listing) with the day's agenda and what is coming up.

### Lead manager record

Lead manager names are cleaned to one form per firm (`radar/bankers.py`), so renamed firms and spelling variants count
once. Filing counts come from the radar's own filings. The IPO record builds in `data/bankers_record.json`, which the
radar updates from the IPO Desk on every run (issue size in crores, issue price, lead managers).

Each banker's tear-sheet shows a complete IPO record, one row per IPO, with the company, segment, sector, listing date,
issue size (in crores), issue price, listing open, listing gain, subscription and the current price against the issue
price. It is read from IPO Platform's merchant banker pages (`radar/bankers_history.py`):

- **Source and checks.** Each page lists every IPO the banker managed. A page is saved only if its IPO count and fund total
  agree with the page's own header. IPO Platform's listing-gain column is not used (on many older issues it repeats the
  listing price), so the gain is worked out from the listing and issue prices. A figure that is missing, or 0, is left
  blank. Nothing is estimated.
- **One record per IPO.** An IPO two bankers managed is stored once and counted once for each of them. Two pages that
  clean to one firm (Axis Bank and Axis Capital) are joined by IPO, never added together.
- **Meeting the IPO Desk.** Issues the IPO Desk has seen are matched by name and date. Where both have a figure, the
  order is: a row in `data/bankers_seed.csv`, then NSE's official opening price, then IPO Platform, then the first price
  seen on listing day. A weaker source never replaces a stronger one.
- **Gentle backfill.** The **bankers-history** workflow (Actions tab; daily after the market closes) reads at most 40
  pages a run, pauses between pages, stops at once on a 403 or 429, and reads a banker again only when its published IPO
  count changes or a month has passed. It saves `data/bankers_history.json`; the next `radar` run publishes
  `docs/bankers_history.json` (fetched by the page only when a tear-sheet opens) together with the summary figures in the
  league table, so the two always agree. Run it by hand with a page count to speed up the first collection.
- **Current price.** NSE's official close is used where the IPO Desk has one. Otherwise it is IPO Platform's latest price,
  shown with its date and labelled as not adjusted for bonus issues, and left blank where the face value has changed.

The optional file `data/bankers_seed.csv` still works for anything the sources lack. Columns:
`company, segment (sme or mainboard), lead_managers (separated by ;), issue_size_cr (already in crores), issue_price,
listing_date (YYYY-MM-DD), listing_price, current_price`. Rows missing a company, segment, manager or issue price are
skipped and counted.

### IPO Desk and Sector Outlook

| Section | What it shows | Source | Refreshed |
|---|---|---|---|
| IPO Desk | Open, upcoming and recently closed issues as cards or a table. Each shows the grey market premium, price band, issue size (in crores), lot size, minimum investment, key dates (opens, closes, allotment, refunds start, demat credit, listing), lead managers (merchant bankers), registrar, sector and exchange. A calendar of the next 14 days of dates sits on top. Filters: segment, status, exchange, sector, lead manager, key dates (closing in 3 days, opening in 7, allotment in 7, listing in 7), premium, search, and sort | ipowatch.in (table and issue pages), with sector and lead managers filled from the Filings data when an issue page lacks them | Every `radar` run (see "How often it runs") |
| Sector Outlook: sector map | Median 1D, 1W, 1M, 3M, 6M, 1Y, 2Y and YTD return of the stocks in each NSE industry as a coloured tile map, strongest first, with the stocks themselves one click away in the scorecard | NSE Nifty 500 list and Yahoo Finance daily closes | Every `radar` run while the market is open (today's session shown as it stands), once after the close to settle the day, then left alone |
| Sector Outlook: FII and DII activity | Cash-market buying, selling and net for foreign portfolio investors (FII / FPI) and domestic institutions (DII) for the latest day, a daily net chart and a table of the last sessions, all in crores. The exchanges call these figures provisional | The combined MSE, NSE and BSE report at msei.in. It shows one day at a time, so the radar keeps its own history in `data/flows.json` (up to 400 days kept, 90 shown) | At most once an hour; every 15 minutes on weekday evenings until the day's figures are in. The report itself changes once a day |
| Sector Outlook: money flow | Estimated net buying pressure per sector over 1, 5 and 20 sessions, in crores, for the NSE F&O stocks: net flow, strength (net as a share of turnover), a 20-session daily sparkline. Turnover is closing price times volume. It counts as inflow on a day the stock closes up and outflow on a day it closes down, so it is an estimate from prices and volumes, not a record of what any fund traded or of the FII and DII figures above | NSE F&O lot file and Yahoo Finance closes and volumes | Same as the sector map |
| Sector Outlook: scorecard and indices | One table with every sector's return across all periods and its estimated money flow, opening to the stocks in each sector, plus the Nifty sector indices | Same as above, plus the NSE sector indices from Yahoo Finance | Same as above |

Market breadth and, later, the Commodities and Sector flow pages were removed. The sector flow numbers now live inside
Sector Outlook. The colours and type follow the Nuvont Capital brand book: deep green `#063631`, accent greens `#044F48`,
`#427872` and `#64908B`, off-white `#F4EEE6`, white and black, with Instrument Serif for headings and IBM Plex Sans for text. The
fonts (SIL Open Font License) are served from `docs/assets/fonts`, so the page still makes no outside request. The colour
tokens sit at the top of `radar/dashboard.html`, so changing the palette later is a single edit there. Red and amber are
kept only for falls and warnings.

How the backend protects the page (`radar/market.py`, `radar/ipowatch.py`):

- Nothing replaces the saved data until every check passes: the NSE list has at least 400 stocks, at least 85% of it
  has a fresh close, the latest session is not stale, and the new data is not older than the saved data.
- A stock with a one-day move over 50%, a return beyond 50x, or no close on the latest session is left out and listed
  in `data/diagnostics.json`. It never fails the whole update.
- Trading sessions are read from the stock prices themselves, so a late index feed cannot hold the page back.
- If the price site starts refusing requests (more than 30% of the first 30 or more answers are 429 or 403), the job
  stops instead of pushing through, and keeps the last good data.
- Issue sizes quoted in lakhs or thousands are converted to crores. Per-share prices, premiums and minimum investment
  stay in rupees. A premium above 5 times the price is dropped as a parsing slip.
- `data/diagnostics.json` is a public, secret-free health report: counts, dates and a few example errors for each job.
  Read it first when a tab looks wrong.
- Issue-page dates are cross-checked: allotment within 7 days of close, refunds and demat credit within 10, listing
  within 14, and each step not before the one before it. A date that fails is dropped, never shown. If the issue page
  and the table disagree on the open or close date, the table wins and the conflict is counted in the diagnostics.
- Money flow needs at least 15 of the last 20 sessions of volume for a stock, drops a stock with a day above
  Rs 50,000 crore as a data slip, and is left out altogether when fewer than half of the F&O stocks are usable.
- The FII and DII report is accepted only when it parses, each net equals buy minus sell within 0.5 crore, and both
  figures are for the same date. Anything else keeps the saved history exactly as it was, and `data/diagnostics.json`
  records why.
- The grey market premium is unofficial and shown with that warning. Nothing here is a recommendation.

Run the market job by hand from the Actions tab: choose **market**, then **Run workflow**. Data files: `data/market.json`,
`data/fno.json` (cached F&O list), `data/ipos.json`, `data/flows.json` (FII and DII history), `data/diagnostics.json`.

## Team Watchlist: Bulk Deals

The Watchlist page's Desk Overview has a **Bulk Deals** tab: every stock with an NSE bulk deal (one client's trades in one stock that together pass half
of one per cent of the company's shares in a session), for the **last 7 days** or the **last 30 days**, shown as cards **by stock**, **by client** or as
**every deal**. It is market-wide, with a switch for "On my list". Each stock or client card, the tiles and the value-by-session charts always show the
**buy side and the sell side apart**: a trade can be listed for both its buyer and its seller, so they are never added or netted. A stock card adds deals,
shares, the weighted average price and price range of each side, the clients, a small chart by session, and its own deals when opened; board, series and listing
date come from the `stocks` table, and sector, industry, market cap and last price appear only where they are stored. Value is shares x the weighted average
price in rupees crore; a deal with no price shows a dash, never zero. Wording is information only.

To switch it on, run `sql/watchlist_bulk.sql` once in the Supabase SQL editor (safe to repeat). Until then the tab says it is not set up and nothing else changes.
The Watchlist sync (`radar/watchlist_sync.py`) reads NSE's `bulk.csv` after the evening publish, keeps each line of a stock it holds for 180 days, and deletes
older ones. NSE's daily file carries only the newest session, so the daily run (06:50 IST) also reads the last 35 days from NSE's dated report and fills in any
session that is missing.

**Automatic update.** The radar starts a light, separate run, `.github/workflows/watchlist-deals.yml` (`python -m radar.watchlist_sync --deals`), at four
weekday evening slots after NSE publishes (18:50, 19:25, 20:15 and 21:30 India time), once per slot and never while one is already queued or running. It reads
only the bulk and block deal files, asks the dated report only for sessions it is missing, and never touches prices, filings or the other syncs, so nothing
else waits on it. Set the repository variable `WATCHLIST_DEALS` to `off` to pause it. Block deals (`sql/watchlist_blocks.sql`) are a different NSE report and
are updated by the same run.

## Research Desk readers

The worker (`radar/research_worker.py`) reads each offer document with an AI model and then checks every figure against what the document prints; a
figure the document does not print is dropped, whoever read it. **Gemini** is the main reader, on its free daily quota (`GEMINI_API_KEY`).

**OpenAI is an optional second reader** (`radar/openai_reader.py`). It is off unless the secret `OPENAI_API_KEY` exists, and it is asked only after
both Gemini models have said their daily quota is spent, so Gemini is always used first and a run carries on instead of stopping. It makes at most
`RESEARCH_OPENAI_MAX_CALLS` calls in a run (default 150, about 20 documents; never above 600), and it stops for the run if the account has no credit.
A dossier it helped with says so in its source (`model` reads "gemini-... + gpt-..."), and the run's log line counts its calls. The one pass that sends
the PDF file itself is not sent to it and stays undone. Only the extracted text of a public offer document is sent.

To turn it on: Settings, Secrets and variables, Actions, add the secret `OPENAI_API_KEY` (an API key from platform.openai.com; a ChatGPT subscription
does not include one and is billed separately). Optional repository variables: `OPENAI_MODEL` (default `gpt-4.1-mini`) and `RESEARCH_OPENAI_MAX_CALLS`.
To turn it off, delete the secret.

## Security

- **Secrets** live only in GitHub Actions secrets and are never printed. The repo and its full history were scanned for
  tokens and chat ids and hold none. Keep it that way: the repo is public, so its Actions logs are public too.
- **Dashboard hardening.** A Content Security Policy in the page allows only its own one script (matched by hash),
  blocks every outside request and form, and sends no referrer. Names and links from outside sources are written as
  plain text, only `http(s)` links are kept, and links open with `rel="noopener noreferrer"`.
- **Workflows** run with the least permission they need (`contents: read`, and `contents: write` only where state is
  committed). Third-party actions are pinned to exact commit SHAs, and Dependabot proposes updates weekly.
- **The bot** should be an administrator of the channel with only the "Post messages" right.
- **Public page.** GitHub Pages on a public repo is visible to anyone with the link. The page is marked `noindex`, but
  keep the repo private (Pages then needs a paid plan) if the content should not be public.
