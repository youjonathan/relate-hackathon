"""The research crew's parts (docs/crew.md): the prompts, the checks on the editor's report, the stop by process
id, the wrappers, the `--run` flag of the note command and the refusals before a run starts. Against a real
running `up` in temporary folders and a stand-in for `claude -p` (`tests/crew_standin.py`): no model is used.
The whole runs are in `tests/test_crew_run.py`."""

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import changes, crew, hooks, keys, research, slips
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.kinds import load as load_kinds
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World, first
from test_hooks import rows, sign
from test_research_command import note, ready, refused
from test_research_notes import helper_slip_text
from test_event_statements import IT1, LN1, LN2

REPO = Path(__file__).resolve().parent.parent
STANDIN = REPO / "tests" / "crew_standin.py"
CLAUDE = shlex.join([sys.executable, str(STANDIN)])
CREW_LINES = set(research.CREW_SLIP_LINES)
FORBIDDEN = ("Relate", "PICO", "Clipboard", "Devpost")
CAL = "choice-laptop-backgroundsaver"
IDEA = "idea-laptop-i1"
V1 = "version-laptop-v1"


def make_world(tmp_path, crew_lines=True):
    w = World(tmp_path)
    lines = [x for x in hooks.SLIP_LINES if crew_lines or x not in CREW_LINES]
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    return w


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path)
    yield w
    w.close_all()


def crew_cli(world, *args, env=None, timeout=300):
    return subprocess.run([sys.executable, "-m", "gatekeeper", "crew", str(world.laptop), "--claude", CLAUDE, *args],
                          capture_output=True, text=True, env={**ENV, **(env or {})}, timeout=timeout)


def nothing_written(world):
    assert rows(world, "MATCH (r:ResearchRun) RETURN r.id AS id") == []
    assert rows(world, "MATCH (r:ResearchReport) RETURN r.id AS id") == []
    assert not (world.tmp / "crew").exists()


def refused_by_crew(done, *words):
    err = done.stderr.strip()
    assert done.returncode == 1 and err.startswith("error: ") and len(err.splitlines()) == 1, (done.returncode, err)
    assert "Traceback" not in err
    for w in words:
        assert w in err, (w, err)


# ---- the prompts -----------------------------------------------------------------------------------

def sample_context():
    return {"idea": {"id": IDEA, "title": "Clipboard", "text": ""},
            "version": {"id": V1, "sentence": "an app saves everything you copy", "product": ""},
            "parts": [{"id": CAL, "title": "Background saver"}, {"id": "choice-laptop-accountsignin", "title": "Account sign-in"},
                      {"id": "choice-laptop-copyalerts", "title": "Copy alerts"}],
            "top_parts": [CAL, "choice-laptop-accountsignin"],
            "steps": [{"id": "step-1", "title": "open the app"}],
            "event": {"id": "event-1", "name": "A Contest", "deadline": "2026-12-12T02:00:00Z", "deadline_words": "Dec 11",
                      "sources": [{"key": "rules", "address": "https://example.org/rules", "read": "2026-12-03", "sha256": "ab" * 32}],
                      "lines": [{"id": LN1, "name": "Creativity", "points": 25, "words": "how original the idea is"},
                                {"id": LN2, "name": "Polish", "points": 10, "words": "shows care"}],
                      "items": [{"id": IT1, "words": "A two minute demo video"}]}}


def render(job, round_no=1, ctx=None):
    ctx = ctx or sample_context()
    checklist = crew.checklist_of(job, ctx)
    return crew.render_prompt(job, round_no, 4, ctx, {"ab" * 32: "/tmp/pages/x.txt"}, checklist, [False] * len(checklist), [])


def test_the_prompts_are_generic_for_any_event():
    files = sorted(crew.PROMPTS.glob("*.md"))
    assert {f.stem for f in files} == {"rules", "field", "problem", "review", "judge", "editor", "compare"}
    for f in files:
        text = f.read_text(encoding="utf-8")
        for word in FORBIDDEN:
            assert word not in text, (f.name, word)
        assert "relate" not in text.lower(), f.name


