"""The morning summary: built from the run folder alone, so a run that died with the laptop still gets one."""
from __future__ import annotations

import json
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path

from gatekeeper import decided, partreport, switches
from . import cards, checks, donewhen, layout, merge, plan, power, procs, safety, usage
from .layout import Kit, RunPaths

OVERTURN_NOTE = "Overturning one line is not built yet; undo the part instead."
NO_KINDS_LINE = ("This copy cannot record Decided lines until it takes the newer kinds (start offers it).")
WAITING_NOTE = "Some things wait for you below."
NO_DEMO_STEPS = "This copy has no demo steps, so there is no demo check."
CUT = 100

STILL_WORKING = "was still working when this was read"
PROGRAMS = {"claude": "Claude Code", "codex": "Codex"}
HELPER_ENDS = {
    "finished": "finished its part",
    "needs-person": "stopped to ask you something",
    "error": "ended with an error",
    "max-turns": "ran out of turns before it finished",
    "stopped": "was stopped",
    "cap": "was stopped when a usage limit or cap was reached",
    "usage-line": "was stopped at the usage line of its account",  # stand-in words (picks page)
    "near": "stopped when its sign-in passed its give-back line; its part was given back",  # stand-in words (picks page)
    "stop-time": "was stopped at the stop time",
    "dropped": "was stopped because its part left the plan",
    "claim-missing": "did not take its part, so it was stopped",
    "checklist-failed": "finished, but not every 'done when' item passed",
    "checks-failed": "finished, but the run's check of its work failed, so the part was given back",  # stand-in words (picks page)
    "given-back": "gave its part back to the open list",   # stand-in words (picks page)
}
# Why no merge was tried, for each way a helper ended that is not "finished" (its own true words).
NO_MERGE_WHY = {
    "needs-person": "the helper stopped to ask you something (see \"Waiting for you\" above), so no merge was tried",
    "error": "the helper ended with an error, so no merge was tried",
    "max-turns": "the helper ran out of turns before it finished, so no merge was tried",
    "stopped": "the helper was stopped before it finished, so no merge was tried",
    "cap": "the helper was stopped when a usage limit or cap was reached, before it finished, so no merge was tried",
    "usage-line": "the helper was stopped at the usage line of its account, before it finished, so no merge was tried",  # stand-in words (picks page)
    "near": "the helper stopped when its sign-in passed its give-back line and gave its part back, so no merge was tried",  # stand-in words (picks page)
    "stop-time": "the helper was stopped at the stop time before it finished, so no merge was tried",
    "dropped": "the helper was stopped because its part left the plan, so no merge was tried",
    "claim-missing": "the helper did not take its part and was stopped, so no merge was tried",
    "given-back": "the helper gave its part back to the open list, so no merge was tried",   # stand-in words (picks page)
}
PROOF_CUT = 160
NEVER_CAME_UP = "it never came up"
DID_NOT_START = "did not start:"
ERROR_NOTE = "the run stopped with an error: "
LIMIT_NOTE = re.compile(r"Claude's (.+?) limit was reached")
# the card the runner saves for a helper that changed the hook files in its folder (`Night.tampered_card`)
TAMPERED = "Helper {n} changed the hook launcher in its folder"
TAMPERED_ENDED = "was stopped because it changed the hook files in its folder"
# how `merge.try_merge` words a branch it refused for safety
UNSAFE_REASONS = ("it changes the hooks' own files", "a commit of it holds the stored Claude token",
                  "a commit of it holds a private key of the kit")
UNSAFE_TAKE = 'Do not merge it as it is: see its card under "Waiting for you".'
TAMPERED_NO_MERGE = "the helper changed the hook files in its folder and was stopped, so no merge was tried"
GAP_WORDS = {
    "slept": "The laptop slept",
    "restarted": "The laptop restarted or lost power",
    "stopped": "The run was not running",
}
EARLY_WORDS = {
    "slept": "the laptop slept",
    "restarted": "the laptop restarted or lost power",
    "stopped": "the run was ended",
}


# ---- small helpers ------------------------------------------------------------------------------

def _local(text) -> str | None:
    """Local time HH:MM of a UTC time text (or a datetime or epoch seconds); None when it cannot be read."""
    if text in (None, ""):
        return None
    try:
        if isinstance(text, datetime):
            when = text if text.tzinfo else text.replace(tzinfo=timezone.utc)
        elif isinstance(text, (int, float)):
            when = datetime.fromtimestamp(text, timezone.utc)
        else:
            when = layout.parse_utc(text)
    except (ValueError, OSError, OverflowError):
        return None
    return when.astimezone().strftime("%H:%M")


def _span(seconds) -> str:
    try:
        minutes = int(round(float(seconds) / 60))
    except (TypeError, ValueError):
        return ""
    if minutes < 1:
        return "less than a minute"
    hours, rest = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'' if hours == 1 else 's'}")
    if rest:
        parts.append(f"{rest} minute{'' if rest == 1 else 's'}")
    return " ".join(parts)


def _cut(text: str, limit: int = CUT) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    if text[limit - 1] != " " and " " in head:  # cut at a word boundary, not inside a word
        head = head[:head.rindex(" ")]
    return head.rstrip(" ,;:-") + "…"


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def _kit_of(run_json: dict) -> Kit:
    return Kit(project=Path(run_json.get("project") or "."), home=Path(run_json.get("home") or "."),
               copy=Path(run_json.get("copy") or "."), mode=run_json.get("mode", ""),
               person=run_json.get("person", ""), python="", src="", relate=None)


def runner_alive(run_json: dict) -> bool:
    """Whether the run's process lives: the pid in run.json is alive and its command line is this package's
    own. A detached run is `python -m gatekeeper.overnight _run RUN_DIR` (the command line holds the run's
    folder or id); a `--foreground` run is `python -m gatekeeper.overnight start ... --foreground` (the run
    is made inside that process, so its folder is not on the command line). `status`, `stop` and the
    summary all use this one rule."""
    pid = run_json.get("runner_pid")
    if not procs.alive(pid):
        return False
    command = procs.command_of(pid)
    if "gatekeeper.overnight" not in command:
        return False
    words = command.split()
    run_id, home = run_json.get("id"), run_json.get("home")
    if "_run" in words:
        return bool((run_id and str(run_id) in command)
                    or (home and run_id and str(Path(home) / "overnight" / str(run_id)) in command))
    return "start" in words and "--foreground" in words


_runner_alive = runner_alive


# ---- the demo check -----------------------------------------------------------------------------

def _step_why(step: dict) -> str:
    from gatekeeper import cli
    try:
        if step.get("state") == "broken by a cut":
            return "; ".join(cli._reason_line(r) for r in step.get("reasons") or [])
        if step.get("state") == "run it again":
            return "; ".join(cli._change_line(c) for c in step.get("changes") or [])
    except Exception:  # a plain line is a help, never a reason to fail the summary
        return ""
    return ""


