"""Two answers to one helper question (docs/talk.md, "An AI helper's question"): two laptops that each answer before
they sync end up with the same single counted answer (the earlier, a tie to the lower id), the other kept and shown
as a later answer with who gave it, and the helper's hook shows the counted one.

Two real copies with a real `up` each, carried both ways through the shared folder. Software passkeys. No model."""

from gatekeeper import hooks, talkchat, talkrecords
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN
from test_handout_records import sync_all
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, hear, with_agents, world  # noqa: F401

MATTHEW = "matthew"


def questions(root):
    data = PageData(root)
    try:
        return talkrecords.helper_questions(data)
    finally:
        data.close()


def shown_to_the_helper(root, agent):
    conn = ReadOnlyConnection(root / "graph")
    try:
        return hooks.messages_to(conn, agent)
    finally:
        conn.close()


def both_answer(world, ups, first_by_cloud=True, hears_before_sync=False):
    """The laptop's helper asks and both copies know it; then each laptop answers it (the cloud's person first, a
    second apart, so the earlier is known) and the two sync; with `hears_before_sync` the laptop's helper hears its
    own laptop's (later) answer first. Returns (turn, the cloud's answer, the laptop's answer)."""
    import time
    up_a, up_b = with_agents(world, ups)
    turn = talkrecords.record_helper_question(world.laptop, LAPTOP_AGENT, "Passkeys or passwords?")
    sync_all(world, up_a, up_b)
    up_a, up_b = (ups(world.laptop, world.shared, L, every="30").ready(),
                  ups(world.cloud, world.shared, C, every="30").ready())
    early = talkrecords.record_message(world.cloud, LAPTOP_AGENT, "Passkeys.", MATTHEW, turn)
    time.sleep(1.2)
    late = talkrecords.record_message(world.laptop, LAPTOP_AGENT, "Passwords.", JONATHAN, turn)
    # before the sync each laptop counts the answer it gave
    assert questions(world.laptop)[0]["answer"]["id"] == late and questions(world.cloud)[0]["answer"]["id"] == early
    if hears_before_sync:
        hear(up_a, "laptop", LAPTOP_AGENT, late)
    sync_all(world, up_a, up_b)
    return turn, early, late


def test_two_laptops_that_each_answer_before_they_sync_show_the_same_counted_answer_and_the_same_later_one(world, ups):
    turn, early, late = both_answer(world, ups)
    for root in (world.laptop, world.cloud):
        [q] = questions(root)
        assert q["id"] == turn
        assert (q["answer"]["id"], q["answer"]["by"], q["answer"]["words"]) == (early, MATTHEW, "Passkeys.")
        assert [(m["id"], m["by"], m["words"]) for m in q["later"]] == [(late, JONATHAN, "Passwords.")]
    assert questions(world.laptop) == questions(world.cloud)


def test_the_helper_is_shown_the_counted_answer_only_on_either_laptop(world, ups):
    turn, early, late = both_answer(world, ups)
    for root in (world.laptop, world.cloud):
        assert [(m["id"], m["asked"]) for m in shown_to_the_helper(root, LAPTOP_AGENT)] == [(early, "Passkeys or passwords?")]


def test_a_tie_in_the_second_goes_to_the_lower_id(world, ups, monkeypatch):
    turn, early, late = both_answer(world, ups)
    real = talkrecords.messages_sent
    monkeypatch.setattr(talkrecords, "messages_sent", lambda data: [{**m, "at": "2026-12-01T10:00:00Z"} for m in real(data)])
    for root in (world.laptop, world.cloud):
        [q] = questions(root)
        assert [q["answer"]["id"], *[m["id"] for m in q["later"]]] == sorted([early, late])


def team_lines(root, person):
    return [(m["from"], m["text"]) for m in talkchat.helper_messages(questions(root), person)]


def test_both_laptops_team_chat_shows_the_counted_answer_and_the_later_one_under_it(world, ups):
    both_answer(world, ups)
    ask = next(m["text"] for m in talkchat.helper_messages(questions(world.laptop), JONATHAN) if m["id"].endswith(":helperq"))
    assert team_lines(world.laptop, JONATHAN) == [("agent", ask), ("agent", "Matthew answered: “Passkeys.”"),
                                              ("agent", "Jonathan also answered, later: “Passwords.”")]
    assert team_lines(world.cloud, MATTHEW) == [("agent", ask), ("me", "Passkeys."), ("agent", "Jonathan also answered, later: “Passwords.”")]


def test_a_helper_that_heard_nothing_is_shown_the_counted_answer_and_no_later_one(world, ups):
    turn, early, late = both_answer(world, ups)
    for root in (world.laptop, world.cloud):
        [m] = shown_to_the_helper(root, LAPTOP_AGENT)
        assert hooks.message_text(m).startswith('The team answered this helper\'s question "Passkeys or passwords?": "Passkeys."')
        assert "Passwords" not in hooks.message_text(m)


def test_a_helper_that_heard_the_later_answer_before_the_sync_is_told_once_which_answer_counts(world, ups):
    turn, early, late = both_answer(world, ups, hears_before_sync=True)
    [m] = shown_to_the_helper(world.laptop, LAPTOP_AGENT)
    assert m["id"] == early
    assert hooks.message_text(m) == f"{MATTHEW} answered first: “Passkeys.”. That answer counts; {JONATHAN}'s “Passwords.” came later."
    up = ups(world.laptop, world.shared, L, every="30").ready()   # the sync stopped the first `up`
    hear(up, "laptop", LAPTOP_AGENT, early)   # what the hook records once it has shown the line
    assert shown_to_the_helper(world.laptop, LAPTOP_AGENT) == []


def test_a_helper_that_heard_no_answer_before_the_sync_gets_the_ordinary_answer_wording(world, ups):
    turn, early, late = both_answer(world, ups)
    [m] = shown_to_the_helper(world.laptop, LAPTOP_AGENT)
    assert "heard_other" not in m
    assert hooks.message_text(m) == 'The team answered this helper\'s question "Passkeys or passwords?": "Passkeys." (sent by matthew)'
