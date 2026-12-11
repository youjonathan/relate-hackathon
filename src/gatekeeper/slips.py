"""Permission slips: what each helper may write, signed by the owner.

A slip is a TOML file plus a detached signature file (`<name>.toml.sig`). `check`
turns a slip, a helper, an action and the store's facts into a `Verdict`. Default
is deny. Nothing here talks to Relate.
"""

import base64
import binascii
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import keys, passkeys, sshkeys
from .actions import (
    Action, AddIfAbsent, AddItem, AddLink, EditField, Facts, RemoveItem, RemoveLink,
)
from .kinds import Kinds
from .schema import RESERVED_FIELDS, SHOP

HELPER_NAME = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")

# The signer name of the owner's own records (settlements). No helper may be called this:
# a slip naming it is rejected.
OWNER = "owner"
HEADLINE_MAX = 60

_NAME = r"[A-Za-z][A-Za-z0-9_]*"
_ADD = re.compile(rf"add ({_NAME}) \(([^()]*)\)")
_EDIT = re.compile(rf"edit(?: (own))? ({_NAME}) \(([^()]*)\)")
_REMOVE = re.compile(rf"remove(?: (own))? ({_NAME})")
_LINK = re.compile(rf"(link|unlink) ({_NAME}) ({_NAME}) ({_NAME})")


class SlipError(Exception):
    """A slip that cannot be used; the message says why."""


@dataclass(frozen=True)
class Grant:
    verb: str  # add, edit, remove, link, unlink
    kind: str | None = None  # add / edit / remove
    from_kind: str | None = None  # link / unlink
    link: str | None = None
    to_kind: str | None = None
    fields: tuple[str, ...] = ()
    own: bool = False

    def line(self) -> str:
        fields = ", ".join(sorted(self.fields))
        own = "own " if self.own else ""
        match self.verb:
            case "add":
                return f"add {self.kind} ({fields})"
            case "edit":
                return f"edit {own}{self.kind} ({fields})"
            case "remove":
                return f"remove {own}{self.kind}"
            case _:
                return f"{self.verb} {self.from_kind} {self.link} {self.to_kind}"


@dataclass(frozen=True)
class Slip:
    helper: str
    version: int
    grants: tuple[Grant, ...]
    source: bytes
    signer_key_id: str
    key: Ed25519PublicKey | None = None  # the helper's public key, if the slip names one
    key_id: str | None = None
    copy: str | None = None  # the one copy this helper's key is bound to (a key needs it)
    blocked: bool = False  # only in `SlipBook.history`: two different slips share this version
    passkey: str | None = None  # a person's passkey public key (SPKI DER, base64url)
    credential: str | None = None  # that passkey's credential id (base64url)
    origin: str | None = None  # the page origin the person signs from
    passkey_fingerprint: str | None = None  # `passkeys.key_fingerprint` of the passkey
    github: str | None = None  # a person's GitHub login (the GitHub form of a person's slip)
    github_id: str | None = None  # that account's numeric id, as digits
    github_key: str | None = None  # the person's signing key, `ssh-ed25519 <base64>`
    github_from: int | None = None  # a switched person's first GitHub-signed record number on `copy`

    @property
    def is_person(self) -> bool:
        """True for a person's slip, in either form: it carries a passkey or a GitHub key."""
        return self.passkey is not None or self.github is not None

    @property
    def form(self) -> str | None:
        """"passkey" or "github" for a person's slip, None for a helper's."""
        return "github" if self.github is not None else \
            "passkey" if self.passkey is not None else None

    @property
    def github_fingerprint(self) -> str | None:
        """`sshkeys.key_fingerprint` of the GitHub key, None for any other slip."""
        return sshkeys.key_fingerprint(self.github_key) if self.github_key else None

    def is_login(self, login: str) -> bool:
        """Whether this is the GitHub-form slip of `login` (logins compare without case)."""
        return self.github is not None and isinstance(login, str) \
            and self.github.lower() == login.lower()


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    helper: str
    slip_version: int | None
    headline: str
    reason: str
    matched: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()