@pytest.mark.parametrize("job", crew.JOBS)
def test_each_job_prompt_names_its_checklist_and_the_final_json_line(job):
    kind = "review" if job.startswith("review-") else job
    raw = (crew.PROMPTS / f"{kind}.md").read_text(encoding="utf-8")
    assert "{{CHECKLIST}}" in raw and "{{FINAL_LINE}}" in raw and "{{CONTEXT}}" in raw
    text = render(job)
    assert text.startswith(f"Job: {job}\nRound: 1 of 4\n")
    assert '{"done": [...], "left": [...]' in text and "word for word" in text
    for item in crew.checklist_of(job, sample_context()):
        assert f"- [ ] {item['item']}" in text
    assert ("marks" in text) == (job == "judge")
    for word in FORBIDDEN:
        assert word not in text.replace("Clipboard", "").replace("A Contest", "")
    assert LN1 in text and CAL in text and "./note --title" in text


def test_the_reviewers_get_the_same_prompt_and_are_told_the_others_notes_are_not_shown():
    a, b = render("review-1"), render("review-2")
    assert a.split("\n", 1)[1] == b.split("\n", 1)[1]
    assert a.splitlines()[0] != b.splitlines()[0]
    assert "neither of you sees the other's notes" in a
    assert "case made on the idea as a whole" in a and f"a case made on part {CAL}" in a


def test_a_later_round_names_the_jobs_own_notes_and_what_is_left():
    ctx = sample_context()
    checklist = crew.checklist_of("rules", ctx)
    text = crew.render_prompt("rules", 2, 4, ctx, {}, checklist, [True, False, False], ["A judge's talk"])
    assert "Round: 2 of 4" in text and "  - A judge's talk" in text and "do not repeat a note" in text
    assert "Checklist items still open: each judge looked up; any idea list read" in text


def test_the_judge_has_one_checklist_item_per_scoring_line_and_none_without_an_event():
    ctx = sample_context()
    assert [c["key"] for c in crew.checklist_of("judge", ctx)] == [LN1, LN2]
    assert crew.checklist_of("judge", {**ctx, "event": None}) == []


def test_a_checklist_is_done_by_the_items_words_or_its_key():
    cl = crew.checklist_of("judge", sample_context())
    assert crew.done_items(cl, [f"evidence gathered and a question asked: Creativity ({LN1})", LN2], []) == [True, True]
    assert crew.done_items(cl, [LN1], [LN1]) == [False, False]
    assert crew.final_json('thinking\n{"done": ["a"], "left": []}') == {"done": ["a"], "left": []}
    assert crew.final_json("no json here") is None


# ---- the report's checks ---------------------------------------------------------------------------

def notes_of(*ids):
    return {i: {"id": i, "title": i, "summary": "s", "address": "a", "read": "2026-12-05", "adder": "x", "links": []} for i in ids}


def test_a_report_drops_what_does_not_check_out_and_counts_it_in_the_last_line():
    ctx = sample_context()
    editor = {"text": "Mostly good.",
              "suggestions": [{"sentence": f"s{i}", "reason": "r", "goes": [CAL], "based_on": ["n1"]} for i in range(4)] + [
                  {"sentence": "bad note", "reason": "r", "goes": [], "based_on": ["nope"]},
                  {"sentence": "bad part", "reason": "r", "goes": ["nope"], "based_on": ["n1"]},
                  {"sentence": "no note", "reason": "r", "goes": [], "based_on": []}, "junk"],
              "marks": [{"thing": CAL, "target": LN1, "why": "the background saver is the answer"},
                        {"thing": CAL, "target": LN1, "why": "same pair again"},
                        {"thing": "nope", "target": LN1, "why": "x"}, {"thing": CAL, "target": IT1, "why": "a part never shows an item"},
                        {"thing": "step-1", "target": IT1, "why": "the step shows the video"}, {"thing": CAL, "target": LN2, "why": ""}]}
    out = crew.build_report(editor, ctx, notes_of("n1"), [], "time box")
    assert len(json.loads(out["suggestions"])) == 3
    nested = crew.build_report({"text": "x", "suggestions": [{"sentence": "s", "reason": "r", "goes": ["choice-laptop-copyalerts"], "based_on": ["n1"]},
                                                              {"sentence": "t", "reason": "r", "goes": [CAL, "choice-laptop-copyalerts"], "based_on": ["n1"]},
                                                              {"sentence": "u", "reason": "r", "goes": [CAL], "based_on": ["n1"]}]},
                               ctx, notes_of("n1"), [], "time box")
    assert [s["sentence"] for s in json.loads(nested["suggestions"])] == ["u"] and nested["dropped"] == 2  # a nested part is a drop that cannot be signed
    assert json.loads(out["marks"]) == [{"thing": CAL, "target": LN1, "why": "the background saver is the answer"},
                                        {"thing": "step-1", "target": IT1, "why": "the step shows the video"}]
    last = out["text"].splitlines()[-1]
    # 8 suggestions asked: 3 kept, 5 dropped (one past the third, three invalid, one not even an entry); 6 marks: 2 kept, 4 dropped
    assert last.startswith("Checked by the runner: 3 suggestions and 2 marks kept; 9 dropped"), last
    assert out["text"].startswith("Mostly good.\n")


