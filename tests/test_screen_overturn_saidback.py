"""Overturn on a helper's said-back line: on the AI helpers screen (the side panel) and on the page for one change
(src/gatekeeper/app/screen-helpers.js, screen-change.js, app.js `App.overturns`), behind the switch `decided`.
The made-up answers carry `said_id` and `said_overturned` beside `said` (the id of the said-back line and any Overturn of it)."""

import copy
import json
import re

import pytest

import test_screen_change as ch
import test_screen_helpers as hp
from test_pageserver import run_app

SIGN_STUB = """
window.signCalls = [];
App.signDraft = function (id, shown) {
  window.signCalls.push([id, shown]);
  return Promise.resolve(window.signAnswer || { ok: true, outcome: { ok: true } });
};
"""
HID = "agent-jonathan-opencode"
SAID_ID = "saidback-jonathan-opencode-0123"
SAID = "I will stop building the Account sign-in."
OVERTURNED = {"id": "overturn-laptop-abc", "words": "It should carry on.", "by": "jonathan", "at": "2026-12-05T18:30:00Z"}


@pytest.fixture
def stub(tmp_path):
    f = tmp_path / "screen-sign-stub.js"
    f.write_text(SIGN_STUB, encoding="utf-8")
    return f


def draft(w="It should carry on."):
    return {"/api/overturns/drafts": {"$status": 201, "$body": {"ok": True, "id": "overturn-laptop-abc", "statement": json.dumps(
        {"what": "overturn", "person": "jonathan", "copy": "laptop", "overturn": "overturn-laptop-abc", "target": SAID_ID, "words": w}, sort_keys=True)}}}


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def open_():
    return {"click": {"attrs": {"data-ov": "open", "data-target": SAID_ID}}}


def type_(v):
    return {"input": {"attrs": {"data-jf": "ov:" + SAID_ID}, "value": v}}


def confirm():
    return {"click": {"attrs": {"data-ov": "confirm", "data-target": SAID_ID}}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


# ---- the AI helpers screen ----

def helpers_spec(on=True, overturned=None, said_id=SAID_ID, steps=()):
    s = hp.spec(hash="#/helpers/" + HID, steps=list(steps))
    recs = copy.deepcopy(s["answers"]["/api/helpers"]["helpers"])
    for r in recs:
        if r["id"] == HID:
            r["heard"][0].update({"said": SAID, "said_at": "2026-12-05T18:00:00Z", "said_id": said_id, "said_overturned": overturned})
    s["answers"]["/api/helpers"] = {"helpers": recs}
    s["answers"]["/api/switches"] = {"decided": on}
    s["answers"].update(draft())
    return s


def helpers(on=True, overturned=None, said_id=SAID_ID, steps=(), files=()):
    out = run_app(helpers_spec(on, overturned, said_id, steps), *files, hp.SCREEN)
    hp.fill(out)
    return out


def test_helpers_with_the_switch_off_is_exactly_as_it_is():
    off = helpers(on=False)["screen"]
    bare = helpers(on=False, said_id=None)["screen"]   # the same answers without the id: what the screen drew before
    assert off == bare and "Overturn" not in off and "data-ov" not in off
    assert "Said back: “" + SAID + "”" in text(off)


def test_the_panel_offers_overturn_under_the_said_back_line_only_with_the_switch_on_and_an_id():
    s = helpers()["screen"]
    assert 'data-ov="open" data-target="' + SAID_ID + '"' in s and s.index("hp-saidtl") < s.index("data-ov")
    assert "data-ov" not in helpers(said_id=None)["screen"]
    assert "Overturn" not in text(helpers(on=False)["screen"])


def test_the_helpers_panel_posts_and_confirms_through_app_signdraft(stub):
    out = helpers(steps=[open_(), type_("It should carry on."), confirm(), {"eval": "window.signCalls"}], files=[stub])
    assert posts(out) == [("/api/overturns/drafts", {"target": SAID_ID, "words": "It should carry on."})]
    assert out["values"][-1][0][0] == "overturn-laptop-abc"
    assert "Overturned: “It should carry on.”" in text(out["steps"][-1]["screen"])


def test_an_overturned_said_back_line_shows_the_words_who_and_when():
    s = helpers(overturned=OVERTURNED)["screen"]
    assert re.search(r"Overturned by Jonathan at \d\d:\d\d: “It should carry on\.”", text(s)) and 'data-ov="open"' not in s


def test_the_helpers_overturn_words_are_escaped():
    s = helpers(overturned=dict(OVERTURNED, words="<i>x</i>"))["screen"]
    assert "<i>x" not in s and "&lt;i&gt;x&lt;/i&gt;" in s


# ---- the page for one change ----

def change_spec(on=True, overturned=None, said_id=SAID_ID, steps=()):
    s = ch.spec()
    a = copy.deepcopy(s["answers"]["/api/changes/" + ch.V2])
    for h in a["helpers"]:
        if h["id"] == HID:
            h.update({"said": SAID, "said_at": "2026-12-05T18:00:00Z", "said_id": said_id, "said_overturned": overturned})
    s["answers"]["/api/changes/" + ch.V2] = a
    s["answers"]["/api/switches"] = {"decided": on}
    s["answers"].update(draft())
    s["steps"] = list(steps)
    return s


def change(files=(), **kw):
    node = ch.shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here")
    return run_app(change_spec(**kw), *files, "screen-change.js")


def test_the_change_page_offers_overturn_under_the_said_back_line_only_with_the_switch_on():
    s = change()["screen"]
    assert s.index("ch-sayline") < s.index('data-ov="open"')
    assert "data-ov" not in change(on=False)["screen"] and "data-ov" not in change(said_id=None)["screen"]
    assert "Overturn" not in text(change(on=False)["screen"])
    assert change(on=False)["screen"] == change(on=False, said_id=None)["screen"]


def test_the_change_page_posts_confirms_and_asks_the_page_again(stub):
    out = change(steps=[open_(), type_("It should carry on."), confirm(), {"eval": "window.signCalls"}], files=[stub])
    assert posts(out) == [("/api/overturns/drafts", {"target": SAID_ID, "words": "It should carry on."})]
    assert out["values"][-1][0][0] == "overturn-laptop-abc"
    assert "Overturned: “It should carry on.”" in text(out["steps"][-1]["screen"])
    assert out["fetched"].count("/api/changes/" + ch.V2) >= 2


def test_the_change_page_shows_an_overturned_line():
    s = change(overturned=OVERTURNED)["screen"]
    assert re.search(r"Overturned by Jonathan at \d\d:\d\d: “It should carry on\.”", text(s)) and 'data-ov="open"' not in s
