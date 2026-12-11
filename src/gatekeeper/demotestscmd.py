"""The command `python -m gatekeeper demo test` (docs/demo-tests.md): `--init`, `--list` and running the tests,
each result recorded through `demotests.record_result`.

It is split from `demotests` because the command reads the graph through `cli`, which reaches `githubkeys` and
the network; `hooks` imports `demotests` for its slip lines, so `demotests` must never import `cli`.
"""

import argparse
import shutil
import sys
from pathlib import Path

from .demotests import (DEFAULT_LIMIT, FOLDER, MAX_LIMIT, SWITCH, TEMPLATE, TEMPLATE_NAME, TESTS_FILE, DemoTestsError,
                        Test, checkout_busy, checkout_of, load_tests, record_result, run_test, test_for)


def _current_steps(copy_dir, idea) -> list[dict]:
    """The steps of the copy's current demo, in the demo's order, read as `demo` reads them."""
    from . import cli, demostate
    from .copy import Copy
    import relate
    copy = Copy.open(copy_dir)
    if not all(k in copy.kinds.fields for k in ("Demo", "DemoStep", "Run")):
        raise DemoTestsError(f"{copy.name} is not a team copy: its kinds have no Demo, so it has no demo steps")
    try:
        conn = cli._open_read_only(copy)
    except cli.CliError as e:
        raise DemoTestsError(str(e)) from None
    try:
        try:
            return demostate._Graph(demostate.Reader(conn), idea).steps
        except demostate.DemoStateError as e:
            raise DemoTestsError(str(e)) from None
        except relate.Error as e:
            raise DemoTestsError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                                 "is something else using it?") from None
    finally:
        conn.close()


def _one_line(text) -> str:
    return " ".join(str(text).split())


def _init(checkout: Path, steps: list[dict]) -> None:
    folder = checkout / FOLDER
    target = folder / TESTS_FILE
    if target.exists():
        raise DemoTestsError(f"{FOLDER}/{TESTS_FILE} already exists in {checkout}: not overwritten")
    lines = ["# The demo tests: one test for each step of the team's demo, run by `python -m gatekeeper demo test`",
             "# on this laptop, in this checkout. Take the comment marks off a table and fill in its command.",
             "# run: a one-line command, run by /bin/sh from the top folder of the checkout; it passes when it exits 0.",
             f"# limit: seconds it may run (default {DEFAULT_LIMIT}, at most {MAX_LIMIT}).",
             "# Only the results are shared with the team, never the commands.", ""]
    for s in steps:
        lines += [f"# step {s['number']}: {_one_line(s['text'])}", f'# [steps."{s["id"]}"]', '# run = "..."',
                  f"# limit = {DEFAULT_LIMIT}", ""]
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {target} with {len(steps)} steps, each commented out")
    template = folder / TEMPLATE_NAME
    if template.exists():
        print(f"kept {template}: it was already there")
    else:
        shutil.copyfile(TEMPLATE, template)
        print(f"wrote {template}: a starting point for a web step")


def _list(steps: list[dict], tests: dict[str, Test] | None) -> None:
    for s in steps:
        t = test_for(tests or {}, s["id"])
        print(f"step {s['number']}: {s['text']}")
        if not t:
            print("   no test")
        else:
            print(f"   run: {t.run} (limit {t.limit} s)" + ("" if s["id"] in (tests or {}) else "  [the test for any step]"))


def _verdict(n: int, r: dict) -> str:
    where = (f"on commit {r['commit'][:7]}" + (" with uncommitted changes" if r["dirty"] == "yes" else "")
             if r["commit"] else "outside git")
    if r["result"] == "passed":
        return f"step {n}: passed in {r['seconds']} s {where}"
    if r["result"] == "timed out":
        return f"step {n}: timed out after {r['limit']} s {where}"
    lines = [x for x in r["output"].split("\n") if x.strip()]
    last = f"; last line: {lines[-1][:200]}" if lines else ""
    return f"step {n}: failed (exit {r['exit_code']}) in {r['seconds']} s {where}{last}"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gatekeeper demo test",
                                description="run the demo tests of this checkout and record each result")
    p.add_argument("dir", metavar="DIR", help="the copy folder")
    p.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    p.add_argument("--idea", metavar="ID", help="the idea, when the copy has more than one")
    p.add_argument("--step", metavar="ID", action="append", help="run only this step (repeat for more)")
    p.add_argument("--list", action="store_true", help="show each step and its test; run nothing")
    p.add_argument("--init", action="store_true", help="write a tests file with every step commented out; run nothing")
    return p


def main(argv=None) -> int:
    """`python -m gatekeeper demo test ...` (docs/demo-tests.md). 0 when at least one test ran and all passed (or
    `--list` and `--init` worked); 1 with one `error:` line otherwise."""
    args = _parser().parse_args(argv)
    try:
        return _main(args)
    except KeyboardInterrupt:  # `run_test` has stopped the running test's group before this arrives
        print("interrupted: the running test was stopped, and nothing more was recorded", file=sys.stderr)
        return 130
    except DemoTestsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""), file=sys.stderr)
        return 1
    except Exception as e:
        from .copy import CopyError
        if isinstance(e, CopyError):
            print(f"error: {e}", file=sys.stderr)
            return 1
        raise


def _main(args) -> int:
    from . import client, switches
    copy_dir = Path(args.dir)
    if not switches.is_on(SWITCH, copy_dir):
        raise DemoTestsError(f"the demo tests are switched off here (the switch {SWITCH} in src/gatekeeper/app/switches.json)")
    project = Path(args.project) if args.project else Path.cwd()
    if not project.is_dir():
        raise DemoTestsError(f"the project folder {project} is not a folder")
    checkout = checkout_of(project)
    running = not (args.list or args.init)
    if running:
        try:
            client.call(copy_dir, {"op": "ping"}, timeout=5)
        except client.GatekeeperDown:
            raise DemoTestsError("All-Nighter is not running, so no test was run (start it with ./start)") from None
        except client.NoAnswer:
            raise DemoTestsError("All-Nighter did not answer, so no test was run") from None
    steps = _current_steps(copy_dir, args.idea)
    if args.init:
        _init(checkout, steps)
        return 0
    if args.list:
        try:
            tests = load_tests(checkout)
        except DemoTestsError as e:
            print(f"note: {e}", file=sys.stderr)
            tests = {}
        _list(steps, tests)
        return 0
    tests = load_tests(checkout)
    wanted = args.step or []
    known = {s["id"] for s in steps}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        raise DemoTestsError(f"no such step in the current demo: {', '.join(unknown)}; nothing was run")
    passed = failed = timed = missing = 0
    for s in steps:
        if wanted and s["id"] not in wanted:
            continue
        test = test_for(tests, s["id"])
        if test is None:
            print(f"step {s['number']}: no test")
            missing += 1
            continue
        if checkout_busy(checkout):
            print("waiting for another test on this checkout to finish", flush=True)
        r = run_test(test, checkout)
        print(_verdict(s["number"], {**r, "limit": test.limit}), flush=True)
        record_result(copy_dir, s["id"], r)
        if r["result"] == "passed":
            passed += 1
        elif r["result"] == "failed":
            failed += 1
        else:
            timed += 1
    ran = passed + failed + timed
    print(f"{ran} tests: {passed} passed, {failed} failed, {timed} timed out; {missing} steps have no test.")
    return 0 if ran and passed == ran else 1
