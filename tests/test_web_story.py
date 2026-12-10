"""The "Try it yourself" story (docs/web-page.md): `web/sessions/try/story.json`, made by `demo/stories/make_try.py`.

The committed file follows the page's contract, plays into an empty Relate database with the Python client the way a
replay does, holds no private key, and equals what a fresh run of the recorder makes. The recorder starts the real
`up`, the real page server and the stand-in for Anthropic on 127.0.0.1 in its own process, so the freshness check takes
about a minute; the rest reads the committed file. No node and no browser."""

import base64
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import relate

from gatekeeper import sorting

ROOT = Path(__file__).resolve().parents[1]
STORY = ROOT / "web" / "sessions" / "try" / "story.json"
RECORDER = ROOT / "demo" / "stories" / "make_try.py"
DECISION = "You paste earlier copies from the keyboard, not from an app."


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def story():
    return json.loads(STORY.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def recorder():
    return _load("make_try_under_test", RECORDER)


@pytest.fixture(scope="module")
def cast(recorder):
    """The made-up team's names, as the recorder reads them from the example script."""
    recorder.load_example()
    return recorder.CAST


def _in_force(story, done, choice=None):
    """The answers the page holds after `done` beats (and that tap): a beat's or choice's answers are laid over the
    earlier ones key by key, and an unchanged key is left out of the file."""
    out = dict(story["answers"])
    for beat in story["beats"][:done]:
        out.update(beat["answers"])
    if choice:
        out.update(choice["answers"])
    return out


def _store(steps, upto=None):
    conn = relate.connect()
    for step in steps[: None if upto is None else upto + 1]:
        for s in step["statements"]:
            conn.execute(s["q"], s["p"])
    return conn


def _rows(conn, text, **params):
    return sorting.run(conn, text, params)


def _at(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def _tap(story):
    return story["beats"][2]


# ---- 1. the file follows docs/web-page.md ------------------------------------------------------------

def test_the_fields_and_the_beats_are_the_ones_the_docs_list(story, cast):
    assert sorted(story) == sorted(["format", "kind", "name", "title", "note", "copy", "person", "kinds", "first_at", "last_at", "steps",
                                    "start", "switches", "answers", "beats", "queries", "held"])
    assert (story["format"], story["kind"], story["name"], story["title"]) == (1, "story", "try", "Try it yourself")
    assert story["copy"] == cast.jonathan and story["person"]["name"] == cast.jonathan and story["person"]["display"] == cast.display
    assert story["switches"] == {"talk": True}
    assert sorted(story["answers"]) == ["GET /api/talk", "GET /api/talk/chat"]
    assert all(set(a) == {"status", "body"} for a in story["answers"].values())
    assert [b["id"] for b in story["beats"]] == ["ask", "confirm", "tap"]
    assert [b["does"] for b in story["beats"]] == ["ask", "confirm", "tap"]
    ask, confirm, tap = story["beats"]
    assert ask["pick"] == ask["asked"] == DECISION and "accepts" not in ask
    assert confirm["draft"] and confirm["statement"] and confirm["shows"]
    assert tap["message"] and tap["choices"]
    assert story["queries"] and all(set(q) == {"label", "text"} for q in story["queries"])
    for step in story["steps"]:
        assert {"n", "at", "origin", "outcome", "what", "entry", "statements"} <= set(step)


def test_the_step_numbers_keep_the_order_rule(story):
    last = len(story["steps"]) - 1
    assert [s["n"] for s in story["steps"]] == list(range(last + 1))
    ask, confirm, tap = story["beats"]
    assert story["start"] <= ask["run"] <= ask["play"] <= confirm["run"] <= confirm["play"] <= last
    assert tap["run"] == tap["play"] == last
    for c in tap["choices"]:
        assert [s["n"] for s in c["steps"]] == list(range(last + 1, last + 1 + len(c["steps"])))
        end = last + len(c["steps"])
        assert last <= c["run"] <= c["play"] <= end


def test_one_choice_for_each_button_of_who_takes_keyboard_row(story, cast):
    tap = _tap(story)
    feed = _in_force(story, 3)["GET /api/talk/chat"]["body"]["team"]["messages"]
    [message] = [m for m in feed if m["id"] == tap["message"]]
    assert message["text"].endswith("Who takes Keyboard row?")
    assert sorted(c["button"] for c in tap["choices"]) == sorted(b["id"] for b in message["buttons"])
    assert sorted(c["label"] for c in tap["choices"]) == sorted(["Not yet", cast.names[cast.said_aid], cast.late_name])
    for c in tap["choices"]:
        assert ("heard" in c) == c["button"].startswith("helper:")


def test_every_says_id_is_in_its_feed_and_every_held_text_in_an_answer(story):
    for n, beat in enumerate(story["beats"], 1):
        for part in beat.get("choices", [beat]):
            ids = {m["id"] for m in _in_force(story, n, part if "choices" in beat else None)["GET /api/talk/chat"]["body"]["team"]["messages"]}
            assert part["says"] and set(part["says"]) <= ids
    strings = []

    def walk(node):
        if isinstance(node, dict):
            list(map(walk, node.values()))
        elif isinstance(node, list):
            list(map(walk, node))
        elif isinstance(node, str):
            strings.append(node)
    for beat in story["beats"]:
        for part in beat.get("choices", [beat]):
            walk([a["body"] for a in part["answers"].values()])
    for h in story["held"]:   # empty while no line of talkchat.py carries a stand-in mark
        assert set(h) == {"text", "source", "where"} and h["source"].startswith("src/gatekeeper/talkchat.py ")
        assert any(h["text"] in s for s in strings), h


def test_held_follows_the_stand_in_marks_in_talkchat(story, recorder):
    named = {name for name, _ in recorder.stand_ins()}
    assert story["held"] == []   # the recorded story is the one with `orchestrator_decides` off: none of the marked lines is in its answers
    assert {h["source"].split()[-1] for h in story["held"]} <= named


def test_the_recorder_checks_its_own_file(story, recorder):
    recorder.check_story(story)


# ---- 2. played into an empty database ----------------------------------------------------------------

def test_the_start_is_version_1_in_force_and_no_version_2(story, cast):
    conn = _store(story["steps"], story["start"])
    try:
        assert [r["id"] for r in _rows(conn, "MATCH (v:Version) RETURN v.id AS id")] == [cast.v1]
        assert _rows(conn, "MATCH (v:Version {sentence: $s}) RETURN v.id", s=DECISION) == []
    finally:
        conn.close()


def test_after_the_confirm_beat_the_decision_is_current_and_the_helpers_heard(story, cast):
    confirm = story["beats"][1]
    conn = _store(story["steps"])
    try:
        [v2] = _rows(conn, "MATCH (v:Version {sentence: $s}) RETURN v.id AS id", s=DECISION)
        assert not _rows(conn, "MATCH (v:Version)-[:REPLACES]->(:Version {id: $v}) RETURN v.id", v=v2["id"])   # nothing newer
        heard = {r["helper"]: r["at"] for r in _rows(
            conn, "MATCH (a:Agent)-[:HEARD]->(x:Heard)-[:OF]->(:Version {id: $v}) RETURN a.name AS helper, x.at AS at", v=v2["id"])}
        assert sorted(heard) == cast.hears   # the listed OpenCode helper cannot hear
        signed = _at(story["steps"][confirm["run"]]["at"])
        for name, at in heard.items():
            gap = _at(at) - signed
            if name == cast.late_name:
                assert timedelta(minutes=5) <= gap <= timedelta(minutes=7)
            else:
                assert timedelta(0) <= gap <= timedelta(seconds=30)
    finally:
        conn.close()


@pytest.mark.parametrize("which", ["said_aid", "late_aid"])
def test_a_helper_choice_hands_keyboard_row_to_its_laptop_and_the_helper_hears_it(story, cast, which):
    label = cast.names[getattr(cast, which)]
    [c] = [c for c in _tap(story)["choices"] if c["label"] == label]
    steps = story["steps"] + c["steps"]
    conn = _store(steps)
    try:
        laptop = cast.owner[getattr(cast, which)]
        rows = _rows(conn, "MATCH (h:Handout)-[:HANDS]->(p:Choice {title: 'Keyboard row'}) RETURN h.id AS id, h.laptop AS laptop")
        assert [r["laptop"] for r in rows] == [laptop]
        heard = _rows(conn, "MATCH (a:Agent {name: $n})-[:HEARD]->(:Heard)-[:OF]->(h:Handout {id: $h}) RETURN a.name AS name", n=label, h=rows[0]["id"])
        assert heard == [{"name": label}]
        others = _rows(conn, "MATCH (a:Agent)-[:HEARD]->(:Heard)-[:OF]->(:Handout) RETURN a.name AS name")
        assert others == [{"name": label}]   # nobody else hears it
        assert steps[c["heard"]["step"]]["entry"]["record"]["action"]["link"] == "HEARD" and c["heard"]["helper"] == label
        for q in story["queries"]:
            assert sorting.run(conn, q["text"])
    finally:
        conn.close()


def test_not_yet_hands_nothing_over(story):
    [c] = [c for c in _tap(story)["choices"] if c["label"] == "Not yet"]
    conn = _store(story["steps"] + c["steps"])
    try:
        assert _rows(conn, "MATCH (h:Handout) RETURN h.id") == []
        assert c["answers"]["POST /api/talk/reply"]["status"] == 200
    finally:
        conn.close()


# ---- the store the page builds is the store the gatekeeper wrote ---------------------------------------------

def _proof_from(story, recorder):
    """The same moments `make_story` takes from the real gatekeeper (start, each beat's end, each choice's end), here
    taken from the file's own steps, to try the comparison itself."""
    trunk, (ask, confirm, tap) = story["steps"], story["beats"]
    snap = lambda steps, upto=None: (len(steps) - 1 if upto is None else upto, recorder.snapshot_of(_store(steps, upto)))
    return {"start": snap(trunk, story["start"]), "ask": snap(trunk, ask["play"]), "confirm": snap(trunk, confirm["play"]),
            "choices": {c["button"]: snap(trunk + c["steps"]) for c in tap["choices"]}}


def test_the_comparison_with_the_gatekeepers_store_passes_and_catches_a_missing_statement(story, recorder):
    proof = _proof_from(story, recorder)
    recorder.prove_store(story, proof)   # `--check` (below) makes the real proof: the gatekeeper's own store at each moment
    lost = json.loads(json.dumps(story))
    step = next(s for s in lost["steps"][1: story["start"]] if s["statements"])
    step["statements"].pop()
    with pytest.raises(recorder.StoryError):
        recorder.prove_store(lost, proof)


def test_the_permission_layer_is_in_step_0_once_and_not_remade(story):
    def merges(step):
        return sum("MERGE (l:SlipLine" in s["q"] for s in step["statements"])
    assert merges(story["steps"][0]) > 0
    assert all(merges(s) == 0 for s in story["steps"][1:] + [t for c in _tap(story)["choices"] for t in c["steps"]])


def test_the_file_is_small(story):
    assert STORY.stat().st_size < 500_000   # the first step sets up every kind and slip line; the work list's added about 25 KB


# ---- 4. no private key, and only 127.0.0.1 ------------------------------------------------------------

def test_the_file_holds_no_private_key(story, recorder):
    example = _load("make_example_under_test", ROOT / "demo" / "sessions" / "make_example.py")
    text = STORY.read_text(encoding="utf-8")
    for needle in ("-----BEGIN", "sk-ant", "PRIVATE KEY", recorder.FAKE_KEY):
        assert needle not in text
    for raw in example.private_material():
        for form in (raw.hex(), base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode(),
                     base64.b64encode(raw).decode().rstrip("="), base64.urlsafe_b64encode(raw).decode().rstrip("=")):
            assert form not in text
    assert "ExamplePasskey" not in text


def test_the_recorder_calls_only_127_0_0_1():
    source = RECORDER.read_text(encoding="utf-8")
    hosts = set(re.findall(r"https?://([A-Za-z0-9.\-]+)", source))
    assert hosts <= {"127.0.0.1", "localhost"}, hosts


# ---- 3. what a fresh run makes ------------------------------------------------------------------------

def test_the_committed_file_is_what_a_fresh_run_makes(orchestrator_decides_off):
    from test_always_on import ENV   # the story is the one with the switch off: its feed holds "Who takes <part>?"
    env = {**os.environ, "PYTHONPATH": ENV["PYTHONPATH"] + os.pathsep + str(ROOT / "src"), "RELATE_SWITCHES_ON": "", "DO_NOT_TRACK": "1"}
    done = subprocess.run([sys.executable, str(RECORDER), "--check"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == ""
