"""The report of a part that ended (`gatekeeper.partreport`, switch `part_reports`): the program's own words, the clean-up of
a helper's, the `PartReport` record through a real running `up`, the reads, and the file read from a branch. Stand-ins only:
no helper process, no model, no key, no network; real git in temporary folders.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import subprocess
import sys

import pytest

from gatekeeper import giveback, hooks, partreport
from gatekeeper import kinds as kinds_mod
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, REPO, TEAM_FILE, first
from test_giveback import AGENT, BR, OLD_FILE, git, one_copy, plain_git, read, repo_with_branch  # noqa: F401
from test_handout_records import CAL, world  # noqa: F401  (the `world` fixture)

BRANCH = "overnight/r1/01-cal"
TOKEN = "sk-ant-oat01-MADEUPMADEUPMADEUP"
KEY = "MADEUPKEYTEXTMADEUPKEYTEXTMADEUPKEYTEXT1234"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,part_reports")


@pytest.fixture
def no_secrets(monkeypatch):
    """No real Keychain item and no real key file is read: the stored token is made up and the kit holds one made-up key."""
    from gatekeeper.overnight import safety
    monkeypatch.setattr(safety, "stored_token", lambda: TOKEN)
    monkeypatch.setattr(safety, "key_texts", lambda copy=None, config=None: [KEY])


def refused(fn, *args, **kw):
    with pytest.raises(partreport.PartReportError) as e:
        fn(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def args(part=CAL, **kw):
    base = dict(part=part, end="done", text="# Calendar\n\nDone: the month grid.", branch=BRANCH, commit="abc1234",
                tests="3 passed", title="Calendar view")
    base.update(kw)
    return base


# ---- the module and the kinds ---------------------------------------------------------------------

def test_the_module_imports_nothing_heavy():
    code = "import sys, gatekeeper.partreport; print(sorted(m for m in sys.modules if m.startswith('gatekeeper')))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO,
                          env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "['gatekeeper', 'gatekeeper.giveback', 'gatekeeper.partreport']"


def test_the_report_path_is_one_file_for_each_part():
    assert partreport.report_path(CAL) == f".all-nighter/reports/{CAL}.md"


def test_the_kinds_file_allows_reports_and_the_one_before_does_not():
    assert partreport.kinds_allow(kinds_mod.load(TEAM_FILE))
    assert not partreport.kinds_allow(kinds_mod.loads(OLD_FILE.read_bytes()))


def test_the_slip_lines_are_in_the_hooks_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips
    kinds = kinds_mod.load(TEAM_FILE)
    for text in partreport.SLIP_LINES:
        slips.parse_grant(text, kinds)
        assert text in hooks.SLIP_LINES
    assert "PartReport" not in kinds.signed_kinds and not any("PartReport" in x for x in kinds.signed_links)


def test_the_switch_ships_off():
    from gatekeeper import switches
    assert switches.FILE.read_text(encoding="utf-8").count('"part_reports": false') == 1


# ---- the words ------------------------------------------------------------------------------------

def test_the_program_report_says_the_facts_for_each_end():
    for end in partreport.ENDS:
        text = partreport.program_report("Calendar view", CAL, end, "One line why.", BRANCH, "abc1234", "3 passed", "helper 02",
                                         ["add the grid", "fix the header"])
        assert text.startswith("# Calendar view\n")
        for want in (f"- Part: {CAL}", "- Started by: helper 02", f"- {partreport.WHY_LABELS[end]}: One line why.",
                     f"- Branch: {BRANCH}, last commit abc1234", "- Last test results: 3 passed", "## What is left",
                     "read the branch and the part's “done when” list", "## What was done", "- add the grid", "- fix the header"):
            assert want in text, (end, want)
        assert text.index("What is left") < text.index("What was done")


def test_the_given_back_report_has_the_facts_and_words_of_the_give_back_note():
    note = giveback.program_note("Calendar view", CAL, "near", BRANCH, "abc1234", "3 passed", "helper 02")
    text = partreport.program_report("Calendar view", CAL, "given-back", giveback.REASON_WHY["near"], BRANCH, "abc1234",
                                     "3 passed", "helper 02")
    for want in note.splitlines()[:7]:
        assert want in text, want


def test_the_program_report_with_nothing_says_so():
    text = partreport.program_report("", CAL, "failed", "", BRANCH, "abc", "", "")
    assert text.startswith(f"# {CAL}\n") and "- Started by: a helper" in text and "none ran" in text
    assert "No commits were made." in text and "stopped without finishing" in text


def test_the_program_report_holds_no_path_and_keeps_the_commit_list_to_twenty_one_line_subjects():
    text = partreport.program_report("T", CAL, "done", "ok", BRANCH, "abc", "failed in /Users/emma/x/test.py", "h",
                                     [f"commit {n}\nsecond line" for n in range(30)])
    assert "/Users" not in text and "commit 19" in text and "commit 20" not in text and "- commit 0 second line\n" in text
    long = partreport.program_report("T" * 200, CAL, "done", "w" * 300, BRANCH, "abc", "t" * 300, "h", ["x" * 500] * 20)
    assert len(long) <= partreport.TEXT_MAX and "more" in long
    assert "is not one of" in refused(partreport.program_report, "T", CAL, "tired", "w", BRANCH, "abc", "", "h")


def test_clean_text_keeps_markdown_and_drops_control_characters_paths_and_secrets(no_secrets):
    raw = f"# Done\r\n\r\n- fixed\tit\x00\x07\n- see /Users/emma/p/x.py and ~/notes.md\n- token {TOKEN} key {KEY}\n"
    out = partreport.clean_text(raw)
    assert out.startswith("# Done\n\n- fixed\tit\n- see ") and "\x00" not in out and "\r" not in out
    assert "/Users" not in out and "~/" not in out and TOKEN not in out and KEY not in out
    assert "[token]" in out and "[key]" in out
    assert partreport.clean_text("and/or 3/4 fine") == "and/or 3/4 fine"


def test_clean_text_cuts_at_the_limit_with_an_ellipsis(no_secrets):
    out = partreport.clean_text("x" * 5000)
    assert len(out) == partreport.TEXT_MAX and out.endswith("…")
    assert partreport.clean_text("abcdefghij", limit=5) == "abcd…"
    assert partreport.clean_text(None) == "" and partreport.clean_text("hello", secrets=[("ell", "[x]")]) == "h[x]o"


def test_the_line_a_person_reads():
    r = {"helper": "helper 02", "end": "done", "title": "Title", "part": CAL, "at": "2026-12-10T03:04:05Z"}
    assert partreport.line(r) == "helper 02 finished “Title” at 2026-12-10T03:04:05Z"
    assert partreport.line({"end": "given-back", "part": CAL}) == f"A helper gave back “{CAL}”"
    assert partreport.line({"end": "failed", "title": "T"}) == "A helper stopped without finishing “T”"


def test_a_saved_report_comes_back_as_it_was():
    r = {"id": "partreport-laptop-0123456789abcdef", "at": "2026-12-10T03:04:05Z", "end": "done", "by": "helper", "title": "T",
         "branch": BRANCH, "commit": "abc", "tests": "ok", "text": "# T", "note": partreport.report_path(CAL), "part": CAL,
         "agent": AGENT, "helper": "helper 02", "giveback": None}
    saved = partreport.as_saved(r)
    assert set(saved) == {"id", "at", "end", "by", "title", "branch", "commit", "tests", "text", "note", "part", "line"}
    assert saved["line"] == partreport.line(r) and saved["id"] == r["id"]
    assert partreport.from_saved(saved) == {**r, "agent": None, "helper": None}
    none = partreport.as_saved({"end": "failed", "part": CAL})
    assert none["id"] is None and none["text"] == "" and partreport.from_saved(none)["id"] is None
    assert partreport.from_saved(None)["end"] == "" and partreport.from_saved("x")["id"] is None


# ---- the record -----------------------------------------------------------------------------------

def test_every_record_is_refused_with_the_switch_off(part_reports_off, world, ups):
    one_copy(world, ups)
    assert refused(partreport.record, world.laptop, **args()) == partreport.OFF
    assert partreport.may_record(world.laptop) == (False, partreport.OFF)
    assert read(world.laptop, partreport.every) == []


def test_may_record_says_each_reason(world, ups, on):
    assert partreport.may_record(world.laptop) == (False, partreport.NOT_UP)
    one_copy(world, ups)
    assert partreport.may_record(world.laptop) == (True, "")


def test_may_record_says_when_the_kinds_are_too_old(tmp_path, on, no_secrets):
    import test_changes
    from gatekeeper import keys
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "o.pub")
    root = test_changes.init_copy(tmp_path / "old", "old", tmp_path / "o.pub", OLD_FILE)
    assert partreport.may_record(root) == (False, partreport.NO_KINDS)
    assert refused(partreport.record, root, **args()) == partreport.NO_KINDS


def test_a_report_records_the_item_and_its_links_and_the_reads_find_it(world, ups, on, no_secrets):
    up = one_copy(world, ups)
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": AGENT,
                      "fields": {"name": "emma-claude", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    rid = partreport.record(world.laptop, by="helper", agent=AGENT, **args(text=f"# Calendar\n\nsee /Users/emma/x token {TOKEN}"))
    assert rid.startswith("partreport-laptop-") and len(rid) == len("partreport-laptop-") + 16
    [r] = read(world.laptop, partreport.every)
    assert r["id"] == rid and r["part"] == CAL and r["agent"] == AGENT and r["helper"] == "emma-claude" and r["giveback"] is None
    assert (r["end"], r["by"], r["title"], r["branch"], r["commit"], r["tests"], r["note"]) == (
        "done", "helper", "Calendar view", BRANCH, "abc1234", "3 passed", partreport.report_path(CAL))
    assert r["at"] and r["text"] == "# Calendar\n\nsee  token [token]"
    assert read(world.laptop, lambda d: partreport.get(d, rid)) == r and read(world.laptop, lambda d: partreport.get(d, "nope")) is None
    assert read(world.laptop, lambda d: partreport.for_part(d, CAL)) == [r] and read(world.laptop, lambda d: partreport.for_part(d, "x")) == []
    assert read(world.laptop, lambda d: partreport.newest(d, CAL)) == r
    assert read(world.laptop, lambda d: partreport.exists_since(d, CAL, BRANCH, "2000-01-01T00:00:00Z"))
    assert not read(world.laptop, lambda d: partreport.exists_since(d, CAL, BRANCH, "2999-01-01T00:00:00Z"))
    assert not read(world.laptop, lambda d: partreport.exists_since(d, CAL, "other/branch", "2000-01-01T00:00:00Z"))


def test_a_program_report_comes_from_the_talk_boxs_agent_with_no_note_and_the_newest_is_first(world, ups, on, no_secrets):
    import time
    one_copy(world, ups)
    first_id = partreport.record(world.laptop, **args(end="failed", text="first"))
    time.sleep(1.1)
    second = partreport.record(world.laptop, **args(text="second", note=giveback.note_path(CAL)))
    got = read(world.laptop, partreport.every)
    assert [r["id"] for r in got] == [second, first_id]
    assert got[1]["agent"] == "agent-laptop-talkbox" and got[1]["by"] == "program" and got[1]["note"] == ""
    assert got[0]["note"] == giveback.note_path(CAL)
    assert read(world.laptop, lambda d: partreport.newest(d, CAL))["id"] == second


def test_a_report_of_a_give_back_links_to_it(world, ups, on, no_secrets):
    from gatekeeper import handout
    one_copy(world, ups)
    handout.record(world.laptop, CAL, "laptop", "chosen")
    monkey = pytest.MonkeyPatch()
    monkey.setenv("RELATE_SWITCHES_ON", "work_list,part_reports")
    gid = giveback.record(world.laptop, CAL, "near", giveback.note_path(CAL), BRANCH, "abc1234", "3 passed")
    rid = partreport.record(world.laptop, giveback_id=gid, **args(end="given-back"))
    monkey.undo()
    assert read(world.laptop, lambda d: partreport.for_giveback(d, gid))["id"] == rid
    assert read(world.laptop, lambda d: partreport.for_giveback(d, "giveback-laptop-0123456789abcdef")) is None
    assert "not in the plan" in refused(partreport.record, world.laptop, giveback_id="giveback-laptop-0123456789abcdef", **args())
    assert "not a give-back id" in refused(partreport.record, world.laptop, giveback_id="x", **args())


def test_a_gate_the_caller_holds_is_used(world, ups, on, no_secrets):
    one_copy(world, ups)
    gate = hooks.Gate(world.laptop)
    seen = []

    class Spy:
        def submit(self, request, note=True):
            seen.append(request["action"])
            return gate.submit(request, note=False)
    rid = partreport.record(world.laptop, gate=Spy(), **args())
    assert seen == ["add_item", "add_link", "add_link"] and read(world.laptop, partreport.every)[0]["id"] == rid


def test_a_report_is_refused_in_one_plain_line_for_what_it_cannot_record(world, ups, on, no_secrets):
    one_copy(world, ups)
    assert refused(partreport.record, world.laptop, **args(end="tired")).startswith("The end")
    assert refused(partreport.record, world.laptop, **args(), by="robot").startswith("Who wrote")
    assert "not a part in the plan" in refused(partreport.record, world.laptop, **args(part="choice-laptop-nothing"))
    assert refused(partreport.record, world.laptop, **{**args(), "part": 7}).startswith("The part")
    assert "not an Agent of this laptop" in refused(partreport.record, world.laptop, agent="agent-cloud-00000000000000b1", **args())
    assert "is empty" in refused(partreport.record, world.laptop, **args(branch=" "))
    assert "is empty" in refused(partreport.record, world.laptop, **args(commit=""))
    assert "not a plain branch" in refused(partreport.record, world.laptop, **args(branch="../x"))
    assert "must be text" in refused(partreport.record, world.laptop, **args(branch=None))
    assert "text is empty" in refused(partreport.record, world.laptop, **args(text=" \x00\n"))
    assert "must be text" in refused(partreport.record, world.laptop, **args(text=None))
    assert "longer than" in refused(partreport.record, world.laptop, **args(title="t" * 201))
    assert "The note must be at" in refused(partreport.record, world.laptop, note="/etc/passwd", **args())
    assert read(world.laptop, partreport.every) == []


def test_an_agent_the_plan_does_not_have_is_refused_before_anything_is_written(world, ups, on, no_secrets):
    one_copy(world, ups)
    ghost = "agent-laptop-ghost0001"   # an id of this laptop's shape that no SessionStart ever made
    assert not partreport.agent_in_plan(world.laptop, ghost)
    assert "is not an Agent in the plan" in refused(partreport.record, world.laptop, agent=ghost, **args())
    nodes = read(world.laptop, lambda d: d._read(lambda: d._rows("MATCH (r:PartReport) RETURN r.id AS id")))
    assert nodes == [] and read(world.laptop, partreport.every) == []   # no half a report: not the item, not a link
    partreport.record(world.laptop, **args())
    assert partreport.agent_in_plan(world.laptop, "agent-laptop-talkbox")


def test_a_folder_that_is_not_a_copy_is_refused_without_its_path(tmp_path, on, no_secrets):
    folder = tmp_path / "not-a-copy-folder"
    folder.mkdir()
    text = refused(partreport.record, folder, **args())
    assert text == "this folder is not a copy folder" and str(tmp_path) not in text


def test_the_line_of_a_report_the_talk_box_made_says_the_program_not_a_helper():
    box = {"end": "done", "title": "Title", "at": "2026-12-10T03:04:05Z", "agent": "agent-laptop-talkbox", "helper": "talk box"}
    assert partreport.line(box) == "The program reported “Title” finished at 2026-12-10T03:04:05Z"
    assert partreport.line({**box, "end": "given-back"}) == "The program reported “Title” was given back at 2026-12-10T03:04:05Z"
    assert partreport.line({**box, "end": "failed", "at": ""}) == "The program reported “Title” stopped without finishing"
    assert "talk box" not in partreport.line(box)
    assert partreport.line({**box, "agent": "agent-laptop-0a1b", "helper": "helper 02"}) == "helper 02 finished “Title” at 2026-12-10T03:04:05Z"


def test_a_program_report_opens_with_the_same_lines_as_the_programs_state_note():
    note = giveback.program_note("Calendar view", CAL, "cap", BRANCH, "abc1234", "3 passed", "helper 01")
    report = partreport.program_report("Calendar view", CAL, "given-back", giveback.REASON_WHY["cap"], BRANCH, "abc1234", "3 passed", "helper 01")
    assert report.split("\n")[:7] == note.split("\n")[:7]


def test_a_long_text_and_a_long_test_line_are_cut_not_refused(world, ups, on, no_secrets):
    one_copy(world, ups)
    partreport.record(world.laptop, **args(text="word " * 2000, tests="line one\nline two " + "x" * 600))
    [r] = read(world.laptop, partreport.every)
    assert len(r["text"]) == partreport.TEXT_MAX and r["text"].endswith("…")
    assert len(r["tests"]) == giveback.TESTS_MAX and r["tests"].startswith("line one line two ")


def test_a_report_with_the_gatekeeper_down_is_one_plain_line(world, on, no_secrets):
    assert refused(partreport.record, world.laptop, **args()) == partreport.NOT_UP


def test_reads_are_empty_for_kinds_without_reports(tmp_path):
    import test_changes
    from gatekeeper import keys
    from gatekeeper.gatekeeper import Gatekeeper
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "o.pub")
    root = test_changes.init_copy(tmp_path / "old", "old", tmp_path / "o.pub", OLD_FILE)
    Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05).close()
    assert read(root, partreport.every) == [] and read(root, lambda d: partreport.get(d, "x")) is None
    assert read(root, lambda d: partreport.for_part(d, CAL)) == [] and read(root, lambda d: partreport.for_giveback(d, "x")) is None
    assert read(root, lambda d: partreport.exists_since(d, CAL, BRANCH, "")) is False


# ---- the file on a branch -------------------------------------------------------------------------

def test_a_file_is_read_from_a_branch_and_anything_else_is_none(tmp_path, plain_git):
    main, tree = repo_with_branch(tmp_path)
    path = partreport.report_path(CAL)
    (tree / ".all-nighter" / "reports").mkdir(parents=True)
    (tree / path).write_text("# Done\n\n- the grid\n", encoding="utf-8")
    (tree / "big.txt").write_text("y" * (partreport.TEXT_MAX * 2 + 500), encoding="utf-8")
    (tree / "huge.bin").write_bytes(b"z" * (partreport.READ_MAX + 1))
    git(tree, "add", "-A")
    git(tree, "-c", "user.name=E", "-c", "user.email=e@example.com", "commit", "-q", "-m", "report")
    assert partreport.read_on_branch(main, BR, path) == "# Done\n\n- the grid\n"
    assert partreport.read_on_branch(main, "main", path) is None
    assert partreport.read_on_branch(main, BR, "nope.md") is None
    assert len(partreport.read_on_branch(main, BR, "big.txt")) == partreport.TEXT_MAX * 2
    assert partreport.read_on_branch(main, BR, "huge.bin") is None
    assert partreport.read_on_branch(main, BR, ".all-nighter") is None   # a folder
    for bad in ("../x", "/etc/passwd", "-x", ""):
        assert partreport.read_on_branch(main, BR, bad) is None
    for bad in ("--output=x", "a b", "", "main:app.py", None):
        assert partreport.read_on_branch(main, bad, "app.py") is None
    assert partreport.read_on_branch(tmp_path / "nowhere", BR, path) is None
