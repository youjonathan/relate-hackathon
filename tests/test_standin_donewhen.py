"""The stand-in `claude -p` (tools/real-session/standin_claude.py) reports a part's "done when" items the way a
real helper is told to: one `DONE-WHEN <k>: PASS|FAIL - ...` line per item, from the tests it really ran.

No model, no hooks, no network: the stand-in runs in a temporary folder with no `.claude` settings."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STANDIN = REPO / "tools" / "real-session" / "standin_claude.py"

HEAD = "This part is finished only when every item below is true:"
NOTE = "Your part is: Pins\nThe note says: Add a function pins in `pantry/pins.py`, with a unittest in `tests/test_pins.py`.\n"


def load():
    spec = importlib.util.spec_from_file_location("standin_claude_donewhen", STANDIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prompt_with(items):
    block = "\n".join(f"{k}. {item}" for k, item in enumerate(items, 1))
    return NOTE + "\n" + HEAD + "\n" + block + "\nBefore you end, check each item.\n"


def project(tmp_path, broken=False):
    for package in ("pantry", "tests"):
        (tmp_path / package).mkdir()
        (tmp_path / package / "__init__.py").write_text("", encoding="utf-8")
    if broken:   # a test the stand-in did not write, which fails when the stand-in runs the tests
        (tmp_path / "tests" / "test_broken.py").write_text(
            "import unittest\n\n\nclass B(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(False)\n", encoding="utf-8")
    return tmp_path


def run(tmp_path, prompt):
    done = subprocess.run([sys.executable, str(STANDIN), "-p", prompt, "--standin-pause", "0", "--output-format", "stream-json",
                           "--verbose"], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    lines = [json.loads(l) for l in done.stdout.splitlines() if l.strip()]
    texts = [b["text"] for l in lines if l["type"] == "assistant" for b in l["message"]["content"] if b["type"] == "text"]
    result = next(l for l in lines if l["type"] == "result")
    return texts[-1], result["result"]


def report_lines(text):
    return [l for l in text.splitlines() if l.startswith("DONE-WHEN ")]


def test_items_are_read_from_the_prompts_block():
    standin = load()
    assert standin.done_when_items(prompt_with(["First.", "Second one."])) == ["First.", "Second one."]
    assert standin.done_when_items(NOTE) == []


def test_one_line_per_item_each_pass_when_the_tests_pass(tmp_path):
    last, result = run(project(tmp_path), prompt_with(["One.", "Two.", "Three."]))
    for text in (last, result):
        assert report_lines(text) == [
            "DONE-WHEN 1: PASS - checked by test_name, which passes",
            "DONE-WHEN 2: PASS - checked by test_describe, which passes",
            "DONE-WHEN 3: PASS - checked by test_describe_is_text, which passes"]


def test_extra_items_have_no_check(tmp_path):
    last, _ = run(project(tmp_path), prompt_with(["One.", "Two.", "Three.", "Four."]))
    assert report_lines(last)[3] == "DONE-WHEN 4: FAIL - no check written for this one"
    assert all("PASS" in l for l in report_lines(last)[:3])


def test_a_failing_test_run_makes_every_item_fail(tmp_path):
    last, _ = run(project(tmp_path, broken=True), prompt_with(["One.", "Two.", "Three."]))
    assert report_lines(last) == ["DONE-WHEN 1: FAIL - test_name fails", "DONE-WHEN 2: FAIL - test_describe fails",
                                  "DONE-WHEN 3: FAIL - test_describe_is_text fails"]


def test_no_block_no_lines(tmp_path):
    last, result = run(project(tmp_path), NOTE)
    assert report_lines(last) == [] and report_lines(result) == []
    assert re.match(r"done\. ", last)


def test_no_lines_when_the_tests_never_ran():
    standin = load()
    assert standin.done_when_lines(["One."], ["test_name"], None) == []
