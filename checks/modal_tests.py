"""Run the whole test suite on Modal, as parts of parallel groups of test files, each part under the CPU-minute limit.

    /opt/miniconda3/bin/modal run checks/modal_tests.py                  # the real run: every part, one after another
    /opt/miniconda3/bin/modal run checks/modal_tests.py --estimate-only  # print the split and each part's estimate, run nothing
    /opt/miniconda3/bin/modal run checks/modal_tests.py --part 2         # run only part 2 of that same split
    /opt/miniconda3/bin/modal run checks/modal_tests.py --groups 3       # fix the containers per part (default: the count with the lowest estimate)
    /opt/miniconda3/bin/modal run checks/modal_tests.py --files tests/test_a.py,tests/test_b.py   # only those files, as the fewest parts; modal_timings.json is not written

The test files are split into the fewest parts whose estimates each stay at or under 60 CPU-minutes (containers x 2 CPUs x
the slowest group's seconds plus setup), balanced by how long each file took last time. The split depends only on the
files and `checks/modal_timings.json`, so `--part 1` and `--part 2` on two machines cover every file once. Each part is
checked against the limit on its own before anything runs; a part that cannot fit stops the run with the reason.

Each group gets its own container (Debian, Python 3.12, 2 CPUs, 2 GB), holding the repo's tracked files only
(`git ls-files`: no .venv, .tools, .git, or anything git ignores). The container runs `./setup`, so the real
Linux `relate` program is downloaded and checked, then pytest on the group's files. The timings file is rewritten
after each part. One output file covers the whole run (each part's estimate and reserved CPU-minutes, every group's
line, one Totals line, the commit tested): `checks/output/full-suite-modal-<UTC date and time>.txt`. A `--part K` run
says so in its output, its Totals cover that part only, and its file name ends `-part-K`.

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
SETUP_GUESS_SECONDS = 90    # ./setup in a container: the venv, the pinned packages, the relate download
BUDGET_CPU_MINUTES = 60     # the estimate may not pass this without a stop and a report

NODE_VERSION = "22.23.5"   # the nodejs.org Linux x64 tarball, checked against its published SHA-256
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"
REPO_IN_BOX = "/home/tester/repo"   # the container's copy of the tracked files

app = modal.App("relate-full-suite")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "python3", "ffmpeg")   # procps: ps and pgrep; lsof: the tests use all three; python3: the tests look for /usr/bin/python3
    .run_commands(   # node 22, as on the laptop (Debian's own package is 18): the screens' tests run in node, and skip without it
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz && node --version",
    )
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
    run = subprocess.run([".venv/bin/python", "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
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
    return [(round(w, 1), sorted(fs)) for w, fs in groups if fs]


def estimate_cpu_minutes(plan):
    """Containers x CPUs x (slowest group's seconds + setup), in CPU-minutes, for a `split` result."""
    slowest = max(w for w, _ in plan)
    return len(plan) * CPUS * (slowest + SETUP_GUESS_SECONDS) / 60


def best_groups(files, timings, groups=None):
    """The plan for one part: `groups` containers if fixed, else the container count with the lowest estimate."""
    if groups:
        plan = split(files, timings, groups)
        return plan, estimate_cpu_minutes(plan)
    options = [(estimate_cpu_minutes(p), n, p) for n in range(1, len(files) + 1) for p in [split(files, timings, n)]]
    estimate, _, plan = min(options, key=lambda o: (o[0], o[1]))
    return plan, estimate


def split_parts(files, timings, groups=None, budget=BUDGET_CPU_MINUTES):
    """The fewest parts whose estimates each stay at or under `budget`: a list of (estimate, plan) per part.
    Deterministic for a given set of files and timings. Raises ValueError if even one file per part is too big."""
    for k in range(1, len(files) + 1):
        parts = []
        for _, part_files in split(files, timings, k):
            plan, estimate = best_groups(part_files, timings, groups)
            parts.append((estimate, plan))
        if all(e <= budget for e, _ in parts):
            return parts
    worst = max(best_groups([f], timings, groups)[1] for f in files)
    raise ValueError(f"a single test file alone is estimated at {worst:.0f} CPU-minutes, over the {budget}: "
                     "no split can fit")


def _commit_info():
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    changed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                             capture_output=True, text=True).stdout.strip()
    return commit, changed