# ---- parsing ---------------------------------------------------------------

def _parse_fields(kind: str, raw: str, line: str, kinds: Kinds) -> tuple[str, ...]:
    names = [n.strip() for n in raw.split(",")]
    if not raw.strip() or any(not n for n in names):
        raise SlipError(f'bad line "{line}": field list is empty or has a blank name')
    if len(set(names)) != len(names):
        raise SlipError(f'bad line "{line}": a field is listed twice')
    for n in names:
        if n in RESERVED_FIELDS:
            raise SlipError(f'bad line "{line}": field "{n}" is set only by All-Nighter')
        if n not in kinds.fields[kind]:
            raise SlipError(f'bad line "{line}": {kind} has no field "{n}"')
    return tuple(sorted(names))


def _need_kind(kind: str, line: str, kinds: Kinds) -> None:
    if kind not in kinds.fields:
        raise SlipError(f'bad line "{line}": unknown kind "{kind}"')


def _a(noun: str) -> str:
    """`noun` with "a" or "an" before it."""
    return f"{'an' if noun[:1].lower() in 'aeiou' else 'a'} {noun}"


def _not_signed_kind(kind: str, line: str, kinds: Kinds) -> None:
    if kind in kinds.signed_kinds:
        raise SlipError(f'bad line "{line}": only a person\'s signed change may add {_a(kind)}, '
                        "so no slip line can grant it")


def parse_grant(line: str, kinds: Kinds = SHOP) -> Grant:
    """Parse one grant string; any problem raises SlipError naming the line."""
    if not isinstance(line, str):
        raise SlipError(f"bad line {line!r}: a grant must be a string")
    if kinds.add_only and (m := re.match(r"(edit|remove|unlink)\b", line)):
        raise SlipError(f'bad line "{line}": {kinds.name} records are only ever added, '
                        f'so no slip can grant "{m[1]}"')
    if m := _ADD.fullmatch(line):
        _need_kind(m[1], line, kinds)
        _not_signed_kind(m[1], line, kinds)
        return Grant("add", kind=m[1], fields=_parse_fields(m[1], m[2], line, kinds))
    if m := _EDIT.fullmatch(line):
        _need_kind(m[2], line, kinds)
        return Grant("edit", kind=m[2], fields=_parse_fields(m[2], m[3], line, kinds),
                     own=m[1] is not None)
    if m := _REMOVE.fullmatch(line):
        _need_kind(m[2], line, kinds)
        return Grant("remove", kind=m[2], own=m[1] is not None)
    if m := _LINK.fullmatch(line):
        verb, a, link, b = m.groups()
        _need_kind(a, line, kinds)
        _need_kind(b, line, kinds)
        if link not in kinds.links:
            raise SlipError(f'bad line "{line}": unknown link type "{link}"')
        if (a, b) not in kinds.links[link]:
            raise SlipError(f'bad line "{line}": {link} cannot join {a} to {b}')
        if (link, a, b) in kinds.signed_links:
            raise SlipError(f'bad line "{line}": only a person\'s signed change may {verb} '
                            f'{link} from {a} to {b}, so no slip line can grant it')
        return Grant(verb, from_kind=a, link=link, to_kind=b)
    raise SlipError(f'bad line "{line}": not a grant in the slip grammar')


def _parse_key(text: object) -> Ed25519PublicKey:
    """The helper's public key: base64 of the raw 32 bytes; anything else rejects the slip."""
    if not isinstance(text, str):
        raise SlipError("slip: key must be a string (base64 of a 32-byte Ed25519 public key)")
    try:
        raw = base64.b64decode(text, validate=True)
        if len(raw) != 32:
            raise ValueError
        return Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError):
        raise SlipError(
            "slip: key is not the base64 of a 32-byte Ed25519 public key") from None


