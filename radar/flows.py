"""Daily FII/FPI and DII cash-market activity (buy, sell and net, in ₹ crore).

Source: the combined MSE, NSE and BSE report that MSE publishes after each session
(https://www.msei.in/downloads/equity-reports/fii-dii-activities). It shows one trading day, so the radar keeps its
own history in data/flows.json, one row per day, and the Sector Outlook page draws from that. The exchanges call the
figures provisional; a later run replaces a day's row if the report is revised.

History is kept for good: every session the radar has saved stays in the file, and the page gets the newest SHOW_DAYS
sessions plus a month-by-month roll-up of all of them for its "All time" view. The report cannot be asked for an older
day, so earlier history can only come from an optional file, data/flows_seed.csv (see read_seed), which fills in dates
the radar has no row for; a date the radar saved itself is never overwritten by the file.

A page that does not parse, or numbers that do not add up, leave the saved history as it was."""
from __future__ import annotations

import csv
import html
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

URL = "https://www.msei.in/downloads/equity-reports/fii-dii-activities"
KEEP_DAYS = 12000     # rows kept in the file: no real limit (about 40 years of sessions), so "all time" never loses a day
SHOW_DAYS = 90        # rows sent to the page
REFRESH_MINUTES = 60  # the report changes once a day, so there is no need to ask more often
EVENING_REFRESH_MINUTES = 15  # but on a weekday evening, until that day's report is saved, look more often
EVENING = (time(16, 0), time(22, 0))  # the exchanges usually publish the day's figures in this window
IST = timezone(timedelta(hours=5, minutes=30))

_NUM = r"(-?[\d,]+(?:\.\d+)?)"
_DATE = r"(\d{1,2}-[A-Za-z]{3}-\d{4})"


SEED_COLUMNS = ["date", "fii_buy_cr", "fii_sell_cr", "fii_net_cr", "dii_buy_cr", "dii_sell_cr", "dii_net_cr"]


class FlowsError(Exception):
    pass


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _day(text: str) -> date:
    return datetime.strptime(text, "%d-%b-%Y").date()