_NO_DEMO = re.compile(r"^idea (\S+) has no demo: no demo steps have been signed for it$")


def _demo_note(message: str, names: dict) -> str:
    """The demo state's error in plain words; an idea with no demo is named by its title when it is known."""
    found = _NO_DEMO.match(str(message))
    if not found:
        return str(message)
    return f"The idea \"{names.get(found.group(1)) or found.group(1)}\" has no demo steps set for it yet."


def _idea_names(reader) -> dict:
    from gatekeeper import demostate
    try:
        return {i["id"]: i["title"] for i in reader(demostate.IDEAS)}
    except Exception:
        return {}


def _saved_note(kit: Kit, note: str) -> str:
    """A note saved in demo-end.json, in plain words; the idea's title is read from the copy."""
    if not _NO_DEMO.match(str(note)):
        return str(note)
    from gatekeeper import demostate
    from gatekeeper.copy import Copy
    names = {}
    try:
        import relate
        conn = relate.connect(str(Copy.open(kit.copy).graph_dir), read_only=True)
        try:
            names = _idea_names(demostate.Reader(conn))
        finally:
            conn.close()
    except Exception:
        pass
    return _demo_note(note, names)


def demo_snapshot(kit: Kit, idea: str | None) -> dict:
    """The demo check, read-only: the steps and their state. Never runs a demo step."""
    from gatekeeper import demostate
    from gatekeeper.copy import Copy
    try:
        copy = Copy.open(kit.copy)
        if not all(k in copy.kinds.fields for k in ("Demo", "DemoStep", "Run")):
            return {"steps": [], "note": NO_DEMO_STEPS}
        import relate
        conn = relate.connect(str(copy.graph_dir), read_only=True)
        try:
            reader = demostate.Reader(conn)
            try:
                state = demostate.demo_state(reader, copy.changes_path, idea=idea,
                                             now=demostate.utcnow(), project=kit.project)
            except demostate.DemoStateError as error:
                return {"steps": [], "note": _demo_note(str(error), _idea_names(reader))}
        finally:
            conn.close()
    except demostate.DemoStateError as error:
        return {"steps": [], "note": str(error)}
    except Exception as error:  # the read is a help: a copy it cannot read is a plain line, not an error
        return {"steps": [], "note": f"The demo check could not be read ({type(error).__name__})."}
    steps = [{"id": s["id"], "title": s["text"], "state": s["state"], "why": _step_why(s)}
             for s in state["steps"]]
    return {"steps": steps, "note": "" if steps else NO_DEMO_STEPS}


def _demo_part(run: RunPaths, run_json: dict) -> dict:
    start = layout.read_json(run.demo_start)
    end = layout.read_json(run.demo_end)
    fresh = False
    if end is None:
        try:
            end = demo_snapshot(_kit_of(run_json), (run_json.get("settings") or {}).get("idea"))
        except Exception:
            end = {"steps": [], "note": "The demo check could not be read."}
        fresh = True
    out = {"start_saved": start is not None, "end_saved": not fresh, "changed": [], "run_again": [],
           "steps": end.get("steps", []), "note": _saved_note(_kit_of(run_json), end.get("note", ""))}
    before = {s["id"]: s for s in (start or {}).get("steps", [])}
    for step in end.get("steps", []):
        old = before.get(step["id"])
        if old is not None and old.get("state") != step.get("state"):
            out["changed"].append({"id": step["id"], "title": step["title"], "before": old.get("state"),
                                   "after": step["state"], "why": step.get("why", "")})
        if step.get("state") == "run it again":
            out["run_again"].append({"id": step["id"], "title": step["title"], "why": step.get("why", "")})
    return out


# ---- the helpers --------------------------------------------------------------------------------

def _line_text(raw: str) -> str:
    """The short text of one stream line: an assistant's last words or the tool it called; '' if none."""
    try:
        obj = json.loads(raw)
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    for holder in (obj.get("message"), obj.get("item"), obj.get("msg"), obj):
        if not isinstance(holder, dict):
            continue
        content = holder.get("content")
        if isinstance(content, list):
            found = ""
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text" and str(part.get("text", "")).strip():
                    found = str(part["text"])
                elif part.get("type") == "tool_use" and part.get("name"):
                    found = f"used the tool {part['name']}"
            if found:
                return found
        for key in ("text", "command", "message"):
            if isinstance(holder.get(key), str) and holder[key].strip():
                return holder[key]
    return ""


def _where_stopped(stream: Path) -> dict | None:
    lines = procs.read_stamped(stream)
    if not lines:
        return None
    text = ""
    for _, raw in reversed(lines):
        text = _line_text(raw)
        if text:
            break
    return {"at": lines[-1][0], "at_local": _local(lines[-1][0]), "text": _cut(text) if text else ""}


def _tampered(record: dict, saved_cards) -> bool:
    """Whether the run saved the hook-files card for this helper (it was stopped for changing them)."""
    n = record.get("n")
    return record.get("end_reason") == "stopped" and any(
        isinstance(c, dict) and c.get("n") == n and str(c.get("question") or "").startswith(TAMPERED.format(n=n))
        for c in saved_cards)


def _unsafe_branch(record: dict, last: dict | None, tampered: bool, saved_cards) -> bool:
    """Whether the run refused this helper's branch for safety, so it must not be merged as it is: its newest
    merge try was refused for the stored Claude token, a private key of the kit or for changing the hooks' own files (`merge.try_merge`),
    the run saved the card for that refusal (it names the branch), or the helper was stopped for changing the
    hook files in its folder (`tampered`)."""
    if tampered:
        return True
    reason = str((last or {}).get("reason") or "")
    if not (last or {}).get("merged") and reason.startswith(UNSAFE_REASONS):
        return True
    branch, n = record.get("branch"), record.get("n")
    return bool(branch) and any(
        isinstance(c, dict) and c.get("n") == n and c.get("source") == "refused-call"
        and str(c.get("question") or "").startswith((f"{branch} changes ", f"{branch} holds the stored Claude token",
                                                      f"{branch} holds a private key of the kit"))
        for c in saved_cards)


UNCHECKED_TAKE = ("It could not be checked for the stored Claude token, a private key of the kit or for changes to the hooks' own files, "
                  "so look at it before you merge it")


MOVED_TAKE = ("The branch moved after it was checked, so look at it before you merge it")


def _run_shallow(run_json: dict) -> str | None:
    """The copy of the project's shallow file the run saved at its start, else None."""
    try:
        found = layout.run_root(Path(run_json["home"]), run_json["id"]) / layout.SHALLOW_AT_START
    except (KeyError, TypeError):
        return None
    return str(found) if found.is_file() else None


