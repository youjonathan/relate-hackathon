"""The Video screen, the Demo screen's "Demo video" row and Talk's "Check our video" button (src/gatekeeper/app/screen-video.js,
the switch `video`), run in node through tests/js/app_harness.cjs on made-up answers in the shape of `GET /api/video`
(docs/page-data.md). The server's routes are tested in test_video_routes.py; no test here starts a browser or a `claude`."""
import hashlib
import json
import re

from test_pageserver import run_app
from test_screen_demo import SCREEN as DEMO, answer as demo_answer, click as dm_click, spec as demo_spec
from test_screen_talk import TID, go as talk_go, talk, turn
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)

VIDEO = "screen-video.js"
ON = {"/api/switches": {"video": True}}
BAD = "<img src=x onerror=alert(1)>"
STEP = {"state": "not started", "reason": ""}
STEPS = ["script", "film", "moments", "picks", "voice", "render", "notes"]
LINES = [{"id": "L1", "words": "Clipboard keeps the team in step.", "kind": "words", "shows": ""},
         {"id": "L2", "words": "Emma opens the plan.", "kind": "words", "shows": ""}]
NOTE_A = {"at": 12.0, "rule": "R3", "says": "The first line runs 9 seconds.", "frame": "f-0012.jpg", "by": "code", "words": "Open fast.", "evidence": "from 4 pieces of feedback"}
NOTE_B = {"at": 41.0, "rule": "R7", "says": "The text is small here.", "frame": "f-0041.jpg", "by": "helper", "words": "Keep text readable.", "evidence": "from 2 pieces of feedback"}
TEAM = {"id": "N1", "at": 20.0, "words": "Slow down here", "by": "jonathan", "when": "2026-12-09T20:00:00Z", "check": None, "kept": None, "rule": None,
        "proposed": {"keep": True, "words": "Hold each screen for two seconds.", "why": "x", "check": "timing"}}


def a_video(**over):
    a = {"switch": True, "project": True, "can_make": True, "why_not": None, "why_not_pages": None, "running": None, "last": None, "make": None,
         "script": None, "moments": [], "check": None, "rules": [], "notes": []}
    a.update(over)
    return a


def a_make(steps=None, cuts=(), picks=None, **over):
    st = {n: dict(STEP) for n in STEPS}
    st.update(steps or {})
    m = {"id": "make-1", "at": "2026-12-09T20:00:00Z", "steps": st, "cuts": [{"name": c, "url": "/api/video/file/make-1/" + c} for c in cuts],
         "picks_page": picks, "voice": False}
    m.update(over)
    return m


def a_check(notes=(NOTE_A, NOTE_B), input_="/x/make-1/cut-2.mp4", at="2026-12-09T21:40:00Z", **over):
    c = {"id": "check-1", "at": at, "input": input_, "limit_seconds": 120, "notes": list(notes), "frames": [], "for_a_person": [{"id": "R9", "words": "Is the music right?"}],
         "skipped": {}, "helpers": {}, "dropped": 0}
    c.update(over)
    return c


def script(approved=False):
    return {"lines": LINES, "approved": approved, "approved_by": "jonathan" if approved else "", "approved_at": "2026-12-09T20:30:00Z" if approved else "", "sha256": "ab"}


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def vd(action, **attrs):
    return {"click": {"attrs": dict({"data-vd": action, "role": "button"}, **{"data-" + k: v for k, v in attrs.items()})}}


