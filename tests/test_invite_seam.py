"""The seam of "Invite a teammate" (CLAUDE.md, "The invite switch"): with the switch `invite` off nothing a person
sees changes (the routes answer as unknown addresses, the side bar is as before, the Talk feed is as before); with
`RELATE_SWITCHES_ON=invite` the routes answer 501 and the side bar calls `Invite.sidebar`. The stubs raise or answer
nothing until the three invite builders fill them. Page servers run in this process on a port the system gives."""

import json

import pytest

from gatekeeper import invites, invitetalk, pageserver, switches, talkchat
from test_pageserver import run_app
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy)

NOT_BUILT = {"ok": False, "reason": "not built yet"}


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


def test_on_the_routes_answer_501_not_built_yet(example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "invite")
    page = Live(example)
    try:
        assert page.get("/api/invite") == (501, NOT_BUILT)
        assert page.post("/api/invite", {"name": "priya"}) == (501, NOT_BUILT)
        assert page.get("/api/switches")[1]["invite"] is True
    finally:
        page.stop()


def test_the_contract_stubs_raise_until_built():
    with pytest.raises(NotImplementedError):
        invites.owner_home("x")
    with pytest.raises(NotImplementedError):
        invites.make("x", "priya")
    with pytest.raises(NotImplementedError):
        invites.state("x")
    assert issubclass(invites.InviteError, Exception)
    assert invitetalk.answer("x", "maya", "invite Priya") is None and invitetalk.item(None) is None


def test_talk_feed_and_item_are_unchanged_by_the_stubs(example, monkeypatch):  # noqa: F811
    """The item builder is in the list after the existing ones and answers nothing; the feed reads no invites while the
    switch is off, and the stub's NotImplementedError is caught while it is on."""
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
