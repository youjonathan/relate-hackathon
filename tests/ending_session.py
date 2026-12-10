"""The saved example's weekend with one more thing in it, made in a scratch folder (the saved example itself has no ending):
at 11:30:00 Jonathan ends the listing of jonathan-opencode and at 11:32:00 he signs version 3, which keeps every part of
version 2. Built by playing `demo/sessions/make_example.py` with a few more steps run just before it saves."""

import importlib.util
from pathlib import Path
from unittest import mock

from gatekeeper import changes, event, gatekeeper as gk_module

ROOT = Path(__file__).resolve().parents[1]
AGENT = "agent-jonathan-listedopencode"
ENDED_AT, V3_AT = "11:30:00", "11:32:00"
V3 = "version-jonathan-3"


def _make_example():
    spec = importlib.util.spec_from_file_location("make_example_for_ending", ROOT / "demo" / "sessions" / "make_example.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(work: Path, target: Path, *, version_3: bool = True) -> Path:
    """Play the weekend, then the ending (and version 3), and save the three copies as `target`."""
    me = _make_example()
    close = me.Script.close

    def close_after_more(self):
        with mock.patch.object(gk_module, "_now", lambda: self.clock):
            self.at(ENDED_AT)
            self.sign_demo(event.build_ending("jonathan", "jonathan", AGENT))
            self.swap()
            if version_3:
                self.at(V3_AT)
                stays = [me._cid(c) for c in ("history", "pins", "laptop-link", "groundwork", "keyboard-row")]
                self.sign(changes.build_statement("jonathan", "jonathan", V3, "idea-jonathan-clipboardapp", "You paste earlier copies from the keyboard and see them all in one list.",
                                                  "the first plan was already gone; this one keeps what is left", "version-jonathan-2", stays, [], []))
                self.swap()
        close(self)

    with mock.patch.object(me.Script, "close", close_after_more):
        return me.build(work, target)
