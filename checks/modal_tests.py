"""Run the whole test suite on Modal, in parallel groups of test files.

    /opt/miniconda3/bin/modal run checks/modal_tests.py                  # the real run
    /opt/miniconda3/bin/modal run checks/modal_tests.py --estimate-only  # print the size estimate, run nothing

Each group gets its own container (Debian, Python 3.12, 2 CPUs, 2 GB), holding the repo's tracked files only
(`git ls-files`: no .venv, .tools, .git, or anything git ignores). The container runs `./setup`, so the real
Linux `relate` program is downloaded and checked, then pytest on the group's files. The files are split by how
long each took last time (`checks/modal_timings.json`, rewritten after each run). The output goes to
`checks/output/full-suite-modal-<UTC date and time>.txt`.

Uses only the signed-in Modal client; no token is read, printed or written here.
"""
import datetime
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent
TIMINGS = REPO / "checks" / "modal_timings.json"
OUTPUT = REPO / "checks" / "output"
CPUS = 2
MEMORY_MB = 2048
DEFAULT_GROUPS = 6
SETUP_GUESS_SECONDS = 90    # ./setup in a container: the venv, the pinned packages, the relate download
BUDGET_CPU_MINUTES = 60     # the estimate may not pass this without a stop and a report

REPO_IN_BOX = "/home/tester/repo"   # the container's copy of the tracked files

app = modal.App("relate-full-suite")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof")   # procps: ps and pgrep; lsof: the tests use all three
    .add_local_file(REPO / "requirements.txt", "/tmp/requirements.txt", copy=True)
    .run_commands("pip install --no-cache-dir -r /tmp/requirements.txt", "useradd -m tester")  # tests run as a plain user, as on a laptop
)

if modal.is_local():
    # The tracked files only, copied to a staging folder that the image then mounts at start-up.
    STAGE = Path(tempfile.mkdtemp(prefix="relate-stage-"))
    for rel in subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True,
                              check=True).stdout.split("\0"):
        src = REPO / rel
        if rel and src.is_file():
            (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, STAGE / rel)
    image = image.add_local_dir(STAGE, "/stage")

_COUNTS = re.compile(r"(\d+) (passed|failed|skipped|deselected|errors?|xfailed|xpassed|warnings?)")


def _counts(line):
    out = {}
    for n, word in _COUNTS.findall(line):
        word = {"error": "errors", "warning": "warnings"}.get(word, word)
        out[word] = out.get(word, 0) + int(n)
    return out


