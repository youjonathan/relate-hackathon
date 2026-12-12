"""The side bar's "Invite a teammate" (src/gatekeeper/app/invite.js, the switch `invite`), run in node through
tests/js/app_harness.cjs on made-up answers in the shape of `GET /api/invite` and `POST /api/invite` (the server's routes
are tested in tests/test_invites.py)."""
import json
import re

from test_pageserver import run_app
from test_screen_new import APP
from test_screen_product import SCREEN, answers_after

INVITE = "invite.js"
LINE = "~/Relate/join accept relate-invite-v1 AbCdEf0123"
ADMIT = "~/Relate/join admit sam-laptop 3f9a1c7e22b04d58"


def inv(status="waiting", **over):
    v = {"name": "sam-laptop", "github": "sam-codes", "person": "sam", "status": status, "key_id": "", "asked_at": "",
         "line": LINE, "admit": ""}
    if status == "asked":
        v.update(key_id="3f9a1c7e22b04d58", asked_at="2026-12-08T10:00:00Z", admit=ADMIT)
    if status == "admitted":
        v.update(key_id="3f9a1c7e22b04d58", asked_at="2026-12-08T10:00:00Z")
    v.update(over)
    return v


def listing(*invites, **over):
    a = {"can_invite": True, "why": "", "invites": list(invites)}
    a.update(over)
    return a


def go(answer=None, on=True, steps=(), extra=None):
    answers = dict(answers_after())
    answers["/api/switches"] = {"invite": on}
    if answer is not None:
        answers["/api/invite"] = answer
    answers.update(extra or {})
    return run_app({"defaults": False, "hash": "#/product", "answers": answers, "steps": list(steps), "person": "jonathan",
                    "meta": {"display-name": "All-Nighter"}}, SCREEN, INVITE)


OPEN = {"click": {"attrs": {"data-iv": "toggle"}}}
MAKE = {"click": {"attrs": {"data-iv": "make"}}}


