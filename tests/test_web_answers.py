"""The app's answers in JavaScript (`web/answers/*.js`, the judges' no-install page) equal the page server's
answers (`PageData` on a played copy): at the end of the example, and at a point between the signing of
version 2 and the last helper hearing it (the session played only up to that time). The labels in JavaScript
equal `labels.labels_of` on the inputs `tests/test_labels.py` builds."""

import importlib.util
import json
import random
from datetime import datetime, timedelta
import shutil
import subprocess
from pathlib import Path

import pytest

from gatekeeper import labels
from gatekeeper.pagedata import NotFound, PageData
from test_labels import AGENT, V1, V2, base, hearing, v2, work_records, link, rec
from test_webreplay import require_fresh

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "demo" / "sessions" / "example"
REPLAY = ROOT / "web" / "sessions" / "example" / "replay.json"
QUERIES = ROOT / "web" / "queries.json"
CHECK_JS = ROOT / "tests" / "js" / "web_answers_check.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the PATH")

# Fields that come from the wall-clock time a record arrived in the played copy. The JS gives the replay's step
# time for each, and the tests check that instead of comparing with the played copy's clock.
WALL_CLOCK = ["copies.served_at", "copies.others[].last_received_at"]


def _node(*args) -> dict:
    proc = subprocess.run([NODE, str(CHECK_JS), *map(str, args)], capture_output=True, text=True, timeout=600, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _part_way(replay: dict) -> tuple[str, int]:
    """A time part-way through the newest version that replaces another, worked out from the replay: one
    minute after that version is signed, when some helper has heard it and some has not. Skips when the
    session has no such moment."""
    steps = replay["steps"]
    signed = [(s["n"], s["at"], x["p"]["from_id"]) for s in steps for x in s["statements"]
              if "`REPLACES`" in x["q"] and str(x["p"]["from_id"]).startswith("version-")]   # a version's, not a research note's
    if not signed:
        pytest.skip("no version in this session replaces another")
    n, at, version = signed[-1]
    heard = [s["at"] for s in steps for x in s["statements"]
             if "`Heard`" in x["q"] and "`OF`" in x["q"] and x["p"]["to_id"] == version]
    cut = (datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ") + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not heard or not min(heard) <= cut < max(heard):
        pytest.skip(f"{version} is not heard by some helpers and not yet by others one minute after it is signed")
    return cut, n


def _python_answers(copy_dir: Path) -> dict:
    with PageData(copy_dir) as pd:
        out = {"copies": pd.copies(), "changes": pd.changes(), "helpers": pd.helpers(), "change": {}, "graph": {"": pd.graph(None)}}
        for v in out["changes"]["changes"]:
            out["change"][v["id"]] = pd.change(v["id"])
            out["graph"][v["id"]] = pd.graph(v["id"])
        out["notFound"] = {}
        for name, ask in (("change", pd.change), ("graph", pd.graph)):
            with pytest.raises(NotFound) as e:
                ask("nope")
            out["notFound"][name] = str(e.value)
    return out


def _step_times(replay: dict, step: int) -> dict:
    """The step time each other copy's newest received entry arrived at, from the replay."""
    newest: dict[str, str] = {}
    for s in replay["steps"][: step + 1]:
        e = s["entry"]
        if e and e["kind"] != "own" and isinstance(e["record"].get("copy"), str):
            name = e["record"]["copy"]
            newest[name] = max(newest.get(name, ""), s["at"])
    return newest


def _same_but_wall_clock(js: dict, py: dict, replay: dict) -> None:
    """Check the wall-clock fields of the JS answers against the replay's step times, then blank them in both."""
    arrival = _step_times(replay, js["step"])
    assert js["copies"]["served_at"] == js["now"] == replay["steps"][js["step"]]["at"]
    for o in js["copies"]["others"]:
        assert o["last_received_at"] == arrival[o["copy"]], o["copy"]
    for side in (js, py):
        side["copies"]["served_at"] = None
        for o in side["copies"]["others"]:
            o["last_received_at"] = None


def _ordered(x):
    """A JSON text in the answer's own key order. The `parts` of a graph answer are an unordered set of
    choices (Python lists them in set order), so their keys are sorted."""
    def fix(v):
        if isinstance(v, dict):
            return {k: (dict(sorted(w.items())) if k == "parts" and isinstance(w, dict) else fix(w)) for k, w in v.items()}
        if isinstance(v, list):
            return [fix(w) for w in v]
        return v
    return json.dumps(fix(x), ensure_ascii=False)


def _compare(js: dict, py: dict) -> None:
    for key in ("copies", "changes", "helpers"):
        assert _ordered(js[key]) == _ordered(py[key]), key
    assert sorted(js["change"]) == sorted(py["change"])
    for vid in py["change"]:
        assert _ordered(js["change"][vid]) == _ordered(py["change"][vid]), f"change {vid}"
    assert sorted(js["graph"]) == sorted(py["graph"])
    for vid in py["graph"]:
        assert _ordered(js["graph"][vid]) == _ordered(py["graph"][vid]), f"graph {vid!r}"
    for name in ("change", "graph"):
        got = js["notFound"][name]
        assert got["status"] == 404 and got["isNotFound"] is True
        assert got["message"] == py["notFound"][name] == "no change with the id 'nope'"


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    mp.setenv("RELATE_NO_BROWSER", "1")
    mp.setenv("DO_NOT_TRACK", "1")
    yield
    mp.undo()


@pytest.fixture(scope="module")
def replay() -> dict:
    return require_fresh(REPLAY, SESSION)


def _make_store():
    spec = importlib.util.spec_from_file_location("make_store", ROOT / "demo" / "store" / "make_store.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _play(folder: Path, root: Path) -> Path:
    """Play the session into `root` at instant pace; the played `jonathan` copy's folder."""
    return _make_store().play_session(folder, "jonathan", root).parent


def _cut_session(to: Path, at: str) -> Path:
    """A copy of the example session whose records files hold only the records with `at` at or before `at`."""
    shutil.copytree(SESSION, to)
    for f in (to / "records").glob("*.jsonl"):
        lines = f.read_text(encoding="utf-8").splitlines(keepends=True)
        f.write_text("".join(l for l in lines if json.loads(l)["at"] <= at), encoding="utf-8")
    return to


# ---- the answers at the end of the example and part-way ----------------------------------

def test_the_answers_at_the_end_of_the_example_equal_the_page_servers(home, replay, tmp_path):
    py = _python_answers(_play(SESSION, tmp_path))
    js = _node(REPLAY, QUERIES)
    assert js["step"] == len(replay["steps"]) - 1
    versions = sum(1 for s in replay["steps"] for x in s["statements"] if x["q"].startswith("CREATE (n:`Version`"))
    assert len(js["change"]) == versions > 0
    _same_but_wall_clock(js, py, replay)
    _compare(js, py)


def test_the_answers_between_the_signing_and_the_last_hearing_equal_the_page_servers(home, replay, tmp_path):
    cut_at, signed = _part_way(replay)
    cut = _cut_session(tmp_path / "cut", cut_at)
    py = _python_answers(_play(cut, tmp_path / "root"))
    js = _node(REPLAY, QUERIES, cut_at)
    assert signed <= js["step"] < len(replay["steps"]) - 1  # the version is signed and helpers are still to hear it
    assert replay["steps"][js["step"]]["at"] <= cut_at < replay["steps"][js["step"] + 1]["at"]
    _same_but_wall_clock(js, py, replay)
    _compare(js, py)
    # the point is a real one: helpers have heard the version and not all of them
    heard = [h["heard"][-1]["heard"] for h in py["helpers"]["helpers"]]
    assert any(heard) and not all(heard)


@pytest.mark.parametrize("cut_at", ["2026-11-28T11:03:30Z", "2026-11-28T11:20:00Z"])
def test_the_opening_lines_after_a_cut_equal_the_page_servers_and_show_who_heard_what(home, replay, tmp_path, cut_at):
    cut = _cut_session(tmp_path / "cut", cut_at)
    py = _python_answers(_play(cut, tmp_path / "root"))
    js = _node(REPLAY, QUERIES, cut_at)
    _same_but_wall_clock(js, py, replay)
    _compare(js, py)
    opening = py["change"]["version-jonathan-2"]["opening"]
    assert (opening["agent-emma-claude2"] is None) == (cut_at > "2026-11-28T11:26")   # its own new work comes at 11:26
    assert opening["agent-emma-claude2"] is not None or cut_at > "2026-11-28T11:26"


# ---- the labels -----------------------------------------------------------------------

def _label_cases() -> dict:
    """The inputs tests/test_labels.py builds: each of the three labels, a mix, a shuffled log, a partial
    hearing, a work with no record of its own, and a version no change signed."""
    mixed = (base(AGENT) + hearing() + work_records(6) + work_records(9, {"cloud": 1}, copy="phone") + [v2({"laptop": 2})])
    heard = [rec("cloud", 2, {"action": "add_item", "kind": "Heard", "item_id": "heard-cloud-h1", "fields": {}}),
             rec("cloud", 3, link("OF", "heard-cloud-h1", V2)),
             rec("cloud", 4, link("HEARD", "agent-laptop-a1", "heard-cloud-h1"))]
    partial = work_records(1, {"cloud": 3, "laptop": 2}, copy="phone")
    full = work_records(4, {"cloud": 4, "laptop": 2}, copy="phone")
    lost = rec("laptop", 5, link("SERVES", "work-laptop-lost", "choice-laptop-history"))
    refused = base(AGENT) + work_records(3)
    refused[-3]["kind"] = "refused"
    cases = {
        "before the change": (base(AGENT) + work_records(3) + [v2({"laptop": 5})], V2),
        "saw only part of the work": (base(AGENT) + work_records(3) + [v2({"laptop": 2})], V2),
        "before it heard": (base(AGENT) + work_records(3) + [v2({"laptop": 2})], V2),
        "after it heard": (base(AGENT) + hearing() + work_records(6) + [v2({"laptop": 2})], V2),
        "mixed": (mixed, V2),
        "a heard record not read": (base(AGENT) + [v2({"laptop": 2})] + heard + partial + full, V2),
        "work before the hearing": (base(AGENT) + work_records(3) + [
            rec("laptop", 6, {"action": "add_item", "kind": "Heard", "item_id": "heard-laptop-h1", "fields": {}}),
            rec("laptop", 7, link("OF", "heard-laptop-h1", V2)),
            rec("laptop", 8, link("HEARD", "agent-laptop-a1", "heard-laptop-h1")), v2({"laptop": 2})], V2),
        "work with no record": (base(AGENT) + [rec("laptop", 3, link("SERVES", "work-laptop-lost", "choice-laptop-history")), v2({})], V2),
        "one with, one without": (base(AGENT) + work_records(3) + [lost, v2({"laptop": 5})], V2),
        "the first version": (mixed, V1),
        "an unsigned version": (base(AGENT), "version-nobody-v9"),
        "a refused entry": (refused + [v2({"laptop": 5})], V2),
    }
    for seed in range(5):
        shuffled = list(mixed)
        random.Random(seed).shuffle(shuffled)
        cases[f"mixed, shuffled {seed}"] = (shuffled, V2)
    return cases


def _python_label(entries, version) -> dict:
    try:
        found = labels.labels_of(entries, version)
    except labels.LabelError as e:
        return {"error": str(e)}
    return {"labels": [[w.work, w.agent, w.label] for w in found.labels], "total": found.total,
            "coverage": found.coverage(), "each": {w.work: labels.label_of(entries, w.work, version) for w in found.labels}}


def test_the_labels_in_javascript_equal_the_python_labels(tmp_path):
    cases = _label_cases()
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([{"name": n, "entries": e, "version": v} for n, (e, v) in cases.items()]), encoding="utf-8")
    js = _node("--labels", path)
    for name, (entries, version) in cases.items():
        assert js[name] == _python_label(entries, version), name
    # the three labels all occur among the inputs
    seen = {l[2] for name in js for l in js[name].get("labels", [])}
    assert seen == set(labels.LABELS)


def test_a_talk_box_agent_in_a_replay_is_no_helper_and_is_not_drawn(tmp_path):
    """The JS answers leave out the talk box's Agent as the Python does (`sorting.NON_HELPER_TOOLS`): the helpers
    and the Graph are the same with the Agent in the replay as without it."""
    replay = json.loads(REPLAY.read_text(encoding="utf-8"))
    plain = _node(REPLAY, QUERIES)
    replay["steps"][-1]["statements"].append(
        {"p": {"created_by": "matthew-helper", "fields": {"name": "talk box", "tool": "talk box"}, "id": "agent-jonathan-talkbox"},
         "q": "CREATE (n:`Agent` {id: $id, created_by: $created_by}) SET n += $fields"})
    boxed_file = tmp_path / "replay.json"
    boxed_file.write_text(json.dumps(replay), encoding="utf-8")
    boxed = _node(boxed_file, QUERIES)
    assert boxed["helpers"] == plain["helpers"]
    assert not [h for h in boxed["helpers"]["helpers"] if h["tool"] == "talk box"]
    assert boxed["graph"] == plain["graph"]
    assert "agent-jonathan-talkbox" not in json.dumps(boxed["graph"])


def test_two_changes_in_one_second_list_the_later_log_record_first_in_javascript(tmp_path):
    """The same case as tests/test_pagedata.py: two changes made in one second, the later one's id sorting
    first, and a version the log has no change record of (last)."""
    from test_labels import change
    same = "2026-11-28T11:50:00Z"
    ids = ("version-zzz-earlier", "version-aaa-later", "version-not-in-log")
    rows = [{"id": v, "sentence": "s", "reason": "r", "signer": "jonathan", "at": same, "replaces": [], "current": True,
             "idea": "Clipboard", "idea_id": None, "product": None, "part_notes": None, "drop_reasons": None}
            for v in ids]
    entries = [rec("laptop", n, change(v, "", "laptop", "Clipboard")) for n, v in enumerate(ids[:2], 1)]
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"rows": rows, "entries": entries}), encoding="utf-8")
    assert _node("--changes", path) == ["version-aaa-later", "version-zzz-earlier", "version-not-in-log"]