_ORIGIN = re.compile(r"\Ahttps?://localhost(?::([1-9][0-9]{0,4}))?\Z")


def _parse_passkey_lines(data: dict) -> tuple[str, str, str, str]:
    """The three person lines, checked: (passkey, credential, origin, fingerprint)."""
    names = ("passkey", "credential", "origin")
    present = [n for n in names if n in data]
    if present and len(present) != len(names):
        raise SlipError("slip: passkey, credential and origin go together; missing "
                        f"{[n for n in names if n not in data]}")
    for n in names:
        if not isinstance(data[n], str) or not data[n]:
            raise SlipError(f"slip: {n} must be text")
    try:
        der = passkeys.b64u_decode(data["passkey"], "passkey")
        credential = passkeys.b64u_decode(data["credential"], "credential")
    except passkeys.PasskeyError as e:
        raise SlipError(f"slip: {e}") from None
    if not passkeys.is_p256_key(der):
        raise SlipError("slip: passkey is not a P-256 public key in SubjectPublicKeyInfo form")
    if not 1 <= len(credential) <= 1023:
        raise SlipError("slip: credential must be 1 to 1023 bytes")
    m = _ORIGIN.fullmatch(data["origin"])
    if m is None or (m[1] is not None and int(m[1]) > 65535):
        raise SlipError("slip: origin must be exactly the page's origin on localhost, such as "
                        "\"http://localhost:8765\" (no path, no trailing slash)")
    if (data["origin"].startswith("http:") and m[1] == "80") or \
            (data["origin"].startswith("https:") and m[1] == "443"):
        raise SlipError("slip: origin must leave out a default port (browsers never write "
                        ":80 for http or :443 for https in an origin), or the person could "
                        "never sign")
    return data["passkey"], data["credential"], data["origin"], passkeys.key_fingerprint(der)


_GITHUB_ID = re.compile(r"[1-9][0-9]{0,19}")


def _parse_github_lines(data: dict) -> tuple[str, str, str]:
    """The three GitHub lines, checked: (login, numeric id, key)."""
    names = ("github", "github_id", "github_key")
    if (missing := [n for n in names if n not in data]):
        raise SlipError(f"slip: github, github_id and github_key go together; missing {missing}")
    for n in names:
        if not isinstance(data[n], str) or not data[n]:
            raise SlipError(f"slip: {n} must be text")
    if not sshkeys.is_login(data["github"]):
        raise SlipError("slip: github must be a GitHub login (1 to 39 letters, digits and "
                        "single hyphens, none at either end)")
    if not _GITHUB_ID.fullmatch(data["github_id"]):
        raise SlipError("slip: github_id must be the account's number, digits only")
    try:
        sshkeys.parse_openssh_ed25519(data["github_key"])
    except sshkeys.SshKeyError as e:
        raise SlipError(f"slip: github_key is {e}") from None
    return data["github"], data["github_id"], data["github_key"]