def _checked_unsafe(record: dict, run_json: dict, integration: str) -> tuple[str | None, str | None, bool]:
    """(why the branch must not be merged as it is, else None; why it could not be checked, else None; whether
    the branch moved since it was checked), from the check the runner saved in the record when the helper ended
    (`runner.check_unsafe`, with the commit id it read: `tip`); for a record with no saved check, or a saved
    clean one with no commit id (a run made before it), the same two checks made now in the project's own folder
    (`merge.unsafe_reason`, read-only). A check that cannot be made is the second part, never "clean"; so is a
    saved clean check whose branch cannot be read now ("its branch could not be read"). A saved clean check
    counts only while the branch still points at the commit it read: a branch that moved is the third part."""
    saved = record.get("unsafe")
    branch = record.get("branch")
    project = run_json.get("project")
    if isinstance(saved, dict) and "reason" in saved:
        if saved.get("checked") is False:
            return None, str(saved.get("why") or "no reason was given"), False
        if saved["reason"]:
            return str(saved["reason"]), None, False
        checked = saved.get("tip")
        if isinstance(checked, str) and checked:
            if not (isinstance(project, str) and project and isinstance(branch, str) and branch):
                return None, "its branch could not be read", False
            now = merge.branch_tip(Path(project), branch)
            if not now:
                return None, "its branch could not be read", False
            return None, None, checked != now
        # a saved clean check with no commit id cannot be tied to the branch: the check is made again below
    if not isinstance(branch, str) or not branch:
        return None, "it has no branch", False
    if not isinstance(project, str) or not project:
        return None, "the run does not say where the project is", False
    try:
        return merge.unsafe_reason(Path(project), branch, integration, run_json.get("base_commit"),
                                   start=record.get("start_commit"),
                                   expected_token=merge.token_expected(run_json.get("settings")),
                                   shallow_file=_run_shallow(run_json)), None, False
    except merge.CouldNotCheck as error:
        return None, str(error), False
    except Exception:  # a folder git cannot read is not a clean branch
        return None, "the check itself failed", False


def _branch_state(worktree) -> dict | None:
    if not worktree:
        return None
    try:
        state = merge.branch_state(Path(worktree))
    except Exception:  # a worktree that is gone has nothing to report
        return None
    return state if isinstance(state, dict) else None


def _checklist(found) -> dict | None:
    """The helper's 'done when' verdict as the summary shows it: each item with pass, fail or not reported,
    and the proof given cut to 160 characters. None when the part had no list."""
    if not isinstance(found, dict) or not isinstance(found.get("items"), list):
        return None
    items = [{"k": i.get("k"), "item": i.get("item", ""), "passed": i.get("passed"),
              "proof": _cut(i.get("proof") or "", PROOF_CUT)} for i in found["items"] if isinstance(i, dict)]
    return {"all_passed": bool(found.get("all_passed")), "items": items}


def _draft_cards(run_json: dict, helpers: list[dict], records: list[dict]) -> list[dict]:
    """A card for each part whose helper drafted a 'done when' list that no person has accepted yet; one
    card per part. An item no helper can ever meet carries its reason in `refused` ({k: why}); a part
    already merged tonight says that accepting the list only affects later runs."""
    out, seen = [], set()
    home = Path(run_json.get("home") or ".")
    for record in records:
        part = record.get("part") or {}
        if not record.get("drafted_done_when") or part.get("id") in seen:
            continue
        data = donewhen.load(home, part.get("id"))
        if data is None or data.get("status") != "draft":
            continue
        seen.add(part.get("id"))
        name = part.get("title") or part.get("id")
        merged = any(h["merged"] for h in helpers if h["part"].get("id") == part.get("id"))
        accept = layout.command(f"done-when {shlex.quote(str(part.get('id')))} --accept", run_json.get("project"),
                                run_json.get("home"), (run_json.get("settings") or {}).get("idea"))
        out.append({"id": f"done-when-{part.get('id')}", "part": part, "n": record.get("n"),
                    "question": f"Helper {record.get('n')} drafted a 'done when' list for {name}; "
                                f"accept it with: {accept}",
                    "items": list(data.get("items") or []), "source": "done-when-draft",
                    "refused": donewhen.refused_items(data),
                    "note": ("This part is already merged tonight, so accepting the list only affects later runs."
                             if merged else None)})
    return out


def _commits_past_start(run_json: dict, record: dict, integration: str) -> int:
    """How many commits the helper's branch has past where it started (`git rev-list --count
    <start>..<branch>`, through the run's safe git settings and a time limit), counted in the project's own
    folder only: a helper controls its own folder (it can point its `.git` link elsewhere). The start is
    the helper's saved `start_commit`, else the run's first commit. 0 when it cannot be counted."""
    branch = record.get("branch")
    project = run_json.get("project")
    start_at = record.get("start_commit") or run_json.get("base_commit")
    if not (isinstance(branch, str) and branch and isinstance(project, str) and project and Path(project).is_dir()
            and isinstance(start_at, str) and start_at):
        return 0
    try:
        done = merge._git(Path(project), "rev-list", "--count", f"{start_at}..{branch}",
                          timeout=merge.GIT_TIMEOUT)
        return int(done.stdout.strip() or 0) if done.returncode == 0 else 0
    except Exception:  # a folder git cannot read has nothing to report
        return 0


def _cap_end(record: dict, run_json: dict) -> tuple[str, str]:
    """How a helper ended with reason "cap", in its own true words: (the end, why no merge was tried). The
    runner ends helpers "cap" both at the person's cap and at Claude's or Codex's own limit, so the run's
    `stop_cause` and notes say which."""
    cause = run_json.get("stop_cause")
    window = next((m.group(1) for m in map(LIMIT_NOTE.search, map(str, run_json.get("notes") or [])) if m), None)
    if record.get("program") == "codex":
        said = ("Codex's usage limit" if cause == "codex-limit" else "the usage cap you set" if cause == "usage-cap"
                else "the usage line of its account" if cause == "usage-line" else None)  # stand-in words (picks page)
    elif window:
        said = f"Claude's {window} limit"
    elif cause == "claude-limit":
        said = "Claude's usage limit"
    else:
        said = ("the usage cap you set" if cause == "usage-cap"
                else "the usage line of its account" if cause == "usage-line" else None)  # stand-in words (picks page)
    if said is None:
        return HELPER_ENDS["cap"], NO_MERGE_WHY["cap"]
    when = "at" if said.startswith(("the usage cap", "the usage line")) else "when"
    tail = "was reached" if when == "when" else ""
    ended = f"was stopped {when} {said}" + (f" {tail}" if tail else "")
    return ended, f"the helper {ended}, before it finished, so no merge was tried"


