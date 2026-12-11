"""Try it yourself, the page side (`web/try.js`, docs/web-page.md): the sample story in `tests/fixtures/` is in the
contract's format, its steps run in the in-browser database in node, and the logic of `try.js` (which words are the
decision, what is left out, which answers are in force, the stand-in key's fingerprint) is what the docs say. They
skip where there is no `node`, as `tests/test_web_answers.py` does. The whole page, in a browser, is checked by hand
against this sample (it is never committed as `web/sessions/try/story.json`: the recorder writes that file)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests" / "fixtures" / "web_story_sample.json"
CHECK_JS = ROOT / "tests" / "js" / "web_try.test.mjs"
TRY_JS = ROOT / "web" / "try.js"
NODE = shutil.which("node")


@pytest.fixture(scope="module")
def story():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def test_the_sample_is_in_the_contracts_format(story):
    assert story["format"] == 1 and story["kind"] == "story" and story["name"] == "try"
    assert "test fixture" in story["note"]
    for key in ("copy", "person", "kinds", "first_at", "last_at", "steps", "start", "switches", "answers", "beats", "queries", "held"):
        assert key in story
    assert story["switches"] == {"talk": True}
    assert [b["does"] for b in story["beats"]] == ["ask", "confirm", "tap"]
    for s in story["steps"]:
        assert {"n", "at", "origin", "outcome", "what", "entry", "statements"} <= set(s)
    ask, confirm, tap = story["beats"]
    last = story["steps"][-1]["n"]
    assert story["start"] <= ask["run"] <= ask["play"] <= confirm["run"] <= confirm["play"] <= last
    for b in story["beats"]:
        assert {"id", "does", "run", "play", "answers", "says"} <= set(b)
    assert ask["pick"] and ask["asked"] and confirm["draft"] and confirm["statement"] and confirm["shows"]
    assert tap["message"] and tap["choices"]
    for c in tap["choices"]:
        assert {"button", "label", "steps", "run", "play", "answers", "says"} <= set(c)
        numbers = [s["n"] for s in c["steps"]]
        assert numbers == list(range(last + 1, last + 1 + len(numbers)))   # numbered on from the trunk's last step
        assert all(last <= c[k] <= last + len(numbers) for k in ("run", "play"))
        if c["steps"]:
            assert c["heard"]["step"] <= c["play"] and c["heard"]["helper"] and c["heard"]["at"]
    for h in story["held"]:
        assert {"text", "source", "where"} <= set(h)
    for q in story["queries"]:
        assert q["label"] and q["text"]


def test_try_js_holds_no_line_of_its_own_back():
    # the sample story (tests/fixtures) keeps a held line on purpose, to test the blanking; the real story's empty
    # `held` is checked in tests/test_web_story.py
    assert "const HINT" not in TRY_JS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def js():
    if NODE is None:
        pytest.skip("node is not on the PATH")
    proc = subprocess.run([NODE, str(CHECK_JS), str(SAMPLE)], capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_typed_words_are_the_decision_only_when_they_equal_the_pick_in_case_and_punctuation(js):
    d = js["decision"]
    assert d["pick"] and d["case"] and d["spaces"]
    assert not d["empty"] and not d["noPick"]
    assert d["opposite"] == [False] * 6   # "Keep the keyboard row; no pairing.", "No pairing.", "Who takes Keyboard row?", the opposite decision, half of it, the pick plus a word


def test_links_to_missing_screens_and_replies_with_no_recording_are_left_out(js):
    # no #/research, #/demo or #/demo/... link and no "Go on", "Later" or "Not yet"; the recorded choice and another open link stay
    assert js["goLater"] == [[], ["helper:a", "open"]]   # the same ids on another message (the opening one's "Not yet") are gone too


def test_a_route_that_throws_is_answered_500_and_logged_and_fetch_goes_on(js):
    shim = js["shim"]
    for path in ("/api/boom", "/api/later"):
        assert shim["answers"][path]["status"] == 500
        assert shim["answers"][path]["body"] == {"ok": False, "reason": "The page could not work out this answer."}
    assert shim["answers"]["/api/fine"] == {"status": 200, "body": {"ok": True}}
    assert len(shim["logged"]) == 2 and "boom" in shim["logged"][0]
    assert shim["realFetch"] == "real"


def test_a_held_line_is_left_out_and_nothing_is_put_in_its_place(js):
    c = js["clean"]
    assert c["ids"] == ["b"]            # a message that was only a held line is gone
    assert c["note"] == "" and c["edit"] == ""
    assert c["buttons"] == ["Keep"] and c["rests"] == ["Line"]
    assert c["original"] and not c["anyHit"]
    assert c["hitsText"] and not c["hitsEmpty"]


def test_the_answers_in_force_follow_the_beats_done(js):
    a = js["answers"]
    assert a["start"] == ["GET /api/talk", "GET /api/talk/chat"]
    assert (a["startMessages"], a["afterAsk"], a["afterConfirm"], a["afterTap"]) == (0, 3, 5, 5)


def test_the_fingerprint_is_six_bytes_in_groups_of_two(js):
    assert js["fingerprint"] == "a1b2 c3d4 e5f6"


def test_a_signature_is_shown_as_its_first_eight_bytes(js):
    assert js["signature"] == "0102 0304 0506 0708"


def test_a_message_finds_its_row_past_a_row_the_chat_added(js):
    assert dict(js["rows"]) == {"m1": 0, "m2": 2, "m3": 3}


def test_each_choice_plays_in_the_database_and_the_helper_hears(js, story):
    assert len(js["plays"]) == len(story["beats"][2]["choices"])
    for p in js["plays"]:
        assert p["afterConfirm"] == p["atStart"] + 1      # the confirm beat makes the new version
        if p["heardAt"]:
            assert p["position"] == p["heardAt"]["step"]
            assert p["heard"] == [{"helper": p["heardAt"]["helper"], "at": p["heardAt"]["at"]}]
            assert p["queries"] == [1, 1]
        else:
            assert p["heard"] == []


def test_one_confirm_click_signs_the_statement_then_each_also_statement_and_the_card_lists_them(js, story):
    confirm = story["beats"][1]
    assert confirm["also"] and all(a["statement"] and a["shows"] for a in confirm["also"])
    assert js["statements"]["sample"] == {"signs": [confirm["statement"]] + [a["statement"] for a in confirm["also"]],
                                          "alsoShows": [a["shows"] for a in confirm["also"]],
                                          "alsoText": [a["statement"] for a in confirm["also"]]}
    assert js["statements"]["none"] == {"signs": ["s"], "alsoShows": [], "alsoText": []}   # a story with no `also` shows no extra block


def test_the_overrule_sentence_plays_its_choice_and_anything_else_plays_nothing(js, story):
    o = js["overrule"]
    assert o["said"] == ["give Keyboard row to emma-claude", "give Keyboard row to matthew-codex-1"]
    assert o["firstButton"] and o["secondTyped"]      # exact, and typed by hand in another case with other punctuation
    assert o["other"] == [True] * 5                   # empty, another part, the old question, the opening decision, half of the sentence
    assert o["noSaid"]                                # a story with no `said` plays nothing from the talk box


def test_the_last_step_after_the_overrule_is_open_queries(js):
    o = js["overrule"]
    assert o["panelAtOverrule"] == ["done", "done", "done", "now", "next"]
    assert o["panelAfterOverrule"] == ["done", "done", "done", "done", "now"]    # step 5, Open Queries, is next to do
    assert o["panelAfterQueries"] == "done"


def test_the_real_story_offers_an_overrule_sentence_for_each_choice_and_the_panel_words_are_marked():
    real = json.loads((ROOT / "web" / "sessions" / "try" / "story.json").read_text(encoding="utf-8"))
    tap = real["beats"][2]
    assert tap["choices"] and all(c["said"] and "POST /api/talk" in c["answers"] for c in tap["choices"])
    source = TRY_JS.read_text(encoding="utf-8")
    for needle in ("Change who takes Keyboard row", "Fill it in", "const OFF_OVERRULE"):
        line = [l for l in source.splitlines() if needle in l][0]
        assert "// stand-in words (picks page)" in line