def _parse_github_from(data: dict) -> int | None:
    """The cut-off line of a switched person's slip: the first record number on the person's
    copy that must be GitHub-signed (digits, from 1); records before it were signed by the
    passkey. Only a GitHub slip may carry it."""
    if "github_from" not in data:
        return None
    text = data["github_from"]
    if "github" not in data:
        raise SlipError("slip: github_from goes only with the GitHub lines")
    if not isinstance(text, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", text):
        raise SlipError("slip: github_from must be a record number, digits only, from 1")
    return int(text)


def parse_slip(source: bytes, signer_key_id: str = "", kinds: Kinds = SHOP) -> Slip:
    """Parse slip bytes (signature NOT checked here)."""
    try:
        data = tomllib.loads(source.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise SlipError(f"slip is not valid TOML: {e}") from None
    required = {"helper", "version", "allow"}
    optional = {"key", "copy", "passkey", "credential", "origin", "github", "github_id",
                "github_key", "github_from"}
    if not required <= data.keys() or not data.keys() <= required | optional:
        missing, extra = sorted(required - data.keys()), sorted(data.keys() - required - optional)
        raise SlipError(f"slip keys wrong: missing {missing}, unexpected {extra}")
    helper, version, allow = data["helper"], data["version"], data["allow"]
    if not isinstance(helper, str) or not HELPER_NAME.fullmatch(helper):
        raise SlipError("slip: helper must be a lowercase name like \"cloud-helper\"")
    if helper == OWNER:
        raise SlipError(f"slip: helper cannot be called {OWNER!r}; that name is reserved "
                        "for the owner's own records")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise SlipError("slip: version must be a whole number, 1 or more")
    if not isinstance(allow, list):
        raise SlipError("slip: allow must be a list of strings")
    grants = tuple(parse_grant(line, kinds) for line in allow)
    key = _parse_key(data["key"]) if "key" in data else None
    copy = data.get("copy")
    if "copy" in data and (not isinstance(copy, str) or not HELPER_NAME.fullmatch(copy)):
        raise SlipError("slip: copy must be a lowercase copy name like \"cloud\"")
    if key is not None and copy is None:
        raise SlipError("slip: a slip with a key must also name the copy the key signs for "
                        "(copy = \"...\")")
    cut = _parse_github_from(data)
    has_passkey = bool(data.keys() & {"passkey", "credential", "origin"})
    has_github = bool(data.keys() & {"github", "github_id", "github_key"})
    if has_passkey and has_github:
        raise SlipError("slip: a person's slip holds a passkey or a GitHub key, never both")
    person = _parse_passkey_lines(data) if has_passkey else (None, None, None, None)
    gh = _parse_github_lines(data) if has_github else (None, None, None)
    gh = (*gh, cut)
    if (person[0] is not None or gh[0] is not None) and (key is None or copy is None):
        raise SlipError("slip: a person's slip (with a passkey or a GitHub key) must also carry "
                        "the key and copy lines: the carrier key and the laptop the person "
                        "signs on")
    return Slip(helper, version, grants, source, signer_key_id, key,
                keys.key_id(key) if key is not None else None, copy, False, *person, *gh)


PERSON_ALLOW = ("add Choice (text, title)", "link Choice NEEDS Choice")


def person_slip_text(name: str, key_b64: str, copy: str, passkey: str, credential: str,
                     origin: str, kinds: Kinds = SHOP) -> str:
    """The unsigned text of a new person's slip (version 1): the carrier key, the copy the
    person signs on, the passkey lines, and only what a person adds beside a signed change.
    Parsed here, so a text that no copy could use is never returned (SlipError)."""
    if not isinstance(name, str) or not HELPER_NAME.fullmatch(name):
        raise SlipError("a person's name here is a lowercase name like \"jonathan\" (letters, "
                        "digits and hyphens)")
    for value in (key_b64, copy, passkey, credential, origin):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_=:/.+-]*", value):
            raise SlipError("a slip line holds a character that is not allowed there")
    allow = "".join(f'  "{g}",\n' for g in PERSON_ALLOW)
    text = (f'helper = "{name}"\nversion = 1\nkey = "{key_b64}"\ncopy = "{copy}"\n'
            f'passkey = "{passkey}"\ncredential = "{credential}"\norigin = "{origin}"\n'
            f"allow = [\n{allow}]\n")
    slip = parse_slip(text.encode("utf-8"), kinds=kinds)
    if not slip.is_person:
        raise SlipError("a person's slip needs a passkey")
    return text


def github_slip_text(name: str, key_b64: str, copy: str, login: str, github_id: str,
                     github_key: str, version: int = 1, kinds: Kinds = SHOP,
                     github_from: int | None = None) -> str:
    """The unsigned text of a person's slip in the GitHub form: the carrier key, the copy the
    person signs on, the three GitHub lines (the key text keeps its one space) and only what a
    person adds beside a signed change. Version 1 admits a new person; version N+1, with the
    carrier `key` and `copy` of the person's version N, switches an existing passkey person.
    Parsed here, so a text that no copy could use is never returned (SlipError)."""
    if not isinstance(name, str) or not HELPER_NAME.fullmatch(name):
        raise SlipError("a person's name here is a lowercase name like \"jonathan\" (letters, "
                        "digits and hyphens)")
    for value in (key_b64, copy, login, github_id, github_key):
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_=:/.+ -]*", value):
            raise SlipError("a slip line holds a character that is not allowed there")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise SlipError("slip: version must be a whole number, 1 or more")
    if github_from is not None and (isinstance(github_from, bool)
                                    or not isinstance(github_from, int) or github_from < 1):
        raise SlipError("slip: github_from must be a record number, 1 or more")
    cut = f'github_from = "{github_from}"\n' if github_from is not None else ""
    allow = "".join(f'  "{g}",\n' for g in PERSON_ALLOW)
    text = (f'helper = "{name}"\nversion = {version}\nkey = "{key_b64}"\ncopy = "{copy}"\n'
            f'github = "{login}"\ngithub_id = "{github_id}"\ngithub_key = "{github_key}"\n{cut}'
            f"allow = [\n{allow}]\n")
    slip = parse_slip(text.encode("utf-8"), kinds=kinds)
    if slip.form != "github":
        raise SlipError("a GitHub slip needs a GitHub login, id and key")
    return text


