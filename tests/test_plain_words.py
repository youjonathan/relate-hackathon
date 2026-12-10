"""Plain words (docs/app-screens.md, docs/web-page.md): no screen a person sees says "sign", "signed",
"signing", "signature" or "unsigned", and no sentence shows a version's id (`version-...`) in words.

Two checks. The screens' own text: the saved example is played into a copy, the page server answers over it,
and the app's frame and every screen run in node (tests/js/app_harness.cjs) on those real answers, one route
at a time; the text a person sees (tags gone, with the placeholders and titles) is read. The judges' page runs
the same screen files, so the same text counts for it. And the words in the code: every string a person can
read in `src/gatekeeper/app/*.js`, `web/*.js` and `web/answers/*.js` (a string with a space in it, or one that
starts with a capital letter; names the code keeps, such as `'ed-sign'` or `'/sign'`, have neither).
"""

import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_pageserver import free_port, run_app
from test_webreplay import require_fresh  # noqa: F401  (the committed replay is current when this file runs)

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "demo" / "sessions" / "example"
APP = ROOT / "src" / "gatekeeper" / "app"
BANNED = re.compile(r"\b(?:sign|signs|signed|signing|signature|signatures|unsigned)\b", re.I)
# part names (Account sign-in), the GitHub sign-in, and the example's own sentences ("You paste earlier copies",
# "still signs in with Google")
ALLOWED = re.compile(r"\bsign(?:s|ed|ing)?[- ](?:in|up)s?\b", re.I)
VERSION_ID = re.compile(r"\bversion-[\w-]+", re.I)
ROUTES = ["#/product", "#/graph", "#/helpers", "#/notes", "#/new", "#/demo", "#/event", "#/research"]


# the gatekeeper's own refusal reasons, ported word for word and never put on a screen (`labels.LabelError`: the
# page's reads catch it)
REFUSALS = {" is not a version signed by a change in this copy's change log"}


def banned(text: str) -> list[str]:
    """The banned words of a text, each with the words around it."""
    rest = ALLOWED.sub(" ", text)
    return [rest[max(0, m.start() - 40):m.end() + 20].replace("\n", " ") for m in BANNED.finditer(rest)]


# ---- the words in the code -----------------------------------------------------------------------------------

def string_literals(src: str):
    """Every quoted string of a JavaScript source (comments and regular expressions skipped)."""
    out, i, n, last = [], 0, len(src), ""
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            i = src.find("\n", i)
            i = n if i < 0 else i
        elif src.startswith("/*", i):
            i = src.find("*/", i) + 2
        elif c in "'\"`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i + 1:j])
            i, last = j + 1, "x"
        elif c == "/" and last in "(,=:[!&|?{};":
            j, cls = i + 1, False
            while j < n and (src[j] != "/" or cls):
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                j += 1
            i, last = j + 1, "x"
        else:
            if not c.isspace():
                last = c
            i += 1
    return out


def code_files():
    return sorted([*APP.glob("*.js"), *(ROOT / "web").glob("*.js"), *(ROOT / "web" / "answers").glob("*.js")])


def test_no_string_a_person_can_read_says_sign():
    found = []
    for path in code_files():
        lits = string_literals(path.read_text(encoding="utf-8"))
        assert lits, path
        for s in lits:
            s = re.sub(r'[\w-]+="[^"]*"?', " ", s)   # html attributes are names the code keeps (data-dm="run-sign")
            if s not in REFUSALS and (re.search(r"\s", s) or s[:1].isupper()) and banned(s):
                found.append(f"{path.relative_to(ROOT)}: {s[:90]!r}")
    assert found == []


def test_the_scanner_sees_strings_and_skips_comments_and_regular_expressions():
    src = "var a = 'Review and sign'; // 'not this sign'\nvar r = /['\\\\]/g; var b = \"ed-sign\"; /* sign */ var c = `x ${1} signed`;"
    assert string_literals(src) == ["Review and sign", "ed-sign", "x ${1} signed"]
    assert banned("Account sign-in and sign in with GitHub; You paste earlier copies") == []
    assert len(banned("Signed by Jonathan, signing, Unsigned, a signature")) == 4


