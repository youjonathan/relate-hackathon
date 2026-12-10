"""The command `python -m gatekeeper video` (docs/video.md): `rules`, `check`, `show`, `note`, `keep` and the maker's `make`, `script`, `moments`, `film`, `picks`, `pick`, `voice` and `render`, behind the switch `video`.

It is split from `check` and `rules` the way `demotestscmd` is split from `demotests`: this file reads the project's
checkout and the copy, and prints.
"""

import argparse
import sys
from pathlib import Path

from . import check, codechecks, helpers as helpers_mod, make as make_mod, media, rules as rules_mod

SWITCH = "video"


class VideoError(Exception):
    """One plain line."""


def _cap_usd(text: str) -> float:
    """`--cap-usd`: at least a cent, so a cap is never so small that it counts as none."""
    try:
        value = float(text)
    except ValueError:
        # stand-in words (picks page)
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of dollars") from None
    if not value >= 0.01:
        # stand-in words (picks page)
        raise argparse.ArgumentTypeError("the cap must be at least 0.01 dollars")
    return value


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
    c.add_argument("--claude", metavar="CMD", default="claude", help="the claude command the helpers run (default: claude)")
    c.add_argument("--minutes", metavar="N", type=float, default=helpers_mod.DEFAULT_MINUTES,
                   help="the helpers' time box in minutes (default: 10)")
    c.add_argument("--cap-usd", metavar="X", type=_cap_usd, default=helpers_mod.DEFAULT_CAP_USD,
                   help="the most the helpers may cost, in dollars of Claude Code's own report (default: 3)")
    n = sub.add_parser("note", help="add a note on the cut and ask a helper whether it is a rule")
    n.add_argument("dir", metavar="DIR", help="the copy folder")
    n.add_argument("words", metavar="WORDS", help="the note, in one line")
    n.add_argument("--at", metavar="M:SS", required=True, help="where in the video the note is")
    n.add_argument("--check", metavar="ID", help="the check the note is on")
    n.add_argument("--person", metavar="NAME", help="who wrote the note (default: the person this copy runs for)")
    n.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    n.add_argument("--no-helper", action="store_true", help="save the note only; ask no helper")
    n.add_argument("--claude", metavar="CMD", default="claude", help="the claude command the helper runs (default: claude)")
    n.add_argument("--minutes", metavar="N", type=float, default=helpers_mod.DEFAULT_MINUTES, help="the helper's time box in minutes")
    n.add_argument("--cap-usd", metavar="X", type=_cap_usd, default=helpers_mod.DEFAULT_CAP_USD, help="the most the helper may cost, in dollars")
    k = sub.add_parser("keep", help="answer a helper's proposal: keep a note as a rule, or not")
    k.add_argument("dir", metavar="DIR", help="the copy folder")
    k.add_argument("--note", metavar="ID", required=True, help="the note, such as N1")
    ans = k.add_mutually_exclusive_group(required=True)
    ans.add_argument("--yes", action="store_true", help="add the rule")
    ans.add_argument("--no", action="store_true", help="do not add a rule")
    k.add_argument("--words", metavar="WORDS", help="the rule's words, instead of the helper's")
    k.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    s = sub.add_parser("show", help="print the notes of a check")
    s.add_argument("dir", metavar="DIR", help="the copy folder")
    s.add_argument("--check", metavar="ID", help="the check (default: the newest)")
    s.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
    _make_parsers(sub)
    return p


