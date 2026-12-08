"""The seam of "Invite a teammate" (CLAUDE.md, "The invite switch"): with the switch `invite` off nothing a person
sees changes (the routes answer as unknown addresses, the side bar is as before, the Talk feed is as before); with
`RELATE_SWITCHES_ON=invite` the routes answer and the side bar calls `Invite.sidebar`.
Page servers run in this process on a port the system gives."""

import json

import pytest

from gatekeeper import invites, invitetalk, pageserver, switches, talkchat
from test_pageserver import run_app
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy)


def test_the_switch_is_shipped_off():
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["invite"] is False


def test_the_routes_are_listed():
    assert "/api/invite" in pageserver.ADDRESSES and "/api/invite" in pageserver.WRITE_ADDRESSES


@pytest.fixture
def invite_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)


def test_off_the_routes_answer_like_an_unknown_address(example, invite_off):  # noqa: F811
    page = Live(example)
    try:
        assert pageserver.switches().get("invite") is False
        for method, body in (("GET", None), ("POST", {"name": "priya"})):
            got = page.request(method, "/api/invite", body)
            want = page.request(method, "/api/nothing-here", body)
            assert got[0] == want[0] and got[2] == want[2], (method, got, want)
        assert page.get("/api/invite")[0] == 404 and page.post("/api/invite", {"name": "priya"})[0] == 405
        assert page.get("/api/switches")[1]["invite"] is False
    finally:
        page.stop()


def test_on_the_routes_answer_for_a_laptop_that_is_not_the_owners(example, monkeypatch):  # noqa: F811
    """The saved example is no owner's home: the list says so plainly and a new invite is refused (the real answers on an
    owner's home are in tests/test_invites.py)."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "invite")
    page = Live(example)
    try:
        status, got = page.get("/api/invite")
        assert status == 200 and got["can_invite"] is False and got["invites"] == [] and "not the owner's" in got["why"]
        status, body = page.post("/api/invite", {"name": "priya"})
        assert status == 409 and body["ok"] is False and "not the owner's" in body["reason"]
        assert page.get("/api/switches")[1]["invite"] is True
    finally:
        page.stop()


def test_the_contract_is_built_and_refuses_what_is_not_an_owners_home(tmp_path):
    assert invites.owner_home(tmp_path / "copy") is None
    with pytest.raises(invites.InviteError):
        invites.make(tmp_path, "priya")
    with pytest.raises(invites.InviteError):
        invites.state(tmp_path)
    assert invitetalk.answer("x", "maya", "invite Priya") is None and invitetalk.item(None) is None


def test_talk_feed_and_item_are_unchanged_by_the_stubs(example, monkeypatch):  # noqa: F811
    """The item builder is in the list after the existing ones and answers nothing; the feed reads no invites while the
    switch is off, and a laptop that is not the owner's lists no invites while it is on."""
    assert talkchat.ITEM_BUILDERS[-1] is talkchat.invite_item and talkchat.ITEM_BUILDERS[:2] == (talkchat.take_item, talkchat.queue_item)
    assert talkchat.Inputs.__dataclass_fields__["invites"].default_factory() == []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-0123456789-invite-not-a-real-key")
    feeds = {}
    for label, on in (("off", "talk"), ("on", "talk,invite")):
        monkeypatch.setenv("RELATE_SWITCHES_ON", on)
        page = Live(example)
        try:
            status, body = page.get("/api/talk/chat")
            assert status == 200, body
            feeds[label] = {k: v for k, v in body.items() if k != "served_at"}
        finally:
            page.stop()
    assert feeds["off"] == feeds["on"]


def test_a_reply_to_an_invite_message_is_a_404_in_the_stub():
    from gatekeeper.appwrites import WriteError
    with pytest.raises(WriteError) as e:
        invitetalk.reply(None, "invite:x:q", "yes", None)
    assert e.value.status == 404


SPY = ("window.Invite.sidebar = function (s) { window.__calls = (window.__calls || 0) + 1; return '<div id=\"invite-spy\"></div>'; }; 1")


def sidebar(on):
    spec = {"hash": "#/product", "answers": {"/api/switches": {"invite": on}},
            "steps": [{"eval": SPY}, {"hash": "#/notes"}, {"hash": "#/product"}, {"eval": "window.__calls || 0"}]}
    out = run_app(spec, "invite.js")
    return out["steps"][-1]["sb"], out["values"][-1]


def test_the_side_bar_calls_the_hook_only_while_the_switch_is_on():
    sb_on, calls_on = sidebar(True)
    sb_off, calls_off = sidebar(False)
    assert calls_off == 0 and 'id="invite-spy"' not in sb_off
    assert calls_on > 0 and 'id="invite-spy"' in sb_on
    assert sb_on.replace('<div id="invite-spy"></div>', "") == sb_off   # nothing else moves
    assert sb_on.index("invite-spy") > sb_on.index("lap")


def test_the_stub_adds_nothing_to_the_side_bar():
    plain = run_app({"hash": "#/product", "answers": {"/api/switches": {"invite": False}}})["sb"]
    stub = run_app({"hash": "#/product", "answers": {"/api/switches": {"invite": True}}}, "invite.js")["sb"]
    assert stub == plain