def _helper_entry(run: RunPaths, record: dict, merges: list[dict], integration: str, test_cmd,
                  project="your project", run_json=None, saved_cards=()) -> dict:
    run_json = run_json or {}
    n = record.get("n")
    branch = record.get("branch")
    tried = [m for m in merges if m.get("branch") == branch]
    last = tried[-1] if tried else None
    tampered = _tampered(record, saved_cards)
    commit = reason = None
    merged = False
    if last is not None:
        merged = bool(last.get("merged"))
        commit = last.get("commit") if merged else None
        reason = None if merged else (last.get("reason") or "it was not merged")
    elif isinstance(record.get("merge"), dict) and record["merge"].get("commit"):
        merged, commit = True, record["merge"]["commit"]
    elif not test_cmd:
        reason = "no test command was given, so nothing merges"
    elif record.get("end_reason") == "checklist-failed":
        reason = "not every 'done when' item passed, so no merge was tried"
    elif record.get("end_reason") == "checks-failed":
        reason = "the run's check of its work failed, so the part was given back"  # stand-in words (picks page)
    elif record.get("end_reason") != "finished":
        ended = record.get("end_reason")
        reason = (TAMPERED_NO_MERGE if tampered else _cap_end(record, run_json)[1] if ended == "cap" else NO_MERGE_WHY.get(ended)) or (
            "no record says how the helper ended, so no merge was tried" if ended is None
            else f"the helper ended ({ended}), so no merge was tried")
    else:
        reason = "no merge was tried"
    tests_passed = bool(last.get("tests_passed")) if merged and last is not None else None
    undo = None
    if merged and commit:
        try:
            undo = merge.undo_line(integration, commit)
        except Exception:
            undo = f"git revert -m 1 {commit} on {integration}"
        undo = undo.removeprefix("undo this part: ")
    ended = record.get("end_reason")
    if ended is None:
        ended_text = (STILL_WORKING if procs.alive(record.get("pid"))
                      else "ended with no record of why")
    elif tampered and ended == "stopped":
        ended_text = TAMPERED_ENDED
    elif ended == "cap":
        ended_text = _cap_end(record, run_json)[0]
    else:
        ended_text = HELPER_ENDS.get(ended, f"ended ({ended})")
    paths = run.helper(int(n)) if isinstance(n, int) else None
    worktree = record.get("worktree")
    worktree = worktree if isinstance(worktree, str) and worktree else None
    folder = worktree if worktree and Path(worktree).is_dir() else None
    state = _branch_state(worktree)
    take = None
    if not merged and branch and (record.get("pid") or not record.get("claim_line")):
        failed = any(str(note).startswith(f"Helper {n}'s work could not be committed")
                     for note in run_json.get("notes") or [])
        committed = bool(record.get("wip_commit")) or _commits_past_start(run_json, record, integration) > 0
        if failed and not committed:
            first = "Its work could not be committed, so it stays uncommitted in its folder. "
        elif committed:
            first = "Its work is committed on its branch. "
        else:
            first = "It committed no work. "
        why, unchecked, moved = _checked_unsafe(record, run_json, integration) if committed else (None, None, False)
        if why:
            first += f"Do not merge it as it is: {why}."
        elif committed and _unsafe_branch(record, last, tampered, saved_cards):
            first += UNSAFE_TAKE  # the stronger line: a refused merge, a tampered stop or a saved reason come first
        elif unchecked:
            first += f"{UNCHECKED_TAKE} ({unchecked})."
        elif moved:
            first += f"{MOVED_TAKE}."
        elif committed:
            first += (f"If you want it, run `git merge {branch}` in {project}"
                      + (", or press Merge on the Agents screen (that needs the run's test command)." if test_cmd else "."))
        # a helper that ended with nothing to take and no question to answer has nothing to say
        take = first.strip() if committed or failed or record.get("end_reason") == "needs-person" else None
    refused = None
    if not record.get("pid") and record.get("claim_line"):  # a start that was refused: nothing ever ran
        refused = " ".join(str(record["claim_line"]).split())
        if refused.lower().startswith(DID_NOT_START):
            refused = refused[len(DID_NOT_START):].strip()
        refused = refused or "no reason was given"
    return {
        "did_not_start": refused,
        "n": n, "part": record.get("part") or {}, "program": record.get("program"),
        "program_name": PROGRAMS.get(record.get("program"), str(record.get("program") or "a helper")),
        "end_reason": ended, "ended_text": ended_text, "branch": branch,
        "merged": merged, "merge_commit": commit, "tests_passed": tests_passed, "undo": undo,
        "not_merged_reason": reason, "take_it": take, "folder": folder,
        "checklist": _checklist(record.get("done_when")),
        "checks": checks.summary_view(record),
        "stopped_at": _where_stopped(paths.stream) if paths else None,
        "branch_state": state,
    }


# ---- the Decided lines --------------------------------------------------------------------------

def _match(task: dict | None, helpers: list[dict]) -> dict | None:
    """The helper's part a Decided line belongs to, by the line's task (its Work): first the task's
    title or its Work id is exactly the part's title or id (case and spacing ignored); else the
    longer of the two titles contains the shorter (at least 4 letters), the longest part title
    winning. None when nothing fits."""
    if not task:
        return None
    title, work = _norm(task.get("title")), _norm(task.get("work"))
    for helper in helpers:
        part = helper["part"]
        part_id, part_title = _norm(part.get("id")), _norm(part.get("title"))
        if (part_id and part_id in (title, work)) or (part_title and part_title == title):
            return part
    best = None
    for helper in helpers:
        part_title = _norm(helper["part"].get("title"))
        if len(part_title) >= 4 and title and (part_title in title or (len(title) >= 4 and title in part_title)):
            if best is None or len(part_title) > len(_norm(best.get("title"))):
                best = helper["part"]
    return best


def _decided_part(kit_copy: Path, started_at, helpers: list[dict]) -> dict:
    try:
        read = decided.show(kit_copy, since=started_at)
    except decided.DecidedError as error:
        return {"no_kinds": False, "error": str(error), "count": 0, "groups": [], "other": [],
                "no_choices_logged": [], "left_out": [], "parts_by_work": {}, "overturn_note": None}
    if read.get("no_kinds"):
        return {"no_kinds": True, "error": None, "count": 0, "groups": [], "other": [],
                "no_choices_logged": [], "left_out": [], "parts_by_work": {}, "overturn_note": None}
    by_part: dict[str, dict] = {}
    other, left_out, parts_by_work = [], [], {}
    for item in read.get("decided", []):
        part = _match(item.get("task"), helpers)
        if item.get("type") == "left out":
            left_out.append(item)
        if part is None:
            other.append(item)
            continue
        if item.get("task") and item["task"].get("work"):
            parts_by_work[item["task"]["work"]] = part
        group = by_part.get(part["id"])
        if group is None:
            mine = [h for h in helpers if h["part"].get("id") == part["id"]]
            merged = [h for h in mine if h["merged"]]
            group = by_part[part["id"]] = {
                "part": part, "merged": bool(merged), "branches": [h["branch"] for h in mine if h["branch"]],
                "undo": [h["undo"] for h in merged if h["undo"]], "lines": []}
        group["lines"].append(item)
    return {"no_kinds": False, "error": None, "count": read.get("count", len(read.get("decided", []))),
            "groups": list(by_part.values()), "other": other,
            "no_choices_logged": read.get("no_choices_logged", []), "left_out": left_out,
            "parts_by_work": parts_by_work, "overturn_note": OVERTURN_NOTE if read.get("decided") else None}


