"""The command `python -m gatekeeper video` (docs/video.md): `rules`, `check` and `show`, behind the switch `video`.

It is split from `check` and `rules` the way `demotestscmd` is split from `demotests`: this file reads the project's
checkout and the copy, and prints.
"""

import argparse
import sys
from pathlib import Path

from . import check, codechecks, media, rules as rules_mod

SWITCH = "video"


class VideoError(Exception):
    """One plain line."""


# stand-in words (picks page): every help text and argument description below
def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gatekeeper video", description="the demo video: its rules and the check")
    sub = p.add_subparsers(dest="sub", required=True)
    r = sub.add_parser("rules", help="the team's rule list")
    r.add_argument("dir", metavar="DIR", help="the copy folder")
    r.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--init", action="store_true", help="copy the starter list to demo-video/rules.toml")
    g.add_argument("--list", action="store_true", help="show the rules (the default)")
    g.add_argument("--add", metavar="WORDS", help="add a team rule (needs --why and --check)")
    g.add_argument("--edit", metavar="ID", help="change a rule (with --words, --why, --check or --scope)")
    g.add_argument("--on", metavar="ID", help="turn a rule on")
    g.add_argument("--off", metavar="ID", help="turn a rule off")
    g.add_argument("--drop", metavar="ID", help="take a rule out of the list")
    r.add_argument("--words", help="with --edit: the rule in one line")
    r.add_argument("--why", help="with --add or --edit: why, in one line")
    r.add_argument("--check", help="with --add or --edit: frames, transcript, timing, eye or code:NAME")
    r.add_argument("--scope", help="with --add or --edit: 'any team' or 'taste'")
    r.add_argument("--quote", action="append", metavar="TEXT", help="with --add: a quote that backs the rule (repeat for more)")
    c = sub.add_parser("check", help="check a video against the rules")
    c.add_argument("dir", metavar="DIR", help="the copy folder")
    src = c.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", metavar="PATH", help="a video file")
    src.add_argument("--url", metavar="URL", help="the address of a video file (at most 500 MB)")
    c.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    c.add_argument("--transcript", metavar="FILE", help="the spoken words: .srt, .vtt or plain text")
    c.add_argument("--limit-seconds", metavar="N", type=float, help="the length limit, instead of the event's")
    c.add_argument("--product", metavar="NAME", help="the product's name for the hook check (default: the copy's idea title)")
    c.add_argument("--no-helpers", action="store_true", help="measure only; ask no helper")
    s = sub.add_parser("show", help="print the notes of a check")
    s.add_argument("dir", metavar="DIR", help="the copy folder")
    s.add_argument("--check", metavar="ID", help="the check (default: the newest)")
    s.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    return p


def _checkout(args) -> Path:
    from ..demotests import checkout_of
    project = Path(args.project) if args.project else Path.cwd()
    if not project.is_dir():
        # stand-in words (picks page)
        raise VideoError(f"the project folder {project} is not a folder")
    return checkout_of(project)


def _show_rules(data: dict) -> None:
    for r in data["rules"]:
        # stand-in words (picks page)
        print(f"{r['id']}  {'on ' if r['on'] else 'off'}  {r['check']:<12} {r['words']}")


def _rules(args) -> int:
    checkout = _checkout(args)
    if args.init:
        target = rules_mod.init(checkout)
        # stand-in words (picks page)
        print(f"wrote {target} with {len(rules_mod.load(target)['rules'])} rules")
    elif args.add:
        if not args.why or not args.check:
            # stand-in words (picks page)
            raise VideoError("a new rule needs --why and --check")
        rid = rules_mod.add(checkout, args.add, args.why, args.check, args.scope or "any team", quotes=args.quote)
        # stand-in words (picks page)
        print(f"added {rid}")
    elif args.edit:
        rules_mod.edit(checkout, args.edit, args.words, args.why, args.check, args.scope)
        # stand-in words (picks page)
        print(f"changed {args.edit}")
    elif args.on or args.off:
        rules_mod.set_on(checkout, args.on or args.off, bool(args.on))
        # stand-in words (picks page)
        print(f"{args.on or args.off} is {'on' if args.on else 'off'}")
    elif args.drop:
        rules_mod.drop(checkout, args.drop)
        # stand-in words (picks page)
        print(f"dropped {args.drop}")
    else:
        _show_rules(rules_mod.load(rules_mod.rules_path(checkout)))
    return 0


def format_note(n: dict, by_id: dict) -> str:
    """`0:41  R14  the label leaves before it can be read  ("quote...")`."""
    quotes = by_id.get(n["rule"], {}).get("quotes", [])
    tail = f'  ("{quotes[0]["text"][:100]}")' if quotes else ""
    return f"{codechecks.mmss(n['at'])}  {n['rule']}  {n['says']}{tail}"


def print_report(report: dict, data: dict) -> None:
    by_id = {r["id"]: r for r in data["rules"]}
    for n in report["notes"]:
        print(format_note(n, by_id))
    if report["for_a_person"]:
        # stand-in words (picks page)
        print("for a person to look at:")
        for rid in report["for_a_person"]:
            print(f"  {rid}  {by_id[rid]['words']}" if rid in by_id else f"  {rid}")
    for rid, why in report.get("skipped", {}).items():
        # stand-in words (picks page)
        print(f"not checked, {rid}: {why}")
    # stand-in words (picks page)
    print(f"{len(report['notes'])} notes; helpers: {report['helpers']['state']}; dropped {report['dropped']}; "
          f"check {report['id']}")


def _check(args) -> int:
    checkout = _checkout(args)
    report = check.run_check(args.dir, checkout, file=args.file, url=args.url, transcript=args.transcript,
                             limit_seconds=args.limit_seconds, product=args.product, helpers=not args.no_helpers)
    print_report(report, rules_mod.load_or_starter(checkout))
    return 0


def _show(args) -> int:
    report = check.report_of(args.dir, args.check) if args.check else check.latest(args.dir)
    if report is None:
        # stand-in words (picks page)
        raise VideoError("no check has been run for this copy yet (video check DIR --file PATH)")
    print_report(report, rules_mod.load_or_starter(_checkout(args)))
    return 0


def _dir_in(argv: list[str]):
    """The copy folder named after the sub-command, found before the arguments are parsed (None when there is none)."""
    return argv[1] if len(argv) > 1 and not argv[1].startswith("-") else None


def main(argv=None) -> int:
    """`python -m gatekeeper video ...` (docs/video.md). 0 when the sub-command worked; 1 with one `error:` line.
    The switch is read first: with it off every argument list, `--help` included, gets the one-line refusal."""
    argv = list(sys.argv[1:] if argv is None else argv)
    from .. import switches
    where = _dir_in(argv)
    if not switches.is_on(SWITCH, check.copy_of(where) if where else None):
        # stand-in words (picks page)
        print(f"error: the demo video is switched off here (the switch {SWITCH} in src/gatekeeper/app/switches.json)",
              file=sys.stderr)
        return 1
    args = _parser().parse_args(argv)
    args.dir = str(check.copy_of(args.dir))
    try:
        return {"rules": _rules, "check": _check, "show": _show}[args.sub](args)
    except (VideoError, rules_mod.RulesError, check.CheckError, media.MediaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""), file=sys.stderr)
        return 1
