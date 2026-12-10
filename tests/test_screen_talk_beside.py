"""While the chat is docked and open (the body class `td-open`, about 420 px on the right), each screen's own side column
moves under its main column. The rules are in each screen's own .css under `body.td-open`; this test runs Demo and Product
in node through tests/js/app_harness.cjs to see the markup the rules act on, then reads the stylesheets: with the class the
side column is put under the main column, without it the layout rules are as before."""
import re
from pathlib import Path

import pytest

import test_screen_demo as demo
import test_screen_product as product

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"


def rules(name):
    """Every (selector, {property: value}) of a stylesheet in file order, comments removed."""
    css = re.sub(r"/\*.*?\*/", "", (APP / name).read_text(), flags=re.S)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        decl = dict((d.split(":", 1)[0].strip(), d.split(":", 1)[1].strip()) for d in body.split(";") if ":" in d)
        out.append((" ".join(sel.split()), decl))
    return out


def split_selectors(sel):
    """A selector list split on its top-level commas only (a comma inside :is(...) or :has(...) stays)."""
    parts, depth, cur = [], 0, ""
    for ch in sel:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


def open_rule(name, selector):
    got = [d for s, d in rules(name) if s.startswith("body.td-open") and selector in split_selectors(s)]
    assert got, (name, selector)
    merged = {}
    for d in got:
        merged.update(d)
    return merged


def base_rule(name, selector):
    got = [d for s, d in rules(name) if s == selector]
    assert got, (name, selector)
    return got[0]


# ---- the markup the rules act on ----

def test_demo_side_column_is_beside_the_steps_in_the_markup():
    out = demo.run(demo.answer())
    s = out["screen"]
    assert re.search(r'<div class="dm-grid"><div class="dm-wrap">.*</div></div><aside class="dm-side">', s, re.S)
    assert "About this check" in s
    assert "td-open" not in out["screen"]


def test_product_side_column_is_beside_the_lists_in_the_markup():
    out = product.run(product.answers_after())
    s = out["screen"]
    assert re.search(r'<div class="ov pr-ov"><div class="ov-col pr-col">.*</div></div><aside class="ovp pr-side">', s, re.S)
    assert "Right now" in product.text(s) and "How it got here" in product.text(s)
    assert "td-open" not in s


# ---- with td-open: the side column goes under the main column ----

def test_demo_grid_becomes_a_column_with_the_side_under_the_steps():
    grid = open_rule("screen-demo.css", "body.td-open .dm-grid")
    assert grid["flex-direction"] == "column" and grid["overflow-y"] == "auto"
    assert open_rule("screen-demo.css", "body.td-open .dm-grid>.dm-wrap")["flex"] == "none"
    side = open_rule("screen-demo.css", "body.td-open .dm-side")
    assert side["width"] == "auto" and side["border-left"] == "0" and side["border-top"].startswith("1px solid")


def test_product_screen_becomes_a_column_with_right_now_under_the_lists():
    col = open_rule("screen-product.css", "body.td-open .scr:has(>.pr-side)")
    assert col["flex-direction"] == "column" and col["overflow-y"] == "auto"
    assert open_rule("screen-product.css", "body.td-open .pr-ov")["flex"] == "none"
    assert open_rule("screen-product.css", "body.td-open .pr-ov .ov-col")["width"] == "100%"
    side = open_rule("screen-product.css", "body.td-open .pr-side")
    assert side["width"] == "auto" and side["border-left"] == "0" and side["border-top"].startswith("1px solid")


@pytest.mark.parametrize("name,main,side", [
    ("screen-change.css", "body.td-open .split>.ch-detail", "body.td-open .ch-props"),
    ("screen-helpers.css", "body.td-open .split>.hp-table", "body.td-open .split>.hpanel"),
    ("screen-notes.css", "body.td-open .split>.nt", "body.td-open .split>.asst"),
    ("screen-event.css", "body.td-open .ev-row2>.ev-wrap", "body.td-open .ev-side"),
    ("screen-research.css", "body.td-open .rs-main", "body.td-open .rs-side"),
    ("screen-question.css", "body.td-open .qu-main", "body.td-open .qu-side"),
    ("screen-new.css", "body.td-open .nw-wrap .np:is(:has(>.nw-side),:has(>.nw-l))>:is(.nw-main,.nw-r)", "body.td-open .nw-side"),
])
def test_every_other_screen_with_a_side_column_puts_it_under_the_main_column(name, main, side):
    assert open_rule(name, main)["flex"] == "none"
    s = open_rule(name, side)
    assert s["width"] == "auto" and s["border-left"] == "0" and s["border-top"].startswith("1px solid")


# ---- without the class nothing changes ----

def test_every_new_rule_needs_the_class_and_the_base_layout_is_as_before():
    for p in sorted(APP.glob("screen-*.css")):
        if p.name == "screen-talk.css":
            continue
        for sel, decl in rules(p.name):
            if "td-open" in sel:
                assert all(x.strip().startswith("body.td-open") for x in split_selectors(sel)), (p.name, sel)
    assert base_rule("screen-demo.css", ".dm-side")["width"] == "340px"
    assert base_rule("screen-demo.css", ".dm-grid")["display"] == "flex"
    assert "flex-direction" not in base_rule("screen-demo.css", ".dm-grid")
    assert base_rule("screen-product.css", ".pr-side") == {"overflow-y": "auto"}
    assert base_rule("screen-product.css", ".pr-col") == {"flex": "1", "min-height": "0"}
    assert base_rule("screen-event.css", ".ev-side")["width"] == "340px"
    assert base_rule("screen-research.css", ".rs-side")["border-left"] == "1px solid var(--line)"
    assert base_rule("screen-question.css", ".qu-side")["width"] == "340px"
    assert base_rule("screen-new.css", ".nw-side")["width"] == "340px"
    assert base_rule("screen-helpers.css", ".hpanel")["width"] == "340px"
    assert base_rule("screen-notes.css", ".split>.asst")["width"] == "340px"
