"""A small local server that hands out the page's data as JSON (docs/page-data.md).

Run from the repo root:
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N] [--project FOLDER]

Also serves the app's page (GET / and the files under /app/, docs/app-screens.md).
Listens on 127.0.0.1 only. It refuses a request whose Host or Origin is not this server's own
page address. It reads through Relate's live read-only server and never opens the store for
writing. The write routes (docs/app-writes.md) save unsigned drafts, admission requests and the Notes
assistant's suggestions as files and send every change to the running gatekeeper's socket; the server holds no key. It
prints one line per request and shuts the Relate server down on Ctrl-C and on exit.
"""

import argparse
import html
import json
import os
import secrets
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import agentroutes, assistant, claudecode, design, designroutes, drawingroutes, firstplan, judgepath, liveroutes, liveterm, pinroutes, pins, productsketch, queuestate, slips
from . import switches as switch_file
from .name import DISPLAY_NAME
from .appwrites import AppWrites, WriteError
from .crewwrites import CrewWrites
from .eventstate import EventStateError
from .schema import ITEM_ID
from .pagedata import NotFound, PageData, PageDataError
from .talkanswers import Background as TalkAnswers
from .talkheadsup import Background as TalkHeadsUp
from .invitewrites import InviteWrites
from .noteswrites import NotesWrites
from .talkchatwrites import TalkChatWrites
from .talknextwrites import TalkNextWrites
from .talkwrites import TalkWrites
from .video.routes import VideoRoutes

DEFAULT_PORT = 8770
DRAWING_WATCH_STOP_SECONDS = 30   # how long `DrawingWatch.stop` waits for its thread to end
MAX_BODY = 1_000_000  # bytes; the most a write request may carry (a record line is at most this)
ADDRESSES = ["/api/copies", "/api/changes", "/api/changes/<id>", "/api/helpers", "/api/graph",
             "/api/assistant", "/api/suggestions", "/api/suggestions/<id>", "/api/passkey", "/api/demo", "/api/event",
             "/api/event/suggest/<id>", "/api/research", "/api/queue", "/api/decided", "/api/switches", "/api/questions", "/api/listings",
             "/api/talk", "/api/talk/next", "/api/talk/chat", "/api/talk/<id>", "/api/reports/<id>", "/api/notes", "/api/invite", "/api/room", "/api/rights", "/api/connection", "/api/work", "/api/judge", "/api/first-plan",
             "/api/agents", "/api/agents/weekly/<id>", "/api/agents/<run>/<n>/diff"]
WRITE_ADDRESSES = ["/api/drafts", "/api/drafts/<id>", "/api/drafts/<id>/preview",
                   "/api/drafts/<id>/challenge", "/api/drafts/<id>/sign", "/api/drafts/<id>/drop", "/api/listings/<id>/end", "/api/admission",
                   "/api/suggestions", "/api/demo/drafts", "/api/demo/runs", "/api/event/suggest",
                   "/api/event/drafts", "/api/answers/drafts", "/api/judgments/drafts", "/api/overturns/drafts", "/api/asks/drafts", "/api/rights/drafts", "/api/research/crew", "/api/research/crew/stop", "/api/research/share", "/api/research/reading", "/api/queue/seen", "/api/notes/seen", "/api/talk", "/api/talk/<id>/handout", "/api/talk/<id>/message", "/api/talk/<id>/answer", "/api/talk/next/dismiss", "/api/talk/next/seen", "/api/talk/reply", "/api/talk/chat/read",
                   "/api/questions/drafts", "/api/questions/<id>/build", "/api/invite", "/api/judge/tour-seen",
                   "/api/agents/start", "/api/agents/overnight", "/api/agents/weekly", "/api/agents/<run>/<n>/merge"]
APP_DIR = Path(__file__).resolve().parent / "app"
SWITCHES_FILE = switch_file.FILE   # the one place a screen is switched on (docs/app-screens.md)
SWITCHES_ENV = switch_file.ENV          # comma-separated names switched on for this run, over the file
SCREENS = ("graph", "product", "change", "helpers", "new", "notes", "demo", "event", "agents", "review", "rights", "work", "research", "question", "video", "pins", "compare", "settings", "design")
FRAME_FILES = {"talk-record.js": "text/javascript", "talk-record.css": "text/css",
               "talk-chat.js": "text/javascript", "talk-chat.css": "text/css", "talk-dock.js": "text/javascript", "talk-dock.css": "text/css",
               "pin-layer.js": "text/javascript", "pin-layer.css": "text/css",
               "compare-view.js": "text/javascript", "compare-view.css": "text/css",
               "design-zoom.js": "text/javascript", "design-zoom.css": "text/css",
               "screen-product-drawn.js": "text/javascript", "screen-product-drawn.css": "text/css",
               "product-kit.js": "text/javascript", "product-kit.css": "text/css",
               "people.js": "text/javascript", "people.css": "text/css", "judge-cards.css": "text/css",   # the people's colours and the judgment cards' lines (docs/research-shelf.md)
               "product-live.js": "text/javascript", "product-live.css": "text/css",
               "vendor/xterm/xterm.js": "text/javascript", "vendor/xterm/xterm.css": "text/css",
               "vendor/xterm/LICENSE": "text/plain", "vendor/xterm/SOURCE.md": "text/plain"}   # the talk box (docs/app-screens.md)
