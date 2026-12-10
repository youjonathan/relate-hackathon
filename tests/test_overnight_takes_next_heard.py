"""A hand-off the runner recorded reaches the helper (docs/handout.md, "Hearing a hand-off"): the runner's own call
(`takenext.next_for`, the one `fill` makes) records the program's Handout, and a helper of this laptop, going through the
hooks as `test_handout_heard.py` does with the switch `talk` on, is told the program's line for that very record. Every `up` and
every hook is a real subprocess; no helper program runs."""
from datetime import datetime, timezone

from gatekeeper.overnight import plan, takenext
from test_handout_heard import context, heard_handouts, hook, on, step, two_helpers, ups, world  # noqa: F401


def test_a_helper_of_this_laptop_is_told_the_hand_off_the_runner_recorded_for_it(world, ups, on):
    two_helpers(world, ups)   # version 2 is current and both helpers have heard it
    the_plan = plan.read_plan(world.laptop)
    tonight = {"running": set(), "finished": set(), "merged": set(), "skipped": set()}
    taken = takenext.next_for(world.laptop, the_plan, tonight, set(), datetime.now(timezone.utc))
    assert taken is not None and taken["took"] is True and taken["by"] == ""   # the program chose it, as `fill` is told
    out, _, _ = hook(world, "UserPromptSubmit", extra={"prompt": "go"})
    said = context(out)
    assert said.startswith("The program handed you “")
    assert said == f"The program handed you “{taken['part']['title']}” (version version-laptop-v2)."
    [heard] = heard_handouts(world)
    assert heard["id"] == taken["handout"]
    assert step(world) == ""   # told once

