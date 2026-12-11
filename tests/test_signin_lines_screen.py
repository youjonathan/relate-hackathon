"""The work list shows each of this laptop's own sign-ins' lines beside its reading (switch `signin_lines`,
src/gatekeeper/workstate.py and src/gatekeeper/app/screen-work.js). The state is tested on made-up rows and a made-up
`signins.json`; the screen goes through tests/js/app_harness.cjs and skips without node."""

import json
import re

import pytest

from gatekeeper import client, giveback, handout, signins, workstate
from test_screen_work import SI, SI2, run, text, answer
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy)
from test_work_state import built, SI_CLAUDE, SI_CODEX, seams

LINES = {"stop_new_at": 70, "give_back_at": 90, "starts": 3}


def copy_in(tmp_path, name="jonathan"):
    home = tmp_path / "home"
    copy = home / "copy"
    copy.mkdir(parents=True)
    (copy / "copy.toml").write_text(f'name = "{name}"\n', encoding="utf-8")
    return home, copy


def put(home, entries):
    (home / "signins.json").write_text(json.dumps(entries), encoding="utf-8")


def entry(tmp_path, tool, label, **kw):
    folder = tmp_path / f"{tool}-{label}"
    folder.mkdir(exist_ok=True)
    return {"tool": tool, "label": label, "folder": str(folder), **kw}


# ---- the state ------------------------------------------------------------------------------------------------

def test_off_the_answer_has_no_lines_key():
    assert all("lines" not in s for s in built()["signins"])


def test_on_each_row_carries_the_lines_given_or_none():
    ans = built(lines={SI_CLAUDE["id"]: LINES})
    assert [s["lines"] for s in ans["signins"]] == [LINES, None]


def test_own_lines_are_the_files_entries_for_this_copys_rows_only(tmp_path):
    home, copy = copy_in(tmp_path)
    put(home, [entry(tmp_path, "claude", "personal", **LINES), entry(tmp_path, "codex", "school")])
    mine = {**SI_CLAUDE, "copy": "jonathan"}
    other = {**SI_CODEX, "copy": "matthew"}   # same tool and label as an entry, but another laptop's row
    got = workstate.own_lines(copy, [mine, other])
    assert got == {mine["id"]: LINES}


def test_a_row_with_no_entry_gets_no_lines(tmp_path):
    home, copy = copy_in(tmp_path)
    put(home, [entry(tmp_path, "codex", "other")])
    assert workstate.own_lines(copy, [{**SI_CLAUDE, "copy": "jonathan"}]) == {}


def test_defaults_fill_an_entry_with_no_lines_of_its_own(tmp_path):
    home, copy = copy_in(tmp_path)
    put(home, [entry(tmp_path, "claude", "personal")])
    got = workstate.own_lines(copy, [{**SI_CLAUDE, "copy": "jonathan"}])
    assert got[SI_CLAUDE["id"]] == {"stop_new_at": signins.STOP_NEW_AT, "give_back_at": signins.GIVE_BACK_AT, "starts": signins.STARTS}


def test_an_unreadable_file_gives_no_lines_and_no_error(tmp_path):
    home, copy = copy_in(tmp_path)
    (home / "signins.json").write_text("not json", encoding="utf-8")
    assert workstate.own_lines(copy, [{**SI_CLAUDE, "copy": "jonathan"}]) == {}
    assert built(lines=workstate.own_lines(copy, [SI_CLAUDE]))["signins"][0]["lines"] is None


def test_the_route_follows_the_switch(example, monkeypatch):  # noqa: F811
    me = client.copy_name(example)
    home = example.parent
    rows = [{**SI_CLAUDE, "copy": me, "id": f"signin-{me}-aaaaaaaaaaaaaaaa"}, {**SI_CODEX, "copy": "elsewhere"}]
    put(home, [entry(home, "claude", "personal", **LINES), entry(home, "codex", "school", **LINES)])
    try:
        for on, expected in (("work_list,signin_lines", [LINES, None]), ("work_list", None)):
            monkeypatch.setenv("RELATE_SWITCHES_ON", on)
            page = Live(example)
            try:
                seams(monkeypatch, rows=rows)
                status, ans = page.get("/api/work")
            finally:
                page.stop()
            assert status == 200 and ans["ok"] is True
            if expected is None:
                assert all("lines" not in s for s in ans["signins"])
            else:
                assert [s["lines"] for s in ans["signins"]] == expected
    finally:
        (home / "signins.json").unlink(missing_ok=True)


# ---- the screen -----------------------------------------------------------------------------------------------

def test_the_screen_shows_the_lines_beside_a_row_that_has_them():
    out = run(answer(signins=[{**SI, "lines": LINES}, {**SI2, "lines": None}]))
    rows = dict(re.findall(r'<li class="wk-row wk-signin" data-signin="([^"]+)">(.*?)</li>', out["screen"], re.S))
    assert "takes nothing new at 70%, gives back at 90%" in text(rows[SI["id"]])
    assert "takes nothing new" not in text(rows[SI2["id"]])


def test_a_row_without_lines_shows_what_it_showed_before():
    out = run(answer(signins=[SI, SI2]))
    assert "takes nothing new" not in text(out["screen"]) and "wk-lines" not in out["screen"]