def _reports_part(copy: Path, records: list[dict]) -> list[dict]:
    """The report of each helper that has one (switch `part_reports`), newest first: as the plan holds it now when the
    helper's saved id is in it (read once, read-only), else as the helper's record saved it."""
    saved = [(r, r["report"]) for r in records if isinstance(r.get("report"), dict)]
    if not saved:
        return []
    now: dict[str, dict] = {}
    if any(isinstance(s.get("id"), str) and s.get("id") for _, s in saved):
        try:
            from gatekeeper.pagedata import PageData
            data = PageData(copy)
            try:
                now = {r["id"]: r for r in partreport.every(data)}
            finally:
                data.close()
        except Exception:  # a plan that cannot be read leaves the saved copy of each report
            now = {}
    out = []
    for record, mine in saved:
        report = now.get(mine.get("id")) if isinstance(mine.get("id"), str) else None
        report = report or partreport.from_saved(mine)
        out.append({"id": report.get("id"), "n": record.get("n"), "end": report.get("end"), "by": report.get("by"),
                    "at": report.get("at"), "line": partreport.line(report), "title": report.get("title"),
                    "part": report.get("part"), "branch": report.get("branch"), "commit": report.get("commit"),
                    "tests": report.get("tests"), "text": report.get("text"), "in_plan": mine.get("id") in now})
    out.sort(key=lambda e: (e["at"] or "", e["id"] or ""), reverse=True)
    return out


def _cards_part(run: RunPaths, dec: dict, rights: dict | None = None) -> list[dict]:
    """The cards for a person; a left-out card shows the words of `rights` (the record the run read; the starter's when None)."""
    left = []
    if dec["left_out"]:
        try:
            left = cards.from_left_out(dec["left_out"], dec["parts_by_work"], rights)
        except Exception:
            left = []
    saved = cards.load(run)
    out, seen = [], set()
    for card in [*left, *saved]:  # left-out cards first
        key = (_norm((card.get("part") or {}).get("id")), _norm(card.get("question")))
        if key in seen:
            continue
        seen.add(key)
        out.append(card)
    return out


# ---- the summary --------------------------------------------------------------------------------

def _error_line(run_json: dict) -> str | None:
    for note in run_json.get("notes") or []:
        if str(note).startswith(ERROR_NOTE):
            return " ".join(str(note)[len(ERROR_NOTE):].split()) or None
    return None


def _hours_words(hours: float) -> str:
    return "less than 0.1" if 0 < hours < 0.05 else f"{hours:.1f}"


def _usage_part(run: RunPaths, run_json: dict, records: list[dict]) -> dict | None:
    """The usage line: the cap, the newest reading that applies to it (helper-hours used, or the week's
    percent, or that Claude gave none) and Claude's 5-hour window when one was read. None when the run has
    no readable cap."""
    settings = run_json.get("settings") or {}
    cap = settings.get("cap")
    words = usage.cap_words(cap)
    if not words:
        return None
    read = usage.newest_readings(run, records)
    now = datetime.now(timezone.utc)
    end = usage.time_of(run_json.get("stopped_at")) or now
    # a run that died with the laptop has no end: its helpers' time stops at its last sign of life
    gone = not run_json.get("stopped_at") and not _runner_alive(run_json)
    hours = usage.helper_hours(records, end, died=run if gone else None)
    week, five = read["week"], read["five_hour"]
    if cap.get("kind") == usage.ROOM:
        line = f"The helpers used {_hours_words(hours)} helper-hours."
    elif cap.get("kind") == "percent":
        if week:
            at = _local(week["at"])
            line = f"Claude's week read {week['percent']:g}%" + (f" at {at}" if at else "") + "."
        else:
            line = "Claude did not report its week, so the percent cap had no reading."
    else:
        line = f"The helpers used {_hours_words(hours)} helper-hours."
    five_line = None
    if five:
        at, resets = _local(five["at"]), _local(five["resets_at"])
        five_line = (f"Claude's 5-hour window read {five['percent']:g}%" + (f" at {at}" if at else "")
                     + (f" and resets at {resets}" if resets else "") + ".")
    text = (f"Usage: the run was {words}. {line}" if cap.get("kind") == usage.ROOM
            else f"Usage: the cap was {words}. {line}") + (f" {five_line}" if five_line else "")
    return {"cap": words, "hours": round(hours, 2), "week": week, "five_hour": five, "text": text}


def _stop_sentence(run_json: dict) -> str:
    """Why a run that ended ended, as a whole sentence."""
    settings = run_json.get("settings") or {}
    reason = run_json.get("stop_reason")
    if reason == "stop-time":
        until = _local(settings.get("until"))
        return "It stopped at the stop time you set" + (f" ({until})." if until else ".")
    if reason == "no-parts":
        return "It stopped because no parts were left."
    if reason == "stopped":
        return "You stopped it."
    if reason == "error":
        line = _error_line(run_json)
        return f"An error stopped it: {line.rstrip('.')}." if line else "An error stopped it."
    if reason == "cap":
        cause = run_json.get("stop_cause")
        window = next((m.group(1) for m in map(LIMIT_NOTE.search, map(str, run_json.get("notes") or [])) if m), None)
        if cause == "claude-limit" or (cause is None and window):
            return f"It stopped because Claude's {window or 'usage'} limit was reached."
        if cause == "codex-limit":
            return "It stopped because Codex's usage limit was reached."
        words = usage.cap_words(settings.get("cap"))
        if cause == "usage-line":
            return ("It stopped because every account was down to its usage line" + (f" ({words})." if words else "."))  # stand-in words (picks page)
        return "It stopped at the usage cap you set" + (f" ({words})." if words else ".")
    return "It ended."


def _ended_part(run_json: dict, report: dict) -> dict:
    stopped_at = run_json.get("stopped_at")
    if stopped_at:
        return {"state": "ended", "reason": run_json.get("stop_reason"), "last_heartbeat": None, "cause": None,
                "text": _stop_sentence(run_json)}
    if _runner_alive(run_json):
        return {"state": "running", "reason": None, "last_heartbeat": None, "cause": None,
                "text": "The run is still going."}
    beat = report.get("last_heartbeat")
    beat_at = _local(beat)
    cause = None
    gaps = report.get("gaps") or []
    if report.get("restarted"):
        cause = "restarted"
    elif gaps:
        last = gaps[-1]
        still_open = last.get("to") in (None, "")
        late = False
        try:
            late = beat is not None and layout.parse_utc(last["from"]) >= layout.parse_utc(
                beat if isinstance(beat, str) else beat.isoformat())
        except (ValueError, KeyError, AttributeError):
            pass
        if still_open or late:
            cause = last.get("kind")
    text = "The run stopped early"
    text += f"; its last heartbeat was at {beat_at}" if beat_at else "; it left no heartbeat"
    text += f": {EARLY_WORDS[cause]}." if cause in EARLY_WORDS else "."
    return {"state": "died", "reason": None, "last_heartbeat": beat, "cause": cause, "text": text}