# ---- signing and loading ---------------------------------------------------

def _sig_path(toml_path: str | Path) -> Path:
    p = Path(toml_path)
    return p.with_name(p.name + ".sig")


def sign_slip(toml_path: str | Path, owner_private_key, kinds: Kinds = SHOP) -> Path:
    """The owner's action: write `<toml_path>.sig` over the exact file bytes."""
    try:
        source = Path(toml_path).read_bytes()
    except OSError as e:
        raise SlipError(f"cannot read slip {Path(toml_path).name}: {e.strerror}") from None
    parse_slip(source, kinds=kinds)  # never sign a slip that no copy could use
    sig = keys.sign(owner_private_key, source)
    out = _sig_path(toml_path)
    out.write_text(sig + "\n", newline="\n")  # LF on every system: the same name is the same bytes
    return out


def _load_bytes(source: bytes, signature_b64: str, owner_public_key,
                kinds: Kinds = SHOP) -> Slip:
    if not keys.verify(owner_public_key, source, signature_b64.strip()):
        raise SlipError("slip signature does not verify against the owner's key")
    return parse_slip(source, keys.key_id(owner_public_key), kinds)


def _read_pair(toml_path: str | Path) -> tuple[bytes, str]:
    p = Path(toml_path)
    sig = _sig_path(p)
    try:
        return p.read_bytes(), sig.read_text()
    except OSError as e:
        raise SlipError(
            f"cannot read slip {p.name} or its .sig file: {e.strerror}") from None
    except ValueError as e:  # UnicodeDecodeError: the .sig is not text
        raise SlipError(f"cannot read the .sig file of slip {p.name}: not valid text") from None


def load_slip(toml_path: str | Path, owner_public_key, kinds: Kinds = SHOP) -> Slip:
    source, sig = _read_pair(toml_path)
    return _load_bytes(source, sig, owner_public_key, kinds)


