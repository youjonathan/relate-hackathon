"""The assistant's drawing of the product (src/gatekeeper/productsketch.py, docs/product-drawing.md, "Who draws, and when"):
the frame picked by words, one background run for each version and only on the signer's laptop, the key or Claude Code and never
the relay, a bad answer refused whole with nothing recorded, a good one stored and recorded, and the redraw that keeps the parts
that did not change. Every answer comes from a stand-in on 127.0.0.1 (`tests/drawing_standin.py`, `tests/claude_standin.py`);
the core functions (`validate_tree`, `store_tree`, `read_file`) and the recording are small stand-ins here, except the one test
that runs the real ones."""

import hashlib
import json
import shlex
import sys
import time
from pathlib import Path

import pytest
import relate

from drawing_standin import StandIn, block, good_answer
from test_pagedata import make_copy

from gatekeeper import claudecode, productdrawing, productsketch
from gatekeeper.pagedata import PageData
from gatekeeper.productdrawing import ProductDrawingError

ROOT = Path(__file__).resolve().parent.parent
FAKE_KEY = "sk-ant-test-0123456789-not-a-real-key"
V1, V2 = "version-1", "version-2"
MAINS_V2 = ["history", "keyboard-row", "laptop-link", "pins"]   # the IN IT parts: Groundwork is underneath, never sent or drawn
H1 = "ab" * 32   # the hash the earlier drawing is kept under


# ---- the frame ---------------------------------------------------------------------------------

@pytest.mark.parametrize("statement,frame", [
    ("An iPhone app that saves what you copy.", "phone"),
    ("An Android app for sharing a shopping list.", "phone"),
    ("A mobile app that reminds you to stretch.", "phone"),
    ("A website where teams book rooms.", "browser"),
    ("A web app for tracking invoices.", "browser"),
    ("A Mac app that lives in the menu bar.", "desktop"),
    ("A Windows app that renames files in bulk.", "desktop"),
    ("A command-line tool that lints recipes.", "terminal"),
    ("A CLI that backs up a folder.", "terminal"),
    ("A Python library that parses dates.", "diagram"),
    ("An API that turns addresses into places.", "diagram"),
    ("A sensor board that counts bees.", "diagram"),
    ("", "diagram"),
])
def test_pick_frame_by_words(statement, frame):
    assert productsketch.pick_frame(statement, []) == frame


def test_pick_frame_reads_the_parts_only_when_the_statement_is_silent():
    parts = [{"id": "a", "title": "Phone app", "description": "The screen you hold."}]
    assert productsketch.pick_frame("A tool for bakers.", parts) == "phone"
    assert productsketch.pick_frame("A website for bakers.", parts) == "browser"
    assert productsketch.pick_frame(None, None) == "diagram"


# ---- a copy, the stand-ins and the core stand-ins -----------------------------------------------

def an_earlier_drawing(root: Path, tree: dict) -> None:
    """Version 1 has a drawn ProductDrawing, its tree kept at `drawings/<H1>.json`."""
    conn = relate.connect(str(root / "graph"))
    try:
        conn.execute("CREATE (n:`ProductDrawing` {id: $id}) SET n += $fields",
                     {"id": "productdrawing-jonathan-laptop-0123456789abcdef",
                      "fields": {"at": "2026-12-10T09:00:00Z", "by": "Jonathan", "source": "drawn", "frame": "diagram",
                                 "hash": H1, "ext": "json", "regions": "[]"}})
        conn.execute("MATCH (a:`ProductDrawing` {id: $a}), (b:`Version` {id: $b}) CREATE (a)-[:`DRAWS`]->(b)",
                     {"a": "productdrawing-jonathan-laptop-0123456789abcdef", "b": V1})
    finally:
        conn.close()
    (root / "drawings").mkdir(exist_ok=True)
    (root / "drawings" / f"{H1}.json").write_text(json.dumps(tree), encoding="utf-8")


