"""Manual probe, part 2: where does IPO Platform keep the FULL lead-manager list?

The DRHP-filed list cards cut long lists to 'A, B +N more'. This prints the raw card HTML for two truncated companies and
every place their company page mentions the managers we already know, so the parser can be written against what is there.
Prints only. Remove with listings-probe.yml once the answers are in."""
from __future__ import annotations

import re
import sys

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (compatible; nuvont-research-radar/0.1; personal research tool)"
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})
BASE = "https://www.ipoplatform.com"


def get(url: str):
    try:
        r = S.get(url, timeout=40)
        print(f"   GET {url} -> HTTP {r.status_code}, {len(r.text)} chars")
        return r if r.status_code == 200 else None
    except requests.RequestException as e:
        print(f"   ERROR {url}: {type(e).__name__}")
        return None


def flat(s: str, n: int = 700) -> str:
    return re.sub(r"\s+", " ", s)[:n]


def main() -> int:
    print("=== 1. DRHP-filed list cards: how a truncated manager box looks in raw HTML")
    for seg in ("mainboard", "sme"):
        r = get(f"{BASE}/ipo/drhp-filed-{seg}-ipos")
        if not r:
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        items = soup.select("div.item")
        more = 0
        shown = 0
        for item in items:
            tag = item.select_one(".company-name a[title]")
            title = tag["title"] if tag else ""
            for box in item.select("div.company-info"):
                txt = box.get_text(" ", strip=True)
                if "merchant bankers" not in txt.lower():
                    continue
                if re.search(r"\+\s*\d+\s*more", txt, re.I):
                    more += 1
                    if shown < 2:
                        shown += 1
                        print(f"   [{seg}] truncated card: {title!r}")
                        print("   RAW:", flat(str(box), 1400))
                        for el in item.find_all(True):
                            for a in ("title", "data-original-title", "data-content", "data-bs-content", "data-bs-title", "data-tippy-content"):
                                v = el.get(a)
                                if v and re.search(r"capital|securities|advisors|partners|bank", v, re.I):
                                    print(f"   ATTR {a} on <{el.name}>: {flat(v, 300)}")
        print(f"   [{seg}] cards: {len(items)}, with '+N more': {more}")

    print("\n=== 2. Company pages: every mention of managers we already know")
    pages = (
        (f"{BASE}/ipo/mahanadi-coalfields-ipo/4797", ("Axis Capital", "IDBI Capital")),
        (f"{BASE}/ipo/crystal-crop-protection-ipo/4541", ("IIFL Securities", "DAM Capital")),
    )
    for url, names in pages:
        r = get(url)
        if not r:
            continue
        html = r.text
        for nm in names:
            hits = list(re.finditer(re.escape(nm), html, re.I))
            print(f"   '{nm}': {len(hits)} mention(s)")
            for m in hits[:3]:
                print("   CTX:", flat(html[max(0, m.start() - 260): m.end() + 420], 700))
        soup = BeautifulSoup(html, "html.parser")
        anchors = [
            (a.get_text(" ", strip=True), a["href"])
            for a in soup.find_all("a", href=True)
            if re.search(r"/merchant-bankers?/", a["href"]) and "top-" not in a["href"]
        ]
        print("   merchant-banker links on page:", anchors[:14])
        for h in soup.find_all(re.compile("^h[1-6]$")):
            t = h.get_text(" ", strip=True)
            if re.search(r"lead manager|merchant|brlm|book running|bankers|registrar", t, re.I):
                nxt = h.find_next(string=True)
                print(f"   HEADING <{h.name}>: {t[:90]} | parent class={h.parent.get('class')}")
                sib = h.find_next(["p", "div", "ul", "table"])
                if sib:
                    print("   NEXT:", flat(sib.get_text(' ', strip=True), 400))
        for sc in soup.find_all("script"):
            t = sc.string or ""
            if re.search(r"lead.?manager|brlm|merchant.?banker", t, re.I):
                print("   SCRIPT mention:", flat(t[max(0, re.search(r'lead.?manager|brlm|merchant.?banker', t, re.I).start() - 80):], 400))
    return 0


if __name__ == "__main__":
    sys.exit(main())