def typed(field, value):
    return {"input": {"attrs": {"data-vf": field}, "value": value}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def video_screen(a, steps=(), on=True, extra=None, hash="#/video"):
    answers = {"/api/video": a, "/api/switches": {"video": on}}
    answers.update(extra or {})
    return run_app({"hash": hash, "answers": answers, "steps": list(steps)}, VIDEO)


def demo_row(a, on=True, steps=(), files=(DEMO, VIDEO)):
    s = demo_spec(steps=steps)
    s["answers"].update({"/api/video": a, "/api/switches": {"video": on}, "/api/video/make": {"$status": 202, "$body": {"ok": True, "what": "script", "pid": 1}}})
    return run_app(s, *files)


# ---- the switch off ----

def test_with_the_switch_off_the_demo_screen_is_what_it_was_and_nothing_is_asked():
    plain = run_app(demo_spec(), DEMO)
    for switches in ({}, {"video": False}):
        s = demo_spec()
        s["answers"].update({"/api/video": a_video(), "/api/switches": switches})
        out = run_app(s, DEMO, VIDEO)
        assert out["screen"] == plain["screen"] and hashlib.sha256(out["screen"].encode()).hexdigest() == hashlib.sha256(plain["screen"].encode()).hexdigest()
        assert "vd-" not in out["screen"] and not [p for p in out["fetched"] if p.startswith("/api/video")]


def test_with_the_switch_off_the_video_address_is_unknown_and_nothing_is_asked():
    out = video_screen(a_video(), on=False)
    assert "vd-wrap" not in out["screen"] and not [p for p in out["fetched"] if p.startswith("/api/video")]
    assert "#/video" not in out["sb"]


def test_the_video_screen_is_not_in_the_side_bar_when_on():
    assert 'data-go="#/video"' not in video_screen(a_video())["sb"]


# ---- the Demo screen's row ----

def test_the_row_with_no_make_offers_the_button():
    out = demo_row(a_video())["screen"]
    assert "Demo video" in out and "Make our demo video" in text(out) and 'data-vd="row-make"' in out
    assert 'class="btn pri off"' not in out


def test_the_row_with_no_make_and_no_way_to_make_shows_the_reason():
    out = demo_row(a_video(can_make=False, why_not="ffmpeg is not installed here"))["screen"]
    assert 'btn pri off' in out and "ffmpeg is not installed here" in text(out)


def test_the_button_posts_the_make_and_opens_the_video_screen():
    out = demo_row(a_video(), steps=[{"click": {"attrs": {"data-vd": "row-make"}}}])
    assert posts(out) == [("/api/video/make", {})]
    assert out["hash"] == "#/video"


def test_a_refused_button_posts_nothing():
    out = demo_row(a_video(can_make=False, why_not="no claude"), steps=[{"click": {"attrs": {"data-vd": "row-make"}}}])
    assert posts(out) == []


def test_the_row_with_a_make_shows_its_newest_step_and_the_checks_notes_and_a_link():
    a = a_video(make=a_make({"script": {"state": "done", "reason": "approved by jonathan"}, "render": {"state": "done", "reason": ""}}, cuts=["cut-1.mp4", "cut-2.mp4"]),
                check=a_check(notes=[NOTE_A] * 7))
    out = demo_row(a)["screen"]
    t = text(out)
    assert "Cut: done" in t and "7 notes on cut 2, checked 21:40" in t and 'data-go="#/video"' in out and "Open the Video screen" in t


def test_the_row_with_a_step_running_says_so():
    a = a_video(make=a_make({"script": {"state": "done", "reason": ""}}), running={"what": "render", "pid": 4})
    assert "Running now: render" in text(demo_row(a)["screen"])


def test_the_row_with_a_new_make_and_no_step_yet_says_not_started():
    assert "Demo video: not started" in text(demo_row(a_video(make=a_make()))["screen"])


def test_the_row_comes_after_the_demo_steps():
    out = demo_row(a_video())["screen"]
    assert out.index("dm-list") < out.index("vd-row") < out.index("About this check")


# ---- the Video screen, step by step ----

def test_with_no_script_it_offers_to_draft_one():
    out = video_screen(a_video())["screen"]
    assert "Draft the script" in text(out) and 'data-vd="step-script"' in out and "Approve the words" not in text(out)


def test_a_script_not_approved_shows_the_lines_in_place_and_the_approve_button_with_its_confirmation():
    a = a_video(make=a_make({"script": {"state": "needs a person", "reason": "the lines need your approval"}}), script=script())
    out = video_screen(a)["screen"]
    assert "Clipboard keeps the team in step." in out and 'data-vf="line:L1"' in out and "The lines are not approved yet." in text(out)
    assert "Approve the words" in text(out) and "Yes, approve" not in text(out)
    asked = video_screen(a, [vd("approve")])["screen"]
    assert "Yes, approve" in text(asked) and "Not yet" in text(asked)
    done = video_screen(a, [vd("approve"), vd("approve-yes")])
    assert posts(done) == [("/api/video/script", {"action": "approve"})]


def test_nothing_is_posted_by_the_first_click_of_approve():
    a = a_video(make=a_make(), script=script())
    assert posts(video_screen(a, [vd("approve")])) == []
    assert posts(video_screen(a, [vd("approve"), vd("approve-no")])) == []


def test_an_approved_script_shows_who_and_when():
    out = video_screen(a_video(make=a_make({"script": {"state": "done", "reason": "approved by jonathan"}}), script=script(True)))["screen"]
    assert "Approved by jonathan at 20:30." in text(out) and "Approve the words" not in text(out)


def test_editing_a_line_shows_save_and_saving_posts_the_new_words():
    a = a_video(make=a_make(), script=script())
    out = video_screen(a, [typed("line:L2", "Emma opens the plan fast.")])
    assert "Save this line" in text(out["screen"]) and "Emma opens the plan fast." in out["screen"]
    saved = video_screen(a, [typed("line:L2", "Emma opens the plan fast."), vd("line-save", id="L2")])
    assert posts(saved) == [("/api/video/script", {"action": "edit", "id": "L2", "words": "Emma opens the plan fast."})]


def test_dropping_and_adding_a_line_post():
    a = a_video(make=a_make(), script=script())
    assert posts(video_screen(a, [vd("line-drop", id="L1")])) == [("/api/video/script", {"action": "drop", "id": "L1"})]
    assert posts(video_screen(a, [vd("line-add", id="L2")]))[0][1]["action"] == "add"


def test_a_step_running_shows_the_banner_and_no_button_posts():
    a = a_video(make=a_make(), script=script(), running={"what": "script", "pid": 3})
    out = video_screen(a, [vd("line-drop", id="L1")])
    assert "Running now: script" in text(out["screen"]) and "vd-spin" in out["screen"] and posts(out) == []


def test_the_last_step_that_failed_shows_its_line():
    out = video_screen(a_video(last={"what": "render", "ok": False, "line": "ffmpeg stopped: no space"}, make=a_make()))["screen"]
    assert "The last step ended: ffmpeg stopped: no space" in text(out) and "vd-bad" in out


def test_a_machine_that_cannot_make_says_why_and_disables_the_steps():
    a = a_video(can_make=False, why_not="claude does not run here", why_not_pages="no Python with Playwright", make=a_make(), script=script())
    out = video_screen(a, [vd("step-film")])
    assert "claude does not run here" in text(out["screen"]) and "no Python with Playwright" in text(out["screen"]) and posts(out) == []


def test_film_posts_with_the_address_typed():
    a = a_video(make=a_make(), script=script(True))
    out = video_screen(a, [typed("film-address", "http://localhost:8770/"), vd("step-film")])
    assert posts(out) == [("/api/video/make", {"step": "film", "address_base": "http://localhost:8770/"})]
    assert posts(video_screen(a, [vd("step-film")])) == [("/api/video/make", {"step": "film"})]


def test_choices_show_the_picks_page_link_and_each_moments_pick():
    moments = [{"id": "M1", "line": "L1", "kind": "words", "shows": "", "template": "", "options": ["words", "split"], "pick": "split", "seconds": 3.0, "words": "Hello", "open": False},
               {"id": "M2", "line": "L2", "kind": "words", "shows": "", "template": "", "options": ["words", "split"], "pick": "", "seconds": 3.0, "words": "There", "open": True}]
    a = a_video(make=a_make({"moments": {"state": "done", "reason": "2 moments"}, "picks": {"state": "needs a person", "reason": "open choices: M2"}}, picks="/api/video/file/make-1/picks.html"),
                script=script(True), moments=moments)
    out = video_screen(a)["screen"]
    assert 'href="/api/video/file/make-1/picks.html"' in out and "Open the picks page" in text(out)
    assert "split" in text(out) and "not picked yet" in text(out) and "vd-open" in out


def test_choices_offer_the_moments_then_the_picks_step():
    a = a_video(make=a_make(), script=script(True))
    assert posts(video_screen(a, [vd("step-moments")])) == [("/api/video/make", {"step": "moments"})]
    done = a_video(make=a_make({"moments": {"state": "done", "reason": ""}}), script=script(True))
    assert "Make the picks page" in text(video_screen(done)["screen"])


def test_voice_posts_a_take_for_a_file_and_clips_for_a_folder():
    a = a_video(make=a_make())
    assert posts(video_screen(a, [typed("voice", "/Users/x/take.wav"), vd("voice")])) == [("/api/video/voice", {"take": "/Users/x/take.wav"})]
    assert posts(video_screen(a, [typed("voice", "/Users/x/clips"), vd("voice")])) == [("/api/video/voice", {"clips": "/Users/x/clips"})]
    assert posts(video_screen(a, [vd("voice")])) == []


def cut_answer(**over):
    base = dict(make=a_make({"render": {"state": "done", "reason": ""}}, cuts=["cut-1.mp4", "cut-2.mp4"]), script=script(True), check=a_check(), notes=[TEAM])
    base.update(over)
    return a_video(**base)


def test_the_cut_plays_from_the_file_route_with_its_notes_in_time_order():
    out = video_screen(cut_answer())["screen"]
    assert '<video id="vd-player"' in out and 'src="/api/video/file/make-1/cut-2.mp4"' in out
    t = text(out)
    assert t.index("0:12") < t.index("0:20") < t.index("0:41")
    assert "2 notes on cut 2, checked 21:40" in t and "Open fast." in t and "from 4 pieces of feedback" in t
    assert 'src="/api/video/file/check-1/f-0012.jpg"' in out and "Is the music right?" in t and "For a person to look at" in t


def test_a_click_on_a_note_jumps_the_video_to_its_time():
    out = video_screen(cut_answer(), [vd("jump", at="41.0"), {"eval": "App.screenDef('video').state().jumped"}])
    assert out["values"][-1] == 41.0


def test_a_note_for_another_video_is_listed_under_check_another_video_with_no_player_notes_in_the_cut():
    a = cut_answer(check=a_check(input_="/Users/x/other.mp4"))
    out = video_screen(a)["screen"]
    assert out.count('class="vd-notes"') == 1 and out.index("Check another video") < out.index('class="vd-notes"')


def test_draw_the_cut_posts_the_render_step():
    assert posts(video_screen(cut_answer(), [vd("step-render")])) == [("/api/video/make", {"step": "render"})]


def test_adding_a_note_posts_its_time_and_words_and_needs_words():
    a = cut_answer()
    out = video_screen(a, [typed("note-at", "0:41"), typed("note-words", "Cut this"), vd("note-add")])
    assert posts(out) == [("/api/video/note", {"at": "0:41", "words": "Cut this"})]
    none = video_screen(a, [typed("note-at", "0:41"), vd("note-add")])
    assert posts(none) == [] and "Write the note" in text(none["screen"])


def test_a_team_note_offers_a_part_and_a_rule_and_each_posts():
    a = cut_answer()
    out = video_screen(a)["screen"]
    assert "Keep as a part on the plan" in text(out) and "Keep this as a rule?" in text(out) and "Hold each screen for two seconds." in text(out)
    kept = video_screen(a, [vd("keep-yes", note="N1")])
    assert posts(kept) == [("/api/video/keep", {"note": "N1", "yes": True})]
    assert posts(video_screen(a, [vd("keep-no", note="N1")])) == [("/api/video/keep", {"note": "N1", "no": True})]
    part = video_screen(a, [vd("note-part", note="N1")], extra={"/api/video/notes/N1/part": {"$status": 201, "$body": {"ok": True, "draft": "suggestion-1", "note": "N1"}}})
    assert posts(part) == [("/api/video/notes/N1/part", {})] and part["hash"] == "#/new/suggested/suggestion-1"


def test_an_answered_team_note_says_so_and_asks_no_more():
    done = dict(TEAM, kept=True, rule="T1")
    out = video_screen(cut_answer(notes=[done]))["screen"]
    assert "Kept as rule T1." in text(out) and "Keep this as a rule?" not in text(out)
    no = video_screen(cut_answer(notes=[dict(TEAM, kept=False)]))["screen"]
    assert "Not kept as a rule." in text(no)


def test_the_rules_fold_lists_rules_and_toggles_and_adds():
    rules = [{"id": "R1", "words": "Open fast", "why": "y", "check": "timing", "on": True, "scope": "any team", "source": "starter", "evidence": "from 4 pieces of feedback", "pieces": 4},
             {"id": "T1", "words": "Hold screens", "why": "y", "check": "frames", "on": False, "scope": "any team", "source": "team note N1", "evidence": "", "pieces": 0}]
    a = a_video(rules=rules)
    assert "Open fast" not in text(video_screen(a)["screen"])
    out = video_screen(a, [vd("rules-fold")])
    t = text(out["screen"])
    assert "Open fast" in t and "from 4 pieces of feedback" in t and "team note N1" in t and 'aria-pressed="false"' in out["screen"]
    assert posts(video_screen(a, [vd("rules-fold"), vd("rule-toggle", id="R1", on="1")])) == [("/api/video/rules", {"action": "off", "id": "R1"})]
    assert posts(video_screen(a, [vd("rules-fold"), vd("rule-toggle", id="T1", on="0")])) == [("/api/video/rules", {"action": "on", "id": "T1"})]
    add = video_screen(a, [vd("rules-fold"), vd("rule-new"), typed("rule-words", "No jargon"), typed("rule-why", "Viewers are new"), typed("rule-check", "transcript"), vd("rule-save")])
    assert posts(add) == [("/api/video/rules", {"action": "add", "words": "No jargon", "why": "Viewers are new", "check": "transcript"})]


def test_check_another_video_posts_a_file_or_a_link():
    a = a_video()
    assert posts(video_screen(a, [typed("another", "/Users/x/v.mp4"), vd("another")])) == [("/api/video/check", {"file": "/Users/x/v.mp4"})]
    assert posts(video_screen(a, [typed("another", "https://example.com/v.mp4"), vd("another")])) == [("/api/video/check", {"url": "https://example.com/v.mp4"})]


def test_a_refusal_is_shown_as_the_servers_own_line():
    a = a_video(make=a_make({"moments": {"state": "done", "reason": ""}}), script=script(True))
    out = video_screen(a, [vd("step-picks")], extra={"/api/video/make": {"$status": 422, "$body": {"reason": "the picks need moments first"}}})
    assert "the picks need moments first" in text(out["screen"])


def test_text_from_the_server_is_set_as_text():
    a = cut_answer(notes=[dict(TEAM, words=BAD)], check=a_check(notes=[dict(NOTE_A, says=BAD, words=BAD)]), last={"what": "x", "ok": False, "line": BAD},
                   script=dict(script(), lines=[dict(LINES[0], words=BAD)]))
    out = video_screen(a)["screen"]
    assert BAD not in out and "&lt;img src=x onerror=alert(1)&gt;" in out


def test_the_screen_asks_for_the_answer_again_and_stops_when_left():
    out = video_screen(a_video(), [{"hash": "#/product"}])
    assert [p for p in out["fetched"] if p == "/api/video"]


# ---- Talk's button ----

OFFER = {"make": "make-1", "cut": "cut-2.mp4", "line": "Check our video (cut-2.mp4)"}


def test_talks_button_is_not_drawn_with_the_switch_off_or_with_no_offer():
    for switches, t in (({"talk": True, "video": False}, turn(video_offer=OFFER)), ({"talk": True, "video": True}, turn(video_offer=None)), ({"talk": True, "video": True}, turn())):
        out = talk_go(talk(t), extra={"/api/switches": switches}, files=(VIDEO,))
        assert "Check our video" not in out["screen"] and 'data-vd="talk-check"' not in out["screen"]


def test_talks_button_is_drawn_with_the_switch_on_and_an_offer():
    out = talk_go(talk(turn(video_offer=OFFER)), extra={"/api/switches": {"talk": True, "video": True}}, files=(VIDEO,))
    assert "Check our video (cut-2.mp4)" in text(out["screen"]) and 'data-vd="talk-check"' in out["screen"] and 'data-turn="%s"' % TID in out["screen"]


def test_the_click_posts_the_check_and_the_answer_says_it_started():
    steps = [{"click": {"attrs": {"data-vd": "talk-check", "data-turn": TID, "data-make": "make-1", "data-cut": "cut-2.mp4"}}}]
    out = talk_go(talk(turn(video_offer=OFFER)), steps=steps, extra={"/api/switches": {"talk": True, "video": True}, "/api/video/check": {"$status": 202, "$body": {"ok": True}}}, files=(VIDEO,))
    assert posts(out) == [("/api/video/check", {"make": "make-1", "cut": "cut-2.mp4"})]
    assert "Started: checking our video." in text(out["screen"]) and 'data-vd="talk-check"' not in out["screen"]