def test_a_suggestion_cites_at_most_as_many_notes_as_a_signed_change_may():
    ids = [f"n{i}" for i in range(30)]
    good = crew.valid_suggestion({"sentence": "s", "reason": "r", "goes": [CAL], "based_on": ids}, {CAL}, set(ids))
    assert len(good["based_on"]) == changes.MAX_BASED_ON == 20 and good["based_on"] == ids[:20]


def test_every_field_of_a_report_stays_inside_the_text_limit_by_dropping_whole_entries():
    ctx = sample_context()
    long_text = "word " * 1000
    editor = {"text": long_text,
              "suggestions": [{"sentence": "x" * 290, "reason": "y" * 390, "goes": [CAL] * 3, "based_on": [f"n{i}" for i in range(40)]}] * 3,
              "marks": [{"thing": CAL, "target": LN1, "why": "w" * 190}]}
    out = crew.build_report(editor, ctx, notes_of(*[f"n{i}" for i in range(40)]), [], "round limit")
    for field in ("text", "suggestions", "marks"):
        assert len(out[field]) <= 2000, field
    kept = json.loads(out["suggestions"])  # whole entries only: still valid JSON
    assert 0 < len(kept) < 3 and out["text"].splitlines()[-1].endswith("dropped (an id not in this run, or not valid).")
    entries, lost = crew.fit_json([{"a": "x" * 900}] * 5)
    assert lost == 3 and len(json.loads(entries)) == 2 and len(entries) <= 2000


def test_a_report_with_no_editor_still_says_how_the_run_ended_and_falls_back_to_the_judges_marks():
    ctx = sample_context()
    out = crew.build_report(None, ctx, notes_of("n1"), [{"thing": CAL, "target": LN1, "why": "the judge's draft"}], "usage cap")
    assert out["text"].startswith("The crew stopped (usage cap). The editor gave no report")
    assert json.loads(out["suggestions"]) == [] and len(json.loads(out["marks"])) == 1
    assert crew.object_in('Here it is: {"text": "x", "suggestions": []} thanks') == {"text": "x", "suggestions": []}
    assert crew.object_in("not json") is None


# ---- a call is limited to the tools a job may use, and is stopped only by its pid ------------------------

def test_a_jobs_call_allows_only_the_note_wrapper_and_never_skips_permission_checks():
    argv = crew.tools_argv("claude", model="sonnet", session="s-1", resume=False, budget=1.5, add_dir="/p",
                           settings="/run/job/.claude/settings.local.json")
    text = " ".join(argv)
    assert "PROMPT" not in text and argv[argv.index("-p") + 1] == "--model"   # the prompt goes on stdin, not here
    assert "dangerously" not in text and "bypass" not in text.lower()
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk" and argv[argv.index("--permission-prompts") + 1] == "none"
    allowed = argv[argv.index("--allowedTools") + 1:]
    assert allowed == ["WebSearch", "WebFetch", "Read", "Grep", "Glob", "Bash(./note *)", "Bash(./note-link *)"]
    assert "Write" not in argv[argv.index("--tools") + 1] and argv[argv.index("--session-id") + 1] == "s-1"
    assert argv[argv.index("--add-dir") + 1] == "/p" and "--resume" not in argv
    # the file tools stay in the working folder (and the project the judge is given): `--restricted`, which also makes
    # Claude Code ignore the folder's settings files, so the job's hooks come in through `--settings`
    assert "--restricted" in argv and "--setting-sources" not in argv and argv.count("--add-dir") == 1
    assert argv[argv.index("--settings") + 1] == "/run/job/.claude/settings.local.json"
    later = crew.tools_argv("claude", model="sonnet", session="s-1", resume=True, budget=None)
    assert "--resume" in later and "--session-id" not in later and "--add-dir" not in later and "--max-budget-usd" not in later
    editor = crew.tools_argv("claude", model="sonnet", session="", resume=False, budget=None, read_only=True)
    assert editor[editor.index("--tools") + 1] == "Read" and editor[editor.index("--allowedTools") + 1:] == ["Read"]
    assert "--restricted" in editor and "--add-dir" not in editor


