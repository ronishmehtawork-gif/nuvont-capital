"""A small public health file (data/diagnostics.json) that says what each data job did on its last run.

It holds counts and short error text only, never secrets, ids or full page bodies, because the repo is public.
The file is rewritten only when a section's content changes, so quiet runs cause no commit."""
from __future__ import annotations

import json
import os
from pathlib import Path


def path() -> str:
    return os.getenv("RADAR_DIAG", "data/diagnostics.json")


def record(section: str, info: dict, file: str | None = None, merge: bool = False, drop: tuple = ()) -> None:
    """Never raises: a diagnostics problem must not stop a data job.
    merge=True lays info over what the section already holds, for a job that knows only part of it (the market job knows
    the FII/DII half of the push section, not the filings half); keys named in drop are removed unless info has them."""
    target = Path(file or path())
    try:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if merge and isinstance(data.get(section), dict):
            info = {**{k: v for k, v in data[section].items() if k not in drop or k in info}, **info}
        if data.get(section) == info:
            return
        data[section] = info
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
