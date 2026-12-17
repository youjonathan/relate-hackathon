"""Swapping records between copies through a shared folder (see docs/sync.md).

Each copy writes `<shared>/<copy name>.jsonl` holding only its OWN records, and reads the
other copies' files. Reading never trusts the file: every line goes through
`Gatekeeper.receive`, which verifies and re-checks it.
"""

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

from . import keys, pictures, productdrawing, slips
from . import oscompat
from .copy import COPY_NAME, install_slip
from .gatekeeper import ArrivalOutcome, Gatekeeper
from . import records
from .records import canonical
from .slips import SlipError

MAX_LINE = records.MAX_RECORD_LINE  # bytes; a longer line is unreadable


def export_records(gatekeeper: Gatekeeper, shared_dir) -> int:
    """Write this copy's own records (never received ones) to <shared>/<name>.jsonl,
    replacing the file atomically, and only when its content changed (an unchanged file keeps its size and time, so other
    copies watching the folder are not woken for nothing). Returns how many records the file holds."""
    shared = Path(shared_dir)
    shared.mkdir(parents=True, exist_ok=True)
    records = gatekeeper.own_records()  # read on the writer thread, so never mid-write
    text = "".join(canonical(r).decode("utf-8") + "\n" for r in records)
    target = shared / f"{gatekeeper.copy.name}.jsonl"
    try:
        if target.read_bytes() == text.encode("utf-8"):
            return len(records)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=shared, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        oscompat.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return len(records)


def _warn_to_stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


SLIPS_DIR_NAME = "slips"  # SHARED/slips/: owner-signed slips, under their install names
MAX_SLIP_BYTES = 64 * 1024  # a slip file larger than this is refused unread
MAX_SIG_BYTES = 1024  # a signature is 88 characters; a longer .sig is refused unread
SLIP_FILE = re.compile(r"\A([a-z][a-z0-9-]{0,63})\.v([0-9]+)\.([0-9a-f]{12})\.toml\Z")


class _Refused(Exception):
    pass


def _read_file(path: Path, cap: int) -> bytes:
    """The bytes of a regular file of at most `cap` bytes, else _Refused. Never follows a link,
    never blocks on a pipe; the type and size are checked on the open file."""
    try:
        oscompat.refuse_link(path)
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | oscompat.O_NOFOLLOW | getattr(os, "O_BINARY", 0))
    except OSError:
        raise _Refused("not a regular file") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Refused("not a regular file")
        if st.st_size > cap:
            raise _Refused(f"larger than {cap} bytes")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(cap + 1)
        if len(data) > cap:
            raise _Refused(f"larger than {cap} bytes")
        return data
    finally:
        os.close(fd)


def _fingerprint(copy, *paths: Path) -> tuple:
    """What a retry depends on: the sha256 of the kinds in force (a slip is read against
    them) and each file's type, size, modification time and inode (None if the file is not
    there). A refused file is looked at again only when this changes."""
    out = [copy.kinds.sha256]
    for p in paths:
        try:
            st = os.lstat(p)
            out.append((st.st_mode, st.st_size, st.st_mtime_ns, st.st_ino))
        except OSError:
            out.append(None)
    return tuple(out)


def _listing(folder: Path) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _checked_pair(copy, toml_path: Path, name: str):
    """Read a slip pair and check it as `install_slip` does, plus that the file name is the
    one `install_slip` would give these bytes. Returns (toml bytes, signature text, slip);
    _Refused with the reason otherwise."""
    toml = _read_file(toml_path, MAX_SLIP_BYTES)
    sig_raw = _read_file(toml_path.with_name(name + ".sig"), MAX_SIG_BYTES)
    try:
        sig = sig_raw.decode("ascii").strip()
    except UnicodeDecodeError:
        raise _Refused("the .sig is not text") from None
    if not keys.verify(copy.owner_public_key, toml, sig):
        raise _Refused("signature does not verify against the owner's key")
    try:
        slip = slips.parse_slip(toml, keys.key_id(copy.owner_public_key), copy.kinds)
    except SlipError as e:
        raise _Refused(str(e)) from None
    expected = f"{slip.helper}.v{slip.version}.{hashlib.sha256(toml).hexdigest()[:12]}.toml"
    if name != expected:
        raise _Refused(f"the file name does not match the slip (it should be {expected})")
    return toml, sig, slip


