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
    assert [m["id"] for m in out] == ["newsgroup:news:a"]
    g = out[0]
    assert g["kind"] == "news" and g["from"] == "agent" and g["status"] == "ready" and g["buttons"] == [] and g["edit"] is None
    assert g["summary"] == g["text"] == "3 updates from the team"
    assert [m["id"] for m in g["lines"]] == ["news:a", "news:c", "news:b"] and g["at"] == B["at"]


def test_another_message_between_two_runs_splits_them_into_two_groups():
    out = talkacts.fold([A, C, me("m1", "2026-11-28T10:06:00Z"), B, line("d", "2026-11-28T10:07:00Z")])
    assert [m["id"] for m in out] == ["newsgroup:news:a", "m1", "newsgroup:news:b"]
    assert out[0]["summary"] == "2 updates from the team" and [m["id"] for m in out[2]["lines"]] == ["news:b", "news:d"]


def test_a_news_line_on_its_own_stays_a_single_line():
    out = talkacts.fold([me("m1", "2026-11-28T09:00:00Z"), A, me("m2", "2026-11-28T11:00:00Z")])
    assert out[1] is A and [m["id"] for m in out] == ["m1", "news:a", "m2"]


def test_the_and_n_more_lines_go_inside_the_group_and_count_by_their_n():
    more = line("more", "2026-11-28T10:05:00Z", text="and 4 more")
    more["id"] = "news:more"
    out = talkacts.fold([A, B, more])
    assert len(out) == 1 and [m["id"] for m in out[0]["lines"]] == ["news:a", "news:b", "news:more"]
    assert out[0]["summary"] == "6 updates from the team"
    one = talkacts.fold([A, more])
    assert one[0]["summary"] == "5 updates from the team"


def test_the_group_id_comes_from_the_first_line_so_it_is_the_same_on_the_next_read():
    assert talkacts.fold([A, B])[0]["id"] == talkacts.fold([A, B, C])[0]["id"] == "newsgroup:news:a"


def test_flat_gives_back_every_line_in_order_and_the_acts_of_an_acts_group_as_before():
    out = talkacts.fold([A, C, me("m1", "2026-11-28T10:06:00Z"), B, line("d", "2026-11-28T10:07:00Z")])
    assert [m["id"] for m in talkacts.flat(out)] == ["news:a", "news:c", "m1", "news:b", "news:d"]
    assert talkacts.flat([A]) == [A]


def test_a_tap_looks_through_flat_so_later_and_open_buttons_inside_a_fold_are_found():
    out = talkacts.fold([A, B])
    found = next(m for m in talkacts.flat(out) if m["id"] == "news:b")   # as talkchatwrites finds the message a tap names
    assert [b["id"] for b in found["buttons"]] == ["product", "later"]
    assert next(b for b in found["buttons"] if b["id"] == "later")["kind"] == "reply"
    assert all(m["id"] != "newsgroup:news:a" for m in talkacts.flat(out))


def test_a_feed_with_no_news_is_the_same_list_it_was():
    msgs = [me("m1", "2026-11-28T09:00:00Z"), me("m2", "2026-11-28T09:01:00Z")]
    assert talkacts.fold(msgs) is msgs