# ---- the screens' text on the saved example ------------------------------------------------------------------

def text_of(html: str) -> str:
    """What a person reads in some html: its text, and the words in its placeholder, title and label attributes."""
    attrs = " ".join(re.findall(r'(?:placeholder|title|aria-label|alt)="([^"]*)"', html))
    plain = re.sub(r"<[^>]*>", " ", html)
    return htmllib.unescape(plain + " " + attrs)


@pytest.fixture(scope="module")
def example_server(tmp_path_factory):
    """The page server over the played example's `jonathan` copy, with the research switch on and Jonathan as the person."""
    if shutil.which("node") is None:
        pytest.skip("node is not on the path here")
    from importlib import util
    spec = util.spec_from_file_location("make_store", ROOT / "demo" / "store" / "make_store.py")
    make = util.module_from_spec(spec)
    spec.loader.exec_module(make)
    home = tmp_path_factory.mktemp("home")
    # HOME is the temporary folder while this module's tests run, and is put back when they finish, so tests that
    # run later in the same process see the HOME they started with
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        graph = make.play_session(SESSION, "jonathan", tmp_path_factory.mktemp("played"))
        port = free_port()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), DO_NOT_TRACK="1", HOME=str(home), RELATE_NO_BROWSER="1",
                   RELATE_SWITCHES_ON="research")
        proc = subprocess.Popen([sys.executable, "-u", "-m", "gatekeeper.pageserver", str(graph.parent), "--port",
                                 str(port), "--person", "jonathan"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, env=env, cwd=ROOT)
        try:
            assert f"listening on http://localhost:{port}/" in proc.stdout.readline()
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()


def get(port: int, path: str):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        c.request("GET", path, headers={"Host": f"localhost:{port}"})
        r = c.getresponse()
        body = r.read()
        return r.status, json.loads(body) if body else None
    finally:
        c.close()


def screens_text(port: int, hash_: str) -> str:
    """The text of one route: the frame and the screen, over the real answers (paths the screen asks for are fetched
    from the server and the run is made again until nothing new is asked)."""
    answers, out = {}, None
    for _ in range(4):
        spec = {"hash": hash_, "defaults": False, "answers": answers, "steps": [{"clock": 5000}, {"interval": True}]}
        out = run_app(spec, *[p.name for p in sorted(APP.glob("screen-*.js")) if p.name != "screen-graph.js"])
        new = [p for p in out["fetched"] if p not in answers and p.startswith("/api/")]
        if not new:
            break
        for p in new:
            status, body = get(port, p)
            answers[p] = body if status == 200 else {"$status": status, "$body": body}
    texts = [text_of(out["sb"]), text_of(out["tb"]), text_of(out["screen"])]
    for st in out["steps"]:
        texts += [text_of(st["sb"]), text_of(st["tb"]), text_of(st["screen"])]
    texts += [text_of(h) for h in out["els"].values()]
    return "\n".join(texts)


@pytest.mark.parametrize("route", ROUTES)
def test_each_screen_on_the_saved_example_says_no_sign_and_shows_no_version_id(example_server, route):
    t = screens_text(example_server, route)
    assert len(t.strip()) > 40, (route, t)
    assert banned(t) == [], route
    assert VERSION_ID.findall(t) == [], route


def test_a_change_page_on_the_saved_example_says_no_sign_and_shows_no_version_id(example_server):
    status, body = get(example_server, "/api/changes")
    assert status == 200 and body["changes"]
    for ch in body["changes"]:
        t = screens_text(example_server, "#/change/" + ch["id"])
        assert banned(t) == [] and VERSION_ID.findall(t) == [], ch["id"]


def test_the_reads_word_a_cut_part_by_who_cut_it_with_a_capital_and_no_version_id(example_server):
    status, ev = get(example_server, "/api/event")
    assert status == 200
    why = [n["why"] for ln in ev["lines"] for n in ln["not_counting"]] + \
          [n["why"] for it in ev["items"] for n in it["not_counting"]]
    for w in why:
        assert not VERSION_ID.search(w) and banned(w) == [] and "(version" not in w, w
    assert any(re.match(r"[A-Z]\w+ cut ", w) for w in why), why
