"""The command-line tool: `python -m gatekeeper <command>`.

Exit 0 on success, 1 on a handled error (one plain line on stderr). Stdout of `serve`
carries only outcome lines; every status message goes to stderr.
"""

import argparse
import base64
import getpass
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

from . import (githubadmit, githubkeys, kindsupgrade, actions, changes, clashes, labels as labels_mod, permissions, copy as copy_mod, demo_seed, keys, kinds as kinds_mod,
               oscompat, passkeys, slips, sync as sync_mod)
from .copy import Copy, CopyError
from .gatekeeper import UNFINISHED_LINE, Gatekeeper, GatekeeperError
from .records import RecordError, parse_entry
from .kinds import KindsError
from .name import PRODUCT_NAME
from .schema import SHOP
from .store import WHY_REFUSED, Store, same_snapshot
from .slips import HELPER_NAME, SlipError

DEMO_SLIPS = Path(__file__).resolve().parents[2] / "demo" / "slips"
DEMO_HELPERS = ("laptop-helper", "cloud-helper")


class CliError(Exception):
    """A handled error: printed as one line, exit 1."""


PS_UNSAFE = re.compile(r"[\s\"'`$&|;<>()^%,{}\[\]@#]")


def shell_quote(text) -> str:
    """One word as a person pastes it into their terminal. POSIX: `shlex.quote`. Windows (PowerShell, which `docs/windows.md`
    has people use): the word as it is, or in double quotes (backtick escapes) when it holds a space or another character
    PowerShell reads for itself."""
    text = str(text)
    if not oscompat.IS_WINDOWS:
        return shlex.quote(text)
    if text and not PS_UNSAFE.search(text):
        return text
    return '"' + text.replace("`", "``").replace('"', '`"').replace("$", "`$") + '"'


def script_command(script) -> str:
    """The kit's `start` or `join` script as the first word of a line to paste. POSIX: the script's quoted path. Windows:
    its `.cmd` twin (the extensionless script is not a program there), behind `& ` when the path needs quotes (PowerShell
    runs a quoted path only with it)."""
    shown = str(script)
    if not oscompat.IS_WINDOWS:
        return shlex.quote(shown)
    if not Path(shown).suffix:
        shown += ".cmd"
    word = shell_quote(shown)
    return "& " + word if word.startswith('"') else word


def cd_then(folder, line: str) -> str:
    """`line` run from `folder`, as one paste: `cd F && line`; on Windows `cd F; line` (Windows PowerShell 5.1 has no `&&`)."""
    return f"cd {shell_quote(folder)}{'; ' if oscompat.IS_WINDOWS else ' && '}{line}"


def default_key_path() -> Path:
    return Path.home() / ".config" / PRODUCT_NAME / "owner.key"


# ---- owner keys -----------------------------------------------------------------------

def new_key_example(key_path: Path, name: str | None = None) -> str:
    """A `--key` value that works for a second owner key: a folder of its own beside `key_path`,
    named for the person (`new` when none is known), so its public key is not the old `owner.pub`.
    The path is printed ready to paste (`~` for the home folder; on Windows the whole path, because PowerShell hands
    a `~` to a program as it is); nothing is made."""
    folder = Path(os.path.abspath(key_path)).parent
    base = name or "new"
    candidate, n = base, 1
    while True:
        target = folder / candidate
        if not (target / "owner.key").exists() and not (target / "owner.pub").exists() and not target.is_file():
            break
        n += 1
        candidate = f"{base}-{n}"
    example = target / "owner.key"
    if oscompat.IS_WINDOWS:
        return shell_quote(example)
    try:
        return "~/" + shlex.quote(example.relative_to(Path.home()).as_posix())
    except ValueError:
        return shlex.quote(str(example))


def _check_owner_key_free(key_path: Path) -> Path:
    pub_path = key_path.parent / "owner.pub"
    if key_path.exists() or pub_path.exists():
        raise CliError(f"{key_path if key_path.exists() else pub_path} already exists; not overwriting. "
                       "A new owner key needs a folder of its own, because its public key is always saved as "
                       f"owner.pub beside it. For example: --key {new_key_example(key_path)}. Nothing was made or changed.")
    return pub_path


def _make_owner_key(key_path: Path, passphrase: str | None = None) -> tuple[Path, Path]:
    """Make the owner's key pair; with a passphrase the private key file is encrypted."""
    pub_path = _check_owner_key_free(key_path)
    folder = key_path.parent
    if not folder.exists():
        folder.mkdir(mode=0o700, parents=True)
        os.chmod(folder, 0o700)
    private, public = keys.generate_keypair()
    keys.save_private_key(private, key_path, passphrase)
    keys.save_public_key(public, pub_path)
    return key_path, pub_path


def _ask_passphrase(prompt: str) -> str:
    """Ask on the terminal without showing the typing."""
    try:
        return getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        raise CliError("no passphrase was typed") from None


def _new_passphrase(ask=None) -> str:
    ask = ask or _ask_passphrase
    first = ask("New passphrase for the owner key: ")
    if not first:
        raise CliError("the passphrase is empty; pick one, or use --no-passphrase")
    if ask("Same passphrase again: ") != first:
        raise CliError("the two passphrases differ; no key made")
    return first


def cmd_owner_init(args) -> int:
    key_path = Path(args.key) if args.key else default_key_path()
    _check_owner_key_free(key_path)  # before asking for anything
    passphrase = None if args.no_passphrase else _new_passphrase()
    key_path, pub_path = _make_owner_key(key_path, passphrase)
    print(f"private key: {key_path}" + ("" if passphrase else " (no passphrase)"))
    print(f"public key:  {pub_path}")
    print(f"key id:      {keys.key_id(keys.load_public_key(pub_path))}")
    return 0


def _load_owner_key(path: Path, ask=None):
    """The owner's private key; asks for the passphrase (on the terminal, or by `ask`) when
    the key file is encrypted. One plain error line for a wrong passphrase or an unreadable
    key."""
    unreadable = CliError(f"cannot read an owner private key at {path}")
    try:
        encrypted = keys.is_encrypted(path)
    except (OSError, keys.KeyFileError):
        raise unreadable from None
    passphrase = (ask or _ask_passphrase)("Owner key passphrase: ") if encrypted else None
    try:
        return keys.load_private_key(path, passphrase)
    except keys.WrongPassphrase:
        raise CliError(f"wrong passphrase for the owner key at {path}") from None
    except Exception:
        raise unreadable from None


# ---- copies and slips -----------------------------------------------------------------

def cmd_copy_init(args) -> int:
    root = copy_mod.init_copy(args.dir, args.name, args.owner_pub, args.kinds)
    print(f"made copy {args.name} at {root}")
    return 0


def cmd_slip_sign(args) -> int:
    key_path = Path(args.key) if args.key else default_key_path()
    private = _load_owner_key(key_path)
    signer = keys.key_id(private.public_key())
    try:
        kinds = kinds_mod.load(args.kinds) if args.kinds else SHOP
    except KindsError as e:
        raise CliError(str(e)) from None
    failed = False
    for f in args.files:
        try:
            slips.sign_slip(f, private, kinds)
        except SlipError as e:
            print(f"{f}: {e}", file=sys.stderr)
            failed = True
            continue
        print(f"{f} signed by {signer}")
        person = slips.parse_slip(Path(f).read_bytes(), kinds=kinds)
        if person.form == "passkey":
            print(f"  {person.helper}'s passkey fingerprint: {person.passkey_fingerprint} "
                  "(compare it with the one the person's page shows)")
        elif person.form == "github":
            print(f"  {person.helper}'s GitHub login: {person.github} (number {person.github_id})"
                  f"; key fingerprint: "
                  f"{person.github_fingerprint} (compare it with the one the person's app shows, "
                  "by voice, video or in person)")
            if person.github_from is not None:
                print(f"  records numbered {person.github_from} and later on copy {person.copy} "
                      "must be GitHub-signed; earlier ones are passkey changes")
    return 1 if failed else 0


def _person_lines(args) -> tuple[str, str, str]:
    """The passkey, credential and origin: from `--from FILE` (a JSON object with exactly
    those three texts) or from the three options."""
    given = (args.passkey, args.credential, args.origin)
    if args.from_file is None:
        if None in given:
            raise CliError("give --passkey=VALUE, --credential=VALUE and --origin, or --from FILE")
        return given
    if any(g is not None for g in given):
        raise CliError("give --from FILE or the three options, not both")
    try:
        data = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CliError(f"{args.from_file} is not a readable JSON file") from None
    names = ("passkey", "credential", "origin")
    if (not isinstance(data, dict) or set(data) != set(names)
            or not all(isinstance(data[n], str) for n in names)):
        raise CliError(f"{args.from_file} must be a JSON object with exactly: passkey, "
                       "credential, origin (each text)")
    return data["passkey"], data["credential"], data["origin"]


RECENT_KEY_MINUTES = githubadmit.RECENT_KEY_MINUTES
FINGERPRINT_QUESTION = githubadmit.FINGERPRINT_QUESTION