@app.local_entrypoint()
def main(groups: int = 0, part: int = 0, estimate_only: bool = False, files: str = ""):
    every = sorted(f"tests/{p.name}" for p in (REPO / "tests").glob("test_*.py"))
    chosen_files = sorted({f.strip() for f in files.split(",") if f.strip()})
    unknown = [f for f in chosen_files if f not in every]
    if unknown:
        sys.exit(f"--files names no such test file: {', '.join(unknown)}: stopping, nothing was run")
    files = chosen_files or every   # --files runs only those; the timings file stays as it is
    timings = json.loads(TIMINGS.read_text()) if TIMINGS.exists() else {}
    try:
        parts = split_parts(files, timings, groups or None)
    except ValueError as e:
        sys.exit(f"{e}: stopping, nothing was run")
    n_parts = len(parts)
    if part and not 1 <= part <= n_parts:
        sys.exit(f"--part {part} is not in 1 to {n_parts}: stopping, nothing was run")
    print(f"{len(files)} test files split into {n_parts} part{'s' if n_parts != 1 else ''}, each under "
          f"{BUDGET_CPU_MINUTES} CPU-minutes (setup guessed at {SETUP_GUESS_SECONDS} s; test seconds from {TIMINGS.name})")
    for i, (estimate, plan) in enumerate(parts, 1):
        slowest = max(w for w, _ in plan)
        print(f"part {i} of {n_parts}: {sum(len(fs) for _, fs in plan)} files; estimate {len(plan)} containers x {CPUS} "
              f"CPUs x {(slowest + SETUP_GUESS_SECONDS) / 60:.1f} min = {estimate:.0f} CPU-minutes "
              f"(stop above {BUDGET_CPU_MINUTES})")
    if estimate_only:
        return
    chosen = [(i, e, p) for i, (e, p) in enumerate(parts, 1) if not part or i == part]

    commit, changed = _commit_info()
    stamp = datetime.datetime.now(datetime.timezone.utc)
    started = time.time()
    totals, lines, part_lines, bodies = {}, [], [], []
    reserved = used = 0.0
    new_timings = dict(timings)
    all_ok = True
    platform = ""
    ran_files = 0
    for i, estimate, plan in chosen:
        t0 = time.time()
        results = list(run_group.starmap([(g + 1, fs) for g, (_, fs) in enumerate(plan)]))
        p_reserved = sum(r["wall_seconds"] for r in results) * CPUS
        p_used = sum(r.get("cpu_used_seconds", 0.0) for r in results)
        reserved += p_reserved
        used += p_used
        platform = platform or results[0]["platform"]
        ran_files += sum(len(fs) for _, fs in plan)
        part_lines.append(f"  part {i} of {n_parts}: estimate {estimate:.0f} CPU-minutes, reserved {p_reserved / 60:.1f} "
                          f"CPU-minutes, used {p_used / 60:.1f}, {len(plan)} containers, {time.time() - t0:.0f} s wall clock")
        for r in results:
            for k, v in _counts(r["summary"]).items():
                totals[k] = totals.get(k, 0) + v
            new_timings.update({f: round(s, 2) for f, s in r["file_seconds"].items()})
            lines.append(f"  part {i} group {r['index']}: {len(r['files'])} files, setup {r['setup_seconds']:.0f} s, "
                         f"tests {r.get('pytest_seconds', 0):.0f} s, container {r['wall_seconds']:.0f} s, "
                         f"CPU used {r.get('cpu_used_seconds', 0):.0f} s: {r['summary']}")
            bodies += [f"===== part {i} group {r['index']} files: {' '.join(r['files'])}", "--- ./setup output",
                       r["setup_output"].rstrip(), "--- pytest output", r["pytest_output"].rstrip(), ""]
        if all(r["setup_ok"] for r in results):
            if not chosen_files:
                TIMINGS.write_text(json.dumps(dict(sorted(new_timings.items())), indent=1) + "\n")
        else:
            all_ok = False
    elapsed = time.time() - started

    scope = f"part {part} of {n_parts} only" if part else f"all {n_parts} part{'s' if n_parts != 1 else ''}"
    head = [
        f"{'Chosen test files' if chosen_files else 'Full test suite'} on Modal, {stamp:%Y-%m-%d %H:%M:%S} UTC" + (f", part {part} of {n_parts}" if part else ""),
        f"Commit tested: {commit}" + (" (tracked files had uncommitted changes)" if changed else " (tracked files clean)"),
        f"Machine per group: {CPUS} CPUs, {MEMORY_MB} MB, {platform}; parts run: {len(chosen)} of {n_parts}",
        f"Totals: {', '.join(f'{v} {k}' for k, v in totals.items())} across {ran_files} of {len(files)} test files"
        + (f" (part {part} of {n_parts}: these Totals cover this part only)" if part else f" ({scope})"),
        f"Whole run: {elapsed:.0f} s wall clock",
        f"CPU-seconds: {reserved:.0f} reserved (container seconds x {CPUS} CPUs), {used:.0f} used by setup and pytest",
        "Per part:", *part_lines, "Per group:", *lines, "",
    ]
    if not all_ok:
        head.insert(1, "WARNING: setup failed in at least one group; modal_timings.json was not updated from it")
    text = "\n".join(head + bodies)
    OUTPUT.mkdir(exist_ok=True)
    suffix = ("-files" if chosen_files else "") + (f"-part-{part}" if part else "")
    path = OUTPUT / f"full-suite-modal-{stamp:%Y-%m-%d-%H%M%S}Z{suffix}.txt"
    path.write_text(text + "\n")
    print("\n".join(head))
    print(f"saved {path.relative_to(REPO)}")
