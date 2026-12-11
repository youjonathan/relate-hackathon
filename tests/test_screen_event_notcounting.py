"""A mark that does not count is said in the row of the scoring line or the required item it was on, as one quiet line
under what answers it (or under the item's line), and never inside a fold: the fold "The contest’s words" holds the
contest's words only, and an item's fold holds what shows it. Run in node with stand-in answers (tests/test_screen_event.py)."""

import copy
import re

from test_screen_event import ITEMS, LINES, answer, run, text

WHY = "Jonathan cut it at 2026-11-28T11:02:00Z"


def row(html, attr, id_):
    start = html.index('<div class="ev-row" %s="%s"' % (attr, id_))
    nxt = html.find('<div class="ev-row"', start + 10)
    return html[start:nxt if nxt > 0 else len(html)]


def outside_folds(html):
    return re.sub(r"<details.*?</details>", "", html, flags=re.S)


def with_marks():
    lines = copy.deepcopy(LINES)
    lines[0]["not_counting"] = [{"id": "c-old", "title": "Account sign-in", "why": WHY}]
    items = copy.deepcopy(ITEMS)
    items[0]["not_counting"] = [{"id": "c-old", "title": "Account sign-in", "why": WHY}]
    items[1]["not_counting"] = [{"id": "c-old", "title": "Account sign-in", "why": WHY}]
    return answer(lines=lines, items=items)


def test_a_scoring_lines_does_not_count_line_sits_in_its_row_under_what_answers_it_not_in_the_fold():
    html = run(with_marks())["screen"]
    r = row(html, "data-line", "line-1")
    said = '“Account sign-in” no longer counts: Jonathan cut it at 28 Nov, 11:02.'
    assert said in text(outside_folds(r)), text(r)
    assert r.index("answers it.") < r.index("no longer counts") < r.index("The contest’s words")
    folded = "".join(re.findall(r"<details.*?</details>", r, flags=re.S))
    assert "no longer counts" not in folded and "How useful it is." in folded
    assert text(folded).replace("The contest’s words", "").strip() == "Usefulness (20 points): How useful it is."


def test_a_required_items_does_not_count_line_sits_in_its_row_whatever_its_fold_is_called():
    html = run(with_marks())["screen"]
    for id_ in ("item-1", "item-2"):   # item-1 has a fold (what shows it), item-2 has none
        r = row(html, "data-item", id_)
        assert "no longer counts" in text(outside_folds(r)), id_
        assert "no longer counts" not in "".join(re.findall(r"<details.*?</details>", r, flags=re.S)), id_
    assert "Shown by “Paste from the keyboard row”, worked." in text(row(html, "data-item", "item-1"))


def test_a_row_with_no_mark_that_does_not_count_draws_no_extra_line():
    html = run(answer())["screen"]
    assert "no longer counts" not in row(html, "data-line", "line-1")
    assert "no longer counts" not in row(html, "data-item", "item-1")
