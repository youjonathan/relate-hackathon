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


# a simple colour-blindness simulation (Machado et al. 2009, severity 1.0): the eight colours of each look stay apart in
# CIELAB for normal sight and for protan, deutan and tritan readers
CVD = {"protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
       "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
       "tritan": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]]}
MIN_APART = 5.0


def lab(rgb, kind):
    lin = [(c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4) for c in rgb]
    if kind != "normal":
        m = CVD[kind]
        lin = [min(1.0, max(0.0, sum(m[i][j] * lin[j] for j in range(3)))) for i in range(3)]
    r, g, b = lin
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def test_the_eight_colours_stay_apart_for_colour_blind_readers_in_both_looks():
    import itertools
    import math
    for look in blocks():
        colour = {int(i): tuple(int(h[k:k + 2], 16) for k in (0, 2, 4)) for i, h in re.findall(r"--person-(\d)\s*:\s*#([0-9A-Fa-f]{6})", look)}
        for kind in ("normal", "protan", "deutan", "tritan"):
            labs = {i: lab(c, kind) for i, c in colour.items()}
            worst = min((math.dist(labs[a], labs[b]), a, b) for a, b in itertools.combinations(sorted(labs), 2))
            assert worst[0] >= MIN_APART, f"{kind}: colours {worst[1]} and {worst[2]} are only {worst[0]:.1f} apart"