@app.function(image=image, cpu=CPUS, memory=MEMORY_MB, timeout=3600)
def run_group(index, files):
    """One container: copy the repo, run ./setup, run pytest on `files`. Returns what happened."""
    import os
    import pwd
    import resource
    import xml.etree.ElementTree as ET

    start = time.time()
    shutil.copytree("/stage", REPO_IN_BOX, symlinks=True, dirs_exist_ok=True)
    os.chdir(REPO_IN_BOX)
    os.chmod("/tmp", 0o1777)   # the plain user needs a writable /tmp
    user = pwd.getpwnam("tester")   # root would pass the read-only-file tests wrongly, so run as a plain user
    for dirpath, dirs, names in os.walk(REPO_IN_BOX):
        for name in dirs + names:
            os.chown(os.path.join(dirpath, name), user.pw_uid, user.pw_gid, follow_symlinks=False)
    os.chown(REPO_IN_BOX, user.pw_uid, user.pw_gid)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}   # Modal's PYTHONPATH (/pkg, root-only) makes every Python exit print a sitecustomize PermissionError
    env.update(DO_NOT_TRACK="1", HOME=user.pw_dir, USER="tester",
               COLUMNS="2000")   # procps `ps` cuts a piped command line at 80 characters unless told the width
    as_user = {"user": user.pw_uid, "group": user.pw_gid}
    for exe in ("setup", "try"):
        os.chmod(exe, 0o755)

    t = time.time()
    setup = subprocess.run(["./setup"], env=env, capture_output=True, text=True, **as_user)
    setup_seconds = time.time() - t
    result = {"index": index, "files": files, "setup_ok": setup.returncode == 0, "setup_seconds": setup_seconds,
              "setup_output": setup.stdout + setup.stderr, "platform": subprocess.run(
                  ["uname", "-srm"], capture_output=True, text=True).stdout.strip()}
    if setup.returncode != 0:
        result.update(pytest_output="", summary="setup failed", file_seconds={}, wall_seconds=time.time() - start)
        return result

    t = time.time()
    run = subprocess.run([".venv/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                          "--junitxml=/home/tester/repo/junit.xml", *files], env=env, capture_output=True, text=True, **as_user)
    pytest_seconds = time.time() - t
    out = run.stdout + run.stderr
    file_seconds = {}
    try:
        for case in ET.parse("/home/tester/repo/junit.xml").getroot().iter("testcase"):
            f = case.get("classname", "").split(".")
            name = "tests/" + next((p for p in f if p.startswith("test_")), "?") + ".py"
            file_seconds[name] = file_seconds.get(name, 0.0) + float(case.get("time", 0))
    except Exception:
        pass
    summary = next((ln for ln in reversed(out.splitlines()) if re.search(r"\d+ (passed|failed|error)", ln)), "no summary line")
    ru = resource.getrusage(resource.RUSAGE_CHILDREN)
    result.update(pytest_output=out, summary=summary.strip("= "), returncode=run.returncode,
                  pytest_seconds=pytest_seconds, file_seconds=file_seconds,
                  cpu_used_seconds=ru.ru_utime + ru.ru_stime, wall_seconds=time.time() - start)
    return result


def split(files, timings, n):
    """Longest file first into the lightest group: balances the groups by last time's seconds."""
    known = [timings[f] for f in files if f in timings]
    default = (sum(known) / len(known)) if known else 10.0
    weight = {f: timings.get(f, default) for f in files}
    groups = [[0.0, []] for _ in range(n)]
    for f in sorted(files, key=lambda x: -weight[x]):
        g = min(groups, key=lambda g: g[0])
        g[0] += weight[f]
        g[1].append(f)
    return [(round(w, 1), fs) for w, fs in groups if fs]


@app.local_entrypoint()
def main(groups: int = DEFAULT_GROUPS, estimate_only: bool = False):
    files = sorted(f"tests/{p.name}" for p in (REPO / "tests").glob("test_*.py"))
    timings = json.loads(TIMINGS.read_text()) if TIMINGS.exists() else {}
    plan = split(files, timings, groups)
    slowest = max(w for w, _ in plan)
    minutes = (slowest + SETUP_GUESS_SECONDS) / 60
    estimate = len(plan) * CPUS * minutes
    print(f"{len(files)} test files in {len(plan)} groups; slowest group about {slowest:.0f} s of tests "
          f"(from {TIMINGS.name}) plus about {SETUP_GUESS_SECONDS} s of setup")
    print(f"estimate: {len(plan)} containers x {CPUS} CPUs x {minutes:.1f} min = {estimate:.0f} CPU-minutes "
          f"(stop above {BUDGET_CPU_MINUTES})")
    if estimate > BUDGET_CPU_MINUTES:
        sys.exit("estimate is over the budget: stopping, nothing was run")
    if estimate_only:
        return

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    changed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                             capture_output=True, text=True).stdout.strip()
    stamp = datetime.datetime.now(datetime.timezone.utc)
    started = time.time()
    results = list(run_group.starmap([(i + 1, fs) for i, (_, fs) in enumerate(plan)]))
    elapsed = time.time() - started

    totals, lines = {}, []
    reserved = used = 0.0
    new_timings = dict(timings)
    for r in results:
        for k, v in _counts(r["summary"]).items():
            totals[k] = totals.get(k, 0) + v
        reserved += r["wall_seconds"] * CPUS
        used += r.get("cpu_used_seconds", 0.0)
        new_timings.update({f: round(s, 2) for f, s in r["file_seconds"].items()})
        lines.append(f"  group {r['index']}: {len(r['files'])} files, setup {r['setup_seconds']:.0f} s, "
                     f"tests {r.get('pytest_seconds', 0):.0f} s, container {r['wall_seconds']:.0f} s, "
                     f"CPU used {r.get('cpu_used_seconds', 0):.0f} s: {r['summary']}")
    if all(r["setup_ok"] for r in results):
        TIMINGS.write_text(json.dumps(dict(sorted(new_timings.items())), indent=1) + "\n")

    head = [
        f"Full test suite on Modal, {stamp:%Y-%m-%d %H:%M:%S} UTC",
        f"Commit tested: {commit}" + (" (tracked files had uncommitted changes)" if changed else " (tracked files clean)"),
        f"Machine per group: {CPUS} CPUs, {MEMORY_MB} MB, {results[0]['platform']}; groups: {len(results)}",
        f"Totals: {', '.join(f'{v} {k}' for k, v in totals.items())} across all {len(files)} test files",
        f"Whole run: {elapsed:.0f} s wall clock",
        f"CPU-seconds: {reserved:.0f} reserved (container seconds x {CPUS} CPUs), {used:.0f} used by setup and pytest",
        "Per group:", *lines, "",
    ]
    body = []
    for r in results:
        body += [f"===== group {r['index']} files: {' '.join(r['files'])}", "--- ./setup output", r["setup_output"].rstrip(),
                 "--- pytest output", r["pytest_output"].rstrip(), ""]
    text = "\n".join(head + body)
    OUTPUT.mkdir(exist_ok=True)
    path = OUTPUT / f"full-suite-modal-{stamp:%Y-%m-%d-%H%M%S}Z.txt"
    path.write_text(text + "\n")
    print("\n".join(head))
    print(f"saved {path.relative_to(REPO)}")