class SlipBook:
    """The newest valid slip per helper, and every valid slip seen as history."""

    def __init__(self, owner_public_key, kinds: Kinds = SHOP):
        self._owner = owner_public_key
        self._kinds = kinds
        self._slips: dict[str, Slip] = {}
        self._broken: dict[str, int] = {}  # helper -> version that conflicted
        # history: helper -> version -> {slip bytes: slip}; never read by a decision
        self._seen: dict[str, dict[int, dict[bytes, Slip]]] = {}

    def add(self, toml_path: str | Path) -> bool:
        source, sig = _read_pair(toml_path)
        return self.add_bytes(source, sig)

    def add_bytes(self, toml_bytes: bytes, signature_b64: str) -> bool:
        """True if the slip was stored; False if ignored (older or identical)."""
        return self._store(_load_bytes(toml_bytes, signature_b64, self._owner, self._kinds))

    def with_kinds(self, kinds: Kinds) -> "SlipBook":
        """A book of the very slips this one holds (their signatures were checked when they were
        added; no folder is read), read against `kinds`, a newer file that only adds. A slip that
        clashed stays clashed."""
        book = SlipBook(self._owner, kinds)
        for helper in sorted(self._seen):
            for version in sorted(self._seen[helper]):
                for source in sorted(self._seen[helper][version]):
                    old = self._seen[helper][version][source]
                    try:
                        book._store(parse_slip(source, old.signer_key_id, kinds))
                    except SlipError:
                        pass  # the same clash this book reported when it was loaded
        return book

    def _store(self, slip: Slip) -> bool:
        h = slip.helper
        self._seen.setdefault(h, {}).setdefault(slip.version, {})[slip.source] = slip
        if h in self._broken:
            if slip.version <= self._broken[h]:
                return False
            del self._broken[h]
        held = self._slips.get(h)
        if held is not None:
            if slip.version < held.version:
                return False
            if slip.version == held.version:
                if slip.source == held.source:
                    return False
                del self._slips[h]
                self._broken[h] = slip.version
                raise SlipError(
                    f"{h} has two different signed slips at version {slip.version}; "
                    "the helper is refused everything until a higher version arrives")
        self._slips[h] = slip
        return True

    def current(self, helper: str) -> Slip | None:
        return self._slips.get(helper)

    def helpers(self) -> list[str]:
        """Every helper with a valid slip in the history, sorted."""
        return sorted(self._seen)

    def history(self, helper: str) -> list[Slip]:
        """Every version seen for a helper, sorted by version. A version where two different
        signed slips clash is one entry (the clashing slip with the lowest bytes) with
        `blocked=True`. Decisions never read this; the same slips give the same list in any
        order they were added."""
        out = []
        for version, by_source in sorted(self._seen.get(helper, {}).items()):
            first = by_source[min(by_source)]
            out.append(replace(first, blocked=True) if len(by_source) > 1 else first)
        return out

    def conflict(self, helper: str) -> int | None:
        """The version at which two different signed slips clashed, if the helper is blocked."""
        return self._broken.get(helper)

    def check(self, helper: str, action: Action, facts: Facts) -> "Verdict":
        return check(self.current(helper), helper, action, facts,
                     conflict=self.conflict(helper), kinds=self._kinds)

    def load_dir(self, path: str | Path) -> list[str]:
        """Add every *.toml in a folder; returns one error text per bad file."""
        errors = []
        for f in sorted(Path(path).glob("*.toml")):
            try:
                self.add(f)
            except SlipError as e:
                errors.append(f"{f.name}: {e}")
        return errors


@dataclass(frozen=True)
class SlipView:
    """One known version of one helper's slip, as the permission layer shows it."""
    helper: str
    version: int
    lines: tuple[str, ...]  # canonical grant lines, sorted; empty when blocked
    current: bool  # the version the gatekeeper decides by
    blocked: bool  # two different signed slips claim this version


def slip_views(book: SlipBook) -> list[SlipView]:
    """Every helper and known version, sorted by (helper, version)."""
    views = []
    for helper in book.helpers():
        current = book.current(helper)
        for slip in book.history(helper):
            if slip.blocked:
                views.append(SlipView(helper, slip.version, (), False, True))
            else:
                lines = tuple(sorted({g.line() for g in slip.grants}))
                views.append(SlipView(helper, slip.version, lines,
                                      current is not None and current.version == slip.version,
                                      False))
    return views


