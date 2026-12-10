"""The judge's tour (`src/gatekeeper/app/tour.js`, switch `judge_path`, docs/judge-path.md), run in `node` through
`tests/js/app_harness.cjs` like every screen: the example's mark and the "Tour" link on a judge's copy, one card per
main screen with Next, Back and Skip, shown by itself once, and nothing at all on any other copy."""

from test_pageserver import run_app

MARK = "From the example's story"
JUDGE = {"judge": True, "tour_seen": False, "mark": MARK, "notes": []}


def tour(judge, switches=None, steps=()):
    spec = {"hash": "#/product",
            "answers": {"/api/switches": switches or {"talk": True, "research": True, "judge_path": True}, **({"/api/judge": judge} if judge is not None else {})},
            "steps": list(steps)}
    return run_app(spec, "tour.js")


def test_cards_one_per_main_screen_and_the_last_opens_talk():
    out = tour(JUDGE, steps=[{"eval": "JudgeTour.cards(function () { return true; })"},
                             {"eval": "JudgeTour.cards(function () { return false; })"}])
    on, off = out["values"]
    assert [c["go"] for c in on] == ["product", "graph", "notes", "research", "helpers", "demo", "talk"]
    assert [c["go"] for c in off] == ["product", "graph", "notes", "helpers", "demo", "product"]   # Talk off: the last opens Product
    for cards in (on, off):
        assert 5 <= len(cards) <= 7
        assert cards[-1]["title"] == "Now build on it" and cards[-1]["last"] is True
        assert all(c["text"].endswith(".") and c["text"].count(". ") == 0 for c in cards)   # one sentence each


def test_on_a_judge_copy_the_mark_and_the_first_card_show_by_themselves():
    out = tour(JUDGE)
    host = out["els"]["judge-tour"]
    assert MARK.replace("'", "&#39;") in host and 'data-jt="open"' in host and ">Tour<" in host
    assert 'class="tourcard"' in host and "1 of 7" in host and "<b>Product</b>" in host
    assert 'data-jt="skip"' in host and 'data-jt="next"' in host and 'data-jt="back"' not in host   # no Back on the first
    assert out["errors"] == []


def test_next_back_and_done_move_through_the_screens_and_mark_the_tour_seen_once():
    out = tour(JUDGE, steps=[
        {"eval": "JudgeTour.act('next'); location.hash"},
        {"eval": "JudgeTour.act('next'); JudgeTour.act('back'); location.hash"},
        {"eval": "for (var i = 0; i < 9; i++) JudgeTour.act('next'); JudgeTour.state().at"},
        {"eval": "JudgeTour.html().indexOf('data-jt=\"done\"') > 0"},
        {"eval": "JudgeTour.act('done'); [location.hash, JudgeTour.state().open]"},
        {"eval": "JudgeTour.act('open'); JudgeTour.act('skip'); JudgeTour.state().open"}])
    assert out["values"] == ["#/graph", "#/graph", 6, True, ["#/talk", False], False]
    assert [p["path"] for p in out["posted"]] == ["/api/judge/tour-seen"]   # once, however often it is closed


def test_a_seen_tour_does_not_open_by_itself_and_the_tour_link_brings_it_back():
    out = tour({**JUDGE, "tour_seen": True}, steps=[{"eval": "JudgeTour.state().open"}, {"eval": "JudgeTour.act('open'); JudgeTour.state().open"}])
    assert out["values"] == [False, True]
    assert "tourcard" not in out["steps"][0]["els"]["judge-tour"] and "tourcard" in out["steps"][1]["els"]["judge-tour"]
    assert out["posted"] == []


def test_a_note_is_said_with_its_fix_as_text():
    out = tour({**JUDGE, "tour_seen": True, "notes": [{"line": "Claude Code is not <installed>.", "fix": "Run the installer."}]})
    host = out["els"]["judge-tour"]
    assert "Claude Code is not &lt;installed&gt;." in host and "To fix it: Run the installer." in host


def test_on_any_other_copy_or_with_the_switch_off_nothing_is_drawn():
    for judge in ({"judge": False}, None):   # None: the address answers 404, as it does with the switch off
        out = tour(judge)
        assert "/api/judge" in out["fetched"]
        assert out["els"].get("judge-tour", "") == ""
        assert out["posted"] == [] and out["errors"] == []


def test_every_word_is_marked_stand_in_and_set_as_text():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "tour.js").read_text(encoding="utf-8")
    assert source.count("stand-in words (picks page)") >= 6
    assert "innerHTML = html()" in source and "esc(" in source