def _plain(page: str) -> str:
    page = re.sub(r"(?is)<(script|style).*?</\1>", " ", page)
    page = re.sub(r"<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page).replace("\xa0", " "))


def parse(page: str) -> dict:
    """Returns {"d": "YYYY-MM-DD", "fb", "fs", "fn", "db", "ds", "dn"} for the day on the report, or raises."""
    text = _plain(page)
    fii = re.search(r"FII/FPI\s+" + _DATE + r"\s+" + _NUM + r"\s+" + _NUM + r"\s+" + _NUM, text)
    dii = re.search(r"\bDII\s+" + _DATE + r"\s+" + _NUM + r"\s+" + _NUM + r"\s+" + _NUM, text)
    if not fii or not dii:
        raise FlowsError("the FII or DII row was not found on the report")
    try:
        f_day, d_day = _day(fii.group(1)), _day(dii.group(1))
    except ValueError as e:
        raise FlowsError("a date on the report could not be read") from e
    if f_day != d_day:
        raise FlowsError(f"the FII row is for {f_day} but the DII row is for {d_day}")
    row = {"d": f_day.isoformat()}
    for key, m in (("f", fii), ("d", dii)):
        buy, sell, net = (_number(m.group(i)) for i in (2, 3, 4))
        if buy < 0 or sell < 0 or buy > 1e7 or sell > 1e7:
            raise FlowsError("a buy or sell value is outside any sensible range")
        if abs((buy - sell) - net) > 0.5:
            raise FlowsError("net value does not equal buy minus sell")
        row[key + "b"], row[key + "s"], row[key + "n"] = round(buy, 2), round(sell, 2), round(net, 2)
    return row


def merge(days: list[dict], row: dict) -> list[dict]:
    """Add the day, replacing an earlier row for the same date, oldest first, newest KEEP_DAYS kept."""
    out = {d["d"]: d for d in days if isinstance(d, dict) and d.get("d")}
    out[row["d"]] = row
    return [out[k] for k in sorted(out)][-KEEP_DAYS:]


def _check(row: dict) -> dict:
    """The same sanity checks for a day from the report or from the seed file."""
    for key in ("fb", "fs", "db", "ds"):
        if not (0 <= row[key] <= 1e7):
            raise FlowsError("a buy or sell value is outside any sensible range")
    for buy, sell, net in (("fb", "fs", "fn"), ("db", "ds", "dn")):
        if abs((row[buy] - row[sell]) - row[net]) > 0.5:
            raise FlowsError("net value does not equal buy minus sell")
    return {k: (v if k == "d" else round(v, 2)) for k, v in row.items()}


_UNITS = {"cr": 1.0, "crore": 1.0, "crores": 1.0, "lakh": 0.01, "lakhs": 0.01}   # to Rs crore: 100 lakh = 1 crore
_KEYS = ("fb", "fs", "fn", "db", "ds", "dn")


def _head(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")


def _date_cell(raw: str, today: date | None) -> date:
    raw = (raw or "").strip()
    try:
        d = date.fromisoformat(raw)
    except ValueError:
        d = _day(raw)
    if today and d > today:
        raise FlowsError("a future date")
    return d


def _wide(fields: dict[str, str]) -> tuple[list[str], float] | None:
    """One line per day: date, fii_buy_cr ... dii_net_cr. The unit is in the column name (cr, crore, lakh) and every figure is
    brought to crore, so a file kept in lakh is read correctly instead of being taken for crore."""
    for unit, factor in _UNITS.items():
        want = [f"{who}_{leg}_{unit}" for who in ("fii", "dii") for leg in ("buy", "sell", "net")]
        if all(w in fields for w in want):
            return [fields[w] for w in want], factor
    return None


def _long_columns(fields: dict[str, str]) -> tuple[str, str, list[str], float] | None:
    """One line per day and category, as the exchanges' own tables lay it out: Date, Category, Buy Value, Sell Value, Net Value,
    with the unit in the heading, for example "Buy Value (Rs Crores)"."""
    cat = next((h for h in fields if h in ("category", "client_type", "investor")), None)
    if not cat or "date" not in fields:
        return None
    for unit, factor in _UNITS.items():
        cols = []
        for leg in ("buy", "sell", "net"):
            hit = next((h for h in fields if h.startswith(leg) and h.split("_")[-1] == unit), None)
            if not hit:
                break
            cols.append(fields[hit])
        else:
            return fields[cat], fields["date"], cols, factor
    return None


def read_seed(path: str | None, today: date | None = None) -> tuple[list[dict], int]:
    """Days from an optional CSV the user supplies, brought to Rs crore. Two layouts are read:
      - one line per day: date, fii_buy_cr, fii_sell_cr, fii_net_cr, dii_buy_cr, dii_sell_cr, dii_net_cr (the unit in the
        column name: _cr, _crore or _lakh);
      - one line per day and category: Date, Category (FII/FPI or DII), Buy Value, Sell Value, Net Value, the unit in the heading.
    The date may be 2024-03-28 or 28-Mar-2024. Returns (rows, how many lines were skipped). A line that is unreadable,
    future-dated, or whose net is not buy minus sell is skipped, never guessed at; a file whose columns do not say what unit
    they are in is not read at all; a missing file is simply no seed."""
    if not path or not Path(path).exists():
        return [], 0
    rows, skipped = [], 0
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fields = {_head(h): h for h in (reader.fieldnames or []) if h}
            wide, long = _wide(fields), _long_columns(fields)
            if not wide and not long:
                return [], 1
            if wide:
                names, factor = wide
                for line in reader:
                    try:
                        d = _date_cell(line[fields["date"]], today)
                        vals = [_number((line[n] or "").strip()) * factor for n in names]
                        rows.append(_check({"d": d.isoformat(), "fb": vals[0], "fs": vals[1], "fn": vals[2],
                                            "db": vals[3], "ds": vals[4], "dn": vals[5]}))
                    except (FlowsError, ValueError, TypeError, KeyError):
                        skipped += 1
            else:
                cat, dcol, cols, factor = long
                days: dict[str, dict] = {}
                for line in reader:
                    try:
                        d = _date_cell(line[dcol], today).isoformat()
                        who = _head(line[cat])
                        key = "f" if ("fii" in who or "fpi" in who) else "d" if "dii" in who else None
                        if not key:
                            raise FlowsError("a category that is neither FII nor DII")
                        buy, sell, net = (_number((line[c] or "").strip()) * factor for c in cols)
                        days.setdefault(d, {"d": d})[key + "b"], days[d][key + "s"], days[d][key + "n"] = buy, sell, net
                    except (FlowsError, ValueError, TypeError, KeyError):
                        skipped += 1
                for d, row in sorted(days.items()):
                    try:
                        if not all(k in row for k in _KEYS):
                            raise FlowsError("a day with only one of FII and DII")
                        rows.append(_check(row))
                    except FlowsError:
                        skipped += 1
    except (OSError, csv.Error, UnicodeDecodeError):
        return [], 1
    return rows, skipped


def add_missing(days: list[dict], seed: list[dict]) -> tuple[list[dict], int]:
    """Seed days for dates the history does not have. The radar's own rows are never replaced."""
    have = {d["d"] for d in days if isinstance(d, dict) and d.get("d")}
    fresh = {r["d"]: r for r in seed if r["d"] not in have}
    if not fresh:
        return days, 0
    out = {d["d"]: d for d in days if isinstance(d, dict) and d.get("d")}
    out.update(fresh)
    return [out[k] for k in sorted(out)][-KEEP_DAYS:], len(fresh)


def rollup(days: list[dict]) -> dict | None:
    """Every saved session added up by month: {since, sessions, months: [{m, n, fb, fs, fn, db, ds, dn}]}. Sums are
    exact; a month the history only partly covers shows its session count n, so nothing looks more complete than it is."""
    rows = [d for d in days if isinstance(d, dict) and d.get("d")]
    if not rows:
        return None
    months: dict[str, dict] = {}
    for d in rows:
        m = months.setdefault(d["d"][:7], {"m": d["d"][:7], "n": 0, "fb": 0.0, "fs": 0.0, "fn": 0.0, "db": 0.0, "ds": 0.0, "dn": 0.0})
        m["n"] += 1
        for k in ("fb", "fs", "fn", "db", "ds", "dn"):
            m[k] += d[k]
    out = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in months[key].items()} for key in sorted(months)]
    return {"since": min(d["d"] for d in rows), "sessions": len(rows), "months": out}