def _as_cli_error(fn):
    """The old private names of `githubadmit`'s functions, raising CliError as they always did."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except githubadmit.AdmitError as e:
            raise CliError(str(e)) from None
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


_chosen_relate_key = _as_cli_error(githubadmit.choose_relate_key)
_last_own_seq = _as_cli_error(githubadmit.last_own_seq)


def _github_carrier(copy: Copy, name: str):
    """`githubadmit.carrier_rule` as the tuple it once returned: (carrier public key text, copy
    name, version, switching, github_from)."""
    c = _as_cli_error(githubadmit.carrier_rule)(copy, name)
    return c.key_b64, c.copy_name, c.version, c.switching, c.github_from


def _person_slip_github(args, copy: Copy, out: Path) -> int:
    given = (args.passkey, args.credential, args.origin, args.from_file)
    if any(g is not None for g in given):
        raise CliError("give --github LOGIN or the passkey options, not both")
    if not githubkeys.is_login(args.github):
        raise CliError(f"{args.github!r} is not a GitHub login (1 to 39 letters, digits and "
                       "single hyphens)")
    user = githubkeys.read_user(args.github)
    found = githubkeys.read_relate_keys(user.login)
    if not found:
        raise CliError(f"{user.login} has no Relate key on GitHub; they sign in with GitHub in "
                       "the app first")
    print(f"{user.login} has {len(found)} Relate key{'s' if len(found) != 1 else ''} on GitHub "
          "(newest first):")
    for k in found:
        print(f"  {k.title}  made {k.created_at}  fingerprint {k.fingerprint}")
    chosen = _chosen_relate_key(user.login, found, args.key_fingerprint)
    print(f"key for {args.name}: {chosen.title}, fingerprint {chosen.fingerprint}")
    try:
        said = input(FINGERPRINT_QUESTION.format(name=args.name))
    except EOFError:
        said = ""
    if said.strip().lower() not in ("yes", "y"):
        raise CliError("not confirmed; no slip written")
    if (repo := args.repo) is not None:
        reach = githubkeys.check_repo_access(user.login, repo)
        if reach is False:
            print(f"warning: GitHub says {user.login} cannot reach {repo}; "
                  "check you mean this person", file=sys.stderr)
        elif reach is None:
            print(f"note: could not check whether {user.login} can reach {repo}",
                  file=sys.stderr)
    try:
        plan = githubadmit.plan_github_slip(copy, args.name, user.login, user.id, chosen.key)
        githubadmit.write_github_slip(copy, args.name, plan, out)
    except githubadmit.AdmitError as e:
        raise CliError(str(e)) from None
    print(f"{args.name}'s slip (unsigned, version {plan.version}) is at {out}"
          + ("" if plan.switching else f"; the carrier key is in {copy.keys_dir}"))
    print(f"GitHub login {user.login} (number {user.id}), key fingerprint {chosen.fingerprint}")
    if (notice := githubadmit.switch_notice(args.name, plan)) is not None:
        print(notice)
    print(f"next: 1. python -m gatekeeper slip-sign {out} --kinds {copy.kinds_path}")
    print(f"      2. python -m gatekeeper slip-install DIR {out} on one copy (a running `up` "
          "shares it with the others through the shared folder and takes it in)")
    return 0


def cmd_person_slip(args) -> int:
    copy = Copy.open(args.dir)
    out = Path(args.out)
    if out.exists():
        raise CliError(f"{out} already exists; not overwriting")
    if args.github is not None:
        return _person_slip_github(args, copy, out)
    if args.key_fingerprint is not None or args.repo is not None:
        raise CliError("--key-fingerprint and --repo go with --github")
    args.passkey, args.credential, args.origin = _person_lines(args)
    try:
        der = passkeys.b64u_decode(args.passkey, "passkey")
    except passkeys.PasskeyError as e:
        raise CliError(str(e)) from None
    if not passkeys.is_p256_key(der):
        raise CliError("the passkey is not a P-256 public key in SubjectPublicKeyInfo form")
    private, public = keys.generate_keypair()
    # check the whole slip before any key is kept, so a refusal leaves nothing behind
    text = slips.person_slip_text(args.name, keys.public_key_b64(public),
                                  copy.name, args.passkey, args.credential, args.origin,
                                  copy.kinds)
    copy_mod.store_helper_key(copy, args.name, private)
    try:
        with open(out, "x", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        (copy.keys_dir / f"{args.name}.key").unlink(missing_ok=True)
        raise
    print(f"{args.name}'s slip (unsigned) is at {out}; the carrier key is in {copy.keys_dir}")
    print(f"passkey fingerprint: {passkeys.key_fingerprint(der)} "
          "(compare it with the one on the person's page)")
    print(f"next: 1. python -m gatekeeper slip-sign {out} --kinds {copy.kinds_path}")
    print(f"      2. python -m gatekeeper slip-install DIR {out} on one copy (a running `up` "
          "shares it with the others through the shared folder and takes it in)")
    return 0


def cmd_slip_install(args) -> int:
    copy = Copy.open(args.dir)
    failed = installed = False
    for f in args.files:
        sig_file = Path(str(f) + ".sig")
        try:
            data = Path(f).read_bytes()
            sig = sig_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            print(f"{f}: cannot read the file or its .sig", file=sys.stderr)
            failed = True
            continue
        try:
            stored = copy_mod.install_slip(copy, data, sig)
        except SlipError as e:
            print(f"{f}: {e}", file=sys.stderr)
            failed = True
            continue
        print(f"{f} stored at {stored}")
        installed = True
    if installed:
        _show_new_slips_in_graph(copy)
    return 1 if failed else 0


def _up_holds(copy_root: Path) -> bool:
    """Whether this copy's own running `up` holds it: the stop rule's checks (the process id in
    the copy's `state.json` with "up": true, and `ps -p PID -o command=` showing `gatekeeper up`
    with this copy folder), with the folder compared by real path so a relative path or
    `/tmp` against `/private/tmp` does not matter."""
    from . import start as start_mod  # start imports this module
    try:
        state = start_mod.read_json(copy_root / "state.json")
    except start_mod.StartError:
        return False
    if not state or state.get("up") is not True:
        return False
    cmd = start_mod.command_of(state.get("pid"))
    found = re.search(r"gatekeeper up (.+?) --shared", cmd or "")
    return bool(found) and os.path.realpath(found.group(1)) == os.path.realpath(copy_root)


def _show_new_slips_in_graph(copy: Copy) -> None:
    """Make the graph show the slips just installed (docs/permissions.md): open and close a
    gatekeeper, which remakes the permission layer. If one holds the copy, say so."""
    try:
        with _open_gatekeeper(copy.root, lock_attempts=2, lock_wait=0.1):
            pass
    except GatekeeperError as e:
        if "another running All-Nighter or a rebuild is using this copy" in str(e):
            if _up_holds(Path(copy.root)):
                print("All-Nighter is running on this copy: it takes the new slip in, and shows "
                      "it in the graph, within one sync round (no restart)")
            else:
                print("All-Nighter is running on this copy: it reads slips only when it starts, "
                      "so restart it for the new slip to count and show in the graph")
        else:
            print(f"the slips are installed, but the graph was not updated ({e})",
                  file=sys.stderr)


# ---- serve ----------------------------------------------------------------------------

def _open_gatekeeper(copy_dir, gatekeeper_class=Gatekeeper, **kw) -> Gatekeeper:
    """Open a gatekeeper; if the last run was killed, say what the start did about it (one or
    two lines on stderr)."""
    gk = gatekeeper_class.open(copy_dir, **kw)
    for line in gk.recovery_lines():
        print(line, file=sys.stderr, flush=True)
    return gk


def cmd_serve(args) -> int:
    return _serve(args, Gatekeeper)


TAMPERED_BANNER = "DEMO ONLY: this All-Nighter skips the slip check (it still signs)."  # stand-in words (picks page)


def cmd_tampered_serve(args) -> int:
    from .tampered import TamperedGatekeeper  # demo only: imported nowhere else
    print(TAMPERED_BANNER, file=sys.stderr, flush=True)
    return _serve(args, TamperedGatekeeper)


def _serve(args, gatekeeper_class) -> int:
    if not HELPER_NAME.fullmatch(args.helper):
        raise CliError(f"bad helper name {args.helper!r}: like \"cloud-helper\"")
    with _open_gatekeeper(args.dir, gatekeeper_class) as gk:
        print(f"serving copy {gk.copy.name} for {args.helper}; one JSON request per line",
              file=sys.stderr, flush=True)
        for e in gk.slip_errors:
            print(f"slip problem: {e}", file=sys.stderr, flush=True)
        stdin = sys.stdin
        try:
            stdin.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
        noted_failures = 0
        while True:
            line = stdin.readline()
            if line == "":
                break
            if not line.strip():
                continue
            try:
                request = json.loads(line)
            except (ValueError, RecursionError):
                request = line.strip()  # not JSON: the gatekeeper answers "invalid"
            outcome = gk.submit(args.helper, request)
            if gk.refusal_log_failures > noted_failures:
                noted_failures = gk.refusal_log_failures
                print(f"warning: could not write to {gk.copy.refusals_path.name}; "
                      f"{noted_failures} refusal(s) are not on record",
                      file=sys.stderr, flush=True)
            try:
                sys.stdout.write(json.dumps(outcome.to_dict()) + "\n")
                sys.stdout.flush()
            except BrokenPipeError:
                break
    return 0


def cmd_up(args) -> int:
    from . import always_on
    if not HELPER_NAME.fullmatch(args.helper):
        raise CliError(f"bad helper name {args.helper!r}: like \"laptop-helper\"")
    if not args.every > 0:
        raise CliError("--every must be more than 0 seconds")
    project = None
    if args.project is not None:
        project = Path(args.project).expanduser().resolve()
        if not project.is_dir():
            raise CliError(f"--project {args.project} is not a folder")
    return always_on.run(args.dir, args.shared, args.helper, args.every, project, args.push_marker)


def cmd_rebuild(args) -> int:
    aside = Gatekeeper.rebuild(args.dir)
    if aside is None:
        print("rebuilt the graph from the change log (there was no old graph to set aside)")
    else:
        print(f"rebuilt the graph from the change log; old graph set aside at {aside}")
    return 0


# ---- status ---------------------------------------------------------------------------

def _count_lines(path: Path) -> list[str]:
    try:
        return [ln for ln in path.read_text(encoding="utf-8").split("\n") if ln.strip()]
    except (OSError, UnicodeDecodeError):
        return []


def _graph_counts(graph_dir: Path) -> tuple[dict[str, int], int, int, int]:
    """(main items by kind, main links, permission layer items, permission layer links);
    the layer is what the projection owns (`permissions.LAYER_NODE_COUNTS`)."""
    import relate
    conn = relate.connect(str(graph_dir), read_only=True)
    try:
        kinds: dict[str, int] = {}
        layer_items = 0
        for row in conn.execute(permissions.LAYER_NODE_COUNTS).fetchall():
            if row["layer"]:
                layer_items += row["c"]
            else:
                kinds[row["kind"]] = kinds.get(row["kind"], 0) + row["c"]
        links = layer_links = 0
        for row in conn.execute(permissions.LAYER_LINK_COUNTS).fetchall():
            if row["layer"]:
                layer_links += row["c"]
            else:
                links += row["c"]
    finally:
        conn.close()
    return kinds, links, layer_items, layer_links


def _read_log_summary(path: Path) -> tuple[dict[str, int], int, dict[str, int]]:
    """(entries by kind, last own seq, read positions by origin copy); shape only."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raw = ""
    if raw and not raw.endswith("\n"):
        raise CliError(f"the last line of {path.name} is not a finished log entry "
                       f"({UNFINISHED_LINE}); fix or restore the log")
    counts = {"own": 0, "received": 0, "refused": 0, "stale": 0, "clash": 0,
              "clash_update": 0, "superseded": 0}
    last, positions = 0, {}
    # split on "\n" only, exactly as the log reader does: str.splitlines would also split
    # at U+2028, U+2029 and U+0085, which the log writes raw inside a line
    log_lines = [part + "\n" for part in raw[:-1].split("\n")] if raw else []
    for number, line in enumerate(log_lines, 1):
        try:
            e = parse_entry(line)
        except RecordError as ex:
            raise CliError(f"line {number} of {path.name} is not a log entry ({ex}); "
                           "fix or restore the log") from None
        counts[e["kind"]] += 1
        if e["kind"] == "own":
            last = e["record"]["seq"]
        else:
            positions[e["record"]["copy"]] = e["record"]["seq"]
    return counts, last, positions


