"""The part reports in Talk's "Since you last looked" (switch `part_reports`): `talknext.news` lists them first, newest first,
and never gives them to the model; `GET /api/reports/<id>` reads one in full; the Talk panel (talk-next.js) and the dock's
You conversation (talkchat.py, talk-chat.js) show the line first and open the report. Reports are recorded through a real
running `up` as `test_partreport.py` does; the page server is a real one in this process on a port the system gives; the
screens run in node through tests/js/app_harness.cjs on made-up answers. No model, no key, no network.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import time

import pytest

from gatekeeper import handout, partreport, switches, talkchat, talknext, talknextwrites
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_giveback import one_copy, read  # noqa: F401
from test_handout_records import CAL, world  # noqa: F401  (the `world` fixture)
from test_partreport import BRANCH, args, no_secrets  # noqa: F401
from test_pageserver import run_app
from test_screen_talknext import NEXT, block, go as go_next, nline, news, nxt
from test_screen_product import text
from test_talk_chat_screen import CHAT, draw, msg, feed as chat_feed
from test_talk_routes import Live

ON = "talk,work_list,part_reports"
PERSON = "jonathan"


def ids_of(lines):
    return [l["id"] for l in lines]


@pytest.fixture
def team(world, ups, monkeypatch, no_secrets):
    """One copy with an ordinary event before the reports (a hand-off), then three reports (done, given back, failed) one
    second apart, oldest first; the switch is on. Returns (ids oldest first, the copy)."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)
    one_copy(world, ups)
    handout.record(world.laptop, CAL, "laptop", "chosen")
    made = []
    for end in ("done", "given-back", "failed"):
        time.sleep(1.1)
        made.append(partreport.record(world.laptop, **args(end=end, text=f"# {end}\n\nWhat is left: nothing.", title=f"Calendar {end}")))
    return made, world.laptop


def news_of(root, looked_at="", skip=None):
    data = PageData(root)
    try:
        return talknext.news(data, PERSON, looked_at, None, skip)
    finally:
        data.close()


# ---- the news ----------------------------------------------------------------------------------

def test_the_three_reports_come_first_newest_first_then_the_other_lines_as_before_and_total_counts_only_those(team):
    made, root = team
    found = news_of(root)
    lines = found["lines"]
    assert ids_of(lines[:3]) == [f"report:{r}" for r in reversed(made)]
    assert [(l["kind"], l["item"], l["report"]) for l in lines[:3]] == [("PartReport", r, r) for r in reversed(made)]
    every = {r["id"]: r for r in read(root, partreport.every)}
    assert [l["line"] for l in lines[:3]] == [partreport.line(every[r]) for r in reversed(made)]
    assert all(l["check"] == talknext.CHECK_NONE and l["shown"] is False for l in lines[:3])   # no demo step shows the part
    rest = lines[3:]
    assert rest and not any("report" in l or l["kind"] == "PartReport" for l in rest)
    assert any(l["id"].startswith("handout:") for l in rest)
    assert found["total"] == len(rest) and found["reports_more"] == 0


def test_the_models_facts_and_the_summary_never_hold_a_report_line(team, monkeypatch):
    made, root = team
    monkeypatch.setitem(talknext.SECTION, "news_shown", 1)   # two or more other lines: the summary is asked for
    asked = []
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", lambda self, lines: asked.append(list(lines)) or {"state": "working"})
    data = PageData(root)
    try:
        answer = talknextwrites.TalkNextWrites(root, PERSON, data).news("")
    finally:
        data.close()
    assert len(asked) == 1 and asked[0] and not any(l["id"].startswith("report:") or l.get("report") for l in asked[0])
    assert not any("report" in f["key"] for f in talknext.news_facts(asked[0]))
    assert ids_of(answer["lines"][:3]) == [f"report:{r}" for r in reversed(made)] and [l["report"] for l in answer["lines"][:3]] == list(reversed(made))
    assert len(answer["lines"]) == 3 + 1 and answer["more"] == len(asked[0]) - 1 and answer["reports_more"] == 0
    assert "report" not in answer["lines"][3]


