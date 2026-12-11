"""How the laptops are connected (src/gatekeeper/app/connection.js, shown on the AI helpers screen), run in node through
tests/js/app_harness.cjs with stand-in answers in the shape of GET /api/connection. The route itself is tested with the server."""

import datetime
import html as htmllib
import re

from test_pageserver import run_app
from test_screen_helpers import spec as helpers_spec

HELPERS = "screen-helpers.js"
BLOCK = "connection.js"
EVIL = "<img src=x onerror=alert(1)>"


def ago(minutes):
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def conn(laptops, words="Through your repo on GitHub (emma/team-project)", how="git"):
    return {"how": how, "where": "emma/team-project", "words": words, "laptops": laptops}


def go(connection, steps=(), screens=(HELPERS, BLOCK)):
    s = helpers_spec()
    if connection is not None:
        s["answers"]["/api/connection"] = connection
    s["steps"] = list(steps)
    return run_app(s, *screens)


def text(out):
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", re.search(r'<div class="cn-block">.*?</div></div>(?=<div class="hp-lead|<div class="th|<div class="tr)', out["screen"], re.S).group(0)
                                     if 'class="cn-block"' in out["screen"] else ""))


def lines(out):
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m)).strip() for m in re.findall(r'<div class="cn-(?:words|row)">(.*?)</div>', out["screen"], re.S)]


def laptops():   # times are taken when a test runs, not when the file loads (a slow run would age them)
    return [{"copy": "jonathan", "last_swap": ago(3)}, {"copy": "emma-laptop", "last_swap": ago(95)}, {"copy": "matthew", "last_swap": None}]


def test_the_block_names_the_way_and_each_laptops_last_swap():
    out = go(conn(laptops()))
    assert lines(out) == ["Through your repo on GitHub (emma/team-project)",
                          "jonathan (this laptop) last swapped 3 minutes ago",
                          "emma-laptop last swapped 1 hour ago",
                          "matthew not swapped yet"]
    assert out["fetched"] and "/api/connection" in out["fetched"]


def test_a_shared_folder_says_so():
    out = go(conn([{"copy": "jonathan", "last_swap": None}], words="Through a shared folder", how="folder"))
    assert lines(out) == ["Through a shared folder", "jonathan (this laptop) not swapped yet"]


def test_supplied_words_are_text_never_markup():
    out = go(conn([{"copy": EVIL, "last_swap": None}], words=EVIL))
    assert "<img" not in out["screen"]
    assert htmllib.escape(EVIL) in out["screen"]


def test_a_failed_or_missing_read_shows_nothing_and_the_screen_still_draws():
    for answer in (None, {"$status": 500, "$body": {"ok": False}}, {"$fail": True}):
        out = go(answer)
        assert "cn-block" not in out["screen"]
        assert "hp-table" in out["screen"]
        assert out["errors"] == []


def test_it_reads_again_every_30_seconds_and_a_failed_read_keeps_the_last_answer():
    first = conn([{"copy": "jonathan", "last_swap": ago(3)}])
    second = conn([{"copy": "jonathan", "last_swap": ago(1)}, {"copy": "emma-laptop", "last_swap": ago(2)}])
    s = helpers_spec()
    s["answers"]["/api/connection"] = [first, second, {"$fail": True}]
    s["steps"] = [{"fire": 30000}, {"fire": 30000}]
    out = run_app(s, HELPERS, BLOCK)
    assert out["fetched"].count("/api/connection") == 3
    one, two = out["steps"]
    assert "emma-laptop" in two["screen"]
    assert lines(one)[1:] == ["jonathan (this laptop) last swapped 1 minute ago", "emma-laptop last swapped 2 minutes ago"]
    assert lines(two) == lines(one)


def test_leaving_the_screen_stops_the_reading():
    s = helpers_spec()
    s["answers"]["/api/connection"] = conn(laptops())
    s["steps"] = [{"hash": "#/graph"}, {"fire": 30000}]
    out = run_app(s, HELPERS, BLOCK)
    assert out["fetched"].count("/api/connection") == 1


def test_without_the_block_the_helpers_screen_is_unchanged():
    s = helpers_spec()
    s["answers"]["/api/connection"] = conn(laptops())
    out = run_app(s, HELPERS)
    assert "cn-block" not in out["screen"] and "/api/connection" not in out["fetched"]


def test_the_speed_line_shows_only_when_the_answer_carries_the_measured_figure():
    out = go(conn(laptops()))
    assert "cn-speed" not in out["screen"]   # an answer with no speed key: nothing about speed
    out = go({**conn(laptops()), "speed": "A signed change reaches a teammate in about 6 seconds (the slowest took 9)."})
    assert re.findall(r'<div class="cn-speed">(.*?)</div>', out["screen"]) == ["A signed change reaches a teammate in about 6 seconds (the slowest took 9)."]
    out = go({**conn(laptops()), "speed": EVIL})
    assert EVIL not in out["screen"] and "&lt;img" in out["screen"]
