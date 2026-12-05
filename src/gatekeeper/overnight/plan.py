"""The team's plan, read for the run: which parts exist, which can start, which are taken."""
from __future__ import annotations

from pathlib import Path


def read_plan(copy_dir: Path, idea: str | None = None) -> dict:
    """The plan of the copy at `copy_dir`, read-only (no lock, while `up` runs). `idea` defaults to the
    one idea there is. Returns {"idea", "versions": [{"id","sentence","signer","at"}], "fork": bool,
    "parts": [{"id","title","note","parent","leaf": bool,"needs": [ids],"blocked_by": [{"id","title"}],
    "taken_by": null|{"session","agent","program"}}], "not_live": [{"id","title"}]}. A fork is two
    current versions of the idea."""
    raise NotImplementedError("filled in by the plan piece")


def pick(plan: dict, wanted: list[str]) -> tuple[list[dict], list[str]]:
    """The parts of `plan` matched by id or by exact title, in the order wanted, and one plain error
    line for each wanted entry that matched nothing (or matched twice)."""
    raise NotImplementedError("filled in by the plan piece")


def next_parts(plan: dict, picked: list[dict], tonight: dict) -> list[dict]:
    """The picked parts that can start now, in order. `tonight` is {"running": set, "finished": set,
    "merged": set, "skipped": set} of part ids. Blocked and taken parts are left out."""
    raise NotImplementedError("filled in by the plan piece")


def still_live(copy_dir: Path, part_id: str, idea: str | None = None) -> bool:
    """True while the part is still live in the plan (read again just before a helper starts)."""
    raise NotImplementedError("filled in by the plan piece")
