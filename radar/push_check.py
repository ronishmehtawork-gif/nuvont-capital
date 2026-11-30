"""Manual mobile-push set-up helper, run from the 'push-check' workflow.

  preview     send the notification layouts, filled with sample facts, to the private Telegram admin chat.
              Needs no Firebase project, so the wording can be agreed before anything is set up.
  status      check the service account key and the Firebase project by asking Firebase to validate a test message.
              Nothing is delivered to any phone.
  send_test   send a sample filing alert and a sample FII/DII alert, marked "Test:", to the test_alerts topic only.
              Only a phone whose app has subscribed to test_alerts receives them.

The public workflow log only gets short yes/no lines. Anything more goes to the private admin chat."""
from __future__ import annotations

import os
import sys

from .push import (REASONS, SAMPLE_ENTRY, SAMPLE_FLOWS, TOPIC_TEST, Push, filing_message, flows_message)
from .telegram import Telegram, esc


def _admin(tg: Telegram, text: str) -> None:
    if tg.enabled and tg.admin_chat:
        tg.send_admin(text)


def _reason(code: str) -> str:
    return REASONS.get(code) or ("could not get an access token from Google" if code.startswith("token_") else f"Firebase error {code}")


def _layout(title: str, body: str, data: dict) -> str:
    return f"{title}\n{body}\n\n" + "\n".join(f"{k}: {v}" for k, v in data.items())


def preview(tg: Telegram) -> int:
    if not (tg.enabled and tg.admin_chat):
        print("Telegram admin secrets are missing, so the preview cannot be sent.", file=sys.stderr)
        return 1
    samples = (("Filing alert (new_filings)", filing_message(SAMPLE_ENTRY, "sample-example-industries")),
               ("Daily FII and DII alert (daily_fii_dii)", flows_message(SAMPLE_FLOWS)))
    for name, (title, body, data, _collapse) in samples:
        _admin(tg, f"<b>Push preview: {esc(name)}</b>\n<i>Sample facts. This is what the phone shows, then the data the app "
                   f"receives.</i>\n\n<pre>{esc(_layout(title, body, data))}</pre>")
    print("Preview sent to the admin chat.")
    return 0


def status(push: Push, tg: Telegram) -> int:
    if not push.configured:
        print("FCM_SERVICE_ACCOUNT_JSON is " + ("not a valid service account key." if push.error else "not set."), file=sys.stderr)
        return 1
    title, body, data, collapse = filing_message(SAMPLE_ENTRY, "sample-example-industries", test=True)
    res = push.send(TOPIC_TEST, title, body, data, collapse, validate_only=True)
    print("service account and Firebase project:", "ok" if res.ok else f"FAILED ({res.code})")
    _admin(tg, "<b>Push status</b>\n• Firebase project: " + (esc(push.project) + " — credentials accepted, message layout valid"
                                                                 if res.ok else "FAILED, " + esc(_reason(res.code)) + f" ({esc(res.code)})"))
    return 0 if res.ok else 1


def send_test(push: Push, tg: Telegram) -> int:
    if not push.configured:
        print("FCM_SERVICE_ACCOUNT_JSON is " + ("not a valid service account key." if push.error else "not set."), file=sys.stderr)
        return 1
    failed, lines = False, []
    for name, (title, body, data, collapse) in (
            ("filing", filing_message(SAMPLE_ENTRY, "sample-example-industries", test=True)),
            ("fii_dii", flows_message(SAMPLE_FLOWS, test=True))):
        res = push.send(TOPIC_TEST, title, body, data, collapse)
        print(f"test {name}:", "sent" if res.ok else f"FAILED ({res.code})")
        lines.append(f"• {name}: " + ("sent" if res.ok else "FAILED, " + esc(_reason(res.code)) + f" ({esc(res.code)})"))
        failed |= not res.ok
    _admin(tg, f"<b>Push test</b>\nSent to the {TOPIC_TEST} topic only.\n" + "\n".join(lines))
    return 1 if failed else 0


def main() -> int:
    action = (os.getenv("PUSH_ACTION") or "preview").strip()
    tg = Telegram(os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHANNEL", ""),
                  os.getenv("TELEGRAM_ADMIN_CHAT_ID", ""))
    push = Push.from_env()
    if action == "preview":
        return preview(tg)
    if action == "status":
        return status(push, tg)
    if action == "send_test":
        return send_test(push, tg)
    print(f"Unknown action: {action}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
