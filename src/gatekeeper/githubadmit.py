"""Admitting a person by their GitHub login: the one path that writes a GitHub-form slip.

`person-slip --github`, and any other admission command, choose the person's `Relate ` key, ask
the owner to compare its fingerprint, then call `plan_github_slip` and `write_github_slip` (or
`admit_github_slip`, which does both). They make the slip text for a new person (version 1, a new
carrier key, no `github_from`) or for a switch of a person who already has a carrier key in the
copy (the next version, the same `key` and `copy`, and `github_from` worked out here from the copy's
change log). Nothing here calls GitHub (`githubkeys.py` does); `docs/github-signin.md`.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import time

from . import copy as copy_mod, githubkeys, keys, slips
from .copy import Copy
from .gatekeeper import _read_entries

RECENT_KEY_MINUTES = 30
FINGERPRINT_QUESTION = ("Read this fingerprint to {name} by voice, video or in person and check "
                        "it matches the one in {name}'s app (never from a chat or email "
                        "message). Same? (yes/no) ")


class AdmitError(Exception):
    """An admission that cannot go on; the message says why in one plain line."""


def _key_age_minutes(created_at: str) -> float | None:
    try:
        made = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if made.tzinfo is None:
        made = made.replace(tzinfo=timezone.utc)
    return (time.time() - made.timestamp()) / 60


def choose_relate_key(login: str, found: list, fingerprint: str | None = None):
    """The `githubkeys.RelateKey` the owner is asked about. `login` is the GitHub login (for
    messages), `found` is `githubkeys.read_relate_keys(login)` (newest first), `fingerprint` is
    the one the owner gave (any spacing or case), else the newest key made in the last 30 minutes.
    AdmitError, with one plain line, when there is none."""
    if fingerprint is not None:
        want = githubkeys.normal_fingerprint(fingerprint)
        if want is None:
            raise AdmitError("--key-fingerprint must be 16 hex characters, such as "
                             "\"1a2b 3c4d 5e6f 7a8b\"")
        for k in found:
            if k.fingerprint == want:
                return k
        raise AdmitError(f"none of {login}'s Relate keys on GitHub has the fingerprint {want}")
    for k in found:
        age = _key_age_minutes(k.created_at)
        if age is not None and age <= RECENT_KEY_MINUTES:
            return k
    raise AdmitError(f"none of {login}'s Relate keys on GitHub was made in the last "
                     f"{RECENT_KEY_MINUTES} minutes; ask {login} to sign in again in the app, or "
                     "give the key's fingerprint with --key-fingerprint")


def last_own_seq(copy: Copy) -> int:
    """The number of the last record `copy` wrote itself (0 when it has no change log or no own
    record), read with the gatekeeper's own log reader; a log that cannot be read stops with the
    reader's GatekeeperError, one plain line."""
    return max((e["record"]["seq"] for e in _read_entries(copy.changes_path)
                if e["kind"] == "own"), default=0)


@dataclass(frozen=True)
class Carrier:
    key_b64: str | None  # the carrier public key of an existing person; None: make a new one
    copy_name: str  # the copy the person signs on
    version: int  # the slip's version
    switching: bool  # the person already has a carrier key in the copy
    github_from: int | None  # the cut-off (a switch of a passkey person, or kept from the last slip)


def carrier_rule(copy: Copy, name: str) -> Carrier:
    """The carrier key, copy, version and cut-off for NAME's GitHub slip on `copy`. A person with
    a carrier key in `copy` gets the next version with the same `key` and `copy`; switching a
    passkey person gives `github_from` = the copy's last own record number plus one, a person
    already on GitHub keeps theirs; a new person gets version 1 and no cut-off. AdmitError when
    NAME has slips but no carrier key here, is a helper, or signs on another copy (run it on
    the person's own copy)."""
    book, _ = copy_mod.load_slipbook(copy)
    latest = book.history(name)
    if not (copy.keys_dir / f"{name}.key").exists():
        if latest:
            raise AdmitError(f"{name} has slips here but no carrier key in this copy: run this "
                             f"on {name}'s own copy, where the key is")
        return Carrier(None, copy.name, 1, False, None)
    if not latest:
        # a key kept by an admission that was stopped before its slip was installed: nothing
        # signed with it was ever accepted, so the next run reuses it as version 1
        try:
            private = copy_mod.load_helper_key(copy, name)
        except (copy_mod.CopyError, OSError) as e:
            raise AdmitError(f"{e}. It is this copy's own key for {name}; nothing was changed") from None
        if private is None:
            return Carrier(None, copy.name, 1, False, None)
        return Carrier(keys.public_key_b64(private.public_key()), copy.name, 1, False, None)
    current = book.current(name)
    if not latest or current is None or current.key is None or current.copy is None:
        raise AdmitError(f"{name} already has a key in this copy but no slip with a key; not "
                         "making another")
    if not current.is_person:
        raise AdmitError(f"{name} is a helper in this copy, not a person; not switching it")
    if current.copy != copy.name:
        raise AdmitError(f"{name} signs on copy {current.copy}, not this one ({copy.name}): run "
                         f"this on {name}'s own copy")
    cut = last_own_seq(copy) + 1 if current.form == "passkey" else current.github_from
    return Carrier(keys.public_key_b64(current.key), current.copy, latest[-1].version + 1, True,
                   cut)


