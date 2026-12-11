"""What the Notes screen held, said in Talk (src/gatekeeper/talkchat.py `notes_news`, `notes_item`, talkchatwrites.py; docs/talk.md
"The notes, in Talk"): lines in You about what changed in the notes, and a waiting card for each question not decided yet.
Only while `tabs_seven` and `notes_writer` are on. The pure parts run on handmade inputs; the routes on a real copy with
real Notes edits, a page server in this process on a port the system gives (never 8770), the model a stand-in."""

from gatekeeper import notesrecords, noteswrites, talkacts, talkchat, talknext
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture `team` uses)
from test_notes_writes import team  # noqa: F401  (a signed copy with a page server for jonathan)
from test_talk_records import world  # noqa: F401  (the copies `team` is built on)
from test_talk_chat import by_id, feed, reply
from test_talk_chat_fixe import dock_read, patch_news, things
from test_talk_routes import standin  # noqa: F401  (the stand-in for Anthropic `team` uses)

Q1, Q2 = "Who pays for the cloud?", "Does the clipboard keep images?"


def edit(id_, who, undecided, at):
    return {"id": id_, "at": at, "by": "matthew", "who": who, "undecided": undecided, "said": "x", "from": "y", "seq": 1, "turn": ""}


EDITS = [edit("notesedit-a", ["Teams"], [Q1], "2026-12-10T10:00:00Z"),
         edit("notesedit-b", ["Teams", "Clubs"], [Q1, Q2], "2026-12-10T11:00:00Z"),
         edit("notesedit-c", ["Clubs"], [Q2], "2026-12-10T12:00:00Z")]


def inputs(notes, **kw):
    return talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[],
                           people=[], decided={}, notes=notes, **kw)


# ---- the words, on handmade inputs ---------------------------------------------------------------------

def test_a_news_line_names_what_was_added_and_what_went_under_each_section():
    got = talkchat.notes_news({"edits": EDITS, "seen": {"edit": "notesedit-b", "version": "", "at": ""}})
    assert [(m["id"], m["text"], m["at"]) for m in got] == [(
        "news:notes-notesedit-c", "The notes changed: gone “Teams” under Who it is for; gone “" + Q1 + "” under Not decided yet.",
        "2026-12-10T12:00:00Z")]
    both = talkchat.notes_news({"edits": EDITS, "seen": {"edit": "notesedit-a", "version": "", "at": ""}})
    assert both[0]["text"] == "The notes changed: added “Clubs” under Who it is for; added “" + Q2 + "” under Not decided yet."
    assert [m["id"] for m in both] == ["news:notes-notesedit-b", "news:notes-notesedit-c"]


def test_no_mark_says_the_newest_edit_and_an_empty_mark_says_them_all_and_an_edit_that_changed_neither_says_nothing():
    assert [m["id"] for m in talkchat.notes_news({"edits": EDITS, "seen": None})] == ["news:notes-notesedit-c"]
    assert len(talkchat.notes_news({"edits": EDITS, "seen": {"edit": "", "version": "", "at": ""}})) == 3
    same = EDITS + [edit("notesedit-d", ["Clubs"], [Q2], "2026-12-10T13:00:00Z")]
    assert [m["id"] for m in talkchat.notes_news({"edits": same, "seen": {"edit": "notesedit-b", "version": "", "at": ""}})] == ["news:notes-notesedit-c"]
    assert talkchat.notes_news(None) == [] and talkchat.notes_news({"edits": [], "seen": None}) == []


def test_the_card_carries_the_question_waiting_for_you_and_two_buttons():
    item = talkchat.notes_item(inputs({"edits": EDITS[:2], "seen": None}))
    assert item.text == "Not decided yet: " + Q1 and item.note == "Waiting for you." and item.id == talkchat.notes_id(Q1)
    assert [(b["id"], b["label"], b["kind"]) for b in item.buttons] == [("talk", "Talk about it", "fill"), ("notyet", "Not yet", "reply")]
    assert item.buttons[0]["text"] == Q1 and item.after == 1
    assert item.for_people == ["jonathan"] and talkchat.conversation_of(item.for_people, "jonathan") == "you"   # for the person, not the team


def test_a_hidden_question_stays_hidden_and_the_next_shows_and_a_dropped_one_goes():
    inp = inputs({"edits": EDITS[:2], "seen": None})
    inp.state["held"][talkchat.notes_id(Q1)] = "notyet"
    assert talkchat.notes_item(inp).id == talkchat.notes_id(Q2)
    inp.state["held"][talkchat.notes_id(Q2)] = "notyet"
    assert talkchat.notes_item(inp) is None
    assert talkchat.notes_item(inputs({"edits": [edit("n", [], [], "2026-12-10T10:00:00Z")], "seen": None})) is None


def test_the_other_items_keep_their_place_and_with_no_notes_the_feed_is_as_it_was():
    assert talkchat.ITEM_BUILDERS[-1] is talkchat.notes_item and talkchat.ITEM_BUILDERS[-2] is talkchat.invite_item and len(talkchat.ITEM_BUILDERS) == 4
    base = talkchat.build(inputs(None))
    withnotes = talkchat.build(inputs({"edits": EDITS, "seen": None}))
    assert base["you"]["messages"] == [] and base["team"]["messages"] == []
    assert [m["id"] for m in talkacts.flat(withnotes["you"]["messages"])] == ["news:notes-notesedit-c", talkchat.notes_id(Q2) + ":q"]   # the card is for the person: it sits in You, after the news
    assert withnotes["team"]["messages"] == []