# ---- checking --------------------------------------------------------------

def _headline(text: str) -> str:
    return text if len(text) <= HEADLINE_MAX else text[: HEADLINE_MAX - 3] + "..."


def _refuse(helper, version, headline, reason, missing=()):
    return Verdict(False, helper, version, _headline(headline), reason, (), tuple(missing))


def _dedupe(lines) -> tuple[str, ...]:
    return tuple(dict.fromkeys(lines))


def _own_ok(g: Grant, helper: str, facts: Facts) -> bool:
    return not g.own or facts.target_created_by == helper


def _needs(grants, helper, action, facts, kinds: Kinds) -> tuple[list[str], list[str]] | str:
    """(matched, missing) lines, or a string saying which facts are missing."""
    matched: list[str] = []
    missing: list[str] = []

    def need_link(verb, a, link, b):
        for g in grants:
            if (g.verb, g.from_kind, g.link, g.to_kind) == (verb, a, link, b):
                matched.append(g.line())
                return
        missing.append(Grant(verb, from_kind=a, link=link, to_kind=b).line())

    match action:
        case AddItem() | AddIfAbsent():
            if action.kind not in kinds.fields:
                return f"unknown kind {action.kind!r}"
            wanted = set(action.fields)
            adds = [g for g in grants if g.verb == "add" and g.kind == action.kind]
            if not wanted:
                if adds:
                    matched.append(adds[0].line())
                else:
                    first = sorted(kinds.fields[action.kind])[0]
                    missing.append(Grant("add", kind=action.kind, fields=(first,)).line())
            else:
                covered = set().union(*(g.fields for g in adds)) if adds else set()
                matched += [g.line() for g in adds if wanted & set(g.fields)]
                if wanted - covered:
                    missing.append(Grant("add", kind=action.kind,
                                         fields=tuple(wanted - covered)).line())
        case EditField():
            if facts.target_kind is None:
                return "the item's kind is unknown"
            ok = [g for g in grants if g.verb == "edit" and g.kind == facts.target_kind
                  and action.field in g.fields and _own_ok(g, helper, facts)]
            if ok:
                matched.append(sorted(ok, key=lambda g: g.own)[0].line())
            else:
                missing.append(Grant("edit", kind=facts.target_kind,
                                     fields=(action.field,)).line())
        case AddLink() | RemoveLink():
            if facts.from_kind is None or facts.to_kind is None:
                return "the kinds of the linked items are unknown"
            verb = "link" if isinstance(action, AddLink) else "unlink"
            need_link(verb, facts.from_kind, action.link, facts.to_kind)
        case RemoveItem():
            kind = facts.target_kind
            if kind is None:
                return "the item's kind is unknown"
            ok = [g for g in grants if g.verb == "remove" and g.kind == kind
                  and _own_ok(g, helper, facts)]
            if ok:
                matched.append(sorted(ok, key=lambda g: g.own)[0].line())
            else:
                missing.append(Grant("remove", kind=kind).line())
            for a in facts.attached_links:
                if a.direction == "out":
                    need_link("unlink", kind, a.link, a.other_kind)
                else:
                    need_link("unlink", a.other_kind, a.link, kind)
        case _:
            return "not an action"
    return matched, missing


def _bad_link_text(a: str | None, link: str, b: str | None, kinds: Kinds) -> str | None:
    if a is None or b is None:
        return None  # missing kinds are handled by _needs
    if (a, b) not in kinds.links.get(link, frozenset()):
        return f"{link} cannot join {a} to {b}"
    return None


def _impossible_link(action: Action, facts: Facts, kinds: Kinds) -> str | None:
    """Text naming a link the schema does not allow, or None. Never offer a slip line for it.

    Covers link actions only; a removed item's attached links are `_forbidden_attached`.
    """
    if isinstance(action, (AddLink, RemoveLink)):
        return _bad_link_text(facts.from_kind, action.link, facts.to_kind, kinds)
    return None