def test_a_report_before_looked_at_is_not_news_and_the_skip_path_skips_it_like_any_line(team):
    made, root = team
    ats = {r["id"]: r["at"] for r in read(root, partreport.every)}
    assert len({ats[r] for r in made}) == 3
    after_two = news_of(root, looked_at=ats[made[1]])["lines"]
    assert [l["report"] for l in after_two if l.get("report")] == [made[2]]
    assert news_of(root, looked_at=ats[made[2]])["lines"] == []   # at the very second of looking: not after it
    # the dock's own read: an event at exactly looked_at still counts, unless it is skipped
    mine = news_of(root, looked_at=ats[made[1]], skip=set())
    assert [l["report"] for l in mine["lines"] if l.get("report")] == [made[2], made[1]]
    skipped = news_of(root, looked_at=ats[made[1]], skip={f"report:{made[1]}"})
    assert [l["report"] for l in skipped["lines"] if l.get("report")] == [made[2]]
    assert skipped["again"][f"report:{made[1]}"] == partreport.line(next(r for r in read(root, partreport.every) if r["id"] == made[1]))
    nothing = news_of(root, skip={f"report:{r}" for r in made})
    assert not [l for l in nothing["lines"] if l.get("report")] and len(nothing["again"]) == 3


def test_more_than_the_cap_of_report_lines_are_counted_not_shown(team, monkeypatch):
    made, root = team
    monkeypatch.setattr(talknext, "REPORT_LINES_MAX", 2)
    found = news_of(root)
    assert [l["report"] for l in found["lines"] if l.get("report")] == [made[2], made[1]] and found["reports_more"] == 1
    mine = news_of(root, skip=set())   # the dock reads the oldest first, as it does for every line, and shows them newest first
    assert [l["report"] for l in mine["lines"] if l.get("report")] == [made[1], made[0]] and mine["reports_more"] == 1


def test_off_the_news_is_what_it_is_today_no_report_line_and_no_new_key(team, part_reports_off, monkeypatch):
    made, root = team
    monkeypatch.setenv("RELATE_SWITCHES_ON", ON)   # the off fixture cleared it after the team was made
    on_found = news_of(root)
    assert ids_of(on_found["lines"][:3]) == [f"report:{r}" for r in reversed(made)] and on_found["lines"][3:]
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)   # the fixture's own switch file says part_reports is off
    assert not switches.is_on("part_reports", root)
    off = news_of(root)
    assert set(off) == {"lines", "total", "again"} and off["lines"] == on_found["lines"][3:] and off["total"] == on_found["total"]
    assert all("report" not in l for l in off["lines"])
    data = PageData(root)
    try:
        w = talknextwrites.TalkNextWrites(root, PERSON, data)
        assert set(w.news("")) == {"lines", "summary", "more", "looked_at"}
        assert set(w.chat_news("", data, set())) == {"lines", "more", "more_at", "kept_lines", "looked_at"}
        assert all("report" not in l for l in w.chat_news("", data, set())["lines"])
    finally:
        data.close()


# ---- the route ---------------------------------------------------------------------------------

def test_the_route_reads_one_report_in_full_and_refuses_an_unknown_id(team):
    made, root = team
    page = Live(root, PERSON)
    try:
        status, got = page.get(f"/api/reports/{made[1]}")
        saved = next(r for r in read(root, partreport.every) if r["id"] == made[1])
        assert status == 200 and got == {"ok": True, **{k: saved[k] for k in ("id", "at", "end", "by", "title", "part", "branch", "commit", "tests", "text", "note")},
                                         "helper": saved["helper"] or "", "line": partreport.line(saved)}
        assert got["end"] == "given-back" and got["branch"] == BRANCH and got["tests"] == "3 passed" and got["text"].startswith("# given-back")
        status, bad = page.get("/api/reports/partreport-laptop-0000000000000000")
        assert status == 404 and bad == {"ok": False, "reason": "There is no such report."}
        assert page.get("/api/reports/")[0] == 404 and page.request("POST", f"/api/reports/{made[0]}", {})[0] == 405
        assert "/api/reports/<id>" in __import__("gatekeeper.pageserver", fromlist=["x"]).ADDRESSES
    finally:
        page.stop()


def test_off_the_route_is_an_unknown_address(team, off, part_reports_off, monkeypatch):
    made, root = team
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,work_list")   # talk on, part_reports off
    page = Live(root, PERSON)
    try:
        got, want = page.request("GET", f"/api/reports/{made[0]}"), page.request("GET", f"/api/nothing-here/{made[0]}")
        assert got[0] == want[0] == 404 and got[2] == want[2]
        monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,part_reports")   # talk off: the Talk box's addresses are unknown, so is this one
        got = page.request("GET", f"/api/reports/{made[0]}")
        assert got[0] == 404 and got[2] == want[2]
    finally:
        page.stop()