def _not_started(run_json: dict, records: list[dict]) -> list[dict]:
    """The picked parts that have no helper record, each with the reason the runner wrote under
    `not_started` in run.json ("it never came up" when it wrote none)."""
    settings = run_json.get("settings") or {}
    given = run_json.get("not_started")
    given = given if isinstance(given, dict) else {}
    started = {(r.get("part") or {}).get("id") for r in records}
    out = []
    for part in settings.get("parts") or []:
        if not isinstance(part, dict) or part.get("id") in started:
            continue
        note = given.get(part.get("id"))
        note = note if isinstance(note, dict) else {}
        out.append({"id": part.get("id"), "title": note.get("title") or part.get("title") or part.get("id"),
                    "reason": " ".join(str(note.get("reason") or "").split()) or NEVER_CAME_UP,
                    "at": note.get("at")})
    return out


def _took(run_json: dict) -> list[dict]:
    """The parts a takes-next run started, each as `{"id", "title", "handout", "why", "by"}`: `by` is empty for a part
    the run took by itself and the person's name for one that person handed to this laptop."""
    out = []
    for item in run_json.get("took") or []:
        if isinstance(item, dict):
            out.append({k: " ".join(str(item.get(k) or "").split()) for k in ("id", "title", "handout", "why", "by")})
    return out


def _pmset_support(gap: dict) -> str | None:
    """One line from the Mac's own log for a gap: its first Sleep line, else its first line."""
    found = [f for f in gap.get("pmset") or [] if isinstance(f, dict) and f.get("line")]
    if not found:
        return None
    def kind(line: str) -> str:  # the log's own word for the line, after its time stamp
        return line[26:].lstrip().split(" ", 1)[0]
    pick = next((f for f in found if kind(f["line"]) == "Sleep"), found[0])
    when = _local(pick.get("at"))
    if not when:
        return None
    word = kind(pick["line"])
    what = "went to sleep" if word == "Sleep" else "woke briefly" if word == "DarkWake" else "woke up"
    return f"the Mac's own log says it {what} at {when}"


def _gap_entries(report: dict) -> list[dict]:
    out = []
    for gap in report.get("gaps") or []:
        kind = gap.get("kind")
        start, end = _local(gap.get("from")), _local(gap.get("to"))
        words = GAP_WORDS.get(kind, "The run paused")
        if start and end:
            words += f" from {start} to {end}"
        elif start:
            words += f" from {start}"
        span = _span(gap.get("seconds")) if gap.get("seconds") else ""
        out.append({"kind": kind, "from": gap.get("from"), "to": gap.get("to"), "seconds": gap.get("seconds"),
                    "text": words + (f" ({span})." if span else "."), "support": _pmset_support(gap)})
    return out


def _readable(record: dict) -> dict:
    """The record with each field the summary reads kept only when it has the right kind of value."""
    out = dict(record)
    if not isinstance(out.get("part"), dict):
        out["part"] = {}
    for key in ("branch", "worktree", "program"):
        if not isinstance(out.get(key), str):
            out[key] = None
    if not isinstance(out.get("n"), int) or isinstance(out.get("n"), bool):
        out["n"] = None
    return out


def _moved_after_last_merge(run_json: dict, merges: list, integration: str) -> str | None:
    """The full id of the run's last merge commit when the run's merged branch no longer points at it (something
    other than the run moved it), else None (also when the branch cannot be read: there is nothing to merge then). Read-only, through the run's safe git settings."""
    last = next((m.get("commit") for m in reversed(merges)
                 if isinstance(m, dict) and m.get("merged") and isinstance(m.get("commit"), str) and m["commit"]), None)
    project = run_json.get("project")
    if not last or not (isinstance(project, str) and project):
        return None
    tip = merge.branch_tip(Path(project), f"refs/heads/{integration}")
    return last if tip and tip != last else None


def _hidden(value, pairs):
    """`value` (text, or lists and dicts of it) with each `(text, marker)` of `pairs` (longest text first)
    replaced by its marker everywhere in its text."""
    if isinstance(value, str):
        for secret, marker in pairs:
            value = value.replace(secret, marker)
        return value
    if isinstance(value, list):
        return [_hidden(v, pairs) for v in value]
    if isinstance(value, dict):
        return {k: _hidden(v, pairs) for k, v in value.items()}
    return value


def build(run: RunPaths) -> dict:
    """The summary as data, with the stored Claude token and the text of each private key the kit stores
    (`safety.key_texts`, read now) shown as `[token]` and `[key]` in every line of it: the Decided lines and
    the "left out" cards come from records a helper can write (`_build` says what is in it)."""
    summary = _build(run)
    run_json = layout.read_json(run.run_json) or {}
    token = safety.stored_token()
    pairs = [(t, "[key]") for t in safety.key_texts(run_json.get("copy") or None)]
    pairs += [(token, "[token]")] if token else []
    return _hidden(summary, sorted(pairs, key=lambda p: -len(p[0]))) if pairs else summary


