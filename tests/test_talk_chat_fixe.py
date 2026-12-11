"""The You news rule (docs/talk.md, "One thing at a time and the news"): You lists the waiting news lines, oldest first, up
to 40 at a time, then "and N more"; there is no summary and no model call; a read keeps the oldest waiting lines the page
drew and moves `looked_at` to the newest of them; a read that keeps nothing marks nothing read; kept lines keep their own
time and the newest 100 stay; any number of lines in one second drain; a kept line reads as it reads now.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

from gatekeeper import noteswrites, talkacts, talkchat, talknext, talknextwrites
from test_talk_chat import feed, full, fullpage  # noqa: F401
from test_talk_routes import Live, example, page, standin  # noqa: F401

SHOWN = talknext.SECTION["news_lines_max"]


def lines_of(n, text="Thing {i} happened.", one_second=False):
    return [{"id": f"event-{i:04d}", "kind": "k", "item": "i", "line": text.format(i=i),
             "at": "2026-11-28T10:00:00Z" if one_second else f"2026-11-28T{10 + i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}Z", "check": ""}
            for i in range(n)]


def patch_news(monkeypatch, count, text="Thing {i} happened.", one_second=False):
    """`talknext.news` reads `count[0]` lines the way the real one does with a skip list: at or after `looked_at`, not skipped, the
    oldest 40. The summary must never be asked for: it fails the test."""
    real = talknext.news

    def news(data, person, looked_at, project=None, skip=None):
        real(data, person, looked_at, project, skip)
        every = lines_of(count[0], text, one_second)
        mine = [l for l in every if l["at"] >= (looked_at or "") and l["id"] not in (skip or ())]
        return {"lines": mine[:SHOWN], "total": len(mine), "again": {l["id"]: l["line"] for l in every if l["id"] in (skip or ())}}
    monkeypatch.setattr(talknext, "news", news)

    def no_summary(self, lines):
        raise AssertionError("You asked for a summary")
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", no_summary)


def news_of(f):
    return [m for m in talkacts.flat(f["you"]["messages"]) if m["id"].startswith("news:")]


def things(f):
    return [m["text"] for m in news_of(f) if m["text"].startswith("Thing")]


def dock_read(p, f=None):
    """What the dock does: read You with the ids of the news lines it drew."""
    f = f or feed(p)
    status, got = p.post("/api/talk/chat/read", {"conversation": "you", "news": [m["id"] for m in news_of(f)]})
    assert status == 200, got
    return got


def drain(p, n, standin=None, limit=400):
    """Read while unread, as the dock does. Every line shows once (none goes and comes back) and the loop ends at unread 0."""
    ever, reads = set(), 0
    for _ in range(limit):
        f = feed(p)
        now = set(things(f))
        assert not ((ever - now) & now)
        ever |= now
        if f["you"]["unread"] == 0:
            return ever, reads, f
        dock_read(p, f)
        reads += 1
    raise AssertionError("the dock never stopped reading")


def test_105_150_and_1000_lines_drain_to_unread_zero_with_no_call_to_the_model(tabs_seven_off, fullpage, standin, monkeypatch):   # the cap alone: with tabs_seven on the notes add their own unread line (tests/test_talk_notes.py)
    for n in (105, 150, 1000):
        count = [n]
        patch_news(monkeypatch, count)
        talkchat.write_state(fullpage.copy, "jonathan", talkchat.empty_state())
        talknext.write_state(fullpage.copy, "jonathan", talknext.empty_state())
        calls = standin.calls
        f = feed(fullpage)
        assert things(f) == [f"Thing {i} happened." for i in range(SHOWN)] and news_of(f)[-1]["text"] == f"and {n - SHOWN} more"
        assert f["you"]["unread"] == 1                                                         # the shown lines are one folded group, unread while any line in it is; "and N more" is not counted
        ever, reads, last = drain(fullpage, n)
        assert ever == {f"Thing {i} happened." for i in range(n)} and reads == -(-n // SHOWN)  # every line shown, SHOWN a read
        assert last["you"]["unread"] == 0 and things(last) == [f"Thing {i} happened." for i in range(n - 100, n)]   # the newest 100 stay
        assert standin.calls == calls                                                           # You never calls the model


def notes_of(f):
    return [m for m in news_of(f) if m["id"].startswith(talkchat.NOTES_NEWS)]


def test_105_and_1000_lines_with_the_notes_on_add_one_notes_line_and_still_drain_to_unread_zero(fullpage, standin, monkeypatch):   # tabs_seven and notes_writer as shipped
    for n in (105, 1000):
        count = [n]
        patch_news(monkeypatch, count)
        talkchat.write_state(fullpage.copy, "jonathan", talkchat.empty_state())
        talknext.write_state(fullpage.copy, "jonathan", talknext.empty_state())
        noteswrites.seen_path(fullpage.copy, "jonathan").unlink(missing_ok=True)               # the notes are unseen again, as for a new person
        calls = standin.calls
        f = feed(fullpage)
        assert things(f) == [f"Thing {i} happened." for i in range(SHOWN)]
        notes = notes_of(f)
        assert len(notes) == 1 and news_of(f)[-1]["text"] == f"and {n - SHOWN} more"
        assert f["you"]["unread"] == 2                                                         # the folded group and the notes question card (no scoring card comes before it now); "and N more" does not count
        dock_read(fullpage, f)
        again = feed(fullpage)
        assert [m["id"] for m in notes_of(again)] == [notes[0]["id"]] and again["you"]["unread"] == 1   # kept like any read line, shown once, no longer unread: only the next 40 things wait, as one group (the notes card was read)
        ever, reads, last = drain(fullpage, n)
        assert ever == {f"Thing {i} happened." for i in range(n)} and last["you"]["unread"] == 0
        assert [m["id"] for m in notes_of(last)] == [notes[0]["id"]] and standin.calls == calls   # kept once, never new again, and You never calls the model


def test_150_lines_in_one_second_drain(fullpage, standin, monkeypatch):
    patch_news(monkeypatch, [150], one_second=True)
    ever, reads, last = drain(fullpage, 150)
    assert ever == {f"Thing {i} happened." for i in range(150)} and last["you"]["unread"] == 0 and reads == 4


def test_two_new_lines_a_round_never_make_a_read_line_vanish(fullpage, monkeypatch):
    count = [30]
    patch_news(monkeypatch, count)
    ever = set()
    for _ in range(12):
        f = feed(fullpage)
        now = set(things(f))
        assert ever <= now
        ever |= now
        dock_read(fullpage, f)
        count[0] += 2
    ever, _, last = drain(fullpage, count[0])
    assert set(things(last)) == {f"Thing {i} happened." for i in range(count[0])}


def test_reading_you_makes_no_model_call_and_a_drain_of_105_lines_ends_with_none_unread(fullpage, standin, monkeypatch):
    patch_news(monkeypatch, [105])                                                               # (a summary asked for here fails the test)
    ever, reads, last = drain(fullpage, 105)
    assert len(ever) == 105 and last["you"]["unread"] == 0 and standin.calls == 0


def test_a_read_that_keeps_nothing_marks_nothing_read(fullpage, monkeypatch):
    patch_news(monkeypatch, [10])
    f = feed(fullpage)
    before = f["you"]["unread"]
    status, got = fullpage.post("/api/talk/chat/read", {"conversation": "you", "news": ["news:event-0005"]})   # it drew none of the waiting lines
    assert status == 200 and talkchat.read_state(fullpage.copy, "jonathan")["news"] == [] and got["you"]["unread"] == before - 1   # the ten lines stay unread as one group; the notes question card is no news line, so any read marks it read
    assert talknext.read_state(fullpage.copy, "jonathan")["looked_at"] == ""
    fullpage.post("/api/talk/chat/read", {"conversation": "you", "news": ["news:event-0000", "news:event-0001", "news:event-0003"]})   # a gap: the run stops
    assert [k["id"] for k in talkchat.read_state(fullpage.copy, "jonathan")["news"]] == ["news:event-0000", "news:event-0001"]
    assert talknext.read_state(fullpage.copy, "jonathan")["looked_at"] == "2026-11-28T10:00:01Z"


def test_a_line_that_arrives_between_the_refresh_and_the_read_is_not_kept_or_counted_read(fullpage, monkeypatch):
    count = [3]
    patch_news(monkeypatch, count)
    f = feed(fullpage)
    count[0] = 4                                                                                 # it arrives now; the page drew three
    dock_read(fullpage, f)
    assert [k["id"] for k in talkchat.read_state(fullpage.copy, "jonathan")["news"]] == ["news:event-0000", "news:event-0001", "news:event-0002"]
    after = feed(fullpage)
    assert things(after)[-1] == "Thing 3 happened." and after["you"]["unread"] == 1


def test_the_news_trim_keeps_the_newest_100_by_time_and_remembers_the_tied_ids():
    state = talkchat.empty_state()
    state["news"] = [{"id": f"news:e{i:03d}", "at": f"2026-11-28T{10 + i // 60:02d}:{i % 60:02d}:00Z", "text": f"T{i}", "note": "", "buttons": []}
                     for i in range(100)]
    just = [{"id": f"news:n{i}", "at": "2026-11-28T09:00:00Z", "text": f"N{i}", "note": "", "buttons": []} for i in range(3)]   # older than all
    talkchat.keep_news(state, just, "", "2026-11-28T09:00:00Z")
    assert len(state["news"]) == 100                                                             # by time, the oldest go: here the just-kept are the oldest
    same = {**talkchat.empty_state(), "news": [{"id": f"news:s{i}", "at": "2026-11-28T10:00:00Z", "text": "x", "note": "", "buttons": []} for i in range(100)]}
    new = [{"id": f"news:t{i}", "at": "2026-11-28T10:00:00Z", "text": "y", "note": "", "buttons": []} for i in range(40)]
    talkchat.keep_news(same, new, "2026-11-28T10:00:00Z", "2026-11-28T10:00:00Z")
    kept = [k["id"] for k in same["news"]]
    assert len(kept) == 100 and all(f"news:t{i}" in kept for i in range(40))                    # at one time the oldest-kept go, not these
    assert len(same["tied"]["ids"]) == 40 and same["tied"]["at"] == "2026-11-28T10:00:00Z"


def test_a_kept_message_line_turns_from_has_not_heard_to_heard_at(fullpage, monkeypatch):
    unheard = "Jonathan sent matthew-codex-1 a message at 2026-11-28T11:00:00Z: “Hi”. It has not heard it yet."
    heard = "Jonathan sent matthew-codex-1 a message at 2026-11-28T11:00:00Z: “Hi”. It heard it at 2026-11-28T11:07:00Z."
    patch_news(monkeypatch, [1], text=unheard)
    f = feed(fullpage)
    assert "It has not heard it yet." in news_of(f)[0]["text"]
    dock_read(fullpage, f)
    patch_news(monkeypatch, [1], text=heard)                                                     # the same event, read again
    after = news_of(feed(fullpage))
    assert [m["id"] for m in after] == ["news:event-0000"] and "It heard it at " in after[0]["text"] and "has not heard" not in after[0]["text"]