def _waiting_for_today(now: datetime, saved: dict) -> bool:
    """A weekday evening when today's report is not saved yet: it should appear any time now."""
    t = now.astimezone(IST)
    if t.weekday() >= 5 or not (EVENING[0] <= t.time() < EVENING[1]):
        return False
    days = saved.get("days") or []
    return not days or str(days[-1].get("d", "")) < t.date().isoformat()


def due(now: datetime, saved: dict | None) -> bool:
    if not saved or not saved.get("days"):
        return True
    try:
        updated = datetime.fromisoformat(saved["updated"])
    except (KeyError, ValueError, TypeError):
        return True
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=now.tzinfo)
    minutes = EVENING_REFRESH_MINUTES if _waiting_for_today(now, saved) else REFRESH_MINUTES
    return (now - updated).total_seconds() >= minutes * 60


def _read(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("days"), list) else None


def _write(path: str, data: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def _seeded(path: str, saved: dict | None, seed_path: str | None, now: datetime) -> tuple[dict | None, int, int]:
    """Fold the optional seed file into the saved history when it brings dates the history lacks; saves if it did."""
    rows, skipped = read_seed(seed_path, now.astimezone(IST).date())
    if not rows:
        return saved, 0, skipped
    days, added = add_missing((saved or {}).get("days", []), rows)
    if not added:
        return saved, 0, skipped
    data = dict(saved or {"source": "MSE, NSE and BSE combined FII/FPI and DII cash-market report", "unit": "Rs crore"})
    data["days"] = days   # no "updated" stamp is added here: only a fetch of the report earns one, so the first fetch is not delayed
    _write(path, data)
    return data, added, skipped


def refresh(fetcher, path: str, now: datetime, seed_path: str | None = None) -> tuple[dict | None, dict]:
    """Fetch the report when it is due, add the day to the history and save it. Never raises."""
    saved = _read(path)
    try:
        saved, seeded, seed_skipped = _seeded(path, saved, seed_path, now)
    except Exception:  # noqa: BLE001 - a bad seed file must never stop the report from being saved
        seeded = seed_skipped = 0
    if not due(now, saved):
        info = {"ok": True, "skipped": True, "days": len(saved["days"]), "asof": saved["days"][-1]["d"]}
        if seeded:
            info["seeded"] = seeded
        if seed_skipped:
            info["seed_lines_skipped"] = seed_skipped
        return saved, info
    try:
        res = fetcher.get("flows_msei", URL)
        if not res.ok:
            raise FlowsError(res.error or "no answer")
        row = parse(res.text)
    except Exception as e:  # noqa: BLE001 - a flow problem must never stop filings, alerts or the page build
        note = str(e) if isinstance(e, FlowsError) else type(e).__name__
        info = {"ok": False, "note": "kept previous data: " + note}
        if saved:
            info.update(days=len(saved["days"]), asof=saved["days"][-1]["d"])
        return saved, info
    days = merge((saved or {}).get("days", []), row)
    data = {"source": "MSE, NSE and BSE combined FII/FPI and DII cash-market report", "unit": "Rs crore",
            "updated": now.isoformat(timespec="seconds"), "days": days}
    _write(path, data)
    info = {"ok": True, "days": len(days), "asof": days[-1]["d"]}
    if seeded:
        info["seeded"] = seeded
    if seed_skipped:
        info["seed_lines_skipped"] = seed_skipped
    return data, info


def load(path: str) -> dict | None:
    """What the page gets: the newest SHOW_DAYS rows, or None before the first successful fetch."""
    data = _read(path)
    if not data or not data["days"]:
        return None
    return {"asof": data["days"][-1]["d"], "updated": data.get("updated", ""), "days": data["days"][-SHOW_DAYS:],
            "all": rollup(data["days"])}