# stand-in words (picks page): every help text and argument description below
def _make_parsers(sub) -> None:
    def base(name, help_text):
        q = sub.add_parser(name, help=help_text)
        q.add_argument("dir", metavar="DIR", help="the copy folder")
        q.add_argument("--project", metavar="FOLDER", help="the project checkout (default: the current folder's git top folder)")
        return q

    def helper_args(q):
        q.add_argument("--claude", metavar="CMD", default="claude", help="the claude command the helper runs (default: claude)")
        q.add_argument("--minutes", metavar="N", type=float, default=helpers_mod.DEFAULT_MINUTES, help="the helper's time box in minutes")
        q.add_argument("--cap-usd", metavar="X", type=_cap_usd, default=helpers_mod.DEFAULT_CAP_USD, help="the most the helper may cost, in dollars")

    m = base("make", "start or continue the newest make of the demo video, and say where each step stands")
    m.add_argument("--new", action="store_true", help="start a new make instead of continuing the newest")
    m.add_argument("--status", action="store_true", help="print the steps only; do nothing")
    m.add_argument("--limit-seconds", metavar="N", type=float, help="the video's length limit in seconds (default: the event's)")
    helper_args(m)
    sc = base("script", "the script: draft it with a helper, then edit and approve the lines")
    g = sc.add_mutually_exclusive_group()
    g.add_argument("--show", action="store_true", help="print the lines and whether they are approved")
    g.add_argument("--edit", nargs=2, metavar=("ID", "WORDS"), help="change a line's words (clears the approval)")
    g.add_argument("--add-after", nargs=2, metavar=("ID", "WORDS"), help="add a line after a line (clears the approval)")
    g.add_argument("--drop", metavar="ID", help="take a line out (clears the approval)")
    g.add_argument("--approve", action="store_true", help="approve the lines as they are now")
    sc.add_argument("--person", metavar="NAME", help="with --approve: who approves (default: the person this copy runs for)")
    sc.add_argument("--redraft", action="store_true", help="draft again over a script that is there (the edits are lost)")
    sc.add_argument("--limit-seconds", metavar="N", type=float, help="the video's length limit in seconds (default: the event's)")
    helper_args(sc)
    base("moments", "make the moments from the approved script (picks already made stay)")
    f = base("film", "film the team's own screens for the moments that show one (needs a Python with Playwright)")
    f.add_argument("--address-base", metavar="URL", help="fill each empty address in demo-video/film.toml with this one")
    base("picks", "draw a preview of each option of each open choice and write the picks page")
    pk = base("pick", "pick the template of one moment")
    pk.add_argument("--moment", metavar="ID", required=True, help="the moment, for example M2")
    pk.add_argument("--option", metavar="NAME", required=True, help="one of the moment's options")
    v = base("voice", "give the team's voice: one take, or one clip for each line")
    g = v.add_mutually_exclusive_group(required=True)
    g.add_argument("--take", metavar="FILE", help="one recording of all the lines, with a pause between them")
    g.add_argument("--clips", metavar="FOLDER", help="one audio file for each line, named L1.*, L2.*, ...")
    r = base("render", "draw the moments, join them with the voice, write the cut and check it")
    r.add_argument("--first-options", action="store_true", help="take the first option of an open choice instead of refusing")
    r.add_argument("--no-helpers", action="store_true", help="check the cut with programs only; ask no helper")
    helper_args(r)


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
    """`0:41  R14  says  (rule: its words; from N pieces of feedback)`; a rule with quotes (a team's own) shows its first quote."""
    rule = by_id.get(n["rule"])
    tail = ""
    if rule:
        quotes = rule.get("quotes", [])
        # stand-in words (picks page)
        evidence = f'"{quotes[0]["text"][:100]}"' if quotes else (f"from {rule['pieces']} pieces of feedback" if rule.get("pieces") else "")
        tail = f"  (rule: {rule['words']}" + (f"; {evidence}" if evidence else "") + ")" if rule.get("words") else ""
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
    h = report["helpers"]
    ran = f" ({h['calls']} calls, cost ${h['cost']:.2f})" if h.get("calls") else ""
    # stand-in words (picks page)
    print(f"{len(report['notes'])} notes; helpers: {h['state']}{ran}; dropped {report['dropped']}; "
          f"check {report['id']}")


