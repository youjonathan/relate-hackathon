"""The live frame's part overlay measure (src/gatekeeper/livemeasure.py, docs/product-live.md, "The measure"): the quoted
phrases of demo steps, the exact boxes, the assistant's placement (through tests/live_standin.py) and its refusals, the two files
written whole, one measure at a time. The browser is a fake shot runner passed in: Playwright is not in the test image, and
`liveshot.py` itself is run once by hand (docs/product-live.md, "The routes and the part overlay", "How to test")."""

import json
import threading

import pytest
from live_standin import StandIn

from gatekeeper import livemeasure as lm

SIZE = (400, 800)
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (400).to_bytes(4, "big") + (800).to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"x" * 20
FAKE_KEY = "sk-ant-api03-" + "z" * 40


def el(text, x, y, w, h, role="button", name=None):
    return {"text": text, "role": role, "name": text if name is None else name, "x": x, "y": y, "w": w, "h": h}


ELEMENTS = [el("Clipboard", 0, 10, 400, 40, "heading"), el("History", 0, 100, 400, 80, "link"), el("Add a pin", 20, 200, 100, 40),
            el("Keyboard row", 0, 700, 400, 100, "region"), el("HISTORY", 0, 300, 400, 50, "link")]
PARTS = [{"id": "history", "title": "History", "description": "what you copied"},
         {"id": "pins", "title": "Pins", "description": "kept items"},
         {"id": "keyboard-row", "title": "Keyboard row", "description": ""},
         {"id": "laptop-link", "title": "Laptop link", "description": "no element shows this"}]


def job(steps=(), parts=PARTS):
    return {"version": "version-2", "frame": "phone", "address": "http://127.0.0.1:1/", "size": SIZE,
            "parts": [dict(p) for p in parts], "steps": list(steps)}


def shot_of(elements=ELEMENTS, png=PNG, seen=None):
    def shot(address, size, out_dir):
        if seen is not None:
            seen.append((address, size))
        (out_dir / "shot.png").write_bytes(png)
        return [dict(e) for e in elements]
    return shot


def never(request):
    raise AssertionError("the assistant must not be asked")


@pytest.fixture
def stand(monkeypatch):
    s = StandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    monkeypatch.delenv("RELATE_RELAY_URL", raising=False)
    yield s
    s.close()


def written(folder):
    return json.loads((folder / "measure.json").read_text(encoding="utf-8")), (folder / "picture.png").read_bytes()


# ---- the quoted phrases and the exact boxes ---------------------------------------------------

def test_quoted_phrases_in_every_kind_of_quote_and_in_order():
    assert lm.quoted('Tap "Add a pin" then “History” and \'Keyboard row\' today') == ["Add a pin", "History", "Keyboard row"]
    assert lm.quoted("It's what you don't see, isn't it") == []   # an apostrophe is not a quote
    assert lm.quoted('say "" or "  " or nothing') == [] and lm.quoted("") == [] and lm.quoted(None) == []
    assert lm.quoted("Open the 'History' tab; it's here") == ["History"]


def test_a_phrase_matches_exactly_first_then_in_any_capitals_and_by_name():
    els = lm.clean_elements(ELEMENTS, SIZE)
    assert lm.find_element(els, "History")["y"] == 100          # the exact words win over the later "HISTORY"
    assert lm.find_element(els, "add a pin")["x"] == 20         # no exact match: capitals ignored
    assert lm.find_element(els, "Nowhere") is None
    named = lm.clean_elements([el("", 5, 5, 50, 20, "textbox", name="Search copies")], SIZE)
    assert lm.find_element(named, "Search copies")["x"] == 5   # an accessible name is matched too
    assert lm.find_element(named, "search COPIES")["x"] == 5


def test_a_step_names_its_part_by_its_first_phrase_that_the_page_shows():
    els = lm.clean_elements(ELEMENTS, SIZE)
    steps = [{"id": "s1", "text": 'Open "Not on the page" then "Add a pin"', "parts": ["pins", "history"]},
             {"id": "s2", "text": 'Look at "History"', "parts": ["history"]},
             {"id": "s3", "text": 'A step with no quotes', "parts": ["keyboard-row"]},
             {"id": "s4", "text": 'Show "Clipboard"', "parts": ["groundwork"]}]
    placed = lm.place_by_steps(["history", "pins", "keyboard-row"], steps, els)
    assert placed["pins"]["y"] == 200
    assert placed["history"]["y"] == 200      # the first step that shows it comes first, and its phrase is on the page
    assert "keyboard-row" not in placed        # no quote: nothing exact
    assert "groundwork" not in placed          # only the parts asked about are placed


