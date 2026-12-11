"""Giving a part back with a short state note (docs/holders.md, "Giving a part back").

When a holder has gone (its session ended, or its program's process is gone on this laptop), the part goes back to open
and the program writes what the record knows about the work so far as one small Markdown file, committed on the
holder's branch, so whoever takes the part next starts from it. This module is small on purpose and knows nothing of
claims: `note_text` makes the note from plain facts, `write_on_branch` commits one file on a branch without touching
anyone's working files, `record_end` writes the `Ended` that frees a gone holder in every copy, and `give_back` puts
them together once per holder and part (the ones done are kept in `<copy>/holders/given-back.json`). Another give-back
(a person taking a part back, a queue step) can call `note_text` and `write_on_branch` as they are.

Branches it never writes on: `main`, `master`, the remote's default branch, a detached head. Then the note is kept in
`<copy>/holders/notes/` on this laptop only, and the answer says so."""

import contextlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import oscompat

NOTE_DIR = ".given-back"  # on the branch: `.given-back/<part id>.md`
LOCAL_NOTES = "notes"  # under `<copy>/holders/`, for a note no branch could take
PROTECTED = ("main", "master")
FILES_SHOWN = 20
GIT_WAIT = 20

# stand-in words (picks page)
HOW_GONE = {"ended": "its session ended", "process": "its program is no longer running"}


def note_text(facts: dict) -> str:
    """The note, from plain facts: part, part_title, holder, program, laptop, since, gone ("ended" or "process"), branch,
    commit (short id and subject, or None), files (list), tests (one line or None). Words only from the record."""
    from .hooks import plain
    files = [plain(f, 200) for f in (facts.get("files") or [])]
    lines = [
        f"# Given back: {plain(facts.get('part_title') or facts.get('part'), 200)}",  # stand-in words (picks page)
        "",
        f"- Part: {facts.get('part')}",  # stand-in words (picks page)
        f"- Held by: {plain(facts.get('holder'), 100)} ({facts.get('program') or 'unknown program'}, "  # stand-in words (picks page)
        f"laptop {facts.get('laptop') or 'unknown'}) since {facts.get('since') or 'unknown'}",
        f"- Let go because {HOW_GONE.get(facts.get('gone'), 'it has gone')}, at {facts.get('at')}",  # stand-in words (picks page)
        f"- Branch: {facts.get('branch') or 'none'}",  # stand-in words (picks page)
        f"- Last commit: {plain(facts.get('commit'), 200) if facts.get('commit') else 'none'}",  # stand-in words (picks page)
        f"- Last test results: {plain(facts.get('tests'), 300) if facts.get('tests') else 'none recorded'}",  # stand-in words (picks page)
        "",
        "Files its task changed:" if files else "Its task changed no recorded file.",  # stand-in words (picks page)
    ]
    lines += [f"- {f}" for f in files[:FILES_SHOWN]]
    if len(files) > FILES_SHOWN:
        lines.append(f"- and {len(files) - FILES_SHOWN} more")  # stand-in words (picks page)
    lines += ["", "Written by the program from the team's record; nothing here was written by a helper."]  # stand-in words (picks page)
    return "\n".join(lines) + "\n"


# ---- git, run safely: no hooks, no optional locks, no prompts ------------------------------------

def _git(folder, *args, env=None, input_text=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "--no-optional-locks", "-C", str(folder), *args],
                          capture_output=True, text=True, input=input_text, timeout=GIT_WAIT,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})


def _out(folder, *args) -> str | None:
    try:
        done = _git(folder, *args)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def branch_of(folder) -> str | None:
    """The branch checked out in the folder, or None (not a git folder, or a detached head)."""
    name = _out(folder, "symbolic-ref", "--quiet", "--short", "HEAD")
    return name or None


def last_commit(folder, branch: str) -> str | None:
    return _out(folder, "log", "-1", "--no-show-signature", "--format=%h %s", f"refs/heads/{branch}", "--")