def _check(args) -> int:
    checkout = _checkout(args)
    report = check.run_check(args.dir, checkout, file=args.file, url=args.url, transcript=args.transcript,
                             limit_seconds=args.limit_seconds, product=args.product, helpers=not args.no_helpers,
                             claude=args.claude, minutes=args.minutes, cap_usd=args.cap_usd)
    print_report(report, rules_mod.load_or_starter(checkout))
    return 0


def _note(args) -> int:
    from .. import crew
    from ..copy import CopyError
    checkout = _checkout(args)
    copy = Path(args.dir)
    at = helpers_mod.parse_at(args.at)
    if args.check:
        check.report_of(copy, args.check)
    try:
        by = crew.person_of(copy, args.person)
    except (crew.CrewError, CopyError):
        by = "team"
    if not args.no_helper:
        helpers_mod.preflight(args.claude)
    note = helpers_mod.add_note(checkout, at, args.words, by, args.check)
    # stand-in words (picks page)
    print(f"added note {note['id']} at {codechecks.mmss(at)}")
    if args.no_helper:
        return 0
    proposal = helpers_mod.propose(copy, checkout, note, claude=args.claude, minutes=args.minutes, cap_usd=args.cap_usd)
    if proposal is None:
        # stand-in words (picks page)
        print(f"no proposal: the helper gave no usable answer; keep it as a rule with video keep DIR --note {note['id']} --yes --words \"...\"")
    elif proposal["keep"]:
        # stand-in words (picks page)
        print(f"proposed rule ({proposal['check']}): {proposal['words']}")
        # stand-in words (picks page)
        print(f"why: {proposal['why']}")
        # stand-in words (picks page)
        print(f"keep it with video keep DIR --note {note['id']} --yes, or leave it with --no")
    else:
        # stand-in words (picks page)
        print(f"the helper says this is a one-off fix, not a rule (video keep DIR --note {note['id']} --no)")
    return 0


def _keep(args) -> int:
    rid = helpers_mod.keep(_checkout(args), args.note, args.yes, args.words)
    # stand-in words (picks page)
    print(f"added {rid} from note {args.note}" if rid else f"note {args.note} is not kept as a rule")
    return 0


def _show(args) -> int:
    report = check.report_of(args.dir, args.check) if args.check else check.latest(args.dir)
    if report is None:
        # stand-in words (picks page)
        raise VideoError("no check has been run for this copy yet (video check DIR --file PATH)")
    print_report(report, rules_mod.load_or_starter(_checkout(args)))
    return 0


def _mk(args, new: bool = False) -> Path:
    return make_mod.current(args.dir, new)


def _make(args) -> int:
    checkout = _checkout(args)
    if args.status:
        mk = make_mod.newest(args.dir)
        if mk is None:
            # stand-in words (picks page)
            raise VideoError("there is no make yet (video make DIR)")
    else:
        mk = _mk(args, args.new)
        if make_mod.load_script(checkout) is None:
            try:
                make_mod.draft_script(args.dir, checkout, mk, claude=args.claude, minutes=args.minutes, cap_usd=args.cap_usd,
                                      limit_seconds=args.limit_seconds)
            finally:
                print("\n".join(make_mod.status_lines(mk, checkout)))
            # stand-in words (picks page)
            print("read the lines, edit them, then approve: video script DIR --approve --person NAME")
            return 0
        if make_mod.is_approved(make_mod.load_script(checkout)):
            make_mod.build_moments(checkout, mk)
    print("\n".join(make_mod.status_lines(mk, checkout)))
    return 0


