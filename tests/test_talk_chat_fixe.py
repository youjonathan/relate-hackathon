"""The You news rule (docs/talk.md, "One thing at a time and the news"): the news drains OLDEST first, four lines a read,
a read keeps what the page drew and moves `looked_at` to the newest line it showed, a summary in flight makes a read
keep nothing, the kept list trims by time, and a kept line reads as it reads now.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

from gatekeeper import talkchat, talknext, talknextwrites
from test_talk_chat import feed, full, fullpage  # noqa: F401
from test_talk_routes import Live, example, page, standin  # noqa: F401


def lines_of(n, text="Thing {i} happened."):
    return [{"id": f"event-{i:03d}", "kind": "k", "item": "i", "line": text.format(i=i), "at": f"2026-11-28T{10 + i // 60:02d}:{i % 60:02d}:00Z",
             "check": ""} for i in range(n)]


def patch_news(monkeypatch, count, summary=None, text="Thing {i} happened."):
    """`talknext.news` reads `count[0]` lines the way the real one does with a skip list: at or after `looked_at`, not skipped,
    the oldest 40; the summary is `summary(lines)` (default none, as with no key)."""
    real = talknext.news

    def news(data, person, looked_at, project=None, skip=None):
        real(data, person, looked_at, project, skip)
        every = lines_of(count[0], text)
        mine = [l for l in every if l["at"] >= (looked_at or "") and l["id"] not in (skip or ())]
        return {"lines": mine[:talknext.SECTION["news_lines_max"]], "total": len(mine),
                "again": {l["id"]: l["line"] for l in every if l["id"] in (skip or ())}}
    monkeypatch.setattr(talknext, "news", news)
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", lambda self, lines: summary(lines) if summary else {"state": "none"})


def news_of(f):
    return [m for m in f["you"]["messages"] if m["id"].startswith("news:")]


def things(f):
    return [m["text"] for m in news_of(f) if m["text"].startswith("Thing")]


def dock_read(p, f=None):
    """What the dock does: read You with the ids of the news lines it drew."""
    f = f or feed(p)
    status, got = p.post("/api/talk/chat/read", {"conversation": "you", "news": [m["id"] for m in news_of(f)]})
    assert status == 200, got
    return got


def drain(p, rounds=80, on_round=None):
    """Read while unread, as the dock does; returns every feed seen. No line shown once may go and come back."""
    ever, feeds = set(), []
    for i in range(rounds):
        f = feed(p)
        now = set(things(f))
        assert not (ever - now) & now, "a line came back"
        gone_before = ever - now
        assert not (gone_before & now)
        ever |= now
        feeds.append(f)
        if f["you"]["unread"] == 0:
            break
        dock_read(p, f)
        if on_round:
            on_round(i)
    return ever, feeds


def test_with_no_key_105_and_150_lines_drain_oldest_first_each_shown_once_to_unread_zero(fullpage, monkeypatch):
    for n in (105, 150):
        count = [n]
        patch_news(monkeypatch, count)
        talkchat.write_state(fullpage.copy, "maya", talkchat.empty_state())
        talknext.write_state(fullpage.copy, "maya", talknext.empty_state())
        f = feed(fullpage)
        assert things(f) == [f"Thing {i} happened." for i in range(4)]                         # the oldest four first
        assert [m["text"] for m in news_of(f)][-1] == f"and {n - 4} more"                         # "and N more" follows the lines it comes after
        seen, feeds = set(), []
        looked = ""
        for i in range(n):                                                                       # the pile drains four a read
            f = feed(fullpage)
            seen |= set(things(f))
            if f["you"]["unread"] == 0:
                break
            dock_read(fullpage, f)
            now = talknext.read_state(fullpage.copy, "maya")["looked_at"]
            assert now >= looked
            looked = now
        assert f["you"]["unread"] == 0 and seen == {f"Thing {i} happened." for i in range(n)}   # every line was shown, and the dock stops
        assert i == (n + 3) // 4 or i == n // 4
        last = things(f)
        assert last == [f"Thing {i} happened." for i in range(n - 100, n)]                         # the newest 100 are kept


def test_two_new_lines_a_round_never_make_a_read_line_vanish_and_the_pile_stays_drained(fullpage, monkeypatch):
    count = [30]
    patch_news(monkeypatch, count)
    ever = set()
    for r in range(12):
        f = feed(fullpage)
        now = set(things(f))
        assert not ((ever - now) & now)
        assert ever <= now or r > 0 and ever - now == set(), (r, sorted(ever - now))
        ever |= now
        dock_read(fullpage, f)
        count[0] += 2
    drain(fullpage)
    f = feed(fullpage)
    assert f["you"]["unread"] == 0 and set(things(f)) == {f"Thing {i} happened." for i in range(count[0])}


def test_a_summary_in_flight_makes_a_read_keep_nothing_and_the_ready_summary_moves_looked_at_past_what_it_covers(fullpage, monkeypatch):
    state = {"now": {"state": "working"}}
    patch_news(monkeypatch, [45], summary=lambda lines: state["now"])
    f = feed(fullpage)
    assert things(f) == [f"Thing {i} happened." for i in range(4)] and news_of(f)[-1]["text"] == "and 41 more"
    dock_read(fullpage, f)
    assert talkchat.read_state(fullpage.copy, "maya")["news"] == [] and talknext.read_state(fullpage.copy, "maya")["looked_at"] == ""
    assert things(feed(fullpage)) == [f"Thing {i} happened." for i in range(4)]                   # nothing was passed over, nothing is lost
    state["now"] = {"state": "ready", "sentences": [{"text": "Forty things happened.", "rests": [], "lines": []}], "reason": ""}
    f = feed(fullpage)
    assert [m["text"] for m in news_of(f)] == ["Forty things happened."] and f["you"]["unread"] >= 1
    dock_read(fullpage, f)
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == "2026-11-28T10:39:00Z"      # the last line the summary covers
    state["now"] = {"state": "none"}
    after = feed(fullpage)
    assert "Forty things happened." in [m["text"] for m in news_of(after)] and things(after)[:1] == ["Thing 40 happened."]


def test_a_failed_summary_follows_the_same_rule_as_no_key(fullpage, monkeypatch):
    patch_news(monkeypatch, [9], summary=lambda lines: {"state": "failed", "reason": "no"})
    f = feed(fullpage)
    assert things(f) == [f"Thing {i} happened." for i in range(4)]
    dock_read(fullpage, f)
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == "2026-11-28T10:03:00Z"
    assert things(feed(fullpage))[:8] == [f"Thing {i} happened." for i in range(8)][:8] and f["you"]["unread"] >= 1


def test_a_line_that_arrives_between_the_refresh_and_the_read_is_not_kept_or_counted_read(fullpage, monkeypatch):
    count = [3]
    patch_news(monkeypatch, count)
    f = feed(fullpage)
    assert things(f) == [f"Thing {i} happened." for i in range(3)]
    count[0] = 4                                                                                 # it arrives now; the page drew three
    dock_read(fullpage, f)
    kept = [k["id"] for k in talkchat.read_state(fullpage.copy, "maya")["news"]]
    assert kept == ["news:event-000", "news:event-001", "news:event-002"]
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == "2026-11-28T10:02:00Z"
    after = feed(fullpage)
    assert things(after)[-1] == "Thing 3 happened." and after["you"]["unread"] == 1


def test_the_kept_list_is_trimmed_by_time_keeping_the_newest_100():
    old = [{"id": f"news:e{i:03d}", "at": f"2026-11-28T{10 + i // 60:02d}:{i % 60:02d}:00Z", "text": f"T{i}", "note": "", "buttons": []} for i in range(100, 200)]
    state = {**talkchat.empty_state(), "news": old}
    older = [{"id": "news:early", "at": "2026-11-28T09:00:00Z", "text": "Early", "note": "", "buttons": []}]
    got = talkchat.kept_news([{**older[0], "buttons": []}], state, "2026-11-28T20:00:00Z")
    assert len(got) == 100 and "news:early" not in [k["id"] for k in got] and got[-1]["id"] == "news:e199"
    newer = {"id": "news:late", "at": "2026-11-28T23:00:00Z", "text": "Late", "note": "", "buttons": []}
    got = talkchat.kept_news([newer], state, "2026-11-28T23:30:00Z")
    assert len(got) == 100 and got[-1]["id"] == "news:late" and "news:e100" not in [k["id"] for k in got]


def test_a_kept_message_line_turns_from_has_not_heard_to_heard_at(fullpage, monkeypatch):
    unheard = "Maya sent theo-codex-1 a message at 2026-11-28T11:00:00Z: “Hi”. It has not heard it yet."
    heard = "Maya sent theo-codex-1 a message at 2026-11-28T11:00:00Z: “Hi”. It heard it at 2026-11-28T11:07:00Z."
    patch_news(monkeypatch, [1], text=unheard)
    f = feed(fullpage)
    assert "It has not heard it yet." in news_of(f)[0]["text"]
    dock_read(fullpage, f)
    patch_news(monkeypatch, [1], text=heard)   # the same event, read again: skipped as news, but its line now reads as it reads now
    after = news_of(feed(fullpage))
    assert [m["id"] for m in after] == ["news:event-000"] and "It heard it at 11:07." in after[0]["text"] and "has not heard" not in after[0]["text"]