def _write_new(path: Path, data: bytes) -> None:
    """Add a file a reader never sees half of: a temporary file in the same folder, then
    `os.replace`."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        oscompat.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SlipSharing:
    """The slip exchange of one copy (docs/sync.md, "Slips"): what `up` keeps between rounds.
    `refused` maps (where, file name) to (fingerprint, reason): a refused file is named once
    and not looked at again until it changes. `held` is how many slip pairs the copy's slips/
    folder had at the last reload; `loaded` is the set of their names the gatekeeper has read
    (None before the first round, so the first round always reads them)."""

    def __init__(self):
        self.refused: dict[tuple[str, str], tuple[tuple, str]] = {}
        self.held = 0
        self.loaded: frozenset | None = None
        self.told_errors: set[str] = set()

    def refused_list(self) -> list[dict]:
        return [{"file": name, "in": where, "reason": reason}
                for (where, name), (_, reason) in sorted(self.refused.items())]

    def _refuse(self, warn, where: str, name: str, fp: tuple, reason: str) -> None:
        if self.refused.get((where, name), (None,))[0] == fp:
            return
        self.refused[(where, name)] = (fp, reason)
        warn(f"warning: slip file {name} in the {where} was not taken in: {reason}")

    def _skip(self, where: str, name: str, fp: tuple) -> bool:
        known = self.refused.get((where, name))
        return known is not None and known[0] == fp


def exchange_pictures(gatekeeper: Gatekeeper, shared_dir, state: SlipSharing, warn=_warn_to_stderr) -> None:
    """Carry picture files (docs/pins.md) both ways between `<copy>/pictures/` and `<shared>/pictures/`, add-only: a name
    that is already in the destination is never touched. A file is taken into this copy only when its bytes hash to its
    name, are a PNG or JPEG of the name's extension and are at most 5 MB; one that is not is named once (in `state.refused`,
    until it changes) and left. Links and other non-files are never followed. A file already in this copy's folder is
    skipped by name, so a round costs one listing of each folder."""
    copy_folder = pictures.pictures_dir(gatekeeper.copy.root)
    shared_folder = Path(shared_dir) / pictures.DIR_NAME
    mine = {n for n in _listing(copy_folder) if pictures.NAME.fullmatch(n)} if pictures._plain_dir(copy_folder) else set()
    if not mine and not _listing(shared_folder):
        return
    try:
        if shared_folder.is_symlink() or (shared_folder.exists() and not shared_folder.is_dir()):
            warn(f"warning: {pictures.DIR_NAME} in the shared folder is not a folder; pictures were not exchanged")
            return
        shared_folder.mkdir(exist_ok=True)
    except OSError as e:
        warn(f"warning: could not use {pictures.DIR_NAME} in the shared folder ({e.strerror or type(e).__name__}); "
             "pictures were not exchanged")
        return
    theirs = {n for n in _listing(shared_folder) if pictures.NAME.fullmatch(n)}
    for name in sorted(mine - theirs):  # publish
        _move_picture(copy_folder / name, shared_folder / name, name, "this copy", state, warn)
    for name in sorted(theirs - mine):  # take in
        if pictures.NAME.fullmatch(name) and not pictures._plain_dir(copy_folder):
            if copy_folder.is_symlink() or copy_folder.exists():
                warn(f"warning: {pictures.DIR_NAME} in this copy is not a folder; pictures were not taken in")
                return
            copy_folder.mkdir(exist_ok=True)
        _move_picture(shared_folder / name, copy_folder / name, name, "shared folder", state, warn)


def _move_picture(source: Path, target: Path, name: str, where: str, state: SlipSharing, warn) -> None:
    """Copy one picture file if it passes the check; a bad one is named once."""
    fp = _fingerprint_plain(source)
    if state._skip("pictures " + where, name, fp):
        return
    data = pictures.read_plain(source)
    hash_, ext = name.split(".")
    if data is None:
        reason = "not a plain file of at most 5 MB"
    elif not pictures._valid_bytes(data, hash_, ext):
        reason = "its bytes are not a PNG or JPEG that hashes to its name"
    else:
        try:
            pictures.write_new(target, data)
        except OSError as e:
            warn(f"warning: could not copy picture {name} ({e.strerror or type(e).__name__})")
        return
    if state.refused.get(("pictures " + where, name), (None,))[0] != fp:
        state.refused[("pictures " + where, name)] = (fp, reason)
        warn(f"warning: picture file {name} in the {where} was not taken in: {reason}")


def exchange_drawings(gatekeeper: Gatekeeper, shared_dir, state: SlipSharing, warn=_warn_to_stderr) -> None:
    """Carry drawn-tree files (docs/product-drawing.md) both ways between `<copy>/drawings/` and `<shared>/drawings/`, add-only,
    as `exchange_pictures` does. A file is taken into this copy only when it is a plain file of at most
    `productdrawing.TREE_BYTES_MAX` bytes, hashes to its name, parses as JSON and holds only kit blocks within the caps
    (`productdrawing.checked_bytes`; which parts a tree names cannot be known here, `productdrawing.read` checks that against
    the version). One that is not is named once and left."""
    copy_folder = productdrawing.drawings_dir(gatekeeper.copy.root)
    shared_folder = Path(shared_dir) / productdrawing.DIR_NAME
    fits = productdrawing.FILE_NAME.fullmatch
    mine = {n for n in _listing(copy_folder) if fits(n)} if pictures._plain_dir(copy_folder) else set()
    if not mine and not _listing(shared_folder):
        return
    try:
        if shared_folder.is_symlink() or (shared_folder.exists() and not shared_folder.is_dir()):
            warn(f"warning: {productdrawing.DIR_NAME} in the shared folder is not a folder; drawings were not exchanged")
            return
        shared_folder.mkdir(exist_ok=True)
    except OSError as e:
        warn(f"warning: could not use {productdrawing.DIR_NAME} in the shared folder ({e.strerror or type(e).__name__}); "
             "drawings were not exchanged")
        return
    theirs = {n for n in _listing(shared_folder) if fits(n)}
    for name in sorted(mine - theirs):  # publish
        _move_drawing(copy_folder / name, shared_folder / name, name, "this copy", state, warn)
    for name in sorted(theirs - mine):  # take in
        if not pictures._plain_dir(copy_folder):
            if copy_folder.is_symlink() or copy_folder.exists():
                warn(f"warning: {productdrawing.DIR_NAME} in this copy is not a folder; drawings were not taken in")
                return
            copy_folder.mkdir(exist_ok=True)
        _move_drawing(shared_folder / name, copy_folder / name, name, "shared folder", state, warn)


def _move_drawing(source: Path, target: Path, name: str, where: str, state: SlipSharing, warn) -> None:
    """Copy one drawing file if it passes the check; a bad one is named once."""
    fp = _fingerprint_plain(source)
    if state._skip("drawings " + where, name, fp):
        return
    data = pictures.read_plain(source, productdrawing.TREE_BYTES_MAX)
    if data is None:
        reason = f"not a plain file of at most {productdrawing.TREE_BYTES_MAX} bytes"
    elif not productdrawing.checked_bytes(data, name.split(".")[0]):
        reason = "its bytes are not a drawing of kit blocks that hashes to its name"
    else:
        try:
            pictures.write_new(target, data)
        except OSError as e:
            warn(f"warning: could not copy drawing {name} ({e.strerror or type(e).__name__})")
        return
    if state.refused.get(("drawings " + where, name), (None,))[0] != fp:
        state.refused[("drawings " + where, name)] = (fp, reason)
        warn(f"warning: drawing file {name} in the {where} was not taken in: {reason}")


def _fingerprint_plain(path: Path) -> tuple:
    try:
        st = os.lstat(path)
        return (st.st_mode, st.st_size, st.st_mtime_ns, st.st_ino)
    except OSError:
        return (None,)


def _own_pairs(copy) -> dict[str, Path]:
    """Slip-named `.toml` files in the copy's slips/ folder that have their `.sig` there."""
    folder, names = copy.slips_dir, set(_listing(copy.slips_dir))
    return {n: folder / n for n in sorted(names)
            if SLIP_FILE.fullmatch(n) and n + ".sig" in names}