@pytest.fixture
def copy_dir(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def data(copy_dir):
    d = PageData(copy_dir)
    yield d
    d.close()


@pytest.fixture
def key(monkeypatch):
    """The key path: a made-up key and Anthropic's address replaced by a stand-in, and a second stand-in as the relay."""
    anthropic, relay = StandIn(), StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", anthropic.url)
    monkeypatch.setenv("RELATE_RELAY_URL", relay.url.rsplit("/v1", 1)[0])
    anthropic.relay = relay
    yield anthropic
    anthropic.close()
    relay.close()


@pytest.fixture
def no_key(monkeypatch):
    anthropic, relay = StandIn(), StandIn()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", anthropic.url)
    monkeypatch.setenv("RELATE_RELAY_URL", relay.url.rsplit("/v1", 1)[0])
    anthropic.relay = relay
    yield anthropic
    anthropic.close()
    relay.close()


def _tagged(tree) -> list:
    return productsketch._tagged(tree)


def _stand_in_validate(tree, part_ids, frame):
    """A small stand-in for `productdrawing.validate_tree`: kit blocks and keys, the frame's types, each main part on one block."""
    seen = []

    def walk(b):
        if not isinstance(b, dict) or not set(b) <= set(productdrawing.BLOCK_KEYS) or "type" not in b:
            raise ProductDrawingError("a block is not a kit block")
        if b["type"] not in productdrawing.FRAME_BLOCKS[frame]:
            raise ProductDrawingError("a block type is not in the kit for the frame")
        if "part" in b:
            seen.append(b["part"])
        for c in b.get("children", []):
            walk(c)
    walk(tree)
    if sorted(seen) != sorted(part_ids):
        raise ProductDrawingError("the parts on the drawing are not the parts of the version")
    return tree


@pytest.fixture
def core(monkeypatch, copy_dir):
    """Stand-ins for the core functions, and a list that holds what would be recorded."""
    recorded = []

    def store(copy, tree):
        raw = json.dumps(tree, separators=(",", ":")).encode()
        digest = hashlib.sha256(raw).hexdigest()
        (Path(copy) / "drawings").mkdir(exist_ok=True)
        (Path(copy) / "drawings" / f"{digest}.json").write_bytes(raw)
        return digest

    def read_file(copy, name):
        path = Path(copy) / "drawings" / name
        return (path.read_bytes(), "application/json") if path.is_file() else None

    monkeypatch.setattr(productdrawing, "validate_tree", _stand_in_validate)
    monkeypatch.setattr(productdrawing, "store_tree", store)
    monkeypatch.setattr(productdrawing, "read_file", read_file)
    monkeypatch.setattr(productdrawing, "record_drawing", lambda copy, **kw: recorded.append(kw) or "productdrawing-x")
    return recorded


def wait(copy, version=V2):
    """Wait for the version's background run to end."""
    thread = productsketch._threads.get((str(copy), version))
    if thread is not None:
        thread.join(60)
    assert productsketch.status(copy, version)["state"] != "running"
    return productsketch.status(copy, version)["state"]


def start(copy, data, person="jonathan", claude_code=False):
    productsketch.maybe_start(copy, data, person, claude_code)


# ---- who draws, and when ------------------------------------------------------------------------

def test_one_run_for_each_version(copy_dir, data, key, core):
    start(copy_dir, data)
    assert wait(copy_dir) == "done"
    start(copy_dir, data)
    start(copy_dir, data)
    assert key.calls == 1 and len(core) == 1
    assert (copy_dir / "drawings" / "runs" / f"{V2}.json").is_file()


def test_a_run_that_is_running_is_not_started_again(copy_dir, data, key, core):
    import threading
    gate = threading.Event()
    key.reply = lambda body: (gate.wait(30), good_answer(body["messages"][0]["content"]))[1]
    start(copy_dir, data)
    assert productsketch.status(copy_dir, V2) == {"state": "running"}
    start(copy_dir, data)
    gate.set()
    assert wait(copy_dir) == "done"
    assert key.calls == 1 and len(core) == 1


def test_only_the_signers_laptop_draws(copy_dir, data, key, core):
    start(copy_dir, data, person="sam")
    start(copy_dir, data, person=None)
    assert key.calls == 0 and core == []
    assert productsketch.status(copy_dir, V2) == {"state": "none"}
    assert not (copy_dir / "drawings").exists()


def test_the_signer_is_matched_as_recorded(copy_dir, data, key, core):
    start(copy_dir, data, person="JONATHAN")   # the graph holds the display name "Jonathan"
    assert wait(copy_dir) == "done"


def test_nothing_starts_without_a_key_or_claude_code_and_the_relay_is_never_used(copy_dir, data, no_key, core):
    start(copy_dir, data, claude_code=False)
    assert (no_key.calls, no_key.relay.calls) == (0, 0)
    assert productsketch.status(copy_dir, V2) == {"state": "none"}


def test_a_key_is_used_and_the_relay_is_not(copy_dir, data, key, core):
    start(copy_dir, data)
    assert wait(copy_dir) == "done"
    assert (key.calls, key.relay.calls) == (1, 0)
    path, headers, body = key.seen[0]
    assert path == "/v1/messages" and headers["x-api-key"] == FAKE_KEY
    assert body["model"] == productsketch.assistant.CONTRACT["model"]
    assert body["output_config"]["format"]["schema"] == productsketch.DRAW["answer_shape"]


def test_a_failing_assistant_ends_refused_and_nothing_is_recorded(copy_dir, data, key, core):
    key.mode = "500"
    start(copy_dir, data)
    assert wait(copy_dir) == "refused" and core == []
    key.mode = "ok"
    start(copy_dir, data)   # one run for each version: a refused one is not tried again
    assert key.calls == 1


def test_a_stale_running_counts_as_refused_and_is_not_started_again(copy_dir, data, key, core):
    path = copy_dir / "drawings" / "runs" / f"{V2}.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"state": "running", "at": time.time() - 601, "reason": ""}), encoding="utf-8")
    assert productsketch.status(copy_dir, V2) == {"state": "refused"}
    start(copy_dir, data)
    assert key.calls == 0
    path.write_text(json.dumps({"state": "running", "at": time.time() - 5, "reason": ""}), encoding="utf-8")
    assert productsketch.status(copy_dir, V2) == {"state": "running"}


# ---- the request --------------------------------------------------------------------------------

def test_the_request_names_the_kit_the_parts_and_the_frame(copy_dir, data, key, core):
    start(copy_dir, data)
    wait(copy_dir)
    body = key.seen[0][2]
    text = body["messages"][0]["content"]
    for part in MAINS_V2:
        assert f'"id": "{part}"' in text
    assert '"id": "groundwork"' not in text
    assert "<statement>" in text and "The frame suggested by the program: diagram" in text
    assert "<earlier>" not in text
    for needle in ("keyboard", "chip_row", "prompt_line", "120 characters", "60 blocks", "Never a sketch"):
        assert needle in body["system"]
    assert "{{" not in text and "{{" not in body["system"]


# ---- a bad answer, a good answer ----------------------------------------------------------------

def good(body):
    return good_answer(body["messages"][0]["content"])


def missing_part(body):
    a = good(body)
    a["tree"]["children"].pop()
    return a


def unknown_block(body):
    a = good(body)
    a["tree"]["children"][0]["type"] = "marquee"
    return a


def extra_key(body):
    a = good(body)
    a["tree"]["children"][0]["style"] = "color: red"
    return a


def unknown_part(body):
    a = good(body)
    a["tree"]["children"][0]["part"] = "not-a-part"
    return a


def bad_frame(body):
    return {**good(body), "frame": "billboard"}


def extra_answer_key(body):
    return {**good(body), "note": "hello"}


def not_a_tree(body):
    return {"frame": "diagram", "tree": "a nice picture"}


@pytest.mark.parametrize("reply", [missing_part, unknown_block, extra_key, unknown_part, bad_frame, extra_answer_key, not_a_tree])
def test_a_bad_answer_is_refused_whole_and_nothing_is_recorded(copy_dir, data, key, core, reply):
    key.reply = reply
    start(copy_dir, data)
    assert wait(copy_dir) == "refused"
    assert core == []
    assert not list((copy_dir / "drawings").glob("*.json"))   # nothing stored either
    assert json.loads((copy_dir / "drawings" / "runs" / f"{V2}.json").read_text(encoding="utf-8"))["reason"]


def test_a_script_looking_string_inside_a_text_is_only_text(copy_dir, data, key, core):
    def reply(body):
        a = good(body)
        a["tree"]["children"][0]["text"] = "<script>alert(1)</script>"
        return a
    key.reply = reply
    start(copy_dir, data)
    assert wait(copy_dir) == "done"
    assert len(core) == 1


def test_a_good_answer_is_stored_and_recorded(copy_dir, data, key, core):
    start(copy_dir, data)
    assert wait(copy_dir) == "done"
    (one,) = core
    assert one["version"] == V2 and one["source"] == "drawn" and one["ext"] == "json" and one["by"] == "Jonathan"
    assert one["frame"] == productsketch.pick_frame("Clipboard. You paste earlier copies from the keyboard, not from an app.", [])
    assert json.loads(one["regions"]) == sorted(MAINS_V2)
    stored = json.loads((copy_dir / "drawings" / f"{one['hash']}.json").read_text(encoding="utf-8"))
    assert sorted(_tagged(stored)) == sorted(MAINS_V2)
    assert "items" in stored["children"][0] and "part" not in stored   # the empty keys of the answer's shape are left out


def test_a_refused_recording_ends_refused(copy_dir, data, key, core, monkeypatch):
    def refuse(copy, **kw):
        raise ProductDrawingError("All-Nighter is not running, so nothing was recorded.")
    monkeypatch.setattr(productdrawing, "record_drawing", refuse)
    start(copy_dir, data)
    assert wait(copy_dir) == "refused"


# ---- Claude Code --------------------------------------------------------------------------------

def test_claude_code_answers_when_there_is_no_key(copy_dir, data, no_key, core, monkeypatch, tmp_path):
    answer = tmp_path / "answer.json"
    answer.write_text(json.dumps({"frame": "browser", "tree": block("group", "", "", (), [
        block("card", p, p.title(), ["Open"]) for p in MAINS_V2])}), encoding="utf-8")
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("RELATE_ASSISTANT_CLAUDE", f"{shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'tests' / 'claude_standin.py'))}")
    monkeypatch.setenv("CLAUDE_STANDIN_ANSWER", str(answer))
    monkeypatch.setenv("CLAUDE_STANDIN_LOG", str(log))
    claudecode._reset()
    claudecode.enable()
    try:
        start(copy_dir, data, claude_code=claudecode.enabled())
        assert wait(copy_dir) == "done"
    finally:
        claudecode.stop_all()
        claudecode._reset()
    (one,) = core
    assert one["frame"] == "browser" and json.loads(one["regions"]) == sorted(MAINS_V2)
    runs = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if '"-p"' in l]
    assert len(runs) == 1 and "--bare" not in runs[0]["argv"] and "<statement>" in runs[0]["stdin"]
    assert (no_key.calls, no_key.relay.calls) == (0, 0)