def _signed_only(action: Action, facts: Facts, kinds: Kinds) -> str | None:
    """Text naming what an action writes if only a signed change may write it, else None."""
    if isinstance(action, (AddItem, AddIfAbsent)) and action.kind in kinds.signed_kinds:
        return _a(action.kind)
    if isinstance(action, AddLink) and (action.link, facts.from_kind,
                                        facts.to_kind) in kinds.signed_links:
        return f"{action.link} from {facts.from_kind} to {facts.to_kind}"
    return None


def _forbidden_attached(action: Action, facts: Facts, kinds: Kinds) -> tuple[str | None, Facts]:
    """For a removal: text naming an attached link the schema forbids (or None), and the
    facts with such links left out, so no slip line is ever asked for them."""
    if not isinstance(action, RemoveItem):
        return None, facts
    bad, keep = None, []
    for a in facts.attached_links:
        ends = (facts.target_kind, a.other_kind) if a.direction == "out" \
            else (a.other_kind, facts.target_kind)
        text = _bad_link_text(ends[0], a.link, ends[1], kinds)
        if text is None:
            keep.append(a)
        elif bad is None:
            bad = text
    return bad, replace(facts, attached_links=tuple(keep))


def check(slip: Slip | None, helper: str, action: Action, facts: Facts,
          conflict: int | None = None, kinds: Kinds = SHOP) -> Verdict:
    """Decide whether `helper` may do `action`. Assumes validate() passed; fails closed.

    `conflict` is the version at which two different signed slips clashed (SlipBook.conflict).
    """
    if conflict is not None:  # fail closed, whatever slip was passed
        return _refuse(helper, None, f"{helper}: slips conflict",
                       f"Two different signed slips claim version {conflict} for {helper}; "
                       "every write is refused until a newer version arrives.")
    if (bad := _impossible_link(action, facts, kinds)) is not None:
        return _refuse(helper, slip.version if slip else None,
                       f"{helper}: impossible link",
                       f"The schema does not allow it ({bad}), so no slip line can grant it.")
    if (signed := _signed_only(action, facts, kinds)) is not None:
        return _refuse(helper, slip.version if slip else None,
                       f"{helper}: only a signed change",
                       f"Only a person's signed change may write {signed}, so no slip line "
                       "can grant it.")
    forbidden, facts = _forbidden_attached(action, facts, kinds)
    grants = slip.grants if slip is not None and slip.helper == helper else ()
    result = _needs(grants, helper, action, facts, kinds)
    if isinstance(result, str):
        return _refuse(helper, slip.version if slip else None,
                       f"{helper} cannot be checked",
                       f"The check needs a fact the store did not give: {result}.")
    matched, missing = result
    missing = _dedupe(missing)
    if forbidden is not None:
        return _refuse(helper, slip.version if slip else None,
                       f"{helper} may not remove {facts.target_kind}",
                       f"{facts.target_kind} has a link the schema does not allow ({forbidden}), "
                       "so no slip line can grant removing it.", missing)
    if slip is None:
        return _refuse(helper, None, f"{helper} has no slip",
                       f"{helper} has no permission slip, so every write is refused.",
                       missing)
    if slip.helper != helper:
        return _refuse(helper, None, f"{helper} has no slip",
                       f"The slip held is for {slip.helper}, not {helper}.", missing)
    if missing:
        quoted = ", ".join(f'"{m}"' for m in missing)
        noun = "line" if len(missing) == 1 else "lines"
        return _refuse(helper, slip.version, f"{helper} may not {missing[0]}",
                       f"{helper}'s slip (version {slip.version}) has no {noun} {quoted}.",
                       missing)
    return Verdict(True, helper, slip.version,
                   _headline(f"Allowed by {helper}'s slip (version {slip.version})"),
                   f"{helper}'s slip (version {slip.version}) grants this.",
                   _dedupe(matched), ())