def test_elements_are_clipped_to_the_viewport_and_junk_is_dropped():
    raw = [el("Wide", -50, -10, 1000, 2000), el("Gone", 500, 900, 10, 10), el("Zero", 5, 5, 0, 10), "x", {"text": "no box"},
           el("", 1, 1, 5, 5, name=""), el("Nan", float("nan"), 0, 5, 5)]
    out = lm.clean_elements(raw, SIZE)
    assert [(e["text"], e["x"], e["y"], e["w"], e["h"]) for e in out] == [("Wide", 0.0, 0.0, 400.0, 800.0)]
    assert len(lm.clean_elements([el(f"e{i}", 0, 0, 5, 5) for i in range(400)], SIZE)) == lm.ELEMENTS_MAX
    with pytest.raises(lm.MeasureError):
        lm.clean_elements({"not": "a list"}, SIZE)


# ---- the measure ----------------------------------------------------------------------------

def test_exact_boxes_then_the_assistant_then_not_placed_and_two_files_written_whole(tmp_path, stand):
    steps = [{"id": "s1", "text": 'Tap "History"', "parts": ["history"]}, {"id": "s2", "text": 'Tap "Add a pin"', "parts": ["pins"]}]
    seen = []
    got = lm.measure(tmp_path, job(steps), shot=shot_of(seen=seen), now=lambda: "2026-12-10T20:00:00Z")
    assert seen == [("http://127.0.0.1:1/", SIZE)]
    by = {r["part"]: r for r in got["regions"]}
    assert by["history"] == {"part": "history", "x": 0.0, "y": 0.125, "w": 1.0, "h": 0.1, "by": "step"}
    assert by["pins"]["by"] == "step" and by["pins"]["x"] == 0.05 and by["pins"]["w"] == 0.25
    assert by["keyboard-row"]["by"] == "assistant" and by["keyboard-row"]["y"] == 0.875   # the stand-in matched the title
    assert got["not_placed"] == ["laptop-link"] and stand.calls == 1
    record, png = written(tmp_path)
    assert record == got and png == PNG
    assert record["state"] == "done" and record["error"] == "" and record["version"] == "version-2" and record["frame"] == "phone"
    assert record["size"] == {"w": 400, "h": 800} and record["at"] == "2026-12-10T20:00:00Z"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["measure.json", "picture.png"]   # no half file or temporary left
    # the assistant was given words and boxes only: no picture, nothing but the parts and the elements the exact boxes left over
    path, headers, body = stand.seen[0]
    content = body["messages"][0]["content"]
    assert isinstance(content, str) and "image" not in json.dumps(body["messages"]) and "PNG" not in content
    assert '"id": "keyboard-row"' in content and '"id": "history"' not in content and "Keyboard row" in content
    assert "1. [heading] Clipboard box 0,10,400,40" in content


def test_with_no_key_and_no_claude_code_the_assistant_is_skipped(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(lm.assistant, "_HELD_KEY", "")
    monkeypatch.setattr(lm.claudecode, "_enabled", False)
    got = lm.measure(tmp_path, job(), shot=shot_of(), ask=never)
    assert got["state"] == "done" and got["regions"] == [] and got["not_placed"] == [p["id"] for p in PARTS]


def test_every_part_the_steps_place_means_no_assistant_call(tmp_path, stand):
    steps = [{"id": "s", "text": 'Tap "History" "Add a pin" "Keyboard row" "Clipboard"', "parts": ["history", "pins", "keyboard-row", "laptop-link"]}]
    got = lm.measure(tmp_path, job(steps), shot=shot_of())
    assert [r["by"] for r in got["regions"]] == ["step"] * 4 and got["not_placed"] == [] and stand.calls == 0


@pytest.mark.parametrize("answer", [
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "pins", "element": 99}]},        # one number out of range
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "ghost", "element": 1}]},         # a part not in the version
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "keyboard-row", "element": 3}]},  # a part twice
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "pins", "element": True}]},       # not a whole number
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "pins", "element": 1.5}]},
    {"placements": [{"part": "keyboard-row", "element": 4}, {"part": "pins", "element": -1}]},
    {"placements": [{"part": "keyboard-row", "element": 4, "why": "x"}]},                               # an extra key
    {"placements": [{"part": "keyboard-row"}]},
    {"placements": [{"part": "keyboard-row", "element": 4}], "extra": 1},
    {"placements": "keyboard-row"},
    {"elsewhere": []},
    [],
])
def test_a_refused_answer_is_refused_whole_and_the_exact_boxes_stay(tmp_path, stand, answer):
    stand.reply = answer
    steps = [{"id": "s1", "text": 'Tap "History"', "parts": ["history"]}]
    got = lm.measure(tmp_path, job(steps), shot=shot_of())
    assert got["state"] == "done" and stand.calls == 1
    assert [(r["part"], r["by"]) for r in got["regions"]] == [("history", "step")]   # the one the assistant got right is not kept
    assert got["not_placed"] == ["pins", "keyboard-row", "laptop-link"]