def _script(args) -> int:
    checkout = _checkout(args)
    if args.show:
        print("\n".join(make_mod.show_script(make_mod.load_script(checkout))))
        return 0
    mk = make_mod.newest(args.dir)
    if args.edit:
        make_mod.edit_line(checkout, args.edit[0], args.edit[1], mk)
        # stand-in words (picks page)
        print(f"changed {args.edit[0]}; the script needs a new approval")
    elif args.add_after:
        # stand-in words (picks page)
        print(f"added {make_mod.add_after(checkout, args.add_after[0], args.add_after[1], mk)}; the script needs a new approval")
    elif args.drop:
        make_mod.drop_line(checkout, args.drop, mk)
        # stand-in words (picks page)
        print(f"dropped {args.drop}; the script needs a new approval")
    elif args.approve:
        from .. import crew
        from ..copy import CopyError
        try:
            who = crew.person_of(Path(args.dir), args.person)
        except (crew.CrewError, CopyError):
            # stand-in words (picks page)
            raise VideoError("say who approves the script: --person NAME") from None
        script = make_mod.approve(checkout, who, mk)
        # stand-in words (picks page)
        print(f"approved by {who}: {len(script['lines'])} lines")
    else:
        script = make_mod.draft_script(args.dir, checkout, _mk(args), claude=args.claude, minutes=args.minutes, cap_usd=args.cap_usd,
                                       limit_seconds=args.limit_seconds, redraft=args.redraft)
        print("\n".join(make_mod.show_script(script)))
    return 0


def _moments(args) -> int:
    checkout = _checkout(args)
    data = make_mod.build_moments(checkout, _mk(args))
    for m in data["moments"]:
        # stand-in words (picks page)
        print(f"{m['id']}  {m['line']}  {m['kind']}  {'/'.join(m['options']) or 'no template fits'}  pick: {m['pick'] or 'none'}  {m['seconds']:.2f} s")
    return 0


def _film(args) -> int:
    checkout = _checkout(args)
    entries = make_mod.film(checkout, _mk(args), args.address_base)
    for e in entries:
        # stand-in words (picks page)
        print(f"filmed {e['id']} for {e['moment']}: {e['address']} ({e['seconds']:.1f} seconds)")
    if not entries:
        # stand-in words (picks page)
        print("no moment shows a screen, so there is nothing to film")
    return 0


def _picks(args) -> int:
    checkout = _checkout(args)
    page = make_mod.build_picks(args.dir, checkout, _mk(args))
    if page is None:
        # stand-in words (picks page)
        print("no moment has more than one option, so there is nothing to pick")
    else:
        # stand-in words (picks page)
        print(f"wrote {page}")
    return 0


def _pick(args) -> int:
    checkout = _checkout(args)
    make_mod.pick(checkout, args.moment, args.option, make_mod.newest(args.dir))
    # stand-in words (picks page)
    print(f"{args.moment} will use {args.option}")
    return 0


def _voice(args) -> int:
    checkout = _checkout(args)
    lengths = make_mod.record_voice(args.dir, checkout, _mk(args), take=args.take, clips=args.clips)
    # stand-in words (picks page)
    print(f"voice for {len(lengths)} lines, {sum(lengths.values()):.1f} seconds; the moments are re-timed to it")
    return 0


def _render(args) -> int:
    checkout = _checkout(args)
    out = make_mod.render(args.dir, checkout, _mk(args), claude=args.claude, first_options=args.first_options,
                          helpers_on=not args.no_helpers, minutes=args.minutes, cap_usd=args.cap_usd)
    # stand-in words (picks page)
    print(f"wrote {out['path']} ({out['seconds']:.1f} seconds) and {out['json']}")
    for w in out["warnings"]:
        print(f"note: {w}")
    if out["voice_note"]:
        print(f"note: {out['voice_note']}")
    print_report(out["check"], rules_mod.load_or_starter(checkout))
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
        return {"rules": _rules, "check": _check, "show": _show, "note": _note,
                                "keep": _keep, "make": _make, "script": _script, "moments": _moments,
                                "film": _film, "picks": _picks, "pick": _pick, "voice": _voice, "render": _render}[args.sub](args)
    except (VideoError, rules_mod.RulesError, check.CheckError, media.MediaError, helpers_mod.HelperError,
            make_mod.MakeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""), file=sys.stderr)
        return 1
