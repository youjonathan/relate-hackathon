"""The live frame's terminal socket (docs/product-live.md, "The terminal"): takes over one WebSocket upgrade on
`GET /api/product/live/term`. Not built yet: it answers a plain 404."""

import json


def handle(handler, runner, token) -> None:
    """Take over the connection for one terminal. Not built yet: answers 404 and returns."""
    body = json.dumps({"ok": False, "reason": "not built yet"}).encode("utf-8")
    handler.send_response(404)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)
