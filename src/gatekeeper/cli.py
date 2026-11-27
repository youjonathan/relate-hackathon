"""The command-line tool: `python -m gatekeeper <command>`.

Exit 0 on success, 1 on a handled error (one plain line on stderr). Stdout of `serve`
carries only outcome lines; every status message goes to stderr.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from . import actions, copy as copy_mod, demo_seed, keys, slips
from .copy import Copy, CopyError
from .gatekeeper import UNFINISHED_LINE, Gatekeeper, GatekeeperError
from .records import RecordError, parse_entry
from .name import PRODUCT_NAME
from .slips import HELPER_NAME, SlipError

DEMO_SLIPS = Path(__file__).resolve().parents[2] / "demo" / "slips"
DEMO_HELPERS = ("laptop-helper", "cloud-helper")


class CliError(Exception):
    """A handled error: printed as one line, exit 1."""


def default_key_path() -> Path:
    return Path.home() / ".config" / PRODUCT_NAME / "owner.key"


# ---- owner keys -----------------------------------------------------------------------

def _make_owner_key(key_path: Path) -> tuple[Path, Path]:
    pub_path = key_path.parent / "owner.pub"
    if key_path.exists() or pub_path.exists():
        raise CliError(f"{key_path if key_path.exists() else pub_path} already exists; "
                       "not overwriting")
    folder = key_path.parent
    if not folder.exists():
        folder.mkdir(mode=0o700, parents=True)
        os.chmod(folder, 0o700)
    private, public = keys.generate_keypair()
    keys.save_private_key(private, key_path)
    keys.save_public_key(public, pub_path)
    return key_path, pub_path


def cmd_owner_init(args) -> int:
    key_path, pub_path = _make_owner_key(Path(args.key) if args.key else default_key_path())
    print(f"private key: {key_path}")
    print(f"public key:  {pub_path}")
    print(f"key id:      {keys.key_id(keys.load_public_key(pub_path))}")
    return 0


def _load_owner_key(path: Path):
    try:
        return keys.load_private_key(path)
    except Exception:
        raise CliError(f"cannot read an owner private key at {path}") from None


# ---- copies and slips -----------------------------------------------------------------

def cmd_copy_init(args) -> int:
    root = copy_mod.init_copy(args.dir, args.name, args.owner_pub)
    print(f"made copy {args.name} at {root}")
    return 0


def cmd_slip_sign(args) -> int:
    key_path = Path(args.key) if args.key else default_key_path()
    private = _load_owner_key(key_path)
    signer = keys.key_id(private.public_key())
    failed = False
    for f in args.files:
        try:
            slips.sign_slip(f, private)
        except SlipError as e:
            print(f"{f}: {e}", file=sys.stderr)
            failed = True
            continue
        print(f"{f} signed by {signer}")
    return 1 if failed else 0


def cmd_slip_install(args) -> int:
    copy = Copy.open(args.dir)
    failed = False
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
    return 1 if failed else 0


# ---- serve ----------------------------------------------------------------------------

def cmd_serve(args) -> int:
    if not HELPER_NAME.fullmatch(args.helper):
        raise CliError(f"bad helper name {args.helper!r}: like \"cloud-helper\"")
    with Gatekeeper.open(args.dir) as gk:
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
        return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except (OSError, UnicodeDecodeError):
        return []


def _graph_counts(graph_dir: Path) -> tuple[dict[str, int], int]:
    import relate
    conn = relate.connect(str(graph_dir), read_only=True)
    try:
        kinds = {}
        for row in conn.execute(
                "MATCH (n) RETURN labels(n)[0] AS kind, count(n) AS c").fetchall():
            kinds[row["kind"]] = row["c"]
        links = conn.execute("MATCH ()-[r]->() RETURN count(r) AS c").fetchall()[0]["c"]
    finally:
        conn.close()
    return kinds, links


def _read_log_summary(path: Path) -> tuple[dict[str, int], int, dict[str, int]]:
    """(entries by kind, last own seq, read positions by origin copy); shape only."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raw = ""
    if raw and not raw.endswith("\n"):
        raise CliError(f"the last line of {path.name} is not a finished log entry "
                       f"({UNFINISHED_LINE}); fix or restore the log")
    counts = {"own": 0, "received": 0, "refused": 0, "stale": 0}
    last, positions = 0, {}
    for number, line in enumerate(raw.splitlines(keepends=True), 1):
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
    try:
        kinds, links = _graph_counts(copy.graph_dir)
    except Exception as e:
        refusal_items = "unknown"
        print(f"items: cannot read the graph ({type(e).__name__})")
    else:
        refusal_items = kinds.get("Refusal", 0)
        total = sum(kinds.values())
        by_kind = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"
        print(f"items: {total} ({by_kind})")
        print(f"links: {links}")
    print(f"last change: {last}")
    print("log entries: " + ", ".join(f"{k} {n}" for k, n in counts.items()))
    print("read positions: " + (", ".join(f"{c} {n}" for c, n in sorted(positions.items()))
                                or "none"))
    print(f"refusal items: {refusal_items}")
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
    print(f"refusals: {len(_count_lines(copy.refusals_path))}")
    return 0


