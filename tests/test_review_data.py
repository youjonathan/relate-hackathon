"""The `review` of a part: the pure derivation (`gatekeeper/reviewdata.py`) and the diff route that carries it."""
import json
import subprocess

from gatekeeper import reviewdata
from gatekeeper.overnight import layout
from test_agentroutes import add_helper, ended_run, page, slow  # noqa: F401  (the `page` fixture)
from test_hooks import CHOICE_MATCH  # noqa: F401
from test_overnight_run import kitchen  # noqa: F401
from test_agentroutes import ups, world  # noqa: F401

PREFIX = "All-Nighter: "
ADDED = "diff --git a/t.py b/t.py\nnew file mode 100644\n--- /dev/null\n+++ b/t.py\n@@ -0,0 +1,2 @@\n+def test_pinnedCopy():\n+    pass\n"
VERDICT = {"all_passed": True, "items": [{"k": 1, "item": "Pinned copies stay", "passed": True,
                                          "proof": "test_pinnedCopy checks it"}]}


def build(record=None, merge=None, accepted=(), row=None, subjects=(), diff=ADDED):
    base = {"ended_at": "2026-12-10T01:00:00", "end_reason": "finished", "done_when": VERDICT}
    return reviewdata.review({**base, **(record or {})}, merge, list(accepted), row, list(subjects), diff, PREFIX)


def states(**kw):
    return [p["state"] for p in build(**kw)["promises"]]


def verdict(*passed):
    return {"done_when": {"items": [{"k": i, "item": f"item {i}", "passed": p, "proof": "p"}
                                    for i, p in enumerate(passed, 1)]}}


def test_every_state_of_a_promise():
    ok = {"tests_passed": True}
    assert states(record={"ended_at": None, "end_reason": None}) == ["not-checked"]
    assert states(record=verdict(False), merge=ok) == ["not-done"]
    assert states(record=verdict(None), merge=ok) == ["not-reported"]
    assert states(record={"done_when": None, "given_done_when": ["a"]}, merge=ok) == ["not-reported"]
    assert states(record=verdict(True), merge=ok) == ["passing"]
    assert states(record=verdict(True), merge={"tests_passed": False}) == ["tests-failed"]
    assert states(record=verdict(True), merge=None) == ["reported"]
    assert states(record=verdict(True), merge={"tests_passed": None}) == ["reported"]


def test_passing_needs_the_helpers_pass_and_passing_tests():
    for passed in (False, None):
        for tests in (True, False, None):
            assert states(record=verdict(passed), merge={"tests_passed": tests}) != ["passing"]
    assert states(record=verdict(True), merge={"tests_passed": False}) != ["passing"]
    assert build(record=verdict(True), merge={"tests_passed": True})["tests"] == {"ran": True, "passed": True}
    assert build(merge=None)["tests"] == {"ran": False, "passed": None}


def test_a_test_name_needs_the_proof_and_an_added_line():
    assert build()["promises"][0]["test"] == "test_pinnedCopy"
    only_proof = build(diff="diff --git a/x b/x\n+print(1)\n")
    assert only_proof["promises"][0]["test"] is None
    on_removed_line = build(diff="diff --git a/x b/x\n-def test_pinnedCopy():\n context test_pinnedCopy\n")
    assert on_removed_line["promises"][0]["test"] is None
    no_name = build(record={"done_when": {"items": [{"k": 1, "item": "i", "passed": True, "proof": "it tests well"}]}})
    assert no_name["promises"][0]["test"] is None
    camel = build(record={"done_when": {"items": [{"k": 1, "item": "i", "passed": True, "proof": "see testPinned"}]}},
                  diff="diff --git a/x b/x\n+function testPinned() {}\n")
    assert camel["promises"][0]["test"] == "testPinned"


def test_the_list_comes_from_the_verdict_then_the_given_list_then_the_accepted_one_and_never_a_draft():
    record = {"done_when": None, "given_done_when": ["given one"]}
    got = build(record=record, accepted=["accepted one", "accepted two"])
    assert got["promises_from"] == "accepted" and [p["text"] for p in got["promises"]] == ["given one"]
    got = build(record={"done_when": None}, accepted=["accepted one", "accepted two"])
    assert [p["text"] for p in got["promises"]] == ["accepted one", "accepted two"]
    assert [p["k"] for p in got["promises"]] == [1, 2]
    got = build(record={"done_when": None, "drafted_done_when": True}, accepted=[])
    assert got["promises"] == [] and got["promises_from"] is None
    assert build()["promises"][0]["text"] == "Pinned copies stay"


