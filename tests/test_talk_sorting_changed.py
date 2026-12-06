"""`sorting.SortingChanged` (the store kept changing under the sorting, on every try) is "try again" for Talk, never an
answer: Talk's own failure line for a person's question, no news and no feed error for the background reads."""
from gatekeeper import sorting, talk
from gatekeeper.pagedata import PageData, PageDataError
from talk_standin import StandIn  # noqa: F401
from test_talk_routes import AFTER_MAYA_BEFORE_THEO, example, page, standin  # noqa: F401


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