def cmd_status(args) -> int:
    copy = Copy.open(args.dir)
    counts, last, positions = _read_log_summary(copy.changes_path)
    print(f"copy: {copy.name}")
    print(f"kinds: {copy.kinds.name}, {len(copy.kinds.fields)} kinds "
          f"({', '.join(sorted(copy.kinds.fields))}), {len(copy.kinds.links)} links"
          + ("; records only added" if copy.kinds.add_only else ""))
    print(f"kinds upgrades in force: {copy.upgrades}"
          + (f" (made with kinds {copy.born.sha256[:12]}, in force {copy.kinds.sha256[:12]})"
             if copy.upgrades else ""))
    try:
        kinds, links, layer_items, layer_links = _graph_counts(copy.graph_dir)
    except Exception as e:
        refusal_items = "unknown"
        print(f"items: cannot read the graph ({type(e).__name__})")
    else:
        refusal_items = kinds.get("Refusal", 0)
        total = sum(kinds.values())
        by_kind = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"
        print(f"items: {total} ({by_kind})")
        print(f"links: {links}")
        print(f"permission layer: {layer_items} items, {layer_links} links")
    print(f"last change: {last}")
    print("log entries: " + ", ".join(f"{k} {n}" for k, n in counts.items()))
    print("read positions: " + (", ".join(f"{c} {n}" for c, n in sorted(positions.items()))
                                or "none"))
    print(f"refused on arrival (items in the graph): {refusal_items}")
    book, errors = copy_mod.load_slipbook(copy)
    helpers = sorted({p.name.split(".v")[0] for p in copy.slips_dir.glob("*.toml")})
    for h in helpers:
        slip = book.current(h)
        clash = book.conflict(h)
        text = f"version {slip.version}" if slip else "no usable slip"
        if clash is not None:
            text += f"; CONFLICT: two different signed slips at version {clash}"
        print(f"slip {h}: {text}")
    for e in errors:
        print(f"slip error: {e}")
    print(f"local refusals: {len(_count_lines(copy.refusals_path))}")
    return 0


# ---- sync and why ---------------------------------------------------------------------

def cmd_sync(args) -> int:
    try:
        gk = _open_gatekeeper(args.dir, lock_attempts=4)
    except GatekeeperError as e:
        if "another running All-Nighter" in str(e):
            raise CliError(f"{args.dir} is in use by a running serve or another running All-Nighter; "  # stand-in words (picks page)
                           "stop it, then sync again") from None
        raise
    with gk:
        outs = sync_mod.sync(gk, args.shared)
        exported = len(gk.own_records())
    counts = {k: 0 for k in ("received", "refused", "stale", "clash", "clash_update",
                             "superseded", "skipped", "stopped", "waiting")}
    for o in outs:
        counts[o.outcome] += 1
        if o.outcome != "skipped":
            print(json.dumps(o.to_dict()), flush=True)
    print(f"synced {gk.copy.name}: exported {exported}; received {counts['received']}, "
          f"refused {counts['refused']}, stale {counts['stale']}, "
          f"clashes {counts['clash']}, stopped {counts['stopped']}, "
          f"clash updates {counts['clash_update']}, superseded {counts['superseded']}"
          + (f", waiting {counts['waiting']}" if counts["waiting"] else ""), file=sys.stderr)
    return 0


def cmd_labels(args) -> int:
    """Read-only: reads the copy's change log, never the graph, and takes no lock."""
    copy = Copy.open(args.dir)
    try:
        found = labels_mod.labels_of(labels_mod.read_log(copy.changes_path), args.version)
    except (labels_mod.LabelError, RecordError) as e:
        raise CliError(str(e)) from None
    for w in found.labels:
        who = f" ({w.agent})" if w.agent else ""
        print(f"{w.work}{who}: {w.label}")
    print(f"labels for {args.version} from {copy.name}'s change log: {found.coverage()}")
    return 0


def cmd_why(args) -> int:
    import relate
    copy = Copy.open(args.dir)
    if args.show_query:
        print(WHY_REFUSED)
    try:
        conn = relate.connect(str(copy.graph_dir), read_only=True)
    except Exception as e:
        raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                       "is something else using it?") from None
    try:
        if args.refusal_id is None:
            rows = conn.execute("MATCH (r:Refusal) RETURN r.id AS id, r.headline AS headline "
                                "ORDER BY r.id").fetchall()
            if not rows:
                print("no refusals")
            for r in rows:
                print(f"{r['id']}: {r['headline']}")
            return 0
        rows = conn.execute(WHY_REFUSED, {"id": args.refusal_id}).fetchall()
    finally:
        conn.close()
    if not rows:
        raise CliError(f"no refusal {args.refusal_id} in copy {copy.name}")
    r = rows[0]
    print(f"refused: {r['headline']}")
    print(f"helper: {r['helper']}")
    version = r["slip_version"]
    print(f"slip version: {version if version is not None else 'none'}")
    for line in sorted(r["missing_lines"]):
        print(f"missing slip line: {line}")
    if r["touched_id"] is not None:
        print(f"touched: {r['touched_id']} ({r['touched_kind']})")
    print(f"reason: {r['reason']}")
    return 0


# ---- clashes, clash, settle and compare -----------------------------------------------

def _open_read_only(copy: Copy):
    import relate
    try:
        return relate.connect(str(copy.graph_dir), read_only=True)
    except Exception as e:
        raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                       "is something else using it?") from None


