"""Manual WhatsApp set-up helper, run from the 'whatsapp-check' workflow.

  preview           print both message layouts, filled with sample facts, in the run log.
                    Needs no Meta account, so the layout can be agreed before anything is set up.
  status            check the token and phone number ID, and the approval status of both templates.
  create_templates  submit both templates to Meta for approval (the exact text is in radar/whatsapp.py).
  send_test         send both templates, with SAMPLE facts, to the first recipient only.

The run log is public, so it only gets short yes/no lines. Meta's own error text, phone numbers and the business
name are never printed."""
from __future__ import annotations

import os
import sys

from .whatsapp import SAMPLES, WhatsApp, join_link, render


def preview() -> int:
    for kind, title in (("drhp", "New DRHP filed"), ("update", "Other filing events")):
        print(f"--- WhatsApp preview: {title} (sample facts; this is the text WhatsApp users will see) ---")
        print(render(kind, SAMPLES[kind]))
        print()
    return 0


def status(wa: WhatsApp) -> int:
    ok = True
    if not wa.configured:
        print("WHATSAPP_TOKEN and WHATSAPP_PHONE_ID are not both set.", file=sys.stderr)
        return 1
    res = wa.verify()
    print("token and phone number ID:", "ok" if res.ok else f"FAILED ({res.reason})")
    ok &= res.ok
    print(f"recipients: {len(wa.recipients)} valid, {wa.invalid} not usable")
    for kind in ("drhp", "update"):
        name = wa.template[kind]
        state = wa.template_status(name) if name else "NOT SET"
        print(f"template {kind}: {state}")
        if kind == "drhp":
            ok &= state in ("APPROVED", "UNKNOWN")
    print("website join link:", "set" if join_link() else "not set")
    return 0 if ok else 1


def create_templates(wa: WhatsApp) -> int:
    if not wa.business_id:
        print("WHATSAPP_BUSINESS_ID (the WhatsApp Business Account ID) is not set.", file=sys.stderr)
        return 1
    failed = False
    for kind in ("drhp", "update"):
        if not wa.template[kind]:
            continue
        res = wa.create_template(kind)
        print(f"template {wa.template[kind]}:", f"submitted ({res.detail})" if res.ok else f"FAILED ({res.reason})")
        failed |= not res.ok
    print("Meta usually answers within minutes to a day.")
    return 1 if failed else 0


def send_test(wa: WhatsApp) -> int:
    if not wa.enabled:
        print("Token, phone number ID and at least one recipient are needed.", file=sys.stderr)
        return 1
    to, failed = wa.recipients[0], False
    for kind in ("drhp", "update"):
        if not wa.template[kind]:
            continue
        res = wa.send_template(to, kind, SAMPLES[kind])
        print(f"test {kind}:", "sent" if res.ok else f"FAILED ({res.reason})")
        failed |= not res.ok
    return 1 if failed else 0


def main() -> int:
    action = (os.getenv("WA_ACTION") or "preview").strip()
    wa = WhatsApp.from_env()
    if action == "preview":
        return preview()
    if action == "status":
        return status(wa)
    if action == "create_templates":
        return create_templates(wa)
    if action == "send_test":
        return send_test(wa)
    print(f"Unknown action: {action}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
