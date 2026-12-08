"""`join`: a second machine joins the team's record with one command the owner's machine prints, and
the owner admits it with one confirmation (docs/join.md).

On the owner's machine, `join invite` prints a line to run on the other machine, waits for that
machine's request in the shared folder, shows its key id for the owner to compare, and (on a yes)
signs one slip for the machine's helper with the owner key, asking its passphrase on the terminal.
With `--github` on the joining side, the request also names a person, her GitHub login and her carrier
key, and the owner also reads the login's `Relate ` key from GitHub, checks its fingerprint with her, and
signs her GitHub-form slip together with the helper's under one passphrase (docs/join.md).
On the joining machine, `join CODE` makes a copy that trusts the owner's public key from the code,
makes the machine's own helper key, asks to be admitted, installs the owner-signed slips that arrive
in the shared folder, then starts `up` and the hooks. It never makes or reads an owner key, and
nothing it keeps holds a secret (the helper's private key stays in the copy's `keys/`).

Everything in the shared folder is untrusted: a slip is installed only when it verifies against the
owner's key the copy was made with, and a request is only a request.
"""

import argparse
import base64
import binascii
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import copy as copy_mod, githubadmit, githubkeys, hooks, keys, slips, start, sync
from .cli import CliError, _ask_passphrase
from .copy import COPY_NAME, Copy, CopyError
from .start import StartError, ask, need_terminal, read_json, say, write_json

REPO = start.REPO
TEAM_KINDS = start.TEAM_KINDS
JOIN_SCRIPT = REPO / "join"
CODE_PREFIX = "rj1"            # "rj" and the format version
NAME_MAX = 23                  # a copy name here: "<name>-helper" is then a name `gatekeeper.session` can play back
HELPER_SUFFIX = start.HELPER_SUFFIX
WAIT_SECONDS = 20 * 60         # how long either command waits for the other machine (--wait-seconds)
POLL = 0.5
GITHUB_FIELDS = ("person", "person_key", "github")   # the part of a request that asks for a GitHub person
SMALL = 1 << 16                # the most bytes read of a request or a slip from the shared folder
PASSPHRASE_TRIES = start.PASSPHRASE_TRIES
PERSON_OF_COPY = re.compile(r"\A(?P<person>.+)-m[0-9]+\Z")
HEX16, HEX64 = re.compile(r"\A[0-9a-f]{16}\Z"), re.compile(r"\A[0-9a-f]{64}\Z")


class JoinError(StartError):
    """A plain reason the command cannot go on; printed as one line, exit 1."""


class JoinHome(start.Home):
    join = property(lambda s: s.root / "join.json")
    requests = property(lambda s: s.shared / "joins")
    slips = property(lambda s: s.shared / "slips")


# ---- small helpers ------------------------------------------------------------------------------

def group4(key_id: str) -> str:
    return " ".join(key_id[i:i + 4] for i in range(0, len(key_id), 4))


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write(path: Path, data: bytes) -> None:
    """Write by a temporary file in the same folder and `os.replace`, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def read_small(path: Path) -> bytes | None:
    """The bytes of a small regular file from the shared folder; None when it is not there. A named pipe
    cannot hang this (opened without blocking, type checked on the open file); a folder, a device or a
    file over 64 KB is a JoinError."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise JoinError(f"{path} cannot be read ({e.strerror})") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise JoinError(f"{path} is not a regular file")
        data = f.read(SMALL + 1)
    if len(data) > SMALL:
        raise JoinError(f"{path} is longer than {SMALL} bytes")
    return data


def public_from_b64(text) -> Ed25519PublicKey:
    """A public key from the base64 of its raw 32 bytes (the spelling `keys.public_key_b64` writes)."""
    try:
        raw = base64.b64decode(text, validate=True)
        key = Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError, TypeError):
        raise JoinError("the key is not a public key (the base64 of 32 bytes)") from None
    if keys.public_key_b64(key) != text:
        raise JoinError("the key is not spelled the one way a public key is written")
    return key


def request_id(helper_b64: str, github: dict | None) -> str:
    """The id the joining machine reads out and the owner is asked about. Without `--github` it is the helper
    key's id, as ever. For a GitHub request it covers the helper key, the person, her carrier key and her
    login together (16 hex characters of the SHA-256 of their canonical join), so a request whose person key
    was swapped shows another id."""
    if github is None:
        return keys.key_id(public_from_b64(helper_b64))
    body = "\n".join(["relate-join-request-v1", helper_b64, *(github[f] for f in GITHUB_FIELDS)])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def check_name(name) -> str:
    if not isinstance(name, str) or not COPY_NAME.fullmatch(name) or len(name) > NAME_MAX:
        raise JoinError(f"{name!r} is not a name this can use for the new copy: lowercase letters, digits and "
                        f"hyphens, starting with a letter, at most {NAME_MAX} characters (longer names cannot "
                        "be played back by gatekeeper.session). Nothing was made")
    return name


# ---- the code ---------------------------------------------------------------------------------------

def _checksum(body: str) -> str:
    return hashlib.sha256(body.encode("ascii")).hexdigest()[:4]


def script_line(home: Path | None = None) -> str:
    """The `join` script as the line for the other machine shows it: `~/Relate/join` when the repo is under
    the owner's home (the path is the owner's, so a teammate's own folder is what they type instead), else
    the full path."""
    home = Path.home() if home is None else home
    try:
        rel = JOIN_SCRIPT.relative_to(home)
    except ValueError:
        return shlex.quote(str(JOIN_SCRIPT))
    return "~/" + shlex.quote(str(rel)) if str(rel) != "." else shlex.quote(str(JOIN_SCRIPT))


def make_code(owner_public: Ed25519PublicKey, kinds_sha256: str, copy_name: str, invite: str) -> str:
    """`rj1.<owner public key, base64url>.<sha256 of kinds.toml>.<new copy name>.<invite id>.<check>`:
    plain text, nothing secret. The last four characters catch a mistyped or cut code."""
    raw = keys._raw(owner_public)
    key = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    body = ".".join([CODE_PREFIX, key, kinds_sha256, copy_name, invite])
    return f"{body}.{_checksum(body)}"