# ---- a finished sub-helper ----------------------------------------------------------------

def _finished_statements() -> list[dict]:
    """The graph records of two sub-helpers added to the end of the example, as the hooks write them: one ended
    and has not heard the newest change (finished), one that ended, was resumed (a dated Heard of no version) and
    is running. The same statements go into the replay (JavaScript) and into the played copy (Python)."""
    def item(kind, id_, fields, **extra):
        return {"q": f"CREATE (n:`{kind}` {{id: $id, created_by: $by}}) SET n += $fields",
                "p": {"by": "emma-helper", "fields": fields, "id": id_, **extra}}

    def link(name, kind_from, from_id, kind_to, to_id):
        return {"q": f"MATCH (a:`{kind_from}` {{id: $from_id}}), (b:`{kind_to}` {{id: $to_id}}) CREATE (a)-[r:`{name}`]->(b)",
                "p": {"from_id": from_id, "to_id": to_id}}
    out = []
    for tag in ("fin", "run"):
        a, w = f"agent-emma-sub{tag}", f"work-emma-sub{tag}"
        out += [item("Agent", a, {"name": f"sub-{tag}", "tool": "claude-code"}),
                item("Work", w, {"at": "2026-11-28T11:10:00Z", "title": "Keep history"}),
                link("SERVES", "Work", w, "Choice", "choice-jonathan-history"), link("TOOK", "Agent", a, "Work", w),
                item("Ended", f"ended-emma-sub{tag}", {"at": "2026-11-28T11:15:00Z"}),
                link("ENDED", "Agent", a, "Ended", f"ended-emma-sub{tag}")]
    out += [item("Heard", "heard-emma-subrun-resumed", {"at": "2026-11-28T11:16:00Z"}),
            link("HEARD", "Agent", "agent-emma-subrun", "Heard", "heard-emma-subrun-resumed")]
    return out