def test_a_process_that_ignores_the_first_stop_is_killed_by_its_pid_after_the_wait(tmp_path):
    code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)"
    stubborn = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    polite = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert stubborn.stdout.readline().strip() == "up"
        started = time.monotonic()
        crew.stop_processes([stubborn, polite], kill_after=1.0)
        assert stubborn.poll() == -9 and polite.poll() == -15
        assert 0.9 < time.monotonic() - started < 10
    finally:
        for p in (stubborn, polite):
            if p.poll() is None:
                p.kill()


def test_a_result_without_a_cost_counts_one_twentieth_of_the_cap_and_the_cap_ends_the_run():
    r = object.__new__(crew.Runner)
    r.rules, r.cost, r.reason, r.stop_flag = {"cap_usd": 10.0}, 0.0, None, crew.threading.Event()
    r._reason_lock = crew.threading.Lock()
    job = crew.Job("rules", [])

    class FakeCall:
        def __init__(self, cost):
            self._c = cost

        def cost(self):
            return self._c
    r.count_cost(job, FakeCall(None))
    assert r.cost == 0.5 and r.reason is None
    r.count_cost(job, FakeCall(9.5))
    assert r.cost == 10.0 and r.reason == crew.USAGE_CAP and r.stop_flag.is_set()


# ---- the wrappers and the note command's --run -----------------------------------------------------

def test_the_wrapper_runs_the_hooks_note_command_with_the_copy_run_and_session(tmp_path):
    text = crew.wrapper_text(tmp_path / "copy", "researchrun-laptop-abcd1234", "sess-1", "note", "review-1")
    assert text.startswith("#!/bin/sh\n") and "-m gatekeeper.hooks note \"$@\" --copy" in text
    assert "--run researchrun-laptop-abcd1234 --session sess-1" in text and '"$@"' in text and "--argument" in text
    # the fixed flags come after the job's own arguments, so argparse keeps ours
    last = text.splitlines()[-1]
    assert last.index('"$@"') < last.index("--copy") < last.index("--run") < last.index("--session") < last.index("--folder")
    link = crew.wrapper_text(tmp_path / "copy", "researchrun-laptop-abcd1234", "sess-1", "note-link", "review-1")
    assert "-m gatekeeper.hooks note-link \"$@\" --copy" in link and "--run" not in link


def test_a_note_found_in_a_run_is_linked_to_it_and_a_run_id_that_is_no_run_is_refused(world, ups):
    up = ready(world, ups)
    run = "researchrun-laptop-00000001"
    out = up.submit({"action": "add_item", "kind": "ResearchRun", "item_id": run, "fields": {"rules": "{}", "jobs": "[]"}})
    assert out["outcome"]["outcome"] == "accepted", out
    done = note(world, "--title", "T", "--summary", "S", "--address", "a", "--run", run, "--supports", LN1)
    assert done.returncode == 0, done.stderr
    [row] = rows(world, "MATCH (n:ResearchNote)-[:FOUND_IN]->(r:ResearchRun) RETURN n.id AS n, r.id AS r")
    assert row["r"] == run
    err = refused(note(world, "--title", "T2", "--summary", "S", "--address", "b", "--run", IDEA), "is not a research run")
    assert "--run" not in err
    assert len(rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id")) == 1


def test_the_crew_slip_lines_are_in_the_helpers_slip_lines_and_parse_on_the_team_kinds():
    kinds = load_kinds(REPO / "kinds" / "team.toml")
    for line in research.CREW_SLIP_LINES:
        slips.parse_grant(line, kinds)
        assert line in research.SLIP_LINES and line in hooks.SLIP_LINES
    assert research.SLIP_LINES.index(research.CREW_SLIP_LINES[0]) > research.SLIP_LINES.index("link ResearchNote REPLACES ResearchNote")
    assert crew.kinds_allow_crew(kinds)


# ---- the refusals: each says why in one line and writes nothing ------------------------------------------

def test_a_run_is_refused_while_no_gatekeeper_is_running(world):
    log = (world.laptop / "changes.jsonl").read_bytes()
    refused_by_crew(crew_cli(world), "All-Nighter is not running")
    assert not (world.tmp / "crew").exists() and (world.laptop / "changes.jsonl").read_bytes() == log  # nothing was logged


def test_a_run_is_refused_for_a_copy_whose_kinds_have_no_crew_kinds(tmp_path, ups):
    base = subprocess.run(["git", "show", "305cde5:kinds/team.toml"], cwd=REPO, capture_output=True)
    if base.returncode != 0:
        pytest.skip("the commit before the crew's kinds is not in this checkout")
    old = tmp_path / "old-team.toml"
    old.write_bytes(base.stdout)
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "laptop", "laptop", tmp_path / "owner.pub", old)
    helper, helper_pub = keys.generate_keypair()
    old_kinds = load_kinds(old)   # the slip holds the lines the old kinds file can read: a kind added later never breaks this
    def readable(line):
        try:
            slips.parse_grant(line, old_kinds)
        except slips.SlipError:
            return False
        return True
    data = helper_slip_text(L, "laptop", helper_pub, [x for x in hooks.SLIP_LINES if x not in CREW_LINES and readable(x)], 1)
    install_slip(Copy.open(root), data, keys.sign(owner, data))
    store_helper_key(Copy.open(root), L, helper)
    (tmp_path / "shared").mkdir()
    ups(root, tmp_path / "shared", L, every="30").ready()
    done = subprocess.run([sys.executable, "-m", "gatekeeper", "crew", str(root), "--claude", CLAUDE], capture_output=True, text=True, env=ENV,
                          timeout=120)
    refused_by_crew(done, "this copy's kinds have no research runs", "take the newer kinds file")
    assert not (tmp_path / "crew").exists()