def parse_code(text: str) -> dict:
    parts = (text or "").strip().split(".")
    bad = JoinError("that is not a join code; copy the whole line the owner's `join invite` printed "
                    "(it starts rj1.). Nothing was made")
    if len(parts) != 6 or not parts[0].startswith("rj"):
        raise bad
    if parts[0] != CODE_PREFIX:
        raise JoinError("this code is from a different version of join; ask the owner for a new code made by "
                        "the same commit as this repo. Nothing was made")
    if parts[5] != _checksum(".".join(parts[:5])):
        raise JoinError("the code does not check out (a character is wrong or missing); copy it again from the "
                        "owner. Nothing was made")
    _prefix, key, kinds_sha, name, invite = parts[:5]
    try:
        raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
        owner = Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError):
        raise bad from None
    if not HEX64.fullmatch(kinds_sha) or not HEX16.fullmatch(invite):
        raise bad
    return {"owner_public": owner, "owner_b64": keys.public_key_b64(owner), "kinds_sha256": kinds_sha,
            "copy": check_name(name), "invite": invite}


# ---- slips in the shared folder ----------------------------------------------------------------------

class _CopyOnly:
    """What `sync.exchange_slips` needs of a gatekeeper when none is running here: the copy, nothing to
    read again, no slip problems. A running `up` does its own exchange every round."""

    def __init__(self, copy: Copy):
        self.copy, self.slip_errors = copy, []

    def reload_slips(self) -> None:
        pass


def exchange(copy: Copy, shared: Path, state: sync.SlipSharing) -> None:
    """One slip exchange through the slips piece's code (`sync.exchange_slips`): the copy's slips are
    published to `<shared>/slips/` and the ones found there are installed through `copy.install_slip`,
    after its checks. A refused file is named once on stderr (in `state`)."""
    sync.exchange_slips(_CopyOnly(copy), shared, state, warn=say)


