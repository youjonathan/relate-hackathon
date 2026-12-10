"""What the review of a part shows, built from what the run already recorded (the `review` key of
`GET /api/agents/<run>/<n>/diff`). Every function here is pure: git and the files are read by the caller
(`agentroutes._diff`) and handed in.

How it is derived, in plain words:

- The promises are the part's "done when" list. The list is the helper's own verdict when it has one, else the list
  the helper was given, else the part's accepted list. A draft list is never a list of promises: with no accepted
  list there are no promises (`promises_from` is null).
- Each promise gets one state, and "passing" is never given without a real passing check:
  the helper has not ended -> "not-checked"; the helper said it did not pass -> "not-done" (its proof is what is
  missing); the helper said nothing about it, or ended with no verdict -> "not-reported"; the helper said it passed
  and the run's tests passed on its work -> "passing"; passed and the tests failed -> "tests-failed"; passed and no
  tests ran -> "reported" (the helper's word alone).
- The tests are the run's test command on this helper's work, read from its merge line (`tests_passed`). With no
  merge line that says true or false, the tests did not run. A merge line refused because the test command changed
  git's state (`CHANGED_STATE_REASON`) says nothing a person can trust about the tests: they count as not run
  (`ran` false, `passed` null).
- A promise names a test only when a test name (`test_x` or `testX`, at least 5 letters) is written in the proof AND
  the same name is on an added line of the helper's diff. A name found in the proof only is not named: never invented.
- "changed" is a few plain sentences, at most 5: the helper's own commit subjects (oldest first, leaving out the
  run's own commits and any subject holding a path, a file name with an extension, a backtick or a test name), then
  one sentence counting new and changed files, then, when every promise names a test, one sentence saying how many
  checks were added (one for each promise). A helper still working with no files yet has no sentences, and a helper
  merged by something else (`merged_elsewhere`) has none either: its diff is empty, which says nothing.
- The caller hides the stored token and private keys in every text of the result.
"""
from __future__ import annotations

import re

SENTENCES_MAX = 5
TEST_NAME = re.compile(r"\b[Tt]est(?:_\w+|[A-Z]\w*)")  # test_name, testName, TestName: not "tests" or "testing"
CODE_LIKE = re.compile(r"[/`]|\w\.[A-Za-z0-9]{1,5}\b")  # a slash, a backtick, or a file name with an extension
EMPTY = {"ran": False, "passed": None}
CHANGED_STATE_REASON = "changed the integration branch's git state"  # the reason `overnight/merge.py` gives for it
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]


def tests_of(merge: dict | None) -> dict:
    """`{"ran", "passed"}` from the helper's merge view (`agentroutes._merge_view`) or merge line."""
    merge = merge or {}
    if CHANGED_STATE_REASON in str(merge.get("reason") or ""):
        return dict(EMPTY)  # the test command touched git's state: it ran, but its answer is not trusted
    passed = merge.get("tests_passed")
    if passed is True or passed is False:
        return {"ran": True, "passed": passed}
    return dict(EMPTY)


def promise_list(record: dict, accepted: list[str]) -> tuple[list[dict], str | None]:
    """`([{"k", "item", "passed", "proof"}], promises_from)`: the verdict's items, else the list the helper was
    given, else the part's accepted list; `([], None)` when there is none."""
    verdict = record.get("done_when")
    if isinstance(verdict, dict) and isinstance(verdict.get("items"), list) and verdict["items"]:
        out = []
        for i, row in enumerate(verdict["items"], 1):
            row = row if isinstance(row, dict) else {"item": row}
            out.append({"k": row.get("k") or i, "item": str(row.get("item") or ""), "passed": row.get("passed"),
                        "proof": str(row.get("proof") or "")})
        return out, "accepted"
    for given in (record.get("given_done_when"), accepted):
        if isinstance(given, list) and given:
            return [{"k": i, "item": str(item), "passed": None, "proof": ""} for i, item in enumerate(given, 1)], "accepted"
    return [], None


def added_lines(diff: str) -> list[str]:
    return [line[1:] for line in (diff or "").splitlines() if line.startswith("+") and not line.startswith("+++")]


def test_name(proof: str, added: list[str]) -> str | None:
    """The first test name in `proof` that is also on an added line of the diff; else null."""
    for found in TEST_NAME.finditer(proof or ""):
        name = found.group(0)
        if len(name) >= 5 and any(re.search(r"\b" + re.escape(name) + r"\b", line) for line in added):
            return name
    return None


