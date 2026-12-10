"""The invite pieces the page and the Terminal command share: the invite code, the owner's `join.json`, the check on a
join request. It is offline and never reaches the GitHub code (`githubkeys`, `githubadmit`) or the Terminal commands
(`cli`, `join`, `start`), so the always-on gatekeeper's modules can reach it. `join` and `start` import these names back."""

import base64
import binascii
import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import shlex
import stat
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import copy as copy_mod, keys, slips, sshkeys
from .copy import COPY_NAME, Copy
from .schema import COPY_NAME_MAX

REPO = Path(__file__).resolve().parents[2]
JOIN_SCRIPT = REPO / "join"
COPY_SUFFIX = "-laptop"
HELPER_SUFFIX = "-helper"
PERSON_MAX = COPY_NAME_MAX - len(COPY_SUFFIX)  # so that "<person>-laptop" is a copy name
CODE_PREFIX = "rj1"            # "rj" and the format version
NAME_MAX = 23                  # a copy name here: "<name>-helper" is then a name `gatekeeper.session` can play back
GITHUB_FIELDS = ("person", "person_key", "github")   # the part of a request that asks for a GitHub person
SMALL = 1 << 16                # the most bytes read of a request or a slip from the shared folder


class StartError(Exception):
    """A plain reason the command cannot go on; printed as one line, exit 1."""


class Home:
    def __init__(self, root: Path):
        self.root = root

    copy = property(lambda s: s.root / "copy")
    shared = property(lambda s: s.root / "shared")
    logs = property(lambda s: s.root / "logs")
    state = property(lambda s: s.root / "start.json")
    page = property(lambda s: s.root / "pageserver.json")


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise StartError(f"{path} cannot be read; it should be a small JSON file this command wrote") from None
    if not isinstance(data, dict):
        raise StartError(f"{path} cannot be read; it should be a small JSON file this command wrote")
    return data


def check_person(name: str) -> str:
    if (not isinstance(name, str) or not slips.HELPER_NAME.fullmatch(name) or name == slips.OWNER
            or len(name) > PERSON_MAX):
        raise StartError(f"{name!r} is not a name this can use: lowercase letters, digits and hyphens, "
                         f"starting with a letter, at most {PERSON_MAX} characters, and not \"{slips.OWNER}\" "
                         "(for example jonathan)")
    return name


class JoinError(StartError):
    """A plain reason the command cannot go on; printed as one line, exit 1."""


class JoinHome(Home):
    join = property(lambda s: s.root / "join.json")
    requests = property(lambda s: s.shared / "joins")
    slips = property(lambda s: s.shared / "slips")


def group4(key_id: str) -> str:
    return " ".join(key_id[i:i + 4] for i in range(0, len(key_id), 4))


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    if not sshkeys.is_login(data["github"]):
        raise JoinError(f"the join request for {name} names {data['github']!r}, which is not a GitHub login; "
                        "it is ignored")
    try:
        check_person(data["person"])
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
