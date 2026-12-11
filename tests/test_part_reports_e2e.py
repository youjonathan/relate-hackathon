"""The part reports from end to end (switch `part_reports`): one overnight run that takes the plan's next parts itself (no `--parts`,
the only kind of run that gives a part back) with stand-in helpers ends three parts, one done with the helper's own report file, one
failed with a refused merge, one given back at the usage cap with no note from the helper. The plan holds
exactly three reports, Talk's news lists them first newest first and each opens in full through `GET /api/reports/<id>`, and the
run's morning summary lists the same three lines in the same order with the same texts. One laptop, a real `up`, the stand-in
`claude`; no model, no Keychain read, no real Claude Code, Codex or OpenCode.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""
import re
import sys

import pytest

from gatekeeper import design, giveback, partreport, talknext
from gatekeeper.overnight import plan, summary
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_overnight_run import kitchen, never_the_real_keychain  # noqa: F401  (the `kitchen` fixture)
from test_overnight_takes_next import argv, leaves
from test_part_reports_runner import REPORT_PREFIX, switches_on
from test_talk_routes import Live
from test_work_list_runner import PREFIX

PERSON = "jonathan"

# what the stand-in does by the part its prompt names: waits over a second (so the three ends fall in three different seconds),
# commits its own report file when it is the first part (STANDIN_REPORT_PART), and for the last part says Claude's five-hour
# limit is rejected and holds, so the run stops it at the cap with no note of its own
BY_PART = '''import os, re, sys, time
_args = sys.argv[1:]
_prompt = _args[_args.index("-p") + 1] if "-p" in _args else ""
_found = re.search(r"Your part of the team's plan is: (.+)", _prompt)
_title = _found.group(1).strip() if _found else ""
time.sleep(1.3)
if _title != os.environ.get("STANDIN_WRITE_REPORT_FOR"):
    os.environ.pop("STANDIN_REPORT_PART", None)
if _title == os.environ.get("STANDIN_CAP_FOR"):
    os.environ["STANDIN_REJECT"] = "five_hour"
    os.environ["STANDIN_HOLD"] = "300"
'''


@pytest.fixture
def all_on(monkeypatch):
    switches_on(monkeypatch, "work_list", "part_reports", "talk")


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def plan_titles(root):
    return {p["id"]: p["title"] for p in plan.read_plan(root)["parts"]}


def test_three_parts_end_three_ways_and_the_plan_talk_and_the_summary_tell_the_same_three_reports(all_on, kitchen):
    root = kitchen.world.laptop
    first, second, third = leaves(root)[:3]
    names = plan_titles(root)
    # the second part's branch is refused at the merge: the test command fails when the file this part's stand-in writes is there
    kitchen.test_cmd = f'{sys.executable} -c "import os, sys; sys.exit(1 if os.path.exists({slug(names[second]) + ".txt"!r}) else 0)"'
    wrap = kitchen.world.tmp / "standin_claude_wrap.py"
    wrap.write_text(BY_PART + REPORT_PREFIX + PREFIX + wrap.read_text())
    env = {"STANDIN_REPORT_PART": first, "STANDIN_WRITE_REPORT_FOR": names[first], "STANDIN_CAP_FOR": names[third]}
    done = kitchen.cli(*argv(kitchen, "--foreground", helpers=1), env=env)   # no --parts: the run takes the next parts in the plan's order, so the work list gives the third back
    assert done.returncode == 0, done.stdout + done.stderr

    # the plan: exactly three reports, one for each part, with their ends and who wrote them
    data = PageData(root)
    try:
        every = partreport.every(data)   # newest first
    finally:
        data.close()
    assert len(every) == 3 and {r["part"] for r in every} == {first, second, third}
    by_part = {r["part"]: r for r in every}
    assert (by_part[first]["end"], by_part[first]["by"], by_part[first]["note"]) == ("done", "helper", partreport.report_path(first))
    assert "Did: the whole part." in by_part[first]["text"]
    assert (by_part[second]["end"], by_part[second]["by"]) == ("failed", "program") and "the run's own check of its work failed" in by_part[second]["text"] and "its branch was not merged" in by_part[second]["text"]
    assert (by_part[third]["end"], by_part[third]["by"], by_part[third]["note"]) == ("given-back", "program", giveback.note_path(third))
    assert [r["part"] for r in every] == [third, second, first]   # the run ended them in this order, a second or more apart
    assert len({r["at"] for r in every}) == 3

    # Talk's news for a person who last looked before the run: the three lines come first, newest first
    data = PageData(root)
    try:
        lines = talknext.news(data, PERSON, "2000-01-01T00:00:00Z", None, None)["lines"]
    finally:
        data.close()
    assert [l["report"] for l in lines[:3]] == [r["id"] for r in every]
    shown = design.shown_names({r["agent"] or r["id"]: r["helper"] for r in every})   # the news leaves a session id off, unless another helper on screen would read the same
    for l, r in zip(lines[:3], every):
        assert l["line"] in (partreport.line(r), partreport.line(r, shown[r["agent"] or r["id"]]))
    assert not any(l.get("report") for l in lines[3:])

    # each line's report opens in full through the page server
    page = Live(root, PERSON)
    try:
        for r in every:
            status, got = page.get(f"/api/reports/{r['id']}")
            assert status == 200 and got["ok"] and (got["end"], got["by"], got["part"], got["text"]) == (r["end"], r["by"], r["part"], r["text"])
    finally:
        page.stop()

    # the morning summary lists the same three, in the same order, with the same texts
    built = summary.build(kitchen.run())
    assert [x["id"] for x in built["reports"]] == [r["id"] for r in every]
    assert [x["line"] for x in built["reports"]] == [partreport.line(r) for r in every]   # the summary keeps the stored name
    assert [x["text"] for x in built["reports"]] == [r["text"] for r in every]
    assert all(x["in_plan"] for x in built["reports"])
    text = summary.as_text(built)
    rows = text.split("\n")
    assert rows.index("Reports") < rows.index("Waiting for you")
    assert [l for l in rows if l.startswith("- ") and "“" in l and " at 20" in l] == [f"- {partreport.line(r)}" for r in every]
    for r in every:
        assert r["text"].split("\n")[0] in text
