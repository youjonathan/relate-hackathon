"""The words of the app's screens with the switch `tabs_seven` on and off: Design for the Pins screen (a pin keeps its word) and Agents for AI helpers
(JavaScript screens follow the switch; with it off every word is as it was). Node runs the screens through the harness."""

from test_screen_helpers import spec as helpers_spec, go as helpers_go, text as helpers_text
from test_screen_pins import PICTURE, answer, pin, run as pins_run, text as pins_text


def pins_page(on, **kw):
    sw = {"pins": True}
    if on:
        sw["tabs_seven"] = True
    return pins_run(answer(pins=[pin("pin-1")]), switches=sw, **kw)


def test_pins_screen_off_keeps_every_old_word():
    out = pins_page(False)
    t = pins_text(out["screen"])
    assert pins_text(out["tb"]) == "Pins"
    assert t.startswith("Pins ")
    assert "1 open pin" in t
    assert "Design" not in t
    assert f'data-go="#/pins/{PICTURE}"' in out["screen"]


def test_pins_screen_on_is_called_design_and_pin_words_stay():
    out = pins_page(True)
    t = pins_text(out["screen"])
    assert pins_text(out["tb"]) == "Design"
    assert t.startswith("Design ")
    assert "1 open pin" in t
    assert "comment" not in t.lower()
    assert f'data-go="#/design/{PICTURE}"' in out["screen"]
    assert 'data-go="#/pins' not in out["screen"]


def test_pins_empty_state_and_big_view_words_are_the_same_on_and_off():
    for on in (False, True):
        sw = {"pins": True, **({"tabs_seven": True} if on else {})}
        out = pins_run(answer(pins=[], pictures=[]), switches=sw)
        assert "No pins yet" in pins_text(out["screen"])
        out = pins_run(answer(pins=[pin("pin-1")]), switches=sw, hash_="#/pins/" + PICTURE)
        t = pins_text(out["screen"])
        assert "All pins" in t and "drop a pin" in t


def test_helpers_crumb_off_and_on():
    off = helpers_go(helpers_spec())
    assert helpers_text(off["tb"]).startswith("AI helpers")
    s = helpers_spec()
    s["answers"]["/api/switches"] = {"tabs_seven": True}
    on = helpers_go(s)
    assert helpers_text(on["tb"]).startswith("Agents")
    assert "AI helper" not in helpers_text(on["screen"])
