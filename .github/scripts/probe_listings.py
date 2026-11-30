"""Manual probe for the New Listings tracker. Remove together with listings-probe.yml once the answers are in.

Prints, for the runner GitHub gives us: which NSE files answer (status, size, header line, matching rows), what Yahoo
returns raw for two recent debuts, and what an IPO Platform company page looks like around its lead managers.
Saves nothing and writes nothing back to the repository."""
from __future__ import annotations

import io
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (compatible; nuvont-research-radar/0.1; personal research tool)"
IST = timezone(timedelta(hours=5, minutes=30))
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})


def get(url: str, timeout: int = 30):
    try:
        return S.get(url, timeout=timeout)
    except requests.RequestException as e:
        print(f"   ERROR {type(e).__name__}: {str(e)[:160]}")
        return None


def head(title: str) -> None:
    print(f"\n=== {title}", flush=True)


def peek(url: str, lines: int = 3, want: tuple = ()) -> str | None:
    r = get(url)
    if r is None:
        return None
    print(f"   {url}\n   -> HTTP {r.status_code}, {len(r.content)} bytes, {r.headers.get('content-type', '?')}")
    if r.status_code != 200 or not r.text:
        return None
    rows = r.text.lstrip("﻿").splitlines()
    for ln in rows[:lines]:
        print("   |", ln[:240])
    print(f"   lines: {len(rows)}")
    for w in want:
        hits = [ln for ln in rows if re.search(w, ln, re.I)]
        print(f"   rows matching {w!r}: {len(hits)}")
        for ln in hits[:3]:
            print("   >", ln[:260])
    return r.text


