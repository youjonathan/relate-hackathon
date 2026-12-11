"""The news lines of You fold into one quiet group (src/gatekeeper/talkacts.py `fold`, `flat`): a run of adjacent news lines is one
message of kind "news" with the number of updates it holds, and a read or a tap looks through `flat` to the lines inside."""

from gatekeeper import talkacts
from gatekeeper.talkchat import button, msg


def line(id_, at, buttons=None, text=None):
    return msg("news:" + id_, "agent", text or ("Line " + id_), at, buttons=buttons)


def me(id_, at):
    return msg(id_, "me", "Hello", at, by="jonathan")


A = line("a", "2026-11-28T10:00:00Z", [button("demo", "Open the demo", "open", "#/demo"), button("later", "Later")])
B = line("b", "2026-11-28T10:05:00Z", [button("product", "Open the product", "open", "#/product"), button("later", "Later")])
C = line("c", "2026-11-28T10:03:00Z")


def test_adjacent_news_lines_are_one_group_at_their_place_with_the_lines_in_order_and_the_newest_time():
    out = talkacts.fold([A, C, B])
    assert [m["id"] for m in out] == ["newsgroup:start"]
    g = out[0]
    assert g["kind"] == "news" and g["from"] == "agent" and g["status"] == "ready" and g["buttons"] == [] and g["edit"] is None
    assert g["summary"] == g["text"] == "3 updates from the team"
    assert [m["id"] for m in g["lines"]] == ["news:a", "news:c", "news:b"] and g["at"] == B["at"]


def test_another_message_between_two_runs_splits_them_into_two_groups():
    out = talkacts.fold([A, C, me("m1", "2026-11-28T10:06:00Z"), B, line("d", "2026-11-28T10:07:00Z")])
    assert [m["id"] for m in out] == ["newsgroup:start", "m1", "newsgroup:after:m1"]
    assert out[0]["summary"] == "2 updates from the team" and [m["id"] for m in out[2]["lines"]] == ["news:b", "news:d"]


def test_a_news_line_on_its_own_folds_too_so_the_group_does_not_come_and_go():
    out = talkacts.fold([me("m1", "2026-11-28T09:00:00Z"), A, me("m2", "2026-11-28T11:00:00Z")])
    assert [m["id"] for m in out] == ["m1", "newsgroup:after:m1", "m2"]
    assert out[1]["kind"] == "news" and out[1]["summary"] == "1 update from the team" and out[1]["lines"] == [A]
    assert talkacts.fold([A, B])[0]["id"] == talkacts.fold([A])[0]["id"]


def test_the_and_n_more_lines_go_inside_the_group_and_count_by_their_n():
    more = line("more", "2026-11-28T10:05:00Z", text="and 4 more")
    more["id"] = "news:more"
    out = talkacts.fold([A, B, more])
    assert len(out) == 1 and [m["id"] for m in out[0]["lines"]] == ["news:a", "news:b", "news:more"]
    assert out[0]["summary"] == "6 updates from the team"
    one = talkacts.fold([A, more])
    assert one[0]["summary"] == "5 updates from the team"


def test_the_group_id_names_the_message_before_the_run_or_start_so_it_never_depends_on_the_lines():
    assert talkacts.fold([A, B])[0]["id"] == talkacts.fold([A, B, C])[0]["id"] == "newsgroup:start"
    m1 = me("m1", "2026-11-28T09:00:00Z")
    assert talkacts.fold([m1, A, B])[1]["id"] == "newsgroup:after:m1"


def ids(out):
    return [m["id"] for m in out]


def test_later_on_the_first_line_leaves_the_group_id_as_it_was():
    before = talkacts.fold([me("m1", "2026-11-28T09:00:00Z"), A, B, C])
    after = talkacts.fold([me("m1", "2026-11-28T09:00:00Z"), B, C])   # "Later" kept A as the person's own message elsewhere
    assert ids(before) == ids(after) == ["m1", "newsgroup:after:m1"]


def test_a_new_newest_first_report_renames_nothing():
    r1 = line("report:r1", "2026-11-28T10:00:00Z")
    r2 = line("report:r2", "2026-11-28T10:10:00Z")
    assert ids(talkacts.fold([r1, A, B])) == ids(talkacts.fold([r2, r1, A, B])) == ["newsgroup:start"]