CONNECTION_FILES = {"connection.js": "text/javascript", "connection.css": "text/css"}   # how the laptops are connected (docs/app-screens.md)
SKY_FILES = {"sky.js": "text/javascript", "sky.css": "text/css"}   # the night sky behind the app (docs/app-screens.md)
FONT_FILES = {   # the typefaces, each with its licence beside it (docs/app-screens.md, "The type")
    "fonts/atkinson-hyperlegible-next/AtkinsonHyperlegibleNext-var.woff2": "font/woff2",
    "fonts/atkinson-hyperlegible-next/AtkinsonHyperlegibleNext-Italic-var.woff2": "font/woff2",
    "fonts/atkinson-hyperlegible-next/OFL.txt": "text/plain",
    "fonts/pt-serif-caption/PTSerifCaption-Regular.woff2": "font/woff2",
    "fonts/pt-serif-caption/PTSerifCaption-Italic.woff2": "font/woff2", "fonts/pt-serif-caption/LICENSE.txt": "text/plain",
    "fonts/doto/Doto-var.woff2": "font/woff2", "fonts/doto/OFL.txt": "text/plain"}
BRAND_MARK = "brand/all-nighter-mark.svg"   # the real mark (the film's end card); a second copy for the desktop pages is desktop/pages/brand/
BRAND_MARK_KIND = "image/svg+xml"
APP_FILES = {"index.html": "text/html", "look.css": "text/css", "invite.js": "text/javascript", "invite.css": "text/css",
             "tour.js": "text/javascript",   # the judge's path: the example's mark and the tour (docs/judge-path.md)
             "screen-firstplan.js": "text/javascript", "screen-firstplan.css": "text/css",   # the first plan after setup (switch app_setup)
             "app.js": "text/javascript", "bloom.js": "text/javascript", **FRAME_FILES, **CONNECTION_FILES, **SKY_FILES, **FONT_FILES, BRAND_MARK: BRAND_MARK_KIND,
             **{f"screen-{n}.js": "text/javascript" for n in SCREENS},
             **{f"screen-{n}.css": "text/css" for n in SCREENS if n != "graph"}}  # the only names under /app/
PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
               "font-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self'; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def page_policy(port: int, live: bool = False) -> str:
    """The page's Content-Security-Policy. With the live frame on it also lets the page frame the team's product on 127.0.0.1
    (any port) and open the terminal's WebSocket back to its own address (`ws://localhost:<port>`); nothing else is loosened."""
    if not live:
        return PAGE_POLICY
    return (PAGE_POLICY.replace("connect-src 'self';", f"connect-src 'self' ws://localhost:{port};")
            + "; frame-src http://127.0.0.1:*")


def switches(copy_dir=None) -> dict:
    """`GET /api/switches`: each screen's switch, as `switches.all_on` reads them (the file, with the names in
    `RELATE_SWITCHES_ON` and in the copy folder's run file turned on)."""
    return switch_file.all_on(copy_dir)


def talk_on(copy_dir=None) -> bool:
    """Whether the talk box is switched on, read at each request through the one reader of the switches with
    this page server's copy folder: while it is off every `/api/talk` address answers exactly as an address
    the server does not know."""
    return switches(copy_dir).get("talk") is True


def answers_on(copy_dir=None) -> bool:
    """Whether the talk box answers a helper's question from the plan: `talk` and `talk_answers` both on, read as
    `talk_on` reads its switch."""
    on = switches(copy_dir)
    return on.get("talk") is True and on.get("talk_answers") is True


def agents_on(copy_dir=None) -> bool:
    """Whether the All-Nighter (the Agents screen's routes) is switched on, read at each request as `talk_on` is: while
    it is off every `/api/agents` address answers exactly as an address the server does not know."""
    return switches(copy_dir).get("overnight") is True


def invite_on(copy_dir=None) -> bool:
    """Whether "Invite a teammate" is switched on, read at each request as `talk_on` reads its switch: while it is
    off `/api/invite` answers exactly as an address the server does not know."""
    return switches(copy_dir).get("invite") is True


def judge_on(copy_dir=None) -> bool:
    """Whether the judge's path is switched on (`judge_path`), read at each request as `talk_on` reads its switch: while
    it is off `/api/judge` and `/api/judge/tour-seen` answer exactly as addresses the server does not know."""
    return switches(copy_dir).get("judge_path") is True


def carry_on(copy_dir=None) -> bool:
    """Whether a team's answer to an ask is switched on (`carry_over`), read at each request as `talk_on` reads its
    switch: while it is off `/api/asks/drafts` answers exactly as an address the server does not know."""
    return switches(copy_dir).get("carry_over") is True


def rights_on(copy_dir=None) -> bool:
    """Whether the Rights screen is switched on (`team_calls`), read at each request as `talk_on` reads its switch: while it
    is off `/api/rights` and `/api/rights/drafts` answer exactly as an address the server does not know."""
    return switches(copy_dir).get("team_calls") is True


def setup_on(copy_dir=None) -> bool:
    """Whether setup in the app is switched on (`app_setup`), read at each request as `talk_on` reads its switch: while it is
    off `/api/first-plan` answers exactly as an address the server does not know."""
    return switches(copy_dir).get("app_setup") is True


def room_on(copy_dir=None) -> bool:
    """Whether room readings are switched on (`room`), read at each request as `talk_on` reads its switch: while it is
    off `/api/room` answers exactly as an address the server does not know."""
    return switches(copy_dir).get("room") is True


def work_on(copy_dir=None) -> bool:
    """Whether the work list is switched on (`work_list`), read at each request as `talk_on` reads its switch: while it is
    off `/api/work` answers exactly as an address the server does not know."""
    return switches(copy_dir).get("work_list") is True