# ---- a version that follows a drawn one ---------------------------------------------------------

def earlier_tree():
    """Version 1's drawing: one block for each of its main parts, in a group."""
    mains = ["account-sign-in", "background-saver", "history", "laptop-link", "pins"]
    return {"type": "group", "children": [{"type": "card", "part": p, "text": f"Earlier {p}", "items": ["kept"]} for p in mains]}


@pytest.fixture
def follow(tmp_path):
    root = make_copy(tmp_path / "follow")
    an_earlier_drawing(root, earlier_tree())
    d = PageData(root)
    yield root, d
    d.close()


def test_the_assistant_is_never_sent_an_underneath_part(copy_dir, data):
    versions = {v["id"]: v for v in data._versions()}
    parts = productsketch._parts_of(versions, data.conn, V2)
    assert "groundwork" not in [p["id"] for p in parts] and [p["id"] for p in parts if p["parent"] is None] == MAINS_V2


def test_the_redraw_sends_the_earlier_tree_and_what_changed(follow, key, core):
    root, d = follow
    start(root, d)
    assert wait(root) == "done"
    text = key.seen[0][2]["messages"][0]["content"]
    assert "<earlier>" in text and "Earlier history" in text and "in the frame diagram" in text
    assert "Parts new since then (draw them): keyboard-row" in text
    assert "Parts dropped since then (remove their blocks): account-sign-in, background-saver" in text
    assert "Parts changed since then (redraw their blocks): none" in text


