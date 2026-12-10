"""The overnight runner and Talk read the team's Rights record (docs/rights.md, docs/overnight.md, docs/talk.md).

Stand-in helpers and a stand-in model only: no model call, the Keychain never read. The record is signed through
the gatekeeper the way `tests/test_rights_statements.py` does it."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_hooks
import test_rights_hooks
import test_talk_whose
from gatekeeper import hooks, rights, talk
from gatekeeper.overnight import cards, merge, plan, prompt, runner as runner_mod
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import L, JONATHAN
from test_demo_statements import sign as sign_statement
from test_hooks import world as hooks_world  # noqa: F401  (the hooks' world, under its own name)
from test_rights_hooks import fake, prompt as prompt_hook, told  # noqa: F401
from test_rights_statements import R1, read, rights_text
from test_talk_records import world as talk_world  # noqa: F401
from test_talk_routes import Live, standin  # noqa: F401

REPO = Path(__file__).resolve().parent.parent
STARTER = json.loads((REPO / "kinds" / "rights-starter.json").read_text(encoding="utf-8"))
LINE_KEYS = [ln["key"] for ln in STARTER["lines"]]
PART = {"id": "choice-x", "title": "Reminders"}
VERSION = {"id": "version-1", "sentence": "A food bank app.", "signer": "the team"}


def helper_prompt(rights_in_force=None, **over):
    return prompt.helper_prompt({**PART, **over}, VERSION, "claude", None, None, rights=rights_in_force)


def person_block(text: str) -> list[str]:
    """The numbered lines under the 'belong to a person' sentence."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Some calls belong to a person")) + 1
    out = []
    for ln in lines[start:]:
        if not re.match(r"\d+\. ", ln):
            break
        out.append(ln)
    return out


def decide_block(text: str) -> list[str]:
    lines = text.splitlines()
    if prompt.MAY_DECIDE_SENTENCE not in lines:
        return []
    out = []
    for ln in lines[lines.index(prompt.MAY_DECIDE_SENTENCE) + 1:]:
        if not re.match(r"\d+\. ", ln):
            break
        out.append(ln)
    return out


def flipped(*keys, who="ai"):
    force = rights.starter_in_force()
    for k in keys:
        force["lines"][k]["who"] = who
    return force


# ---- no signed Rights: the starter's -------------------------------------------------------------

def test_the_runners_prompt_lists_the_starters_14_lines_in_order_with_no_may_decide_sentence():
    text = helper_prompt()
    assert person_block(text) == [f"{n}. {ln['words']}" for n, ln in enumerate(STARTER["lines"], 1)]
    assert prompt.MAY_DECIDE_SENTENCE not in text and decide_block(text) == []
    assert helper_prompt(rights.starter_in_force()) == text


def test_talks_list_is_the_14_lines_and_the_4_classes_with_the_starters_words_byte_for_byte():
    calls = talk.calls_from(None)
    assert [c["id"] for c in calls] == LINE_KEYS + ["class:publish", "class:send", "class:spend", "class:delete"]
    assert [c["words"] for c in calls[:14]] == [ln["words"] for ln in STARTER["lines"]]
    assert [c["words"] for c in calls[14:]] == [talk.CLASS_WORDS[k] for k in ("publish", "send", "spend", "delete")]
    assert talk.calls_from(rights.starter_in_force()) == calls
    system = talk.system_text(calls)
    assert all(f"\n- {c['id']}: {c['words']}\n" in system for c in calls)
    props = talk.schema_for(test_talk_whose.FACTS, test_talk_whose.STATE, offers={"calls": calls})["properties"]
    assert props["team_call"]["properties"]["class"]["enum"] == [c["id"] for c in calls] + [""]


def test_no_list_constant_is_left_in_src():
    hits = []
    for path in (REPO / "src").rglob("*.py"):
        for n, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "PERSON_LIST" in text or re.match(r"\s*TEAM_CALLS\b", text) or re.search(r"\bTALK\[.team_calls.\]", text):
                hits.append(f"{path.relative_to(REPO)}:{n}")
    assert hits == []
    contract = REPO / "src" / "gatekeeper" / "assistant_contract.json"
    assert "team_calls" not in json.loads(contract.read_text(encoding="utf-8"))["talk"]
    assert contract.read_bytes() == (REPO / "relay" / "src" / "contract.json").read_bytes()


# ---- a signed flip ---------------------------------------------------------------------------------

