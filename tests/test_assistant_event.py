"""The Notes assistant's event suggestion (src/gatekeeper/assistant.py `suggest_event`, docs/assistant.md):
one pasted page in, only spans of the page out, against a stand-in for Anthropic on 127.0.0.1.

No real call to Anthropic is ever made: the key is a made-up value and every address is a stand-in
in this process. The good answer comes from tools/screen-stills/standin_anthropic.py's own event answer.
"""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gatekeeper import assistant, eventtext
from gatekeeper.assistant import EventBusy, SuggestionError

ROOT = Path(__file__).resolve().parent.parent
RULES = (ROOT / "demo" / "event" / "relate-rules-2026-11-27.txt").read_text(encoding="utf-8")
FAKE_KEY = "sk-ant-test-0123456789-not-a-real-key"

_spec = importlib.util.spec_from_file_location(
    "standin_anthropic", ROOT / "tools" / "screen-stills" / "standin_anthropic.py")
standin_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(standin_mod)


class StandIn:
    """POST /v1/messages. `answer` is a function of the pasted page that gives the model's JSON; `seen`
    keeps every request (headers, JSON body); `hold` stops it answering until set."""

    def __init__(self):
        self.answer = standin_mod.event_suggestion
        self.seen = []
        self.hold = threading.Event()
        self.hold.set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append(({k.lower(): v for k, v in self.headers.items()}, body))
                outer.hold.wait(30)
                text = body["messages"][0]["content"]
                pasted = text.split("<pasted>\n", 1)[1].rsplit("\n</pasted>", 1)[0]
                raw = json.dumps({"stop_reason": "end_turn", "content": [
                    {"type": "text", "text": json.dumps(outer.answer(pasted))}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/messages"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.hold.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stand(monkeypatch):
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    monkeypatch.delenv("RELATE_RELAY_URL", raising=False)
    yield s
    s.close()


def with_change(**edit):
    """The stand-in's good answer with one thing changed."""
    def answer(pasted):
        a = standin_mod.event_suggestion(pasted)
        for path, value in edit.items():
            node = a
            *steps, last = path.split(".")
            for step in steps:
                node = node[int(step)] if isinstance(node, list) else node[step]
            node[int(last) if isinstance(node, list) else last] = value
        return a
    return answer


def saved(tmp_path):
    return sorted((tmp_path / "suggestions").glob("suggestion-*.json"))


# ---- a good suggestion ------------------------------------------------------------------------

def test_a_good_suggestion_from_the_saved_rules_page_passes_whole(stand, tmp_path):
    rec = assistant.suggest_event(tmp_path, RULES, person="jonathan")
    assert rec["status"] == "ready", rec
    s = rec["suggestion"]
    assert s["left_out"] == []
    assert s["name"] == "Relate by Neo4j Hackathon"
    assert s["deadline"] == {"words": "Dec 11, 2026 @ 6:00pm PST", "utc": "2026-12-12T02:00:00Z"}
    assert [(l["name"], l["points"]) for l in s["scoring"]] == [
        ("Relate and connected context", "30"), ("Functionality and completeness", "25"),
        ("Usefulness", "20"), ("Documentation and reproducibility", "15"), ("Creativity", "10")]
    assert [i["words"] for i in s["items"]][0] == "A project title and description of what it does and why it is useful."
    assert len(s["items"]) == 5
    for l in s["scoring"]:
        assert eventtext.found(RULES, l["sentence"]) and eventtext.found(l["sentence"], l["name"])
        assert int(l["points"]) in eventtext.points_in(l["sentence"])
    for i in s["items"]:
        assert eventtext.found(RULES, i["words"])


def test_the_request_is_the_contracts_and_uses_the_persons_key(stand, tmp_path):
    assistant.suggest_event(tmp_path, RULES)
    (headers, body), = stand.seen
    assert headers["x-api-key"] == FAKE_KEY and headers["anthropic-version"] == assistant.CONTRACT["anthropic_version"]
    assert body["model"] == assistant.CONTRACT["model"] == "claude-opus-5-5"
    assert body["system"] == assistant.CONTRACT["event"]["system"]
    assert body["output_config"]["format"]["schema"] == assistant.CONTRACT["event"]["answer_shape"]
    (msg,) = body["messages"]
    assert RULES.strip() in msg["content"] and "The product now" not in msg["content"]


def test_it_needs_no_idea_version_or_part_and_saves_the_paste_and_the_suggestion(stand, tmp_path):
    rec = assistant.suggest_event(tmp_path, "  " + RULES + "\n\n", person="jonathan")
    (path,) = saved(tmp_path)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == rec and path.stem == rec["id"]
    assert on_disk["pasted"] == RULES.strip() and on_disk["pasted_sha256"] == eventtext.sha256_text(RULES.strip())
    assert on_disk["person"] == "jonathan" and on_disk["kind"] == "event" and on_disk["source"] == "key"
    assert on_disk["status"] == "ready" and on_disk["suggestion"]["scoring"]
    assert "version" not in on_disk and "state" not in on_disk
    assert FAKE_KEY not in path.read_text(encoding="utf-8")
    assert not list((tmp_path / "suggestions").glob(".*.tmp"))


# ---- what is left out -------------------------------------------------------------------------

def test_a_retyped_line_is_left_out_and_named(stand, tmp_path):
    stand.answer = with_change(**{"scoring.1.sentence": "Functionality and completeness (25 points): how much works.",
                                  "items.0.words": "A project title and a description."})
    s = assistant.suggest_event(tmp_path, RULES)["suggestion"]
    assert [l["points"] for l in s["scoring"]] == ["30", "20", "15", "10"]
    assert len(s["items"]) == 4
    reasons = {l["what"]: l["reason"] for l in s["left_out"]}
    assert reasons["scoring line 2"] == "the sentence is not in the pasted page"
    assert reasons["required item 1"] == "it is not in the pasted page"
    assert [l["words"] for l in s["left_out"]][1] == "A project title and a description."


def test_a_name_outside_its_sentence_is_left_out_and_named(stand, tmp_path):
    stand.answer = with_change(**{"scoring.2.name": "Helpfulness"})
    s = assistant.suggest_event(tmp_path, RULES)["suggestion"]
    assert [l["name"] for l in s["scoring"]] == [
        "Relate and connected context", "Functionality and completeness",
        "Documentation and reproducibility", "Creativity"]
    (gone,) = s["left_out"]
    assert gone["what"] == "scoring line 3" and gone["reason"] == "the name is not inside its sentence"
    assert gone["words"].startswith("Usefulness (20 points)")


def test_points_not_in_the_sentence_are_left_out_and_named(stand, tmp_path):
    stand.answer = with_change(**{"scoring.0.points": "35", "scoring.3.points": "fifteen"})
    s = assistant.suggest_event(tmp_path, RULES)["suggestion"]
    assert [l["points"] for l in s["scoring"]] == ["25", "20", "10"]
    reasons = {l["what"]: l["reason"] for l in s["left_out"]}
    assert reasons == {"scoring line 1": "the points are not a number in its sentence",
                       "scoring line 4": "the points are not digits"}


def test_a_name_with_a_bar_or_a_line_break_is_left_out(stand, tmp_path):
    stand.answer = with_change(**{"scoring.4.name": "Creativity (10 points): How fresh the project idea or\nits use",
                                  "scoring.2.name": "Use|fulness"})
    s = assistant.suggest_event(tmp_path, RULES)["suggestion"]
    assert [l["points"] for l in s["scoring"]] == ["30", "25", "15"]
    assert {l["reason"] for l in s["left_out"]} == {"a name is one line with no | in it"}


def test_a_deadline_or_name_not_on_the_page_is_left_out_and_a_deadline_it_cannot_read_has_no_time(stand, tmp_path):
    stand.answer = with_change(deadline_words="Dec 12, 2026 @ 6:00pm PST", name="Relate Hackathon")
    s = assistant.suggest_event(tmp_path, RULES)["suggestion"]
    assert s["deadline"] is None and s["name"] == ""
    assert {l["what"] for l in s["left_out"]} == {"the deadline", "the event's name"}
    page = "Hackathon X\nDeadline: December 11 at 9:00pm EST\n"
    stand.answer = lambda pasted: {"name": "Hackathon X", "deadline_words": "December 11 at 9:00pm EST",
                                   "scoring": [], "items": []}
    s = assistant.suggest_event(tmp_path, page)["suggestion"]
    assert s["deadline"] == {"words": "December 11 at 9:00pm EST", "utc": None} and s["left_out"] == []


def test_a_checklist_box_is_dropped_from_an_item_and_a_repeat_is_left_out(stand, tmp_path):
    page = "SUBMISSION CHECKLIST\n☐  Demo video, 1-2 minutes.\n☐  Public repo.\n"
    stand.answer = lambda pasted: {"name": "", "deadline_words": "", "scoring": [], "items": [
        {"words": "☐  Demo video, 1-2 minutes."}, {"words": "Demo video, 1-2 minutes."},
        {"words": "Public repo."}]}
    s = assistant.suggest_event(tmp_path, page)["suggestion"]
    assert [i["words"] for i in s["items"]] == ["Demo video, 1-2 minutes.", "Public repo."]
    assert [l["reason"] for l in s["left_out"]] == ["it is listed twice"]


def test_more_than_the_limits_are_left_out_and_named(stand, tmp_path):
    lines = [f"Item {n} (5 points): words {n}." for n in range(35)]
    page = "\n".join(lines)
    stand.answer = lambda pasted: {"name": "", "deadline_words": "", "items": [{"words": l} for l in lines],
                                   "scoring": [{"sentence": l, "name": f"Item {n}", "points": "5"}
                                               for n, l in enumerate(lines)]}
    s = assistant.suggest_event(tmp_path, page)["suggestion"]
    assert len(s["scoring"]) == 30 and len(s["items"]) == 30 and len(s["left_out"]) == 10
    assert all("more than 30" in l["reason"] for l in s["left_out"])


def test_a_wrong_shape_fails_the_whole_suggestion_with_one_plain_line(stand, tmp_path):
    stand.answer = lambda pasted: {"name": "x"}
    rec = assistant.suggest_event(tmp_path, RULES)
    assert rec["status"] == "failed" and "suggestion" not in rec
    assert rec["reason"].startswith("The assistant's answer could not be used:") and "\n" not in rec["reason"]
    assert json.loads(saved(tmp_path)[0].read_text(encoding="utf-8"))["status"] == "failed"


# ---- refused before anything is sent or saved -------------------------------------------------

def test_an_over_long_paste_is_refused_with_one_plain_line(stand, tmp_path):
    with pytest.raises(SuggestionError) as e:
        assistant.suggest_event(tmp_path, "x" * 60001)
    assert str(e.value) == "The pasted page is longer than 60,000 characters."
    assert stand.seen == [] and saved(tmp_path) == []
    assistant.suggest_event(tmp_path, "x" * 60000)  # exactly the limit goes
    assert len(stand.seen) == 1


def test_the_saved_rules_page_is_over_the_change_paths_limit_and_under_this_ones():
    assert assistant.LIMITS["pasted_max_chars"] < len(RULES) <= eventtext.PASTE_MAX


def test_an_empty_or_broken_paste_is_refused(stand, tmp_path):
    for bad, line in [("  \n ", "There is nothing pasted to read."),
                      ("a\ud83d", "The pasted text holds a broken character.")]:
        with pytest.raises(SuggestionError) as e:
            assistant.suggest_event(tmp_path, bad)
        assert str(e.value) == line
    assert stand.seen == [] and saved(tmp_path) == []


def test_with_only_the_relay_set_it_says_it_needs_your_key(monkeypatch, stand, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("RELATE_RELAY_URL", "http://127.0.0.1:9")
    assert assistant.source() == "relay"
    with pytest.raises(SuggestionError) as e:
        assistant.suggest_event(tmp_path, RULES)
    assert "needs Claude Code on this laptop" in str(e.value) and "\n" not in str(e.value)
    assert stand.seen == [] and saved(tmp_path) == []


def test_with_nothing_set_it_says_it_uses_claude_code_on_this_laptop(monkeypatch, stand, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(SuggestionError) as e:
        assistant.suggest_event(tmp_path, RULES)
    assert "needs Claude Code on this laptop" in str(e.value)
    assert saved(tmp_path) == []


def test_only_three_are_written_at_once(stand, tmp_path):
    stand.hold.clear()
    done = []
    threads = [threading.Thread(target=lambda: done.append(assistant.suggest_event(tmp_path, RULES)))
               for _ in range(3)]
    for t in threads:
        t.start()
    for _ in range(300):
        if len(stand.seen) == 3:
            break
        threading.Event().wait(0.05)
    assert len(stand.seen) == 3
    with pytest.raises(EventBusy):
        assistant.suggest_event(tmp_path, RULES)
    writing = [json.loads(p.read_text(encoding="utf-8"))["status"] for p in saved(tmp_path)]
    assert writing == ["writing"] * 3
    stand.hold.set()
    for t in threads:
        t.join(30)
    assert [r["status"] for r in done] == ["ready"] * 3
    assistant.suggest_event(tmp_path, RULES)  # room again


def test_a_key_in_the_models_answer_is_never_saved(stand, tmp_path):
    stand.answer = lambda pasted: {"name": FAKE_KEY, "deadline_words": "", "scoring": [], "items": []}
    rec = assistant.suggest_event(tmp_path, "Event page")
    assert rec["status"] == "failed"
    assert all(FAKE_KEY not in p.read_text(encoding="utf-8") for p in saved(tmp_path))


def test_the_event_section_of_the_contract_and_its_relay_copy():
    ev = assistant.CONTRACT["event"]
    assert set(ev["answer_shape"]["properties"]) == {"name", "deadline_words", "scoring", "items"}
    assert "{{pasted}}" in ev["user_template"] and "<pasted>" in ev["user_template"]
    assert (ROOT / "relay" / "src" / "contract.json").read_bytes() == \
        (ROOT / "src" / "gatekeeper" / "assistant_contract.json").read_bytes()
    assert "claude-opus" not in json.dumps(ev)  # the model stays named once, at the top of the contract


def test_begin_saves_a_writing_record_and_counts_it_until_finish_ends(stand, tmp_path):
    stand.hold.clear()
    rec = assistant.begin_event(tmp_path, "  " + RULES + "\n", person="jonathan")
    assert rec["status"] == "writing" and rec["kind"] == "event" and assistant.event_running(rec["id"])
    assert stand.seen == []   # begin asks no one
    assert [json.loads(f.read_text())["status"] for f in saved(tmp_path)] == ["writing"]
    done = []
    t = threading.Thread(target=lambda: done.append(assistant.finish_event(tmp_path, rec)))
    t.start()
    assert assistant.event_running(rec["id"])
    stand.hold.set()
    t.join(10)
    assert done[0]["status"] == "ready" and not assistant.event_running(rec["id"])
    assert [json.loads(f.read_text())["status"] for f in saved(tmp_path)] == ["ready"]