def test_the_redraw_keeps_the_subtrees_of_parts_that_did_not_change(follow, key, core):
    root, d = follow

    def reply(body):
        a = good(body)
        a["frame"] = "diagram"
        a["tree"]["children"][0]["text"] = "The model touched this"    # history, which was not to change
        a["tree"]["children"][-1]["text"] = "Pins, touched"            # pins, also unchanged
        return a
    key.reply = reply
    start(root, d)
    assert wait(root) == "done"
    (one,) = core
    stored = json.loads((root / "drawings" / f"{one['hash']}.json").read_text(encoding="utf-8"))
    by_part = {b["part"]: b for b in stored["children"]}
    assert by_part["history"] == {"type": "card", "part": "history", "text": "Earlier history", "items": ["kept"]}
    assert by_part["pins"]["text"] == "Earlier pins"
    assert by_part["keyboard-row"]["text"] == "Keyboard Row" or by_part["keyboard-row"]["text"]   # the new part is the model's own
    assert "account-sign-in" not in by_part


def test_the_redraw_does_not_keep_blocks_when_the_frame_changes(follow, key, core):
    root, d = follow
    key.reply = lambda body: {**good(body), "frame": "browser"}
    start(root, d)
    assert wait(root) == "done"
    (one,) = core
    stored = json.loads((root / "drawings" / f"{one['hash']}.json").read_text(encoding="utf-8"))
    assert stored["children"][0]["text"] != "Earlier history"