def test_a_run_is_refused_when_the_laptops_helper_slip_lacks_the_crew_lines(tmp_path, ups):
    w = make_world(tmp_path, crew_lines=False)
    try:
        ready(w, ups)  # up running, version 1 and the event signed
        refused_by_crew(crew_cli(w), "helper slip lacks the crew's lines")
        nothing_written(w)
    finally:
        w.close_all()


def test_a_run_is_refused_for_a_copy_with_no_idea_or_an_idea_that_is_not_there(world, ups):
    up = ups(world.laptop, world.shared, L, every="30").ready()
    refused_by_crew(crew_cli(world), "no idea yet")
    nothing_written(world)
    sign(world, up, first())
    refused_by_crew(crew_cli(world, "--idea", "idea-laptop-nope"), "there is no idea idea-laptop-nope")
    nothing_written(world)


def test_a_run_is_refused_when_claude_is_missing_or_not_logged_in(world, ups, tmp_path):
    ready(world, ups)
    missing = subprocess.run([sys.executable, "-m", "gatekeeper", "crew", str(world.laptop), "--claude", str(tmp_path / "no-such-claude")],
                             capture_output=True, text=True, env=ENV, timeout=120)
    refused_by_crew(missing, "`claude` is not installed or does not run")
    nothing_written(world)
    fake = tmp_path / "fake-claude"
    fake.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "9.9 (Claude Code)"; exit 0; fi\n'
                    'echo \'{"loggedIn": false}\'\n')
    fake.chmod(0o755)
    out = subprocess.run([sys.executable, "-m", "gatekeeper", "crew", str(world.laptop), "--claude", str(fake)], capture_output=True,
                         text=True, env=ENV, timeout=120)
    refused_by_crew(out, "`claude` is not logged in")
    nothing_written(world)


def test_a_person_who_has_signed_nothing_cannot_have_a_run(world, ups):
    ready(world, ups)
    refused_by_crew(crew_cli(world, "--person", "zed"), "zed has confirmed nothing on this team yet")
    nothing_written(world)


def test_the_options_are_checked_before_anything_else(world, ups):
    ready(world, ups)
    refused_by_crew(crew_cli(world, "--minutes", "0"), "--minutes must be above 0")
    refused_by_crew(crew_cli(world, "--jobs", "rules,nonsense"), "no such job: nonsense")
    refused_by_crew(crew_cli(world, "--project", "/no/such/folder"), "is not a folder")
    nothing_written(world)


def test_status_and_stop_with_no_run_say_so_and_change_nothing(world, ups):
    ready(world, ups)
    done = crew_cli(world, "--status")
    assert done.returncode == 0 and "No crew run has been made for this copy." in done.stdout
    done = crew_cli(world, "--stop")
    assert done.returncode == 0 and "nothing was stopped" in done.stdout
    nothing_written(world)


def test_the_stop_rule_does_not_stop_a_process_that_is_not_the_runner(world, tmp_path):
    folder = tmp_path / "crew" / "researchrun-laptop-deadbeef"
    folder.mkdir(parents=True)
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (folder / "state.json").write_text(json.dumps({"running": True, "pid": sleeper.pid, "copy_dir": str(world.laptop),
                                                       "copy_arg": str(world.laptop), "run": folder.name}))
        done = crew_cli(world, "--stop")
        assert "nothing was stopped" in done.stdout and sleeper.poll() is None  # `ps` does not show a crew runner for this pid
    finally:
        sleeper.kill()
        sleeper.wait()
    assert os.path.exists(folder / "state.json")


