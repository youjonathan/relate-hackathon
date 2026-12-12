"""A judge's own copy with no person (they pressed "Try the example" with no GitHub sign-in) shows one line on how to
confirm changes, where confirming, pinning and "Show me options" cannot work (App.noConfirmLine in app.js): the Talk change
block, the full New change screen's foot, the Design card and every 503 refusal. It shows nowhere else: not on a team copy,
not on a judge's viewer copy, not on a judge's own copy that has a person."""
import re

from test_change_block import FILL, attach, run as run_block, typ
from test_screen_design import point, press, run as run_design
from test_screen_new import answers

LINE = ("To confirm changes, sign in with GitHub first (File menu). Then choose Start a project (File menu), "
        "press Try the example again and pick a new folder name.")
OWNED_NO_PERSON = {"laptop": "judge-laptop", "owned": True}
VIEWER = {"laptop": "judge"}


def copies(person, extra):
    a = answers(person=person)
    a["/api/copies"] = {**a["/api/copies"], **extra}
    return a


def block_html(tmp_path, person, extra):
    return run_block({"answers": copies(person, extra), "person": person, "steps": [attach(), attach(), attach()]}, tmp_path)["html"]


def test_the_change_block_says_how_to_confirm_on_an_owned_copy_with_no_person(tmp_path):
    html = block_html(tmp_path, None, OWNED_NO_PERSON)
    assert html.count(LINE) == 1 and "cb-noperson" in html


def test_the_change_block_shows_it_nowhere_else(tmp_path):
    assert LINE not in block_html(tmp_path, "jonathan", {})                      # a team copy
    assert LINE not in block_html(tmp_path, "judge", VIEWER)                     # a judge's viewer copy
    assert LINE not in block_html(tmp_path, None, VIEWER)                        # a viewer copy that has no person either
    assert LINE not in block_html(tmp_path, "judge", OWNED_NO_PERSON)            # an owned copy that has a person


def test_a_503_refusal_of_the_draft_shows_the_line_in_place_of_the_server_words(tmp_path):
    posts = {"/api/drafts": {"status": 503, "body": {"ok": False, "reason": "this page was opened without a person; start it with --person"}}}
    spec = {"answers": copies(None, OWNED_NO_PERSON), "person": None, "posts": posts, "steps": [attach()] + FILL + [{"blur": True}, attach(), attach()]}
    html = run_block(spec, tmp_path)["html"]
    assert LINE in html and "--person" not in html
    other = {"answers": copies("jonathan", {}), "posts": posts, "steps": spec["steps"]}
    assert "--person" in run_block(other, tmp_path)["html"]                      # any other copy keeps the server's own reason


def design_screen(extra):
    return run_design([point()], extra={"/api/copies": {"copy": "x", "replay_of": None, "own_records": 0, "others": [], **extra}}, defaults=False)["screen"]


def plain(s):
    return re.sub(r"<[^>]+>", "", s)


def test_the_design_card_says_how_to_confirm_on_an_owned_copy_with_no_person():
    s = design_screen({"person": None, **OWNED_NO_PERSON})
    assert "dz-noperson" in s and LINE in plain(s) and 'data-dz="options"' in s


def test_the_design_card_shows_it_nowhere_else():
    for extra in ({"person": "jonathan"}, {"person": "judge", **VIEWER}, {"person": None, **VIEWER}, {"person": "judge", **OWNED_NO_PERSON}):
        assert "dz-noperson" not in design_screen(extra), extra
    assert "dz-noperson" not in run_design([point()])["screen"]                  # no copies answer at all


# ---- the page server's own words, with no person ----
import json
from pathlib import Path

from gatekeeper import judgepath
from test_talk_routes import AFTER_JONATHAN_BEFORE_MATTHEW, Live, played_until

DRAFT = {"sentence": "x", "reason": "y"}


def made_copy(tmp_path, owned):
    copy = played_until(tmp_path / "x", AFTER_JONATHAN_BEFORE_MATTHEW)
    if owned is not None:   # a judge's home: start.json says judge, judge.json says whether the judge owns it
        (copy.parent / "start.json").write_text(json.dumps({"judge": True}), encoding="utf-8")
        (copy.parent / "judge.json").write_text(json.dumps({"owned": owned}), encoding="utf-8")
    return copy


def server_words(copy):
    page = Live(copy, person=None)
    try:
        return (page.get("/api/talk/chat")[1]["cannot_ask"], page.post("/api/talk/reply", {})[1].get("reason"),
                page.post("/api/drafts", DRAFT)[1].get("reason"))
    finally:
        page.stop()


def test_the_page_and_the_server_say_the_same_line():
    assert judgepath.NO_CONFIRM == LINE
    assert LINE in (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "app.js").read_text(encoding="utf-8")
    assert "--person" not in LINE


def test_a_judges_own_copy_with_no_person_never_tells_the_judge_to_start_the_server_with_a_person(tmp_path):
    talk, reply, draft = server_words(made_copy(tmp_path, True))
    assert talk == LINE and reply == LINE and draft == LINE


def test_a_team_copy_and_a_viewer_copy_started_by_hand_with_no_person_keep_their_words(tmp_path):
    from gatekeeper import talkchat
    for owned, where in ((None, tmp_path / "team"), (False, tmp_path / "viewer")):
        where.mkdir()
        talk, reply, draft = server_words(made_copy(where, owned))
        assert talk == talkchat.NO_PERSON and "--person" in reply and "--person" in draft, owned