def test_keep_unchanged_puts_the_earlier_block_back_wherever_it_sits():
    earlier = {"type": "group", "children": [{"type": "card", "part": "a", "text": "old"}, {"type": "card", "part": "b", "text": "old"}]}
    new = {"type": "group", "children": [{"type": "group", "children": [{"type": "card", "part": "a", "text": "new"}]},
                                         {"type": "card", "part": "b", "text": "new"}]}
    kept = productsketch.keep_unchanged(new, earlier, ["a"])
    assert kept["children"][0]["children"][0]["text"] == "old" and kept["children"][1]["text"] == "new"


def test_keep_unchanged_does_not_bring_back_another_part_that_sat_inside():
    earlier = {"type": "group", "children": [{"type": "group", "part": "a", "children": [
        {"type": "card", "text": "old a"}, {"type": "card", "part": "b", "text": "old b"}]}]}
    new = {"type": "group", "children": [{"type": "card", "part": "a", "text": "new a"}, {"type": "card", "part": "b", "text": "new b"}]}
    kept = productsketch.keep_unchanged(new, earlier, ["a"])
    assert _tagged(kept) == ["a", "b"] and kept["children"][1]["text"] == "new b"
    assert kept["children"][0]["children"] == [{"type": "card", "text": "old a"}]
    productdrawing.validate_tree(kept, ["a", "b"], "phone")


def test_keep_unchanged_keeps_the_new_blocks_of_parts_the_new_tree_placed_inside_the_kept_one():
    tree = json.loads((ROOT / "src/gatekeeper/app/product-examples/clipboard.json").read_text(encoding="utf-8"))
    new = json.loads(json.dumps(tree))
    pins = productsketch._find(new, "pins")
    changed = next(b for b in [pins] + list(pins.get("children") or []) if isinstance(b.get("text"), str))
    changed["text"] = "A changed text for the pins"
    parts = sorted(set(_tagged(tree)))
    kept = productsketch.keep_unchanged(new, tree, ["keyboard-row", "history", "laptop-link"])
    assert sorted(_tagged(kept)) == sorted(_tagged(tree)) and "A changed text for the pins" in json.dumps(kept)
    productdrawing.validate_tree(kept, parts, "phone")


def test_a_claimed_run_is_not_started_by_a_second_process(copy_dir, data, key, core):
    path = productsketch._state_file(copy_dir, V2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json yet", encoding="utf-8")   # another process just created it
    start(copy_dir, data)
    assert key.calls == 0 and core == []
    assert productsketch._claim(copy_dir, V2) is False


def test_two_calls_racing_start_one_run(copy_dir, data, key, core, monkeypatch):
    import threading
    real = productsketch._read_state
    barrier = threading.Barrier(2)

    def slow(copy, version):
        found = real(copy, version)
        try:
            barrier.wait(5)
        except threading.BrokenBarrierError:
            pass
        return found
    monkeypatch.setattr(productsketch, "_read_state", slow)
    monkeypatch.setattr(productsketch, "_lock", type("L", (), {"__enter__": lambda s: None, "__exit__": lambda s, *a: False})())
    calls = [threading.Thread(target=start, args=(copy_dir, data)) for _ in range(2)]
    [t.start() for t in calls]
    [t.join(30) for t in calls]
    monkeypatch.setattr(productsketch, "_read_state", real)
    assert wait(copy_dir) == "done"
    assert key.calls == 1 and len(core) == 1


# ---- with the real core -------------------------------------------------------------------------

def test_the_real_core_refuses_an_extra_key():
    try:
        productdrawing.validate_tree({"type": "text", "text": "x"}, [], "phone")
    except ProductDrawingError:
        pass
    with pytest.raises(ProductDrawingError):
        productdrawing.validate_tree({"type": "group", "part": "p", "style": "x", "children": []}, ["p"], "phone")
