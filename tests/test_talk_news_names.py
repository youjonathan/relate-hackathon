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


def bare_agent(id_, name):
    return {"id": id_, "name": name, "tool": "claude-code", "works": [], "heard": []}


def test_an_older_helper_with_no_line_in_the_news_does_not_keep_the_id_on_screen():
    out = lines([agent("a1", "emma-claude 5a5a5a5a"), bare_agent("a2", "emma-claude 9c9c9c9c")])
    assert any(x.startswith("emma-claude started ") for x in out)
    assert not any("5a5a5a5a" in x or "9c9c9c9c" in x for x in out)


def test_two_on_screen_sessions_of_one_name_keep_their_ids_in_every_line():
    out = lines([agent("a1", "emma-claude 5a5a5a5a"), agent("a2", "emma-claude 9c9c9c9c")])
    assert len([x for x in out if "emma-claude 5a5a5a5a" in x]) == 2   # its claim and its said-back line
    assert len([x for x in out if "emma-claude 9c9c9c9c" in x]) == 2


REPORT = {"id": "r1", "at": "2026-12-06T12:00:00Z", "end": "done", "title": "Keyboard row", "part": "p1", "agent": "a1",
          "helper": "emma-claude 5a5a5a5a", "giveback": None}


def report_lines(reports, monkeypatch):
    monkeypatch.setattr("gatekeeper.partreport.every", lambda data: list(reports))
    events = talknext.report_events(None)
    talknext.name_lines(events)
    return [e["line"] for e in events]


def test_a_part_report_line_leaves_the_session_id_off_but_the_report_body_keeps_it(monkeypatch):
    from gatekeeper import partreport
    assert report_lines([REPORT], monkeypatch) == ["emma-claude finished “Keyboard row” at 2026-12-06T12:00:00Z"]
    assert partreport.line(REPORT).startswith("emma-claude 5a5a5a5a finished ")   # the full report is unchanged


def test_report_lines_count_in_the_same_on_screen_set_as_the_other_lines(monkeypatch):
    other = dict(REPORT, id="r2", agent="a2", helper="emma-claude 9c9c9c9c")
    out = report_lines([REPORT, other], monkeypatch)
    assert out[0].startswith("emma-claude 5a5a5a5a finished ") and out[1].startswith("emma-claude 9c9c9c9c finished ")


def test_a_claim_and_a_report_line_of_one_helper_read_the_same_name(monkeypatch):
    monkeypatch.setattr("gatekeeper.partreport.every", lambda data: [REPORT])
    events = talknext.build_events([], [], [agent("a1", "emma-claude 5a5a5a5a")], {}, [], {}) + talknext.report_events(None)
    talknext.name_lines(events)
    assert len(events) == 3 and all("5a5a5a5a" not in e["line"] and e["line"].startswith("emma-claude ") for e in events)