def state_of(ended: bool, passed, tests: dict) -> str:
    if not ended:
        return "not-checked"
    if passed is False:
        return "not-done"
    if passed is not True:
        return "not-reported"
    if tests["ran"]:
        return "passing" if tests["passed"] else "tests-failed"
    return "reported"


def promises(record: dict, accepted: list[str], ended: bool, tests: dict, diff: str) -> tuple[list[dict], str | None]:
    items, source = promise_list(record, accepted)
    added = added_lines(diff)
    out = []
    for row in items:
        state = state_of(ended, row["passed"], tests)
        out.append({"k": row["k"], "text": row["item"], "state": state,
                    "test": test_name(row["proof"], added), "proof": row["proof"]})
    return out, source


def counts(diff: str) -> tuple[int, int]:
    """(files added, other files) in a diff text."""
    heads = len(re.findall(r"^diff --git ", diff or "", flags=re.M))
    new = len(re.findall(r"^new file mode ", diff or "", flags=re.M))
    return new, max(heads - new, 0)


def count_sentence(new: int, other: int) -> str:
    def files(n: int, word: str = "file") -> str:
        return f"{n} {word}" + ("" if n == 1 else "s")
    if new and other:
        return f"Made {files(new, 'new file')} and changed {other} other."  # stand-in words (review of a part)
    if new:
        return f"Made {files(new, 'new file')}."  # stand-in words (review of a part)
    if other:
        return f"Changed {files(other)}."  # stand-in words (review of a part)
    return "Changed no files."  # stand-in words (review of a part)


def subject_sentences(subjects: list[str], own_prefix: str) -> list[str]:
    """The commit subjects fit for the closed view: not the run's own, none holding a path, a file name, a backtick or
    a test name; each with a capital first letter and a final period; no repeats."""
    out = []
    for raw in subjects:
        text = " ".join(str(raw or "").split())
        if not text or text.startswith(own_prefix) or CODE_LIKE.search(text) or TEST_NAME.search(text):
            continue
        text = text[0].upper() + text[1:]
        if text[-1] not in ".!?":
            text += "."
        if text not in out:
            out.append(text)
    return out


def checks_sentence(count: int) -> str:
    """"Added three checks, one for each promise." (number words one to twelve, digits beyond)."""
    if count == 1:
        return "Added a check for the promise."  # stand-in words (review of a part)
    word = NUMBER_WORDS[count] if count < len(NUMBER_WORDS) else str(count)
    return f"Added {word} checks, one for each promise."  # stand-in words (review of a part)


def changed_sentences(subjects: list[str], own_prefix: str, new: int, other: int, every_promise_tested: bool,
                      count_of_promises: int) -> list[str]:
    tail = [count_sentence(new, other)]
    if every_promise_tested and count_of_promises:
        tail.append(checks_sentence(count_of_promises))
    return subject_sentences(subjects, own_prefix)[:SENTENCES_MAX - len(tail)] + tail


def review(record: dict, merge: dict | None, accepted: list[str], session_row: dict | None, subjects: list[str],
           diff: str, own_prefix: str, merged_elsewhere: bool = False) -> dict:
    """The `review` object. `merge` is the helper's merge view (or null), `accepted` the part's accepted list
    ([] when none), `session_row` the session list row of the helper's session (or null), `subjects` the commit
    subjects of its branch, oldest first, `diff` its whole diff text. `merged_elsewhere`: something else merged the branch
    (the merge line says it was already merged and holds no commit), so the diff is empty and shows nothing of it."""
    ended = bool(record.get("ended_at") or record.get("end_reason"))
    tests = tests_of(merge)
    listed, source = promises(record, accepted, ended, tests, diff)
    new, other = counts(diff)
    if merged_elsewhere or (not ended and not (new or other)):
        sentences = []
    else:
        sentences = changed_sentences(subjects, own_prefix, new, other,
                                      bool(listed) and all(p["test"] for p in listed), len(listed))
    row = session_row or {}
    return {"name": row.get("name") or None, "laptop": row.get("laptop") or None, "ended": ended,
            "finished": record.get("end_reason") == "finished", "promises_from": source, "promises": listed,
            "tests": tests, "files_new": new, "files_changed": other, "changed": sentences,
            "merged_elsewhere": bool(merged_elsewhere)}