def _show(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _side(v: dict) -> str:
    return f"{_show(v['value'])} ({v['copy']}, {v['helper']})"


def cmd_clashes(args) -> int:
    copy = Copy.open(args.dir)
    conn = _open_read_only(copy)
    try:
        rows = clashes.read_clashes(conn, waiting_only=not args.all)
    except Exception as e:
        raise CliError(f"cannot read the clashes in the graph of {copy.name} "
                       f"({type(e).__name__})") from None
    finally:
        conn.close()
    if not rows:
        print("no clashes" if args.all else "no clashes waiting")
    for r in rows:
        status = f" [{r['status']}]" if args.all else ""
        print(f"{r['id']}: {r['item_id']} {r['field']}: "
              + " vs ".join(_side(v) for v in r["values"]) + status)
    return 0


def cmd_clash(args) -> int:
    copy = Copy.open(args.dir)
    if args.show_query:
        print(clashes.EXPLAIN_CLASH)
    conn = _open_read_only(copy)
    try:
        c = clashes.read_explain_clash(conn, args.clash_id)
    except Exception as e:
        raise CliError(f"cannot read the clash in the graph of {copy.name} "
                       f"({type(e).__name__})") from None
    finally:
        conn.close()
    if c is None:
        raise CliError(f"no clash {args.clash_id} in copy {copy.name}")
    title = f', "{c["item_title"]}"' if c["item_title"] else ""
    kind = f" ({c['item_kind']}{title})" if c["item_kind"] else " (no longer in the graph)"
    print(f"clash {c['id']}")
    print(f"item: {c['item_id']}{kind}")
    print(f"field: {c['field']}")
    for v in c["values"]:
        print(f"value: {_show(v['value'])}, written by {v['helper']} on copy {v['copy']} "
              f"(record {v['seq']})")
    if c["status"] == "settled" and c.get("note"):
        print(f"closed: {c['note']}; nobody settled it")
    elif c["status"] == "settled":
        print(f"settled: {_show(c['winning_value'])} won (from copy {c['winner_copy']}, "
              f"record {c['winner_seq']}); settled by the owner key {c['settled_by']}")
    else:
        print("waiting: nobody has settled it yet; "
              f"settle with: settle DIR {c['id']} --pick COPY")
    return 0


def cmd_settle(args) -> int:
    private = _load_owner_key(Path(args.key) if args.key else default_key_path())
    try:
        gk = _open_gatekeeper(args.dir, lock_attempts=4)
    except GatekeeperError as e:
        if "another running All-Nighter" in str(e):
            raise CliError(f"{args.dir} is in use by a running serve or another running All-Nighter; "  # stand-in words (picks page)
                           "stop it, then settle again") from None
        raise
    with gk:
        out = gk.settle(args.clash_id, args.pick, private)
    print(json.dumps(out.to_dict()), flush=True)
    if out.outcome != "accepted":
        raise CliError(f"not settled: {out.headline}: {out.reason}")
    return 0


def read_newer_kinds(copy: Copy, path) -> tuple[bytes, "kinds_mod.Kinds"] | None:
    """The newer kinds file at `path` and its kinds, checked to only add to the copy's kinds in
    force; None when the kinds in force already are, once were or hold everything in it; a
    CliError with the plain reason (which kind, link or field) if it cannot be taken."""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as e:
        raise CliError(f"{p}: cannot read the kinds file ({e.strerror})") from None
    try:
        new = kindsupgrade.read(data, str(p))
    except kindsupgrade.UpgradeError as e:
        raise CliError(str(e)) from None
    if new.sha256 in copy.kinds_history:
        return None
    if wrong := kindsupgrade.problems(copy.kinds, new):
        if kindsupgrade.held(copy.kinds, new):
            return None
        raise CliError(f"{p.name} cannot be taken as an upgrade of {copy.name}'s kinds, since it "
                       "does more than add: " + "; ".join(wrong))
    return data, new


def cmd_kinds_upgrade(args) -> int:
    copy = Copy.open(args.dir)
    found = read_newer_kinds(copy, args.kinds)
    if found is None:
        print(f"The kinds in force in {copy.name} already hold everything {Path(args.kinds).name} has: "
              "already in force, nothing to upgrade.")
        return 0
    data, new = found
    print(f"{Path(args.kinds).name} only adds to the kinds of {copy.name}:")
    for line in kindsupgrade.additions(copy.kinds, new):
        print(f"  {line}")
    try:
        gk = _open_gatekeeper(args.dir, lock_attempts=4)
    except GatekeeperError as e:
        if "another running All-Nighter" in str(e):
            raise CliError(f"{args.dir} is in use by a running up, serve or another running All-Nighter; "  # stand-in words (picks page)
                           "stop it, then upgrade again") from None
        raise
    with gk:
        private = _load_owner_key(Path(args.key) if args.key else default_key_path())
        out = gk.upgrade_kinds(data, private)
    print(json.dumps(out.to_dict()), flush=True)
    if out.outcome != "accepted":
        raise CliError(f"kinds not upgraded: {out.headline}: {out.reason}")
    print(f"upgraded: record {out.seq} signed with the owner key; run sync so the other "
          "copies take it")
    return 0


def _items_by_id(snap: dict) -> dict:
    return {json.dumps(i["id"]) + ("" if i["id"] is not None else json.dumps(i)): i
            for i in snap["items"]}


def cmd_compare(args) -> int:
    snaps = []
    for d in (args.dir1, args.dir2):
        copy = Copy.open(d)
        conn = _open_read_only(copy)
        try:
            snaps.append(Store(conn, copy.kinds).snapshot())
        except Exception as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__})") from None
        finally:
            conn.close()
    a, b = snaps
    if same_snapshot(a, b):
        print("identical: the two graphs hold the same items and links")
        return 0
    ia, ib = _items_by_id(a), _items_by_id(b)
    only_a, only_b = sorted(set(ia) - set(ib)), sorted(set(ib) - set(ia))
    changed = sorted(k for k in set(ia) & set(ib) if ia[k] != ib[k])
    la = {json.dumps(x, sort_keys=True) for x in a["links"]}
    lb = {json.dumps(x, sort_keys=True) for x in b["links"]}
    n_items, n_links = len(only_a) + len(only_b) + len(changed), len(la ^ lb)
    print(f"different: {n_items} item(s) and {n_links} link(s) differ")
    lines = ([f"only in {args.dir1}: item {ia[k]['id']}" for k in only_a]
             + [f"only in {args.dir2}: item {ib[k]['id']}" for k in only_b]
             + [f"item {ia[k]['id']} differs" for k in changed]
             + [f"only in {args.dir1}: link {x}" for x in sorted(la - lb)]
             + [f"only in {args.dir2}: link {x}" for x in sorted(lb - la)])
    for line in lines[:10]:
        print(f"  {line}")
    if len(lines) > 10:
        print(f"  ... and {len(lines) - 10} more")
    return 1


# ---- may and who-may ------------------------------------------------------------------

_VERB_ORDER = {"add": 0, "edit": 1, "remove": 2, "link": 3, "unlink": 4}


def _read_permissions(args, query: str, reader, key: str) -> dict:
    """Run one permission-layer reader, `reader(conn, key, kinds)` with the copy's kinds, on a
    read-only connection to the copy's graph."""
    import relate
    copy = Copy.open(args.dir)
    if args.show_query:
        print(query)
    try:
        conn = relate.connect(str(copy.graph_dir), read_only=True)
    except Exception as e:
        raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                       "is something else using it?") from None
    try:
        return reader(conn, key, copy.kinds)
    except Exception as e:
        raise CliError(f"cannot read the permissions in the graph of {copy.name} "
                       f"({type(e).__name__}); is something else using it?") from None
    finally:
        conn.close()


def cmd_may(args) -> int:
    answer = _read_permissions(args, permissions.WHAT_MAY_CHANGE,
                               lambda conn, helper, kinds: permissions.read_what_may_change(
                                   conn, helper), args.helper)
    if answer["slip_version"] is None or not answer["lines"]:
        print(f"{answer['note']}.")
        return 0
    print(f"{args.helper} (slip version {answer['slip_version']}) may:")
    for line in sorted(answer["lines"], key=lambda ln: (_VERB_ORDER.get(ln["verb"], 9), ln["text"])):
        print(f"  {permissions.describe_line(line)}")
    return 0


def cmd_who_may(args) -> int:
    answer = _read_permissions(args, permissions.WHO_MAY_CHANGE,
                               permissions.read_who_may_change, args.item_id)
    if answer["kind"] is None or answer["kind"] not in Copy.open(args.dir).kinds.fields:
        raise CliError(f"no item {args.item_id} that helpers can change in this copy")
    title = f', "{answer["title"]}"' if answer["title"] else ""
    print(f"{args.item_id} ({answer['kind']}{title})")
    by_helper: dict[str, list[dict]] = {}
    for g in answer["grants"]:
        by_helper.setdefault(g["helper"], []).append(g)
    removers = []
    for helper, grants in sorted(by_helper.items()):
        print(f"{helper} (slip version {grants[0]['slip_version']}) may:")
        for g in sorted(grants, key=lambda g: (_VERB_ORDER.get(g["verb"], 9), g["text"])):
            print(f"  {permissions.describe_line(g)}")
            if g["verb"] == "remove":
                removers.append(helper)
    if not by_helper:
        print("No helper may change it.")
    print(f"Helpers that may remove it: {', '.join(removers)}." if removers
          else "No helper may remove it.")
    return 0