# ---- the dock's You conversation -----------------------------------------------------------------

def test_the_dock_lists_the_report_lines_first_newest_first_each_with_its_open_button_and_a_read_keeps_them(team):
    made, root = team
    page = Live(root, PERSON)
    try:
        status, f = page.get("/api/talk/chat")
        assert status == 200
        news_msgs = [m for m in f["you"]["messages"] if m["id"].startswith("news:")]
        assert [m["id"] for m in news_msgs[:3]] == [f"news:report:{r}" for r in reversed(made)]
        assert all(any(b == {"id": "report", "label": partreport.OPEN_REPORT, "kind": "report"} for b in m["buttons"]) for m in news_msgs[:3])
        assert not any(m["id"].startswith("news:report:") for m in news_msgs[3:]) and news_msgs[3:]
        assert f["you"]["unread"] == len(news_msgs)
        status, after = page.post("/api/talk/chat/read", {"conversation": "you", "news": [m["id"] for m in news_msgs]})
        assert status == 200 and after["you"]["unread"] == 0
        kept = [m["id"] for m in after["you"]["messages"] if m["id"].startswith("news:")]
        assert kept[:3] == [f"news:report:{r}" for r in reversed(made)]
    finally:
        page.stop()


def test_off_the_dock_has_no_report_line(team, part_reports_off, monkeypatch):
    made, root = team
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,work_list")
    page = Live(root, PERSON)
    try:
        f = page.get("/api/talk/chat")[1]
        assert not any("report" in m["id"] for m in f["you"]["messages"])
        assert [m["id"] for m in f["you"]["messages"] if m["id"].startswith("news:")]   # the other news is there as it was
    finally:
        page.stop()


# ---- the Talk panel (talk-next.js) -----------------------------------------------------------------

REPORT = {"ok": True, "id": "partreport-laptop-aaaaaaaaaaaaaaaa", "at": "2026-12-10T03:04:05Z", "end": "done", "by": "helper", "title": "Calendar view",
          "part": "choice-laptop-cal", "branch": "overnight/r1/01-cal", "commit": "abc1234", "tests": "3 passed",
          "text": "# Calendar\n\nDone: the grid <b>bold</b>.\n\n## What is left\n\nNothing.", "note": "", "helper": "helper 02",
          "line": "helper 02 finished “Calendar view” at 2026-12-10T03:04:05Z"}


def rline(rid, line, at):
    return {**nline(f"report:{rid}", line, at), "report": rid}


PANEL = news([rline("partreport-laptop-bbbbbbbbbbbbbbbb", "A helper gave back “Reader” at 2026-12-10T03:30:00Z", "2026-12-10T03:30:00Z"),
              rline(REPORT["id"], REPORT["line"], REPORT["at"]),
              nline("change:v2", "Emma made a change at 2026-12-06T11:02:00Z: “Drop Account sign-in”", "2026-12-06T11:02:00Z")])


def test_the_panel_shows_the_report_lines_first_each_with_a_button_and_the_other_lines_after():
    html = block(go_next(nxt(news=PANEL)))
    said = text(html)
    assert said.startswith("Since you last looked A helper gave back “Reader” at 03:30 Open the report helper 02 finished “Calendar view” at 03:04 Open the report Emma made a change")
    assert html.count('data-tn="report"') == 2 and 'data-id="partreport-laptop-aaaaaaaaaaaaaaaa"' in html


def test_the_panel_summary_and_and_n_more_come_after_the_report_lines_and_a_cap_is_said():
    sentence = {"text": "Emma changed the sign-in.", "rests": ["change:v2"], "lines": [{"line": "Emma made a change", "check": ""}]}
    n = news(PANEL["lines"], {"state": "ready", "reason": "", "sentences": [sentence]}, more=5)
    n["reports_more"] = 4
    said = text(block(go_next(nxt(news=n))))
    assert said.startswith("Since you last looked A helper gave back “Reader” at 03:30 Open the report helper 02 finished “Calendar view” at 03:04 Open the report and 4 more reports Emma changed the sign-in.")