def video_on(copy_dir=None) -> bool:
    """Whether the demo video is switched on (`video`), read at each request as `talk_on` reads its switch: while it is
    off every `/api/video` address answers exactly as an address the server does not know."""
    return switches(copy_dir).get("video") is True


def pins_on(copy_dir=None) -> bool:
    """Whether pins are switched on (`pins`), read at each request as `video_on` reads its switch: while it is off every
    pins address answers exactly as an address the server does not know."""
    return switches(copy_dir).get("pins") is True


def product_drawn_on(copy_dir=None) -> bool:
    """Whether the product drawn is switched on (`product_drawn`), read at each request as `pins_on` reads its switch: while it
    is off every product drawing address answers exactly as an address the server does not know."""
    return switches(copy_dir).get("product_drawn") is True


def product_live_on(copy_dir=None) -> bool:
    """Whether the live frame is switched on: `product_live` and the `product_drawn` it needs. While either is off every live
    address answers exactly as an address the server does not know."""
    on = switches(copy_dir)
    return on.get("product_live") is True and on.get("product_drawn") is True


def log(text: str) -> None:
    print(text, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "page-data"

    def log_message(self, format, *args):  # one line per request is printed by _send
        pass

    def _allowed(self) -> bool:
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin == f"http://localhost:{port}"

    def _send(self, code: int, body: bytes, kind: str = "application/json", extra: dict | None = None) -> None:
        log(f"{self.command} {self.path} -> {code}")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _static(self, name: str | None) -> None:
        """One of the app's own files, by its name in APP_FILES; never a path built from the request."""
        kind = APP_FILES.get(name)
        try:
            body = (APP_DIR / name).read_bytes() if kind else None
        except OSError:
            body = None
        if body is None:
            self._json(404, {"ok": False, "reason": "not found"})
            return
        if name == "index.html":   # the display name comes from name.py, the one place it lives
            body = body.replace(b"{{DISPLAY_NAME}}", html.escape(DISPLAY_NAME).encode("utf-8"))
        self._send(200, body, kind, extra={"Content-Security-Policy": page_policy(
            self.server.server_address[1], product_live_on(self.server.data.root))})

    def _json(self, code: int, obj, extra: dict | None = None) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra=extra)

    def _drain(self) -> None:
        """Read the request's body (up to MAX_BODY) before anything is answered: Linux resets a
        connection that is closed with unread data, and the refusal would never arrive. A body
        over the limit is not read; it is answered and the connection closed."""
        self._raw = b""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return
        limit = pins.MAX_PICTURE_BYTES if self._is_upload() else MAX_BODY   # the one raw body a picture's file may be
        if length > limit:
            self.close_connection = True
        elif length > 0:
            self._raw = self.rfile.read(length)

    def _is_upload(self) -> bool:
        """Whether this is the raw picture upload (a POST to `/api/pictures`, with the pins switch on)."""
        return (self.command == "POST" and urlsplit(self.path).path.rstrip("/") == "/api/pictures"
                and pins_on(self.server.data.root))

    def _gate(self) -> bool:
        """True when the request may go on; otherwise the refusal has been sent."""
        self._drain()
        if not self._allowed():
            self._json(403, {"ok": False, "reason": "the request's Host or Origin is not this server's own address"})
            return False
        if self.command == "POST" and self._write_route() is not None:
            return True
        if self.command != "GET":
            self._json(405, {"ok": False, "reason": "this address answers only GET"}, extra={"Allow": "GET"})
            return False
        return True

    def _write_route(self):
        """(name, draft id) of a POST address, or None for an address that takes no POST."""
        path = urlsplit(self.path).path.rstrip("/")
        if path == "/api/drafts":
            return ("make", None)
        if path == "/api/admission":
            return ("admission", None)
        if path == "/api/suggestions":
            return ("suggest", None)
        if path == "/api/demo/drafts":
            return ("demo_draft", None)
        if path == "/api/demo/runs":
            return ("demo_run", None)
        if path == "/api/event/suggest":
            return ("event_suggest", None)
        if path == "/api/event/drafts":
            return ("event_draft", None)
        if path == "/api/answers/drafts":
            return ("answers_draft", None)
        if agentroutes.is_write(path) and agents_on(self.server.data.root):
            return ("agents", path)
        if path == "/api/judgments/drafts":
            return ("judgment_draft", None)
        if path == "/api/overturns/drafts":
            return ("overturn_draft", None)
        if path == "/api/asks/drafts" and carry_on(self.server.data.root):
            return ("ask_draft", None)
        if path == "/api/rights/drafts" and rights_on(self.server.data.root):
            return ("rights_draft", None)
        if path == "/api/research/crew":
            return ("crew_start", None)
        if path == "/api/research/crew/stop":
            return ("crew_stop", None)
        if path == "/api/research/share":
            return ("research_share", None)
        if path == "/api/research/reading":
            return ("research_reading", None)
        if path == "/api/queue/seen":
            return ("queue_seen", None)
        if path == "/api/notes/seen":
            return ("notes_seen", None)
        if path == "/api/talk" and talk_on(self.server.data.root):
            return ("talk_ask", None)
        if (path == "/api/video" or path.startswith("/api/video/")) and video_on(self.server.data.root):
            return ("video", path)
        if pins_on(self.server.data.root) and pinroutes.match_post(path):
            return ("pins", path)
        if design.switched_on(self.server.data.root) and designroutes.match_post(path):
            return ("design", path)
        if product_drawn_on(self.server.data.root) and drawingroutes.match_post(path):
            return ("drawing", path)
        if product_live_on(self.server.data.root) and liveroutes.match_post(path):
            return ("live", path)
        parts = path.split("/")
        if len(parts) == 5 and parts[:3] == ["", "api", "talk"] and parts[4] == "handout" and talk_on(self.server.data.root):
            return ("talk_handout", parts[3])
        if len(parts) == 5 and parts[:3] == ["", "api", "talk"] and parts[4] == "message" and talk_on(self.server.data.root):
            return ("talk_message", parts[3])
        if len(parts) == 5 and parts[:3] == ["", "api", "talk"] and parts[4] == "answer" and talk_on(self.server.data.root):
            return ("talk_answer", parts[3])
        if path == "/api/talk/next/dismiss" and talk_on(self.server.data.root):
            return ("talk_next_dismiss", None)
        if path == "/api/talk/next/seen" and talk_on(self.server.data.root):
            return ("talk_next_seen", None)
        if path == "/api/talk/reply" and talk_on(self.server.data.root):
            return ("talk_reply", None)
        if path == "/api/talk/chat/read" and talk_on(self.server.data.root):
            return ("talk_chat_read", None)
        if path == "/api/invite" and invite_on(self.server.data.root):
            return ("invite_make", None)
        if path == "/api/judge/tour-seen" and judge_on(self.server.data.root):
            return ("judge_tour_seen", None)
        if path == "/api/questions/drafts":
            return ("question_draft", None)
        if len(parts) == 5 and parts[:3] == ["", "api", "questions"] and parts[4] == "build":
            return ("question_build", parts[3])
        if len(parts) == 5 and parts[:3] == ["", "api", "listings"] and parts[4] == "end":
            return ("end_listing", parts[3])
        if len(parts) == 5 and parts[:3] == ["", "api", "drafts"] and parts[4] in ("preview", "challenge", "sign", "drop"):
            return (parts[4], parts[3])
        return None

    def _body(self):
        """The JSON object a write request carries, or None after the refusal has been sent.
        A write needs the page's own Origin, a JSON content type and a body under the limit."""
        port = self.server.server_address[1]
        if self.headers.get("Origin") != f"http://localhost:{port}":
            self._json(403, {"ok": False, "reason": "a write needs the page's own Origin"})
            return None
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind != "application/json":
            self._json(415, {"ok": False, "reason": "the body must be JSON (Content-Type: application/json)"})
            return None
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._json(411, {"ok": False, "reason": "a write needs a Content-Length"})
            return None
        if length < 0:
            self._json(400, {"ok": False, "reason": "the body length is not valid"})
            return None
        if length > MAX_BODY:
            self._json(413, {"ok": False, "reason": f"the body is over the {MAX_BODY} byte limit"}, extra={"Connection": "close"})
            return None
        raw = self._raw
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            self._json(400, {"ok": False, "reason": "the body must be one JSON object"})
            return None
        return body

    def _picture_body(self):
        """`(bytes, content type)` of the raw picture a pins upload carries, or None after the refusal has been sent. It needs
        the page's own Origin, a PNG or JPEG content type and a Content-Length of at most `pins.MAX_PICTURE_BYTES`."""
        port = self.server.server_address[1]
        if self.headers.get("Origin") != f"http://localhost:{port}":
            self._json(403, {"ok": False, "reason": "a write needs the page's own Origin"})
            return None
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind not in pins.PICTURE_EXTS.values():
            self._json(415, {"ok": False, "reason": "the body must be a PNG or a JPEG picture (Content-Type: image/png or image/jpeg)"})  # stand-in words (picks page)
            return None
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._json(411, {"ok": False, "reason": "a write needs a Content-Length"})
            return None
        if length <= 0:
            self._json(400, {"ok": False, "reason": "the picture is empty"})  # stand-in words (picks page)
            return None
        if length > pins.MAX_PICTURE_BYTES:
            self._json(413, {"ok": False, "reason": f"the picture is over the {pins.MAX_PICTURE_BYTES} byte limit"}, extra={"Connection": "close"})  # stand-in words (picks page)
            return None
        return self._raw, kind

    def _not_built(self) -> None:
        log(f"{self.command} {self.path} -> not built yet")
        self._json(501, {"error": "not built yet"})

    def _answer(self, ask) -> None:
        """Run a write or draft read and send its answer; plain errors only, never a trace."""
        try:
            code, answer = ask()
            self._json(code, answer)
        except WriteError as e:
            self._json(e.status, {"ok": False, "reason": e.reason})
        except NotImplementedError:   # a piece of pins or the product drawn not built yet
            self._not_built()
        except Exception as e:  # never leave a request without an answer
            log(f"{self.command} {self.path} failed: {type(e).__name__}: {e}")
            self._json(500, {"ok": False, "reason": "the server hit an unexpected error; see its output"})

    @staticmethod
    def _question_draft(w, body):
        from . import questiondraft
        return questiondraft.page_draft(w, body)

    @staticmethod
    def _question_build(w, question_id, body):
        from . import questionbranches
        if not isinstance(question_id, str) or not ITEM_ID.fullmatch(question_id):
            raise WriteError(404, "there is no such question")
        return questionbranches.page_build(w, question_id, body)

    def do_POST(self):
        if not self._gate():
            return
        name, draft_id = self._write_route()
        if name == "pins":
            self._pins_post(draft_id)
            return
        if name == "design":
            self._design_post(draft_id)
            return
        if name == "drawing":
            self._drawing_post(draft_id)
            return
        if name == "live":
            self._live_post(draft_id)
            return
        body = self._body()
        if body is None:
            return
        w: AppWrites = self.server.writes
        turn = self._talk_turn(self.server.data.root, name, body)   # the talk turn a change or question was drafted from, when it says so
        calls = {"make": lambda: w.make_draft(body), "admission": lambda: w.admission(body),
                 "suggest": lambda: w.make_suggestion(body),
                 "demo_draft": lambda: w.make_demo_draft(body), "demo_run": lambda: w.make_demo_run(body),
                 "event_suggest": lambda: w.make_event_suggestion(body),
                 "event_draft": lambda: w.make_event_draft(body), "answers_draft": lambda: w.make_answers_draft(body),
                 "judgment_draft": lambda: w.make_judgment_draft(body),
                 "overturn_draft": lambda: w.make_overturn_draft(body),
                 "ask_draft": lambda: w.make_ask_draft(body),
                 "rights_draft": lambda: w.make_rights_draft(body),
                 "crew_start": lambda: self.server.crew.start(body), "crew_stop": lambda: self.server.crew.stop(body),
                 "research_share": lambda: self.server.crew.share(body),
                 "research_reading": lambda: self.server.crew.reading(body),
                 "queue_seen": lambda: self.server.queue.seen(body),
                 "notes_seen": lambda: self.server.notes.seen(body),
                 "talk_ask": lambda: self.server.talk.ask(body),
                 "talk_handout": lambda: self.server.talk.hand_over(draft_id, body),
                 "talk_message": lambda: self.server.talk.send_message(draft_id, body),
                 "talk_answer": lambda: self.server.talk.answer_helper(draft_id, body),
                 "talk_next_dismiss": lambda: self.server.talk_next.dismiss(body),
                 "talk_next_seen": lambda: self.server.talk_next.seen(body),
                 "talk_reply": lambda: self.server.talk_chat.reply(body),
                 "talk_chat_read": lambda: self.server.talk_chat.read(body),
                 "judge_tour_seen": lambda: (lambda r: (200 if r["ok"] else 404, r))(judgepath.tour_seen(self.server.data.root)),
                 "invite_make": lambda: self.server.invite.make(body),
                 "video": lambda: self.server.video.post(draft_id, body),
                 "question_draft": lambda: self._question_draft(w, body),
                 "question_build": lambda: self._question_build(w, draft_id, body),
                 "preview": lambda: w.preview(draft_id), "challenge": lambda: w.challenge(draft_id),
                 "sign": lambda: w.sign(draft_id, body), "drop": lambda: w.drop_listing(draft_id),
                 "end_listing": lambda: w.end_listing(draft_id),
                 "agents": lambda: agentroutes.post(self.server, draft_id, body)}
        if draft_id and draft_id.startswith("rights-") and name in ("preview", "challenge", "sign", "drop") \
                and not rights_on(self.server.data.root):   # a rights draft is not there while the switch is off
            def ask():
                raise WriteError(404, "there is no such draft")
        else:
            ask = calls[name]
        if turn:
            ask = lambda ask=ask: self._noting(turn, ask())
        self._answer(ask)

    def _pins_post(self, path: str) -> None:
        """A pins POST: the raw picture upload, or one of the JSON writes."""
        route, argument = pinroutes.match_post(path)
        routes: pinroutes.PinRoutes = self.server.pins
        if route == "upload":
            picture = self._picture_body()
            if picture is not None:
                self._answer(lambda: routes.upload(*picture))
            return
        body = self._body()
        if body is not None:
            self._answer(lambda: routes.post(route, argument, body, self.server.data))

    def _design_post(self, path: str) -> None:
        """A design POST (a person's pick in a design round)."""
        route, argument = designroutes.match_post(path)
        routes: designroutes.DesignRoutes = self.server.design
        body = self._body()
        if body is not None:
            self._answer(lambda: routes.post(route, argument, body, self.server.data))

    def _design_get(self, path: str) -> bool:
        """Answer a design GET address; False when it is not one."""
        found = designroutes.match_get(path)
        if found is None:
            return False
        name, argument = found
        routes: designroutes.DesignRoutes = self.server.design
        self._answer(lambda: routes.get(name, argument, self.server.data))
        return True

    def _drawing_post(self, path: str) -> None:
        """A product drawing POST (the person's picture with each part boxed)."""
        route, argument = drawingroutes.match_post(path)
        routes: drawingroutes.DrawingRoutes = self.server.drawing
        body = self._body()
        if body is not None:
            self._answer(lambda: routes.post(route, argument, body, self.server.data))

    def _live_post(self, path: str) -> None:
        """A live frame POST (run, stop, touch, measure): the page's own Origin, a JSON body, and a page with a person."""
        route, argument = liveroutes.match_post(path)
        routes: liveroutes.LiveRoutes = self.server.live
        body = self._body()
        if body is None:
            return
        if not self.server.person:
            self._json(503, {"ok": False, "reason": drawingroutes.NO_PERSON})
            return
        self._answer(lambda: routes.post(route, argument, body))

    def _live_get(self, url) -> bool:
        """Answer a live frame GET address; False when it is not one. A dict or list answer is JSON; bytes go out with their
        content type and the headers a picture needs."""
        found = liveroutes.match_get(url.path.rstrip("/"))
        if found is None:
            return False
        name, argument = found
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            status, body, kind = self.server.live.get(name, argument, query)
        except WriteError as e:
            self._json(e.status, {"ok": False, "reason": e.reason})
            return True
        except Exception as e:  # never leave a request without an answer
            log(f"{self.command} {url.path} failed: {type(e).__name__}")
            self._json(500, {"ok": False, "reason": "the server hit an unexpected error; see its output"})
            return True
        if isinstance(body, (bytes, bytearray)):
            log(f"{self.command} {url.path} -> {status}")
            self.send_response(status)
            for k, v in (("Content-Type", kind or "application/octet-stream"), ("Content-Length", str(len(body))),
                         *liveroutes.PICTURE_HEADERS):
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(bytes(body))
        else:
            self._json(status, body)
        return True

    def _live_term(self, url) -> None:
        """`GET /api/product/live/term`: with `Upgrade: websocket` the terminal takes the connection over (the token travels
        in the Sec-WebSocket-Protocol header, never the address, and the log line shows only the path); else 404."""
        if (self.headers.get("Upgrade") or "").lower() != "websocket":
            self._json(404, {"ok": False, "reason": "not found"})
            return
        log(f"{self.command} {url.path} -> websocket")
        try:
            liveterm.handle(self, self.server.live.runner, self.server.live_token)   # returns at once; the session has its own thread
        finally:
            self.close_connection = True

    def _drawing_get(self, url) -> bool:
        """Answer a product drawing GET address; False when it is not one."""
        found = drawingroutes.match_get(url.path.rstrip("/"))
        if found is None:
            return False
        name, argument = found
        routes: drawingroutes.DrawingRoutes = self.server.drawing
        if name == "read":
            version = parse_qs(url.query).get("version")
            self._answer(lambda: routes.get(name, version[0] if version else None, self.server.data))
            return True
        try:
            drawing = routes.file(argument)
        except NotImplementedError:
            self._not_built()
            return True
        if drawing is None:
            self._json(404, {"ok": False, "reason": "there is no such drawing"})  # stand-in words (picks page)
            return True
        body = drawing[0]
        log(f"{self.command} {self.path} -> 200")
        self.send_response(200)
        for k, v in (("Content-Length", str(len(body))), *drawingroutes.FILE_HEADERS):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        return True

    def _pins_get(self, path: str) -> bool:
        """Answer a pins GET address; False when it is not one."""
        found = pinroutes.match_get(path)
        if found is None:
            return False
        name, argument = found
        routes: pinroutes.PinRoutes = self.server.pins
        if name != "file":
            self._answer(lambda: routes.get(name, argument, self.server.data))
            return True
        try:
            picture = routes.file(argument)
        except NotImplementedError:
            self._not_built()
            return True
        if picture is None:
            self._json(404, {"ok": False, "reason": "there is no such picture"})  # stand-in words (picks page)
            return True
        body, kind = picture
        log(f"{self.command} {self.path} -> 200")
        self.send_response(200)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff")):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        return True

    @staticmethod
    def _talk_turn(copy_dir, name, body) -> str:
        """The optional `talk_turn` field of a change draft or a question draft, taken out of `body` (the draft
        routes refuse unknown fields) and kept only if it is a turn id; with the talk switch off nothing is taken out."""
        if not talk_on(copy_dir) or name not in ("make", "question_draft") or not isinstance(body, dict) \
                or "talk_turn" not in body:   # with the switch off the body goes on untouched, so the draft routes refuse it
            return ""
        turn = body.pop("talk_turn")
        return turn if isinstance(turn, str) else ""

    def _noting(self, turn: str, answer):
        code, out = answer
        if code == 201 and isinstance(out, dict) and isinstance(out.get("id"), str):
            self.server.talk.note_version(turn, out["id"])
        return code, out

    def _first_plan(self, data) -> None:
        """`GET /api/first-plan` (the switch `app_setup`): the empty-project walk's `setup.json`, the event's lines and
        whether an assistant is connected (`firstplan.page_state`); 404 as an unknown address when the home holds no
        `setup.json`."""
        try:
            event = data.event(None, self.server.person, self.server.writes.project)
        except (EventStateError, PageDataError):   # no event, or several ideas: the plan is drafted without its lines
            event = None
        answer = firstplan.page_state(data.root.parent, event, assistant.connected())
        if answer is None:
            self._json(404, {"ok": False, "reason": "not found"})
        else:
            self._json(200, answer)

    def do_GET(self):
        if not self._gate():
            return
        url = urlsplit(self.path)
        path = url.path.rstrip("/") or "/"
        data: PageData = self.server.data
        try:
            if path == "/":
                self._static("index.html")
            elif path.startswith("/app/"):
                self._static(path[len("/app/"):])
            elif path == "/api/copies":
                own = ({"laptop": judgepath.COPY_NAME if judgepath.is_owned_copy(data.root) else judgepath.PERSON,   # the judge's own laptop (an owned copy's real laptop copy), not the played copy's name
                        **({"owned": True} if judgepath.is_owned_copy(data.root) else {})}   # the page tells a judge's own copy with no person how to confirm
                       if judgepath.is_judge_copy(data.root) else {})
                self._json(200, {**data.copies(), "person": self.server.person, **own})
            elif path == "/api/changes":
                self._json(200, data.changes())
            elif path.startswith("/api/changes/"):
                self._json(200, data.change(path[len("/api/changes/"):]))
            elif path == "/api/helpers":
                self._json(200, data.helpers())
            elif path == "/api/drafts":
                self._answer(self.server.writes.list_drafts)
            elif path == "/api/listings":
                self._answer(self.server.writes.listings)
            elif path.startswith("/api/drafts/rights-") and not rights_on(data.root):
                self._json(404, {"ok": False, "reason": "there is no such draft"})
            elif path.startswith("/api/drafts/"):
                self._answer(lambda: self.server.writes.get_draft(path[len("/api/drafts/"):]))
            elif path == "/api/demo":
                ideas = parse_qs(url.query).get("idea")
                self._answer(lambda: self.server.writes.demo(ideas[0] if ideas else None))
            elif path == "/api/event":
                ideas = parse_qs(url.query).get("idea")
                self._json(200, data.event(ideas[0] if ideas else None, self.server.person,
                                           self.server.writes.project))
            elif path == "/api/research":
                self._json(200, data.research(self.server.person))
            elif path == "/api/queue":
                self._json(200, data.queue(self.server.person))
            elif path == "/api/decided":
                since = parse_qs(url.query).get("since")
                self._json(200, data.decided(since[0] if since else None))
            elif path == "/api/switches":
                self._json(200, switches(data.root))
            elif path == "/api/notes":
                self._answer(self.server.notes.get)
            elif path == "/api/talk" and talk_on(self.server.data.root):
                self._answer(self.server.talk.list_turns)
            elif path == "/api/talk/chat" and talk_on(self.server.data.root):
                self._answer(self.server.talk_chat.get)
            elif path == "/api/talk/next" and talk_on(self.server.data.root):
                self._answer(self.server.talk_next.get)
            elif path.startswith("/api/reports/") and talk_on(self.server.data.root) and switches(self.server.data.root).get("part_reports") is True:
                self._answer(lambda: self.server.talk_next.report(path[len("/api/reports/"):]))
            elif path.startswith("/api/talk/") and talk_on(self.server.data.root):
                self._answer(lambda: self.server.talk.get_turn(path[len("/api/talk/"):]))
            elif path == "/api/invite" and invite_on(self.server.data.root):
                self._answer(self.server.invite.get)
            elif path == "/api/judge" and judge_on(self.server.data.root):
                self._json(200, judgepath.page_state(data.root))
            elif path == "/api/first-plan" and setup_on(data.root):
                self._first_plan(data)
            elif path == "/api/rights" and rights_on(self.server.data.root):
                self._answer(self.server.writes.get_rights)
            elif (path == "/api/video" or path.startswith("/api/video/")) and video_on(self.server.data.root):
                self.server.video.read(self, path)
            elif pins_on(data.root) and self._pins_get(path):
                pass
            elif design.switched_on(data.root) and self._design_get(path):
                pass
            elif product_drawn_on(data.root) and self._drawing_get(url):
                pass
            elif product_live_on(data.root) and path == "/api/product/live/term":
                self._live_term(url)
            elif product_live_on(data.root) and self._live_get(url):
                pass
            elif path == "/api/room" and room_on(self.server.data.root):
                self._json(200, {"rooms": data.rooms()})
            elif path == "/api/connection":
                from . import share   # how this copy's home shares its records (an address and names, no secrets)
                self._json(200, share.connection(data.root.parent))
            elif path == "/api/work" and work_on(data.root):
                from . import workstate
                self._json(200, workstate.work_list(data, data.root))
            elif path == "/api/questions":
                from . import questionstate
                ideas = parse_qs(url.query).get("idea")
                code, answer = questionstate.page_read(data, ideas[0] if ideas else None)
                self._json(code, answer)
            elif path.startswith("/api/event/suggest/"):
                self._answer(lambda: self.server.writes.get_event_suggestion(path[len("/api/event/suggest/"):]))
            elif path == "/api/passkey":
                self._answer(self.server.writes.passkey_state)
            elif path == "/api/assistant":
                self._answer(self.server.writes.assistant)
            elif path == "/api/suggestions":
                self._answer(self.server.writes.list_suggestions)
            elif path.startswith("/api/suggestions/"):
                self._answer(lambda: self.server.writes.get_suggestion(path[len("/api/suggestions/"):]))
            elif (path == "/api/agents" or path.startswith("/api/agents/")) and agents_on(data.root):
                self._answer(lambda: agentroutes.get(self.server, path))
            elif path == "/api/graph":
                versions = parse_qs(url.query).get("version")
                self._json(200, data.graph(versions[0] if versions else None))
            else:
                self._json(404, {"ok": False, "reason": "not found"})
        except NotFound as e:
            self._json(404, {"ok": False, "reason": str(e)})
        except EventStateError as e:
            self._json(e.status, {"ok": False, "reason": str(e)})
        except PageDataError as e:
            log(f"{self.command} {self.path} could not be answered: {e}")
            self._json(503, {"ok": False, "reason": f"the read-only server could not answer: {e}"})
        except Exception as e:  # never leave a request without an answer
            log(f"{self.command} {self.path} failed: {type(e).__name__}: {e}")
            self._json(500, {"ok": False, "reason": "the server hit an unexpected error; see its output"})

    def __getattr__(self, name):
        """Every method other than GET (HEAD, TRACE, CONNECT, made-up ones) gets the 405 after the Host check."""
        if name.startswith("do_"):
            return self.do_GET
        raise AttributeError(name)