# ---- the environment a job gets --------------------------------------------------------------------------

def helper_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("real_session_helper", REPO / "tools" / "real-session" / "helper.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_crews_sign_in_names_are_the_real_session_helpers_and_a_jobs_environment_has_none():
    helper = helper_module()  # the helper stays standard-library only: it is compared here, never imported by the crew
    assert crew.AUTH_NAMES == helper.AUTH_NAMES and crew.KEEP_ENV == helper.KEEP
    environ = {**{n: "x" for n in helper.AUTH_NAMES}, "CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDE_CODE_ENTRYPOINT": "desktop",
               "CLAUDE_CODE_SSE_PORT": "1", "ANTHROPIC_MODEL": "m", "HOME": "/h", "PATH": "/bin"}
    assert crew.dropped_names(environ) == helper.dropped_names(environ)
    env = crew.child_env(environ, PYTHONPATH="/src")
    assert env == {**helper.child_env(environ, scrub_auth=True), "PYTHONPATH": "/src"}
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_ENTRYPOINT" not in env and env["CLAUDE_CODE_OAUTH_TOKEN"] == "t"
    assert env["ANTHROPIC_MODEL"] == "m" and env["HOME"] == "/h" and env["DO_NOT_TRACK"] == "1"


def test_every_call_of_the_crew_scrubs_the_sign_in_names(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    seen = []
    real = subprocess.Popen

    class Spy(real):
        def __init__(self, *a, **kw):
            seen.append(kw.get("env"))
            super().__init__(*a, **kw)
    monkeypatch.setattr(crew.subprocess, "Popen", Spy)
    call = crew.Call([sys.executable, "-c", "print('{}')"], "p", tmp_path, tmp_path / "t.jsonl", tmp_path / "e.log")
    call.start()
    call.proc.wait()
    assert seen and "ANTHROPIC_API_KEY" not in seen[0] and "CLAUDE_CODE_USE_BEDROCK" not in seen[0] and seen[0]["DO_NOT_TRACK"] == "1"


# ---- the cap -----------------------------------------------------------------------------------------------

def test_the_calls_of_a_round_never_get_more_than_what_is_left_of_the_cap_in_total():
    assert crew.split_budget(10.0, 6) == 1.66 and 6 * 1.66 <= 10.0
    assert crew.split_budget(0.5, 6) == 0.08 and crew.split_budget(0.07, 6) == 0.01
    assert crew.split_budget(0.05, 6) == 0.0 and crew.split_budget(0.0, 2) == 0.0 and crew.split_budget(-1, 2) == 0.0 and crew.split_budget(5, 0) == 0.0
    for left in (0.06, 0.37, 1.0, 3.33, 7.77):
        for n in range(1, 7):
            assert crew.split_budget(left, n) * n <= left + 1e-9


def bare_runner(cap, minutes=30.0, cost=0.0, spent=0.0, jobs=("rules", "field")):
    r = object.__new__(crew.Runner)
    r.rules = {"cap_usd": cap, "minutes": minutes, "rounds": 9}
    r.cost, r.reason, r.stop_flag, r.quiet, r.round = cost, None, crew.threading.Event(), 0, 1
    r._reason_lock = crew.threading.Lock()
    r.jobs = [crew.Job(n, []) for n in jobs]
    for j in r.jobs:
        j.status = "waiting"
    r.t0 = time.monotonic() - spent
    return r


def test_no_round_starts_that_the_cap_or_the_time_box_would_end_at_once():
    r = bare_runner(cap=0.5, cost=0.49)  # two jobs need at least 0.02
    r.decide()
    assert r.reason == crew.USAGE_CAP
    r = bare_runner(cap=0.5, cost=0.3)
    r.decide()
    assert r.reason is None
    r = bare_runner(cap=10, minutes=1.0, spent=55.0)  # 5 seconds of a minute left, under the ten a round needs
    r.decide()
    assert r.reason == crew.TIME_BOX
    r = bare_runner(cap=10, minutes=1.0, spent=30.0)
    r.decide()
    assert r.reason is None
    r = bare_runner(cap=10, minutes=0.1, spent=0.5)  # a short box: half of it is the least
    r.decide()
    assert r.reason is None