def test_a_click_reads_the_report_and_shows_its_text_branch_commit_and_tests_as_plain_text_and_close_closes_it():
    step = {"click": {"attrs": {"data-tn": "report", "data-id": REPORT["id"]}}}
    out = go_next(nxt(news=PANEL), steps=[step], extra={f"/api/reports/{REPORT['id']}": REPORT})
    html = block(out)
    assert f"/api/reports/{REPORT['id']}" in out["fetched"]
    assert "&lt;b&gt;bold&lt;/b&gt;" in html and "<b>" not in html and '<pre class="tn-rtext">' in html
    assert "Branch: overnight/r1/01-cal. Last commit: abc1234. Last test result: 3 passed" in text(html) and ">Close<" in html
    assert html.count('data-tn="report"') == 1   # the opened line shows its report in place of its button
    closed = go_next(nxt(news=PANEL), steps=[step, {"click": {"attrs": {"data-tn": "rclose"}}}], extra={f"/api/reports/{REPORT['id']}": REPORT})
    assert "tn-rtext" not in block(closed) and block(closed).count('data-tn="report"') == 2


def test_a_report_that_cannot_be_read_says_so_in_one_line():
    step = {"click": {"attrs": {"data-tn": "report", "data-id": REPORT["id"]}}}
    out = go_next(nxt(news=PANEL), steps=[step], extra={f"/api/reports/{REPORT['id']}": {"$status": 404, "$body": {"ok": False, "reason": "There is no such report."}}})
    assert "The report could not be opened. Try again." in text(block(out)) and "tn-rtext" not in block(out)


def test_the_panel_without_report_lines_is_as_it_was():
    html = block(go_next(nxt(news=news([nline("change:v2", "Emma made a change", "2026-12-06T11:02:00Z")]))))
    assert "data-tn=\"report\"" not in html and "Open the report" not in html


# ---- the dock's chat (talk-chat.js) -----------------------------------------------------------------

def report_msg(rid=REPORT["id"]):
    return msg(f"news:report:{rid}", REPORT["line"], buttons=[{"id": "report", "label": "Open the report", "kind": "report", "href": ""}])


def test_the_chat_opens_a_report_under_its_line_with_plain_text_and_closes_it():
    f = chat_feed(you=[report_msg(), msg("news:change:v2", "Emma made a change")])
    first = "window.__f = %s; App.talkChat(document.getElementById('scr'), 'you', window.__f, function () {}); 1" % json.dumps(f)
    click_open = {"click": {"attrs": {"data-tc-report": REPORT["id"]}, "tag": "BUTTON"}}
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}, f"/api/reports/{REPORT['id']}": REPORT}, "steps": [
        {"eval": first}, click_open, {"click": {"attrs": {"data-tc-rclose": REPORT["id"]}, "tag": "BUTTON"}}]}, CHAT)
    shut, opened, closed = out["steps"][:3]
    assert out["fetched"].count(f"/api/reports/{REPORT['id']}") == 1
    assert 'data-tc-report="%s"' % REPORT["id"] in shut["els"]["scr"] and "tc-rtext" not in shut["els"]["scr"]
    html = opened["els"]["scr"]
    assert "tc-rtext" in html and "&lt;b&gt;bold&lt;/b&gt;" in html and "<b>" not in html
    assert "Last commit: abc1234. Last test result: 3 passed" in text(html) and "01-cal" in html and "data-tc-rclose" in html
    assert "tc-rtext" not in closed["els"]["scr"] and 'data-tc-report="%s"' % REPORT["id"] in closed["els"]["scr"]


# ---- no line is ever skipped: the dock draws reports and other lines from one oldest-first pool ------------------

def fake_events(monkeypatch, n_others, n_reports, last="message"):
    """`n_others` ordinary events a minute apart from 01:00 and `n_reports` reports likewise; `last` puts one more event
    ("message") or one more report ("report") at 06:00. Returns (ids of the other lines, ids of the reports)."""
    def at(i):
        return f"2026-12-10T{1 + i // 60:02d}:{i % 60:02d}:00Z"
    others = [{"id": f"message:o{i:03d}", "kind": "Agent", "item": f"o{i:03d}", "line": f"Event {i}.", "at": at(i), "parts": []}
              for i in range(n_others)]
    reports = [{"id": f"report:r{i:03d}", "kind": "PartReport", "item": f"r{i:03d}", "line": f"Report {i}.", "at": at(i), "parts": [],
                "report": f"r{i:03d}"} for i in range(n_reports)]
    late = "2026-12-10T06:00:00Z"
    if last == "message":
        others.append({"id": "message:late", "kind": "Agent", "item": "late", "line": "A late message.", "at": late, "parts": []})
    else:
        reports.append({"id": "report:late", "kind": "PartReport", "item": "late", "line": "A late report.", "at": late, "parts": [], "report": "late"})
    monkeypatch.setattr(talknext, "build_events", lambda *a, **k: list(others))
    monkeypatch.setattr(talknext, "report_events", lambda data: list(reports))
    monkeypatch.setattr(talknext, "stale_events", lambda *a, **k: [])
    return [e["id"] for e in others], [e["id"] for e in reports]


