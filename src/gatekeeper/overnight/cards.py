"""Cards: the calls that go to a person, one file each in the run folder."""
from __future__ import annotations

from pathlib import Path

from .layout import RunPaths


def from_claude(stream: Path, part: dict, n: int) -> list[dict]:
    """Cards (the `cards/<id>.json` shape in layout) from a Claude helper's stream: each refused call
    (`permission_denials`) and each NEEDS A PERSON line."""
    raise NotImplementedError("filled in by the cards piece")


def from_codex(stream: Path, part: dict, n: int) -> list[dict]:
    """Cards from a Codex helper's stream: each refused command and each NEEDS A PERSON line."""
    raise NotImplementedError("filled in by the cards piece")


def from_final_text(text: str, part: dict, n: int) -> list[dict]:
    """Cards from a helper's last words: one per NEEDS A PERSON line."""
    raise NotImplementedError("filled in by the cards piece")


def from_left_out(decided: list[dict], parts_by_work: dict) -> list[dict]:
    """Cards from the left-out Decided lines (`parts_by_work` maps a Work id to its part)."""
    raise NotImplementedError("filled in by the cards piece")


def save(run: RunPaths, cards: list[dict]) -> list[dict]:
    """Writes the cards that are new and returns only those; the same question on the same part is one card."""
    raise NotImplementedError("filled in by the cards piece")


def load(run: RunPaths) -> list[dict]:
    """Every card saved in the run, oldest first."""
    raise NotImplementedError("filled in by the cards piece")
