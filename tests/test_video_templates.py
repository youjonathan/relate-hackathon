"""The moment templates, the drawer, the filmer and the picks page (docs/video.md, "Templates", "Drawing and filming",
"The picks page"). No browser starts here: a fake Python (a small script, named by RELATE_VIDEO_PYTHON) stands in for the
one that has Playwright: it records the argument list the package built and writes a tiny mp4 with ffmpeg. Every helper
call goes to the stand-in (the `no_real_claude` guard below applies to every test in this file)."""

import ast
import json
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import make, media, templates
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)
from test_video_make import approved, out_of, standin, team, vid  # noqa: F401  (fixtures and helpers)
from test_demo_state import clock, world  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video templates have nothing to run")

PACKAGE = Path(templates.__file__).resolve().parent
FAKE = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
if args[:1] == ["-c"]:
    sys.exit(0)
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
def val(name):
    return args[args.index(name) + 1]
def ffmpeg(*more):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0x14213d:s=320x180:r=30", *more],
                   check=True)
if os.path.basename(args[0]) == "draw_page.py":
    ffmpeg("-frames:v", str(round(float(val("--seconds")) * 30)), "-pix_fmt", "yuv420p", val("--out"))
else:
    if "fail" in val("--address"):
        print("error: " + val("--address") + ": net::ERR_CONNECTION_REFUSED", file=sys.stderr)
        sys.exit(1)
    ffmpeg("-frames:v", "30", "-pix_fmt", "yuv420p", val("--out"))
    ffmpeg("-frames:v", "1", val("--still"))
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """The fake Python; returns a function that reads what it was called with."""
    path = tmp_path / "fakepython"
    path.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "fake.log"
    monkeypatch.setenv("RELATE_VIDEO_PYTHON", str(path))
    monkeypatch.setenv("FAKE_LOG", str(log))
    return lambda: [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def arg(call, name):
    return call[call.index(name) + 1]


def moment(**more):
    return {"id": "M1", "line": "L1", "kind": "words", "shows": "", "words": "Try it tonight.", **more}


# ---- the pages -------------------------------------------------------------------------------------------

PAGES = sorted((PACKAGE / "moments").glob("*.html"))


def test_every_template_is_a_page_in_the_registry():
    assert sorted(p.stem for p in PAGES) == ["ending", "screen", "screen-tilt", "split", "words"]
    for name in ("screen", "screen-tilt", "words", "split", "ending"):
        assert isinstance(templates.TEMPLATES[name], templates.HtmlTemplate) and templates.TEMPLATES[name].page.is_file()


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_a_page_has_seek_and_no_outside_address_and_only_the_apps_fonts(page):
    text = page.read_text(encoding="utf-8")
    assert text.lstrip().lower().startswith("<!doctype html>") and "<meta charset=" in text
    assert "window.seek = function" in text and "window.MOMENT" in text
    assert "http" not in text.lower()
    assert "stand-in words (picks page)" in text
    urls = re.findall(r"url\(\s*[\"']?([^)\"']+)", text)
    assert urls, "a page loads the app's faces"
    for u in urls:
        assert u.startswith("../../app/fonts/") and u.endswith(".woff2") and (page.parent / u).is_file(), u
    assert not re.search(r"\bInter\b", text) and "src=\"" not in text           # no default face, no picture by address


def test_the_pages_use_the_apps_faces_by_name():
    assert "PT Serif Caption" in (PACKAGE / "moments" / "words.html").read_text() and "PT Serif Caption" in (PACKAGE / "moments" / "ending.html").read_text()
    assert "Atkinson Hyperlegible Next" in (PACKAGE / "moments" / "ending.html").read_text()


# ---- the registry ---------------------------------------------------------------------------------------------

def test_the_registry_fits():
    assert templates.names_for("screen") == ["screen", "screen-tilt"]
    assert templates.names_for("words") == ["words", "plain"]
    assert templates.names_for("split") == ["split"]
    assert templates.names_for("ending") == ["words", "ending"]
    assert templates.TEMPLATES["screen-tilt"].fits("screen") and not templates.TEMPLATES["plain"].fits("ending")


def test_plain_reads_a_ttf_or_otf_not_the_apps_woff2():
    font = templates.plain_font()
    assert font is None or (font.lower().endswith((".ttf", ".otf")) and Path(font).is_file())
    assert all(f.lower().endswith((".ttf", ".otf")) for f in templates.FONT_FILES)
    apps = list((PACKAGE.parent / "app" / "fonts").rglob("*.*"))
    assert not [f for f in apps if f.suffix in (".ttf", ".otf")], "the app's fonts are woff2 only (docs/video.md says so)"


# ---- the Python that has Playwright -----------------------------------------------------------------------------

def test_find_python_takes_the_env_variable_first(fake, monkeypatch):
    import os
    assert templates.find_python() == os.environ["RELATE_VIDEO_PYTHON"]


def test_find_python_uses_python3_on_the_path_when_the_variable_is_not_set(fake, monkeypatch):
    import os
    chosen = os.environ.pop("RELATE_VIDEO_PYTHON")
    monkeypatch.delenv("RELATE_VIDEO_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: chosen if name == "python3" else None)
    assert templates.find_python() == chosen


def test_find_python_refuses_plainly_when_none_has_playwright(monkeypatch):
    monkeypatch.setenv("RELATE_VIDEO_PYTHON", "/usr/bin/false")
    with pytest.raises(media.MediaError) as e:
        templates.find_python()
    assert "need a Python that has Playwright" in str(e.value) and "RELATE_VIDEO_PYTHON" in str(e.value) and "\n" not in str(e.value)
    monkeypatch.delenv("RELATE_VIDEO_PYTHON")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(media.MediaError) as e:
        templates.find_python()
    assert "need a Python that has Playwright" in str(e.value)


def test_the_package_never_imports_playwright_and_the_two_scripts_only_inside_a_function():
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        assert not any("playwright" in ast.dump(n) for n in top), path.name
        if path.name not in ("draw_page.py", "film_page.py"):
            assert "playwright" not in "\n".join(l for l in path.read_text().splitlines() if l.lstrip().startswith(("import ", "from "))), path.name


@pytest.mark.parametrize("script", ["draw_page.py", "film_page.py"])
def test_the_scripts_run_their_help_without_playwright(script):
    import subprocess
    r = subprocess.run([sys.executable, str(PACKAGE / script), "--help"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "--out" in r.stdout


# ---- the drawer's argument list --------------------------------------------------------------------------------

def test_the_drawer_gets_the_page_the_moment_and_the_time(fake, tmp_path):
    out = tmp_path / "out" / "M1.mp4"
    assets = {"dir": tmp_path, "warnings": [], "still": (1.5, tmp_path / "s.png")}
    templates.TEMPLATES["screen"].draw(moment(kind="screen", clips=[tmp_path / "a.mp4"], focus=[0.2, 0.7]), 2.0, out, assets)
    [call] = fake()
    assert call[0].endswith("draw_page.py") and arg(call, "--page").endswith("moments/screen.html")
    assert arg(call, "--seconds") == "2.000" and arg(call, "--fps") == "30" and arg(call, "--out") == str(out)
    assert arg(call, "--still") == "1.5" and arg(call, "--still-out") == str(tmp_path / "s.png")
    params = json.loads(Path(arg(call, "--moment")).read_text())
    assert params["words"] == "Try it tonight." and params["clip"] == str(tmp_path / "a.mp4") and params["focus"] == [0.2, 0.7]
    assert media.probe(out)["seconds"] == pytest.approx(2.0, abs=0.1) and assets["warnings"] == []


def test_the_ending_gets_the_product_and_a_split_gets_two_clips(fake, tmp_path):
    templates.TEMPLATES["ending"].draw(moment(kind="ending"), 1.0, tmp_path / "e.mp4", {"warnings": [], "product": "Clipboard", "sentence": "One page."})
    templates.TEMPLATES["split"].draw(moment(kind="split", clips=["a.mp4", "b.mp4"]), 1.0, tmp_path / "s.mp4", {"warnings": []})
    ending, split = (json.loads(Path(arg(c, "--moment")).read_text()) for c in fake())
    assert (ending["product"], ending["sentence"]) == ("Clipboard", "One page.")
    assert (split["clip"], split["clip2"]) == ("a.mp4", "b.mp4")


def test_a_drawer_that_fails_is_one_plain_line(tmp_path, monkeypatch):
    bad = tmp_path / "badpython"
    bad.write_text(f"#!{sys.executable}\nimport sys\nif sys.argv[1:2] == ['-c']: sys.exit(0)\nprint('error: the page has no seek', file=sys.stderr)\nsys.exit(1)\n")
    bad.chmod(0o755)
    monkeypatch.setenv("RELATE_VIDEO_PYTHON", str(bad))
    with pytest.raises(media.MediaError) as e:
        templates.TEMPLATES["words"].draw(moment(), 1.0, tmp_path / "w.mp4", {"warnings": []})
    assert str(e.value) == "cannot draw the words moment M1: the page has no seek"


# ---- film.toml and the filmer -------------------------------------------------------------------------------------

def moments_made(team, capsys, standin):
    approved(team, capsys)
    assert vid(team, "moments") == 0
    capsys.readouterr()


def test_film_toml_is_written_with_empty_addresses_then_filled_by_address_base(team, standin, capsys, fake):
    project, _ = team
    moments_made(team, capsys, standin)
    [entry] = make.load_film(project)
    assert entry["moment"] == "M2" and entry["address"] == "" and entry["id"] == "F1" and entry["seconds"] >= 4
    assert "[[film]]" in (project / "demo-video" / "film.toml").read_text()
    assert vid(team, "make", "--status") == 0 and "film     needs a person: add the address of each screen in demo-video/film.toml" in out_of(capsys)[0]
    assert vid(team, "film") == 1
    assert "add the address of each screen in demo-video/film.toml" in out_of(capsys)[1] and fake() == []
    assert vid(team, "film", "--address-base", "http://127.0.0.1:5173") == 0
    out, _ = out_of(capsys)
    assert "filmed F1 for M2: http://127.0.0.1:5173" in out
    [call] = fake()
    mk = make.newest(team[1])
    assert call[0].endswith("film_page.py") and arg(call, "--address") == "http://127.0.0.1:5173"
    assert arg(call, "--out") == str(mk / "clips" / "F1.mp4") and arg(call, "--still") == str(mk / "clips" / "F1.png")
    assert json.loads(arg(call, "--clicks")) == [] and "--wait-for" not in call
    assert (mk / "clips" / "F1.mp4").is_file() and (mk / "clips" / "F1.png").is_file()
    assert make.load_state(mk)["steps"]["film"] == {"state": "done", "reason": "1 clips"}
    assert make.load_film(project)[0]["address"] == "http://127.0.0.1:5173"


def test_clicks_and_wait_for_reach_the_filmer(team, standin, capsys, fake):
    project, _ = team
    moments_made(team, capsys, standin)
    [e] = make.load_film(project)
    e.update(address="http://127.0.0.1:5173/board", wait_for="Tasks", clicks=[{"selector": "#add", "at": 1.5}])
    make.save_film(project, [e])
    assert vid(team, "film") == 0
    [call] = fake()
    assert json.loads(arg(call, "--clicks")) == [{"selector": "#add", "at": 1.5}] and arg(call, "--wait-for") == "Tasks"


def test_a_screen_that_fails_to_load_is_failed_with_its_address_and_the_error(team, standin, capsys, fake):
    moments_made(team, capsys, standin)
    assert vid(team, "film", "--address-base", "http://127.0.0.1:1/fail") == 1
    err = out_of(capsys)[1]
    assert "cannot film F1: http://127.0.0.1:1/fail: net::ERR_CONNECTION_REFUSED" in err
    mk = make.newest(team[1])
    step = make.load_state(mk)["steps"]["film"]
    assert step["state"] == "failed" and "net::ERR_CONNECTION_REFUSED" in step["reason"]
    assert make.refresh(mk, team[0])["steps"]["film"]["state"] == "failed"


def test_only_http_and_https_addresses_are_filmed(team, standin, capsys, fake):
    project, _ = team
    moments_made(team, capsys, standin)
    [e] = make.load_film(project)
    e["address"] = "file:///etc/hosts"
    make.save_film(project, [e])
    assert vid(team, "film") == 1
    err = out_of(capsys)[1]
    assert "cannot film F1: file:///etc/hosts: only http and https addresses are filmed" in err
    assert fake() == []
    assert make.load_state(make.newest(team[1]))["steps"]["film"]["state"] == "failed"


def test_film_without_playwright_refuses_in_one_line(team, standin, capsys, monkeypatch):
    moments_made(team, capsys, standin)
    monkeypatch.setenv("RELATE_VIDEO_PYTHON", "/usr/bin/false")
    assert vid(team, "film", "--address-base", "http://127.0.0.1:5173") == 1
    err = out_of(capsys)[1]
    assert err.startswith("error: drawing and filming need a Python that has Playwright") and err.count("\n") == 1


def test_a_split_moment_gets_two_entries_and_an_edited_entry_stays(team, standin, capsys, fake):
    project, _ = team
    set_script, _ = standin
    set_script({"script": {"lines": [{"words": "Before and after.", "moment": {"kind": "split", "shows": ""}},
                                     {"words": "Jonathan opens the board.", "moment": {"kind": "screen", "shows": ""}},
                                     {"words": "Try it tonight.", "moment": {"kind": "ending", "shows": ""}}]}})
    moments_made(team, capsys, standin)
    assert [(e["id"], e["moment"]) for e in make.load_film(project)] == [("F1", "M1"), ("F2", "M1"), ("F3", "M2")]
    entries = make.load_film(project)
    entries[2]["address"] = "http://127.0.0.1:5173/mine"
    make.save_film(project, entries)
    assert vid(team, "moments") == 0
    assert [(e["id"], e["address"]) for e in make.load_film(project)][2] == ("F3", "http://127.0.0.1:5173/mine")
    assert vid(team, "film", "--address-base", "http://127.0.0.1:5173") == 0
    assert sorted(arg(c, "--address") for c in fake()) == ["http://127.0.0.1:5173", "http://127.0.0.1:5173", "http://127.0.0.1:5173/mine"]


# ---- the picks page and the picks ------------------------------------------------------------------------------------

def test_the_picks_page_lists_every_open_choice_and_each_option(team, standin, capsys, fake):
    project, copy = team
    moments_made(team, capsys, standin)
    assert vid(team, "picks") == 0
    page = make.newest(copy) / "picks.html"
    assert out_of(capsys)[0].strip() == f"wrote {page}"
    text = page.read_text(encoding="utf-8")
    options = re.findall(r'data-moment="(M\d)" data-option="([a-z-]+)"', text)
    assert options == [("M1", "words"), ("M1", "plain"), ("M2", "screen"), ("M2", "screen-tilt"), ("M3", "words"), ("M3", "ending")]
    assert text.count(">Pick this</button>") == 6
    for words in ("Clipboard keeps a team's night on one page.", "Jonathan opens the board and every task is there.", "Try it tonight."):
        assert words.replace("'", "&#x27;") in text
    assert "http" not in text.lower() and "<script src" not in text and "<link" not in text
    assert text.count("data:video/mp4;base64,") == 6 and text.count("data:image/jpeg;base64,") == 6
    assert "python -m gatekeeper video pick" in text and "--moment M2 --option screen-tilt" in text
    assert 'location.protocol !== "file:"' in text
    drawn = [c for c in fake() if arg(c, "--seconds") == "3.000"]
    assert len(drawn) == 5                                          # the five page options; `plain` is ffmpeg's own


def test_a_picked_option_shows_as_picked_and_a_moment_with_one_option_has_no_row(team, standin, capsys, fake, monkeypatch):
    project, copy = team
    moments_made(team, capsys, standin)
    assert vid(team, "pick", "--moment", "M2", "--option", "screen-tilt") == 0
    assert out_of(capsys)[0].strip() == "M2 will use screen-tilt"
    assert vid(team, "picks") == 0
    text = (make.newest(copy) / "picks.html").read_text()
    assert re.search(r'class="opt picked" data-moment="M2" data-option="screen-tilt"', text)
    assert text.count("opt picked") == 1


def test_pick_saves_and_refuses_an_unknown_option_or_moment(team, standin, capsys, fake):
    project, copy = team
    moments_made(team, capsys, standin)
    assert vid(team, "pick", "--moment", "M2", "--option", "screen-tilt") == 0
    m = {x["id"]: x for x in make.load_moments(project)["moments"]}
    assert m["M2"]["pick"] == "screen-tilt" and m["M2"]["template"] == "screen-tilt" and m["M1"]["pick"] == ""
    capsys.readouterr()
    assert vid(team, "pick", "--moment", "M2", "--option", "split") == 1
    assert out_of(capsys)[1].strip() == "error: 'split' is not an option of M2 (its options are screen, screen-tilt)"
    assert vid(team, "pick", "--moment", "M9", "--option", "screen") == 1
    assert "there is no moment M9" in out_of(capsys)[1]
    assert make.load_moments(project)["moments"][1]["pick"] == "screen-tilt"
    assert vid(team, "make", "--status") == 0
    assert "picks    needs a person: open choices: M1, M3" in out_of(capsys)[0]


def test_picks_with_no_choice_says_so(team, standin, capsys, fake, monkeypatch):
    moments_made(team, capsys, standin)
    monkeypatch.setattr(templates, "TEMPLATES", {"plain": templates.Template("plain", templates.KINDS, templates.TEMPLATES["plain"]._draw)})
    assert vid(team, "moments") == 0
    capsys.readouterr()
    assert vid(team, "picks") == 0
    assert out_of(capsys)[0].strip() == "no moment has more than one option, so there is nothing to pick"


# ---- the render with the pages --------------------------------------------------------------------------------------

def test_render_needs_the_film_then_draws_every_moment_with_the_pages(team, standin, capsys, fake):
    project, copy = team
    moments_made(team, capsys, standin)
    assert vid(team, "render", "--first-options", "--no-helpers") == 1
    assert "film the screen of M2 first" in out_of(capsys)[1]
    assert make.load_state(make.newest(copy))["steps"]["render"]["state"] == "needs a person"
    assert vid(team, "film", "--address-base", "http://127.0.0.1:5173") == 0
    capsys.readouterr()
    assert vid(team, "render", "--first-options", "--no-helpers") == 0
    out, _ = out_of(capsys)
    assert "wrote " in out
    mk = make.newest(copy)
    cut = mk / "cut-1.mp4"
    assert cut.is_file()
    drawn = {Path(arg(c, "--page")).stem: c for c in fake() if c[0].endswith("draw_page.py")}
    assert set(drawn) == {"words", "screen"}                         # M1 and M3 are `words`, M2 is `screen`
    screen = json.loads(Path(arg(drawn["screen"], "--moment")).read_text())
    assert screen["clip"] == str(mk / "clips" / "F1.mp4")
    assert json.loads((mk / "cut-1.json").read_text())["moments"][1]["template"] == "screen"