NOTES = ("news:more", talkchat.MORE_REPORTS_ID)


def read_until_nothing_new(root, rounds=8):
    """Open the dock and read You again and again, the page sending every news line it drew; returns, for each open, the
    news ids drawn that had not been drawn before. (A read's own answer already draws the next lines, so what a read
    keeps is not counted from its answer: the next open counts it.)"""
    page = Live(root, PERSON)
    got, have = [], set()
    try:
        for _ in range(rounds):
            status, f = page.get("/api/talk/chat")
            assert status == 200
            drawn = [m["id"] for m in f["you"]["messages"] if m["id"].startswith("news:") and m["id"] not in NOTES]
            new = [i for i in drawn if i not in have]
            if not new:
                break
            have.update(new)
            got.append(new)
            status, _ = page.post("/api/talk/chat/read", {"conversation": "you", "news": drawn})
            assert status == 200
    finally:
        page.stop()
    return got


def test_news_draws_the_oldest_from_one_pool_so_everything_left_out_is_newer_than_everything_drawn(team, monkeypatch):
    _, root = team
    fake_events(monkeypatch, 50, 1, last="report")   # 50 events and a report from 01:00, one more report at 06:00
    found = news_of(root, skip=set())
    drawn = ids_of(found["lines"])
    assert "report:late" not in drawn   # the 06:00 report waits behind the events it is newer than
    assert len([i for i in drawn if not i.startswith("report:")]) == talknext.SECTION["news_lines_max"] and found["reports_more"] == 1
    assert found["total"] == 50
    assert max(l["at"] for l in found["lines"]) < "2026-12-10T06:00:00Z"   # a read that moves looked_at to the newest drawn skips nothing


def test_case_a_fifty_events_and_a_late_report_every_line_is_shown_once_over_the_reads(team, monkeypatch):
    _, root = team
    others, reports = fake_events(monkeypatch, 50, 0, last="report")
    got = read_until_nothing_new(root)
    flat = [i for g in got for i in g]
    assert sorted(flat) == sorted(f"news:{i}" for i in others + reports) and len(flat) == len(set(flat))
    assert len(got) >= 2 and len(got[0]) <= talknext.SECTION["news_lines_max"]   # the 50 events do not fit one read


def test_case_b_twenty_five_reports_and_a_late_message_every_line_is_shown_once_over_the_reads(team, monkeypatch):
    _, root = team
    others, reports = fake_events(monkeypatch, 0, 25, last="message")
    got = read_until_nothing_new(root)
    flat = [i for g in got for i in g]
    assert sorted(flat) == sorted(f"news:{i}" for i in others + reports) and len(flat) == len(set(flat))
    assert len(got) >= 2 and len(got[0]) == talknext.REPORT_LINES_MAX   # the first read draws the oldest 20 reports, the late message waits


def test_the_dock_says_how_many_reports_it_left_out_right_after_the_reports_shown(team, monkeypatch):
    _, root = team
    fake_events(monkeypatch, 3, 25, last="message")
    page = Live(root, PERSON)
    try:
        status, f = page.get("/api/talk/chat")
        assert status == 200
        ids = [m["id"] for m in f["you"]["messages"]]
        shown = [i for i in ids if i.startswith(talkchat.REPORT_ID)]
        note = [m for m in f["you"]["messages"] if m["id"] == talkchat.MORE_REPORTS_ID]
        assert len(shown) == talknext.REPORT_LINES_MAX and len(note) == 1
        assert note[0]["text"] == partreport.AND_MORE_REPORTS.format(n=25 - len(shown), s="s")
        assert ids.index(talkchat.MORE_REPORTS_ID) == ids.index(shown[-1]) + 1
        assert f["you"]["unread"] == len([i for i in ids if i.startswith("news:") and i not in NOTES])
    finally:
        page.stop()