@pytest.mark.parametrize("mode", ["401", "429", "500", "refusal", "max_tokens", "garbage"])
def test_an_assistant_that_fails_places_nothing_and_the_measure_still_finishes(tmp_path, stand, mode):
    stand.mode = mode
    got = lm.measure(tmp_path, job(), shot=shot_of())
    assert got["state"] == "done" and got["regions"] == [] and len(got["not_placed"]) == 4


def test_none_from_the_assistant_means_not_placed_and_part_ids_are_the_versions(tmp_path, stand):
    stand.reply = {"placements": [{"part": "history", "element": 0}, {"part": "pins", "element": 3}]}
    got = lm.measure(tmp_path, job(), shot=shot_of())
    assert [(r["part"], r["by"]) for r in got["regions"]] == [("pins", "assistant")]
    assert got["not_placed"] == ["history", "keyboard-row", "laptop-link"]
    stand.reply = {"placements": []}
    assert lm.measure(tmp_path, job(), shot=shot_of())["regions"] == []


def test_the_assistant_may_name_a_part_the_steps_placed_and_it_is_ignored(tmp_path, stand):
    stand.reply = {"placements": [{"part": "history", "element": 5}, {"part": "pins", "element": 3}]}
    steps = [{"id": "s1", "text": 'Tap "History"', "parts": ["history"]}]
    got = lm.measure(tmp_path, job(steps), shot=shot_of())
    by = {r["part"]: r for r in got["regions"]}
    assert by["history"]["by"] == "step" and by["history"]["y"] == 0.125 and by["pins"]["by"] == "assistant"


def test_a_failed_shot_writes_a_failed_measure_and_leaves_the_last_picture(tmp_path):
    lm.measure(tmp_path, job(), shot=shot_of(), ready=lambda: False)
    def broken(address, size, out_dir):
        raise lm.MeasureError("the browser could not open the page")
    got = lm.measure(tmp_path, job(), shot=broken)
    record, png = written(tmp_path)
    assert record == got and record["state"] == "failed" and record["error"] == "the browser could not open the page"
    assert record["regions"] == [] and png == PNG and sorted(p.name for p in tmp_path.iterdir()) == ["measure.json", "picture.png"]
    def odd(address, size, out_dir):
        raise KeyError("secret /path/detail")
    assert lm.measure(tmp_path, job(), shot=odd)["error"] == lm.GENERIC   # an unexpected error says nothing of its own


def test_a_shot_with_no_picture_or_a_file_that_is_not_a_png_fails(tmp_path):
    def none(address, size, out_dir):
        return list(ELEMENTS)
    assert lm.measure(tmp_path, job(), shot=none)["error"] == lm.NO_PICTURE
    assert lm.measure(tmp_path, job(), shot=shot_of(png=b"not a png at all, no"), ready=lambda: False)["state"] == "failed"
    assert not (tmp_path / "picture.png").exists()


def test_read_measure_reads_what_measure_writes_and_nothing_else(tmp_path):
    assert lm.read_measure(tmp_path) is None
    lm.measure(tmp_path, job(), shot=shot_of(), ready=lambda: False)
    assert lm.read_measure(tmp_path)["state"] == "done" and lm.picture_size(tmp_path / "picture.png") == (400, 800)
    (tmp_path / "measure.json").write_text("{half a fi", encoding="utf-8")
    assert lm.read_measure(tmp_path) is None
    (tmp_path / "measure.json").write_text(json.dumps({"state": "done"}), encoding="utf-8")
    assert lm.read_measure(tmp_path) is None
    assert lm.picture_size(tmp_path / "nothing.png") is None


def test_one_measure_at_a_time(tmp_path):
    gate = threading.Event()
    def slow(address, size, out_dir):
        gate.wait(10)
        (out_dir / "shot.png").write_bytes(PNG)
        return list(ELEMENTS)
    m = lm.Measurer(tmp_path)
    assert m.start(job(), shot=slow, ready=lambda: False) is True and m.running()
    assert m.start(job(), shot=slow, ready=lambda: False) is False
    gate.set()
    m.join()
    assert not m.running() and lm.read_measure(tmp_path)["state"] == "done"
    assert m.start(job(), shot=shot_of(), ready=lambda: False) is True
    m.join()
