"""`sorting.SortingChanged` (the store kept changing under the sorting, on every try) is "try again" for Talk, never an
answer: Talk's own failure line for a person's question, no news and no feed error for the background reads."""
from gatekeeper import pageserver, sorting, talk
from gatekeeper.pagedata import PageData, PageDataError
from talk_standin import StandIn  # noqa: F401
from test_talk_routes import AFTER_JONATHAN_BEFORE_MATTHEW, Live, example, page, standin  # noqa: F401


def busy(monkeypatch):
    def changing(conn, version_id):
        raise sorting.SortingChanged("the store changed under the sorting")
    monkeypatch.setattr(sorting, "sort_version", changing)


def test_the_facts_raise_sorting_busy_which_says_talks_own_failure_line(example, standin, monkeypatch):  # noqa: F811
    busy(monkeypatch)
    data = PageData(example)
    try:
        try:
            talk.facts(data, [], talk.handout_context(data))
        except talk.SortingBusy as e:
            assert str(e) == "All-Nighter could not answer. Try again in a minute." and isinstance(e, PageDataError)
        else:
            raise AssertionError("SortingChanged became an answer")
    finally:
        data.close()


def test_a_question_asked_while_the_sorting_keeps_changing_gets_the_failure_line_and_never_reaches_the_model(page, standin, monkeypatch):  # noqa: F811
    busy(monkeypatch)
    status, got = page.post("/api/talk", {"asked": "Who has not heard version 2?"})
    assert status == 503 and got["reason"] == talk.COULD_NOT, (status, got)
    assert standin.seen == []


def test_the_chat_feed_and_the_one_thing_read_skip_the_round_instead_of_failing(page, standin, monkeypatch):  # noqa: F811
    busy(monkeypatch)
    for path in ("/api/talk/next", "/api/talk/chat"):
        status, got = page.get(path)
        assert status == 200, (path, status, got)


def test_an_earlier_good_reading_is_never_the_answer_when_the_sorting_then_keeps_changing(example, standin, monkeypatch):  # noqa: F811
    data = PageData(example)   # one PageData, as the page server shares it between Talk and the change page
    try:
        first = talk.facts(data, [], talk.handout_context(data))
        assert first
        version = talk._current(data.changes()["changes"])[0]["id"]
        data.change(version)   # the change page's own good reading, kept as its last good answer
        busy(monkeypatch)
        assert data.change(version)   # the change page keeps its last good answer
        try:
            talk.facts(data, [], talk.handout_context(data))
        except talk.SortingBusy:
            pass
        else:
            raise AssertionError("Talk answered from an earlier reading of the plan")
    finally:
        data.close()


def test_a_draft_that_carries_talk_turn_is_refused_with_the_switch_off(example, monkeypatch, off):  # noqa: F811
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    page = Live(example)
    try:
        assert pageserver.switches().get("talk") is False
        status, got, _ = page.request("POST", "/api/drafts", {"sentence": "x", "talk_turn": "talkturn-jonathan-0123456789abcdef"})
        assert status == 400 and "talk_turn" in got["reason"], (status, got)
    finally:
        page.stop()
