"""Kinds files: the kinds of item a project has and the links allowed between them.

`load` reads one kinds file (format and rules in `docs/kinds.md`) into an immutable `Kinds`.
A copy keeps its own kinds file; every check the gatekeeper runs reads that copy's `Kinds`.
Nothing here talks to Relate.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

SHOP_PATH = Path(__file__).resolve().parents[2] / "kinds" / "shop.toml"

_TOP_KEYS = {"name", "add_only", "kinds", "links"}
_OPTIONAL_TOP_KEYS = {"signed", "drafts"}


class KindsError(Exception):
    """A kinds file that cannot be read or breaks a format rule; the message names the file."""


@dataclass(frozen=True)
class Kinds:
    name: str
    add_only: bool
    fields: Mapping[str, frozenset[str]]  # kind -> its fields
    named_by: Mapping[str, str]  # kind -> the field with one item per value (some kinds only)
    links: Mapping[str, frozenset[tuple[str, str]]]  # link -> allowed (from kind, to kind)
    sha256: str  # of the file's bytes
    signed_kinds: frozenset[str] = frozenset()  # kinds only a signed change of mind may add
    signed_links: frozenset[tuple[str, str, str]] = frozenset()  # (link, from, to) likewise
    drafts: Mapping[str, str] = MappingProxyType({})  # draft kind -> the signed kind that accepts it

    def system_links(self) -> dict[str, frozenset[tuple[str, str]]]:
        """The gatekeeper's own links that depend on this file's kinds: a Refusal TOUCHED
        any kind, a Clash is ON any kind."""
        return {"TOUCHED": frozenset(("Refusal", k) for k in self.fields),
                "ON": frozenset(("Clash", k) for k in self.fields)}


def loads(source: bytes, filename: str = "kinds file") -> Kinds:
    """Parse and check kinds file bytes; `filename` is how errors name the file."""
    from . import schema  # schema loads the shop's kinds with this module, so import late

    def bad(problem: str):
        raise KindsError(f"{filename}: {problem}")

    try:
        data = tomllib.loads(source.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        bad(f"not valid TOML ({e})")
    if set(data) - _TOP_KEYS - _OPTIONAL_TOP_KEYS:
        bad(f"unexpected top-level keys {sorted(set(data) - _TOP_KEYS - _OPTIONAL_TOP_KEYS)}")
    if _TOP_KEYS - set(data):
        bad(f"missing top-level keys {sorted(_TOP_KEYS - set(data))}")
    name, add_only = data["name"], data["add_only"]
    if not isinstance(name, str) or not name or name != name.lower():
        bad("name must be a lowercase string")
    if not isinstance(add_only, bool):
        bad("add_only must be true or false")
    if not isinstance(data["kinds"], dict) or not isinstance(data["links"], dict):
        bad("kinds and links must be tables")

    system_links = set(schema.FIXED_SYSTEM_LINKS) | {"TOUCHED", "ON"}
    fields: dict[str, frozenset[str]] = {}
    named_by: dict[str, str] = {}
    for kind, table in data["kinds"].items():
        if not schema.IDENTIFIER.fullmatch(kind):
            bad(f"kind name {kind!r} is not a valid name")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", kind):
            bad(f"kind name {kind!r} must be letters and digits only")
        if len(kind) > schema.KIND_NAME_MAX:
            bad(f"kind name {kind!r} is longer than {schema.KIND_NAME_MAX} characters")
        if (kind.lower() in {k.lower() for k in schema.SYSTEM_KINDS}
                or f"{kind.lower()}-".startswith(schema.SYSTEM_ID_PREFIXES)):
            bad(f"kind {kind} matches one of the gatekeeper's own kinds (capitals are ignored)")
        if kind.lower() in {k.lower() for k in fields}:
            bad(f"kind {kind} repeats another kind's name (capitals are ignored)")
        if kind in schema.SYSTEM_KINDS:
            bad(f"kind {kind} is one of the gatekeeper's own kinds")
        if not isinstance(table, dict) or set(table) - {"fields", "named_by"}:
            bad(f"kind {kind} may hold only fields and named_by")
        names = table.get("fields")
        if not isinstance(names, list) or not all(isinstance(f, str) for f in names):
            bad(f"kind {kind} needs fields, a list of field names")
        if not names:
            bad(f"kind {kind} needs at least one field")
        for field in names:
            if not schema.IDENTIFIER.fullmatch(field):
                bad(f"field name {field!r} on {kind} is not a valid name")
            if field in schema.RESERVED_FIELDS:
                bad(f"field {field!r} on {kind} is set only by the gatekeeper")
        if len({n.lower() for n in names}) != len(names):
            bad(f"kind {kind} lists a field twice (capitals are ignored)")
        if "named_by" in table:
            if table["named_by"] not in names:
                bad(f"named_by on {kind} must be one of its fields")
            if names != [table["named_by"]]:
                bad(f"kind {kind} is named by {table['named_by']}, so that is its only field")
            named_by[kind] = table["named_by"]
        fields[kind] = frozenset(names)

    links: dict[str, frozenset[tuple[str, str]]] = {}
    for link, pairs in data["links"].items():
        if not schema.IDENTIFIER.fullmatch(link):
            bad(f"link name {link!r} is not a valid name")
        if link in system_links:
            bad(f"link {link} is one of the gatekeeper's own links")
        if not isinstance(pairs, list):
            bad(f"link {link} needs a list of [from kind, to kind] pairs")
        seen: set[tuple[str, str]] = set()
        for pair in pairs:
            if not isinstance(pair, list) or len(pair) != 2:
                bad(f"link {link} has {pair!r}, which is not a [from kind, to kind] pair")
            for k in pair:
                if not isinstance(k, str):
                    bad(f"link {link} has {pair!r}, which is not a [from kind, to kind] pair "
                        "of names")
                if k not in fields:
                    bad(f"link {link} names {k!r}, which is not a kind in this file")
            if tuple(pair) in seen:
                bad(f"link {link} lists the pair {pair[0]} to {pair[1]} twice")
            seen.add(tuple(pair))
        links[link] = frozenset(seen)

    signed_kinds, signed_links = _read_signed(data.get("signed"), fields, links, bad)
    drafts = _read_drafts(data.get("drafts"), fields, signed_kinds, bad)
    return Kinds(name, add_only, MappingProxyType(fields), MappingProxyType(named_by),
                 MappingProxyType(links), hashlib.sha256(source).hexdigest(),
                 signed_kinds, signed_links, MappingProxyType(drafts))


def _read_drafts(table, fields, signed_kinds, bad) -> dict[str, str]:
    """The optional `[drafts]` table: each key a draft kind (a kind in the file, not under
    `[signed]`: a helper writes it) and each value the kind that accepts it (a kind under
    `[signed]`: a person's statement)."""
    if table is None:
        return {}
    if not isinstance(table, dict):
        bad("drafts must be a table of draft kind = accepting kind")
    for draft, accepts in table.items():
        if draft not in fields:
            bad(f"drafts names {draft!r}, which is not a kind in this file")
        if draft in signed_kinds:
            bad(f"drafts names {draft}, which is under [signed]: a draft kind is one a helper writes")
        if not isinstance(accepts, str):
            bad(f"drafts says {draft} is accepted by {accepts!r}, which is not a kind name")
        if accepts not in fields:
            bad(f"drafts says {draft} is accepted by {accepts!r}, which is not a kind in this file")
        if accepts not in signed_kinds:
            bad(f"drafts says {draft} is accepted by {accepts}, which is not under [signed]: "
                "only a person's signed kind can accept a draft")
    return dict(table)


def _read_signed(table, fields, links, bad):
    """The optional `[signed]` table: `kinds` (a list of kind names) and `links` (a list of
    [link, from kind, to kind]); every name must be in the file and every link triple one of
    the file's pairs."""
    if table is None:
        return frozenset(), frozenset()
    if not isinstance(table, dict) or set(table) - {"kinds", "links"}:
        bad("signed may hold only kinds and links")
    kind_names = table.get("kinds", [])
    if not isinstance(kind_names, list) or not all(isinstance(k, str) for k in kind_names):
        bad("signed kinds must be a list of kind names")
    for k in kind_names:
        if k not in fields:
            bad(f"signed kinds names {k!r}, which is not a kind in this file")
    if len(set(kind_names)) != len(kind_names):
        bad("signed kinds lists a kind twice")
    triples = table.get("links", [])
    if not isinstance(triples, list):
        bad("signed links must be a list of [link, from kind, to kind]")
    seen: set[tuple[str, str, str]] = set()
    for t in triples:
        if not isinstance(t, list) or len(t) != 3 or not all(isinstance(x, str) for x in t):
            bad(f"signed links has {t!r}, which is not a [link, from kind, to kind] triple")
        if t[0] not in links:
            bad(f"signed links names {t[0]!r}, which is not a link in this file")
        if (t[1], t[2]) not in links[t[0]]:
            bad(f"signed links has {t[0]} from {t[1]} to {t[2]}, which this file does not allow")
        if tuple(t) in seen:
            bad(f"signed links lists {t[0]} from {t[1]} to {t[2]} twice")
        seen.add(tuple(t))
    return frozenset(kind_names), frozenset(seen)


def load(path: str | Path) -> Kinds:
    """Read and check the kinds file at `path`."""
    p = Path(path)
    try:
        source = p.read_bytes()
    except OSError as e:
        raise KindsError(f"{p}: cannot read the kinds file ({e.strerror})") from None
    return loads(source, str(p))


def shop() -> Kinds:
    """The made-up shop's kinds, from `kinds/shop.toml`."""
    return load(SHOP_PATH)
