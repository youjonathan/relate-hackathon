"""Shared by the demo tests: a clock the tests can move, and a small phone-side client."""
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone


class Clock:
    def __init__(self, start=None):
        self.moment = start or datetime(2026, 11, 28, 9, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.moment

    def advance(self, **kw):
        self.moment += timedelta(**kw)


class Phone:
    """What the phone app does: calls the laptop companion with the pairing code."""

    def __init__(self, port, code):
        self.base = f"http://127.0.0.1:{port}"
        self.code = code

    def call(self, method, path, body=None, code="use-own"):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"X-Pairing-Code": self.code if code == "use-own" else code})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