class DrawingWatch:
    """While the product drawn switch is on and the page has a person, looks every `EVERY` seconds for a version that person
    signed and has no drawing, and asks `productsketch.maybe_start` to draw it. It reads through a `PageData` of its own, as the
    talk box's heads-up does; `stop` ends the thread and closes it."""

    EVERY = 20

    def __init__(self, copy_dir, person):
        self.copy = copy_dir
        self.person = person
        self._stop = threading.Event()
        self._data = None
        self._thread = threading.Thread(target=self._loop, daemon=True, name="product drawing watch")

    def start(self) -> None:
        if self.person is not None:
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=DRAWING_WATCH_STOP_SECONDS)
        if self._thread.is_alive():   # still drawing: its connection is not closed under it
            return
        data, self._data = self._data, None
        if data is not None:
            data.close()

    def _loop(self) -> None:
        while not self._stop.wait(self.EVERY):
            if not product_drawn_on(self.copy):
                continue
            try:
                if self._data is None:
                    self._data = PageData(self.copy)
                productsketch.maybe_start(self.copy, self._data, self.person, claudecode.enabled())
            except Exception as e:   # the next look tries again
                log(f"product drawing watch: {type(e).__name__}")


class PageServer(HTTPServer):
    """The page server, one request at a time (the live frame's terminal socket runs in a thread of its own); closing it also
    stops the talk box's background heads-up check, the Notes writer and what the live frame started."""

    def server_close(self):
        notes = getattr(self, "notes", None)
        if notes is not None:
            notes.stop()
        headsup = getattr(self, "headsup", None)
        if headsup is not None:
            headsup.stop()
        answers = getattr(self, "answers", None)
        if answers is not None:
            answers.stop()
        watch = getattr(self, "drawing_watch", None)
        if watch is not None:
            watch.stop()
        live = getattr(self, "live", None)
        if live is not None:
            liveterm.stop_all(live.runner)   # this server's open terminals end before the live frame's own stop
            live.close()
        super().server_close()


