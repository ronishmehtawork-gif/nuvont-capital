"""Shared test doubles for the Team Watchlist workers. Nothing here touches the network."""
from __future__ import annotations

import json


class FakeResp:
    def __init__(self, status=200, body="", ctype="application/json", url=""):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.text = self.content.decode("utf-8", "replace")
        self.ok = 200 <= status < 400
        self.headers = {"content-type": ctype}
        self.url = url

    def json(self):
        return json.loads(self.text)


class FakeWeb:
    """requests.Session look-alike for the public web. `routes` maps a URL fragment to a FakeResp, a list of them
    (answered in turn, the last one repeating), or a callable(url, headers) -> FakeResp."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.headers: dict = {}
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, headers=None, timeout=None, **_):
        self.calls.append((url, dict(headers or {})))
        for frag, r in self.routes.items():
            if frag in url:
                if callable(r):
                    return r(url, headers or {})
                if isinstance(r, list):
                    return r.pop(0) if len(r) > 1 else r[0]
                return r
        return FakeResp(404, "not found", "text/plain")


class FakeSupabase:
    """requests.Session look-alike for PostgREST. Records every request; `answers` is a list of FakeResp used in order
    (default: 200 with an empty list)."""

    def __init__(self, answers=None):
        self.answers = list(answers or [])
        self.calls: list[dict] = []

    def request(self, method, url, params=None, data=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": dict(params or {}), "body": json.loads(data) if data else None, "headers": dict(headers or {})})
        if self.answers:
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return FakeResp(200, "[]")


class FakeGemini:
    """requests.Session look-alike for the AI call: get() is unused, post() records and answers in order."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.headers: dict = {}
        self.calls: list[dict] = []

    def get(self, *a, **k):
        raise AssertionError("no GET expected")

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "body": json, "headers": dict(headers or {})})
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a
