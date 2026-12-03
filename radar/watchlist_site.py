"""Build the private Watchlist Desk page into docs/watchlist.html.

The page is one static file with its own Content-Security-Policy: it may talk to this site and to the team's Supabase
project, and nowhere else. It carries two public values, the project address and the publishable key (sb_publishable_...),
which Supabase designs to be shipped in a web page; everything a member can read or change is decided by the database's row
level security and the member's own sign-in. The secret key (sb_secret_...) is never read here, so it cannot end up in the page.

Nothing is built, and nothing is written, unless SUPABASE_URL is set. A value that looks wrong stops the build with a message
that names the setting and never repeats the value."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path

from . import watchlist_topics

TEMPLATE = Path(__file__).with_name("watchlist.html")
SCRIPT = Path(__file__).with_name("watchlist.js")
FACTS = Path(__file__).with_name("watchlist_facts.js")   # the "What changed" rules; placed ahead of the page script, inside the same single hashed <script>
URL_RE = re.compile(r"^https://[a-z0-9]{8,40}\.supabase\.co$")
KEY_RE = re.compile(r"^sb_publishable_[A-Za-z0-9_-]{16,}$")
PLACEHOLDERS = ("__SCRIPT__", "__CONFIG__", "__SUPABASE_ORIGIN__", "__SCRIPT_HASH__")


class WatchlistSiteError(Exception):
    """The settings cannot make a safe page. The message never contains a key."""


def settings(env=None) -> tuple[str, str] | None:
    """(project address, publishable key) when the page should exist, None when it should not, an error when a value is wrong."""
    env = os.environ if env is None else env
    url = (env.get("SUPABASE_URL") or "").strip().rstrip("/")
    if not url:
        return None
    key = (env.get("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    if not URL_RE.match(url):
        raise WatchlistSiteError("SUPABASE_URL must look like https://<project-ref>.supabase.co")
    if not key:
        raise WatchlistSiteError("SUPABASE_PUBLISHABLE_KEY is not set (add the publishable key as a repository variable)")
    # Anything that is not a publishable key is refused by name below; this branch only picks the clearer message for the
    # two common mix-ups (a server-side key, or a legacy JWT key). The page never needs to know what a secret looks like.
    if key.startswith("eyJ") or (key.startswith("sb_") and not key.startswith("sb_publishable_")):
        raise WatchlistSiteError("SUPABASE_PUBLISHABLE_KEY must be the publishable key (sb_publishable_...), not a secret or legacy key")
    if not KEY_RE.match(key):
        raise WatchlistSiteError("SUPABASE_PUBLISHABLE_KEY is not a publishable key (sb_publishable_...)")
    return url, key


def configured(env=None) -> bool:
    """True when the settings are complete and valid; the main page uses it to decide whether to show its link."""
    try:
        return settings(env) is not None
    except WatchlistSiteError:
        return False


def _safe_json(obj: object) -> str:
    # '</' and the two JS line separators can end a <script> block early; escape them.
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _script_hash(html: str) -> str:
    m = re.search(r"<script>(.*?)</script>", html, re.S)
    if not m:
        raise WatchlistSiteError("the page template has no executable script")
    return "sha256-" + base64.b64encode(hashlib.sha256(m.group(1).encode("utf-8")).digest()).decode()


def render(url: str, key: str) -> str:
    html = TEMPLATE.read_text(encoding="utf-8")
    code = FACTS.read_text(encoding="utf-8").rstrip("\n") + "\n" + SCRIPT.read_text(encoding="utf-8")
    if "</script" in code.lower() or "<!--" in code:
        raise WatchlistSiteError("the page script contains markup that would end the script early")
    html = html.replace("__SCRIPT__", code.strip("\n"))
    html = html.replace("__CONFIG__", _safe_json({"url": url, "key": key, "rules": watchlist_topics.page_config()}))
    html = html.replace("__SUPABASE_ORIGIN__", url)
    html = html.replace("__SCRIPT_HASH__", _script_hash(html))
    for token in PLACEHOLDERS:
        if token in html:
            raise WatchlistSiteError("the page template still has " + token)
    return html


def build_watchlist_site(env=None, out_path: str | None = None) -> bool:
    """Writes docs/watchlist.html. Returns True when a page was written (or was already current), False when not configured."""
    env = os.environ if env is None else env
    found = settings(env)
    if found is None:
        return False
    html = render(*found)
    target = Path(out_path or env.get("RADAR_WATCHLIST_SITE") or "docs/watchlist.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_text(encoding="utf-8") != html:
        target.write_text(html, encoding="utf-8")
    return True


def main() -> None:
    try:
        print("watchlist page built" if build_watchlist_site() else "watchlist page skipped (SUPABASE_URL is not set)")
    except WatchlistSiteError as e:
        raise SystemExit(f"watchlist page: {e}")


if __name__ == "__main__":
    main()
