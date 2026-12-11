"""Design rounds, the seam (src/gatekeeper/design.py): the `pins_options` switch is the fifth line from the end and on, the four kinds and
nine links are in the team file as an add-only change, none of them signed, the slip lines end the hooks' list, the Graph
never draws them, and the module imports nothing heavy."""

import json
import subprocess
import sys

from gatekeeper import design, hooks, pagedata, pins, slips, switches
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from test_changes import REPO, TEAM_FILE

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-design.toml"
KINDS = {"DesignRound", "DesignVersion", "DesignAdvice", "DesignPick"}
LINKS = {"ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN"}


def test_the_switch_is_the_fifth_line_from_the_end_of_the_file_and_on():
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert list(shipped)[-8:-5] == ["product_drawn", "fresh_helper", "part_reports"]
    assert list(shipped)[-5:] == ["pins_options", "product_live", "signin_lines", "app_setup", "tabs_seven"] and shipped["pins_options"] is True
    assert len(switches.FILE.read_text(encoding="utf-8").strip().splitlines()) == 1
    assert design.SWITCH == "pins_options"


def test_the_kinds_and_links_are_in_the_team_file_and_no_person_signs_them():
    kinds = kinds_mod.load(TEAM_FILE)
    assert kinds.fields["DesignRound"] == set(design.ROUND_FIELDS) and kinds.fields["DesignVersion"] == set(design.VERSION_FIELDS)
    assert kinds.fields["DesignAdvice"] == set(design.ADVICE_FIELDS) and kinds.fields["DesignPick"] == set(design.PICK_FIELDS)
    assert kinds.links["ROUND_ON"] == {("DesignRound", "Pin")} and kinds.links["ROUND_FOR"] == {("DesignRound", "Agent")}
    assert kinds.links["ROUND_AFTER"] == {("DesignRound", "DesignVersion")} and kinds.links["VERSION_OF"] == {("DesignVersion", "DesignRound")}
    assert kinds.links["SHOWN_AS"] == {("DesignVersion", "Picture")} and kinds.links["MADE_VERSION"] == {("Agent", "DesignVersion")}
    assert kinds.links["ADVICE_OF"] == {("DesignAdvice", "DesignRound")} and kinds.links["ADVISED"] == {("Agent", "DesignAdvice")}
    assert kinds.links["PICK_IN"] == {("DesignPick", "DesignRound")}
    assert design._kinds_allow(kinds)
    assert not KINDS & kinds.signed_kinds
    assert not any(KINDS & set(l[1:]) or l[0] in LINKS for l in kinds.signed_links)


def test_the_link_names_are_new_and_no_system_link():
    from gatekeeper import schema
    old = kinds_mod.loads(OLD_FILE.read_bytes())
    assert not LINKS & set(old.links) and not LINKS & set(schema.SYSTEM_LINKS)
    assert not KINDS & set(old.fields)


def test_the_newer_team_file_only_adds_to_the_one_before_design():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    shelf_kinds, shelf_links = {"ReportWriting", "ReportSection", "Quote", "Reading"}, {"WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS"}   # the research shelf's, which came after
    assert set(new.fields) - set(old.fields) == KINDS | shelf_kinds and set(new.links) - set(old.links) == LINKS | shelf_links
    assert new.signed_kinds == old.signed_kinds and new.signed_links == old.signed_links
    assert not design._kinds_allow(old)


def test_the_slip_lines_are_slip_lines_and_the_hooks_list_ends_with_them():
    kinds = kinds_mod.load(TEAM_FILE)
    for line in design.SLIP_LINES:
        slips.parse_grant(line, kinds)
    assert hooks.SLIP_LINES[-len(design.SLIP_LINES):] == design.SLIP_LINES
    assert set(pins.SLIP_LINES) <= set(hooks.SLIP_LINES[:-len(design.SLIP_LINES)])
    assert len(set(hooks.SLIP_LINES)) == len(hooks.SLIP_LINES)
    covered = {line.split()[2] for line in design.SLIP_LINES if line.startswith("link")}
    assert covered == LINKS


def test_design_version_is_a_picture_source():
    assert design.SOURCE in pins.SOURCES


def test_the_graph_never_draws_the_design_kinds_or_links():
    assert KINDS <= set(pagedata.PIN_KINDS) and LINKS <= set(pagedata.PIN_LINKS)
    text = (REPO / "web" / "answers" / "pagedata.js").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if l.strip().startswith("var PIN_KINDS"))
    assert all(f"'{k}'" in line for k in KINDS)
    line = next(l for l in text.splitlines() if l.strip().startswith("var PIN_LINKS"))
    assert all(f"'{k}'" in line for k in LINKS)


def test_the_module_imports_nothing_heavy():
    code = ("import sys; import gatekeeper.design\n"
            "print([m for m in ('gatekeeper.pagedata', 'gatekeeper.research', 'gatekeeper.sorting', 'mcp', "
            "'gatekeeper.always_on', 'gatekeeper.talkchat') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": "src", "PATH": ""}, cwd=REPO).stdout.splitlines()
    assert out == ["[]"]
