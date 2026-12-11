"""Make the "Try it yourself" story, `web/sessions/try/story.json`, again (docs/web-page.md, "Try it yourself").

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/stories/make_try.py [--check]

The visitor plays the person on the saved example's store just before his version 2. This script builds that
store the way `demo/sessions/make_example.py` does (its own building blocks, imported), runs the real `up`
for each of the three laptops and the real page server for the person's inside this one process (threads, on
127.0.0.1), and plays three beats through the page server's own routes: he asks the shared agent the
decision (the stand-in for Anthropic, `tests/talk_standin.py`, answers: no model is called), he confirms the
drafted change with the example's software passkey, the helpers hear it, All-Nighter hands Keyboard row to a free
helper itself ("Handed Keyboard row to <helper>: ..."), and he overrules it in words ("give Keyboard row to <helper>").
Each helper that gets the part hears the hand-off through the real hooks. Every write the person's store
commits is recorded as the Cypher statements a browser runs (as `webreplay` does), and every answer the page
server gives is kept as it was given. The story is played once for each helper he can overrule it to; the beats up to the tap are
the same each time and are checked to be.

EVERYTHING SECRET HERE IS THE EXAMPLE'S. The keys are the example's fixed words and the person's passkey is a
software passkey (`make_example.ExamplePasskey`): they protect nothing. No private key is written to the
story. No real model call is made and nothing but 127.0.0.1 is called; the key the page server holds is a
made-up word. The clocks, the random ids and the order of everything are fixed, so two runs give the same
bytes; `--check` writes nothing and exits 0 when the committed file is what a fresh run makes, else 1.
"""

import argparse
import contextlib
import copy as copy_mod
import datetime as dt
import http.client
import importlib.util
import json
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO / "src", REPO / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
os.environ.setdefault("DO_NOT_TRACK", "1")

import relate  # noqa: E402

from gatekeeper import (always_on, gatekeeper as gk_module, handoutauto, hooks, pageserver, records, session,  # noqa: E402
                        switches, talkacts, talkchat, talkrun, webreplay)
from gatekeeper.gatekeeper import Gatekeeper  # noqa: E402
from gatekeeper.store import Store, same_snapshot  # noqa: E402

TARGET = REPO / "web" / "sessions" / "try" / "story.json"
REMAKE = "PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/stories/make_try.py"
FORMAT = 1
DECISION = "You paste earlier copies from the keyboard, not from an app."
FAKE_KEY = "sk-made-up-for-the-story-not-a-key"   # the page server needs one set; the stand-in ignores it
ORIGIN = "http://localhost:8765"   # the origin in the example's passkey slip: the page server is told to expect it
START_AT = "11:01:40"
HEAR_AT = "11:02:07"
LATE_AT = "11:08:00"
HANDOUT_AT = "11:08:30"
TAP_AT = "11:09:00"
HEARD_AFTER = 5   # seconds after the tap that the helper's next step comes
CAST = None   # the made-up team's names, read from the example script by `load_example`
NOTE = ("A recording made once in Python with the real gatekeeper, the real page server and a stand-in for the model "
        "(tests/talk_standin.py): no key and no model call. Every reply of the agent is scripted, and the page says "
        "so. Its keys are the example's fixed words and {display}'s passkey is a software key; they protect nothing, and "
        "no private key is saved here.")


class StoryError(Exception):
    """A refusal, in one plain line."""


def _say(text: str) -> str:
    return " ".join(str(text).split())


def load_example():
    spec = importlib.util.spec_from_file_location("make_example", REPO / "demo" / "sessions" / "make_example.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_example"] = module
    spec.loader.exec_module(module)
    set_cast(module)
    return module


def set_cast(me) -> None:
    """The names the story uses, all read from the example script: the person whose copy the visitor plays (the first
    copy), the copy of the helpers that say back, the copy of the Codex helpers (the first of them hears late), and the
    OpenCode helper, which cannot hear."""
    global CAST
    tools = {aid: tool for aid, _name, tool, _person in me.ex.AGENTS}
    names = {aid: name for aid, name, _tool, _person in me.ex.AGENTS}
    said, late = me.SAID_BACK[0][0], next(a for a, t in tools.items() if t == "codex")
    deaf = next(a for a, t in tools.items() if t == "opencode")
    owner = me.OWNER_OF_AGENT
    jonathan = me.COPIES[0]
    CAST = types.SimpleNamespace(
        jonathan=jonathan, display=jonathan.capitalize(), emma=owner[said], matthew=owner[late], said_aid=said, late_aid=late, deaf_aid=deaf,
        tools=tools, names=names, owner=owner, hears=sorted(n for a, n in names.items() if a != deaf), late_name=names[late],
        session_of={a: f"story-session-{owner[a]}-{a.split('-')[1]}" for a in (said, late)},
        v1=f"version-{jonathan}-1", idea=f"idea-{jonathan}-clipboardapp")


# ---- the fixed world: one clock, ids that count ------------------------------------------------------