def weekdays_back(n: int) -> list:
    d, out = datetime.now(IST).date(), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def main() -> int:
    head("1. Symbol master files (the SME one parsed to a single row)")
    sme_urls = [
        "https://nsearchives.nseindia.com/content/equities/SME_EQUITY_L.csv",
        "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
        "https://archives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
    ]
    for u in sme_urls:
        text = peek(u, lines=3, want=(r"watrana",))
        if text:
            try:
                from radar.listings import _parse_nse_csv
                print(f"   repo parser -> {len(_parse_nse_csv(text, 'S'))} rows")
            except Exception as e:  # noqa: BLE001
                print("   repo parser failed:", type(e).__name__, e)
    text = peek("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv", lines=2, want=(r"mahanadi",))

    days = weekdays_back(4)
    head("2. Daily bhavcopy (sec_bhavdata_full): official OHLC, volume, TURNOVER_LACS")
    for d in days:
        u = f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
        text = peek(u, lines=2, want=(r"^\s*(MAHACOAL|WATRANA)\s*,",))
        if text:
            ser = Counter(re.split(r"\s*,\s*", ln)[1] for ln in text.splitlines()[1:] if "," in ln)
            print("   series mix:", dict(ser.most_common(12)))

    head("3. SME bhavcopy variants")
    d = days[1] if len(days) > 1 else days[0]
    for u in (
        f"https://nsearchives.nseindia.com/archives/sme/bhavcopy/sme{d:%d%m%y}.csv",
        f"https://nsearchives.nseindia.com/archives/sme/bhavcopy/sme{d:%d%m%Y}.csv",
        f"https://nsearchives.nseindia.com/content/sme/sme{d:%d%m%Y}.csv",
        f"https://nsearchives.nseindia.com/content/equities/sme{d:%d%m%Y}.csv",
    ):
        peek(u, lines=2, want=(r"watrana",))

    head("4. Security-wise price bands")
    for u in (
        f"https://nsearchives.nseindia.com/content/equities/sec_list_{d:%d%m%Y}.csv",
        "https://nsearchives.nseindia.com/content/equities/sec_list.csv",
    ):
        peek(u, lines=2, want=(r"^\s*(MAHACOAL|WATRANA)\s*,",))

    head("5. Yahoo raw: daily (1mo) and 15-minute (5d) for the two debuts")
    for sym in ("MAHACOAL.NS", "WATRANA-SM.NS", "WATRANA-ST.NS", "WATRANA.NS"):
        for rng, itv in (("1mo", "1d"), ("5d", "15m")):
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={itv}"
            r = get(url)
            if r is None:
                continue
            print(f"   {sym} {rng}/{itv} -> HTTP {r.status_code}, {len(r.content)} bytes")
            if r.status_code != 200:
                continue
            try:
                res = r.json()["chart"]["result"][0]
                meta = res.get("meta", {})
                print("   meta:", {k: meta.get(k) for k in ("symbol", "exchangeName", "instrumentType", "firstTradeDate", "regularMarketTime", "dataGranularity")})
                stamps, q = res.get("timestamp") or [], res["indicators"]["quote"][0]
                if itv == "1d":
                    for i, st in enumerate(stamps):
                        print("   day", datetime.fromtimestamp(st, IST).strftime("%Y-%m-%d %H:%M"), [q[k][i] for k in ("open", "high", "low", "close", "volume")])
                else:
                    per = Counter(datetime.fromtimestamp(st, IST).strftime("%Y-%m-%d") for st in stamps)
                    print("   15m bars per IST date:", dict(sorted(per.items())))
                    if stamps:
                        print("   first/last:", datetime.fromtimestamp(stamps[0], IST).strftime("%m-%d %H:%M"), datetime.fromtimestamp(stamps[-1], IST).strftime("%m-%d %H:%M"))
            except Exception as e:  # noqa: BLE001
                print("   parse failed:", type(e).__name__, str(e)[:120])
    r = get("https://query1.finance.yahoo.com/v1/finance/search?q=Watrana%20Rentals&quotesCount=6&newsCount=0")
    if r is not None:
        print(f"   search 'Watrana Rentals' -> HTTP {r.status_code}", [(x.get("symbol"), x.get("exchange")) for x in (r.json().get("quotes") or [])] if r.status_code == 200 else "")

    head("6. IPO Platform company pages: where do the lead managers sit?")
    for u in (
        "https://www.ipoplatform.com/ipo/mahanadi-coalfields-ipo/4797",
        "https://www.ipoplatform.com/ipo/crystal-crop-protection-ipo/4541",
    ):
        r = get(u)
        if r is None or r.status_code != 200:
            print("  ", u, "->", getattr(r, "status_code", None))
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        txt = " ".join(soup.get_text(" ", strip=True).split())
        print(f"   {u} -> {len(r.text)} bytes")
        for m in list(re.finditer(r"(lead manager|merchant banker|book running|BRLM)", txt, re.I))[:4]:
            print("   text:", txt[max(0, m.start() - 60): m.start() + 260])
        print("   strong tags:", [s.get_text(' ', strip=True) for s in soup.find_all("strong")][:14])
        print("   company-info boxes:", len(soup.select("div.company-info")))
        for a in soup.find_all("a", href=True):
            if re.search(r"lead|banker|merchant", a.get_text(" ", strip=True) + a["href"], re.I):
                print("   link:", a.get_text(" ", strip=True)[:60], "->", a["href"][:100])
                break
        for kw in ("Listing Date", "Listing Price", "Listed at", "Issue Size"):
            m = re.search(kw + r".{0,90}", txt, re.I)
            if m:
                print("   field:", m.group(0))
    r = get("https://www.ipoplatform.com/")
    if r is not None and r.status_code == 200:
        soup = BeautifulSoup(r.text, "html.parser")
        seen = []
        for a in soup.find_all("a", href=True):
            t = a.get_text(" ", strip=True)
            if re.search(r"list|perform|track|history|allot|gmp", a["href"] + t, re.I) and a["href"] not in seen:
                seen.append(a["href"])
        print("   homepage links worth a look:", seen[:25])
    return 0


if __name__ == "__main__":
    sys.exit(main())
