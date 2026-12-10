"""Piece Y1 of the three ways to join: `join --answer KEY=yes|no` (the person's yes for the OpenCode plugin and the
standing sentences, given in advance) and the `offer` events `join --events` sends for what it could not ask without a
terminal. The real `join` with its output in files (what the desktop app reads), a temporary `HOME`, a joiner project
that has a `.opencode` folder (so OpenCode is found there). Every process a test starts (`up` included) is stopped."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from gatekeeper import hooks, join, start
from test_join_paths_join import (TEAMMATE, bare_code, home_is_a_temporary_folder, jworld, nothing_left_running_at_the_end,  # noqa: F401
                                  one_code, owner_admits, stop)

PLUGIN = hooks.OPENCODE_PLUGIN_PATH


def offers_of(run):
    return [e for e in run.lines() if e["event"] == "offer"]


def wrote_of(run):
    return [e for e in run.lines() if e["event"] == "wrote"]


def joined_with_no_answers(w, agents=False):
    """The owner admits a joining machine run with `--events` in a project where OpenCode is found (and that has
    an `AGENTS.md` when `agents`); returns (argv of that join, the finished run). Nothing was said yes to."""
    (w.joiner_project / ".opencode").mkdir()
    if agents:
        (w.joiner_project / "AGENTS.md").write_text("# agents\n")
    w.make_owner()
    inv = w.invite()
    code = one_code(inv)
    argv = [code, "--home", str(w.jh.root), "--person", TEAMMATE]
    first = w.events(argv, w.joiner_project, "first")
    first.wait_event("waiting")
    owner_admits(w, inv)
    assert first.finish() == 0, first.out_path.read_text()
    return argv, first


def test_events_with_no_answers_offer_both_before_ready_and_write_nothing(jworld):
    w = jworld
    argv, first = joined_with_no_answers(w)
    assert first.names() == ["key_id", "waiting", "admitted", "offer", "offer", "ready"], first.lines()
    opencode, sentences = offers_of(first)
    assert [o["key"] for o in (opencode, sentences)] == ["opencode", "sentences"]
    plugin = str(w.joiner_project / PLUGIN)
    assert opencode["file"] == plugin and plugin in opencode["text"]
    assert opencode["kind"] == "opencode" and "OpenCode was found in this project" in opencode["text"]
    assert opencode["why"] and ".opencode folder" in opencode["why"] and opencode["why"] in opencode["text"]
    assert sentences["kind"] == "sentences" and sentences["file"] == str(w.joiner_project / "CLAUDE.md")
    assert sentences["sentences"] == [item[1] for item in start.SENTENCES]
    assert "CLAUDE.md" in sentences["text"] and sentences["text"].endswith("?")
    assert not (w.joiner_project / "CLAUDE.md").exists() and not (w.joiner_project / PLUGIN).exists()
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert "opencode_hooks" not in saved and not [k for k, *_ in start.SENTENCES if k in saved], saved
    stop(w, w.jh)


def test_the_rerun_with_yes_writes_the_plugin_and_the_sentences_records_both_and_offers_nothing(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w)
    again = w.events([*argv, "--answer", "opencode=yes", "--answer", "sentences=yes"], w.joiner_project, "yes")
    assert again.finish() == 0, again.out_path.read_text()
    assert offers_of(again) == [] and again.names()[-1] == "ready", again.lines()
    assert (w.joiner_project / PLUGIN).is_file()
    claude = (w.joiner_project / "CLAUDE.md").read_text()
    assert all(item[1] in claude for item in start.SENTENCES)
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert saved["opencode_hooks"] == "yes" and [saved[k] for k, *_ in start.SENTENCES] == ["added"] * len(start.SENTENCES)
    stop(w, w.jh)


def test_the_rerun_with_no_records_the_no_and_writes_nothing(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w)
    again = w.events([*argv, "--answer", "opencode=no", "--answer", "sentences=no"], w.joiner_project, "no")
    assert again.finish() == 0, again.out_path.read_text()
    assert offers_of(again) == [], again.lines()
    assert not (w.joiner_project / "CLAUDE.md").exists() and not (w.joiner_project / PLUGIN).exists()
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert saved["opencode_hooks"] == "no" and [saved[k] for k, *_ in start.SENTENCES] == ["declined"] * len(start.SENTENCES)
    third = w.events(argv, w.joiner_project, "after")   # the kept no is not asked again
    assert third.finish() == 0 and offers_of(third) == [], third.lines()
    stop(w, w.jh)


def test_one_answer_leaves_the_other_question_offered(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w)
    again = w.events([*argv, "--answer", "sentences=no"], w.joiner_project, "one")
    assert again.finish() == 0, again.out_path.read_text()
    assert [o["kind"] for o in offers_of(again)] == ["opencode"], again.lines()
    stop(w, w.jh)


@pytest.mark.parametrize("bad", ["opencode=maybe", "colour=yes", "sentences", "opencode=", "=yes", "Opencode=yes"])
def test_a_bad_answer_is_refused_in_one_line_before_anything_is_made(jworld, bad):
    w = jworld
    argv = [bare_code(), "--home", str(w.jh.root), "--person", TEAMMATE, "--answer", bad]
    done = w.command(argv, w.joiner_project)
    assert done.returncode == 1 and "--answer takes" in done.stderr and bad in done.stderr, (done.stdout, done.stderr)
    assert len(done.stderr.strip().splitlines()) == 1 and done.stdout == ""
    assert not w.jh.root.exists()
    ev = w.events(argv, w.joiner_project, "bad")
    assert ev.finish() == 1 and ev.names() == ["error"] and "--answer takes" in ev.lines()[-1]["text"], ev.lines()
    assert not w.jh.root.exists()


def test_a_join_with_no_project_never_offers(jworld):
    w = jworld
    w.make_owner()
    w.jh = start.Home(w.projectless())
    (w.joiner_project / ".opencode").mkdir()
    inv = w.invite()
    code = one_code(inv)
    ev = w.events([code, "--no-project", "--person", TEAMMATE], w.joiner_project, "noproject")
    ev.wait_event("waiting")
    owner_admits(w, inv)
    assert ev.finish() == 0, ev.out_path.read_text()
    assert ev.names() == ["key_id", "waiting", "admitted", "ready"], ev.lines()
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert saved["project"] is None and "opencode_hooks" not in saved
    stop(w, w.jh)


def test_offer_sentences_takes_an_answer_without_a_terminal_and_start_keeps_its_own_offer(tmp_path, monkeypatch):
    # start's own offer (no `answer`) is covered unchanged by tests/test_research_start.py:
    # test_start_asks_once_for_both_adds_both_and_a_second_run_asks_nothing and
    # test_without_a_terminal_it_asks_nothing_keeps_nothing_and_prints_the_note_sentence
    monkeypatch.setattr(start, "ask", lambda *_a: pytest.fail("asked although an answer was given"))
    state: dict = {}
    assert start.offer_sentences(tmp_path, state, answer="yes") is True
    assert all(item[1] in (tmp_path / "CLAUDE.md").read_text() for item in start.SENTENCES)
    assert [state[k] for k, *_ in start.SENTENCES] == ["added"] * len(start.SENTENCES)
    other = tmp_path / "other"
    other.mkdir()
    state = {}
    assert start.offer_sentences(other, state, answer="no") is True
    assert not (other / "CLAUDE.md").exists() and set(state.values()) == {"declined"}


# ---- one answer for each item: `sentences` is CLAUDE.md only, `sentences_agents` is AGENTS.md only ------

def test_with_an_agents_file_the_first_events_run_offers_all_three_up_front(jworld):
    w = jworld
    argv, first = joined_with_no_answers(w, agents=True)
    assert first.names() == ["key_id", "waiting", "admitted", "offer", "offer", "offer", "ready"], first.lines()
    opencode, sentences, agents = offers_of(first)
    assert [o["key"] for o in (opencode, sentences, agents)] == ["opencode", "sentences", "sentences_agents"]
    assert sentences["file"] == str(w.joiner_project / "CLAUDE.md")
    assert agents["file"] == str(w.joiner_project / "AGENTS.md") and agents["kind"] == "sentences"
    assert agents["sentences"] == [item[1] for item in start.SENTENCES]
    assert "only if the OpenCode plugin is written too" in agents["text"]
    assert wrote_of(first) == [] and (w.joiner_project / "AGENTS.md").read_text() == "# agents\n"
    stop(w, w.jh)


def test_sentences_yes_alone_writes_claude_md_only(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w, agents=True)
    again = w.events([*argv, "--answer", "opencode=yes", "--answer", "sentences=yes", "--answer", "sentences_agents=no"],
                     w.joiner_project, "claude-only")
    assert again.finish() == 0, again.out_path.read_text()
    assert offers_of(again) == [] and again.names()[-1] == "ready", again.lines()
    claude = (w.joiner_project / "CLAUDE.md").read_text()
    assert all(item[1] in claude for item in start.SENTENCES)
    assert (w.joiner_project / "AGENTS.md").read_text() == "# agents\n"
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert [saved[k] for k, *_ in start.SENTENCES] == ["added"] * len(start.SENTENCES)
    assert [saved[k + "_agents"] for k, *_ in start.SENTENCES] == ["declined"] * len(start.SENTENCES)
    assert [w_["files"] for w_ in wrote_of(again)] == [[str(w.joiner_project / PLUGIN)], [str(w.joiner_project / "CLAUDE.md")]]
    stop(w, w.jh)


def test_sentences_agents_yes_with_opencode_no_writes_nothing_to_agents_md(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w, agents=True)
    again = w.events([*argv, "--answer", "opencode=no", "--answer", "sentences=no", "--answer", "sentences_agents=yes"],
                     w.joiner_project, "ignored")
    assert again.finish() == 0, again.out_path.read_text()
    assert offers_of(again) == [] and wrote_of(again) == [], again.lines()
    assert (w.joiner_project / "AGENTS.md").read_text() == "# agents\n" and not (w.joiner_project / PLUGIN).exists()
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert not [k for k in saved if k.endswith("_agents")], saved   # nothing recorded for it
    stop(w, w.jh)


def test_all_three_yes_writes_each_file_and_a_wrote_event_names_each(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w, agents=True)
    again = w.events([*argv, "--answer", "opencode=yes", "--answer", "sentences=yes", "--answer", "sentences_agents=yes"],
                     w.joiner_project, "all")
    assert again.finish() == 0, again.out_path.read_text()
    assert again.names()[-1] == "ready" and again.names()[-4:-1] == ["wrote"] * 3, again.names()
    files = [e["files"] for e in wrote_of(again)]
    assert files == [[str(w.joiner_project / PLUGIN)], [str(w.joiner_project / "CLAUDE.md")], [str(w.joiner_project / "AGENTS.md")]]
    for e in wrote_of(again):
        assert e["files"][0] in e["text"] and "Commit" in e["text"] and "\n" not in e["text"]
    agents = (w.joiner_project / "AGENTS.md").read_text()
    assert all(item[1] in agents for item in start.SENTENCES)
    stop(w, w.jh)


def test_a_yes_for_sentences_agents_alone_is_kept_apart_from_the_opencode_offer(jworld):
    w = jworld
    argv, _first = joined_with_no_answers(w, agents=True)
    again = w.events([*argv, "--answer", "sentences_agents=yes"], w.joiner_project, "agents-alone")
    assert again.finish() == 0, again.out_path.read_text()
    assert [o["key"] for o in offers_of(again)] == ["opencode", "sentences"], again.lines()   # still to be answered
    assert (w.joiner_project / "AGENTS.md").read_text() == "# agents\n"
    stop(w, w.jh)


@pytest.mark.parametrize("given", ["sentences_agents=yes", "sentences_agents=no"])
def test_sentences_agents_is_a_good_answer_key(jworld, given):
    assert join.parse_answers([given]) == {"sentences_agents": given.split("=")[1]}


# ---- the review's two reproduction cases (the functions the app's two runs call) --------------------------

def project_with_opencode_and_agents(claude_has_sentences=False):
    proj = Path(tempfile.mkdtemp(prefix="proj-"))
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    (proj / ".opencode").mkdir()
    (proj / "AGENTS.md").write_text("# agents\n")
    if claude_has_sentences:
        (proj / "CLAUDE.md").write_text("\n\n".join(s[1] for s in start.SENTENCES) + "\n")
    return proj


def test_review_case_sentences_yes_never_writes_agents_md_the_app_did_not_show(home_is_a_temporary_folder):
    proj = project_with_opencode_and_agents()
    state, offers = {}, []
    join.join_opencode(proj, None, state, "emma", "solo", None, {}, offers)
    join.join_sentences(proj, state, {}, offers)
    assert [(o["key"], Path(o["file"]).name) for o in offers] == [
        ("opencode", "relate.ts"), ("sentences", "CLAUDE.md"), ("sentences_agents", "AGENTS.md")]
    state2 = {}
    answers = {"opencode": "yes", "sentences": "yes"}
    join.join_opencode(proj, None, state2, "emma", "solo", None, answers, [])
    join.join_sentences(proj, state2, answers, [])
    assert (proj / "AGENTS.md").read_text() == "# agents\n"
    assert "sentences_agents" not in state2 and not [k for k in state2 if k.endswith("_agents")]


def test_review_case_an_offer_that_first_appears_on_the_second_run_is_offered_up_front_now(home_is_a_temporary_folder):
    proj = project_with_opencode_and_agents(claude_has_sentences=True)
    state, offers = {}, []
    join.join_opencode(proj, None, state, "emma", "solo", None, {}, offers)
    join.join_sentences(proj, state, {}, offers)
    assert [o["key"] for o in offers] == ["opencode", "sentences_agents"]   # AGENTS.md's offer is in the first run
    state2, offers2 = {}, []
    answers = {"opencode": "yes", "sentences_agents": "no"}
    join.join_opencode(proj, None, state2, "emma", "solo", None, answers, offers2)
    join.join_sentences(proj, state2, answers, offers2)
    assert offers2 == []   # a run with an answer for every item it would ask offers nothing