def _when(at) -> str:
    return at or "an unknown time"


def _taken_by(c: dict, short: bool = False) -> str:
    """Who took the work, by the agent's name, as the log records it; the helper identity a record
    was written through is not an agent and is said as that."""
    from .demostate import NOT_READ
    if c["who"]:
        name = c.get("agent_name") or NOT_READ
        return name if short else f"taken by {name}"
    return (f"no agent recorded as taking it, record written through {c['recorded_through']}, this copy's "
            "helper identity")


def _change_line(c: dict) -> str:
    from .demostate import NOT_READ
    kind = c["kind"]
    if kind == "new work":
        what = (f"new work {(c.get('work_title') or NOT_READ)!r} for {c['part']['title']!r}, "
                + _taken_by(c))
    elif kind == "new file":
        what = (f"file {c.get('file') or NOT_READ} touched for the first time by "
                f"{(c.get('work_title') or NOT_READ)!r} ({_taken_by(c, short=True)})")
    elif kind == "part dropped":
        under = (f", because it was nested under {c['cut_part']['title']!r}, which the version drops"
                 if c["nested"] else "")
        what = f"{c['who']} signed {c['version']}, which drops {c['part']['title']!r}{under}"
    elif kind == "part added":
        what = (f"{c['who']} signed {c['version']}, which adds {c['part']['title']!r} under "
                f"{c['parent']['title']!r}")
    elif kind == "need added":
        what = (f"{c['who']} signed {c['version']}, which makes {c['part']['title']!r} need "
                f"{c['needed']['title']!r}")
    elif kind == "file changed on this laptop":
        return (f"file {c['file']} was changed in {c['folder']} at {_when(c['at'])}, after the run at "
                f"{_when(c['run_at'])} [{c['source']}]")
    else:
        what = c["what"]
    return f"{what}, at {_when(c['at'])} [{c['source']}]"


def _reason_line(r: dict) -> str:
    cut = r["cut_part"]
    v = r["version"]
    by = f" by {v['signer']} at {_when(v['at'])} (version {v['id']})" if v else ""
    if cut is None:
        gone = f"{r['culprit']['title']!r} is no longer in the current version"
    elif r["nested"]:
        gone = (f"{r['culprit']['title']!r} was nested under {cut['title']!r}, which was cut{by}"
                if v else f"{r['culprit']['title']!r} is nested under {cut['title']!r}, which the cut drops")
    else:
        gone = f"{cut['title']!r} was cut{by}" if v else f"{cut['title']!r} is dropped by the cut"
    inside = r.get("within")
    holder = (f"{inside['title']!r}, nested under the step's part {r['part']['title']!r}," if inside
              else f"{r['part']['title']!r}")
    if r["needed"] is None:
        return (f"a part nested under the step's part {r['part']['title']!r}, {inside['title']!r}: {gone}" if inside
                else f"a part of the step, {r['part']['title']!r}: {gone}")
    via = "".join(f" (through {v['title']!r})" for v in r["via"])
    return f"{holder} needs {r['needed']['title']!r}{via}: {gone}"


def _dropped_line(d: dict) -> str:
    part, cut = d["part"]["title"], d["cut_part"]["title"] if d["cut_part"] else "?"
    if d["nested"]:
        return f"{part!r} is nested under {cut!r}, which the cut drops ({d['how']})"
    return f"{part!r} is dropped by the cut ({d['how']})"


def cmd_demo(args) -> int:
    """Read-only: reads the graph through an embedded read-only connection (a frozen view as of the
    moment it opens, which Relate allows while `up` holds the store) and the change log from the
    copy folder; takes no lock."""
    from . import demostate
    copy = Copy.open(args.dir)
    if not all(k in copy.kinds.fields for k in ("Demo", "DemoStep", "Run")):
        raise CliError(f"{copy.name} is not a team copy: its kinds have no Demo, so it has no demo to "
                       "check (make the copy again with kinds/team.toml)")
    if args.project is not None and not Path(args.project).is_dir():
        raise CliError(f"the project folder {args.project} is not a folder")
    import relate
    from . import switches
    tests = switches.is_on("demo_tests", copy.root)
    conn = _open_read_only(copy)
    try:
        try:
            both = demostate.demo_and_cut(demostate.Reader(conn), copy.changes_path, idea=args.idea,
                                          now=demostate.utcnow(), project=args.project, cut=args.cut or (),
                                          tests=tests)
        except demostate.DemoStateError as e:
            raise CliError(str(e)) from None
        except (RecordError, OSError, UnicodeError) as e:
            raise CliError(f"cannot read the change log of {copy.name}: "
                           f"{e.strerror or e if isinstance(e, OSError) else e}") from None
        except relate.Error as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                           "is something else using it?") from None
        except Exception as e:  # a bug in the read, not something the user can fix: show it as one
            raise CliError(f"the demo read failed on a bug, not on the copy ({type(e).__name__}: {e})") from None
    finally:
        conn.close()
    state, cut = both["state"], both["cut"]
    d = state["demo"]
    print(f"Demo for {state['idea']['title']!r} ({d['id']}, signed by {d['signer']} at {_when(d['at'])})")
    print(state["deadline"]["line"])
    broken = sum(1 for s in state["steps"] if s["state"] == demostate.BROKEN)
    failed = sum(1 for s in state["steps"] if s["state"] == demostate.TEST_FAILED)
    print(f"{len(state['steps'])} steps" + (f", {broken} broken by a cut, shown first" if broken else "")
          + (f", {failed} broken by a failed test" if failed else "") + ":")
    for s in state["steps"]:
        print(f"{s['number']}. {s['text']}  [{s['state']}]")
        print("   parts: " + (", ".join(f"{p['title']} ({p['id']})" for p in s["parts"]) or "none"))
        if s["state"] == demostate.BROKEN:
            for r in s["reasons"]:
                print(f"   broken: {_reason_line(r)}")
        elif s["run"]:
            print(f"   last run: {s['run']['who']} at {_when(s['run']['at'])}"
                  + (f", and {s['worked_means']}" if s["state"] == demostate.WORKED else ""))
        for c in s["changes"]:
            print(f"   changed since the run: {_change_line(c)}")
        for path in s["files_missing"]:
            print(f"   not on this laptop (not checked): {path}")
        if tests:
            for line in demostate.test_lines(s):
                print(f"   {line}")
    print(state["files"]["line"])
    if tests:
        print(state["tests"]["line"])
    print("What this cannot see:")
    for line in state["cannot_see"] + (state["tests"]["cannot_see"] if tests else []):
        print(f"  {line}")
    if cut is not None:
        print("A draft that cuts " + ", ".join(repr(p["title"]) for p in cut["cut"]) + ":")
        for b in cut["breaks"]:
            print(f"  would break step {b['number']}, {b['text']}")
            for r in b["reasons"]:
                print(f"    {_reason_line(r)}")
        for b in cut["run_again"]:
            print(f"  would send step {b['number']}, {b['text']}, to run it again, without breaking it")
            for d in b["dropped"]:
                print(f"    {_dropped_line(d)}")
        for b in cut["already_broken"]:
            print(f"  step {b['number']}, {b['text']}: already broken, not by this cut")
        if not cut["breaks"]:
            print("  it would break no step that works now")
    if args.show_query:
        print("Cypher of each graph read (a read with the same parameters runs once; the one-link reads run again on what they just found):")
        for q in (cut or state)["queries"]:
            print(f"-- {q['name']} (ran {q['times']} {'time' if q['times'] == 1 else 'times'})")
            print(q["cypher"])
        print(f"Graph reads run in all: {state['reads']}.")
        print("Other sources, not read from the graph: " + "; ".join(state["other_sources"]) + ".")
    return 0


