"""A crew job's Agent (tool `research.CREW_TOOL`) is not a helper that works or hears: the sorting,
`GET /api/helpers`, `./try`'s sections and every "N of M have heard" count skip it (docs/sorting.md)."""

import shutil
from pathlib import Path

import relate

from gatekeeper import research, sorting, trycmd
from gatekeeper.pagedata import PageData
from gatekeeper.team_example import _item, _link, write_example

ROOT = Path(__file__).parent.parent
CREW_JOBS = ("rules", "field", "problem", "review-1", "review-2", "judge")


def actions(with_crew=True):
    a = [_item("Idea", "idea-1", title="Shift Match"), _item("Person", "maya", name="maya"),
         _item("Version", "version-1"), _item("Version", "version-2", sentence="Texts, not an app.", at="2026-12-05T10:00:00Z")]
    for v in ("version-1", "version-2"):
        a += [_link("OF", v, "idea-1"), _link("SIGNED_BY", v, "maya")]
    a += [_link("REPLACES", "version-2", "version-1"), _item("Choice", "texts", title="Texts"),
          _link("PART_OF", "texts", "version-2")]
    agents = [("theo-claude", "claude-code"), ("priya-codex", "codex")]
    if with_crew:
        agents += [(f"crew-{j}", research.CREW_TOOL) for j in CREW_JOBS]
    for aid, tool in agents:
        a += [_item("Agent", aid, name=aid.replace("-", " "), tool=tool), _link("WORKS_FOR", aid, "maya"),
              _item("Work", f"work-{aid}", title=f"work of {aid}"), _link("SERVES", f"work-{aid}", "texts"),
              _link("TOOK", aid, f"work-{aid}")]
        if tool != research.CREW_TOOL:  # the crew never hears
            for v in ("version-1", "version-2"):
                a += [_item("Heard", f"heard-{aid}-{v}", at="2026-12-05T10:01:00Z"), _link("OF", f"heard-{aid}-{v}", v),
                      _link("HEARD", aid, f"heard-{aid}-{v}")]
    return a


def make_copy(root: Path, with_crew: bool) -> Path:
    c = relate.connect(str(root / "graph"))
    try:
        write_example(c, actions(with_crew))
    finally:
        c.close()
    (root / "copy.toml").write_text('name = "maya-laptop"\n', encoding="utf-8")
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
        assert [h["id"] for h in got["helpers"]] == ["priya-codex", "theo-claude"]
        assert all(h["tool"] != research.CREW_TOOL for h in got["helpers"])
        change = c.change("version-2")
        assert change == p.change("version-2")
        assert "2 of 2 have heard version-2" in change["coverage"]
        assert {h["id"] for h in change["helpers"]} == {"priya-codex", "theo-claude"}
        assert "2 of 2 helpers with a path, 2 lit and 0 dark" in c.graph("version-2")["coverage"]  # the Graph's count
    conn = relate.connect(str(crewed / "graph"), read_only=True)
    try:
        res = sorting.sort_version(conn, "version-2")
        text = "\n".join(trycmd.report(res))
        assert "2 of 2 helpers with work sorted; 2 of 2 have heard version 2" in text
        assert "crew-" not in text and "crew field" not in text  # the queries name the tool; no Agent is listed
        assert {a["id"] for a in res["agents"]} == {"priya-codex", "theo-claude"}
        assert [r["agent"] for r in sorting.heard(conn, "version-2")] == ["priya-codex", "theo-claude"]
    finally:
        conn.close()
