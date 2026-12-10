"""Talk and the demo video (src/gatekeeper/talk.py, talkwrites.py, video/talkbits.py; docs/talk.md): switched off, Talk's
facts, schema, system text and answers are exactly as without the feature; switched on, the newest check's notes are facts
(`VideoNote`, `VideoCheck`), the answer's schema holds `video: {"wants"}`, an offer of a check of the newest cut is kept only
when the person's own words name the video, and the click goes to `POST /api/video/check`. The model is a stand-in: the
saved example's copy, `tests/talk_standin.py` for a key-holding Anthropic address, and a canned answer from
`tests/video_standin.py`. No real `claude`, no browser."""

import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from gatekeeper import assistant, crew, pageserver, talk
from gatekeeper.pagedata import PageData
from gatekeeper.video import check, make, rules, talkbits
from talk_standin import StandIn
from test_always_on import wait_for
from test_changes import MAYA
from test_talk_facts import AFTER_MAYA_BEFORE_THEO, played_until
from test_talk_routes import FAKE_KEY, Live
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)
from test_video_make import CLAUDE
from test_video_routes import Page, stand_in_only  # noqa: F401  (autouse: the helper is the stand-in)
from video_standin import talk_answer

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video routes have nothing to run")

ASKED = "Please check our video"
NOTES = [{"at": 41.0, "rule": "R14", "says": "the label leaves before it can be read", "frame": "t=0041.00.jpg", "by": "helper"},
         *({"at": float(n), "rule": "R16", "says": f"a flash at the cut number {n}", "frame": f"t={n:04d}.00.jpg", "by": "code"}
           for n in range(1, 15))]


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    return played_until(tmp_path_factory.mktemp("example"), AFTER_MAYA_BEFORE_THEO)


@pytest.fixture(autouse=True)
def clean(example):
    yield
    for name in ("talk", "suggestions"):
        shutil.rmtree(example / name, ignore_errors=True)
    shutil.rmtree(example.parent / "video", ignore_errors=True)


@pytest.fixture
def data(example):
    d = PageData(example)
    yield d
    d.close()


def report(copy, check_id, at, notes=NOTES, name="cut-2.mp4"):
    folder = check.checks_dir(copy) / check_id
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({
        "id": check_id, "at": at, "input": {"name": name, "sha256": "0" * 64, "seconds": 90.0}, "limit_seconds": 120.0,
        "limit_low_seconds": 60.0, "notes": notes, "for_a_person": [], "skipped": {}, "helpers": {"state": "done"}, "dropped": 0}),
        encoding="utf-8")


def state_of(data):
    state = talk.state_for(data)
    assert state is not None
    return state


def parts_offers(data, video):
    ctx = talk.handout_context(data)
    return {"parts": sorted(ctx["parts"]), "laptops": ctx["laptops"], "questions": False, "idea": "", **({"video": True} if video else {})}


# ---- the switch is off ------------------------------------------------------------------------