def typed(field, value):
    return {"input": {"attrs": {"data-iv-f": field}, "value": value}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


def test_the_switch_off_draws_nothing_and_never_asks():
    plain = run_app({"defaults": False, "hash": "#/product", "answers": dict(answers_after(), **{"/api/switches": {}}),
                     "person": "jonathan", "meta": {"display-name": "All-Nighter"}}, SCREEN)
    out = go(listing(inv()), on=False, steps=[OPEN])
    assert out["sb"] == plain["sb"] and "iv" not in out["sb"].replace("div", "")
    assert "/api/invite" not in out["fetched"] and out["posted"] == []


def test_the_switch_on_draws_a_closed_control_under_the_laptops():
    out = go(listing())
    assert 'data-iv="toggle"' in out["sb"] and "Invite a teammate" in out["sb"] and "iv-panel" not in out["sb"]
    assert out["sb"].index("this laptop") < out["sb"].index("Invite a teammate")


def test_opened_the_form_has_two_boxes_a_button_and_close():
    out = go(listing(), steps=[OPEN])
    sb = out["steps"][0]["sb"]
    assert 'data-iv-f="name"' in sb and 'data-iv-f="github"' in sb and "Make invite" in sb and ">Close<" in sb
    assert 'placeholder="Their name"' in sb and 'placeholder="Their login"' in sb
    assert "emma" not in (APP / INVITE).read_text(encoding="utf-8")
    shut = go(listing(), steps=[OPEN, OPEN])["steps"][1]["sb"]
    assert "iv-panel" not in shut


def test_can_invite_false_shows_why_and_no_form():
    out = go(listing(can_invite=False, why="This copy is not the owner's laptop."), steps=[OPEN])
    sb = out["steps"][0]["sb"]
    assert "This copy is not the owner&#39;s laptop." in sb and "data-iv-f" not in sb and 'data-iv="make"' not in sb


def test_the_form_posts_the_name_and_the_login_without_its_at():
    out = go(listing(), steps=[OPEN, typed("name", "  sam "), typed("github", "@sam-codes"), MAKE])
    assert posts(out)[0] == ("/api/invite", {"name": "sam", "github": "sam-codes"})


def test_no_login_is_left_out_of_the_body():
    out = go(listing(), steps=[OPEN, typed("name", "sam"), MAKE])
    assert posts(out) == [("/api/invite", {"name": "sam"})]


def stub_post(status, body):   # the harness answers a GET and a POST of one path from one entry: the POST is stood in for here
    return {"eval": "App.post = function () { return Promise.resolve({ status: %d, body: %s }); }; 0" % (status, json.dumps(body))}


def test_a_made_invite_shows_the_servers_name_and_line_with_copy():
    made = {"name": "sam-laptop", "code": "x", "line": LINE, "made_at": "2026-12-08T10:00:00Z"}
    out = go(listing(), steps=[OPEN, stub_post(201, made), typed("name", "sam"), MAKE])
    sb = out["steps"][-1]["sb"]
    assert "Send this line to your teammate" in sb and LINE in sb and 'data-iv-key="made"' in sb


def test_each_status_draws_its_parts():
    out = go(listing(inv("waiting", name="a-laptop"), inv("asked", name="b-laptop"), inv("admitted", name="c-laptop")),
             steps=[OPEN])
    sb = out["steps"][0]["sb"]
    parts = re.split(r'(?=<div class="iv-inv )', sb)[1:]
    waiting, asked, admitted = parts
    assert "a-laptop" in waiting and "Waiting" in waiting and LINE in waiting and 'data-iv-key="line:a-laptop"' in waiting
    assert '<div class="iv-keyid">3f9a 1c7e 22b0 4d58</div>' in asked and "Asked to join" in asked
    assert ADMIT in asked and 'data-iv-key="admit:b-laptop"' in asked and "If it matches, finish in Terminal" in asked
    assert "Admitted" in admitted and "On the team." in admitted and "data-iv=\"copy\"" not in admitted


def test_the_page_confirms_and_signs_nothing():
    out = go(listing(inv("asked")), steps=[OPEN])
    assert out["posted"] == []
    assert "data-iv=\"admit\"" not in out["steps"][0]["sb"] and "passphrase" not in out["steps"][0]["sb"].lower()


def test_a_refusal_shows_its_reason():
    for status in (409, 422):
        out = go(listing(), steps=[OPEN, stub_post(status, {"ok": False, "reason": "There is already an invite for sam."}),
                                   typed("name", "sam"), MAKE])
        sb = out["steps"][-1]["sb"]
        assert "There is already an invite for sam." in sb and "Send this line" not in sb, status


def test_polling_only_while_the_panel_is_open():
    closed = go(listing())
    assert closed["fetched"].count("/api/invite") == 1 and 4000 not in closed["pending"]
    opened = go(listing(), steps=[OPEN])
    assert 4000 in opened["pending"]
    again = go(listing(), steps=[OPEN, {"fire": 4000}])
    assert again["fetched"].count("/api/invite") >= 2
    shut = go(listing(), steps=[OPEN, OPEN, {"fire": 4000}])
    assert shut["fetched"].count("/api/invite") == go(listing(), steps=[OPEN, OPEN])["fetched"].count("/api/invite")


def test_a_made_line_is_drawn_once_when_the_list_shows_the_invite():
    made = {"name": "sam-laptop", "code": "x", "line": LINE, "made_at": "2026-12-08T10:00:00Z"}
    out = go(listing(inv()), steps=[OPEN, stub_post(201, made), typed("name", "sam"), MAKE])
    sb = out["steps"][-1]["sb"]
    assert sb.count(LINE) == 1 and 'data-iv-key="made"' not in sb and 'data-iv-key="line:sam-laptop"' in sb


# ---- in the desktop app (switch app_setup, window.relateDesktop.invite): the app makes the invite and confirms the joiner ----

APP_LINE = "~/All-Nighter/join rj1.abc --github sam-codes --person sam"
APP_STATE = {"phase": "waiting", "code": "rj1.abc", "line": APP_LINE, "installLine": "curl -fsSL https://example.test/i.sh | bash -s -- --join rj1.abc",
             "copy": "sam-m2", "github": "sam-codes", "person": "sam", "reason": None, "terminalLine": None}


def desktop(state=None, ok=True, reason=""):
    """A stand-in `window.relateDesktop` whose invite() answers `state` (or a refusal) and whose inviteState() answers
    what `window.__state` holds (a step can change it); every call is kept in `window.__calls`."""
    answer = {"ok": True, "state": state} if ok else {"ok": False, "reason": reason}
    return {"eval": "window.__calls = []; window.__state = %s; window.relateDesktop = { invite: function (o) { window.__calls.push(['invite', o]);"
                    " return Promise.resolve(%s); }, inviteState: function () { return Promise.resolve(window.__state); },"
                    " inviteCancel: function () { window.__calls.push(['cancel']); window.__state = { phase: 'cancelled', person: 'sam' };"
                    " return Promise.resolve(window.__state); } }; 0" % (json.dumps(state), json.dumps(answer))}


def go_app(steps, switches=None):
    return go(listing(), steps=steps, extra={"/api/switches": switches or {"invite": True, "app_setup": True}})


def test_in_the_app_the_panel_makes_the_invite_through_the_app_and_posts_nothing():
    out = go_app([desktop(APP_STATE), OPEN, typed("name", " sam "), typed("github", "@sam-codes"), MAKE, {"eval": "window.__calls"}])
    assert out["posted"] == []
    assert out["steps"][-1]["value"] == [["invite", {"github": "sam-codes", "person": "sam"}]]
    sb = out["steps"][-2]["sb"]
    assert "Send this line to your teammate" in sb and APP_LINE in sb and 'data-iv-key="app-line"' in sb
    assert "install.sh" not in sb and "i.sh" in sb and 'data-iv-key="app-install"' in sb
    assert "Waiting for sam to join…" in sb and "Stop waiting" in sb
    assert "Terminal" not in sb and "passphrase" not in sb.lower()


def test_in_the_app_it_goes_on_to_joined_by_asking_the_app():
    out = go_app([desktop(APP_STATE), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE,
                  {"eval": "window.__state = { phase: 'asking', person: 'sam' }; 0"}, {"fire": 1500},
                  {"eval": "window.__state = { phase: 'joined', person: 'sam' }; 0"}, {"fire": 1500}])
    asking, joined = out["steps"][-3]["sb"], out["steps"][-1]["sb"]
    assert "sam is asking to join. Check the window that opened." in asking
    assert "sam joined" in joined and "Waiting for" not in joined and "Stop waiting" not in joined


def test_in_the_app_a_refusal_a_stop_and_the_terminal_line_are_shown():
    refused = go_app([desktop(None, ok=False, reason="No team is open in this app."), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE])
    assert "No team is open in this app." in refused["steps"][-1]["sb"]
    stopped = go_app([desktop(APP_STATE), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE,
                      {"click": {"attrs": {"data-iv": "stop"}}}, {"eval": "window.__calls.map(function (c) { return c[0]; })"}])
    assert stopped["steps"][-1]["value"] == ["invite", "cancel"] and "Stopped." in stopped["steps"][-2]["sb"]
    term = dict(APP_STATE, phase="needs-terminal", terminalLine="~/All-Nighter/join invite --name sam-m2")
    shown = go_app([desktop(term), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE])["steps"][-1]["sb"]
    assert "Finish in Terminal:" in shown and "join invite --name sam-m2" in shown


def test_in_the_app_both_boxes_are_needed_and_text_from_the_app_is_not_markup():
    needs = go_app([desktop(APP_STATE), OPEN, typed("name", "sam"), MAKE, {"eval": "window.__calls.length"}])
    assert "Give their name and their GitHub login." in needs["steps"][-2]["sb"] and needs["steps"][-1]["value"] == 0
    evil = dict(APP_STATE, person="<img src=x onerror=alert(1)>", line="<b>x</b>")
    sb = go_app([desktop(evil), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE])["steps"][-1]["sb"]
    assert "<img src=x" not in sb and "<b>x</b>" not in sb and "&lt;img" in sb   # the brand mark is the side bar's one real <img>


def test_without_the_switch_or_without_the_app_the_panel_is_as_before():
    off = go_app([desktop(APP_STATE), OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE, {"eval": "window.__calls.length"}],
                 switches={"invite": True})
    assert off["posted"] and posts(off)[0] == ("/api/invite", {"name": "sam", "github": "sam-codes"}) and off["steps"][-1]["value"] == 0
    plain = go_app([OPEN, typed("name", "sam"), typed("github", "sam-codes"), MAKE])
    assert posts(plain)[0] == ("/api/invite", {"name": "sam", "github": "sam-codes"})


def test_in_the_app_the_older_finish_in_terminal_row_is_hidden():
    asked = listing(inv("asked", name="b-laptop"))
    out = go(asked, steps=[desktop(APP_STATE), OPEN], extra={"/api/switches": {"invite": True, "app_setup": True}})
    sb = out["steps"][-1]["sb"]
    assert '<div class="iv-keyid">3f9a 1c7e 22b0 4d58</div>' in sb and "Asked to join" in sb
    assert "finish in Terminal" not in sb and 'data-iv-key="admit:b-laptop"' not in sb and ADMIT not in sb
    off = go(asked, steps=[desktop(APP_STATE), OPEN], extra={"/api/switches": {"invite": True}})["steps"][-1]["sb"]
    assert "If it matches, finish in Terminal" in off and 'data-iv-key="admit:b-laptop"' in off
