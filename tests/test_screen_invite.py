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