def test_trimming_the_oldest_kept_line_renames_nothing():
    m1 = me("m1", "2026-11-28T09:00:00Z")
    assert ids(talkacts.fold([m1, A, B, C])) == ids(talkacts.fold([m1, B, C])) == ["m1", "newsgroup:after:m1"]


def test_an_earlier_dated_notes_line_at_the_front_renames_nothing():
    notes = line("notes-e1", "2026-11-28T08:00:00Z")
    assert ids(talkacts.fold([A, B])) == ids(talkacts.fold([notes, A, B])) == ["newsgroup:start"]


def test_two_runs_in_one_conversation_never_share_an_id():
    out = talkacts.fold([A, me("m1", "2026-11-28T10:01:00Z"), B, me("m2", "2026-11-28T10:06:00Z"), C])
    gids = [i for i in ids(out) if i.startswith("newsgroup:")]
    assert gids == ["newsgroup:start", "newsgroup:after:m1", "newsgroup:after:m2"] and len(set(gids)) == 3


def test_flat_gives_back_every_line_in_order_and_the_acts_of_an_acts_group_as_before():
    out = talkacts.fold([A, C, me("m1", "2026-11-28T10:06:00Z"), B, line("d", "2026-11-28T10:07:00Z")])
    assert [m["id"] for m in talkacts.flat(out)] == ["news:a", "news:c", "m1", "news:b", "news:d"]
    assert talkacts.flat([A]) == [A]


def test_a_tap_looks_through_flat_so_later_and_open_buttons_inside_a_fold_are_found():
    out = talkacts.fold([A, B])
    found = next(m for m in talkacts.flat(out) if m["id"] == "news:b")   # as talkchatwrites finds the message a tap names
    assert [b["id"] for b in found["buttons"]] == ["product", "later"]
    assert next(b for b in found["buttons"] if b["id"] == "later")["kind"] == "reply"
    assert all(not m["id"].startswith("newsgroup:") for m in talkacts.flat(out))


def test_a_feed_with_no_news_is_the_same_list_it_was():
    msgs = [me("m1", "2026-11-28T09:00:00Z"), me("m2", "2026-11-28T09:01:00Z")]
    assert talkacts.fold(msgs) is msgs


def asked(t):
    return msg(t + ":asked", "me", "A question", "2026-11-28T10:00:00Z", by="jonathan")


def said(id_, at="2026-11-28T10:01:00Z"):
    return msg(id_, "agent", "A sentence.", at)


def did(id_, at="2026-11-28T10:00:30Z"):
    return msg(id_, "agent", id_, at, act=talkacts.make("handout", id_))


def test_the_group_id_holds_while_the_answer_to_the_question_before_it_is_written_and_lands():
    waiting = talkacts.fold([asked("T1"), said("T1:wait"), line("claim:w1", "2026-11-28T10:02:00Z")])
    landed = talkacts.fold([asked("T1"), said("T1:s0"), said("T1:s1"), line("claim:w1", "2026-11-28T10:02:00Z")])
    assert ids(waiting)[-1] == ids(landed)[-1] == "newsgroup:after:T1"


def test_an_acts_group_before_the_run_gaining_a_new_first_action_leaves_the_id_as_it_was():
    one = talkacts.fold([asked("T1"), said("T1:s0"), did("T1:h2"), A])
    two = talkacts.fold([asked("T1"), said("T1:s0"), did("T1:h1", "2026-11-28T10:00:10Z"), did("T1:h2"), A])
    assert ids(one)[-1] == ids(two)[-1] == "newsgroup:after:T1"
    loose1 = talkacts.fold([did("T2:h2"), A])
    loose2 = talkacts.fold([did("T2:h1"), did("T2:h2"), A])
    assert ids(loose1)[-1] == ids(loose2)[-1] == "newsgroup:after:T2"


def test_the_message_before_the_run_going_away_leaves_the_id_as_it_was():
    both = talkacts.fold([asked("T1"), said("T1:s0"), said("T1:compare"), A])
    gone = talkacts.fold([asked("T1"), said("T1:s0"), A])
    assert ids(both)[-1] == ids(gone)[-1] == "newsgroup:after:T1"


def test_a_message_with_an_empty_id_does_not_make_a_second_start():
    blank = msg("", "agent", "No id", "2026-11-28T10:00:00Z")
    out = talkacts.fold([A, blank, B])
    gids = [i for i in ids(out) if i.startswith("newsgroup:")]
    assert gids[0] == "newsgroup:start" and len(gids) == 2 and len(set(gids)) == 2