def may_write(folder, branch: str | None) -> bool:
    """Whether the note may go on this branch: a branch, not main, master, the remote's default or an All-Nighter run's."""
    if not branch or branch in PROTECTED or branch.startswith("overnight/"):
        return False  # an All-Nighter helper's branch is the run's own: it commits, checks and sums it up itself
    default = _out(folder, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    return not (default and default.split("/", 1)[-1] == branch)


def _identity(folder) -> dict:
    if _out(folder, "config", "user.name") and _out(folder, "config", "user.email"):
        return {}
    return {"GIT_AUTHOR_NAME": "All-Nighter", "GIT_AUTHOR_EMAIL": "all-nighter@localhost",
            "GIT_COMMITTER_NAME": "All-Nighter", "GIT_COMMITTER_EMAIL": "all-nighter@localhost"}


def _checked_out_in(folder, branch: str) -> Path | None:
    listing = _out(folder, "worktree", "list", "--porcelain") or ""
    where = None
    for line in listing.splitlines():
        if line.startswith("worktree "):
            where = Path(line[len("worktree "):])
        elif line == f"branch refs/heads/{branch}" and where is not None:
            return where
    return None


def write_on_branch(folder, branch: str, path: str, text: str, message: str) -> str | None:
    """Commit one file at `path` on `branch` (the folder's repository) on top of its tip, without checking anything out
    and without touching a working file but the one written. When the branch is checked out in a worktree, that
    worktree gets the same file and its index the same entry, so it shows nothing changed. Returns the new commit id, or
    None when it could not (the branch moved meanwhile, git failed). Never runs a repository hook."""
    tip = _out(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
    if not tip:
        return None
    try:
        blob = _git(folder, "hash-object", "-w", "--stdin", input_text=text)
        if blob.returncode:
            return None
        blob_id = blob.stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            for args in (("read-tree", tip), ("update-index", "--add", "--cacheinfo", f"100644,{blob_id},{path}")):
                if _git(folder, *args, env=index).returncode:
                    return None
            tree = _git(folder, "write-tree", env=index)
            if tree.returncode:
                return None
        commit = _git(folder, "commit-tree", tree.stdout.strip(), "-p", tip, "-m", message, env=_identity(folder))
        if commit.returncode:
            return None
        new = commit.stdout.strip()
        if _git(folder, "update-ref", "-m", "given back", f"refs/heads/{branch}", new, tip).returncode:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    where = _checked_out_in(folder, branch)
    if where is not None:
        try:
            target = where / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            _git(where, "update-index", "--add", "--cacheinfo", f"100644,{blob_id},{path}")
        except (OSError, subprocess.SubprocessError):
            pass  # the commit is made; the worktree then shows the file as changed, which is all
    return new


# ---- the record's side --------------------------------------------------------------------------

def record_end(gate, copy_name: str, agent_id: str) -> bool:
    """Write the `Ended` item and its `ENDED` link for a holder of this laptop whose program is gone, through the running
    gatekeeper (`gate` is a `hooks.Gate`, or anything with `submit(request, note=False)`). The ids are the ones the
    holder's own `SessionEnd` would write, so a late `SessionEnd` finds them there. True when both are in the graph."""
    from .hooks import ended_item_id, settled
    eid = ended_item_id(copy_name, agent_id)
    made = gate.submit({"action": "add_item", "kind": "Ended", "item_id": eid, "fields": {}}, note=False)
    if made is None or not (settled(made) or "taken" in str(made.get("reason"))):
        return False
    linked = gate.submit({"action": "add_link", "link": "ENDED", "from_id": agent_id, "to_id": eid}, note=False)
    return settled(linked)


FILES_QUERY = ("MATCH (w:Work {id: $w})-[:CHANGED]->(f:File) RETURN f.path AS path ORDER BY path")
TESTS_QUERY = ("MATCH (t:TestRun) RETURN t.result AS result, t.commit AS commit, t.at AS at ORDER BY at DESC")


def facts_for(copy_dir, holder: dict, part: str, gone: str, conn=None) -> dict:
    """The note's facts for one holder and part, from the graph and the holder's working folder."""
    from . import sorting
    from .hooks import now
    files, runs = [], []
    if conn is not None:
        try:
            files = [r["path"] for r in sorting.run(conn, FILES_QUERY, {"w": holder["work"]})]
        except Exception:
            files = []
        try:
            runs = sorting.run(conn, TESTS_QUERY)
        except Exception:
            runs = []
    from . import holders
    folder = holder.get("folder")
    # the branch the folder was on when the helper claimed the part, never whatever it is on now
    branch = holders.claimed_branch(copy_dir, holder["agent"], part) if folder and Path(folder).is_dir() else None
    if branch and not _out(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        branch = None
    commit = last_commit(folder, branch) if branch else None
    tests = _overnight_tests(copy_dir, holder.get("session"))
    if tests is None and commit:
        short = commit.split()[0]
        hit = next((r for r in runs if isinstance(r.get("commit"), str) and r["commit"].startswith(short)), None)
        if hit:
            tests = f"demo test {hit.get('result')} at {hit.get('at')} on commit {short}"  # stand-in words (picks page)
    return {"part": part, "part_title": holder.get("title"), "holder": holder.get("name"), "program": holder.get("program"),
            "laptop": holder.get("laptop"), "since": holder.get("since"), "gone": gone, "at": now(), "branch": branch,
            "commit": commit, "files": files, "tests": tests, "folder": folder}


def _overnight_dirs(copy_dir) -> list:
    """The helper records of the All-Nighter runs beside this copy (<the copy's parent>/overnight, where `start` puts a run by default)."""
    try:
        return sorted((Path(copy_dir).resolve().parent / "overnight").glob("*/helpers/*/record.json"))
    except OSError:
        return []


def _overnight_records(copy_dir, session):
    """The records of an All-Nighter run's helpers that ran this session, newest folder first (none for no session)."""
    if not session:
        return
    for path in reversed(_overnight_dirs(copy_dir)):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("session") == session:
            yield record


def _is_overnight_helper(copy_dir, session) -> bool:
    """Whether an All-Nighter run started the helper that ran this session: the run, not this sweep, writes the end report
    of that part."""
    return next(_overnight_records(copy_dir, session), None) is not None


def _overnight_tests(copy_dir, session) -> str | None:
    """The test result an All-Nighter run recorded for this session's helper, when there is one."""
    for record in _overnight_records(copy_dir, session):
        merge = record.get("merge")
        if isinstance(merge, dict) and "tests_passed" in merge:
            return f"tests {'passed' if merge['tests_passed'] else 'failed'} at {merge.get('at')}"  # stand-in words (picks page)
        if record.get("state"):
            return f"no merge yet; the helper ended as {record['state']}"  # stand-in words (picks page)
    return None


def _done_path(copy_dir) -> Path:
    from .holders import DONE_FILE, FOLDER
    return Path(copy_dir) / FOLDER / DONE_FILE


def _done(copy_dir) -> dict:
    """{key: the time it was done} (an older list form reads as done long ago)."""
    try:
        data = json.loads(_done_path(copy_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, list):
        return {k: 0 for k in data if isinstance(k, str)}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, (int, float))} \
        if isinstance(data, dict) else {}


def done_keys(copy_dir) -> set[str]:
    return set(_done(copy_dir))


DONE_KEEP = 5000  # the newest keys kept; one is a holder and a part, so this is many nights


def _mark_done(copy_dir, key: str) -> None:
    path = _done_path(copy_dir)
    done = _done(copy_dir)
    done[key] = time.time()
    keep = dict(sorted(done.items(), key=lambda kv: kv[1])[-DONE_KEEP:])  # trimmed by time, oldest first out
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(keep), encoding="utf-8")
        oscompat.replace(tmp, path)
    except OSError:
        pass


@contextlib.contextmanager
def _locked(copy_dir):
    """One give-back at a time on this laptop (the claim's check and `up`'s look may meet)."""
    from .holders import FOLDER
    folder = Path(copy_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / "given-back.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        oscompat.flock(fd, oscompat.LOCK_EX)
        yield
    finally:
        os.close(fd)


def give_back(copy_dir, copy_name: str, holder: dict, part: str, gone: str, gate=None, conn=None) -> dict:
    """Free one gone holder of this laptop and write its note, once per holder and part. `gone` is "ended" (the record
    already frees it) or "process" (then `Ended` is written through `gate` first; nothing else is written if that
    fails). Returns {"freed": bool, "note": "branch" | "local" | None, "branch", "commit", "path"}."""
    with _locked(copy_dir):
        return _give_back(copy_dir, copy_name, holder, part, gone, gate, conn)


def _give_back(copy_dir, copy_name: str, holder: dict, part: str, gone: str, gate, conn) -> dict:
    from .hooks import sessions_allowed
    key = f"{holder['agent']}|{part}|{holder['work']}"
    refused = f"refused|{holder['agent']}"
    out = {"freed": gone == "ended", "note": None, "branch": None, "commit": None, "path": None}
    if gone == "process":
        if refused in done_keys(copy_dir) or not sessions_allowed(copy_dir):
            return out  # this copy cannot record an end: asked once, never again every minute
        if gate is None or getattr(gate, "down", False):
            return out
        if not record_end(gate, copy_name, holder["agent"]):
            _mark_done(copy_dir, refused)
            return out
        out["freed"] = True
    if key in done_keys(copy_dir):
        return out
    facts = facts_for(copy_dir, holder, part, gone, conn)
    text = note_text(facts)
    rel = f"{NOTE_DIR}/{_safe(part)}.md"
    folder, branch = facts.get("folder"), facts.get("branch")
    if folder and may_write(folder, branch):
        commit = write_on_branch(folder, branch, rel, text, f"Given back: {part}")  # stand-in words (picks page)
        if commit:
            out.update(note="branch", branch=branch, commit=commit, path=rel)
    if out["note"] is None:
        local = Path(copy_dir) / "holders" / LOCAL_NOTES / f"{_safe(part)}-{_safe(holder['agent'])}.md"
        try:
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_text(text, encoding="utf-8")
            out.update(note="local", path=str(local))
        except OSError:
            pass
    _mark_done(copy_dir, key)
    report_end(copy_dir, holder, part, facts, text, out, gate)
    return out


def report_end(copy_dir, holder: dict, part: str, facts: dict, text: str, out: dict, gate) -> None:
    """With the switch `part_reports` on: the part's report for this give-back, by the program, with the note's own text
    (`partreport.record`, through `gate`, the one the give-back already holds), unless a report of the part on that branch
    was recorded since the holder started. A report that cannot be made never undoes the give-back: `out["report"]` is its
    id, or None with `out["report_why"]` saying why. A holder that an overnight run started gets none: the run writes the
    report of its part when the helper ends, after its merge tests, and a report found here first would call a finished
    part given back. The report is the holder's own Agent's (`REPORTED`)."""
    from . import partreport, switches
    if gate is None or not switches.is_on(partreport.SWITCH, copy_dir) or _is_overnight_helper(copy_dir, holder.get("session")):
        return
    try:
        branch = facts.get("branch")
        commit = out.get("commit") or (facts.get("commit") or "").split(" ")[0]
        if not branch or not commit:
            raise partreport.PartReportError("the part's branch and last commit are not known")   # stand-in words (picks page)
        from .pagedata import PageData
        data = PageData(copy_dir)
        try:
            if partreport.exists_since(data, part, branch, holder.get("since") or ""):
                return
        finally:
            data.close()
        out["report"] = partreport.record(copy_dir, part, "given-back", text, branch, commit, facts.get("tests") or "",
                                          by="program", agent=holder.get("agent"), title=facts.get("part_title") or "", gate=gate, note="")
    except Exception as e:
        out["report"], out["report_why"] = None, str(e) or type(e).__name__


def _safe(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "-" for c in str(text))[:120]


def sweep(copy_dir, copy_name: str, gate, ended_since: str = "") -> list[dict]:
    """One look, run by `up` every `holders.EVERY_SECONDS` with the switch on: every holder of this laptop that has gone
    (by the record, or its program's process) is freed and given back with its note. Never on silence. A holder the
    record says ended before `ended_since` (a UTC time as the graph writes it) is left alone, so turning the switch on
    writes no notes for sessions that ended long ago. Returns what was done, one dict per holder and part."""
    from . import holders
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        by_part = holders.holders(holders.read_rows(conn))
        overnight = None
        done = []
        seen = done_keys(copy_dir)
        for part, held in by_part.items():
            for h in held:
                if h["laptop"] != copy_name or h["listed"]:
                    continue
                if h["ended"] and (f"{h['agent']}|{part}|{h['work']}" in seen
                                   or (h.get("ended_at") or "") < ended_since):
                    continue
                if not h["ended"] and h.get("session") and overnight is None:
                    overnight = holders.overnight_gone(copy_dir)
                gone = holders.gone_reason(copy_dir, copy_name, h, overnight)
                if gone is None:
                    continue
                got = give_back(copy_dir, copy_name, h, part, gone, gate, conn)
                done.append({"agent": h["agent"], "part": part, "gone": gone, **got})
        return done
    finally:
        conn.close()