# ---- on a real copy ------------------------------------------------------------------------------------

def record(world, who, undecided, by="matthew"):
    eid = notesrecords.record_edit(world.laptop, {"by": by, "who": who, "undecided": undecided, "said": "Changed.", "from": "elsewhere"}, by, None)
    from gatekeeper.pagedata import PageData
    data = PageData(world.laptop)
    try:
        wait_for(lambda: any(e["id"] == eid for e in notesrecords.read_edits(data)) or None, "the edit to show")
    finally:
        data.close()
    return eid


def news_lines(f):
    return [m for m in talkacts.flat(f["you"]["messages"]) if m["id"].startswith("news:notes-")]


def notes_lines(f, conv):
    return [m for m in talkacts.flat(f[conv]["messages"]) if m["id"].startswith(("news:notes-", "notes:"))]


def test_a_new_edit_is_one_news_line_that_reading_keeps_and_the_notes_seen_mark_moves(team):
    world, page, _ = team
    first = record(world, ["Teams"], [])
    second = record(world, ["Teams"], [Q1])
    f = feed(page)
    [line] = news_lines(f)
    assert line["id"] == f"news:notes-{second}" and line["text"] == f"The notes changed: added “{Q1}” under Not decided yet."
    assert f["you"]["unread"] >= 1
    dock_read(page, f)   # the dock sends every news line it drew (the signed version's too, older than the notes line): a read keeps the run from the oldest with no gap
    assert noteswrites.read_seen(world.laptop, "jonathan")["edit"] == second
    f = feed(page)
    [kept] = news_lines(f)
    assert kept["id"] == line["id"] and f["you"]["unread"] == 0   # shown once, kept, never again as new
    status, notes = page.get("/api/notes")
    assert status == 200 and notes["seen"]["edit"] == second and first != second


def test_a_question_is_a_card_not_yet_hides_that_one_and_a_dropped_question_goes(team):
    world, page, _ = team
    record(world, ["Teams"], [Q1, Q2])
    q = by_id(feed(page), "you", talkchat.notes_id(Q1) + ":q")
    assert by_id(feed(page), "team", talkchat.notes_id(Q1) + ":q") is None   # the card is for the person, not the team
    assert q["text"] == "Not decided yet: " + Q1 + " Type your own words to talk about it, or reply with not yet." and q["note"].startswith("Waiting for you.")
    assert [b["label"] for b in q["buttons"]] == ["Talk about it", "Not yet"]
    status, got = reply(page, q["id"], "notyet")
    assert status == 200, got
    f = feed(page)
    assert by_id(f, "you", talkchat.notes_id(Q1) + ":q") is None and by_id(f, "you", talkchat.notes_id(Q2) + ":q") is not None
    record(world, ["Teams"], [Q1])   # the writer drops Q2 (decided): its card goes; Q1 stays hidden
    f = feed(page)
    assert [m["id"] for m in notes_lines(f, "team")] == [] and by_id(f, "you", talkchat.notes_id(Q2) + ":q") is None
    record(world, ["Teams"], [Q1, "A brand new question?"])
    assert by_id(feed(page), "you", talkchat.notes_id("A brand new question?") + ":q") is not None


def test_a_notes_edit_newer_than_the_waiting_news_never_moves_looked_at_past_lines_not_shown(team, monkeypatch):
    world, page, _ = team
    patch_news(monkeypatch, [60])   # 60 waiting news lines, 40 of them drawn; the notes edit below is newer than line 50
    record(world, ["Teams"], [Q1])
    f = feed(page)
    assert things(f) == [f"Thing {i} happened." for i in range(40)] and len(news_lines(f)) == 1
    dock_read(page, f)
    assert talknext.read_state(world.laptop, "jonathan")["looked_at"] == "2026-11-28T10:00:39Z"   # line 39, not the edit's time
    f = feed(page)
    assert {f"Thing {i} happened." for i in range(40, 60)} <= set(things(f)) and f["you"]["unread"] == 1   # the 20 lines are one folded group, unread while any is


def test_the_notes_lines_never_set_the_time_a_read_moves_looked_at_to():
    news = [talkchat.msg("news:event-1", "agent", "a", "2026-11-28T10:00:01Z"), talkchat.msg("news:notes-x", "agent", "n", "2026-12-10T10:00:00Z")]
    ids, upto = talkchat.read_news(news, None)
    assert ids == ["news:event-1", "news:notes-x"] and upto == "2026-11-28T10:00:01Z"
    assert talkchat.read_news(news[1:], None) == (["news:notes-x"], "")


def test_with_tabs_seven_off_talk_says_nothing_of_the_notes(team, tabs_seven_off):
    world, page, _ = team
    record(world, ["Teams"], [Q1])
    f = feed(page)
    assert notes_lines(f, "you") == [] and notes_lines(f, "team") == []


def test_with_notes_writer_off_talk_says_nothing_of_the_notes(team, notes_writer_off):
    world, page, _ = team
    record(world, ["Teams"], [Q1])
    f = feed(page)
    assert notes_lines(f, "you") == [] and notes_lines(f, "team") == []