def test_changed_keeps_plain_subjects_and_counts_the_files():
    subjects = ["pinned copies are kept", "All-Nighter: save work in progress", "Fix src/app/x.js", "use `foo`",
                "rename notes.py", "Add test_pinnedCopy", "Plain one."]
    got = build(subjects=subjects)["changed"]
    assert got == ["Pinned copies are kept.", "Plain one.", "Made 1 new file.", "Added a check for the promise."]
    for sentence in got:
        assert "/" not in sentence and "`" not in sentence and "test_" not in sentence


def test_the_count_sentences_and_the_five_sentence_cap():
    assert reviewdata.count_sentence(2, 1) == "Made 2 new files and changed 1 other."
    assert reviewdata.count_sentence(0, 3) == "Changed 3 files."
    assert reviewdata.count_sentence(1, 0) == "Made 1 new file."
    assert reviewdata.count_sentence(0, 1) == "Changed 1 file."
    assert reviewdata.count_sentence(0, 0) == "Changed no files."
    diff = ADDED + "diff --git a/o b/o\n--- a/o\n+++ b/o\n+x\n"
    got = build(subjects=[f"change number {c}" for c in "abcdefgh"], diff=diff)
    assert len(got["changed"]) == 5 and got["changed"][-2:] == ["Made 1 new file and changed 1 other.",
                                                                "Added a check for the promise."]
    assert (got["files_new"], got["files_changed"]) == (1, 1)
    two = build(record={"done_when": {"items": [{"k": k, "item": "i", "passed": True, "proof": "test_pinnedCopy"}
                                                 for k in (1, 2)]}})
    assert two["changed"][-1] == "Added a check for each promise."
    untested = build(diff="diff --git a/x b/x\n+1\n")
    assert untested["changed"] == ["Changed 1 file."]


def test_the_name_laptop_and_ended_flags():
    got = build(row={"name": "emma-claude-2", "laptop": "emma"})
    assert (got["name"], got["laptop"], got["ended"], got["finished"]) == ("emma-claude-2", "emma", True, True)
    open_ = build(record={"ended_at": None, "end_reason": None})
    assert (open_["name"], open_["laptop"], open_["ended"], open_["finished"]) == (None, None, False, False)
    assert build(record={"end_reason": "checklist-failed"})["finished"] is False


# ---- through the diff route ----------------------------------------------------------------------------------------

def commit_branch(kitchen, run, name, subject, body):
    """A branch off the run's branch with one commit that adds `t.py` holding `body`."""
    integration = json.loads(run.run_json.read_text())["integration_branch"]
    folder = kitchen.world.tmp / f"wt-{name}"
    repo = str(kitchen.repo)
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", "-b", name, str(folder), integration], check=True)
    (folder / "t.py").write_text(body)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(folder)]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "--no-verify", "-m", subject], check=True)
    subprocess.run(["git", "-C", repo, "worktree", "remove", str(folder)], check=True)


def test_the_diff_route_carries_the_review_and_hides_a_token(page, kitchen, monkeypatch):
    from gatekeeper.overnight import safety
    token = "sk-ant-oat01-MADEUPMADEUPMADEUP"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    run = ended_run(page, kitchen, [CHOICE_MATCH], slow(1))
    branch = f"overnight/{run.root.name}/review"
    commit_branch(kitchen, run, branch, "keep pinned copies", f"def test_pinnedCopy():\n    token = '{token}'\n")
    verdict_ = {"all_passed": True, "items": [{"k": 1, "item": f"copies stay {token}", "passed": True,
                                               "proof": "test_pinnedCopy passes"}]}
    add_helper(run, 2, branch, ended_at="2026-12-10T01:00:00", end_reason="finished", done_when=verdict_)
    page.server.agents_state.cache.clear()
    code, answer = page.get(f"/api/agents/{run.root.name}/2/diff")
    assert code == 200, answer
    assert {"ok", "key", "branch", "against", "part", "files", "diff", "cut", "review"} <= set(answer)
    review = answer["review"]
    assert review["ended"] and review["finished"] and review["promises_from"] == "accepted"
    assert review["tests"] == {"ran": False, "passed": None}
    assert review["promises"][0]["state"] == "reported" and review["promises"][0]["test"] == "test_pinnedCopy"
    assert review["promises"][0]["text"] == "copies stay [token]"
    assert review["changed"] == ["Keep pinned copies.", "Made 1 new file.", "Added a check for the promise."]
    assert review["name"] is None and token not in json.dumps(answer)
    merges = layout.read_jsonl(run.merges)
    run.merges.write_text("".join(json.dumps(m) + "\n" for m in merges) + json.dumps(
        {"n": 2, "branch": branch, "merged": False, "tests_passed": True, "reason": "x", "at": "2026-12-10T02:00:00"}) + "\n")
    page.server.agents_state.cache.clear()
    assert page.get(f"/api/agents/{run.root.name}/2/diff")[1]["review"]["promises"][0]["state"] == "passing"
