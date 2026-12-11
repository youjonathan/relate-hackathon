"""The Talk dock's news names a helper the way the Design screen does: a hook session's session id is left off
unless two helpers on screen would then read the same."""

from gatekeeper import design, talknext


def agent(id_, name):
    return {"id": id_, "name": name, "tool": "claude-code",
            "works": [{"id": f"w-{id_}", "title": "Keyboard row", "at": "2026-12-06T11:05:00Z", "choices": []}],
            "heard": [{"version": "v2", "said": "On it.", "said_at": "2026-12-06T11:07:00Z", "said_id": f"s-{id_}"}]}


def lines(helpers, messages=()):
    return [e["line"] for e in talknext.build_events([], [], helpers, {}, list(messages), {})]


def test_two_differently_named_helpers_lose_their_session_ids():
    out = lines([agent("a1", "emma-claude 5a5a5a5a"), agent("a2", "bo-claude 1b1b1b1b")])
    assert any(x.startswith("emma-claude started ") for x in out)
    assert any(x.startswith("bo-claude started ") for x in out)
    assert any(x.startswith("emma-claude said back at ") for x in out)
    assert not any("5a5a5a5a" in x or "1b1b1b1b" in x for x in out)


def test_two_helpers_that_would_read_the_same_keep_their_ids():
    out = lines([agent("a1", "emma-claude 5a5a5a5a"), agent("a2", "emma-claude 9c9c9c9c")])
    assert any(x.startswith("emma-claude 5a5a5a5a started ") for x in out)
    assert any(x.startswith("emma-claude 9c9c9c9c started ") for x in out)


def test_a_name_with_no_session_id_is_unchanged():
    out = lines([agent("a1", "emma-claude-2"), agent("a2", "helper 02")])
    assert any(x.startswith("emma-claude-2 started ") for x in out)
    assert any(x.startswith("helper 02 started ") for x in out)


def test_a_message_names_its_helper_the_same_way():
    m = {"id": "m1", "agent": "a1", "agent_name": "emma-claude 5a5a5a5a", "by": "jonathan", "at": "2026-12-06T11:00:00Z", "words": "Hi"}
    out = lines([agent("a1", "emma-claude 5a5a5a5a")], [m])
    assert any("sent emma-claude a message" in x for x in out)
    m2 = dict(m, agent="a3", agent_name="emma-claude 9c9c9c9c")
    out = lines([agent("a1", "emma-claude 5a5a5a5a")], [m2])
    assert any("sent emma-claude 9c9c9c9c a message" in x for x in out)
    assert any(x.startswith("emma-claude 5a5a5a5a started ") for x in out)


def test_the_design_screen_and_the_news_share_one_rule():
    assert design.shown_names({"a": "emma-claude 5a5a5a5a", "b": "bo-claude 1b1b1b1b", "c": "plain"}) == {"a": "emma-claude", "b": "bo-claude", "c": "plain"}
    assert design.shown_names({"a": "emma-claude 5a5a5a5a", "b": "emma-claude 9c9c9c9c"}) == {"a": "emma-claude 5a5a5a5a", "b": "emma-claude 9c9c9c9c"}