def exchange_slips(gatekeeper: Gatekeeper, shared_dir, state: SlipSharing,
                   warn=_warn_to_stderr) -> bool:
    """Publish this copy's slips to <shared>/slips/, install the ones it lacks, and make the
    running gatekeeper read the slips again if the copy's slips/ folder holds any it has not
    read (put there by this exchange or by another command). Returns True if it reloaded.
    Nothing here loosens a check: a slip is installed only through `copy.install_slip`, after
    the same checks plus the file name's, and a file is never overwritten or deleted."""
    copy = gatekeeper.copy
    shared_slips = Path(shared_dir) / SLIPS_DIR_NAME
    mine = _own_pairs(copy)
    # (a) publish: only pairs that pass every check, never over a file of the same name
    try:
        if shared_slips.is_symlink() or (shared_slips.exists() and not shared_slips.is_dir()):
            warn(f"warning: {SLIPS_DIR_NAME} in the shared folder is not a folder; "
                 "slips were not exchanged")
            theirs_ok = False
        else:
            shared_slips.mkdir(parents=True, exist_ok=True)
            theirs_ok = True
    except OSError as e:
        warn(f"warning: could not make {SLIPS_DIR_NAME} in the shared folder "
             f"({e.strerror or type(e).__name__}); slips were not exchanged")
        theirs_ok = False
    if theirs_ok:
        for name, path in mine.items():
            fp = _fingerprint(copy, path, path.with_name(name + ".sig"))
            if state._skip("copy", name, fp):
                continue
            try:
                toml, sig, _ = _checked_pair(copy, path, name)
            except _Refused as e:
                state._refuse(warn, "copy", name, fp, str(e))
                continue
            state.refused.pop(("copy", name), None)
            target = shared_slips / name
            sig_target = shared_slips / (name + ".sig")
            try:
                for tgt, data in ((sig_target, (sig + "\n").encode()), (target, toml)):
                    if not os.path.lexists(tgt):
                        _write_new(tgt, data)
                        continue
                    try:
                        have = _read_file(tgt, MAX_SLIP_BYTES)
                    except _Refused:  # a link, a folder or a pipe in its place
                        warn(f"warning: {tgt.name} in the shared slips folder is not a "
                             "regular file; not published")
                        break
                    if tgt is sig_target:
                        differs = have.strip() != data.strip()
                    else:
                        differs = have != data
                    if differs:
                        warn(f"warning: {tgt.name} in the shared slips folder has different "
                             "bytes from this copy's; not overwritten")
                        break
            except OSError as e:
                warn(f"warning: could not publish {name} ({e.strerror or type(e).__name__})")
    # (b) take in what the shared folder holds and this copy does not
    if theirs_ok:
        listing = _listing(shared_slips)
        for entry in listing:
            if entry.endswith(".tmp") or entry.startswith("."):
                continue  # a file being written, or a publisher's leftover
            base = entry[:-4] if entry.endswith(".sig") else entry
            path = shared_slips / entry
            fp = _fingerprint(copy, path)
            if not SLIP_FILE.fullmatch(base):
                if entry != base and base in listing:
                    continue  # named with its .toml
                state._refuse(warn, "shared folder", entry, fp, "not a slip file name")
                continue
            if entry.endswith(".sig"):
                continue  # looked at with its .toml
            sig_path = shared_slips / (entry + ".sig")
            if not os.path.lexists(sig_path):
                continue  # wait for the pair
            fp = _fingerprint(copy, path, sig_path)
            if state._skip("shared folder", entry, fp):
                continue
            if entry in mine:
                continue  # this copy holds it (a different file of this name was warned of)
            try:
                toml, sig, _ = _checked_pair(copy, path, entry)
            except _Refused as e:
                state._refuse(warn, "shared folder", entry, fp, str(e))
                continue
            state.refused.pop(("shared folder", entry), None)
            try:
                install_slip(copy, toml, sig)
            except (SlipError, OSError) as e:
                state._refuse(warn, "shared folder", entry, fp, str(e))
        # a .sig whose .toml is not there yet is waiting, not refused
        for key in [k for k in state.refused if k[0] == "shared folder"
                    and not os.path.lexists(shared_slips / k[1])]:
            del state.refused[key]
    for key in [k for k in state.refused if k[0] == "copy"
                and not os.path.lexists(copy.slips_dir / k[1])]:
        del state.refused[key]
    # (c) read again if the folder holds a slip the gatekeeper has not read
    now = frozenset(_own_pairs(copy))
    state.held = len(now)
    if now == state.loaded:
        return False
    try:
        gatekeeper.reload_slips()
    except Exception as e:
        warn(f"warning: could not read the new slips ({type(e).__name__}: {e})")
        return False
    state.loaded = now
    for err in gatekeeper.slip_errors:
        if err not in state.told_errors:
            state.told_errors.add(err)
            warn(f"slip problem: {err}")
    return True


