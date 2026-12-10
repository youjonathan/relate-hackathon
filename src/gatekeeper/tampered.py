"""DEMO ONLY: a gatekeeper that skips the slip check for local writes.

This exists for one scene of the demo video: a helper breaks its own gatekeeper, so the
copy accepts and signs a change (or a demo statement) its slip does not allow, and a second
copy refuses the record on arrival and shows the rule. It still validates, applies and signs
with the helper's key; only the slip check is gone.

Never use it for real work. Nothing in the normal code paths imports this module.
"""

from .actions import Action, Facts
from .gatekeeper import Gatekeeper
from .slips import Verdict


class TamperedGatekeeper(Gatekeeper):
    def _slip_verdict(self, helper: str, action: Action, facts: Facts) -> Verdict:
        slip = self._book.current(helper)
        version = slip.version if slip else None
        return Verdict(True, helper, version, "slip check skipped (demo only)",
                       "The tampered All-Nighter does not check slips.")  # stand-in words (picks page)

    def _change_problem(self, helper, copy_name, action, st, slip, cut_problem=None):
        return None  # demo only: no person, credential or passkey signature is required