def test_a_signed_flip_of_taste_and_time_moves_them_in_the_prompt_and_out_of_talks_list(talk_world):
    laptop = talk_world.open(talk_world.laptop)
    assert sign_statement(talk_world, laptop, rights_text(who={"taste": "ai", "time": "ai"})).outcome == "accepted"
    force = read(laptop, rights.in_force)
    assert force["source"] == "signed" and force["id"] == R1
    text = helper_prompt(force)
    words = {k: STARTER["lines"][LINE_KEYS.index(k)]["words"] for k in ("taste", "time")}
    person = person_block(text)
    assert len(person) == 12 and not any(words["taste"] in ln or words["time"] in ln for ln in person)
    assert person[0] == f"1. {STARTER['lines'][0]['words']}"
    assert decide_block(text) == [f"1. {words['taste']}", f"2. {words['time']}"]
    assert "decide command" in prompt.MAY_DECIDE_SENTENCE and "one Decided line per choice" in prompt.MAY_DECIDE_SENTENCE
    # Talk
    calls = talk.calls_from(force)
    ids = [c["id"] for c in calls]
    assert "taste" not in ids and "time" not in ids and len(ids) == 16
    system = talk.system_text(calls)
    assert words["taste"] not in system and words["time"] not in system
    enum = talk.schema_for(test_talk_whose.FACTS, test_talk_whose.STATE, offers={"calls": calls})[
        "properties"]["team_call"]["properties"]["class"]["enum"]
    assert "taste" not in enum and "time" not in enum and "money" in enum
    # an action class flipped to ai leaves Talk's list too
    again = talk.calls_from({**force, "classes": {**force["classes"], "send": {**force["classes"]["send"], "who": "ai"}}})
    assert "class:send" not in [c["id"] for c in again]


def test_a_taste_question_is_not_a_team_call_when_taste_is_ai_and_its_decided_line_stands(talk_world):
    calls = talk.calls_from(flipped("taste", "time"))
    offers = {**test_talk_whose.OFFERS, "calls": calls}
    got = talk.validate_answer(test_talk_whose.raw(call=test_talk_whose.team("taste"), dec=test_talk_whose.decide()),
                               test_talk_whose.FACTS, test_talk_whose.STATE, "Which blue?", offers=offers)
    assert got["team_call"] is None
    assert got["decided"] is not None and got["decided"]["chose"] == "Answer in the box"
    on = talk.validate_answer(test_talk_whose.raw(call=test_talk_whose.team("taste")), test_talk_whose.FACTS,
                              test_talk_whose.STATE, "Which blue?",
                              offers={**test_talk_whose.OFFERS, "calls": talk.calls_from(None)})
    assert on["team_call"]["class"] == "taste" and on["team_call"]["label"].startswith("Taste")


def test_talk_decides_a_flipped_line_through_a_real_up_and_writes_its_decided_line(talk_world, ups, standin):  # noqa: F811
    laptop = talk_world.open(talk_world.laptop)
    assert sign_statement(talk_world, laptop, rights_text(who={"taste": "ai", "time": "ai"})).outcome == "accepted"
    laptop.close()
    test_talk_whose.started(talk_world, ups)
    forced = plan.read_rights(talk_world.laptop)
    assert forced["source"] == "signed" and forced["lines"]["taste"]["who"] == "ai"
    standin.reply = test_talk_whose.reply_with(call=test_talk_whose.team("taste"), dec=test_talk_whose.decide(
        "Use the blue one", "It is the nearer shade", ["f1"]))
    page = Live(talk_world.laptop)
    try:
        got = page.ask("Which blue for the button?")
        assert got["status"] == "ready", got
        assert got["team_call"] is None
        assert got["decided"]["chose"] == "Use the blue one" and got["decided"]["line"].startswith("Recorded the choice")
        assert [r["chose"] for r in test_talk_whose.decided_rows(talk_world)] == ["Use the blue one"]
        sent = standin.seen[-1][2]
        assert "taste" not in sent["output_config"]["format"]["schema"]["properties"]["team_call"][
            "properties"]["class"]["enum"]
        assert "- taste:" not in sent["system"] and "- money:" in sent["system"]
    finally:
        page.stop()


def test_a_stand_in_helper_hears_that_taste_and_time_went_to_ai(hooks_world, ups, fake):  # noqa: F811
    test_hooks.started(hooks_world, ups)
    assert "rights changed" not in told(prompt_hook(hooks_world, "a"))

    def now():
        force = rights.starter_in_force()
        force["lines"]["taste"]["who"] = force["lines"]["time"]["who"] = "ai"
        return force
    fake.rights = now
    assert "The team's rights changed: taste: person to ai; time: person to ai" in told(prompt_hook(hooks_world, "b"))