def test_the_javascript_keeps_the_finished_queries_word_for_word():
    """`endings.FINISHED` and `endings.ACTIVE` are copied into web/answers/pagedata.js (they are not in
    web/queries.json); the string pieces of each copy, joined, are the Python text."""
    import re
    from gatekeeper import endings
    js = (ROOT / "web" / "answers" / "pagedata.js").read_text(encoding="utf-8")
    pieces = lambda chunk: re.findall(r"'((?:[^'\\]|\\.)*)'", chunk)   # noqa: E731
    finished = js[js.index("var FINISHED = "):].split(";\n", 1)[0]
    assert "".join(pieces(finished)) == endings.FINISHED
    active = js[js.index("var ACTIVE = ["):].split("];", 1)[0]
    assert pieces(active) == list(endings.ACTIVE)


def test_a_finished_subhelper_that_has_not_heard_the_change_gives_the_same_answers_in_javascript(home, replay, tmp_path):
    import relate
    extra = _finished_statements()
    folder = _play(SESSION, tmp_path / "root")
    conn = relate.connect(str(folder / "graph"))
    for s in extra:
        conn.execute(s["q"], s["p"])
    conn.commit()
    conn.close()
    py = _python_answers(folder)
    boxed = json.loads(REPLAY.read_text(encoding="utf-8"))
    boxed["steps"][-1]["statements"].extend(extra)
    boxed_file = tmp_path / "replay.json"
    boxed_file.write_text(json.dumps(boxed), encoding="utf-8")
    js = _node(boxed_file, QUERIES)
    _same_but_wall_clock(js, py, boxed)
    _compare(js, py)
    newest = "version-jonathan-2"
    for answers in (py, js):
        by = {h["id"]: h for h in answers["helpers"]["helpers"]}
        assert by["agent-emma-subfin"]["finished"] == {"at": "2026-11-28T11:15:00Z", "out_of": [newest]}
        assert by["agent-emma-subrun"]["finished"] is None      # resumed: its latest activity is after its end
        assert [x["heard"] for x in by["agent-emma-subrun"]["heard"] if x["version"] == newest] == [False]   # the mark is no hearing
        who = [h["id"] for h in answers["change"][newest]["helpers"]]
        assert "agent-emma-subfin" not in who and "agent-emma-subrun" in who
        graph = answers["graph"][newest]
        ids = {i["id"] for i in graph["items"]}
        assert "agent-emma-subfin" not in ids and "ended-emma-subfin" not in ids
        assert "work-emma-subfin" in ids                        # its Work stays
        assert not any({e["from"], e["to"]} & {"agent-emma-subfin", "ended-emma-subfin"} for e in graph["links"])   # no link of its Agent or its Ended item (its Work stays, as an ended listing's does)
        assert "heard-emma-subrun-resumed" not in ids           # the resume mark is no lone dot
        assert "1 finished sub-helper left out" in graph["coverage"]
