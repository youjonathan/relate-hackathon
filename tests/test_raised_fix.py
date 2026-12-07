"""The review's six findings about the raised clash (switch `questions`): each test failed before its fix."""

from pathlib import Path

import pytest

from gatekeeper import questionstate
from gatekeeper.pagedata import PageData
from test_question_reads import clock, world as reads_world  # noqa: F401  (fixtures)
from test_question_statements import TOP, V3, asking
from test_raised_reads import LINE1, Q2, R1, R2, example, raised_of  # noqa: F401


def test_the_real_queue_read_carries_the_raise_nobody_asked_from(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions,queue")
    world, gk = example
    world.close_all()
    with PageData(world.laptop) as data:
        items = data.queue("maya")["items"]
        direct = data._questions_for_queue()
    cards = [i for i in items if i["kind"] == "raised"]
    assert [c["id"] for c in cards] == [f"raised:{R2}"], items
    assert [r["id"] for r in direct["raised"]] == [R2, R1]


def test_the_queue_has_no_raise_card_with_the_queue_switch_off(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    world, gk = example
    world.close_all()
    with PageData(world.laptop) as data:
        assert not [i for i in data.queue("maya")["items"] if i["kind"] == "raised"]


def test_every_question_asked_from_one_raise_shows_asked_from(example, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    world, gk = example
    q3 = "question-laptop-q3"
    out = world.submit(gk, asking(version="version-laptop-v4", replaces=V3, asks=[(q3, "", "Again?")],
                                  options=[("option-laptop-o5", q3, "A"), ("option-laptop-o6", q3, "B")],
                                  asked_from=[(q3, R1)], stays=TOP))
    assert out.outcome == "accepted", out
    assert next(r for r in raised_of(gk) if r["id"] == R1)["question"] == Q2   # the raise's own question stays the earliest
    world.close_all()
    with PageData(world.laptop) as data:
        status, answer = questionstate.page_read(data, None)
    assert status == 200
    from_of = {q["id"]: q["raised_from"] for q in answer["questions"]}
    want = {"id": R1, "line": LINE1, "agent": "Priya"}
    assert from_of[Q2] == want and from_of[q3] == want


def test_the_raise_line_has_a_class_of_its_own_so_the_confirmed_line_stays_green():
    app = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"
    css = (app / "screen-question.css").read_text(encoding="utf-8")
    js = (app / "screen-question.js").read_text(encoding="utf-8")
    rules = [ln for ln in css.splitlines() if ln.startswith(".qu-said")]
    assert rules == [".qu-said{color:var(--go)}"]          # the pick's "Confirmed." line keeps its green
    assert any(ln.startswith(".qu-raised-line{") for ln in css.splitlines())
    assert 'class="qu-raised-line"' in js and js.count("qu-said") == 1


# ---- the hook side: a real `up` and the real command, as tests/test_raised_hooks.py does ------------

from test_always_on import ups  # noqa: E402,F401  (the `ups` fixture)
from test_hooks import agent_id, world  # noqa: E402,F401
from test_raised_hooks import LINE, TWO, SWITCH_ON, raise_in, raised, raises, rows  # noqa: E402
from test_say_back import V2, heard_v2, say  # noqa: E402


def test_a_raise_after_a_different_line_is_refused_and_records_nothing(world, ups):
    heard_v2(world, ups)
    first = say(world, V2, "Understood, carrying on", env=SWITCH_ON)
    assert first.returncode == 0, first.stderr
    done = raise_in(world, *TWO, line=LINE)
    assert done.returncode == 1, done.stdout
    assert "a different line is already recorded for this helper" in done.stderr and "Raised a clash" not in done.stdout
    assert rows(world, "MATCH (s:SaidBack) RETURN s.line AS line") == [{"line": "Understood, carrying on"}]
    assert raised(world) == [] and raises(world) == []


def test_a_raise_with_the_same_line_as_the_earlier_one_still_goes_through(world, ups):
    heard_v2(world, ups)
    assert say(world, V2, LINE, env=SWITCH_ON).returncode == 0
    done = raise_in(world, *TWO, line=LINE)
    assert done.returncode == 0, done.stderr
    assert len(raised(world)) == 1 and len(raises(world)) == 1


def test_a_raise_with_the_gatekeeper_gone_queues_nothing(world):
    from gatekeeper import hooks, questionhooks
    gate = hooks.Gate(world.laptop)
    with pytest.raises(questionhooks.RaiseError):
        questionhooks.record_raise(gate, world.laptop, "laptop", "agent-laptop-x", "said-x", V2, ["A way"], None,
                                   "The gatekeeper is not running")
    assert not (world.laptop / "pending.jsonl").exists()


# ---- finding 3: `up` answers `raise`, the hook starts no read-only server for it -------------------

from test_hooks import HOOK_ALLOW, SESSION, start  # noqa: E402
from test_raised_hooks import RAISE_LINES, make_world  # noqa: E402


def ask_up(up, world):
    return up.call({"op": "unheard", "agent": agent_id(world), "person": None, "all": False})


def test_up_answers_raise_true_with_the_switch_on_the_kinds_and_the_slip(world, ups, monkeypatch):
    import test_always_on
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
    up = start(world, ups)
    assert ask_up(up, world)["raise"] is True


def test_up_gives_no_raise_with_the_switch_off(world, ups, monkeypatch):
    import test_always_on
    monkeypatch.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON", raising=False)
    up = start(world, ups)
    assert not ask_up(up, world).get("raise")


def test_up_gives_no_raise_where_the_slip_lacks_the_raise_lines(tmp_path, ups, monkeypatch):
    import test_always_on
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
    w = make_world(tmp_path, [a for a in HOOK_ALLOW if a not in RAISE_LINES])
    try:
        up = start(w, ups)
        assert not ask_up(up, w).get("raise")
    finally:
        w.close_all()


def test_the_sentence_comes_from_up_alone_and_an_up_with_no_raise_tells_none(monkeypatch):
    from gatekeeper import questionhooks
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")
    assert questionhooks.clash_sentence({"raise": True}) == questionhooks.CLASH_SENTENCE
    assert questionhooks.clash_sentence({"versions": {}}) is None       # an `up` that predates the field
    assert questionhooks.clash_sentence({"raise": False}) is None
    assert not hasattr(questionhooks, "can_raise") and not hasattr(questionhooks, "RAISE_CACHE")


def test_telling_the_sentence_never_starts_a_read_only_server(world, ups, monkeypatch):
    """The hook is a real subprocess; a `sitecustomize` makes every read-only start fail loudly and write a mark."""
    import os, subprocess, sys
    from test_always_on import ENV
    from test_hooks import hook
    import test_always_on
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
    up = start(world, ups)
    from test_changes import first
    from test_hooks import sign
    sign(world, up, first())
    hooks_dir = world.laptop.parent / "shim"
    hooks_dir.mkdir()
    mark = hooks_dir / "mark"
    (hooks_dir / "sitecustomize.py").write_text(
        "import gatekeeper.pagedata as p\n"
        f"_o = p.ReadOnlyConnection.__init__\n"
        f"def _w(self, *a, **k):\n    open({str(mark)!r}, 'a').write('x')\n    return _o(self, *a, **k)\n"
        "p.ReadOnlyConnection.__init__ = _w\n")
    env = {"RELATE_SWITCHES_ON": "questions", "PYTHONPATH": f"{hooks_dir}{os.pathsep}{ENV['PYTHONPATH']}"}
    out, code, err = hook(world, "SessionStart", "tell", extra={"source": "startup"}, env=env)
    assert code == 0, err
    from test_hooks import context
    from gatekeeper import questionhooks
    assert questionhooks.CLASH_SENTENCE in context(out)
    assert not mark.exists(), "the hook started Relate's read-only server"


def test_a_failing_raise_check_leaves_up_answering_everything_but_raise(monkeypatch):
    from types import SimpleNamespace
    from gatekeeper import always_on, questionhooks

    def broken(kinds, slip):
        raise RuntimeError("the raise check failed")

    monkeypatch.setattr(questionhooks, "may_raise", broken)
    from gatekeeper import hooks
    monkeypatch.setattr(hooks, "view_on", lambda *a, **k: {"versions": []})
    monkeypatch.setattr(hooks, "may_say_back", lambda kinds, slip: True)
    from gatekeeper import research
    monkeypatch.setattr(research, "may_note", lambda kinds, slip: True)
    up = object.__new__(always_on.AlwaysOn)
    up.helper = "laptop-helper"
    up.gk = SimpleNamespace(_book=SimpleNamespace(current=lambda helper: None), copy=SimpleNamespace(kinds=None))
    up._read = lambda fn: fn(None, 7)
    monkeypatch.setattr(hooks, "may_register_sessions", lambda kinds, slip: True)
    monkeypatch.setattr(hooks, "may_decide", lambda kinds, slip: True)
    monkeypatch.setattr(hooks, "may_say_back_overturn", lambda kinds, slip: True)   # a real `up` always has kinds; this stand-in has none
    monkeypatch.setattr(hooks, "kinds_allow_asks", lambda kinds: True)
    monkeypatch.setattr(hooks, "slip_allows_asks", lambda slip: True)
    monkeypatch.setattr(hooks, "kinds_allow_overturns", lambda kinds: True)
    answer = up._view({"agent": "agent-1", "person": None}, with_live=False)
    assert answer == {"ok": True, "last_change": 7, "view": {"versions": []}, "say_back": True, "say_back_overturn": True,
                      "notes": True, "sessions": True, "decided": True, "asks": True, "overturns": True}