def _unreadable(origin: str, number: int, why: str) -> ArrivalOutcome:
    return ArrivalOutcome("stopped", origin, None, None, "unreadable line",
                          f"Line {number} of {origin}.jsonl {why}.")


def _read_lines(f, origin: str):
    """Yield (line number, parsed JSON or an ArrivalOutcome saying why not)."""
    number = 0
    while True:
        raw = f.readline(MAX_LINE + 1)
        if raw == b"":
            return
        number += 1
        if len(raw) > MAX_LINE:
            yield number, _unreadable(origin, number, "is longer than 1 MB")
            return
        try:
            yield number, json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            yield number, _unreadable(origin, number, "is not readable JSON")


def _open_regular(path: Path):
    """Open a record file for reading, or None if it is not a regular file. The open is
    non-blocking, so a named pipe cannot hang it; the type is checked on the open file, so
    a link to a pipe or a device is refused too."""
    fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | getattr(os, "O_BINARY", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
        return os.fdopen(fd, "rb")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _wrong_file(origin: str, record) -> ArrivalOutcome | None:
    """A line whose `copy` is not the name of the file it was read from is stopped: a copy
    only ever writes its own file, so the line is a forgery (or the file was edited)."""
    if not isinstance(record, dict) or record.get("copy") == origin:
        return None
    seq = record.get("seq")
    return ArrivalOutcome(
        "stopped", origin, seq if isinstance(seq, int) and not isinstance(seq, bool) else None,
        None, f"wrong copy in {origin}.jsonl",
        f"A line in {origin}.jsonl claims to be from another copy; a copy only writes "
        "its own file.")


TAKEN_IN = ("received", "refused", "stale", "clash", "clash_update", "superseded")


def _pull_round(gatekeeper: Gatekeeper, shared: Path, warn) -> tuple[list[ArrivalOutcome], bool]:
    """One go round every other copy's file, in name order, each file in order. A file stops
    at its first `stopped` or `waiting` outcome; the next file is still read. The whole round
    stops right after a record that puts newer kinds in force (the second value is True), so
    no later record is judged before the slips are read again against the new kinds."""
    outcomes: list[ArrivalOutcome] = []
    for path in sorted(shared.glob("*.jsonl")):
        origin = path.stem
        if not COPY_NAME.fullmatch(origin) or origin == gatekeeper.copy.name:
            continue
        try:
            f = _open_regular(path)
            if f is None:
                warn(f"warning: {path.name} in the shared folder is not a regular file; "
                     "skipped")
                continue
            with f:
                for _, item in _read_lines(f, origin):
                    if isinstance(item, ArrivalOutcome):
                        out = item
                    else:
                        held = len(gatekeeper.copy.kinds_history)
                        out = _wrong_file(origin, item) or gatekeeper.receive(item)
                        if len(gatekeeper.copy.kinds_history) != held:
                            outcomes.append(out)
                            return outcomes, True
                    outcomes.append(out)
                    if out.outcome in ("stopped", "waiting"):
                        break
        except OSError:
            outcomes.append(_unreadable(origin, 0, "could not be read"))
    return outcomes, False


MAX_UPGRADE_ROUNDS = 100  # a bound only; each upgrade is a record, so the pull ends well before


def pull(gatekeeper: Gatekeeper, shared_dir, warn=_warn_to_stderr,
         after_upgrade=None) -> list[ArrivalOutcome]:
    """Receive every other copy's records. The files are read round after round while a round
    brings something new and some record is waiting for one that may have come in the same
    round, so records that arrive in any order are taken in once what they need is there.
    Returns every arrival once (a `skipped` one too); a `stopped` or `waiting` one is told
    only for the last round. When a record puts newer kinds in force the round stops there,
    `after_upgrade` (if given) runs, and the files are read again from the start (what is
    handled is skipped), so a later record is judged with everything the new kinds allow. Only regular files are read; anything else is skipped with a warning
    (`warn` gets the message, once)."""
    shared = Path(shared_dir)
    outcomes: list[ArrivalOutcome] = []
    if not shared.is_dir():
        return outcomes
    reported: set[tuple] = set()  # a record is told once, not again when a later round skips it
    upgrades = 0
    while True:
        this_round, upgraded = _pull_round(gatekeeper, shared, warn)
        warn = lambda message: None  # said once, not again on the next round
        if upgraded and upgrades < MAX_UPGRADE_ROUNDS:
            upgrades += 1
            if after_upgrade is not None:
                after_upgrade()
            again = True
        else:
            again = (any(o.outcome in TAKEN_IN for o in this_round)
                     and any(o.outcome == "waiting" for o in this_round))
        for out in this_round:
            if out.outcome in ("stopped", "waiting"):
                if not again:  # told once, after the last round
                    outcomes.append(out)
            elif (out.origin_copy, out.origin_seq) not in reported:
                reported.add((out.origin_copy, out.origin_seq))
                outcomes.append(out)
        if not again:
            return outcomes


def sync(gatekeeper: Gatekeeper, shared_dir, warn=_warn_to_stderr,
         slip_state: SlipSharing | None = None) -> list[ArrivalOutcome]:
    """Exchange slips (before anything is read), export this copy's own records, then pull everyone else's. An export that cannot be
    done (a folder or other non-file in place of this copy's own file, or any write error) is
    warned about, naming the real file, and the pull still runs. `slip_state` is what a
    running `up` keeps between rounds (the one-shot `sync` command makes a fresh one)."""
    slip_state = slip_state or SlipSharing()
    exchange_slips(gatekeeper, shared_dir, slip_state, warn)
    exchange_pictures(gatekeeper, shared_dir, slip_state, warn)
    exchange_drawings(gatekeeper, shared_dir, slip_state, warn)
    name = f"{gatekeeper.copy.name}.jsonl"
    target = Path(shared_dir) / name
    try:
        mode = os.lstat(target).st_mode  # does not follow links
    except FileNotFoundError:
        mode = None
    except OSError:
        mode = stat.S_IFREG  # let the export itself report the problem
    if mode is not None and not stat.S_ISREG(mode):
        warn(f"warning: {name} in the shared folder is not a regular file; "
             "this copy's records were not shared")
    else:
        try:
            export_records(gatekeeper, shared_dir)
        except OSError as e:
            warn(f"warning: could not write {name} in the shared folder "
                 f"({e.strerror or type(e).__name__}); this copy's records were not shared")
    return pull(gatekeeper, shared_dir, warn,
                after_upgrade=lambda: exchange_slips(gatekeeper, shared_dir, slip_state, warn))