def cmd_event(args) -> int:
    """Read-only, as `demo` is: an embedded read-only connection and the copy's change log; takes no
    lock, so it works while `up` runs. Prints what `GET /api/event` answers, with `--show-query` the
    Cypher of each read."""
    from . import eventstate, demostate, switches
    copy = Copy.open(args.dir)
    if "Event" not in copy.kinds.fields:
        print(f"No event is signed: {copy.name}'s kinds have no Event, so it cannot hold one.")
        return 0
    import relate
    conn = _open_read_only(copy)
    try:
        try:
            state = eventstate.event_state(demostate.Reader(conn), copy.changes_path, idea=args.idea,
                                           now=demostate.utcnow(),
                                           tests=switches.is_on("demo_tests", copy.root))
        except demostate.DemoStateError as e:
            raise CliError(str(e)) from None
        except (RecordError, OSError, UnicodeError) as e:
            raise CliError(f"cannot read the change log of {copy.name}: "
                           f"{e.strerror or e if isinstance(e, OSError) else e}") from None
        except relate.Error as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                           "is something else using it?") from None
        except Exception as e:  # a bug in the read, not something the user can fix: show it as one
            raise CliError(f"the event read failed on a bug, not on the copy ({type(e).__name__}: {e})") from None
    finally:
        conn.close()
    ev = state["event"]
    if ev is None:
        print("No event is signed.")
    else:
        print(f"{ev['name']} ({ev['id']}, signed by {ev['signed_by']} at {_when(ev['at'])})")
        print(state["clock"]["line"])
        print(f"Scoring lines ({len(state['lines'])}):")
        for ln in state["lines"]:
            by = ", ".join(f"{p['title']} ({p['id']})" for p in ln["answered_by"])
            print(f"  {ln['points']} points, {ln['name']}: " + (by if by else eventstate.NOTHING_ANSWERS))
            for n in ln["not_counting"]:
                print(f"    does not count: {n['title']} ({n['id']}): {n['why']}")
        print(f"Required items ({len(state['items'])}):")
        for it in state["items"]:
            by = ", ".join(f"step {s['title']!r} ({s['id']}) [{s['state'] or 'no demo state'}]"
                           for s in it["shown_by"])
            print(f"  {it['words']}: " + (by if by else eventstate.NOTHING_SHOWS))
            for n in it["not_counting"]:
                print(f"    does not count: step {n['title']!r} ({n['id']}): {n['why']}")
    if args.show_query:
        print("Cypher of each graph read (a read with the same parameters runs once):")
        for q in state["queries"]:
            print(f"-- {q['what']} (ran {q['times']} {'time' if q['times'] == 1 else 'times'})")
            print(q["cypher"])
        print(f"Graph reads run in all: {state['reads']}.")
        print("Other sources, not read from the graph: " + "; ".join(state["other_sources"]) + ".")
    return 0


def cmd_research(args) -> int:
    """Read-only, as `event` is: an embedded read-only connection, no lock, so it works while `up`
    runs. Prints what `GET /api/research` answers, with `--show-query` the Cypher of each read."""
    from . import demostate, researchstate
    from . import research as research_mod
    copy = Copy.open(args.dir)
    if not researchstate.kinds_have_notes(copy.kinds):
        print(f"No research notes: {copy.name}'s kinds have no ResearchNote, so it cannot hold one; "
              "take the newer kinds file.")
        return 0
    import relate
    conn = _open_read_only(copy)
    try:
        try:
            reader = demostate.Reader(conn)
            notes = researchstate.read_notes(reader, copy.kinds)["notes"]
            card = researchstate.read_scorecard(reader, copy.kinds, notes)
        except relate.Error as e:
            raise CliError(f"cannot read the graph of {copy.name} ({type(e).__name__}); "
                           "is something else using it?") from None
    finally:
        conn.close()
    for n in notes:
        n["saved"] = researchstate.page_saved(copy.root, n["sha256"])
    if card["lines"]:
        print("How would we score right now? (a line the team judges shows the team's answer, never a score)")
        print("\n".join("  " + l for l in researchstate.scorecard_lines(card)))
    local = research_mod.local_notes(copy.root)
    for n in local:
        print(f'"{n["title"]}" ({n["id"]})\n  kept on this laptop only: names people, not shared with the team')
    if not notes and not local:
        print("No research notes yet.")
    for n in notes:
        print("\n".join(researchstate.note_lines(n)))
    if args.show_query:
        print("Cypher of each graph read:")
        for q in researchstate.QUERIES:
            print(f"-- {q['name']}")
            print(q["cypher"])
        print("Not read from the graph: whether a page is saved on this laptop (the sources/ folder).")
    return 0


def cmd_crew(args) -> int:
    """The research crew (docs/crew.md): `crew DIR`, `crew DIR --stop`, `crew DIR --status`."""
    from . import crew
    try:
        return crew.run(args)
    except crew.CrewError as e:
        raise CliError(str(e)) from None


# ---- demo-setup -----------------------------------------------------------------------

def _slip_text_with_key(src: Path, helper_pub: Path, copy_name: str) -> str:
    try:
        text = src.read_text(encoding="utf-8")
    except OSError as e:
        raise CliError(f"cannot read demo slip {src}: {e.strerror}") from None
    key_line = f'key = "{helper_pub.read_text().strip()}"\ncopy = "{copy_name}"\n'
    head, sep, rest = text.partition("\nversion = ")
    version_line, nl, tail = rest.partition("\n")
    return f"{head}{sep}{version_line}\n{key_line}{tail}"


def cmd_demo_setup(args) -> int:
    root = Path(args.dir)
    if root.exists():
        raise CliError(f"{root} already exists; pick a folder that does not exist yet")
    key_path = Path(args.key) if args.key else default_key_path()
    if key_path.exists():
        private = _load_owner_key(key_path)
        print(f"using the owner key at {key_path}", file=sys.stderr)
    else:
        _make_owner_key(key_path)
        private = _load_owner_key(key_path)
        print(f"made an owner key at {key_path} with no passphrase (demo only)", file=sys.stderr)
    public = private.public_key()
    copy_dirs = {"laptop": root / "laptop", "cloud": root / "cloud"}
    own_helper = {"laptop": "laptop-helper", "cloud": "cloud-helper"}
    helper_copy = {helper: name for name, helper in own_helper.items()}
    shared = root / "shared"
    try:
        root.mkdir(parents=True)
        shared.mkdir()
        with tempfile.TemporaryDirectory(prefix="demo-slips-") as tmp:
            tmp_dir = Path(tmp)
            pub_path = tmp_dir / "owner.pub"
            keys.save_public_key(public, pub_path)
            copies = {}
            helper_pubs = {}
            for name, d in copy_dirs.items():
                copy_mod.init_copy(d, name, pub_path)
                copies[name] = Copy.open(d)
                helper = own_helper[name]
                helper_pub = tmp_dir / f"{helper}.pub"
                keys.save_public_key(copy_mod.create_helper_key(copies[name], helper),
                                     helper_pub)
                helper_pubs[helper] = helper_pub
            for helper in DEMO_HELPERS:
                src = DEMO_SLIPS / f"{helper}.toml"
                dest = tmp_dir / src.name
                dest.write_text(_slip_text_with_key(src, helper_pubs[helper], helper_copy[helper]),
                                encoding="utf-8", newline="\n")
                slips.sign_slip(dest, private)
                for copy in copies.values():
                    copy_mod.install_slip(copy, dest.read_bytes(),
                                          Path(str(dest) + ".sig").read_text(encoding="utf-8"))
        _seed_through_sync(copy_dirs, shared)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)  # only the folder this command just made
        raise
    print(f"demo ready at {root}: copies laptop and cloud, shared folder {shared}")
    print(f"owner key id: {keys.key_id(public)}")
    return 0


def _seed_through_sync(copy_dirs: dict, shared: Path) -> None:
    """Laptop writes its entries and both copies swap, then the cloud writes its own and
    they swap again. Every write must be accepted, every arrival received, and the two
    graphs must end up equal."""
    entries = demo_seed.seed_actions()

    def swap(gk):
        for o in sync_mod.sync(gk, shared):
            if o.outcome not in ("received", "skipped"):
                raise CliError(f"demo data sync step failed on {gk.copy.name}: "
                               f"{o.outcome}: {o.headline}: {o.reason}")

    def write(gk, helper):
        for who, action in entries:
            if who != helper:
                continue
            out = gk.submit(who, actions.to_dict(action))
            if out.outcome != "accepted":
                raise CliError(f"demo data step failed for {who}: "
                               f"{out.outcome}: {out.headline}: {out.reason}")

    with Gatekeeper.open(copy_dirs["laptop"]) as laptop, \
            Gatekeeper.open(copy_dirs["cloud"]) as cloud:
        for gk in (laptop, cloud):
            if gk.slip_errors:
                raise CliError(f"demo slips did not load on {gk.copy.name}: {gk.slip_errors[0]}")
        write(laptop, "laptop-helper")
        swap(laptop)
        swap(cloud)
        write(cloud, "cloud-helper")
        swap(cloud)
        swap(laptop)
        if not same_snapshot(laptop.snapshot(), cloud.snapshot()):
            raise CliError("the laptop and cloud demo copies do not match after syncing")


# ---- change-draft ---------------------------------------------------------------------

def _preview_lines(result: dict, version: str) -> list[str]:
    """The sorting `what_if` gives for a draft, as plain lines that say how much they cover."""
    cov = result["coverage"]
    lines = [f"preview, nothing saved: {cov['sorted']} of {cov['with_work']} helpers with work "
             f"sorted for a draft that replaces {version}"]
    for a in result["agents"]:
        lines.append(f"  {a['name']}: {a['answer'] or 'no answer'}")
    return lines


def _preview_on_a_scratch_copy(copy: Copy, version: str, sentence: str, goes: list[str]) -> dict:
    """`sorting.what_if` on a scratch copy of the graph folder, so the real graph is never
    opened for writing; an ended listing is left out as it is for every later change."""
    from . import endings, sorting
    with tempfile.TemporaryDirectory(prefix="change-preview-") as tmp:
        scratch = Path(tmp) / "graph"
        shutil.copytree(copy.graph_dir, scratch)
        with Store.open(scratch, copy.kinds) as store:
            res = sorting.what_if(store.connection, version, sentence, goes)
            return endings.leave_out_ended(store.connection, res, copy.changes_path, signed=False)


