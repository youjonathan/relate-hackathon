"""The demo tests (docs/demo-tests.md): a test for each demo step, kept in the team's own project folder and
run by this laptop's runner on this laptop's own checkout; each result is a `TestRun` record OF the step,
written through the gatekeeper by the laptop's helper identity. Only results travel between laptops, never a
test's command.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
"""

KIND = "TestRun"
FIELDS = ("at", "result", "commit", "dirty", "seconds", "exit_code", "output")
RESULTS = ("passed", "failed", "timed out")
SWITCH = "demo_tests"
OUTPUT_MAX = 2000          # characters of a test's output kept in its record: the last lines
FOLDER = "demo-tests"      # the folder in the team's project that holds the tests
TESTS_FILE = "tests.toml"  # in FOLDER: each step's command and time limit

# the slip lines the laptop's helper needs to record a test result
SLIP_LINES = (f"add {KIND} ({', '.join(FIELDS)})", f"link {KIND} OF DemoStep")


def main(argv=None) -> int:
    """`python -m gatekeeper demo test ...` (docs/demo-tests.md). Not built yet."""
    import sys
    print("error: the demo tests are not built yet", file=sys.stderr)
    return 1
