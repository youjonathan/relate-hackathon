"""A crew job's Agent (tool `research.CREW_TOOL`) is not a helper that works or hears: the sorting,
`GET /api/helpers`, `./try`'s sections and every "N of M have heard" count skip it (docs/sorting.md)."""

import shutil
from pathlib import Path

import relate

from gatekeeper import research, sorting, trycmd
from gatekeeper.pagedata import PageData
from gatekeeper.team_example import _item, _link, write_example

ROOT = Path(__file__).parent.parent
TALKBOX_TOOL = "talk box"  # the tool decided.talkbox_agent gives the talk box's Agent
CREW_JOBS = ("rules", "field", "problem", "review-1", "review-2", "judge")


def actions(with_crew=True, with_talkbox=False):
    a = [_item("Idea", "idea-1", title="Clipboard"), _item("Person", "jonathan", name="jonathan"),
         _item("Version", "version-1"), _item("Version", "version-2", sentence="The keyboard row, not an app.", at="2026-12-05T10:00:00Z")]
    for v in ("version-1", "version-2"):
        a += [_link("OF", v, "idea-1"), _link("SIGNED_BY", v, "jonathan")]
    a += [_link("REPLACES", "version-2", "version-1"), _item("Choice", "keyboard-row", title="Keyboard row"),
          _link("PART_OF", "keyboard-row", "version-2")]
    agents = [("matthew-claude", "claude-code"), ("emma-codex", "codex")]
    if with_crew:
        agents += [(f"crew-{j}", research.CREW_TOOL) for j in CREW_JOBS]
    if with_talkbox:  # the talk box's Agent (docs/decided.md): no Work, no hearing
        a += [_item("Agent", "agent-jonathan-laptop-talkbox", name="talk box", tool=TALKBOX_TOOL)]
    for aid, tool in agents:
        a += [_item("Agent", aid, name=aid.replace("-", " "), tool=tool), _link("WORKS_FOR", aid, "jonathan"),
              _item("Work", f"work-{aid}", title=f"work of {aid}"), _link("SERVES", f"work-{aid}", "keyboard-row"),
              _link("TOOK", aid, f"work-{aid}")]
        if tool != research.CREW_TOOL:  # the crew never hears
            for v in ("version-1", "version-2"):
                a += [_item("Heard", f"heard-{aid}-{v}", at="2026-12-05T10:01:00Z"), _link("OF", f"heard-{aid}-{v}", v),
                      _link("HEARD", aid, f"heard-{aid}-{v}")]
    return a


def make_copy(root: Path, with_crew: bool, with_talkbox: bool = False) -> Path:
    c = relate.connect(str(root / "graph"))
    try:
        write_example(c, actions(with_crew, with_talkbox))
    finally:
        c.close()
    (root / "copy.toml").write_text('name = "jonathan-laptop"\n', encoding="utf-8")
    shutil.copy(ROOT / "kinds" / "team.toml", root / "kinds.toml")
    (root / "changes.jsonl").write_text("", encoding="utf-8")
    return root


def test_the_word_the_reads_skip_is_the_crews_tool():
    assert sorting.CREW_TOOL == research.CREW_TOOL


def test_six_crew_agents_change_no_count_and_appear_in_no_answer(tmp_path):
    plain, crewed = make_copy(tmp_path / "plain", False), make_copy(tmp_path / "crewed", True)
    with PageData(plain) as p, PageData(crewed) as c:
        want, got = p.helpers(), c.helpers()
        assert got == want
        assert got["coverage"] == "2 of 2 helpers; 2 of 2 have heard version-2"
        assert [h["id"] for h in got["helpers"]] == ["emma-codex", "matthew-claude"]
        assert all(h["tool"] != research.CREW_TOOL for h in got["helpers"])
        change = c.change("version-2")
        assert change == p.change("version-2")
        assert "2 of 2 have heard version-2" in change["coverage"]
        assert {h["id"] for h in change["helpers"]} == {"emma-codex", "matthew-claude"}
        assert "2 of 2 helpers with a path, 2 lit and 0 dark" in c.graph("version-2")["coverage"]  # the Graph's count
    conn = relate.connect(str(crewed / "graph"), read_only=True)
    try:
        res = sorting.sort_version(conn, "version-2")
        text = "\n".join(trycmd.report(res))
        assert "2 of 2 helpers with work sorted; 2 of 2 have heard version 2" in text
        assert "crew-" not in text and "crew field" not in text  # the queries name the tool; no Agent is listed
        assert {a["id"] for a in res["agents"]} == {"emma-codex", "matthew-claude"}
        assert [r["agent"] for r in sorting.heard(conn, "version-2")] == ["emma-codex", "matthew-claude"]
    finally:
        conn.close()


def test_the_talk_boxs_agent_is_no_helper_in_any_read(tmp_path):
    plain, boxed = make_copy(tmp_path / "plain", True), make_copy(tmp_path / "boxed", True, True)
    with PageData(plain) as p, PageData(boxed) as b:
        assert b.helpers() == p.helpers()
        assert b.helpers()["coverage"] == "2 of 2 helpers; 2 of 2 have heard version-2"
        assert b.change("version-2") == p.change("version-2")
        assert b.graph("version-2") == p.graph("version-2")
        assert not [i for i in b.graph()["items"] if i["id"].endswith("-talkbox")]
    conn_p, conn_b = (relate.connect(str(r / "graph"), read_only=True) for r in (plain, boxed))
    try:
        got, want = sorting.sort_version(conn_b, "version-2"), sorting.sort_version(conn_p, "version-2")
        assert got == want
        assert {a["id"] for a in got["agents"]} == {"emma-codex", "matthew-claude"}
        assert sorting.heard(conn_b, "version-2") == sorting.heard(conn_p, "version-2")
        assert trycmd.report(got) == trycmd.report(want)
    finally:
        conn_p.close()
        conn_b.close()


def test_one_shared_list_names_the_tools_no_read_counts_as_a_helper():
    assert sorting.NON_HELPER_TOOLS == (research.CREW_TOOL, TALKBOX_TOOL)
    assert all(f"'{t}'" in sorting.NOT_CREW for t in sorting.NON_HELPER_TOOLS)