def cmd_change_draft(args) -> int:
    import relate
    copy = Copy.open(args.dir)
    try:
        changes.require_kinds(copy.kinds)
        if not HELPER_NAME.fullmatch(args.person):
            raise CliError(f"bad person name {args.person!r}")
        if args.replaces and args.idea_title:
            raise CliError("an idea's first version replaces nothing: give --idea-title or "
                           "--replaces, not both")
        if not args.replaces and not args.idea_title and not args.idea:
            raise CliError("give --idea-title (a new idea's first version) or --replaces")
        conn = relate.connect(str(copy.graph_dir), read_only=True)
        try:
            store = Store(conn, copy.kinds)
            idea = args.idea
            if not idea:
                if args.replaces:
                    rows = conn.execute("MATCH (:Version {id: $v})-[:OF]->(i:Idea) "
                                        "RETURN i.id AS id", {"v": args.replaces}).fetchall()
                    if len(rows) != 1:
                        raise CliError(f"there is no version {args.replaces} here to replace")
                    idea = rows[0]["id"]
                else:
                    idea = actions.new_item_id("Idea", copy.name)
            version = actions.new_item_id("Version", copy.name)
            goes = list(args.goes or [])
            stays = ([c for c in store.top_choices(args.replaces) if c not in goes]
                     if args.replaces else [])
            adds = [(actions.new_item_id("Choice", copy.name), version, t)
                    for t in args.add or []]
            adds += [(actions.new_item_id("Choice", copy.name), parent, t)
                     for parent, t in args.add_under or []]
            notes = [(i, t) for i, (_, t) in zip(
                changes.name_parts([p for p, _ in args.part_note or []], adds),
                args.part_note or [])]
            drops = [(i, r, w) for i, (_, r, w) in zip(
                changes.name_parts([d[0] for d in args.drop_reason or []], adds),
                args.drop_reason or [])]
            text = changes.build_statement(
                args.person, copy.name, version, idea, args.sentence, args.reason,
                args.replaces or "", stays, goes, adds, args.idea_title or None,
                args.product, notes, drops, based_on=sorted(args.based_on or []))
            st = changes.parse_statement(text)
            changes.require_fields(st, copy.kinds)
            changes.check_facts(st, store.change_facts(st), copy.name)
            if (big := changes.size_problem(text, args.person, copy.name)) is not None:
                raise CliError(big)
        finally:
            conn.close()
    except actions.InvalidAction as e:
        raise CliError(str(e)) from None
    drafts = copy.root / "drafts"
    drafts.mkdir(exist_ok=True)
    path = drafts / f"{version}.json"
    with open(path, "x", encoding="utf-8") as f:
        f.write(json.dumps({"statement": text}, indent=2) + "\n")
    print(f"unsigned draft written to {path}")
    print("the exact text a person signs with a passkey:")
    print(text)
    if not st.replaces:
        print("no preview: an idea's first version replaces nothing to compare with")
        return 0
    try:
        result = _preview_on_a_scratch_copy(copy, st.replaces, st.sentence, list(st.goes))
    except (ValueError, ImportError, OSError) as e:
        print(f"no preview: {e}")
        return 0
    for line in _preview_lines(result, st.replaces):
        print(line)
    return 0


def cmd_list_helper(args) -> int:
    """A person lists an AI helper whose program has no hooks (`docs/listed-helpers.md`): the statement is
    made, checked against this copy's graph with every check the copy makes when it is signed, and saved
    unsigned in DIR/drafts/. Nothing signs at the command line."""
    import relate
    from . import demo, event
    copy = Copy.open(args.dir)
    if not HELPER_NAME.fullmatch(args.person):
        raise CliError(f"bad person name {args.person!r}")
    try:
        agent, work = event.new_agent_id(copy.name), actions.new_item_id("Work", copy.name)
        text = event.build_listing(args.person, copy.name, agent, args.name, args.program, work,
                                   args.task, args.part)
        st = event.parse_listing(text)
        event.require_kinds(copy.kinds, st)
        conn = relate.connect(str(copy.graph_dir), read_only=True)
        try:
            store = Store(conn, copy.kinds)
            demo.check_facts(st, store.demo_facts(st), copy.name)
        finally:
            conn.close()
        if (big := changes.size_problem(text, args.person, copy.name, "person_statement")) is not None:
            raise CliError(big)
    except (demo.DemoError, actions.InvalidAction) as e:
        raise CliError(str(e)) from None
    drafts = copy.root / "drafts"
    drafts.mkdir(exist_ok=True)
    path = drafts / f"{agent}.json"
    with open(path, "x", encoding="utf-8") as f:
        f.write(json.dumps({"statement": text}, indent=2) + "\n")
    print(f"unsigned draft written to {path}")
    print(f"{args.person} lists {args.name} ({args.program}) with the task {args.task!r} under part {args.part}.")
    print("the exact text a person signs with a passkey or a GitHub key:")
    print(text)
    print(f"sign it as draft {agent} (POST /api/drafts/{agent}/challenge, then /sign); nothing signs at the command line")
    return 0


class _DropReason(argparse.Action):
    """`--drop-reason PART REASON`: kept as `[part, reason, ""]`; `--words` fills the last."""

    def __call__(self, parser, namespace, values, option_string=None):
        got = list(getattr(namespace, self.dest, None) or [])
        got.append([values[0], values[1], ""])
        namespace._words_set = False
        setattr(namespace, self.dest, got)