# ---- demo-setup -----------------------------------------------------------------------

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
        print(f"made an owner key at {key_path}", file=sys.stderr)
    public = private.public_key()
    try:
        with tempfile.TemporaryDirectory(prefix="demo-slips-") as tmp:
            tmp_dir = Path(tmp)
            pub_path = tmp_dir / "owner.pub"
            keys.save_public_key(public, pub_path)
            copy_mod.init_copy(root, args.name, pub_path)
            copy = Copy.open(root)
            for helper in DEMO_HELPERS:
                src = DEMO_SLIPS / f"{helper}.toml"
                dest = tmp_dir / src.name
                helper_pub = tmp_dir / f"{helper}.pub"
                keys.save_public_key(copy_mod.create_helper_key(copy, helper), helper_pub)
                key_line = f'key = "{helper_pub.read_text().strip()}"\n'
                try:
                    text = src.read_text(encoding="utf-8")
                except OSError as e:
                    raise CliError(f"cannot read demo slip {src}: {e.strerror}") from None
                head, sep, rest = text.partition("\nversion = ")
                version_line, nl, tail = rest.partition("\n")
                dest.write_text(f"{head}{sep}{version_line}\n{key_line}{tail}", encoding="utf-8")
                slips.sign_slip(dest, private)
                copy_mod.install_slip(copy, dest.read_bytes(),
                                      Path(str(dest) + ".sig").read_text(encoding="utf-8"))
        with Gatekeeper.open(root) as gk:
            if gk.slip_errors:
                raise CliError(f"demo slips did not load: {gk.slip_errors[0]}")
            for helper, action in demo_seed.seed_actions():
                out = gk.submit(helper, actions.to_dict(action))
                if out.outcome != "accepted":
                    raise CliError(f"demo data step failed for {helper}: "
                                   f"{out.outcome}: {out.headline}: {out.reason}")
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)  # only the folder this command just made
        raise
    print(f"demo copy {args.name} ready at {root}")
    print(f"owner key id: {keys.key_id(public)}")
    return 0


# ---- argument parsing -----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m gatekeeper",
        description=f"{PRODUCT_NAME}: the gatekeeper for a shared project memory. "
                    "Helpers never write to the memory; they ask the gatekeeper.")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, fn, help_text):
        sp = sub.add_parser(name, help=help_text, description=help_text)
        sp.set_defaults(fn=fn)
        return sp

    sp = add("owner-init", cmd_owner_init,
             f"make the owner's key pair (default ~/.config/{PRODUCT_NAME}/owner.key)")
    sp.add_argument("--key", help="where to write the private key; the public key goes "
                                  "beside it as owner.pub")

    sp = add("copy-init", cmd_copy_init, "make a new copy folder")
    sp.add_argument("dir")
    sp.add_argument("--name", required=True)
    sp.add_argument("--owner-pub", required=True, help="path to the owner's public key")

    sp = add("slip-sign", cmd_slip_sign, "the owner signs slips, writing FILE.sig beside each")
    sp.add_argument("files", nargs="+", metavar="FILE")
    sp.add_argument("--key", help="the owner's private key (default as owner-init)")

    sp = add("slip-install", cmd_slip_install, "install signed slips (FILE and FILE.sig) in a copy")
    sp.add_argument("dir")
    sp.add_argument("files", nargs="+", metavar="FILE")

    sp = add("serve", cmd_serve,
             "run the gatekeeper on a copy: one JSON request per stdin line, "
             "one outcome per stdout line")
    sp.add_argument("dir")
    sp.add_argument("--helper", required=True,
                    help="who is asking; set by whoever starts the channel, never by a request")

    sp = add("rebuild", cmd_rebuild, "rebuild a copy's graph from its change log")
    sp.add_argument("dir")

    sp = add("status", cmd_status, "show a copy's name, items, links, slips and refusals")
    sp.add_argument("dir")

    sp = add("demo-setup", cmd_demo_setup,
             "make a ready-to-run demo copy (makes an owner key if there is none)")
    sp.add_argument("dir", help="a folder that does not exist yet")
    sp.add_argument("--name", required=True)
    sp.add_argument("--key", help="owner private key to use or make (default as owner-init)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (CliError, CopyError, GatekeeperError, SlipError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"error: {e.strerror or e}" + (f": {e.filename}" if e.filename else ""),
              file=sys.stderr)
        return 1