@dataclass(frozen=True)
class SlipPlan:
    text: str  # the unsigned slip, already parsed once
    version: int
    switching: bool
    github_from: int | None
    copy_name: str
    new_carrier_private: object | None  # a carrier key to keep in `keys/` when the slip is written


def plan_github_slip(copy: Copy, name: str, login: str, github_id: str,
                     github_key: str) -> SlipPlan:
    """The GitHub-form slip text for person NAME on `copy`: `login` and `github_id` as GitHub
    gave them (`githubkeys.read_user`), `github_key` the chosen key's `ssh-ed25519 ...` text.
    New person or switch, by `carrier_rule`; writes nothing and keeps no key. SlipError if the
    text could not be used by any copy; AdmitError as `carrier_rule`."""
    carrier = carrier_rule(copy, name)
    private, key_b64 = None, carrier.key_b64
    if key_b64 is None:
        private, public = keys.generate_keypair()
        key_b64 = keys.public_key_b64(public)
    text = slips.github_slip_text(name, key_b64, carrier.copy_name, login, github_id, github_key,
                                  carrier.version, copy.kinds, carrier.github_from)
    return SlipPlan(text, carrier.version, carrier.switching, carrier.github_from,
                    carrier.copy_name, private)


def keep_new_carrier(copy: Copy, name: str, plan: SlipPlan) -> None:
    """For a caller that signs the slip in memory instead of writing a file: keep the plan's new
    carrier key (if any) in the copy's `keys/`, before the slip is signed. A run stopped after
    this is carried on by the next run, which reuses the key (`carrier_rule`)."""
    if plan.new_carrier_private is not None:
        copy_mod.store_helper_key(copy, name, plan.new_carrier_private)


def write_github_slip(copy: Copy, name: str, plan: SlipPlan, out) -> None:
    """Keep the plan's new carrier key (if any) in the copy's `keys/` and write the slip to `out`
    (a new file; it is never overwritten). When the file cannot be written the new key is
    removed again."""
    if plan.new_carrier_private is not None:
        copy_mod.store_helper_key(copy, name, plan.new_carrier_private)
    try:
        with open(out, "x", encoding="utf-8") as f:
            f.write(plan.text)
    except OSError:
        if plan.new_carrier_private is not None:
            (copy.keys_dir / f"{name}.key").unlink(missing_ok=True)
        raise


def admit_github_slip(copy: Copy, name: str, login: str, github_id: str, github_key: str,
                      out) -> SlipPlan:
    """`plan_github_slip` and `write_github_slip` in one call; returns the plan."""
    plan = plan_github_slip(copy, name, login, github_id, github_key)
    write_github_slip(copy, name, plan, out)
    return plan


def switch_notice(name: str, plan: SlipPlan) -> str | None:
    """The sentence to print after a switch slip is written (None when there is no cut-off)."""
    if not plan.switching or plan.github_from is None:
        return None
    cut = plan.github_from
    return (f"{name}'s records numbered {cut} and later on copy {plan.copy_name} must be signed "
            "with the GitHub key; earlier ones stay passkey changes. Sign nothing between "
            "writing this slip and installing it: a passkey change numbered "
            f"{cut} or later would be refused by the other copies. Every copy must run the "
            "code that knows GitHub slips first (docs/github-signin.md)")