def slip_names_in(*folders: Path) -> set[str]:
    """Every copy name and helper name that the slips in `folders` mention (unreadable ones are skipped)."""
    names = set()
    for folder in folders:
        for p in folder.glob("*.toml") if folder.is_dir() else ():
            try:
                data = read_small(p)
                data = tomllib.loads(data.decode("utf-8")) if data is not None else {}
            except (JoinError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                continue
            for field in ("copy", "helper"):
                if isinstance(data.get(field), str):
                    names.add(data[field])
                    if field == "helper" and data[field].endswith(HELPER_SUFFIX):
                        names.add(data[field][:-len(HELPER_SUFFIX)])
    return names


# ---- the owner's side: `join invite` ---------------------------------------------------------------------

def owner_home(args) -> tuple[JoinHome, dict, Path]:
    project = start.project_of(Path.cwd())
    home = JoinHome(Path(args.home).expanduser().resolve() if args.home else start.default_home(project))
    saved = read_json(home.state)
    if saved is None:
        raise JoinError(f"no kit was started with this --home ({home.root}): {home.state} is missing. Run start "
                        "there first (or give --home); nothing was made")
    key_path = Path(args.key).expanduser().resolve() if args.key else Path(saved["key"])
    if str(key_path) != saved["key"]:
        raise JoinError(f"this project's kit uses the owner key at {saved['key']}, not {key_path}; "
                        "nothing was changed")
    return home, saved, key_path


def read_owner_state(home: JoinHome) -> dict:
    data = read_json(home.join)
    if data is None:
        return {"version": 1, "role": "owner", "invites": {}}
    if data.get("role") != "owner" or not isinstance(data.get("invites"), dict):
        raise JoinError(f"{home.join} is not an owner's invite file; nothing was changed")
    return data


def names_in_use(home: JoinHome, copy: Copy, state: dict) -> set[str]:
    """Names the new copy cannot have: the owner machine's copy, every copy that has a record file, a join
    request or a slip in the shared folder, any slip in the copy, and every invite already made."""
    used = {copy.name, *state["invites"]}
    for pattern, folder in (("*.jsonl", home.shared), ("*.json", home.requests)):
        for p in folder.glob(pattern) if folder.is_dir() else ():
            used.add(p.name[:-len(".jsonl")] if pattern == "*.jsonl" else p.name[:-len(".json")])
    return used | slip_names_in(home.slips, copy.slips_dir)


def helper_slip_in(copy: Copy, helper: str) -> bool:
    book, _errors = copy_mod.load_slipbook(copy)
    return book.current(helper) is not None


def pick_name(args, home: JoinHome, saved: dict, copy: Copy, state: dict) -> str:
    """The new copy's name: `--name` after the checks, or `<person>-m2`, `-m3` ... (an invite of ours that
    has not been admitted yet is carried on rather than skipped)."""
    if args.name is not None:
        name = check_name(args.name)
        if name == copy.name:
            raise JoinError(f"{name} is this machine's own copy; the new copy needs another name. Nothing was made")
        if name not in state["invites"] and name in names_in_use(home, copy, state):
            raise JoinError(f"the name {name} is already used (by a copy's record file, a join request or a "
                            "slip in the shared folder, or a slip in this copy). Give another --name. Nothing was made")
        return name
    taken = names_in_use(home, copy, state)
    k = 2
    while True:
        name = f"{saved['person']}-m{k}"
        if len(name) > NAME_MAX:
            raise JoinError(f"the name it would have used, {name}, is too long: give --name NAME (at most "
                            f"{NAME_MAX} characters). Nothing was made")
        entry = state["invites"].get(name)
        if entry is not None and not entry.get("admitted") and not helper_slip_in(copy, name + HELPER_SUFFIX):
            return check_name(name)
        if name not in taken:
            return check_name(name)
        k += 1


def request_problem(raw: bytes, name: str, invite: str, kinds_sha256: str) -> tuple[dict, Ed25519PublicKey]:
    """The checks on a join request (a JoinError says what is wrong): it names this copy, helper, invite and
    kinds file, and holds a real public key whose key id it states correctly."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise JoinError(f"the join request for {name} is not readable JSON") from None
    fields = ("copy", "helper", "key", "key_id", "kinds_sha256", "invite", "made_at")
    if not isinstance(data, dict) or any(not isinstance(data.get(f), str) for f in fields):
        raise JoinError(f"the join request for {name} is missing a field ({', '.join(fields)})")
    if data["copy"] != name or data["helper"] != name + HELPER_SUFFIX:
        raise JoinError(f"the join request in joins/{name}.json names another copy or helper")
    if data["invite"] != invite:
        raise JoinError(f"the join request for {name} names another invite than this one; it is ignored")
    if data["kinds_sha256"] != kinds_sha256:
        raise JoinError(f"the join request for {name} was made with another kinds file than this copy's: the "
                        "other machine must run the same commit as this one. It is ignored")
    key = public_from_b64(data["key"])
    github_problem(data, name)
    github = {f: data[f] for f in GITHUB_FIELDS} if "github" in data else None
    if data["key_id"] != request_id(data["key"], github):
        raise JoinError(f"the join request for {name} states a key id that is not what its fields give; it is "
                        "ignored")
    return data, key


def github_problem(data: dict, name: str) -> None:
    """The checks on the GitHub part of a request (`person`, `person_key`, `github`): all three or none,
    each exact; a request with none of them is today's request."""
    present = [f for f in GITHUB_FIELDS if f in data]
    if not present:
        return
    if len(present) != len(GITHUB_FIELDS) or any(not isinstance(data[f], str) for f in GITHUB_FIELDS):
        raise JoinError(f"the join request for {name} has some of {', '.join(GITHUB_FIELDS)} but not all of them "
                        "as text; it is ignored")
    if not githubkeys.is_login(data["github"]):
        raise JoinError(f"the join request for {name} names {data['github']!r}, which is not a GitHub login; "
                        "it is ignored")
    try:
        start.check_person(data["person"])
    except StartError:
        raise JoinError(f"the join request for {name} names {data['person']!r}, which is not a name a person "
                        "can have here; it is ignored") from None
    if data["person"] in (name, name + HELPER_SUFFIX):
        raise JoinError(f"the join request for {name} names the person {data['person']!r}, the same as the "
                        "copy or its helper; it is ignored")
    try:
        public_from_b64(data["person_key"])
        if data["person_key"] == data["key"]:
            raise JoinError("it is the machine's helper key")
    except JoinError as e:
        raise JoinError(f"the join request for {name} has a person_key that is not usable ({e}); it is "
                        "ignored") from None


def wait_for_request(home: JoinHome, name: str, invite: str, kinds_sha256: str, seconds: float):
    path = home.requests / f"{name}.json"
    stopped = StartError(f"Stopped waiting for {name}. Nothing was admitted. Run `join invite --name {name}` "
                         "again to carry on (the same code stays good).")
    complained = set()
    end = time.monotonic() + seconds
    try:
        while True:
            try:
                raw = read_small(path)
                if raw is not None:
                    return raw, *request_problem(raw, name, invite, kinds_sha256)
            except JoinError as e:
                seen = hashlib.sha256(str(e).encode()).hexdigest()
                if seen not in complained:
                    complained.add(seen)
                    say(f"{e}. Still waiting.")
            if time.monotonic() >= end:
                raise stopped
            time.sleep(POLL)
    except KeyboardInterrupt:
        raise stopped from None


def sign_slips_with_owner_key(key_path: Path, copy: Copy, name: str, datas: list[bytes]) -> list[str]:
    """Ask the passphrase on the terminal once (three tries), sign each slip, and let the key go."""
    need_terminal("ask the owner key's passphrase")
    for _attempt in range(PASSPHRASE_TRIES):
        try:
            passphrase = _ask_passphrase(f"Owner key passphrase (admits {name}): ")
        except CliError as e:
            raise JoinError(str(e)) from None
        if not passphrase:
            say("Nothing was typed; the owner key's passphrase is not empty. That counts as one wrong try.")
            continue
        try:
            private = keys.load_private_key(key_path, passphrase)
        except keys.WrongPassphrase:
            say("That passphrase does not open the owner key.")
            continue
        except Exception:
            raise JoinError(f"cannot read the owner key at {key_path}") from None
        finally:
            passphrase = None
        try:
            if keys.public_key_b64(private.public_key()) != keys.public_key_b64(copy.owner_public_key):
                raise JoinError(f"the key at {key_path} is not the one this copy was made with; nothing was signed")
            return [keys.sign(private, data) for data in datas]
        finally:
            private = None
    raise JoinError("the passphrase was wrong three times; nothing was signed. Run the same command again")


def sign_slip_with_owner_key(key_path: Path, copy: Copy, name: str, data: bytes) -> str:
    return sign_slips_with_owner_key(key_path, copy, name, [data])[0]


def person_slip_matches(copy: Copy, name: str, data: dict) -> bool:
    """True when the copy already holds the GitHub slip this request asks for (an earlier run signed it and
    stopped before the helper's slip was in): the same person, key, copy and login."""
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(data["person"])
    return (slip is not None and slip.form == "github" and slip.is_login(data["github"]) and slip.copy == name
            and slip.key is not None and keys.public_key_b64(slip.key) == data["person_key"]
            and len(book.history(data["person"])) == 1)


def github_person_slip(copy: Copy, home: JoinHome, state: dict, name: str, data: dict, fingerprint: str | None = None):
    """The owner's side of a request for a GitHub person: refuse a name in use, read the login's `Relate `
    key from GitHub, show its fingerprint and ask the owner to compare it by voice, video or in person,
    warn when the login cannot reach the project's repo. Returns the unsigned GitHub-form slip text (None
    when the copy already holds that very slip) and the GitHub user. Every refusal is a JoinError."""
    person = data["person"]
    held = person_slip_matches(copy, name, data)
    if not held:
        book, _errors = copy_mod.load_slipbook(copy)
        if book.history(person) or person in names_in_use(home, copy, state) - {name}:
            raise JoinError(f"the name {person} is already used by a person, copy or helper here, so nothing was "
                            f"signed. Ask the joiner to run join again with another --person NAME (and delete "
                            f"{home.requests / (name + '.json')}), then `join invite --name {name}`.")
    if held:   # an earlier run signed her slip and stopped before the helper's: nothing new is signed for her
        say(f"The slip for {person} is already installed in this copy; nothing new is signed for {person}.")
        return None, None
    need_terminal("check the key's fingerprint")
    try:
        user = githubkeys.read_user(data["github"])
        found = githubkeys.read_relate_keys(user.login)
        if not found:
            raise JoinError(f"{user.login} has no Relate key on GitHub; {person} signs in with GitHub in the "
                            "desktop app first, then run `join invite` again. Nothing was admitted")
        chosen = githubadmit.choose_relate_key(user.login, found, fingerprint)
    except (githubkeys.GitHubError, githubadmit.AdmitError) as e:
        raise JoinError(f"{e}. Nothing was admitted") from None
    say(f"{user.login}'s key for {person}: {chosen.title}")
    say(f"The key's fingerprint:  {chosen.fingerprint}")
    if ask(githubadmit.FINGERPRINT_QUESTION.format(name=person)).lower() not in ("yes", "y"):
        raise JoinError("Not confirmed. Nothing was admitted.")
    start.warn_repo_access(user.login, start.project_of(Path.cwd()))
    try:
        text = slips.github_slip_text(person, data["person_key"], name, user.login, user.id, chosen.key, 1,
                                      copy.kinds)
        slips.parse_slip(text.encode("utf-8"), kinds=copy.kinds)
    except slips.SlipError as e:
        raise JoinError(f"the slip for {person} cannot be made: {e}. Nothing was admitted") from None
    return text.encode("utf-8"), user


def pending_person_request(home: JoinHome, copy: Copy, name: str, invite: str, kinds_sha256: str):
    """The request in `joins/` when it is a good one for this invite that asks for a GitHub person whose slip
    this copy does not hold yet; else None."""
    try:
        raw = read_small(home.requests / f"{name}.json")
        if raw is None:
            return None
        data, _key = request_problem(raw, name, invite, kinds_sha256)
    except JoinError:
        return None
    if "github" not in data or person_slip_matches(copy, name, data):
        return None
    return data


def invite_line(code: str, name: str, entry: dict) -> str:
    """The line the other machine runs: the script and the code, and ` --github LOGIN --person NAME` when the invite
    was made for a person who signs with GitHub (without them the machine gets only a helper)."""
    line = f"{script_line()} {code}"
    if entry.get("github"):
        line += f" --github {entry['github']} --person {entry.get('person') or name}"
    return line


def save_entry(home: JoinHome, name: str, entry: dict) -> None:
    """Record one invite in `join.json`, on what the file holds now: an invite made in the app while this command
    waited is kept."""
    home.root.mkdir(parents=True, exist_ok=True)
    with open(home.join.with_name(home.join.name + ".lock"), "a") as lock:   # the page server and a waiting `join invite` both write
        fcntl.flock(lock, fcntl.LOCK_EX)   # released when the file closes
        state = read_owner_state(home)
        state["invites"][name] = entry
        tmp = home.join.with_name(f".{home.join.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, home.join)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise


def login_problem(data: dict, expected: str | None, home: JoinHome, name: str) -> None:
    """A request must come from the GitHub login the invite was made for (compared the way GitHub does, without
    regard to case); anything else is refused before a word is asked or a slip made."""
    if expected is None:
        return
    got = data.get("github")
    if isinstance(got, str) and got.lower() == expected.lower():
        return
    came = f"names {got}" if isinstance(got, str) else "names no GitHub login"
    raise JoinError(f"This invite is for the GitHub login {expected}, but the request {came}. Nothing was signed. "
                    f"Delete {home.requests / (name + '.json')} and ask them to run join again with the right login.")


def cmd_invite(args) -> int:
    start.check_wait_seconds(args.wait_seconds)
    if args.person and not args.github:
        raise JoinError("--person goes with --github (the name for the person who signs with that GitHub login); "
                        "nothing was made")
    if args.github is not None and not githubkeys.is_login(args.github):
        raise JoinError(f"{args.github!r} is not a GitHub login (1 to 39 letters, digits and single hyphens); "
                        "nothing was made")
    if args.github and not args.person:
        raise JoinError("--github needs --person NAME, the name the team will know them by (a name nobody on the "
                        "team has); nothing was made")
    home, saved, key_path = owner_home(args)
    pub_path = key_path.parent / "owner.pub"
    start.check_owner_key(key_path)
    if not start.check_copy(home, saved["copy"], pub_path):
        raise JoinError(f"{home.copy} holds no copy; nothing was made")
    copy = Copy.open(home.copy)
    state = read_owner_state(home)
    name = pick_name(args, home, saved, copy, state)
    if args.github:   # the teammate's `join` refuses these, so they are refused here, before a line is printed
        start.check_person(args.person)
        if args.person in (name, name + HELPER_SUFFIX):
            raise JoinError(f"The person {args.person} cannot share a name with the copy that carries them; name the "
                            f"copy another way with --name. Nothing was made")
    helper = name + HELPER_SUFFIX
    kinds_sha = copy.kinds.sha256
    entry = state["invites"].get(name)
    sharing = sync.SlipSharing()

    exchange(copy, home.shared, sharing)
    person_only = False
    if entry is not None and (entry.get("admitted") or helper_slip_in(copy, helper)):
        if pending_person_request(home, copy, name, entry["invite"], kinds_sha) is None:
            if not entry.get("admitted"):
                entry.update(admitted=True, admitted_at=now_utc())
                save_entry(home, name, entry)
            say(f"{name} is already admitted (its helper slip is in this copy and in the shared folder). "
                "Nothing new was admitted.")
            return 0
        person_only = True   # the machine joined earlier; its request now asks for a GitHub person too
    if entry is None:
        entry = state["invites"][name] = {"invite": secrets.token_hex(8), "kinds_sha256": kinds_sha,
                                          "created_at": now_utc(), "admitted": False}
        if args.github:
            entry.update(github=args.github, person=args.person)
        save_entry(home, name, entry)
    elif args.github and not entry.get("admitted") and not person_only:
        if entry.get("github") and entry["github"].lower() != args.github.lower():
            raise JoinError(f"the invite for {name} was made for the GitHub login {entry['github']}, not "
                            f"{args.github}; nothing was changed")
        if entry.get("github") is None:
            entry.update(github=args.github, person=args.person)
            save_entry(home, name, entry)
    invite = entry["invite"]
    code = make_code(copy.owner_public_key, kinds_sha, name, invite)

    if person_only:
        say(f"{name} is already admitted as a machine; its request now also asks to admit a person.")
    else:
        say(f"To add the machine {name}, run this on that machine, in the project's folder (its code must be at "
            "the same commit as this machine's):")
        say("")
        say(f"  {invite_line(code, name, entry)}")
        say("")
        say("The code holds nothing secret: this machine's public key, the kinds file's fingerprint, the new "
            "name and an invite number. Give it to the other machine yourself, straight from you (a chat message "
            "or typed in). Whoever controls the code chooses which owner the new machine trusts, so a code that "
            "came from anywhere else must not be used.")
        say(f"Everything else travels through the shared folder ({home.shared}), by the bridge or any synced folder.")
        say(f"Waiting for {name}'s request. Press Ctrl-C to stop; `join invite --name {name}` carries on.")

    raw, data, key = wait_for_request(home, name, invite, kinds_sha, args.wait_seconds)
    key_id = data["key_id"]   # worked out again by `request_problem` from the request's own fields
    login_problem(data, args.github or entry.get("github"), home, name)
    if "github" in data:
        start.check_helpers(start.project_of(Path.cwd()), {p for p in (start.up_pid(copy.root),) if p})
        who = f", for the person {data['person']} with the GitHub account {data['github']},"
    else:
        who = ""
    need_terminal("answer the key id question")
    answer = ask(f"The machine {name}{who} should show the key id {group4(key_id)}. Does it? (yes/no) ")
    if answer.lower() not in ("yes", "y"):
        raise JoinError(f"Nothing was admitted. {name} is not admitted; if its key id differs, something else "
                        f"wrote that request: delete {home.requests / (name + '.json')} and run the machine's "
                        f"join again, then `join invite --name {name}`.")
    person_text, github_user = None, None
    if "github" in data:
        person_text, github_user = github_person_slip(copy, home, state, name, data, args.key_fingerprint)
    again = read_small(home.requests / f"{name}.json")
    if again != raw:
        raise JoinError(f"The request from {name} changed while you were answering, so nothing was admitted. Run "
                        f"`join invite --name {name}` again and compare the key id it shows.")
    jobs = []   # the person's slip, when there is one, goes first: the helper's slip is the mark of "admitted"
    if not person_only:
        text = start.helper_slip_text(helper, data["key"], name, hooks.SLIP_LINES)
        slips.parse_slip(text, kinds=copy.kinds)   # an unusable slip is found before the passphrase is asked
        jobs.append((helper, text))
    if person_text is not None:
        jobs.insert(0, (data["person"], person_text))
    sigs = sign_slips_with_owner_key(key_path, copy, name, [t for _n, t in jobs])
    for (who, slip_text), sig in zip(jobs, sigs):
        try:
            copy_mod.install_slip(copy, slip_text, sig)
        except slips.SlipError as e:
            raise JoinError(f"the slip for {who} was not installed: {e}") from None
    exchange(copy, home.shared, sharing)
    entry.update(admitted=True, admitted_at=now_utc(), key_id=key_id)
    if "github" in data:
        entry.update(person=data["person"], github=data["github"])
    save_entry(home, name, entry)
    if person_only:
        say(f"Signed and installed the slip for {data['person']} (GitHub account {github_user.login}), and put it "
            f"in {home.slips}.")
    elif person_text is not None:
        say(f"Signed and installed the slips for {helper} and for {data['person']} (GitHub account "
            f"{github_user.login}), and put them in {home.slips}.")
    else:
        say(f"Signed and installed the slip for {helper}, and put it in {home.slips}.")
    say(f"A running `up` on this machine takes the new slip in by itself; nothing needs restarting. {name} "
        "installs it from the shared folder and starts when the bridge has carried it over.")
    return 0


def shared_files_there(main: Path) -> bool:
    """The project already has the shared hook files with our entries: the launcher and `.claude/settings.json`."""
    return (main / hooks.LAUNCHER_PATH).is_file() and hooks.shared_present(main, hooks.SHARED_SETTINGS)


def join_hooks(project: Path, copy_root: Path, person: str, mode: str) -> None:
    """join's hooks step. The project's committed shared hook files are the owner's to change: where they are
    there only this clone's kit file is written (with one line when they are older than the code's groups);
    they are written only when missing."""
    try:
        _join_hooks(project, copy_root, person, mode)
    finally:
        for line in hooks.statusline_sync(project, copy_root):  # on this laptop, whatever the committed files say
            say(line)


def _join_hooks(project: Path, copy_root: Path, person: str, mode: str) -> None:
    if start.hooks_in_place(project, copy_root, person, mode):
        return
    main = hooks.worktrees(project)[0]
    if shared_files_there(main):
        hooks.write_kit(main, copy_root, person, mode)
        if not hooks.shared_current(main, hooks.SHARED_SETTINGS, False, copy_root):
            say("The project's committed hook files do not match this code and this run's switches (they have fewer moments "
                "than this laptop's switches want, or more), so only this clone's kit file was written; the next `start` run "
                "with these switches rewrites the committed files, and until then helpers here run the moments the files have.")
        rows = start.hook_rows(project)
        say(f"Wrote this clone's kit file: {sum(1 for r in rows if r['installed'])} of {len(rows)} working folder(s) covered.")
    else:
        changed = start.install_hooks(project, copy_root, person, mode)
        rows = start.hook_rows(project)
        say(f"Installed the hooks: {sum(1 for r in rows if r['installed'])} of {len(rows)} working folder(s) covered.")
        for line in start.commit_note(hooks.worktrees(project)[0], changed):
            say(line)


# ---- the joining machine: `join CODE` ----------------------------------------------------------------------

def joiner_home(args, project: Path) -> JoinHome:
    home = JoinHome(Path(args.home).expanduser().resolve() if args.home else start.default_home(project))
    if home.state.exists():
        raise JoinError(f"{home.root} belongs to a kit that `start` made (the owner's machine); join needs a home of "
                        "its own: give --home with a new folder. Nothing was changed")
    return home


def check_existing_copy(home: JoinHome, code: dict) -> bool:
    """True when this home already holds the copy the code names; False when there is none. A copy of
    another team, another name or another kinds file is never touched."""
    toml_path = home.copy / "copy.toml"
    if not toml_path.exists():
        return False
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        theirs = (home.copy / "owner.pub").read_text().strip()
    except (OSError, ValueError):
        raise JoinError(f"{home.copy} cannot be read; nothing was changed") from None
    if theirs != code["owner_b64"]:
        raise JoinError(f"{home.root} already holds a copy of a different team (it trusts another owner key than "
                        "the one in this code), so nothing was changed. Use --home with a new folder for this "
                        "team, or check that the code came from your owner")
    if data.get("name") != code["copy"]:
        raise JoinError(f"{home.root} holds the copy {data.get('name')!r}, not {code['copy']!r}; nothing was "
                        "changed. Use --home with a new folder to join as another machine")
    if data.get("kinds_sha256") != code["kinds_sha256"]:
        raise JoinError(f"the copy at {home.copy} was made with another kinds file than the code's; nothing was "
                        "changed. Use --home with a new folder")
    return True


def request_bytes(code: dict, helper_b64: str, key_id: str, old: bytes | None, github: dict | None = None) -> bytes:
    """The join request's text: kept as it is when it already says the same thing (a second run changes
    nothing), else made fresh."""
    fields = {"copy": code["copy"], "helper": code["copy"] + HELPER_SUFFIX, "key": helper_b64, "key_id": key_id,
              "kinds_sha256": code["kinds_sha256"], "invite": code["invite"], **(github or {})}
    if old is not None:
        with contextlib.suppress(ValueError, UnicodeDecodeError, AttributeError):
            current = json.loads(old.decode("utf-8"))
            if (all(current.get(k) == v for k, v in fields.items()) and isinstance(current.get("made_at"), str)
                    and (github is not None or not any(f in current for f in GITHUB_FIELDS))):
                return old
    return (json.dumps({**fields, "made_at": now_utc()}, indent=2, sort_keys=True) + "\n").encode("utf-8")


def person_for(args, saved: dict | None, copy_name: str) -> str:
    if saved and args.person and args.person != saved["person"] and not args.github:
        raise JoinError(f"this machine joined as {saved['person']!r}, so {args.person!r} cannot be used with it; "
                        "nothing was changed")
    person = args.person or (saved or {}).get("person")
    if person is None:
        m = PERSON_OF_COPY.fullmatch(copy_name)
        if m:
            person = m["person"]
        else:
            need_terminal("ask your name")
            person = ask("Your name, for the hooks (lowercase, like maya): ")
    return start.check_person(person)


def own_slip_state(copy: Copy, helper: str, helper_b64: str) -> bool:
    """True when the owner's slip for this machine's helper is installed and names this machine's key and
    copy; False when it has not arrived; a slip that names another key is a stop."""
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(helper)
    if slip is None:
        return False
    if slip.copy != copy.name or slip.key is None or keys.public_key_b64(slip.key) != helper_b64:
        raise JoinError(f"the owner's slip for {helper} names another key or copy than this machine's. Nothing "
                        "was started. Tell the owner: the request they admitted is not this machine's")
    return True


def person_slip_state(copy: Copy, github: dict) -> bool:
    """True when the owner's GitHub slip for the person is installed and names this machine's carrier key,
    this copy and this login; False when it has not arrived; a slip that names anything else is a stop."""
    person = github["person"]
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(person)
    if slip is None:
        return False
    if (slip.copy != copy.name or slip.key is None or keys.public_key_b64(slip.key) != github["person_key"]
            or slip.form != "github" or not slip.is_login(github["github"])):
        raise JoinError(f"the owner's slip for {person} names another key, copy or GitHub account than this "
                        "machine's. Nothing was started. Tell the owner: the request they admitted is not this "
                        "machine's")
    return True


def wait_for_own_slip(copy: Copy, home: JoinHome, helper: str, helper_b64: str, seconds: float, again: str,
                      github: dict | None = None) -> None:
    sharing = sync.SlipSharing()
    end = time.monotonic() + seconds
    try:
        while True:
            exchange(copy, home.shared, sharing)
            if own_slip_state(copy, helper, helper_b64) and (github is None or person_slip_state(copy, github)):
                return
            if time.monotonic() >= end:
                break
            time.sleep(POLL)
    except KeyboardInterrupt:
        pass
    lacking = []
    if not own_slip_state_quiet(copy, helper, helper_b64):
        lacking.append(f"the machine's helper {helper}")
    if github is not None and not own_slip_state_quiet(copy, helper, helper_b64, github) and not lacking:
        lacking.append(f"the person {github['person']}")
    running = start.up_pid(home.copy) is not None
    raise StartError(f"Stopped waiting for the owner's slip for {' and '.join(lacking) or 'this machine'}. "
                     + ("This machine's `up` is still running as it was; nothing is half done. " if running else
                        "Nothing is running yet and nothing is half done. ")
                     + f"Run the same command again to carry on: {again}")


def say_back_words(project: Path) -> list[str]:
    path = project / "CLAUDE.md"
    flat = ""
    with contextlib.suppress(OSError, UnicodeDecodeError):
        if path.exists():
            flat = " ".join(path.read_text(encoding="utf-8").split())
    missing = [x for x in (start.SAY_BACK_SENTENCE, start.DECIDED_SENTENCE) if x not in flat]
    if not missing:
        return [f"{path} already holds the standing sentences that make helpers say a signed change back and log their choices."]
    return ["For helpers to say a signed change back and log their choices, add "
            f"{'these sentences' if len(missing) > 1 else 'this sentence'} to the project's CLAUDE.md yourself "
            f"({path}, as its own paragraph); this command never writes that file:",
            *[f"  {x}" for x in missing]]


def note_words(project: Path) -> list[str]:
    path = project / "CLAUDE.md"
    with contextlib.suppress(OSError, UnicodeDecodeError):
        if path.exists() and start.NOTE_SENTENCE in " ".join(path.read_text(encoding="utf-8").split()):
            return [f"{path} already holds the standing sentence that makes helpers save what they read as research notes."]
    return ["For helpers to save what they read as research notes, add this sentence to the project's CLAUDE.md "
            f"yourself ({path}, as its own paragraph); this command never writes that file:",
            f"  {start.NOTE_SENTENCE}"]


def cmd_join(args) -> int:
    start.check_wait_seconds(args.wait_seconds)
    code = parse_code(args.code)
    if args.github is not None and not args.person:
        raise JoinError("--github needs --person NAME, the name the team will know you by (a name nobody on the "
                        "team has, such as noor); nothing was made")
    ours = hashlib.sha256(TEAM_KINDS.read_bytes()).hexdigest()
    if ours != code["kinds_sha256"]:
        raise JoinError("This repo's kinds/team.toml is not the owner machine's: run the same commit as the owner's "
                        "machine, then run this again. Nothing was made")
    project = start.project_of(Path.cwd())
    home = joiner_home(args, project)
    saved = read_json(home.join)
    if saved is not None and saved.get("role") != "joiner":
        raise JoinError(f"{home.join} is not a joining machine's file; nothing was changed")
    if saved and saved.get("project") != str(project):
        raise JoinError(f"{home.root} belongs to the project at {saved.get('project')}; nothing was changed")
    name, helper = code["copy"], code["copy"] + HELPER_SUFFIX
    copy_exists = check_existing_copy(home, code)
    person = person_for(args, saved, name)
    login = args.github
    if saved and saved.get("github") and login is not None and login.lower() != saved["github"].lower():
        raise JoinError(f"this machine joined with the GitHub account {saved['github']}, so {login} cannot be "
                        "used with it; nothing was changed")
    login = login or (saved or {}).get("github")
    if login is not None and not githubkeys.is_login(login):
        raise JoinError(f"{login!r} is not a GitHub login (1 to 39 letters, digits and single hyphens); "
                        "nothing was changed")
    if login is not None and person in (name, helper):
        raise JoinError(f"the person {person!r} would be the same as the copy or its helper: give --person NAME "
                        "with the person's own name; nothing was changed")
    mode = args.mode or (saved or {}).get("mode") or start.DEFAULT_MODE

    # -- make: the copy, the helper's key, the request --
    home.root.mkdir(parents=True, exist_ok=True)
    os.chmod(home.root, 0o700)
    home.shared.mkdir(exist_ok=True)
    home.logs.mkdir(exist_ok=True)
    if not copy_exists:
        pub_path = home.root / "owner.pub.incoming"
        keys.save_public_key(code["owner_public"], pub_path)
        try:
            copy_mod.init_copy(home.copy, name, pub_path, TEAM_KINDS)
        except CopyError as e:
            raise JoinError(str(e)) from None
        finally:
            with contextlib.suppress(OSError):
                pub_path.unlink()
        say(f"Made the copy {name} at {home.copy}, trusting the owner key that is in the code "
            f"(key id {group4(keys.key_id(code['owner_public']))}).")
    copy = Copy.open(home.copy)
    helper_b64 = start.carrier_public_b64(copy, helper)
    github = None
    if login is not None:   # the person's own carrier key lives here, in this copy's `keys/`
        github = {"person": person, "person_key": start.carrier_public_b64(copy, person), "github": login}
    key_id = request_id(helper_b64, github)
    request_path = home.requests / f"{name}.json"
    old = read_small(request_path)
    wanted = request_bytes(code, helper_b64, key_id, old, github)
    if wanted != old:
        atomic_write(request_path, wanted)
    state = {"version": 1, "role": "joiner", "project": str(project), "person": person, "copy": name,
             "helper": helper, "mode": mode, "home": str(home.root), "copy_dir": str(home.copy),
             "shared": str(home.shared), "invite": code["invite"],
             "owner_key_id": keys.key_id(code["owner_public"])}
    if login is not None:
        state["github"] = login
    if saved != state:
        write_json(home.join, state)
    say(f"Tell the owner this machine's key id: {group4(key_id)}")
    if github is not None:
        say(f"(This id covers the machine's key, the name {person}, your GitHub login {login} and your key, so "
            "the owner can tell if any of them was changed on the way.)")
        say(f"Open the desktop app on this Mac and sign in with GitHub as {login}. The owner will read your key's "
            "fingerprint to you by voice, video or in person; check it matches the one the app shows.")

    # -- the owner's slip for this machine's helper --
    again = f"{shlex.quote(str(JOIN_SCRIPT))} {args.code.strip()}" + (f" --home {shlex.quote(str(home.root))}" if args.home else "")
    if not own_slip_state_quiet(copy, helper, helper_b64, github):
        say(f"Waiting for the owner to admit {name}: the owner's machine shows the key id and asks; the slip "
            f"comes back through {home.shared}. Press Ctrl-C to stop; the same command carries on.")
    wait_for_own_slip(copy, home, helper, helper_b64, args.wait_seconds, again, github)
    say(f"The owner's slip for {helper} is installed.")
    if github is not None:
        say(f"The owner's slip for {person} (GitHub account {login}) is installed.")

    # -- up, then the hooks --
    up = start.up_pid(home.copy)
    if up is None:
        up = start.start_up(home, copy, helper, project)
        say(f"Started up for {helper} (process id {up}).")
    join_hooks(project, home.copy, person, mode)
    rows = start.hook_rows(project)

    for line in [*say_back_words(project), *note_words(project)]:
        say(line)
    have = sum(1 for r in rows if r["installed"])
    stop = f"{shlex.quote(str(JOIN_SCRIPT))} --stop --home {shlex.quote(str(home.root))}"
    say("")
    say(f"Ready. The machine {name} has joined the team's record for {person}.")
    say(f"  The copy folder: {home.copy}")
    say(f"  up (gatekeeper): running, process id {up}")
    say(f"  Hooks:           {have} of {len(rows)} working folders of {project} covered now, in {mode} mode")
    for line in start.uncovered_lines(rows):
        say(line)
    say(f"  Logs:            {home.logs}")
    say(f"To stop it (from any folder): {stop}")
    return 0


def own_slip_state_quiet(copy: Copy, helper: str, helper_b64: str, github: dict | None = None) -> bool:
    with contextlib.suppress(JoinError):
        return own_slip_state(copy, helper, helper_b64) and (github is None or person_slip_state(copy, github))
    return False


def cmd_stop(args) -> int:
    """Stop this machine's `up` by the rule in CLAUDE.md, and nothing else."""
    project = start.project_of(Path.cwd())
    home = JoinHome(Path(args.home).expanduser().resolve() if args.home else start.default_home(project))
    if not home.root.is_dir():
        raise JoinError(f"nothing was started with this --home ({home.root}); nothing to stop")
    try:
        state = read_json(home.copy / "state.json")
    except StartError as e:
        raise JoinError(f"up: {e}; stopped nothing of it") from None
    if not state or state.get("up") is not True:
        say("up: not running (its file does not say it is up).")
        return 0
    pid = start.up_pid(home.copy)
    if pid is None:
        say(f"up: its file says it is up, but process {state.get('pid')} is not that program running on "
            f"{home.copy}; stopped nothing of it. If it died, run the join command again.")
        return 1
    try:
        os.kill(pid, 15)
    except ProcessLookupError:
        pass
    except OSError as e:
        say(f"up: could not stop process id {pid} ({e.strerror or e}); stopped nothing more of it.")
        return 1
    if not start.wait_until(lambda: start.pid_gone(pid), 90):
        say(f"up: sent it a stop (process id {pid}) but it is still running; stopped nothing more of it.")
        return 1
    say(f"up: stopped (process id {pid}).")
    return 0


# ---- the command line -------------------------------------------------------------------------------------

def invite_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="join invite",
        description="On the owner's machine: print the line that adds a second machine, wait for its request, "
                    "and admit it after you compare its key id.")
    p.add_argument("--home", metavar="DIR", help="the owner's home (default: the one start made for this project)")
    p.add_argument("--key", metavar="PATH", help="the owner key (default: the one start used)")
    p.add_argument("--name", metavar="COPY", help=f"the new copy's name (default <person>-m2, -m3 ...; at most {NAME_MAX} characters)")
    p.add_argument("--github", metavar="LOGIN", help="the invite is for a person who signs with this GitHub login: the "
                   "line then carries --github and --person, and a request from another login is refused")
    p.add_argument("--person", metavar="NAME", help="with --github: the name the team will know the person by")
    p.add_argument("--key-fingerprint", metavar="FP", help="for a GitHub person: the fingerprint of the `Relate ` key "
                   "to admit, when the newest was not made in the last 30 minutes or there are several")
    p.add_argument("--wait-seconds", type=float, default=WAIT_SECONDS, metavar="N",
                   help=f"how long to wait for the other machine (default {WAIT_SECONDS})")
    return p


def join_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="join",
        description="On a second machine, in the project's folder: join the team's record with the code the "
                    "owner's `join invite` printed (`join invite --help` is the owner's side). Safe to run again.")
    p.add_argument("code", nargs="?", help="the code from the owner (rj1.…)")
    p.add_argument("--home", metavar="DIR", help="where this machine's copy, shared folder and logs live "
                   "(default under ~/.local/share/%s)" % start.PRODUCT_NAME)
    p.add_argument("--person", metavar="NAME", help="your name for the hooks (default: the name before -m in the copy name); "
                   "required with --github, as a name nobody on the team has")
    p.add_argument("--github", metavar="LOGIN", help="also be admitted as a person who signs with this GitHub "
                   "login in the desktop app (the owner reads its key's fingerprint to you; docs/join.md)")
    p.add_argument("--mode", choices=hooks.MODES, help=f"what the hooks do (default {start.DEFAULT_MODE}; kept)")
    p.add_argument("--wait-seconds", type=float, default=WAIT_SECONDS, metavar="N",
                   help=f"how long to wait for the owner's slip (default {WAIT_SECONDS})")
    p.add_argument("--stop", action="store_true", help="stop this machine's up, and nothing else")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv and argv[0] == "invite":
            return cmd_invite(invite_parser().parse_args(argv[1:]))
        parser = join_parser()
        args = parser.parse_args(argv)
        if args.stop:
            return cmd_stop(args)
        if not args.code:
            parser.error("give the code the owner's `join invite` printed (or --stop)")
        return cmd_join(args)
    except StartError as e:
        print(str(e), file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Nothing is half done that the next run cannot carry on from.", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