def _build(run: RunPaths) -> dict:
    """The summary as data: cards first, then each helper (part, branch, how it ended, where it
    stopped), merges with their undo lines, sleep and restart gaps, the usage reading, the demo
    steps whose state changed, and the person's morning list."""
    run_json = layout.read_json(run.run_json)
    if run_json is None:
        raise layout.OvernightError(f"{run.root} has no readable run.json")
    settings = run_json.get("settings") or {}
    integration = run_json.get("integration_branch") or f"overnight/{run_json.get('id')}/merged"
    stopped = usage.time_of(run_json.get("stopped_at"))
    if stopped:  # a run that ended is measured to its end, not to when the summary is read
        report = power.sleep_report(run, end=stopped) or {}
    else:
        report = power.sleep_report(run, now=datetime.now(timezone.utc)) or {}
    merges = layout.read_jsonl(run.merges)
    records = []
    try:
        folders = sorted(p for p in run.helpers.iterdir() if p.is_dir())
    except OSError:
        folders = []
    for folder in folders:
        record = layout.read_json(folder / "record.json")
        if record is not None:
            records.append(_readable(record))
    records.sort(key=lambda r: (r.get("n") if isinstance(r.get("n"), int) else 10 ** 6))
    try:
        saved_cards = [c for c in cards.load(run) if isinstance(c, dict)]
    except Exception:  # cards are a help; a card file that cannot be read adds nothing
        saved_cards = []
    helpers = [_helper_entry(run, r, merges, integration, settings.get("test"),
                             run_json.get("project") or "your project", run_json, saved_cards)
               for r in records]
    not_merged = [{"n": h["n"], "part": h["part"], "branch": h["branch"], "reason": h["not_merged_reason"]}
                  for h in helpers if h["branch"] and not h["merged"] and not h["did_not_start"]]
    dec = _decided_part(Path(run_json.get("copy") or "."), run_json.get("started_at"), helpers)
    usage_part = _usage_part(run, run_json, records)
    waiting = _cards_part(run, dec, plan.saved_rights(run.root, Path(run_json.get("copy") or "."))) + _draft_cards(run_json, helpers, records)
    demo = _demo_part(run, run_json)
    merged_any = any(h["merged"] for h in helpers)
    bring_in = None
    moved_from = None
    if merged_any:
        bring_in = (f"git merge {integration}", run_json.get("project"))
        moved_from = _moved_after_last_merge(run_json, merges, integration)
        if moved_from:  # only what the run merged and checked is offered, never the branch a helper moved
            bring_in = (f"git merge {moved_from}", run_json.get("project"))
    brings = [h["part"].get("title") or h["part"].get("id") or "a part" for h in helpers if h["merged"]]
    left_out = [{"part": h["part"], "branch": h["branch"]} for h in helpers
                if h["branch"] and not h["merged"] and not h["did_not_start"]]
    ended = _ended_part(run_json, report)
    error = _error_line(run_json)
    notes = [" ".join(str(n).split()) for n in run_json.get("notes") or []
             if not (error and run_json.get("stop_reason") == "error" and str(n).startswith(ERROR_NOTE))]
    notes = list(dict.fromkeys(n for n in notes if n))
    ref_changes = [c["text"] for c in run_json.get("ref_changes") or [] if isinstance(c, dict) and c.get("text")]
    copy_dir = Path(run_json.get("copy") or ".")
    reports = _reports_part(copy_dir, records) if switches.is_on(partreport.SWITCH, copy_dir) else None
    return {
        "display": layout.DISPLAY,
        "title": f"{layout.DISPLAY}: since you last looked",
        "run": {"id": run_json.get("id"), "project": run_json.get("project"),
                "started_at": run_json.get("started_at"), "started_local": _local(run_json.get("started_at")),
                "stopped_at": run_json.get("stopped_at"), "stopped_local": _local(run_json.get("stopped_at")),
                "until_local": _local(settings.get("until"))},
        "ended": ended,
        "usage": usage_part,
        **({"reports": reports} if reports is not None else {}),
        "notes": notes,
        "ref_changes": ref_changes,
        "gaps": _gap_entries(report),
        "helpers": helpers,
        "not_started": _not_started(run_json, records),
        **({"took": _took(run_json)} if settings.get("takes_next") else {}),
        "not_merged": not_merged,
        "decided": {k: v for k, v in dec.items() if k not in ("left_out", "parts_by_work")},
        "cards": waiting,
        "demo": demo,
        "bring_in": ({"command": bring_in[0], "folder": bring_in[1], "brings": brings, "left_out": left_out,
                      "text": (f"{integration} was moved after the run's last merge, so it is not offered. To bring in "
                               f"only what the run merged and checked, run this in {bring_in[1]}: {bring_in[0]}"
                               if moved_from else f"To bring the work in, run this in {bring_in[1]}: {bring_in[0]}"),
                      **({"moved": True} if moved_from else {})}
                     if bring_in else None),
    }


# ---- the text -----------------------------------------------------------------------------------

def _decided_line(item: dict) -> str:
    text = ("Left out: " if item.get("type") == "left out" else "") + item.get("chose", "")
    text += f" (why: {item.get('why', '')}"
    text += f"; over: {item['over']}" if item.get("over") else ""
    return text + ")"


def _checks_lines(h: dict) -> list[str]:
    """The lines under a helper that say what the run checked of its part (none when it made no check)."""
    seen = h.get("checks")
    if not seen:
        return []
    out = []
    if seen["passed"]:
        n = seen["tests_passed"]
        said = "no test was run" if not n else f"{n} test passed" if n == 1 else f"{n} tests passed"  # stand-in words (picks page)
        out.append(f"  checked: {said}" + (", after one send-back" if seen["sent_back"] else ""))  # stand-in words (picks page)
    else:
        failing = seen["failing"] or ["a check failed"]  # stand-in words (picks page)
        out.append(f"  checked: failed: {failing[0]}")  # stand-in words (picks page)
        out += [f"    {line}" for line in failing[1:]]
        if seen.get("then") == "sent-back" and h.get("ended_text") != STILL_WORKING:
            out.append(f"  It was sent back once with that line, then it {h['ended_text']}.")  # stand-in words (picks page)
    given = seen.get("given_back")
    if given:
        if not given.get("note"):
            out.append("  Given back: no note was written.")  # stand-in words (picks page)
        elif given.get("commit"):
            out.append(f"  Given back: its note is {given['note']} on {h.get('branch')}.")  # stand-in words (picks page)
        else:
            out.append(f"  Given back: its note is {given['note']} in the helper's folder, not committed.")  # stand-in words (picks page)
    out += [f"    {line}" for line in seen.get("notes") or []]
    return out