class _Words(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        got = getattr(namespace, self.dest, None)
        if not got:
            parser.error("--words follows a --drop-reason, which it belongs to")
        if getattr(namespace, "_words_set", False):
            parser.error("--words is given twice for one --drop-reason")
        namespace._words_set = True
        got[-1][2] = values


# ---- argument parsing -----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m gatekeeper",
        description=f"{PRODUCT_NAME}: the shared project memory. "  # stand-in words (picks page)
                    "Helpers never write to the memory; they ask All-Nighter.")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help_text):
        sp = sub.add_parser(name, help=help_text, description=help_text)
        sp.set_defaults(fn=fn)
        return sp

    sp = add("owner-init", cmd_owner_init,
             f"make the owner's key pair (default ~/.config/{PRODUCT_NAME}/owner.key)")
    sp.add_argument("--key", help="where to write the private key; the public key goes "
                                  "beside it as owner.pub")
    sp.add_argument("--no-passphrase", action="store_true",
                    help="keep the private key unencrypted (tests and the demo only)")

    sp = add("copy-init", cmd_copy_init, "make a new copy folder")
    sp.add_argument("dir")
    sp.add_argument("--name", required=True)
    sp.add_argument("--owner-pub", required=True, help="path to the owner's public key")
    sp.add_argument("--kinds", metavar="PATH",
                    help="the kinds file this copy checks by (default kinds/shop.toml)")

    sp = add("slip-sign", cmd_slip_sign, "the owner signs slips, writing FILE.sig beside each")
    sp.add_argument("files", nargs="+", metavar="FILE")
    sp.add_argument("--key", help="the owner's private key (default as owner-init)")
    sp.add_argument("--kinds", metavar="PATH",
                    help="the kinds file the slips are written for (default kinds/shop.toml)")

    sp = add("person-slip", cmd_person_slip,
             "admit a person: make their carrier key in the copy and write their unsigned slip")
    sp.add_argument("dir")
    sp.add_argument("name", metavar="NAME", help="the person's name, such as jonathan")
    sp.add_argument("--passkey", metavar="B64URL",
                    help="the passkey's public key (SubjectPublicKeyInfo DER, base64url); write "
                         "it as --passkey=VALUE, since base64url can start with '-'")
    sp.add_argument("--credential", metavar="B64URL",
                    help="the passkey's credential id (base64url); write it as "
                         "--credential=VALUE, since an id can start with '-'")
    sp.add_argument("--origin", metavar="ORIGIN",
                    help="the page origin the person signs from, such as http://localhost:8765")
    sp.add_argument("--from", dest="from_file", metavar="FILE",
                    help="a JSON file holding passkey, credential and origin (the page writes "
                         "one at admission), instead of the three options")
    sp.add_argument("--github", metavar="LOGIN",
                    help="admit the person by their GitHub login: reads the Relate keys their "
                         "app registered there (instead of the passkey options); a person who "
                         "already has a carrier key in the copy gets the next version")
    sp.add_argument("--key-fingerprint", metavar="FP",
                    help="with --github: the key whose fingerprint this is, in place of the "
                         "newest one made in the last 30 minutes")
    sp.add_argument("--repo", metavar="OWNER/REPO",
                    help="with --github: the project's GitHub repo, to warn if the login cannot "
                         "reach it (checked only when given)")
    sp.add_argument("out", metavar="OUT", help="where to write the unsigned slip")

    sp = add("slip-install", cmd_slip_install, "install signed slips (FILE and FILE.sig) in a copy")
    sp.add_argument("dir")
    sp.add_argument("files", nargs="+", metavar="FILE")

    sp = add("serve", cmd_serve,
             "run All-Nighter on a copy: one JSON request per stdin line, "
             "one outcome per stdout line")
    sp.add_argument("dir")
    sp.add_argument("--helper", required=True,
                    help="who is asking; set by whoever starts the channel, never by a request")

    sp = add("up", cmd_up,
             "keep All-Nighter running on a copy: syncs on a timer and answers a local socket")  # stand-in words (picks page)
    sp.add_argument("dir")
    sp.add_argument("--shared", required=True, help="the shared folder")
    sp.add_argument("--helper", required=True,
                    help="this laptop's one helper identity; every helper request on the "
                         "socket is signed as it")
    sp.add_argument("--every", type=float, default=5.0, metavar="SECONDS",
                    help="seconds between syncs (default 5)")
    sp.add_argument("--project", metavar="FOLDER",
                    help="the team's project folder on this laptop: with the switch demo_tests on, a demo step's "
                         "test (the checkout's demo-tests/tests.toml) is run again after a change under it; with the switch "
                         "room on, it is where the room reading looks for Claude Code's transcripts")
    sp.add_argument("--push-marker", metavar="FILE",
                    help="git mode only, given by `start` and `join`: a file outside the shared folder that `up` writes after an "
                         "accepted person's change has been shared, so the bridge pushes at once")

    sp = add("rebuild", cmd_rebuild, "rebuild a copy's graph from its change log")
    sp.add_argument("dir")

    sp = add("status", cmd_status, "show a copy's name, items, links, slips and refusals")
    sp.add_argument("dir")

    sp = add("tampered-serve", cmd_tampered_serve,
             "DEMO ONLY: like serve, but All-Nighter skips the slip check (it still signs)")
    sp.add_argument("dir")
    sp.add_argument("--helper", required=True)

    sp = add("sync", cmd_sync,
             "swap records with other copies through a shared folder")
    sp.add_argument("dir")
    sp.add_argument("--shared", required=True, help="the shared folder")

    sp = add("labels", cmd_labels,
             "when each piece of work was built against a signed version (reads the change log)")
    sp.add_argument("dir")
    sp.add_argument("version", metavar="VERSION")

    sp = add("why", cmd_why,
             "why a record was refused on arrival (without an id: list the refusals)")
    sp.add_argument("dir")
    sp.add_argument("refusal_id", nargs="?")
    sp.add_argument("--show-query", action="store_true", help="also print the Cypher query")

    sp = add("clashes", cmd_clashes,
             "list the clashes waiting for the owner (--all: settled ones too)")
    sp.add_argument("dir")
    sp.add_argument("--all", action="store_true", help="include settled clashes")

    sp = add("clash", cmd_clash, "explain one clash: the item, field, both values, who won")
    sp.add_argument("dir")
    sp.add_argument("clash_id", metavar="CLASH_ID")
    sp.add_argument("--show-query", action="store_true", help="also print the Cypher query")

    sp = add("settle", cmd_settle,
             "the owner settles a clash, keeping the value written on one copy")
    sp.add_argument("dir")
    sp.add_argument("clash_id", metavar="CLASH_ID")
    sp.add_argument("--pick", required=True, metavar="COPY",
                    help="the copy whose value wins")
    sp.add_argument("--key", help="the owner's private key (default as owner-init)")

    sp = add("kinds-upgrade", cmd_kinds_upgrade,
             "the owner puts a newer kinds file in force, if it only adds to the kinds in force")
    sp.add_argument("dir")
    sp.add_argument("--kinds", required=True, metavar="PATH", help="the newer kinds file")
    sp.add_argument("--key", help="the owner's private key (default as owner-init)")

    sp = add("compare", cmd_compare,
             "are two copies' graphs identical? (exit 0 if so, 1 if not)")
    sp.add_argument("dir1", metavar="DIR1")
    sp.add_argument("dir2", metavar="DIR2")

    sp = add("may", cmd_may, "what may this helper change? (from the permissions in the graph)")
    sp.add_argument("dir")
    sp.add_argument("helper")
    sp.add_argument("--show-query", action="store_true", help="also print the Cypher query")

    sp = add("who-may", cmd_who_may,
             "who may change this item? (from the permissions in the graph)")
    sp.add_argument("dir")
    sp.add_argument("item_id", metavar="ITEM_ID")
    sp.add_argument("--show-query", action="store_true", help="also print the Cypher query")

    sp = add("change-draft", cmd_change_draft,
             "write an unsigned change to DIR/drafts/ and show its text and the preview")
    sp.add_argument("dir")
    sp.add_argument("--person", required=True, metavar="NAME", help="who will sign it")
    sp.add_argument("--idea", metavar="ID", help="the idea the version is of")
    sp.add_argument("--idea-title", metavar="TITLE",
                    help="a new idea's title: this is its first version")
    sp.add_argument("--replaces", metavar="VERSION_ID", help="the version this one replaces")
    sp.add_argument("--sentence", required=True)
    sp.add_argument("--reason", required=True)
    sp.add_argument("--goes", action="append", metavar="PART_ID",
                    help="a part of the replaced version that is dropped (every other part is kept)")
    sp.add_argument("--add", action="append", metavar="TITLE",
                    help="a new part of the new version")
    sp.add_argument("--add-under", action="append", nargs=2, metavar=("PARENT_ID", "TITLE"),
                    help="a new part under a part that is kept")
    sp.add_argument("--product", metavar="TEXT",
                    help="what the product is as of this change (signed with the change)")
    sp.add_argument("--part-note", action="append", nargs=2, metavar=("PART", "TEXT"),
                    help="a short description of a part of this version; PART is its id, or "
                         "the title of a part added in this draft")
    sp.add_argument("--drop-reason", nargs=2, metavar=("PART", "REASON"), action=_DropReason,
                    help="why a part this change drops is dropped; PART as for --part-note; "
                         "follow it with --words to give the team's words it came from")
    sp.add_argument("--words", metavar="TEXT", action=_Words, dest="drop_reason",
                    help="the team's words behind the --drop-reason just before it")
    sp.add_argument("--based-on", action="append", metavar="NOTE_ID",
                    help="a research note this change cites (repeat for more; at most 20)")

    sp = add("list-helper", cmd_list_helper,
             "list an AI helper whose program has no hooks: write its unsigned listing to DIR/drafts/ and show its text")
    sp.add_argument("dir")
    sp.add_argument("--person", required=True, metavar="NAME", help="who will sign it")
    sp.add_argument("--name", required=True, help="the helper's name: one word of lowercase letters, digits and hyphens")
    sp.add_argument("--program", required=True, help="its program, as the hooks name one (opencode, not claude-code or codex)")
    sp.add_argument("--task", required=True, metavar="TITLE", help="the one task it is listed with")
    sp.add_argument("--part", required=True, metavar="PART_ID", help="the part the task serves; it must be in the current version")

    sp = add("demo", cmd_demo,
             "can we demo right now? each step's state, what changed since its run, what a cut breaks")
    sp.add_argument("dir")
    sp.add_argument("--idea", metavar="ID", help="the idea (not needed when the copy has only one)")
    sp.add_argument("--cut", action="extend", nargs="+", metavar="PART",
                    help="part ids or titles a draft would drop: which steps that would break")
    sp.add_argument("--project", metavar="FOLDER",
                    help="the repo's main working folder: also compare recorded files' modification times")
    sp.add_argument("--show-query", action="store_true",
                    help="also print the Cypher of each graph read and name the other sources")

    sp = add("event", cmd_event,
             "the event's deadline, which scoring lines something answers and which required items a step shows")
    sp.add_argument("dir")
    sp.add_argument("--idea", metavar="ID", help="the idea (not needed when the copy has only one)")
    sp.add_argument("--show-query", action="store_true",
                    help="also print the Cypher of each graph read and name the other sources")

    sp = add("research", cmd_research,
             "the research notes: who added each, what it supports or contradicts, which changes cite it")
    sp.add_argument("dir")
    sp.add_argument("--show-query", action="store_true", help="also print the Cypher of each graph read")

    sp = add("crew", cmd_crew,
             "AI helpers research and challenge the idea on their own, stop at set limits and write a report")
    from . import crew
    crew.add_arguments(sp)

    sp = add("demo-setup", cmd_demo_setup,
             "make the two-copy demo (laptop, cloud, shared); makes an owner key if there is none")
    sp.add_argument("dir", metavar="ROOT", help="a folder that does not exist yet")
    sp.add_argument("--key", help="owner private key to use or make (default as owner-init)")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:2] == ["demo", "test"]:   # `demo test DIR ...`: the demo tests (docs/demo-tests.md)
        from . import demotestscmd
        return demotestscmd.main(argv[2:])
    if argv[:1] == ["video"]:   # `video SUB DIR ...`: the demo video (docs/video.md)
        from .video import cmd as videocmd
        return videocmd.main(argv[1:])
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (CliError, CopyError, GatekeeperError, SlipError, githubkeys.GitHubError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""),
              file=sys.stderr)
        return 1
