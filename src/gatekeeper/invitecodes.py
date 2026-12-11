"""The invite pieces the page and the Terminal command share: the invite code, the owner's `join.json`, the check on a
join request. It is offline and never reaches the GitHub code (`githubkeys`, `githubadmit`) or the Terminal commands
(`cli`, `join`, `start`), so the always-on gatekeeper's modules can reach it. `join` and `start` import these names back."""

import base64
import binascii
import contextlib
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import copy as copy_mod, keys, release as release_mod, slips, sshkeys
from . import oscompat
from .copy import COPY_NAME, Copy
from .name import PRODUCT_NAME
from .schema import COPY_NAME_MAX

REPO = Path(__file__).resolve().parents[2]
JOIN_SCRIPT = REPO / "join"
PRODUCT_FOLDER = "All-Nighter"   # the installer's default project folder under the home
COPY_SUFFIX = "-laptop"
HELPER_SUFFIX = "-helper"
PERSON_MAX = COPY_NAME_MAX - len(COPY_SUFFIX)  # so that "<person>-laptop" is a copy name
CODE_PREFIX = "rj1"            # "rj" and the format version
GIT_CODE_PREFIX = "rj2"        # a code that also carries the transport (git) and the repo address
LEGACY_PREFIX = "relate/"      # the branch prefix of a home made before the prefix was kept, and of an rj2 code without one
DEFAULT_PREFIX = "all-nighter/records/"   # the branch prefix of a new team: each laptop's records are on `<prefix><copy>`
BRANCH_PREFIX = re.compile(r"[a-z][a-z0-9-]{0,30}/(?:[a-z][a-z0-9-]{0,30}/){0,2}")
NAME_MAX = 23                  # a copy name here: "<name>-helper" is then a name `gatekeeper.session` can play back
GITHUB_FIELDS = ("person", "person_key", "github")   # the part of a request that asks for a GitHub person
HEX16, HEX64 = re.compile(r"\A[0-9a-f]{16}\Z"), re.compile(r"\A[0-9a-f]{64}\Z")
INSTALL_URL = "https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh"
INVITES_DIR = "invites"        # in the shared folder: the invite files for people who sign in with GitHub
LINE_MAX = 4096                # the longest line `parse_join_line` reads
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
    bridge = property(lambda s: s.root / "bridge.json")   # git mode: the bridge's process id
    plan = property(lambda s: s.root / "plan.git")        # git mode: the bridge's bare repository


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


def check_git_address(url: str) -> str:
    """The repo address the bridge will use, or a StartError in plain words (the bridge refuses the same ones)."""
    if not url or url.startswith("-") or re.search(r"[\s\x00-\x1f]", url):
        raise StartError("the repo address is not one this can use (empty, or with spaces or a leading dash); "
                         "nothing was made")
    url = re.sub(r"(?i)\A(https?://)[^/@:]+@", r"\1", url)   # a plain username is dropped: the person's own git login is used
    if re.match(r"(?i)(https?|git|ftp)://[^/]*@", url) or re.match(r"(?i)ssh://[^/@]*:[^/@]*@", url):
        raise StartError("the repo address holds a password or a token (user:token@); the bridge uses "
                         "your own git login, so set the project's origin to the plain address and run again. "
                         "Nothing was made")
    return url