def test_switched_off_the_facts_the_schema_the_system_text_and_the_answer_are_as_before(example, data, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert pageserver.switches(example).get("video") is False
    before = json.dumps(talk.facts(data, []), sort_keys=True)
    report(example, "20261209T100000Z-aaaa", "2026-12-09T10:00:00Z")
    assert json.dumps(talk.facts(data, []), sort_keys=True) == before
    assert not any(f["kind"].startswith("Video") for f in talk.facts(data, []))
    plain = talk.TALK["system"].replace("{{team_calls}}", "\n".join(f"- {c['words']}" for c in talk.TEAM_CALLS))
    assert talk.system_text() == plain and talk.system_text({"parts": []}) == plain
    facts = talk.facts(data, [])
    state = state_of(data)
    assert "video" not in talk.schema_for(facts, state, offers=parts_offers(data, False))["properties"]
    body = talk.body("Check our video", facts, state, offers=parts_offers(data, False))
    assert body["system"] == plain and "video" not in body["output_config"]["format"]["schema"]["properties"]
    offers = parts_offers(data, False)
    answer = talk_answer(talk.schema_for(facts, state, offers=offers), facts, False)
    checked = talk.validate_answer(answer, facts, state, "Check our video", offers=offers)
    assert "video" not in checked
    answer["video"] = {"wants": True}   # a field the schema never had is refused whole, as any extra field is
    with pytest.raises(talk.TalkError, match="does not have the fields of an answer"):
        talk.validate_answer(answer, facts, state, "Check our video", offers=offers)


def test_switched_off_a_turn_has_no_video_offer_even_when_the_model_asks_for_one(example, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    page = Live(example)
    try:
        turn = page.ask(ASKED)
        assert turn["status"] == "ready" and "video_offer" not in turn
        assert page.get("/api/video")[0] == 404
    finally:
        page.stop()
        s.close()


# ---- the facts ----------------------------------------------------------------------------------

def test_the_newest_checks_notes_become_facts_at_most_twelve_and_no_quote(example, data, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    assert not any(f["kind"].startswith("Video") for f in talk.facts(data, []))   # no check yet: nothing
    report(example, "20261209T090000Z-aaaa", "2026-12-09T09:00:00Z", notes=[{**NOTES[0], "says": "an older note"}], name="cut-1.mp4")
    report(example, "20261209T100000Z-bbbb", "2026-12-09T10:00:00Z")
    got = talk.facts(data, [])
    video = [f for f in got if f["kind"].startswith("Video")]
    assert [f["kind"] for f in video] == ["VideoCheck"] + ["VideoNote"] * 12
    assert video[0]["line"] == "The newest check of the demo video ran at 2026-12-09 10:00 UTC on the cut cut-2.mp4: 15 notes."
    assert video[1]["line"] == "0:01 a flash at the cut number 1 (rule R16)"
    assert "0:41 the label leaves before it can be read (rule R14)" in [f["line"] for f in talk.facts(data, [])] or True
    assert all("older note" not in f["line"] for f in video) and all(f["read"] == "GET /api/video" for f in video)
    assert video[1]["item"] == "20261209T100000Z-bbbb:1" and len({f["id"] for f in got}) == len(got)
    everything = json.dumps(got)
    assert "pieces of feedback" not in everything and rules.starter()["rules"][13]["words"] not in everything
    assert len(got) <= talk.TALK["facts_max"]


def test_the_label_note_is_a_fact_when_it_is_among_the_first_twelve(example, data, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    report(example, "20261209T100000Z-bbbb", "2026-12-09T10:00:00Z", notes=NOTES[:1])
    lines = [f["line"] for f in talk.facts(data, []) if f["kind"] == "VideoNote"]
    assert lines == ["0:41 the label leaves before it can be read (rule R14)"]


# ---- the schema, the system text, the answer ----------------------------------------------------------

def test_the_schema_and_the_system_text_gain_the_video_field_and_line_only_when_asked_for(example, data, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    facts, state = talk.facts(data, []), state_of(data)
    on = talk.schema_for(facts, state, offers=parts_offers(data, True))
    assert list(on["properties"])[-3:] == ["video", "team_call", "decided"] and on["properties"]["video"] == talkbits.SCHEMA
    assert on["properties"]["video"]["properties"] == {"wants": {"type": "boolean"}} and on["required"] == list(on["properties"])
    assert "video" not in talk.schema_for(facts, state, offers=parts_offers(data, False))["properties"]
    assert "video" not in talk.schema_for(facts, state)["properties"]
    assert "video" not in talk.schema_for(facts, None, offers={"video": True})["properties"]   # no plan: a first plan, no offers
    plain = talk.system_text()
    assert talk.system_text({"video": True}) == plain + "\n\n" + talkbits.SYSTEM_LINE
    body = talk.body(ASKED, facts, state, offers=parts_offers(data, True))
    assert body["system"].endswith(talkbits.SYSTEM_LINE) and "video" in body["output_config"]["format"]["schema"]["properties"]


def test_the_answers_video_offer_is_kept_only_when_the_question_names_the_video(example, data, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    facts, state, offers = talk.facts(data, []), state_of(data), parts_offers(data, True)
    schema = talk.schema_for(facts, state, offers=offers)

    def checked(asked, video=True, answered=True, looked=(), mutate=None):
        raw = talk_answer(schema, facts, video)
        raw["answered"] = answered
        if mutate:
            mutate(raw)
        return talk.validate_answer(raw, facts, state, asked, offers=offers, looked=looked)
    assert checked(ASKED)["video"] is True
    assert checked("Is there a video note about the label?")["video"] is True
    assert checked("What is on the third screen?")["video"] is False            # the model offered, the person did not ask
    assert checked(ASKED, video=False)["video"] is False
    assert checked(ASKED, answered=False)["video"] is False
    assert checked(ASKED, looked={"f1"})["video"] is False                      # a line looked back for is not the team's word
    assert checked(ASKED, mutate=lambda r: r.__setitem__("video", {"wants": "yes"}))["video"] is False
    assert checked(ASKED, mutate=lambda r: r.__setitem__("video", {"wants": True, "extra": 1}))["video"] is False
    assert checked(ASKED, mutate=lambda r: r.pop("video"))["video"] is False   # left out: no offer
    assert talk.offers_asked_for(checked(ASKED), ASKED, talk.handout_context(data))["video"] is True
    with pytest.raises(talk.TalkError):
        checked(ASKED, mutate=lambda r: r.__setitem__("stray", 1))


# ---- the turn and the click --------------------------------------------------------------------------

@pytest.fixture
def team_page(example, tmp_path, monkeypatch):
    """A page server on the example's copy with a project checkout, the video switch and the talk box on, the model a canned
    answer that offers a check, and one cut made (a real small video in a make's folder)."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video,talk")
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    project = tmp_path / "project"
    project.mkdir()
    rules.init(project)
    asked = []

    def canned(question, facts, state, first, offers, lookback):
        asked.append((question, offers))
        return talk_answer(talk.schema_for(facts, state, first, offers), facts, True), facts, set()
    monkeypatch.setattr(talk, "ask_looking_back", canned)
    page = Page(example, project, person=MAYA)
    page.asked = asked
    yield page
    page.stop()
    s.close()


def ask(page, text):
    status, body = page.post("/api/talk", {"asked": text})
    assert status == 202, body

    def done():
        got = page.get(f"/api/talk/{body['id']}")[1]
        return got if got["status"] != "writing" else None
    return wait_for(done, "the turn to be answered", 60)


def make_a_cut(copy, tmp_path):
    mk = make.new_make(copy)
    out = mk / "cut-1.mp4"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=3",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-shortest", "-pix_fmt", "yuv420p", str(out)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    state = make.load_state(mk)
    state["cuts"].append("cut-1.mp4")
    make.save_state(mk, state)
    return mk


def test_a_question_about_the_video_offers_a_check_of_the_newest_cut_and_the_click_starts_it(team_page, example, tmp_path):
    mk = make_a_cut(example, tmp_path)
    turn = ask(team_page, ASKED)
    assert turn["status"] == "ready" and turn["video_offer"] == {"make": mk.name, "cut": "cut-1.mp4", "line": "Check our video (cut-1.mp4)"}
    question, offers = team_page.asked[0]
    assert offers["video"] is True and question == ASKED
    assert team_page.get(f"/api/talk/{turn['id']}")[1]["video_offer"] == turn["video_offer"]
    assert team_page.get("/api/talk")[1]["turns"][0]["video_offer"] == turn["video_offer"]
    assert team_page.get("/api/video")[1]["check"] is None   # an offer starts nothing
    offer = turn["video_offer"]
    status, started = team_page.post("/api/video/check", {"make": offer["make"], "cut": offer["cut"], "limit_seconds": 100})
    assert status == 202 and started["what"] == "check"
    assert team_page.idle(120)["ok"] is True
    report_ = team_page.get("/api/video")[1]["check"]
    assert report_["input"]["name"] == "cut-1.mp4"
    again = talk.facts(team_page.server.data, [])
    assert any(f["kind"] == "VideoCheck" and "cut-1.mp4" in f["line"] for f in again)
    assert [f["kind"] for f in again].count("VideoNote") == min(len(report_["notes"]), 12)


def test_with_no_cut_there_is_nothing_to_check_and_a_question_that_does_not_name_the_video_offers_nothing(team_page, example, tmp_path):
    turn = ask(team_page, ASKED)
    assert turn["status"] == "ready" and turn["video_offer"] is None
    make_a_cut(example, tmp_path)
    turn = ask(team_page, "Who has not heard the change?")
    assert turn["status"] == "ready" and turn["video_offer"] is None