def make_server(copy_dir, port: int = DEFAULT_PORT, person: str | None = None,
                project: str | None = None) -> HTTPServer:
    assistant.hold_key()   # whoever makes a server, no child of it inherits the key (twice is harmless)
    if person is not None and not slips.HELPER_NAME.fullmatch(person):
        raise PageDataError(f"{person!r} is not a person's name (a lowercase name like \"jonathan\")")
    if project is not None and not Path(project).is_dir():
        raise PageDataError(f"the project folder {project} is not a folder")
    data = PageData(copy_dir)
    try:
        server = PageServer(("127.0.0.1", port), Handler)
        server.writes = AppWrites(copy_dir, person, data, f"http://localhost:{server.server_address[1]}", project)
    except BaseException:
        data.close()
        raise
    server.data = data
    server.crew = CrewWrites(copy_dir, person, project)
    server.queue = queuestate.QueueWrites(copy_dir, person, data.queue)
    server.talk = TalkWrites(copy_dir, person, data, server.writes, crew=server.crew)
    server.notes = NotesWrites(copy_dir, person, data, log)
    server.talk.notes = server.notes
    server.notes.start()   # the thread that writes Notes from the Team's turns (while the switch `notes_writer` is on)

    server.talk_next = TalkNextWrites(copy_dir, person, data, project)
    server.talk_chat = TalkChatWrites(copy_dir, person, data, server.talk, server.talk_next, server.writes, project)
    server.talk_chat.server = server   # the tap on "Pull an all-nighter" starts its run through this server and clears its cache
    server.invite = InviteWrites(copy_dir, person)
    server.video = VideoRoutes(copy_dir, person, project, server.writes, data)
    server.pins = pinroutes.PinRoutes(copy_dir, person, project)
    server.design = designroutes.DesignRoutes(copy_dir, person, project)
    server.drawing = drawingroutes.DrawingRoutes(copy_dir, person, project)
    server.live_token = secrets.token_urlsafe(32)   # for the terminal socket; never printed or logged
    server.live = liveroutes.LiveRoutes(copy_dir, person, project, data, server.live_token)
    server.person = person
    server.headsup = TalkHeadsUp(copy_dir, person, lambda: talk_on(copy_dir), log)   # checks every 30 seconds while the talk switch is on
    server.headsup.start()
    server.answers = TalkAnswers(copy_dir, person, lambda: answers_on(copy_dir), log)   # answers a helper's question from the plan, in a thread of its own
    server.answers.start()
    server.drawing_watch = DrawingWatch(copy_dir, person)   # draws each version this person signs, while the switch is on
    server.drawing_watch.start()
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The page's data as JSON (localhost only).")
    parser.add_argument("dir", help="the copy folder")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--person", metavar="NAME",
                        help="the one person who signs on this laptop; without it drafting and signing are refused")
    parser.add_argument("--project", metavar="FOLDER",
                        help="the project's main working folder; with it \"Can we demo right now?\" also "
                             "compares recorded files' modification times with the run times")
    parser.add_argument("--claude-code", action="store_true",
                        help="let Talk, the Notes assistant and the event suggestion use the Claude Code signed in on "
                             "this laptop (without it, only ANTHROPIC_API_KEY or the relay can answer)")
    args = parser.parse_args(argv)
    assistant.hold_key()   # no child of this server inherits the key
    if args.claude_code:
        claudecode.enable()
    try:
        server = make_server(args.dir, args.port, args.person, args.project)
    except (PageDataError, OSError) as e:
        print(f"cannot start: {e}", file=sys.stderr)
        return 1
    def on_term(*_):
        # no stop_all() here: a signal handler runs on the main thread, which may hold claudecode's lock (in `_refresh`), and
        # `stop_all` takes it, so it would wait on itself; the `finally` below calls it, outside any handler.
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, on_term)
    port = server.server_address[1]
    log(f"listening on http://localhost:{port}/ (press Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("stopped")
    finally:
        claudecode.stop_all()
        server.server_close()
        server.data.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