def test_a_stand_in_helper_hears_a_signed_flip_from_the_running_up_at_its_next_step(hooks_world, ups, monkeypatch):  # noqa: F811
    """End to end: the Rights is signed through the running `up`, whose `rights` answer the hook reads (no made-up answer)."""
    monkeypatch.setattr(hooks, "RIGHTS_KEEP", 0)   # the rights are read at every moment here
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    up, _ = test_hooks.started(hooks_world, ups)
    assert "rights changed" not in told(test_rights_hooks.post(hooks_world))   # the helper looked: the starter
    text = rights_text(who={"taste": "ai", "time": "ai"})
    answer = up.call({"op": "person_statement", "person": JONATHAN, "statement": text,
                      "assertion": hooks_world.sign(text), "credential": hooks_world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    wait_for(lambda: up.call({"op": "rights", "agent": "agent-laptop-x"})["rights"]["source"] == "signed",
             "the running up to read the signed Rights")
    heard = told(test_rights_hooks.post(hooks_world))   # the step after a tool call, not a prompt
    assert "The team's rights changed: taste: person to ai; time: person to ai" in heard
    assert "rights changed" not in told(test_rights_hooks.post(hooks_world))   # once


# ---- an unsigned flip changes nothing ----------------------------------------------------------------

def test_a_helpers_slip_cannot_flip_a_line_and_the_prompt_and_talk_stay_the_starters(talk_world):
    laptop = talk_world.open(talk_world.laptop)
    text = rights_text(who={"taste": "ai"}, person=L)
    out = laptop.submit_person_statement(L, text, talk_world.sign(text), talk_world.credential())
    assert out.outcome == "refused" and out.headline == "a helper cannot sign the team's rights", out
    force = read(laptop, rights.in_force)
    assert force["source"] == "starter"
    assert person_block(helper_prompt(force)) == [f"{n}. {ln['words']}" for n, ln in enumerate(STARTER["lines"], 1)]
    assert talk.calls_from(force) == talk.calls_from(None)


# ---- the cards ---------------------------------------------------------------------------------------

REFUSED = [("git reset --hard HEAD~1", "smaller"), ("git push origin main", "public"), ("gh pr create", "public"),
           ("slack-notify now", "public"), ("aws s3 mb s3://x", "money"), ("terraform apply", "money"),
           ("ssh-keygen -t ed25519", "signin"), ("sudo make install", "signin")]


@pytest.mark.parametrize("command,key", REFUSED)
def test_why_for_gives_the_records_words_for_each_patterns_line(command, key):
    starter_words = STARTER["lines"][LINE_KEYS.index(key)]["words"]
    assert cards.why_for(command) == starter_words
    other = rights.starter_in_force()
    other["lines"][key] = {**other["lines"][key], "words": "The record's own words for this line."}
    assert cards.why_for(command, other) == "The record's own words for this line."
    assert cards.why_for("ls -la") == cards.NOT_ALLOWED
    assert not re.match(r"\d+\. ", cards.why_for(command))


def test_a_refused_call_is_a_card_whatever_the_lines_who():
    card = cards._refused_card(PART, 1, "git push origin main", "", None, rights=flipped("public"))
    assert card["why_person"] == STARTER["lines"][LINE_KEYS.index("public")]["words"]
    assert isinstance(card["why_person"], str)


def test_the_merge_names_the_signin_line_and_gives_the_starters_words():
    assert merge._person_line("signin") == STARTER["lines"][LINE_KEYS.index("signin")]["words"]


def test_the_runner_reads_the_record_from_a_copy_and_falls_back_to_the_starter(tmp_path):
    assert plan.read_rights(tmp_path / "no-such-copy") == rights.starter_in_force()


def test_the_summary_reads_the_record_the_run_read_and_falls_back_to_todays(tmp_path):
    run_root = tmp_path / "run"
    run_root.mkdir()
    nowhere = tmp_path / "no-such-copy"
    assert plan.saved_rights(run_root, nowhere) == rights.starter_in_force()   # nothing saved: today's record
    read = flipped("public")
    read["lines"]["public"] = {**read["lines"]["public"], "words": "What the run read."}
    fake_run = SimpleNamespace(kit=SimpleNamespace(copy=nowhere), run=SimpleNamespace(root=run_root), rights=None)
    got = runner_mod.Night.read_rights(fake_run)   # the runner saves what it reads where it reads the plan
    assert got == rights.starter_in_force() and plan.saved_rights(run_root, nowhere) == got
    plan.save_rights(run_root, read)
    assert plan.saved_rights(run_root, nowhere) == read   # the saved record, not today's
    (run_root / plan.RIGHTS_FILE).write_text("not json", encoding="utf-8")
    assert plan.saved_rights(run_root, nowhere) == rights.starter_in_force()
