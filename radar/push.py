"""Mobile push alerts through Firebase Cloud Messaging (HTTP v1), sent to topics.

It is a third, independent channel next to Telegram and WhatsApp. The app subscribes to a topic on the phone itself,
so no device token, address or any other personal data is ever stored here or sent through here:

    new_filings     every filing the radar has just announced on Telegram (all of ALERT_EVENTS), event in the title
    daily_fii_dii   one alert per trading day when a new session's FII and DII cash-market figures are saved
    test_alerts     only for the manual push-check workflow

It uses the same rules as the other channels for what is news (alerted, not baseline, not backfill, first seen in the
last 24 hours, and not before push was switched on), sends at most MAX_INDIVIDUAL filings one by one per run and folds
the rest into one digest, and saves its own progress after every send. A push problem never blocks Telegram, WhatsApp,
the saved state or the page. Without FCM_SERVICE_ACCOUNT_JSON it does nothing.

Nothing here prints or stores the service account key, an access token or an exception's text: the state and
diagnostics files and the run log are public."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

import requests

from .models import ALERT_EVENTS, company_ids

IST = ZoneInfo("Asia/Kolkata")
TOPIC_FILINGS, TOPIC_FLOWS, TOPIC_TEST = "new_filings", "daily_fii_dii", "test_alerts"
TOPICS = (TOPIC_FILINGS, TOPIC_FLOWS)
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
WINDOW = timedelta(hours=24)  # an alert older than this is history, not news
MAX_TRIES = 6  # runs that may retry one filing (about six hours)
MAX_INDIVIDUAL = 5  # filings sent one by one in a run; the rest go out as one digest
MAX_FLOW_AGE_DAYS = 3  # a session older than this is not announced late
MAX_BYTES = 3500  # FCM allows 4096 for the whole message
UNICODE_MINUS = "−"

TITLES = {"drhp_filed": "New DRHP filed", "drhp_refiled": "DRHP refiled", "approval": "Approval update",
          "issue": "Issue update", "addendum": "DRHP addendum"}
SEGMENTS = {"sme": "SME", "mainboard": "Mainboard"}

# Where an FCM answer leads. "all": the credentials, project or Apple key are the problem, so nothing can be sent until
# it is fixed. "retry": try again next run. "dead": this message itself is refused, so drop it and carry on.
FATAL = {"UNAUTHENTICATED", "PERMISSION_DENIED", "THIRD_PARTY_AUTH_ERROR", "SENDER_ID_MISMATCH", "NOT_FOUND"}
TRANSIENT = {"UNAVAILABLE", "INTERNAL", "QUOTA_EXCEEDED", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED"}
REASONS = {
    "UNAUTHENTICATED": "Firebase rejected the service account credentials",
    "PERMISSION_DENIED": "the service account may not send messages (it needs the Firebase Cloud Messaging API Admin role "
                         "and the Cloud Messaging API enabled)",
    "THIRD_PARTY_AUTH_ERROR": "Apple push credentials (the APNs key) are missing or wrong in the Firebase project",
    "SENDER_ID_MISMATCH": "the credentials belong to a different Firebase project",
    "NOT_FOUND": "the Firebase project or the Cloud Messaging API was not found",
    "INVALID_ARGUMENT": "Firebase refused the message",
    "QUOTA_EXCEEDED": "Firebase is limiting how fast messages are sent",
    "UNAVAILABLE": "Firebase is temporarily unavailable",
    "INTERNAL": "Firebase had a temporary problem",
    "network": "could not reach Firebase",
    "bad_service_account": "FCM_SERVICE_ACCOUNT_JSON is not a valid service account key",
}


# ---------------------------------------------------------------- text, numbers, ids ---------------------------------

def clean(text: object, limit: int = 200) -> str:
    """One line, no control characters or runs of spaces, cut at limit. May be empty."""
    t = re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(text or "")).strip()
    return t[: limit - 1].rstrip() + "…" if len(t) > limit else t


def safe_https(url: object) -> str:
    """Only https links go into an alert: iOS blocks plain http, and nothing else (javascript:, data:) may through."""
    u = str(url or "").strip()
    return u if re.match(r"^https://[^\s\"'<>]+$", u) and len(u) <= 500 else ""


def inr_cr(value: float) -> str:
    """+₹1,234 Cr / −₹2,345 Cr, Indian digit grouping, whole crore rounded half away from zero, no sign on zero."""
    n = int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    digits = str(abs(n))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = ",".join(reversed([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)]))
        digits = head + "," + tail
    sign = "+" if n > 0 else UNICODE_MINUS if n < 0 else ""
    return f"{sign}₹{digits} Cr"


def collapse_id(kind: str, *parts: str) -> str:
    """apns-collapse-id, which APNs limits to 64 bytes: a short hash, so a long company name cannot break it. If the same
    message is ever sent twice (a run killed between the send and the save), the phone shows one banner, not two."""
    if kind == "flows":
        return f"flows-{parts[0]}"
    return f"{kind}-" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def _when(iso: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso))
    except ValueError:
        return None


def _day(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{d.day} {d.strftime('%b')}"


# ---------------------------------------------------------------- the messages ---------------------------------------

def filing_message(entry: dict, company_id: str, test: bool = False) -> tuple[str, str, dict, str]:
    """(title, body, data, collapse id) for one filing. `data` is all strings and carries enough for the app to show the
    filing without waiting for the website feed to update."""
    info = entry.get("info") or {}
    docs = entry.get("documents") or []
    first_source = next(iter((entry.get("sources") or {}).values()), "")
    doc = next((u for u in (safe_https(docs[0].get("url")) if docs and isinstance(docs[0], dict) else "",
                            safe_https(entry.get("official_url")), safe_https(first_source)) if u), "")
    banks = [b.strip() for b in re.sub(r"\s*\+\s*\d+\s*more\s*$", "", str(info.get("bankers") or "")).split(",") if b.strip()]
    company = clean(entry.get("company"), 120) or "A company"
    segment = SEGMENTS.get(entry.get("segment"), "")
    body = clean(" · ".join(p for p in (company, segment, clean(info.get("sector"), 60), ", ".join(banks[:2])) if p), 170)
    event = entry.get("event") or ""
    when = (entry.get("filed_on") or "")[:10] or (entry.get("first_seen") or "")[:10]
    data = {"type": "filing", "key": company_id, "company": company, "event": event, "date": when,
            "segment": str(entry.get("segment") or ""), "sector": clean(info.get("sector"), 100),
            "managers": clean(", ".join(banks), 200), "doc_url": doc}
    title = ("Test: " if test else "") + TITLES.get(event, "Filing update")
    key = f"{company_id}|{event}|{entry.get('first_seen', '')}"
    return title, body, data, collapse_id("filing", key)


def digest_message(items: list[tuple[str, dict]], ids: dict) -> tuple[str, str, dict, str]:
    names = [clean(e.get("company"), 60) or "A company" for _, e in items]
    n = len(items)
    shown = ", ".join(names[:3]) + (f" and {n - 3} more" if n > 3 else "")
    title = f"{n} more new filing{'s' if n != 1 else ''}"
    keys = [ids.get(k.split("|")[0], "") for k, _ in items][:12]
    data = {"type": "filings_digest", "count": str(n), "companies": clean("; ".join(names[:8]), 400),
            "keys": ",".join(k for k in keys if k)[:300]}
    return title, clean(shown, 170), data, collapse_id("filings-digest", *[k for k, _ in items])


def flows_message(row: dict, test: bool = False) -> tuple[str, str, dict, str]:
    fn, dn = float(row["fn"]), float(row["dn"])
    title = f"{'Test: ' if test else ''}FII & DII flows, {_day(row['d'])}"
    body = f"FII net {inr_cr(fn)} · DII net {inr_cr(dn)} · Combined {inr_cr(fn + dn)}"
    data = {"type": "flows", "date": row["d"], "fii_net_cr": f"{fn:.2f}", "dii_net_cr": f"{dn:.2f}",
            "combined_net_cr": f"{fn + dn:.2f}", "provisional": "true"}
    return title, body, data, collapse_id("flows", row["d"])


SAMPLE_ENTRY = {"company": "SAMPLE Example Industries Limited", "event": "drhp_filed", "segment": "sme",
                "filed_on": "2026-11-26", "first_seen": "2026-11-26T10:00:00+05:30",
                "info": {"sector": "Engineering", "bankers": "Example Capital Private Limited"},
                "documents": [{"label": "DRHP", "url": "https://www.sebi.gov.in/example"}]}
SAMPLE_FLOWS = {"d": "2026-11-26", "fn": -1234.4, "dn": 2345.6}


# ---------------------------------------------------------------- credentials and the FCM API ------------------------

def parse_service_account(raw: object) -> tuple[dict | None, str]:
    """(key, "") for a usable service account key given as JSON or base64 of that JSON; (None, "") when nothing is set;
    (None, "bad_service_account") when something is set but is not a usable key. The text is never echoed."""
    text = str(raw or "").strip()
    if not text:
        return None, ""
    try:
        info = json.loads(text if text.startswith("{") else base64.b64decode(text).decode("utf-8"))
    except Exception:  # noqa: BLE001 - whatever is wrong, say only that it is not a key
        return None, "bad_service_account"
    ok = (isinstance(info, dict) and info.get("type") == "service_account" and info.get("private_key")
          and info.get("client_email") and re.match(r"^[a-z][a-z0-9-]{4,60}$", str(info.get("project_id") or "")))
    return (info, "") if ok else (None, "bad_service_account")


class GoogleToken:
    """A short-lived OAuth 2.0 access token (about an hour) for the Firebase messaging scope, from the service account key."""

    def __init__(self, info: dict, session=None):
        self.info, self.session, self._token = info, session, ""

    def get(self, force: bool = False) -> str:
        if force or not self._token:
            from google.auth.transport.requests import Request  # local imports: only a configured run needs google-auth
            from google.oauth2 import service_account
            creds = service_account.Credentials.from_service_account_info(self.info, scopes=[SCOPE])
            creds.refresh(Request(session=self.session))
            self._token = creds.token or ""
        return self._token


@dataclass
class Result:
    scope: str = "ok"  # ok | dead | retry | all
    code: str = ""

    @property
    def ok(self) -> bool:
        return self.scope == "ok"


def classify(status: int, body: dict) -> Result:
    err = body.get("error") if isinstance(body.get("error"), dict) else {}
    detail = next((d.get("errorCode") for d in err.get("details") or [] if isinstance(d, dict) and d.get("errorCode")), "")
    code = re.sub(r"[^A-Za-z0-9_]", "", str(detail or err.get("status") or f"http{status}"))[:40]
    if code in FATAL or status in (401, 403, 404):
        return Result("all", code)
    if code in TRANSIENT or status == 429 or status >= 500:
        return Result("retry", code)
    if code == "INVALID_ARGUMENT" or status == 400:
        return Result("dead", code)
    return Result("retry", code)  # an unknown answer is tried again; the retry limit ends it if it never clears


class Push:
    """Sends to FCM topics. Without a service account key it does nothing."""

    def __init__(self, service_account: str = "", session=None, token_source=None, pause: float = 0.3,
                 max_individual: int = MAX_INDIVIDUAL):
        self.key, self.error = parse_service_account(service_account)
        self.project = str((self.key or {}).get("project_id") or "")
        self.session = session or requests.Session()
        self.token_source = token_source or (GoogleToken(self.key, self.session) if self.key else None)
        self.pause = pause
        self.max_individual = max_individual

    @classmethod
    def from_env(cls, env=None) -> "Push":
        env = os.environ if env is None else env
        return cls(env.get("FCM_SERVICE_ACCOUNT_JSON", ""))

    @property
    def configured(self) -> bool:
        return self.key is not None

    def status(self) -> dict:
        if not self.configured:
            return {"configured": False, **({"error": self.error} if self.error else {})}
        return {"configured": True, "topics": list(TOPICS)}

    # -------- HTTP
    def _bearer(self, force: bool = False) -> tuple[str, Result | None]:
        try:
            return self.token_source.get(force), None
        except Exception as e:  # noqa: BLE001 - never print the text: it can carry parts of the request
            name = type(e).__name__
            print(f"[push] could not get an access token: {name}", file=sys.stderr)
            transient = name == "TransportError" or isinstance(e, (requests.RequestException, OSError))
            return "", Result("retry" if transient else "all", f"token_{name}"[:40])

    def send(self, topic: str, title: str, body: str, data: dict, collapse: str = "", validate_only: bool = False) -> Result:
        """One message to one topic. Never raises. validate_only asks Firebase to check the message and the credentials
        without delivering anything."""
        try:
            return self._send(topic, title, body, data, collapse, validate_only)
        except Exception as e:  # noqa: BLE001
            print(f"[push] unexpected error: {type(e).__name__}", file=sys.stderr)
            return Result("retry", type(e).__name__[:40])

    def _send(self, topic, title, body, data, collapse, validate_only=False) -> Result:
        headers = {"apns-priority": "10", "apns-push-type": "alert"}
        if collapse:
            headers["apns-collapse-id"] = collapse
        message = {"message": {
            "topic": topic,
            "notification": {"title": title, "body": body},
            "data": {str(k): str(v) for k, v in data.items()},
            "apns": {"headers": headers,
                     "payload": {"aps": {"sound": "default", "mutable-content": 1, "thread-id": topic}}},
        }}
        if validate_only:
            message["validate_only"] = True
        if len(json.dumps(message, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
            for field in ("managers", "sector", "companies", "keys"):
                message["message"]["data"].pop(field, None)
        token, err = self._bearer()
        if err:
            return err
        url = SEND_URL.format(project=self.project)
        for attempt in (1, 2):
            try:
                r = self.session.post(url, json=message, headers={"Authorization": f"Bearer {token}"}, timeout=20)
            except requests.RequestException as e:
                print(f"[push] network error: {type(e).__name__}", file=sys.stderr)
                return Result("retry", "network")
            if r.status_code == 401 and attempt == 1:  # the token may have just expired: mint one more and try again
                token, err = self._bearer(force=True)
                if err:
                    return err
                continue
            break
        try:
            reply = r.json()
        except ValueError:
            reply = {}
        reply = reply if isinstance(reply, dict) else {}
        if r.status_code < 300 and (reply.get("name") or validate_only):
            return Result("ok")
        return classify(r.status_code, reply)

    # -------- the filings channel
    def deliver_filings(self, state: dict, now: datetime, site_url: str = "", admin=None, checkpoint=None) -> dict:
        """Send the filings that are still waiting. Never raises, and never touches the other channels' fields.
        checkpoint() is called after each send so the caller can save the state."""
        try:
            return self._filings(state, now, admin, checkpoint)
        except Exception as e:  # noqa: BLE001 - push must never stop the radar
            print(f"[push] unexpected error: {type(e).__name__}", file=sys.stderr)
            return {**self.status(), "error": type(e).__name__}

    @staticmethod
    def _eligible(entry: dict, since: datetime, now: datetime) -> bool:
        if not entry.get("alerted") or entry.get("baseline") or entry.get("backfill"):
            return False
        if entry.get("event") not in ALERT_EVENTS or entry.get("push") in ("sent", "gave_up"):
            return False
        seen = _when(entry.get("first_seen"))
        return bool(seen and seen >= since and now - seen <= WINDOW)

    def _filings(self, state, now, admin, checkpoint) -> dict:
        info = self.status()
        if not self.configured:
            return info
        ps = state.setdefault("push", {})
        ps.setdefault("since", now.isoformat(timespec="seconds"))  # filings from before push was switched on are never sent late
        since = _when(ps["since"]) or now
        ids = company_ids(k.split("|")[0] for k in state["seen"])
        pending = [(k, e) for k, e in sorted(state["seen"].items(), key=lambda kv: (kv[1].get("first_seen", ""), kv[0]))
                   if self._eligible(e, since, now)]
        counts = {"eligible": len(pending), "sent": 0, "digest": 0, "retry": 0, "gave_up": 0}
        errors: dict[str, int] = {}
        stop = False
        singles, rest = pending[: self.max_individual], pending[self.max_individual:]

        def settle(res: Result, group: list[tuple[str, dict]]) -> None:
            nonlocal stop
            if res.ok:
                for _, e in group:
                    e["push"] = "sent"
                    e.pop("push_tries", None)
                counts["sent"] += len(group)
                self._recover(ps, admin)
            else:
                errors[res.code] = errors.get(res.code, 0) + len(group)
                if res.scope == "dead":
                    for _, e in group:
                        e["push"] = "gave_up"
                    counts["gave_up"] += len(group)
                elif res.scope == "retry":
                    for _, e in group:
                        e["push_tries"] = e.get("push_tries", 0) + 1
                        if e["push_tries"] >= MAX_TRIES:
                            e["push"] = "gave_up"
                            counts["gave_up"] += 1
                        else:
                            counts["retry"] += 1
                    stop = True  # Firebase is struggling: do not hammer it, the next run tries again
                else:
                    self._down(ps, res, admin)
                    stop = True
            if checkpoint:
                checkpoint()  # a killed run must not resend what already went out

        for key, entry in singles:
            if stop:
                break
            title, body, data, collapse = filing_message(entry, ids.get(key.split("|")[0], ""))
            settle(self.send(TOPIC_FILINGS, title, body, data, collapse), [(key, entry)])
            if entry.get("push") == "sent":
                time.sleep(self.pause)
        if rest and not stop:
            title, body, data, collapse = digest_message(rest, ids)
            res = self.send(TOPIC_FILINGS, title, body, data, collapse)
            settle(res, rest)
            counts["digest"] = 1 if res.ok else 0
        info["filings"] = {k: v for k, v in counts.items() if v or k in ("eligible", "sent")}
        if errors:
            info["filings"]["errors"] = dict(sorted(errors.items()))
        if ps.get("down"):
            info["down"] = dict(sorted(ps["down"].items()))
        return info

    # -------- the daily FII and DII channel
    def deliver_flows(self, state: dict, page: dict | None, now: datetime, admin=None, checkpoint=None) -> dict:
        """One alert for each new trading session in `page` (what flows.load gives). Never raises. checkpoint() is called
        only when state["push"] actually changed, so a normal tick leaves state.json alone."""
        try:
            return self._flows(state, page, now, admin, checkpoint)
        except Exception as e:  # noqa: BLE001
            print(f"[push] unexpected error: {type(e).__name__}", file=sys.stderr)
            return {**self.status(), "error": type(e).__name__}

    def _flows(self, state, page, now, admin, checkpoint) -> dict:
        info = self.status()
        if not self.configured:
            return info
        days = (page or {}).get("days") or []
        row = days[-1] if days and isinstance(days[-1], dict) else None
        try:
            session = date.fromisoformat(str((row or {}).get("d")))
        except ValueError:
            return info
        ps = state.get("push") or {}
        mark = ps.get("flows")
        out = {"sent": 0}
        info["flows"] = out

        def save(**changes) -> None:
            state.setdefault("push", {}).update(changes)
            if checkpoint:
                checkpoint()

        if not mark:  # first run with push on: the latest session is taken as already seen, so nothing old is sent late
            save(flows=row["d"])
            out["seeded"] = True
            return info
        if row["d"] <= mark:  # nothing new, or only a later revision of a session already announced
            return info
        today = now.astimezone(IST).date()
        if session > today:
            return info
        if (today - session).days > MAX_FLOW_AGE_DAYS:
            save(flows=row["d"])
            out["skipped_old"] = 1
            return info
        title, body, data, collapse = flows_message(row)
        res = self.send(TOPIC_FLOWS, title, body, data, collapse)
        if res.ok:
            save(flows=row["d"])
            out["sent"] = 1
            if self._recover(state.setdefault("push", {}), admin) and checkpoint:
                checkpoint()
        elif res.scope == "dead":
            save(flows=row["d"])  # Firebase refuses this message; it would be refused again
            out["errors"] = {res.code: 1}
        else:
            if res.scope == "all":
                out["errors"] = {res.code: 1}
                self._down(state.setdefault("push", {}), res, admin)
                if checkpoint:
                    checkpoint()
            else:
                out["retry"] = 1
        if state.get("push", {}).get("down"):
            info["down"] = dict(sorted(state["push"]["down"].items()))
        return info

    # -------- problems that need a person
    def _down(self, ps: dict, res: Result, admin) -> None:
        """Remember that every send is blocked, and say so once in the private admin chat for each new cause."""
        down = ps.setdefault("down", {})
        if down.get("all") == res.code:
            return
        down["all"] = res.code
        if admin is not None and getattr(admin, "enabled", False):
            from .telegram import esc  # local import: telegram.py has no need of this module
            reason = REASONS.get(res.code) or ("could not get an access token from Google" if res.code.startswith("token_")
                                               else f"Firebase error {res.code}")
            admin.send_admin("<b>Mobile push problem</b>\n• " + esc(reason) + f" (code {esc(res.code)})\n"
                             "Telegram and WhatsApp alerts are not affected. Push is retried every run.")

    def _recover(self, ps: dict, admin) -> bool:
        if not ps.get("down"):
            return False
        del ps["down"]
        if admin is not None and getattr(admin, "enabled", False):
            admin.send_admin("<b>Mobile push recovered</b>\nAlerts are going out again.")
        return True
