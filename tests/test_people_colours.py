"""A person's colour (src/gatekeeper/app/people.js and people.css, docs/research-shelf.md): the index is stable from the
name alone, the three example people get different ones, and both looks hold all eight colours and tints, apart from each
other. Runs people.js in node, so it skips without node (the Modal run does not test it: run it on the Mac)."""
import json
import re
import shutil
import subprocess

import pytest

from test_pageserver import ROOT

APP = ROOT / "src" / "gatekeeper" / "app"
NODE = shutil.which("node")


def colours(names):
    script = ("const P=require(process.argv[1]);"
              "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(n=>[P.personColour(n),P.personSwatch(n),P.personTint(n)])))")
    run = subprocess.run([NODE, "-e", script, str(APP / "people.js"), json.dumps(names)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def blocks():
    css = (APP / "people.css").read_text(encoding="utf-8")
    cut = css.index('\n[data-look="light"]')   # the rule, not the comment's mention of it
    return css[css.index(":root{"):cut], css[cut:]
    return dark, light


@pytest.mark.skipif(NODE is None, reason="node is not on the path here, so the people's colours test does not run")
def test_the_index_is_stable_from_the_name_alone():
    again = colours(["jonathan", "emma", "matthew"] * 2)
    assert again[:3] == again[3:]
    assert colours(["Jonathan ", "EMMA"]) == colours(["jonathan", "emma"])
    assert [c[0] for c in colours(["jonathan", "emma", "matthew"])] == [4, 5, 1]   # the same index the server works out (docs/research-shelf.md)
    out = colours(["jonathan"])[0]
    assert out[1:] == ["var(--person-4)", "var(--person-4-tint)"]
    for name in ["a", "", "zoë", "x" * 500, "Praneel", "hannah"]:
        assert 0 <= colours([name])[0][0] <= 7


@pytest.mark.skipif(NODE is None, reason="node is not on the path here, so the people's colours test does not run")
def test_many_names_reach_every_colour():
    seen = {c[0] for c in colours([f"person{i}" for i in range(200)])}
    assert seen == set(range(8))


def test_both_looks_have_eight_distinct_colours_and_eight_tints_and_are_loaded():
    for look in blocks():
        colour = re.findall(r"--person-(\d)\s*:\s*(#[0-9A-Fa-f]{6})", look)
        tint = re.findall(r"--person-(\d)-tint\s*:\s*(rgba\([^)]*\))", look)
        assert sorted(i for i, _ in colour) == [str(i) for i in range(8)]
        assert sorted(i for i, _ in tint) == [str(i) for i in range(8)]
        assert len({c.lower() for _, c in colour}) == 8 and len({t for _, t in tint}) == 8
    dark, light = blocks()
    assert dark != light
    html = (APP / "index.html").read_text(encoding="utf-8")
    assert '/app/people.css' in html and '/app/people.js' in html