def as_text(summary: dict) -> str:
    """The summary as the plain text a person reads."""
    run = summary.get("run", {})
    out = [summary.get("title", ""), ""]
    when = f"Started {run.get('started_local') or '?'}"
    when += f", stopped {run['stopped_local']}." if run.get("stopped_local") else "."
    out.append(f"Run {run.get('id')} on {run.get('project')}. {when}")
    ended = summary.get("ended", {}).get("text", "")
    out.append(ended + (f" {WAITING_NOTE}" if summary.get("cards") and ended else ""))
    if summary.get("usage"):
        out.append(summary["usage"]["text"])
    if summary.get("reports"):
        out += ["", "Reports"]  # stand-in words (picks page)
        for r in summary["reports"]:
            out.append(f"- {r['line']}")
            out += [f"    {t}" if t else "" for t in (r.get("text") or "").split("\n")]
            out.append(f"    Branch {r.get('branch') or '?'}, last commit {r.get('commit') or '?'}; "  # stand-in words (picks page)
                       f"last tests: {r.get('tests') or 'none ran'}")  # stand-in words (picks page)
    out += ["", "Waiting for you"]
    if not summary.get("cards"):
        out.append("- Nothing is waiting.")
    for card in summary.get("cards", []):
        part = (card.get("part") or {}).get("title") or (card.get("part") or {}).get("id") or "no part"
        out.append(f"- {card.get('question')} (part: {part})")
        if card.get("why_person"):
            out.append(f"  Why it is yours: {card['why_person']}")
        refused = {int(k): v for k, v in (card.get("refused") or {}).items()}
        out += [f"  {k}. {item}" + (f" (a helper can never do this: {refused[k]})" if k in refused else "")
                for k, item in enumerate(card.get("items") or [], 1)]
        if card.get("note"):
            out.append(f"  {card['note']}")

    if summary.get("gaps"):
        out += ["", "The laptop"]
        for g in summary["gaps"]:
            out.append(f"- {g['text']}")
            if g.get("support"):
                out.append(f"  {g['support'][0].upper()}{g['support'][1:]}.")

    if summary.get("notes") or summary.get("ref_changes"):
        out += ["", "Notes"]
        out += [f"- {n}" + ("" if n.endswith((".", "!", "?")) else ".") for n in summary.get("notes") or []]
        out += [f"- {line}" for line in summary.get("ref_changes") or []]

    if summary.get("took"):
        out += ["", "Parts the run took"]  # stand-in words (picks page)
        for t in summary["took"]:  # stand-in words (picks page)
            who = f"handed to this laptop by {t['by']}" if t["by"] else "taken by the run itself"
            out.append(f"- \"{t['title'] or t['id']}\": {who}" + (f" ({t['why']})" if t["why"] else "") + ".")

    out += ["", "What got done"]
    if not summary.get("helpers"):
        out.append("- No helper started.")
    for h in summary.get("helpers", []):
        part = h["part"].get("title") or h["part"].get("id") or "a part"
        if h.get("did_not_start"):
            out.append(f"- Helper {h['n']} ({h['program_name']}) {DID_NOT_START} \"{part}\": {h['did_not_start']}.")
            continue
        head = f"- Helper {h['n']} ({h['program_name']}) worked on \"{part}\" and {h['ended_text']}."
        out.append(head)
        if h["branch"]:
            out.append(f"  Branch: {h['branch']}")
        if h["merged"]:
            out.append(f"  Merged (commit {h['merge_commit']})"
                       + ("; its tests passed." if h.get("tests_passed") else "."))
            if h["undo"]:
                out.append(f"  To undo it: {h['undo']}")
        else:
            out.append(f"  Not merged: {h['not_merged_reason']}.")
            if h.get("take_it"):
                out.append(f"  {h['take_it']}")
        out += _checks_lines(h)
        if h.get("folder"):
            out.append(f"  Its folder: {h['folder']}")
        checklist = h.get("checklist")
        if checklist:
            passed = sum(1 for i in checklist["items"] if i["passed"] is True)
            out.append(f"  'Done when' list: {passed} of {len(checklist['items'])} items passed.")
            for i in checklist["items"]:
                word = {True: "passed", False: "failed", None: "not reported"}[i["passed"]]
                out.append(f"    {i['k']}. {i['item']}: {word}" + (f" ({i['proof']})" if i["proof"] else ""))
        stop = h.get("stopped_at")
        if stop:
            line = f"  Last heard from at {stop['at_local'] or '?'}"
            out.append(line + (f": {stop['text']}" if stop["text"] else "."))
        state = h.get("branch_state")
        if state:
            bits = []
            if state.get("last_commit"):
                at = _local(state.get("last_commit_at"))
                bits.append(f"last commit {state['last_commit']}" + (f" at {at}" if at else ""))
            if state.get("uncommitted"):
                n = state["uncommitted"]
                bits.append(f"{n} file{'' if n == 1 else 's'} left uncommitted")
            if bits:
                out.append("  In its folder: " + "; ".join(bits) + ".")

    if summary.get("not_started"):
        out += ["", "Not started tonight"]
        for p in summary["not_started"]:
            out.append(f"- \"{p.get('title') or p.get('id')}\": {p['reason']}.")

    if summary.get("not_merged"):
        out += ["", "Branches not merged"]
        for b in summary["not_merged"]:
            out.append(f"- {b['branch']} (\"{b['part'].get('title') or b['part'].get('id')}\"): {b['reason']}.")

    dec = summary.get("decided", {})
    out += ["", "Choices the helpers made (Decided lines)"]
    if dec.get("no_kinds"):
        out.append(NO_KINDS_LINE)
    elif dec.get("error"):
        out.append(f"They could not be read: {dec['error']}")
    else:
        if not dec.get("count"):
            out.append("No choices were logged.")
        for g in dec.get("groups", []):
            out.append(f"- {g['part'].get('title') or g['part'].get('id')}"
                       + (" (merged)" if g["merged"] else " (not merged)"))
            out += [f"    {_decided_line(i)}" for i in g["lines"]]
        if dec.get("other"):
            out.append("- Not matched to a part")
            out += [f"    {_decided_line(i)}" for i in dec["other"]]
        if dec.get("no_choices_logged"):
            out.append("- Changed files but logged no choice:")
            out += [f"    {w.get('title')} ({w.get('files')} file{'' if w.get('files') == 1 else 's'})"
                    for w in dec["no_choices_logged"]]
        if dec.get("overturn_note"):
            out.append(dec["overturn_note"])

    demo = summary.get("demo", {})
    out += ["", "The demo check"]
    if not demo.get("steps"):
        out.append(demo.get("note") or NO_DEMO_STEPS)
    else:
        if not demo.get("start_saved"):
            out.append("No demo check was saved at the start, so changes cannot be listed.")
        for c in demo.get("changed", []):
            out.append(f"- \"{c['title']}\": was {c['before']}, now {c['after']}.")
        if demo.get("start_saved") and not demo.get("changed"):
            out.append("No step changed state.")
        if demo.get("run_again"):
            out.append("Steps to run again (this never runs one):")
            for i, s in enumerate(demo["run_again"], 1):
                out.append(f"  {i}. {s['title']}" + (f" ({s['why']})" if s.get("why") else ""))
        else:
            out.append("No step needs running again.")
        if not demo.get("end_saved"):
            out.append("(Read just now; the run saved no check at its end.)")

    if summary.get("bring_in"):
        bring = summary["bring_in"]
        out += ["", bring["text"]]
        if bring.get("brings"):
            out.append("That brings in: " + ", ".join(f"\"{t}\"" for t in bring["brings"]) + ".")
        if bring.get("left_out"):
            out.append("It does not bring in these parts, whose work stays on its own branch:")
            out += [f"- \"{b['part'].get('title') or b['part'].get('id')}\": {b['branch']}" for b in bring["left_out"]]
    return "\n".join(out).rstrip() + "\n"


def write(run: RunPaths) -> dict:
    """Builds the summary and writes summary.txt and summary.json in the run folder. Returns it."""
    summary = build(run)
    layout.write_json(run.summary_json, summary)
    tmp = run.summary_txt.with_name(f".{run.summary_txt.name}.tmp")
    tmp.write_text(as_text(summary), encoding="utf-8")
    tmp.replace(run.summary_txt)
    return summary


def cmd_summary(args) -> int:
    """`all-nighter summary [RUN] [--home DIR] [--project DIR] [--json]`: rebuilds and prints the
    summary. Returns the exit code."""
    project = Path(args.project) if getattr(args, "project", None) else None
    home = Path(args.home) if getattr(args, "home", None) else None
    kit = layout.find_kit(project, home)
    run = layout.open_run(kit.home, getattr(args, "run", None), getattr(args, "project", None))
    summary = write(run)
    print(json.dumps(summary, indent=2, sort_keys=True) if getattr(args, "json", False) else as_text(summary), end="")
    if getattr(args, "json", False):
        print()
    return 0