class Clock:
    def __init__(self):
        self.iso = "2026-11-28T11:00:00Z"

    def at(self, hms: str) -> None:
        self.iso = f"{self.iso[:11]}{hms}Z"

    def plus(self, seconds: int) -> None:
        t = dt.datetime.strptime(self.iso, "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(seconds=seconds)
        self.iso = t.strftime("%Y-%m-%dT%H:%M:%SZ")


CLOCK = Clock()


class FixedDatetime(dt.datetime):
    """`datetime` as the program's modules use it, with `now` reading the story's clock."""

    @classmethod
    def now(cls, tz=None):
        t = dt.datetime.strptime(CLOCK.iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return cls.fromtimestamp(t.timestamp(), tz or dt.timezone.utc) if tz else t.replace(tzinfo=None)


class Counter:
    def __init__(self):
        self.n = 0
        self.lock = threading.Lock()

    def token_hex(self, nbytes=32):
        if sys._getframe(1).f_globals.get("__name__") == "gatekeeper.client":   # the short name of a socket in a long folder
            return REAL_TOKEN_HEX(nbytes)
        with self.lock:
            self.n += 1
            return format(self.n, f"0{2 * nbytes}x")[-2 * nbytes:]


COUNTER = Counter()


class StoryTime:
    """The `time` module as `talkrun` uses it (the time a command's turn is dated), with `time()` reading the story's clock."""

    def __getattr__(self, name):
        return getattr(time, name)

    @staticmethod
    def time() -> float:
        return dt.datetime.strptime(CLOCK.iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
REAL_TOKEN_HEX = secrets.token_hex


@contextlib.contextmanager
def fixed_world():
    """The clock and the random ids fixed for everything the program's modules do in this process."""
    import gatekeeper as pkg
    import pkgutil
    for info in pkgutil.iter_modules(pkg.__path__):
        if not info.name.startswith("_"):
            try:
                __import__(f"gatekeeper.{info.name}")
            except Exception:
                pass
    patches = [mock.patch.object(gk_module, "_now", lambda: CLOCK.iso), mock.patch.object(secrets, "token_hex", COUNTER.token_hex)]
    for name, module in list(sys.modules.items()):
        if name.startswith("gatekeeper.") and getattr(module, "datetime", None) is dt.datetime:
            patches.append(mock.patch.object(module, "datetime", FixedDatetime))
    patches.append(mock.patch.object(talkrun, "time", StoryTime()))
    from gatekeeper import demostate
    patches.append(mock.patch.object(demostate, "utcnow", lambda: FixedDatetime.now(dt.timezone.utc)))
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        yield


# ---- recording the committed writes of Jonathan's copy ----------------------------------------------------

class Recorder:
    """What `webreplay.record_session` does for a replayed copy, for a copy that is written to as it runs: every
    statement the person's store commits is kept (`webreplay._Recorder`), and every log entry he gets (his own, or
    another copy's that he receives) becomes one step with the statements committed since the last."""

    def __init__(self):
        self.root = None
        self.graph = None
        self.committed = []
        self.steps = []
        self.offset = 0
        self.kinds = None
        self.lock = threading.RLock()

    def watch(self, root: Path, offset: int = 0) -> None:
        self.root, self.graph, self.offset = Path(root), (Path(root) / "graph").resolve(), offset
        self.committed.clear()

    def step_zero(self) -> None:
        self.kinds = webreplay._kinds_in_force(self.root)
        self.steps.append({"n": 0, "at": None, "origin": None, "what": "the copy is made", "outcome": "made",
                           "statements": self.drain(), "entry": None, "_kinds": self.kinds})

    def drain(self) -> list:
        out = list(self.committed)
        self.committed.clear()
        return out

    def after(self, outcome: str | None = None) -> None:
        """Turn what the last call wrote into steps."""
        lines, self.offset = webreplay._log_lines(self.root / "changes.jsonl", self.offset)
        entries = [records.parse_entry(line) for line in lines]
        for i, e in enumerate(entries):
            rec = e["record"]
            kind = "accepted" if e["kind"] in ("own", "received") else e["kind"]
            if isinstance(rec.get("at"), str):
                e["at"] = rec["at"]   # the time the record was made, as a replay shows it, not the time it arrived
            step = {"n": len(self.steps), "at": e.get("at") or rec.get("at"), "origin": rec.get("copy"),
                    "what": session.describe(rec), "outcome": outcome or kind, "statements": [], "entry": e}
            now = webreplay._kinds_in_force(self.root)
            if now != self.kinds:
                step["kinds"], self.kinds = now, now
            self.steps.append(step)
        rest = self.drain()
        if rest:
            if not self.steps:
                raise StoryError("a write was committed before any step")
            self.steps[-1]["statements"] += rest

    def is_mine(self, gk) -> bool:
        return self.root is not None and Path(gk.copy.root).resolve() == self.root.resolve()


REC = Recorder()


@contextlib.contextmanager
def recording():
    """`relate.connect`, `Gatekeeper.open`, `submit` and `receive` wrapped so the person's copy is recorded."""
    real_connect, real_open = relate.connect, Gatekeeper.open.__func__
    real_submit, real_receive = Gatekeeper.submit, Gatekeeper.receive

    def connect(database=":memory:", *a, **k):
        conn = real_connect(database, *a, **k)
        if database != ":memory:" and REC.graph is not None and not k.get("read_only") and Path(database).resolve() == REC.graph:
            return webreplay._Recorder(conn, REC.committed)
        return conn

    def opened(cls, path, *a, **k):
        with REC.lock:
            if REC.root is not None and Path(path).resolve() == REC.root.resolve():
                gk = real_open(cls, path, *a, **k)
                if not REC.steps:
                    REC.step_zero()
                else:
                    REC.committed.clear()   # the store is opened again on the same log: nothing new for the page
                return gk
        return real_open(cls, path, *a, **k)

    def submit(self, helper, request):
        with REC.lock:
            out = real_submit(self, helper, request)
            if REC.is_mine(self):
                REC.after()
            return out

    def receive(self, obj):
        with REC.lock:
            res = real_receive(self, obj)
            if REC.is_mine(self) and res.outcome != "waiting":
                REC.after(session._verdict(res.outcome))
            return res

    def project(self, views):
        """The permission layer is remade from the slips each time they are read again (every `sync` call of the
        example's script reads them, and so does every start of the store). Relate counts those MERGE and SET
        statements as writes although the layer ends as it was, so the recording keeps a remake only when the
        store after it differs from the store before it (`webreplay` never records a remake: its play does not
        read the slips again)."""
        sink = getattr(self._conn, "_sink", None)
        if sink is None or sink is not REC.committed:
            return real_project(self, views)
        # no `REC.lock` here: this runs on the gatekeeper's own thread while `submit` holds that lock and waits for it
        before, kept = self.snapshot(), len(REC.committed)
        real_project(self, views)
        if same_snapshot(before, self.snapshot()):
            del REC.committed[kept:]

    real_project = Store.project_permissions
    relate.connect, Gatekeeper.open = connect, classmethod(opened)
    Gatekeeper.submit, Gatekeeper.receive = submit, receive
    Store.project_permissions = project
    try:
        yield
    finally:
        relate.connect, Gatekeeper.open = real_connect, classmethod(real_open)
        Gatekeeper.submit, Gatekeeper.receive = real_submit, real_receive
        Store.project_permissions = real_project


# ---- the start state: the example, just before Jonathan's version 2 ---------------------------------------

class _Stop(Exception):
    """Raised by the example's own script where it would sign version 2."""


def agent_ids(me) -> dict:
    """agent key -> the Agent item's id in the start state: the example's own ids, except that the two free helpers
    the story offers the part to are Agents the hooks know (`agent-<copy>-<16 hex>` from a fixed session id), so
    the hand-off can reach them through the real hooks."""
    out = {}
    for aid, name, tool, person in me.ex.AGENTS:
        copy = me.OWNER_OF_AGENT[aid]
        out[aid] = (hooks.agent_item_id(copy, CAST.session_of[aid]) if aid in CAST.session_of
                    else f"agent-{copy}-{aid.split('-', 1)[1].replace('-', '')}")
    return out


def build_start(me, base: Path) -> None:
    """Play the example's own script, with every helper allowed what the hooks need, until it is about to sign
    version 2; the person's copy is recorded from its first write. The three copies stay in `base`, closed."""
    ids = agent_ids(me)
    signs = []
    held = {}
    real_init, real_do, real_sign = me.Script.__init__, me.Script.do, me.Script.sign

    def init(self, work):
        held["script"] = self
        real_init(self, work)

    def do(self, copy, action):
        if action.get("action") == "add_item" and action.get("kind") == "Agent":
            for aid, item in ids.items():
                if action["item_id"] == f"agent-{copy}-{aid.split('-', 1)[1].replace('-', '')}" and aid in CAST.session_of:
                    action = {**action, "item_id": item}
        return real_do(self, copy, action)

    def sign(self, statement):
        signs.append(statement)
        if len(signs) == 2:
            raise _Stop()
        return real_sign(self, statement)

    shelf = set(me.research.SHELF_SLIP_LINES)   # the story ends before the first report, so its slip leaves the shelf's lines out (it keeps the file small)
    allow = [l for l in me.HELPER_ALLOW if l not in shelf] + [l for l in hooks.SLIP_LINES if l not in me.HELPER_ALLOW and l not in shelf]
    REC.watch(base / CAST.jonathan)
    with mock.patch.object(me, "HELPER_ALLOW", allow), mock.patch.object(me.Script, "__init__", init), \
            mock.patch.object(me.Script, "do", do), mock.patch.object(me.Script, "sign", sign), \
            mock.patch.object(me.Script, "close", lambda self: None):
        try:
            me.build(base, base / "saved")
        except _Stop:
            pass
        else:
            raise StoryError("the example's script never reached version 2")
    s = held["script"]
    REC.clock = s.clock
    for gk in s.gk.values():
        gk.close()


# ---- the laptops, the page server and the stand-in: all of them real, in this process ---------------------

def free_port(start: int = 9200) -> int:
    for port in range(start, start + 400):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise StoryError("no free port from 9200 up")


class World:
    """The three laptops' `up` (the real always-on gatekeeper, its socket and its requests; the sync timer is left
    to the story, which swaps records when the story says so), the person's page server with `--person <his name>`, and the
    stand-in for Anthropic. `close` stops every one of them."""

    def __init__(self, me, root: Path, reply):
        from talk_standin import StandIn
        self.me, self.root = me, root
        self.shared = root / "shared"
        self.gks, self.ups = {}, {}
        self.standin = StandIn()
        self.standin.reply = reply
        self.env = {"RELATE_SWITCHES_ON": "talk", "ANTHROPIC_API_KEY": FAKE_KEY, "RELATE_ANTHROPIC_URL": self.standin.url,
                    "RELATE_NO_BROWSER": "1",
                    "RELATE_HOLDERS_EVERY": str(10 ** 9)}   # the "let go" holders timer (60 s, started by the first sync round) is the story's to run, never a timer's
        self._old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self._every = handoutauto.EVERY_SECONDS
        handoutauto.EVERY_SECONDS = 10 ** 9   # `up`'s 30-second hand-out timer is the story's to run (`hand_out`), never a timer's: it would tick between the story's own rounds
        self._watch_every = pageserver.DrawingWatch.EVERY
        pageserver.DrawingWatch.EVERY = 10 ** 9   # the page server's 20-second drawing look would start a background drawing (a thread that takes counter ids) whenever the story runs past 20 seconds: only on a slow run
        pageserver.log = lambda *a, **k: None
        self.server = self.thread = None
        try:
            for c in me.COPIES:
                self.gks[c] = Gatekeeper.open(root / c, lock_attempts=2, lock_wait=0.05)
            for c in me.COPIES:
                up = always_on.AlwaysOn(self.gks[c], self.shared, me.HELPERS[c], 3600)
                up.bind()
                switches.write_run(up.copy.root)
                up._write_state_quietly()
                t = threading.Thread(target=up._accept_loop, daemon=True, name="gatekeeper-accept")
                t.start()
                up._threads.append(t)
                self.ups[c] = up
            self.port = free_port()
            self.server = pageserver.make_server(root / CAST.jonathan, self.port, CAST.jonathan)
            self.server.headsup.stop()   # the 30-second heads-up check is the story's to run, never a timer's
            self.server.answers.stop()   # and so is the 30-second talk-box answers check
            self.server.writes.origin = ORIGIN   # the example's passkey slip is for this origin
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="page server")
            self.thread.start()
        except BaseException:
            self.close()
            raise

    def swap(self) -> None:
        """Every copy shares its records and reads the others', twice, so all of them arrive."""
        for _ in range(2):
            for c in self.me.COPIES:
                self.ups[c].sync_round()

    def hand_out(self) -> None:
        """All-Nighter's own round on each laptop (`handoutauto.tick`): a pick is recorded when it holds for two rounds."""
        for _ in range(handoutauto.CONFIRM):
            for c in self.me.COPIES:
                handoutauto.tick(self.ups[c].copy.root, CLOCK.iso)
            self.swap()

    def call(self, method: str, path: str, body=None) -> tuple[int, object]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            headers = {"Host": f"localhost:{self.port}", "Origin": f"http://localhost:{self.port}"}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=headers)
            res = conn.getresponse()
            raw = res.read()
            return res.status, (json.loads(raw) if raw else None)
        finally:
            conn.close()

    def close(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server.data.close()
            self.server = None
        for up in self.ups.values():
            with contextlib.suppress(Exception):
                up.stop()
        for gk in self.gks.values():
            with contextlib.suppress(Exception):
                gk.close()
        self.standin.close()
        handoutauto.EVERY_SECONDS = self._every
        pageserver.DrawingWatch.EVERY = self._watch_every
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---- the stand-in's answer: the example's version 2 as a drafted change ---------------------------------

def reply_for(me):
    """The stand-in's `reply` (a function of the request): the question gets the sentences the stand-in's own
    rules write for a part that would be dropped, one for each main part version 2 drops, citing the first fact
    that names the part; and a change that is version 2 of the example (its sentence, reason, product statement,
    what stays and goes, Keyboard row added). Any other question gets the stand-in's own rules."""
    from talk_standin import read_request, rules
    drops = {me._cid(key): (why, words) for key, why, words in me.V2_DROP_REASONS if key != "copy-alerts"}

    def reply(body):
        content = body["messages"][0]["content"]
        schema = (body.get("output_config") or {}).get("format", {}).get("schema")
        out = rules(content, schema)
        facts, state, asked = read_request(content)
        if asked.strip() != DECISION or state is None:
            return out
        mains = [p for p in state["parts"] if p["under"] is None]
        sentences = []
        for p in mains:
            if p["id"] in drops:
                cite = next((i for i, l in facts.items() if p["name"] in l), None)
                sentences.append({"text": f'{p["name"]} would be dropped. Nothing changes until a person '
                                          "confirms the drafted change.", "facts": [cite]})
        out.update(answered=True, sentences=sentences, wants_change=True, change={
            "fits": True, "why_not": "", "sentence": me.ex.VERSION_2_SENTENCE, "reason": me.V2_REASON,
            "product": me.V2_PRODUCT,
            "parts": [{"part": p["id"], "keep": p["id"] not in drops,
                       "drop_reason": drops[p["id"]][0] if p["id"] in drops else "", "quote": ""} for p in mains],
            "new_parts": [{"title": dict(me.ex.CHOICES)["keyboard-row"], "description": me.V2_PART_NOTES["keyboard-row"], "quote": ""}]})
        return out
    return reply


def answers_of(w, paths) -> dict:
    """The page server's answers to these GETs, as `{"GET <path>": {"status", "body"}}`."""
    out = {}
    for path in paths:
        status, body = w.call("GET", path)
        out[f"GET {path}"] = {"status": status, "body": body}
    return out


def post(w, path: str, body, into: dict):
    status, answer = w.call("POST", path, body)
    into[f"POST {path}"] = {"status": status, "body": answer}
    return status, answer


def wait_turn(w, turn: str, into: dict) -> dict:
    for _ in range(600):
        status, body = w.call("GET", f"/api/talk/{turn}")
        if status == 200 and body.get("status") in ("ready", "failed"):
            into[f"GET /api/talk/{turn}"] = {"status": status, "body": body}
            return body
        time.sleep(0.1)
    raise StoryError("the stand-in's answer did not come in a minute")


# ---- the beats ---------------------------------------------------------------------------------------

def note_id(me, key: str) -> str:
    """The id of one of the example's made-up research notes, from the step that added it."""
    title = next(n[3] for n in me.MADE_UP_NOTES if n[0] == key)
    for s in REC.steps:
        a = ((s.get("entry") or {}).get("record") or {}).get("action") or {}
        if a.get("action") == "add_item" and a.get("kind") == "ResearchNote" and a["fields"].get("title") == title:
            return a["item_id"]
    raise StoryError(f"the start state holds no research note {key!r}")


def draft_body(me, version: str, turn: str) -> dict:
    """The draft he confirms: version 2 of the example, word for word (its sentence, reason, product statement,
    what stays and goes, Keyboard row added, part notes and drop reasons, the note it cites), kept as a talk turn's."""
    cid = me._cid
    drops = [[cid(c), why, words] if words else [cid(c), why] for c, why, words in me.V2_DROP_REASONS]
    notes = [["Keyboard row" if c == "keyboard-row" else cid(c), t] for c, t in me.V2_PART_NOTES.items()]
    return {"replaces": version, "sentence": me.ex.VERSION_2_SENTENCE, "reason": me.V2_REASON,
            "goes": [cid("background-saver"), cid("account-sign-in")], "add": ["Keyboard row"], "product": me.V2_PRODUCT,
            "part_notes": notes, "drop_reasons": drops, "based_on": [note_id(me, k) for k in me.CITED_NOTES],
            "talk_turn": turn}


def agent_item(me, aid: str) -> str:
    return agent_ids(me)[aid]


def helper_does(w, copy: str, action: dict) -> str | None:
    out = w.gks[copy].submit(w.me.HELPERS[copy], action)
    if out.outcome != "accepted":
        raise StoryError(f"{copy}'s helper was refused: {out.headline}")
    return out.item_id


def hear(me, w, copy: str, aid: str, version: str) -> None:
    ids = agent_ids(me)
    heard = helper_does(w, copy, {"action": "add_item", "kind": "Heard", "fields": {},
                                  "item_id": f"heard-{copy}-{aid.split('-', 1)[1].replace('-', '')}v2"})
    helper_does(w, copy, {"action": "add_link", "link": "OF", "from_id": heard, "to_id": version})
    helper_does(w, copy, {"action": "add_link", "link": "HEARD", "from_id": ids[aid], "to_id": heard})


@contextlib.contextmanager
def hook_folders(tmp: Path):
    """A hook run keeps its state file in the helper's working folder, and a Session item records that folder's
    name. The story's helpers work in made-up folders (`/story/...`, the same on every machine); the state files
    themselves go under `tmp`."""
    real = hooks.State.__init__

    def init(self, folder, session_id, state_dir=hooks.STATE_DIR):
        real(self, tmp / str(folder).strip("/").replace("/", "_"), session_id, state_dir)
    with mock.patch.object(hooks.State, "__init__", init):
        yield


def heard_by_hook(me, w, tmp: Path, copy: str, aid: str, program: str, version: str, who: str) -> str:
    """The helper's next step, through the real hook: it must hear the fixed line of docs/handout.md."""
    folder = f"/story/{copy}-{'codex' if program == hooks.CODEX_TOOL else 'claude'}"
    data = {"session_id": CAST.session_of[aid], "cwd": folder, "hook_event_name": "UserPromptSubmit", "prompt": "go"}
    if program == hooks.CODEX_TOOL:
        data.update(transcript_path="/story/rollout.jsonl", model="gpt-5.5", permission_mode="bypassPermissions", turn_id="turn-1")
    with hook_folders(tmp):
        out = hooks.run_hook(str(w.root / copy), "tell", copy, json.dumps(data), program)
    said = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
    line = f"{who} handed you “Keyboard row” (version {version})."
    if line not in said:
        raise StoryError(f"{aid} did not hear the hand-off through the hook: {said[:100]!r}")
    return line


def start_state(me, base: Path) -> dict:
    """Build the start state once into `base`; what its recording holds."""
    with contextlib.ExitStack():
        build_start(me, base)
    steps = REC.steps
    kinds = steps[0].pop("_kinds")
    offset = len((base / CAST.jonathan / "changes.jsonl").read_bytes())
    return {"steps": steps, "kinds": kinds, "offset": offset}


def agent_messages(feed: dict, known: set) -> list:
    return [m["id"] for m in talkacts.flat(feed["team"]["messages"]) if m["from"] == "agent" and m["id"] not in known]


def feed_of(answers: dict) -> dict:
    return answers["GET /api/talk/chat"]["body"]


def real_snapshot(w) -> dict:
    """What the person's store holds now, as the real gatekeeper keeps it (`Store.snapshot`: every node with its labels and
    properties, every link with its properties, sorted)."""
    gk = w.gks[CAST.jonathan]
    return gk._call(gk._store.snapshot)


def play_pass(me, start: dict, base: Path, work: Path, to: str | None) -> dict:
    """The whole story once, from a copy of the start state, ending with the person's words "give Keyboard row to <helper>" for the
    helper `to` (an agent key). With `to` None it ends at All-Nighter's own hand-out and says only which helper got it (`auto`)."""
    root = work / f"pass-{to or 'auto'}"
    shutil.copytree(base, root, symlinks=True, ignore=shutil.ignore_patterns("*.sock"))
    REC.steps = copy_mod.deepcopy(start["steps"])
    REC.kinds = start["kinds"]
    REC.watch(root / CAST.jonathan, start["offset"])
    COUNTER.n = 0
    CLOCK.at(START_AT)
    start_n = len(REC.steps) - 1
    v1 = next(s["entry"]["record"]["action"] for s in reversed(REC.steps) if (s.get("entry") or {}).get("record", {}).get("action", {}).get("action") == "change_of_mind")
    ids = agent_ids(me)
    w = World(me, root, reply_for(me))
    try:
        first = answers_of(w, ["/api/talk/chat", "/api/talk"])
        proof = {"start": (start_n, real_snapshot(w))}
        known = {m["id"] for m in talkacts.flat(feed_of(first)["team"]["messages"])}
        # 1. ask
        ask_answers = {}
        status, posted = post(w, "/api/talk", {"asked": DECISION, "everyone": True}, ask_answers)
        if status != 202:
            raise StoryError(f"the page server did not take the question ({status})")
        turn = wait_turn(w, posted["id"], ask_answers)
        if turn["status"] != "ready" or not turn["draft"]:
            raise StoryError("the stand-in's answer drafted no change")
        ask_answers.update(answers_of(w, ["/api/talk/chat", "/api/talk"]))
        w.swap()
        proof["ask"] = (len(REC.steps) - 1, real_snapshot(w))
        ask = {"id": "ask", "does": "ask", "pick": DECISION, "asked": DECISION,
               "run": len(REC.steps) - 1, "play": len(REC.steps) - 1, "answers": ask_answers,
               "says": agent_messages(feed_of(ask_answers), known)}
        # 2. confirm
        CLOCK.at("11:02:00")
        confirm_answers = {}
        drafting = {}   # the page never reads the draft's own answers: the card is made from `shows` and `statement`
        version_before = turn["version"]
        status, draft = post(w, "/api/drafts", draft_body(me, version_before, turn["id"]), drafting)
        if status != 201:
            raise StoryError(f"the page server refused the draft ({status}): {draft}")
        v2 = draft["id"]
        status, _ = post(w, f"/api/drafts/{v2}/challenge", {}, drafting)
        passkey = me.ExamplePasskey(f"{CAST.jonathan} passkey")
        passkey.counter = 2   # the person's passkey has signed the event and version 1
        status, signed = post(w, f"/api/drafts/{v2}/sign", {"statement": draft["statement"],
                              "assertion": passkey.assertion(draft["statement"].encode("utf-8"), ORIGIN)}, drafting)
        if status != 200 or signed.get("outcome") != "accepted":
            raise StoryError(f"the change was not confirmed ({status}): {signed}")
        CLOCK.at("11:02:01")   # the person's marks (which part answers which scoring line) are confirmed by the same click, so the program can see Keyboard row has no builder
        goes = draft_body(me, version_before, turn["id"])["goes"]   # no mark on a part this change removes: the card would list it beside "Goes"
        kept = [(c, name) for c, name in me.LINE_MARKS if c == "keyboard-row" or me._cid(c) not in goes]
        marks = [(draft_keyboard_row(draft) if c == "keyboard-row" else me._cid(c), me._line_id(name)) for c, name in kept]
        statement = me.event.build_answers(CAST.jonathan, CAST.jonathan, me.ANSWERS_ID, CAST.idea, me.EVENT_ID, marks)
        out = w.gks[CAST.jonathan].submit_person_statement(CAST.jonathan, statement, passkey.assertion(statement.encode("utf-8"), ORIGIN),
                                                    me.passkeys.b64u_encode(passkey.credential_id))
        if out.outcome != "accepted":
            raise StoryError(f"{CAST.display}'s marks were refused: {out.headline}")
        confirm_run = len(REC.steps) - 1
        titles = dict(me.ex.CHOICES)
        also = [{"statement": statement, "shows": [f"“{titles[c]}” answers “{name}”." for c, name in kept]}]
        w.swap()
        CLOCK.at(HEAR_AT)
        for copy in me.COPIES:
            for aid, *_ in me.ex.AGENTS:
                if me.OWNER_OF_AGENT[aid] == copy and aid not in (CAST.late_aid, CAST.deaf_aid):
                    hear(me, w, copy, aid, v2)
        for aid, hms, line in me.SAID_BACK:
            CLOCK.at(hms)
            said = me.actions.id_prefix("SaidBack", CAST.emma) + hooks.sha16(ids[aid], v2)
            helper_does(w, CAST.emma, {"action": "add_item", "kind": "SaidBack", "item_id": said, "fields": {"line": line}})
            helper_does(w, CAST.emma, {"action": "add_link", "link": "SAID", "from_id": ids[aid], "to_id": said})
            helper_does(w, CAST.emma, {"action": "add_link", "link": "OF", "from_id": said, "to_id": v2})
        w.swap()
        CLOCK.at(LATE_AT)   # the first Codex helper is away for six minutes and hears version 2 then
        hear(me, w, CAST.matthew, CAST.late_aid, v2)
        w.swap()
        CLOCK.at(HANDOUT_AT)   # All-Nighter hands Keyboard row, which no helper builds, to a free helper itself
        w.hand_out()
        handed = None
        for _ in range(100):   # the page server reads the record a moment after the round that made it: wait for the line, at most ten seconds
            confirm_answers.update(answers_of(w, ["/api/talk/chat", "/api/talk"]))
            handed = next((m for m in talkacts.flat(feed_of(confirm_answers)["team"]["messages"])
                           if m["from"] == "agent" and m["text"].startswith("Handed Keyboard row to ")), None)
            if handed is not None:
                break
            time.sleep(0.1)
        if handed is None:
            raise StoryError('All-Nighter\'s "Handed Keyboard row to <helper>" line is not in the feed after ten seconds')
        auto = next((a for a, n in CAST.names.items() if handed["text"].startswith(f"Handed Keyboard row to {n}:")), None)
        if auto is None:
            raise StoryError(f"the hand-off line names no helper of the story: {handed['text'][:80]!r}")
        if to is None:
            return {"auto": auto}
        CLOCK.plus(HEARD_AFTER)
        program = hooks.CODEX_TOOL if CAST.tools[auto] == "codex" else hooks.TOOL
        heard_by_hook(me, w, work / "hooks", me.OWNER_OF_AGENT[auto], auto, program, v2, "The program")
        w.swap()
        confirm_answers.update(answers_of(w, ["/api/talk/chat", "/api/talk"]))
        trunk_n = len(REC.steps) - 1
        proof["confirm"] = (trunk_n, real_snapshot(w))
        confirm = {"id": "confirm", "does": "confirm", "draft": turn["draft"]["id"], "statement": draft["statement"],
                   "shows": shows(me, draft_body(me, version_before, turn["id"])), "also": also,
                   "run": confirm_run, "play": trunk_n, "answers": confirm_answers,
                   "says": agent_messages(feed_of(confirm_answers), known)}
        # 3. overrule it in words
        label = CAST.names[to]
        said = f"give Keyboard row to {label}"
        CLOCK.at(TAP_AT)
        tap_answers = {}
        status, posted = post(w, "/api/talk", {"asked": said}, tap_answers)
        if status != 202:
            raise StoryError(f"the overrule was refused ({status}): {posted}")
        done = wait_turn(w, posted["id"], tap_answers)
        if done["status"] != "ready" or not any(f"Keyboard row goes to {label}" in s["text"] for s in done["sentences"]):
            raise StoryError(f"the overrule was not done: {done}")
        w.swap()
        tap_run = len(REC.steps) - 1
        CLOCK.plus(HEARD_AFTER)
        before = len(REC.steps)
        program = hooks.CODEX_TOOL if CAST.tools[to] == "codex" else hooks.TOOL
        heard_by_hook(me, w, work / "hooks", me.OWNER_OF_AGENT[to], to, program, v2, CAST.display)
        w.swap()
        link = next(s for s in REC.steps[before:] if ((s["entry"] or {}).get("record") or {}).get("action", {}).get("link") == "HEARD")
        heard = {"helper": label, "step": link["n"], "at": link["at"]}
        tap_answers.update(answers_of(w, ["/api/talk/chat", "/api/talk"]))
        proof["choice"] = (len(REC.steps) - 1, real_snapshot(w))
        choice = {"button": f"say:{ids[to]}", "label": label, "said": said, "steps": REC.steps[trunk_n + 1:], "run": tap_run,
                  "play": len(REC.steps) - 1, "answers": tap_answers, "says": agent_messages(feed_of(tap_answers), known),
                  "heard": heard}
        return {"start_answers": first, "start_n": start_n, "ask": ask, "confirm": confirm, "trunk": REC.steps[:trunk_n + 1],
                "trunk_n": trunk_n, "choice": choice, "take": handed, "v2": v2, "known": sorted(known), "proof": proof, "auto": auto}
    finally:
        w.close()


def draft_keyboard_row(draft: dict) -> str:
    """The id the new part Keyboard row was given in the draft."""
    import re
    return re.search(rf'"(choice-{CAST.jonathan}-[0-9a-f]+)\|[^|"]*\|Keyboard row"', draft["statement"].replace("\\", "")).group(1)


def shows(me, body: dict) -> list:
    titles = dict(me.ex.CHOICES)
    stays = [titles[c] for c in ("pins", "groundwork", "laptop-link", "history")]
    return [f"The plan now says: “{body['sentence']}”",
            f"Goes: {titles['background-saver']} (with {titles['copy-alerts']}) and {titles['account-sign-in']}.",
            f"Added: {titles['keyboard-row']}.",
            f"Stays: {', '.join(stays[:-1])} and {stays[-1]}.",
            f"Reason: {body['reason']}."]


# ---- the story file ----------------------------------------------------------------------------------

QUERIES = [
    {"label": "The hand-off, and what it hands over",
     "text": "MATCH (h:Handout)-[:HANDS]->(c:Choice) RETURN c.title AS part, h.laptop AS laptop, h.by AS handed_by, h.why AS why, h.at AS at ORDER BY h.at"},
    {"label": "Who heard the hand-off",
     "text": "MATCH (a:Agent)-[:HEARD]->(x:Heard)-[:OF]->(h:Handout) RETURN a.name AS helper, x.at AS heard_at, h.at AS handed_at ORDER BY x.at, a.name"},
    {"label": "Who heard the change, and when",
     "text": "MATCH (a:Agent)-[:HEARD]->(x:Heard)-[:OF]->(v:Version {sentence: \"" + DECISION + "\"}) RETURN a.name AS helper, x.at AS heard_at ORDER BY x.at, a.name"},
]


def stand_ins() -> list[tuple[str, str]]:
    """(constant name, its text) of every constant of `src/gatekeeper/talkchat.py` whose line carries `# stand-in`."""
    out = []
    for line in (REPO / "src" / "gatekeeper" / "talkchat.py").read_text(encoding="utf-8").splitlines():
        found = re.match(r"([A-Z][A-Z_]*)\s*=\s*.*#\s*stand-in", line)
        if found:
            out.append((found.group(1), getattr(talkchat, found.group(1))))
    return out


def _pattern(template: str):
    parts = re.split(r"\{(\w+)\}", template)
    out = []
    for i, part in enumerate(parts):
        if i % 2 == 0:
            out.append(re.escape(part))
        else:
            out.append(r"\d+" if part == "n" else r"(?:s|es)?" if part in ("s", "es") else r"[^\n]+" if i == len(parts) - 2 else r"[^\n]+?")
    return re.compile("".join(out))


def _strings(node, where: str, fields=None):
    """(where, string) for every string in a JSON answer, `where` naming the message (or button) it is in."""
    if isinstance(node, dict):
        mine = f"{where} message {node['id']}" if "id" in node and "from" in node else (
            f"{where} button {node['id']}" if "id" in node and "kind" in node else where)
        for key, value in node.items():
            yield from _strings(value, f"{mine} ({key})" if isinstance(value, str) else mine)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value, where)
    elif isinstance(node, str):
        yield where, node


def held_lines(beats: list) -> list:
    """Every stand-in line the recorded answers hold, word for word as it appears, with its source and where."""
    found = {}
    for name, template in stand_ins():
        rx = _pattern(template)
        for beat in beats:
            for key, answer in sorted(beat["answers"].items()):   # sorted: the file is written with sorted keys, and the first place a line shows is the same in memory and read back
                for where, text in _strings(answer["body"], f"{beat['id']} beat, {key}:"):
                    for m in rx.finditer(text):
                        found.setdefault((name, m.group(0)), where)
            for choice in beat.get("choices", []):
                for key, answer in sorted(choice["answers"].items()):
                    for where, text in _strings(answer["body"], f"{beat['id']} beat, {choice['label']} button, {key}:"):
                        for m in rx.finditer(text):
                            found.setdefault((name, m.group(0)), where)
    return [{"text": text, "source": f"src/gatekeeper/talkchat.py {name}", "where": where}
            for (name, text), where in sorted(found.items(), key=lambda kv: (kv[0][0], kv[0][1]))]


def make_story(me, proof: dict | None = None) -> dict:
    """The story. When `proof` is given it is filled with what the real gatekeeper's store held at the start, at the end
    of each beat and at the end of each choice (`check_story` compares the story's own steps to it)."""
    work = Path(tempfile.mkdtemp(prefix="mt-"))
    try:
        with fixed_world(), recording():
            base = work / "base"
            start = start_state(me, base)
            auto = play_pass(me, start, base, work, None)["auto"]   # who All-Nighter hands Keyboard row to by itself
            passes = [play_pass(me, start, base, work, aid) for aid in (CAST.said_aid, CAST.late_aid) if aid != auto]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    one = passes[0]
    if proof is not None:
        proof.update({"start": one["proof"]["start"], "ask": one["proof"]["ask"], "confirm": one["proof"]["confirm"],
                      "choices": {p["choice"]["button"]: p["proof"]["choice"] for p in passes}})
    same = lambda p: json.dumps([p["start_answers"], p["ask"], p["confirm"], p["trunk"], p["take"]], sort_keys=True)
    for other in passes[1:]:
        if same(other) != same(one):
            raise StoryError("two plays of the beats before the tap differ, so the story is not fixed")
    kinds = me.load_kinds(me.TEAM_KINDS)
    person = me.actions.named_item_id("Person", {kinds.named_by["Person"]: CAST.jonathan}, kinds)
    first = one["trunk"][0]
    tap = {"id": "tap", "does": "tap", "message": one["take"]["id"], "run": one["trunk_n"], "play": one["trunk_n"],
           "answers": {k: v for k, v in one["confirm"]["answers"].items() if k in ("GET /api/talk/chat", "GET /api/talk")},
           "says": one["confirm"]["says"], "choices": [p["choice"] for p in passes]}
    beats = [one["ask"], one["confirm"], tap]
    force = dict(one["start_answers"])   # an answer is written only when it differs from the one in force just before it
    for beat in beats:
        own = beat["answers"]
        beat["answers"] = {k: v for k, v in own.items() if force.get(k) != v}
        force.update(own)
    for choice in tap["choices"]:
        choice["answers"] = {k: v for k, v in choice["answers"].items() if force.get(k) != v}
    return {"format": FORMAT, "kind": "story", "name": "try", "title": "Try it yourself", "note": NOTE.format(display=CAST.display),
            "copy": CAST.jonathan, "person": {"id": person, "name": CAST.jonathan, "display": CAST.display},
            "kinds": start["kinds"], "first_at": one["trunk"][1]["at"], "last_at": one["trunk"][-1]["at"],
            "steps": one["trunk"], "start": one["start_n"], "switches": {"talk": True},
            "answers": one["start_answers"], "beats": beats, "queries": QUERIES, "held": held_lines(beats)}


TOP = ["answers", "beats", "copy", "first_at", "format", "held", "kind", "kinds", "last_at", "name", "note", "person",
       "queries", "start", "steps", "switches", "title"]


def _rows(conn, text: str, params=None) -> list:
    from gatekeeper import sorting
    return sorting.run(conn, text, params or {})


def _into(steps: list, upto: int | None = None):
    conn = relate.connect()
    for step in steps[: None if upto is None else upto + 1]:
        for st in step["statements"]:
            conn.execute(st["q"], st["p"])
    return conn


def _texts(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _texts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _texts(v)
    elif isinstance(node, str):
        yield node


def snapshot_of(conn) -> dict:
    """`Store.snapshot` of any Relate connection."""
    return Store.snapshot(types.SimpleNamespace(_conn=conn))


def prove_store(story: dict, proof: dict) -> None:
    """Raise StoryError unless the store the page builds from the file (an empty database filled with the steps) equals
    the store the real gatekeeper wrote, node for node and link for link with their properties, at `start`, at the end
    of each beat and at the end of each choice. `proof` is what `make_story` fills."""
    trunk, (ask, confirm, tap) = story["steps"], story["beats"]

    def same_as(what: str, steps: list, upto: int, want: tuple) -> None:
        if want[0] != upto:
            raise StoryError(f"the store at {what} was taken at step {want[0]}, the file says step {upto}")
        conn = _into(steps, upto)
        try:
            ok = same_snapshot(snapshot_of(conn), want[1])
        finally:
            conn.close()
        if not ok:
            raise StoryError(f"the store the page builds at {what} is not the store the gatekeeper wrote")
    same_as("the start", trunk, story["start"], proof["start"])
    same_as("the end of the ask beat", trunk, ask["play"], proof["ask"])
    same_as("the end of the confirm beat", trunk, confirm["play"], proof["confirm"])
    for c in tap["choices"]:
        same_as(f"the end of the {c['label']} choice", trunk + c["steps"], len(trunk) + len(c["steps"]) - 1, proof["choices"][c["button"]])


def answers_in_force(story: dict, done: int, choice: dict | None = None) -> dict:
    """The answers the page holds after `done` beats (and, with `choice`, after that tap): the start's, then each beat's
    and the choice's laid over them key by key."""
    out = dict(story["answers"])
    for beat in story["beats"][:done]:
        out.update(beat["answers"])
    if choice is not None:
        out.update(choice["answers"])
    return out


def check_story(story: dict, proof: dict | None = None) -> None:
    """Raise StoryError, one plain line, for the first thing in the story that is not as docs/web-page.md says. With
    `proof` (what `make_story` fills) it also proves the file's store equals the gatekeeper's (`prove_store`)."""
    def need(ok, what):
        if not ok:
            raise StoryError(what)
    need(sorted(story) == TOP, "the story's fields are not the ones docs/web-page.md lists")
    need(story["format"] == FORMAT and story["kind"] == "story" and story["name"] == "try", "the story's name and format are wrong")
    trunk, beats = story["steps"], story["beats"]
    need([b["id"] for b in beats] == ["ask", "confirm", "tap"], "the beats are not ask, confirm, tap")
    ask, confirm, tap = beats
    last = len(trunk) - 1
    need([s["n"] for s in trunk] == list(range(len(trunk))), "the trunk's steps are not numbered from 0")
    need(story["start"] <= ask["run"] <= ask["play"] <= confirm["run"] <= confirm["play"] <= last, "the beats' step numbers are not in order")
    need(tap["run"] == tap["play"] == last, "the tap beat does not stand at the trunk's last step")
    message = next((m for m in talkacts.flat(answers_in_force(story, 3)["GET /api/talk/chat"]["body"]["team"]["messages"]) if m["id"] == tap["message"]), None)
    need(message is not None, "the tap's message is not in its feed")
    need(message["from"] == "agent" and message["text"].startswith("Handed Keyboard row to ") and not message.get("buttons"),
         "the tap's message is not All-Nighter's own hand-out line")
    need(all(c["said"] == f"give Keyboard row to {c['label']}" and message["text"].split(" to ", 1)[1].split(":")[0] != c["label"]
             for c in tap["choices"]) and len(tap["choices"]) >= 1, "a choice is not the person's words giving the part to another helper")
    need(confirm.get("also") and all(sorted(a) == ["shows", "statement"] and a["shows"] for a in confirm["also"]), "the confirm beat's `also` is empty or its entries are wrong")
    signed_text = lambda s: ((s["entry"] or {}).get("record") or {}).get("action", {}).get("statement")
    marks_at = [i for i, s in enumerate(trunk) if signed_text(s) in [a["statement"] for a in confirm["also"]]]
    need(len(marks_at) == 1 and len(confirm["also"]) == 1, "the marks' statement is not recorded once, word for word, in the trunk")
    need(marks_at[0] >= 1 and signed_text(trunk[marks_at[0] - 1]) == confirm["statement"], "the marks do not follow the change's step directly")
    need(marks_at[0] <= confirm["run"] <= confirm["play"], "the change, the marks and the confirm are not in order")
    for n, beat in enumerate((ask, confirm, tap), 1):
        ids = {m["id"] for m in talkacts.flat(answers_in_force(story, n)["GET /api/talk/chat"]["body"]["team"]["messages"])}
        need(set(beat["says"]) <= ids, f"the {beat['id']} beat says a message that is not in its feed")
    for c in tap["choices"]:
        need(c["steps"] == [] or c["steps"][0]["n"] == last + 1, "a choice's steps are not numbered on from the trunk")
        need([s["n"] for s in c["steps"]] == list(range(last + 1, last + 1 + len(c["steps"]))), "a choice's steps are not in order")
        end = last + len(c["steps"])
        need(last <= c["run"] <= c["play"] <= end, f"the {c['label']} choice's step numbers are not in order")
        ids = {m["id"] for m in talkacts.flat(answers_in_force(story, 3, c)["GET /api/talk/chat"]["body"]["team"]["messages"])}
        need(set(c["says"]) <= ids, f"the {c['label']} choice says a message that is not in its feed")
        need(c["heard"]["helper"] == c["label"], f"the {c['label']} choice's `heard` is wrong")
    held = set()
    for beat in beats:
        for choice in beat.get("choices", [beat]):
            for answer in choice["answers"].values():
                held.update(_texts(answer["body"]))
    for h in story["held"]:
        need(any(h["text"] in t for t in held), f"the held line {h['text']!r} is in no answer")
    # `held` is empty while no line of talkchat.py carries a stand-in mark: every line is final
    # played into an empty database
    sentence = DECISION
    conn = _into(trunk, story["start"])
    try:
        need([r["id"] for r in _rows(conn, "MATCH (v:Version) RETURN v.id AS id")] == [CAST.v1], "at `start` version 1 is not the only version")
    finally:
        conn.close()
    conn = _into(trunk)
    try:
        v2 = _rows(conn, "MATCH (v:Version {sentence: $s}) RETURN v.id AS id", {"s": sentence})
        need(len(v2) == 1, "after the confirm beat the decision's version is not there once")
        heard = {r["helper"]: r["at"] for r in _rows(conn, "MATCH (a:Agent)-[:HEARD]->(x:Heard)-[:OF]->(v:Version {sentence: $s}) "
                                                          "RETURN a.name AS helper, x.at AS at", {"s": sentence})}
        signed = trunk[confirm["run"]]["at"]
        need(sorted(heard) == CAST.hears, f"the helpers that heard version 2 are {sorted(heard)}")
        soon = dt.timedelta(seconds=30)
        parse = lambda t: dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ")
        need(all(parse(at) - parse(signed) <= soon for h, at in heard.items() if h != CAST.late_name), "a hooked helper did not hear within seconds")
        need(dt.timedelta(minutes=5) <= parse(heard[CAST.late_name]) - parse(signed) <= dt.timedelta(minutes=7), f"{CAST.late_name} did not hear about six minutes later")
        first = _rows(conn, "MATCH (h:Handout)-[:HANDS]->(p:Choice {title: 'Keyboard row'}) RETURN h.by AS by, h.laptop AS laptop")
        need(len(first) == 1 and first[0]["by"] == "", "the trunk does not hold All-Nighter's own hand-out of Keyboard row once")
    finally:
        conn.close()
    for c in tap["choices"]:
        conn = _into(trunk + c["steps"])
        try:
            need([r["id"] for r in _rows(conn, "MATCH (v:Version {sentence: $s}) RETURN v.id AS id", {"s": sentence})] == [r["id"] for r in v2], "a choice changed version 2")
            name = c["heard"]["helper"]
            laptop = name.split("-")[0]
            rows = _rows(conn, "MATCH (h:Handout)-[:HANDS]->(p:Choice {title: 'Keyboard row'}) "
                               "OPTIONAL MATCH (a:Agent {name: $n})-[:HEARD]->(:Heard)-[:OF]->(h) RETURN h.laptop AS laptop, h.by AS by, a.name AS heard ORDER BY h.at", {"n": name})
            need(len(rows) == 2 and rows[0]["by"] == "" and rows[1]["by"] != "" and rows[1]["laptop"] == laptop and rows[1]["heard"] == name,
                 f"after the {c['label']} choice the person's hand-off is not heard by {name}")
            step = (trunk + c["steps"])[c["heard"]["step"]]
            need(step["at"] == c["heard"]["at"] and step["entry"]["record"]["action"].get("link") == "HEARD", "`heard` does not name the step that records it")
            for q in QUERIES:
                need(_rows(conn, q["text"]), f"the query {q['label']!r} finds nothing at the story's end")
        finally:
            conn.close()
    if proof is not None:
        prove_store(story, proof)
    text = json.dumps(story, ensure_ascii=False)
    me = sys.modules.get("make_example") or load_example()
    private = me.private_material()
    import base64
    for raw in private:
        for form in (raw.hex(), base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode(), base64.b64encode(raw).decode().rstrip("="),
                     base64.urlsafe_b64encode(raw).decode().rstrip("=")):
            need(form not in text, "the story holds private key material")
    need("-----BEGIN" not in text and "sk-ant" not in text and FAKE_KEY not in text, "the story holds a key")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Make the "Try it yourself" story again.')
    ap.add_argument("--check", action="store_true", help="write nothing; exit 0 when the committed file is what a fresh run makes")
    ap.add_argument("--out", type=Path, help="write the story here instead of web/sessions/try/story.json (a second run to compare)")
    args = ap.parse_args(argv)
    old = {k: os.environ.get(k) for k in ("TZ", "HOME")}
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        me = load_example()
        proof = {}
        story = make_story(me, proof)
        text = webreplay.dumps(story)
        check_story(story, proof)
    except (StoryError, session.SessionError) as e:
        print(_say(e) or "the story could not be made")
        return 1
    except Exception as e:   # one plain line for anything else, never a trace
        print(f"the story could not be made: {type(e).__name__}: {_say(e)[:200]}")
        return 1
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        time.tzset()
    if args.check:
        try:
            same = TARGET.read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if not same:
            print(f"{TARGET.relative_to(REPO)} is not what a fresh run makes: remake it with `{REMAKE}` and commit it")
            return 1
        return 0
    target = args.out or TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as f:   # the same bytes on every platform
        f.write(text)
    trunk = len(story["steps"])
    print(f"wrote {target.resolve().relative_to(REPO) if target.resolve().is_relative_to(REPO) else target} ({trunk} steps in the trunk, "
          + ", ".join(f"{len(c['steps'])} more for {c['label']}" for c in story["beats"][2]["choices"]) + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