def command_of(pid) -> str | None:
    """The command line of a running process, or None (a number that is not a process id, or no such process)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    return oscompat.process_command(pid)


def bridge_pid(home: Home, reader=None) -> int | None:
    """The git-mode bridge's process id, from `bridge.json` in the home: the file says up and `ps` shows
    `bridge.py` with this home's git store. `reader` is the way to read a process's command line (`command_of`)."""
    try:
        state = read_json(home.bridge)
    except StartError:
        return None
    if not state or state.get("up") is not True:
        return None
    cmd = (reader or command_of)(state.get("pid"))
    ok = cmd and "bridge.py" in cmd and f"--git-store {home.plan} " in cmd + " "
    return state["pid"] if ok else None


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
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | getattr(os, "O_BINARY", 0))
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


def request_id_v1(helper_b64: str, github: dict | None) -> str:
    """The id an older version of join computed; kept only to recognise an older request."""
    if github is None:
        return keys.key_id(public_from_b64(helper_b64))
    body = "\n".join(["relate-join-request-v1", helper_b64, *(github[f] for f in GITHUB_FIELDS)])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def request_id(helper_b64: str, github: dict | None, *, owner_b64: str, invite: str, copy: str,
               kinds_sha256: str) -> str:
    """The id the joining machine reads out and the owner is asked about: 16 hex characters of the SHA-256 of
    the owner key, the invite, the copy name, the kinds file's fingerprint, the helper key and (for a GitHub
    request) the person, her carrier key and her login, so a request or an invite changed on the way (another
    owner key, a swapped person key) shows another id."""
    body = "\n".join(["relate-join-request-v2", owner_b64, invite, copy, kinds_sha256, helper_b64,
                      *(github[f] for f in GITHUB_FIELDS if github is not None)])
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def check_name(name) -> str:
    if not isinstance(name, str) or not COPY_NAME.fullmatch(name) or len(name) > NAME_MAX:
        raise JoinError(f"{name!r} is not a name this can use for the new copy: lowercase letters, digits and "
                        f"hyphens, starting with a letter, at most {NAME_MAX} characters (longer names cannot "
                        "be played back by gatekeeper.session). Nothing was made")
    return name


def _checksum(body: str) -> str:
    return hashlib.sha256(body.encode("ascii")).hexdigest()[:4]


def parse_code(text: str) -> dict:
    parts = (text or "").strip().split(".")
    bad = JoinError("that is not a join code; copy the whole line the owner's `join invite` printed "
                    "(it starts rj1.). Nothing was made")
    if len(parts) != 6 or not parts[0].startswith("rj"):
        raise bad
    if parts[0] not in (CODE_PREFIX, GIT_CODE_PREFIX):
        raise JoinError("this code is from a different version of join; ask the owner for a new code made on "
                        "the same All-Nighter release as this one. Nothing was made")
    if parts[5] != _checksum(".".join(parts[:5])):
        raise JoinError("the code does not check out (a character is wrong or missing); copy it again from the "
                        "owner. Nothing was made")
    prefix, key, kinds_sha, name, invite = parts[:5]
    invite, team_release, owner_copy = _split_release(invite, prefix == GIT_CODE_PREFIX)
    repo = branch_prefix = None
    if prefix == GIT_CODE_PREFIX:
        invite, colon, rest = invite.partition(":git:")
        rest, _colon, pre = rest.partition(":")
        try:
            repo = base64.urlsafe_b64decode(rest + "=" * (-len(rest) % 4)).decode("utf-8") if colon and rest else None
            branch_prefix = check_prefix(base64.urlsafe_b64decode(pre + "=" * (-len(pre) % 4)).decode("ascii")) if pre else LEGACY_PREFIX
            if repo is not None:
                check_git_address(repo)
        except (binascii.Error, ValueError):
            raise bad from None
        except StartError:
            raise JoinError("the repo address in the code is not one this can use; ask the owner for a new "
                            "code. Nothing was made") from None
        if repo is None:
            raise bad
    try:
        raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
        owner = Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError):
        raise bad from None
    if not HEX64.fullmatch(kinds_sha) or not HEX16.fullmatch(invite):
        raise bad
    return {"owner_public": owner, "owner_b64": keys.public_key_b64(owner), "kinds_sha256": kinds_sha,
            "copy": check_name(name), "invite": invite, "transport": "git" if repo else "folder", "repo": repo,
            "prefix": branch_prefix if repo else None, "release": team_release, "owner_copy": owner_copy}


def _split_release(invite_part: str, git: bool) -> tuple[str, str | None, str | None]:
    """`<rest>:rel:<release in hex>:<owner copy>` (an rj2 code) or `<invite id>_<release in hex>_<owner copy>` (an rj1
    code: the installer's check lets an rj1 code hold no colon) as `(rest, release, owner copy)`; a part with neither is
    `(part, None, None)` (a code made before codes named the release). A release that is not a tag or a full commit id,
    or an owner copy that is not a copy name, makes the code unreadable."""
    sep = ":rel:" if git else "_"
    rest, colon, tail = invite_part.partition(sep)
    if not colon:
        return invite_part, None, None
    raw, _colon, owner = tail.partition(":" if git else "_")
    try:
        ref = bytes.fromhex(raw).decode("ascii")
        if not release_mod.is_ref(ref):
            raise ValueError(ref)
        return rest, ref, check_name(owner)
    except (ValueError, UnicodeDecodeError, JoinError):
        raise JoinError("that is not a join code; copy the whole line the owner's `join invite` printed "
                        "(it starts rj1.). Nothing was made") from None


def own_release() -> str | None:
    """This kit's release name for an invite (`release.ref_of`), or None when the folder is not a git checkout."""
    try:
        return release_mod.ref_of()
    except RuntimeError:
        return None


def team_release_fields(copy: Copy) -> dict:
    """The `release` and `owner_copy` keyword arguments of `make_code` for an invite this owner copy makes: this kit's
    release and this copy's name, or nothing when the kit cannot be named (a folder that is not a git checkout)."""
    ref = own_release()
    return {} if ref is None else {"release": ref, "owner_copy": copy.name}


PS_UNSAFE = re.compile(r"[\s\"'`$&|;<>()^%,{}\[\]@#]")   # the same characters `cli.shell_quote` quotes for PowerShell


def _windows_script_command(script) -> str:
    """`cli.script_command` on Windows, copied here because `cli` reaches far more than this offline module may
    (see the top of this file): the `.cmd` twin for a script with no suffix, PowerShell quoting, and `& ` ahead of a quoted path."""
    shown = str(script)
    if not Path(shown).suffix:
        shown += ".cmd"
    if PS_UNSAFE.search(shown):
        return "& \"" + shown.replace("`", "``").replace("\"", "`\"").replace("$", "`$") + "\""
    return shown


def script_line(home: Path | None = None) -> str:
    """The `join` script as the line for the other machine shows it: `~/All-Nighter/join` when the repo is under
    the owner's home (the path is the owner's, so a teammate's own folder is what they type instead), else
    the full path. On Windows, the `join.cmd` command a PowerShell user pastes."""
    if oscompat.IS_WINDOWS:
        return _windows_script_command(JOIN_SCRIPT)
    home = Path.home() if home is None else home
    join_script = JOIN_SCRIPT
    try:
        if (home / PRODUCT_FOLDER).resolve() == REPO:   # an old install in ~/Relate is reached through the ~/All-Nighter link
            join_script = home / PRODUCT_FOLDER / "join"
    except OSError:
        pass
    try:
        rel = join_script.relative_to(home)
    except ValueError:
        return shlex.quote(str(JOIN_SCRIPT))
    return "~/" + shlex.quote(str(rel)) if str(rel) != "." else shlex.quote(str(JOIN_SCRIPT))


def install_script_line(home: Path | None = None) -> str:
    """The kit's `install.sh` as `script_line` shows `join` (`~/All-Nighter/install.sh`, else the full path).
    On Windows, the `install.ps1` command a PowerShell user pastes."""
    if oscompat.IS_WINDOWS:
        return _windows_script_command(REPO / "install.ps1")
    line = script_line(home)
    return line[:-5] + "install.sh'" if line.endswith("join'") else line[:-4] + "install.sh"


def check_prefix(prefix) -> str:
    """The branch prefix itself (`relate/`, `all-nighter/records/`), or a StartError in one line."""
    if not isinstance(prefix, str) or not BRANCH_PREFIX.fullmatch(prefix):
        raise StartError("the branch prefix is not one this can use (lowercase words joined by hyphens, each ending in a slash)")
    return prefix


def make_code(owner_public: Ed25519PublicKey, kinds_sha256: str, copy_name: str, invite: str,
              repo: str | None = None, prefix: str | None = None, release: str | None = None,
              owner_copy: str | None = None) -> str:
    """`rj1.<owner public key, base64url>.<sha256 of kinds.toml>.<new copy name>.<invite id>.<check>`:
    plain text, nothing secret. The last four characters catch a mistyped or cut code. With `repo` (git mode)
    the code is `rj2.` and the invite part reads `<invite id>:git:<repo address, base64url>`: the same six
    parts, so a reader that knows only rj1 refuses it by its version, in plain words. A `prefix` other than
    `relate/` (the branch prefix of the team's records, `all-nighter/records/` for a new team) follows the address
    as `:<prefix, base64url>`; without it the code means `relate/`. With `release` (the owner's kit's `release.ref_of`:
    a tag or a full commit id) and `owner_copy` (the owner's copy name) the invite part ends `:rel:<release in
    hex>:<owner copy>` (an rj1 code: `_<release in hex>_<owner copy>`), so the joining kit can bring itself to the team's release; a code without them still
    reads."""
    raw = keys._raw(owner_public)
    key = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    if release is not None:
        if not release_mod.is_ref(release) or owner_copy is None:
            raise StartError("a release in a code is a release tag or a full commit id, and comes with the owner's copy name")
        tail = (":rel:" if repo is not None else "_") + release.encode("ascii").hex() + (":" if repo is not None else "_") + check_name(owner_copy)
    else:
        tail = ""
    if repo is None:
        body = ".".join([CODE_PREFIX, key, kinds_sha256, copy_name, invite + tail])
    else:
        where = base64.urlsafe_b64encode(repo.encode("utf-8")).decode("ascii").rstrip("=")
        if prefix is not None and prefix != LEGACY_PREFIX:
            where += ":" + base64.urlsafe_b64encode(check_prefix(prefix).encode("ascii")).decode("ascii").rstrip("=")
        body = ".".join([GIT_CODE_PREFIX, key, kinds_sha256, copy_name, f"{invite}:git:{where}{tail}"])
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


def request_problem(raw: bytes, name: str, invite: str, kinds_sha256: str, owner_b64: str) -> tuple[dict, Ed25519PublicKey]:
    """The checks on a join request (a JoinError says what is wrong): it names this copy, helper, invite and
    kinds file, and holds a real public key whose key id (which covers this owner key) it states correctly."""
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
                        "other machine must be on the same release as this one (docs/releases.md). It is ignored")
    key = public_from_b64(data["key"])
    github_problem(data, name)
    github = {f: data[f] for f in GITHUB_FIELDS} if "github" in data else None
    if data["key_id"] != request_id(data["key"], github, owner_b64=owner_b64, invite=data["invite"],
                                    copy=data["copy"], kinds_sha256=data["kinds_sha256"]):
        if data["key_id"] == request_id_v1(data["key"], github):
            # stand-in words (picks page)
            raise JoinError(f"the join request for {name} was made by an older version of join; the other "
                            "machine must be on the same release as this one. It is ignored")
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
        oscompat.flock(lock, oscompat.LOCK_EX)   # released when the file closes
        state = read_owner_state(home)
        state["invites"][name] = entry
        tmp = home.join.with_name(f".{home.join.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            oscompat.replace(tmp, home.join)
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


def person_problem(data: dict, expected_person: str | None, home: JoinHome, name: str) -> None:
    """A request must name the person the invite was made for (exactly); an invite that names no person lets any
    person through. Refused before a word is asked or a slip made."""
    if expected_person is None:
        return
    got = data.get("person")
    if got == expected_person:
        return
    got = got if isinstance(got, str) else "no person"
    # stand-in words (picks page)
    raise JoinError(f"This invite is for the person {expected_person}, but the request names {got}. Nothing was "
                    f"signed. Delete {home.requests / (name + '.json')} and ask them to run join again with the "
                    "line as sent.")


def install_line(code: str, name: str, entry: dict) -> str:
    """The one line that installs the kit and the app on the other machine and joins with the code (the same
    ` --github LOGIN --person NAME` as `invite_line`)."""
    team = parse_code(code)["release"]
    line = f"curl -fsSL {INSTALL_URL} | bash -s -- " + (f"--release {team} " if team else "") + f"--join {code}"
    if entry.get("github"):
        line += f" --github {entry['github']} --person {entry.get('person') or name}"
    return line


def projectless_home() -> Path:
    """Where a laptop with no project folder keeps its join home (it follows `HOME`, read at call time)."""
    return Path.home() / ".local" / "share" / PRODUCT_NAME / "no-project"


# ---- reading a line the owner sent, for the desktop app ----------------------------------------------------

LINE_WORDS = {
    # stand-in words (picks page)
    "empty": "Paste the line or the code the owner sent.",
    # stand-in words (picks page)
    "long": "That is too long to be the line the owner sent. Paste only the line or the code.",
    # stand-in words (picks page)
    "lines": "Paste one line only: the line or the code the owner sent.",
    # stand-in words (picks page)
    "chars": "That line has something in it that a join line never has. Paste it again as the owner sent it.",
    # stand-in words (picks page)
    "not_join": "That is not a line the owner's invite makes. Paste the line or the code as sent.",
    # stand-in words (picks page)
    "two_codes": "That has more than one code in it. Paste one line with one code.",
    # stand-in words (picks page)
    "unknown_flag": "That line has a part this does not know ({flag}). Paste it again as the owner sent it.",
    # stand-in words (picks page)
    "no_value": "{flag} needs a value after it, and the line has none. Paste it again as the owner sent it.",
    # stand-in words (picks page)
    "repeated_flag": "{flag} is in that line twice. Paste it again as the owner sent it.",
    # stand-in words (picks page)
    "pair": "A GitHub login and a person name go together; the line has only one of them.",
    # stand-in words (picks page)
    "login": "{login!r} is not a GitHub login.",
}


def _line_error(key: str, **fields) -> JoinError:
    return JoinError(LINE_WORDS[key].format(**fields))


def _program_is_join(token: str) -> bool:
    return token.rsplit("/", 1)[-1] == "join"


_BAD_CHARS = (";", "&", "`", "$(", ">", "<", "|")
_WIN_QUOTED = re.compile(r'(?:&\s*)?"([^"`$]+)"(?:\s+(.*))?', re.DOTALL)


def _windows_join_tokens(text: str) -> list[str] | None:
    """The tokens of the join line `script_line` prints on Windows (`C:\\x\\join.cmd CODE ...`, or PowerShell's
    `& "C:\\a b\\join.cmd" CODE ...`), as `["--join", ...]`; None for any other text, which then goes through the
    ordinary checks (so every `&` that is not that leading one is still refused). The program's last path part, split on
    `/` or `\\`, must be `join` or `join.cmd`."""
    quoted = _WIN_QUOTED.fullmatch(text)
    if quoted:
        program, rest = quoted.group(1), quoted.group(2) or ""
    elif text.startswith("&"):
        return None
    else:
        program, _, rest = text.partition(" ")
        if "\\" not in program and not program.lower().endswith(".cmd"):
            return None   # a POSIX line: read as before
    if re.split(r"[\\/]", program)[-1].lower() not in ("join", "join.cmd"):
        return None
    if any(c in rest for c in _BAD_CHARS):
        return None
    try:
        return ["--join", *shlex.split(rest)]
    except ValueError:
        return None


def _install_tokens(text: str) -> list[str] | None:
    """The tokens after `bash -s --` of an install line (`curl -fsSL URL | bash -s -- --join CODE ...`), or None
    when the text has a `|` that is not that line's one."""
    left, bar, right = text.partition("|")
    if not bar or "|" in right:
        return None
    try:
        before, after = shlex.split(left), shlex.split(right)
    except ValueError:
        return None
    if before != ["curl", "-fsSL", INSTALL_URL] or after[:3] != ["bash", "-s", "--"]:
        return None
    after = after[3:]
    if after[:1] == ["--release"]:   # the release the line installs: the code names it too, which is what is used
        if len(after) < 2 or not release_mod.is_ref(after[1]):
            return None
        after = after[2:]
    if after[:1] != ["--join"]:
        return None
    return after


def parse_join_line(text: str) -> dict:
    """What the owner sent, as the desktop app gets it pasted: a bare code, a join line (`join CODE`, then maybe
    `--github LOGIN --person NAME`) or an install line. Never run by a shell: only read by `shlex.split`.
    Answers `{"code", "github", "person", "copy"}`; a JoinError says in one line what is wrong."""
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise _line_error("empty")
    if len(text) > LINE_MAX:
        raise _line_error("long")
    if "\n" in text or "\r" in text:
        raise _line_error("lines")
    win = _windows_join_tokens(text)
    if win is None and any(c in text for c in (";", "&", "`", "$(", ">", "<")):
        raise _line_error("chars")
    if win is not None:
        tokens = win
    elif "|" in text:
        tokens = _install_tokens(text)
        if tokens is None:
            raise _line_error("chars")
    else:
        try:
            tokens = shlex.split(text)
        except ValueError:
            raise _line_error("chars") from None
        if tokens and _program_is_join(tokens[0]):
            tokens = ["--join", *tokens[1:]]
        elif tokens and tokens[0].startswith("rj"):
            tokens = ["--join", *tokens]
        else:
            raise _line_error("not_join")
    # tokens now start with the marker `--join`, then the code and any flags
    codes, flags = [], {}
    rest = iter(tokens[1:])
    for token in rest:
        if not token.startswith("--"):
            codes.append(token)
            continue
        flag, equals, value = token.partition("=")
        if flag not in ("--github", "--person"):
            raise _line_error("unknown_flag", flag=flag)
        if flag in flags:
            raise _line_error("repeated_flag", flag=flag)
        if not equals:
            value = next(rest, "")
            if not value or value.startswith("--"):   # the next flag is not this flag's value
                raise _line_error("no_value", flag=flag)
        flags[flag] = value
    if len(codes) != 1:
        raise _line_error("two_codes" if codes else "not_join")
    parsed = parse_code(codes[0])
    github, person = flags.get("--github"), flags.get("--person")
    if (github is None) != (person is None):
        raise _line_error("pair")
    if github is not None:
        if not sshkeys.is_login(github):
            raise _line_error("login", login=github)
        try:
            check_person(person)
        except StartError as e:
            raise JoinError(str(e)) from None
    owner = parsed["owner_copy"]   # the code carries the owner's copy name: `<person>-laptop` for a kit made by start
    if owner and owner.endswith(COPY_SUFFIX) and len(owner) > len(COPY_SUFFIX):
        owner = owner[:-len(COPY_SUFFIX)]
    return {"code": codes[0], "github": github, "person": person, "copy": parsed["copy"], "owner": owner}


# ---- the invite file: how a GitHub invite reaches the other machine through the shared folder ------------

MADE_AT = re.compile(r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
FUTURE_SLACK = 5 * 60          # seconds an invite's `made_at` may be ahead of this machine's clock


def invite_file_name(github: str, invite: str) -> str:
    return f"{github.lower()}.{invite}.json"


def _invites_folder(shared_dir: Path) -> Path | None:
    """`<shared>/invites` when it is a real folder (not a link); None when it is not there; a JoinError otherwise."""
    folder = Path(shared_dir) / INVITES_DIR
    try:
        mode = os.lstat(folder).st_mode
    except FileNotFoundError:
        return None
    except OSError as e:
        raise JoinError(f"{folder} cannot be read ({e.strerror})") from None
    if not stat.S_ISDIR(mode):
        raise JoinError(f"{folder} is not a folder (a link or a file); nothing was written")
    return folder


def publish_invite(shared_dir: Path, code: str, entry: dict, owner_person: str | None) -> Path:
    """Write the invite for a GitHub person into `<shared>/invites/`, where the person's app finds it (the same
    code the owner sends, nothing secret). Files there are only ever added: the same bytes again is a no-op, other
    bytes under the same name are left alone and refused."""
    github = entry.get("github")
    if not sshkeys.is_login(github):
        raise JoinError("an invite file is only made for an invite made for a GitHub login; nothing was written")
    parsed = parse_code(code)
    data = {"v": 1, "code": code, "github": github, "person": entry.get("person") or parsed["copy"],
            "owner": owner_person, "made_at": entry.get("created_at")}
    raw = (json.dumps(data, sort_keys=True) + "\n").encode("utf-8")
    folder = _invites_folder(shared_dir)
    if folder is None:
        Path(shared_dir).mkdir(parents=True, exist_ok=True)
        folder = Path(shared_dir) / INVITES_DIR
        folder.mkdir(exist_ok=True)
        folder = _invites_folder(shared_dir)
    path = folder / invite_file_name(github, parsed["invite"])
    if os.path.lexists(path):
        if os.path.islink(path) or read_small(path) != raw:
            raise JoinError(f"{path} already holds a different invite; it was left as it is (files there are "
                            "only ever added)")
        return path
    tmp = folder / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_bytes(raw)
        oscompat.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return path


def _invite_from(path: Path, login: str, kinds_sha256: str, now: datetime) -> dict | None:
    """One invite file's answer, or None when it is not a good invite for `login` (the file is untrusted)."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        raw = read_small(path)
        data = json.loads(raw.decode("utf-8")) if raw is not None else None
    except (OSError, JoinError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != 1:
        return None
    github, person, owner, made_at = (data.get(k) for k in ("github", "person", "owner", "made_at"))
    try:
        if not isinstance(data.get("code"), str):
            return None
        code = parse_code(data["code"])
        if not isinstance(person, str):
            return None
        check_person(person)
        if owner is not None:
            check_person(owner)
    except StartError:
        return None
    if code["kinds_sha256"] != kinds_sha256 or not sshkeys.is_login(github) or github.lower() != login.lower():
        return None
    if path.name != invite_file_name(github, code["invite"]):
        return None
    if not isinstance(made_at, str) or not MADE_AT.fullmatch(made_at):
        return None
    try:
        made = datetime.strptime(made_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if (made - now).total_seconds() > FUTURE_SLACK:
        return None
    return {"code": data["code"], "github": github, "person": person, "owner": owner, "made_at": made_at,
            "copy": code["copy"], "invite": code["invite"], "file": path}


def find_invites(shared_dir: Path, login: str, kinds_sha256: str) -> list[dict]:
    """The good invites in `<shared>/invites/` for the GitHub login (any case) and this kinds file, newest first.
    A bad file is skipped, never raised."""
    try:
        folder = _invites_folder(shared_dir)
    except JoinError:
        return []
    if folder is None:
        return []
    now = datetime.now(timezone.utc)
    out = []
    try:
        names = sorted(p for p in os.listdir(folder) if p.endswith(".json"))
    except OSError:
        return []
    for name in names:
        found = _invite_from(folder / name, login, kinds_sha256, now)
        if found is not None:
            out.append(found)
    out.sort(key=lambda d: d["made_at"], reverse=True)   # stable: ties stay in file-name order
    return out
