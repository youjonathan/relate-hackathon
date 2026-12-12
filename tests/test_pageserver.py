"""The page server (docs/page-data.md): each address, a wrong Host, a wrong Origin and a POST."""

import base64
import http.client
import json
import re
import os
import signal
import shutil
import socket
import threading
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_pagedata import make_copy, relate_pids

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    copy = make_copy(tmp_path_factory.mktemp("page") / "copy")
    port = free_port()
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), DO_NOT_TRACK="1")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "gatekeeper.pageserver", str(copy), "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT)
    try:
        line = proc.stdout.readline()
        assert f"listening on http://localhost:{port}/" in line, line
        yield proc, port, copy
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()


def call_full(port, path, method="GET", host=None, origin=None):
    """(status, headers, body bytes)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", host or f"localhost:{port}")
    if origin:
        c.putheader("Origin", origin)
    c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    body = r.read()
    headers = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, headers, body


def call(port, path, method="GET", host=None, origin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Host": host or f"localhost:{port}"}
    if origin:
        headers["Origin"] = origin
    c.putrequest(method, path, skip_host=True)
    for k, v in headers.items():
        c.putheader(k, v)
    c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    body = r.read().decode("utf-8")
    c.close()
    return r.status, body


def test_every_address_answers(server):
    _, port, _ = server
    status, body = call(port, "/")
    assert status == 200 and "<html" in body  # the page itself (the next tests look at it)
    got = {}
    for path in ("/api/copies", "/api/changes", "/api/changes/version-2", "/api/helpers", "/api/graph",
                 "/api/graph?version=version-2"):
        status, body = call(port, path)
        assert status == 200, (path, body)
        got[path] = json.loads(body)
        assert got[path]["coverage"], path
    assert got["/api/copies"]["copy"] == "jonathan-laptop"
    assert [c["id"] for c in got["/api/changes"]["changes"]] == ["version-2", "version-1"]
    assert got["/api/changes/version-2"]["coverage"] == "5 of 5 helpers with work sorted; 3 of 5 have heard version-2; 1 cannot hear"
    assert got["/api/helpers"]["coverage"].startswith("5 of 5 helpers")
    assert got["/api/graph"]["paths"] == [] and len(got["/api/graph?version=version-2"]["paths"]) == 5


def test_other_addresses(server):
    _, port, _ = server
    assert call(port, "/api/changes/version-99")[0] == 404
    assert call(port, "/api/graph?version=version-99")[0] == 404
    assert call(port, "/api/nothing")[0] == 404
    assert call(port, "/api/changes/")[0] == 200


def test_the_127_host_is_allowed(server):
    _, port, _ = server
    assert call(port, "/api/copies", host=f"127.0.0.1:{port}")[0] == 200


def test_a_wrong_host_is_refused(server):
    _, port, _ = server
    for host in ("evil.example", f"localhost:{port + 1}", "localhost", f"localhost.evil.example:{port}"):
        assert call(port, "/api/copies", host=host)[0] == 403, host


def test_a_wrong_origin_is_refused(server):
    _, port, _ = server
    for origin in ("http://evil.example", f"http://localhost:{port + 1}", f"https://localhost:{port}", "null"):
        assert call(port, "/api/copies", origin=origin)[0] == 403, origin
    assert call(port, "/api/copies", origin=f"http://localhost:{port}")[0] == 200


def test_anything_but_get_is_405(server):
    _, port, _ = server
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "CONNECT", "FOO"):
        assert call(port, "/api/changes", method=method)[0] == 405, method
    assert call(port, "/api/changes", method="POST", host="evil.example")[0] == 403


def test_binds_to_127_only(server):
    _, port, _ = server
    out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    assert f"127.0.0.1:{port}" in out and "*:" not in out


def test_a_dead_relate_server_is_restarted_on_the_next_request(server):
    _, port, copy = server
    assert call(port, "/api/helpers")[0] == 200
    pids = relate_pids(copy / "graph")
    assert len(pids) == 1  # the check can see the running server
    os.kill(int(pids[0]), signal.SIGKILL)  # the child the page server started, by its id
    time.sleep(0.5)
    status, body = call(port, "/api/helpers")
    assert status == 200, body
    assert call(port, "/api/helpers")[0] == 200
    assert len(relate_pids(copy / "graph")) == 1


def test_an_unexpected_error_is_a_json_500_and_the_server_goes_on(tmp_path, capsys):
    from gatekeeper.pageserver import make_server
    server = make_server(make_copy(tmp_path / "copy"), 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        server.data.helpers = lambda: 1 / 0
        status, body = call(port, "/api/helpers")
        assert status == 500 and json.loads(body)["ok"] is False
        assert "failed: ZeroDivisionError" in capsys.readouterr().out
        assert call(port, "/api/copies")[0] == 200
        def broken():
            from gatekeeper.pagedata import PageDataError
            raise PageDataError("the read-only server did not start for x")
        server.data.changes = broken
        status, body = call(port, "/api/changes")
        assert status == 503 and "read-only server" in json.loads(body)["reason"]
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        server.data.close()


def test_a_route_that_sorts_answers_its_last_good_answer_when_the_store_keeps_changing(tmp_path, monkeypatch, capsys):
    """`GET /api/changes/<id>` and `GET /api/graph?version=`: the same route and arguments answer again
    what they answered before; with no answer before, the 500 of any unexpected error (`SortingChanged`
    is no `PageDataError`)."""
    from gatekeeper import sorting
    from gatekeeper.pageserver import make_server
    server = make_server(make_copy(tmp_path / "copy"), 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        change = call(port, "/api/changes/version-2")
        graph = call(port, "/api/graph?version=version-2")
        assert change[0] == 200 and graph[0] == 200

        def always_changing(conn, version_id):
            raise sorting.SortingChanged("the store changed while the sorting was reading")
        monkeypatch.setattr(sorting, "sort_version", always_changing)
        assert call(port, "/api/changes/version-2") == change
        assert call(port, "/api/graph?version=version-2") == graph
        out = capsys.readouterr().out  # one line each for the two last good answers, on stdout
        assert "/api/changes/version-2 served the last good answer" in out
        assert "/api/graph?version=version-2 served the last good answer" in out
        status, body = call(port, "/api/changes/version-1")  # never answered before: no made-up answer
        assert status == 500 and json.loads(body)["ok"] is False
        assert call(port, "/api/helpers")[0] == 200
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
        server.data.close()


APP = ROOT / "src" / "gatekeeper" / "app"
SCREENS = ("graph", "product", "change", "helpers", "new", "notes", "demo", "event", "agents", "review", "rights", "work", "research", "question", "video", "pins", "compare", "settings", "design")
STATIC = {"index.html": "text/html", "look.css": "text/css", "app.js": "text/javascript", "invite.js": "text/javascript", "invite.css": "text/css", "tour.js": "text/javascript",
          "talk-record.js": "text/javascript", "talk-record.css": "text/css",
          "talk-chat.js": "text/javascript", "talk-chat.css": "text/css", "talk-dock.js": "text/javascript", "talk-dock.css": "text/css",
          "connection.js": "text/javascript", "connection.css": "text/css",
          "pin-layer.js": "text/javascript", "pin-layer.css": "text/css",
          "compare-view.js": "text/javascript", "compare-view.css": "text/css",
          "design-zoom.js": "text/javascript", "design-zoom.css": "text/css",
          "screen-product-drawn.js": "text/javascript", "screen-product-drawn.css": "text/css",
          "product-kit.js": "text/javascript", "product-kit.css": "text/css",
          "screen-firstplan.js": "text/javascript", "screen-firstplan.css": "text/css",   # the first plan (switch app_setup)
          "people.js": "text/javascript", "people.css": "text/css", "judge-cards.css": "text/css",
          **{f"screen-{n}.js": "text/javascript" for n in SCREENS},
          **{f"screen-{n}.css": "text/css" for n in SCREENS if n != "graph"}}


def test_the_root_is_the_page(server):
    _, port, _ = server
    status, headers, body = call_full(port, "/")
    assert status == 200 and headers["content-type"] == "text/html; charset=utf-8"
    assert body == (APP / "index.html").read_bytes().replace(b"{{DISPLAY_NAME}}", b"All-Nighter")
    assert call_full(port, "/app/index.html")[2] == body


def test_each_static_file_answers_with_its_type(server):
    _, port, _ = server
    for name, kind in STATIC.items():
        status, headers, body = call_full(port, f"/app/{name}")
        assert status == 200, name
        assert headers["content-type"] == f"{kind}; charset=utf-8", name
        want = (APP / name).read_bytes()
        assert body == (want.replace(b"{{DISPLAY_NAME}}", b"All-Nighter") if name == "index.html" else want), name
        assert headers["cache-control"] == "no-store", name
    # bloom.js is in the table; it answers when the file is there and is 404 when it is not
    status, headers, _ = call_full(port, "/app/bloom.js")
    assert status == (200 if (APP / "bloom.js").exists() else 404)
    if status == 200:
        assert headers["content-type"] == "text/javascript; charset=utf-8"


def test_nothing_else_under_app_answers(server):
    _, port, _ = server
    for path in ("/app/nothing.js", "/app/../pageserver.py", "/app/%2e%2e/x", "/app/%2e%2e/pageserver.py",
                 "/app/", "/app", "/app//index.html", "/app/index.html/../look.css", "/app/sub/app.js",
                 "/app/APP.JS", "/app/app.js%00", "/app/..%2fpageserver.py", "/app/__init__.py",
                 "/app/screen-graph.css", "/app/screen-other.js", "/app/screen-product.js.map", "/app/screen-.js",
                 "/app/Screen-Graph.js", "/app/screen-notes.css/../app.js"):
        status, headers, body = call_full(port, path)
        assert status == 404, (path, status)
        assert b"def " not in body and b"<html" not in body, path


def test_the_page_has_a_security_header(server):
    _, port, _ = server
    for path in ("/", "/app/index.html", "/app/look.css", "/app/app.js"):
        policy = call_full(port, path)[1]["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self'" in policy, path
        assert "font-src 'self'" in policy and "style-src 'self' 'unsafe-inline';" in policy, path
        assert "googleapis" not in policy and "gstatic" not in policy, path
        assert "frame-ancestors 'none'" in policy, path
    assert "content-security-policy" not in call_full(port, "/api/copies")[1]


def test_the_static_addresses_keep_the_server_rules(server):
    _, port, _ = server
    for path in ("/", "/app/index.html", "/app/look.css", "/app/app.js"):
        assert call_full(port, path, host=f"127.0.0.1:{port}")[0] == 200, path
        for host in ("evil.example", f"localhost:{port + 1}", "localhost", f"localhost.evil.example:{port}"):
            assert call_full(port, path, host=host)[0] == 403, (path, host)
        for origin in ("http://evil.example", f"http://localhost:{port + 1}", f"https://localhost:{port}", "null"):
            assert call_full(port, path, origin=origin)[0] == 403, (path, origin)
        assert call_full(port, path, origin=f"http://localhost:{port}")[0] == 200, path
        for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "CONNECT", "FOO"):
            assert call_full(port, path, method=method)[0] == 405, (path, method)
        assert call_full(port, path, method="POST", host="evil.example")[0] == 403, path


def test_the_removed_talk_screen_files_are_not_served_and_the_dock_files_are(server):
    _, port, _ = server
    for name in ("screen-talk.js", "screen-talk.css", "talk-next.js", "talk-next.css"):
        assert call_full(port, f"/app/{name}")[0] == 404, name
    for name in ("talk-chat.js", "talk-dock.js"):
        assert call_full(port, f"/app/{name}")[0] == 200, name


def test_every_app_file_is_in_the_table_and_is_on_disk(server):
    _, port, _ = server
    from gatekeeper.pageserver import APP_FILES
    from gatekeeper.pageserver import FONT_FILES, BRAND_MARK, BRAND_MARK_KIND
    assert APP_FILES == {**STATIC, **FONT_FILES, BRAND_MARK: BRAND_MARK_KIND, "bloom.js": "text/javascript", "sky.js": "text/javascript", "sky.css": "text/css",
                         "product-live.js": "text/javascript", "product-live.css": "text/css",
                         "vendor/xterm/xterm.js": "text/javascript", "vendor/xterm/xterm.css": "text/css",
                         "vendor/xterm/LICENSE": "text/plain", "vendor/xterm/SOURCE.md": "text/plain"}
    for name in STATIC:
        assert (APP / name).is_file(), name
    page = call_full(port, "/")[2].decode("utf-8")
    for name in STATIC:
        if name != "index.html":
            assert f"/app/{name}" in page, name


def test_copies_carries_person_unset_and_set(server, tmp_path):
    _, port, _ = server
    status, body = call(port, "/api/copies")
    assert status == 200 and json.loads(body)["person"] is None
    from gatekeeper.pageserver import make_server
    with_person = make_server(make_copy(tmp_path / "copy"), 0, person="jonathan")
    thread = threading.Thread(target=with_person.serve_forever, daemon=True)
    thread.start()
    try:
        status, body = call(with_person.server_address[1], "/api/copies")
        assert status == 200 and json.loads(body)["person"] == "jonathan"
        assert json.loads(body)["copy"] == "jonathan-laptop"  # the rest of the answer is as before
    finally:
        with_person.shutdown()
        thread.join(timeout=10)
        with_person.server_close()
        with_person.data.close()


def test_one_line_per_request_then_stops_by_its_process_id(server):
    proc, port, copy = server
    call(port, "/api/helpers")
    proc.terminate()  # the id this test started
    out, _ = proc.communicate(timeout=20)
    assert "GET /api/helpers -> 200" in out
    assert out.strip().endswith("stopped")
    assert proc.returncode == 0
    deadline = time.time() + 10
    while time.time() < deadline and relate_pids(copy / "graph"):
        time.sleep(0.2)
    assert relate_pids(copy / "graph") == [], "the read-only server is still running"



# ---- the app's frame and screens run in node against a made-up page (no browser) ----------
# tests/js/app_harness.cjs does the running (its first lines say how to call it).

HARNESS = ROOT / "tests" / "js" / "app_harness.cjs"
APP_JS = APP / "app.js"


def run_app(spec=None, *screens):
    """The harness's one JSON answer for a spec and any extra screen files (paths or names in app/)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the app is not run without a browser")
    run = subprocess.run([node, str(HARNESS), "-", *map(str, screens)], input=json.dumps(spec or {}), capture_output=True, text=True,
                         timeout=60, env=dict(os.environ, TZ="UTC"))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["errors"] == [], out["errors"]
    return out


STUBS_JS = r"""
// test-only stand-ins for the five screens other than the Graph: not built, with the design's top bars
var crumbs = {
  product: ['product', '<div class="crumb"><span>Product</span></div><span class="grow"></span>', 'Search'],
  change: ['', '<div class="crumb"><span>Product</span><span class="sep">›</span><span>How it got here</span></div><span class="grow"></span>', 'Search'],
  helpers: ['helpers', '<div class="crumb"><span>AI helpers</span></div><span class="grow"></span>', 'Find a helper'],
  'new': ['notes', '<div class="crumb"><span>Notes</span><span class="sep">›</span><span>New change</span></div><span class="grow"></span>', null],
  notes: ['notes', '<div class="crumb"><span>Notes</span></div><span class="grow"></span>', 'Search'],
  talk: ['talk', '<div class="crumb"><span>Talk</span></div><span class="grow"></span>', 'Search']   // an old New change address goes to the Talk change only when the Talk screen is loaded
};
Object.keys(crumbs).forEach(function (name) {
  var c = crumbs[name];
  App.screen(name, { built: false, nav: c[0], topbar: function () { return c[1] + (c[2] ? App.util.topRight(c[2]) : ''); } });
});
"""


@pytest.fixture(scope="session")
def STUBS(tmp_path_factory):
    """The test's own stand-ins for the five other screens (a file named screen-stubs.js), so the frame is tested
    whether or not the real screens are built."""
    f = tmp_path_factory.mktemp("stubs") / "screen-stubs.js"
    f.write_text(STUBS_JS, encoding="utf-8")
    return [f]


def lit(out):
    """The side bar's lit rows, by the place each goes to."""
    return re.findall(r'class="ni act" data-go="(#/\w+)"', out["sb"])


def test_app_js_side_bar_and_panel_agree_on_the_laptops_in_a_replay():
    out = run_app({"own": 0, "replay": True})
    # the replay's copy is left out; the laptop it replays is listed once, in its place, as this laptop
    assert out["sb"].count('class="lap"') == 3 and "jonathan-laptop-replay" not in out["sb"]
    assert out["sb"].count("this laptop") == 1
    assert 'jonathan-laptop<span class="st">this laptop</span>' in out["sb"]
    assert "Synced across 3 laptops" in out["sb"]
    card = run_app({"own": 0, "replay": True, "verAt": "2026-11-28T12:00:40Z"})["els"]["props"]  # nobody late: the change card
    assert "3 AI helpers, 3 laptops" in card


def test_app_js_never_lists_the_replay_copy_as_a_laptop_even_when_an_answer_names_it_among_the_others():
    stamp = {"newest_record_at": "2026-11-28T12:00:48Z", "last_received_at": "2026-11-28T12:00:48Z"}
    copies = {"copy": "jonathan-laptop-replay", "replay_of": "jonathan-laptop", "served_at": "2026-11-28T12:00:50Z", "own_records": 0,
              "person": None, "others": [{"copy": c, **stamp} for c in ("emma-laptop", "jonathan-laptop", "jonathan-laptop-replay", "matthew-laptop")]}
    out = run_app({"own": 0, "replay": True, "answers": {"/api/copies": copies}})
    assert out["sb"].count('class="lap"') == 3 and "-replay" not in out["sb"]
    assert 'jonathan-laptop<span class="st">this laptop</span>' in out["sb"] and "emma-laptop" in out["sb"] and "matthew-laptop" in out["sb"]
    assert "Synced across 3 laptops" in out["sb"]


def test_app_js_lists_a_real_laptop_that_has_only_read_its_teammates_records():
    out = run_app({"own": 0})   # no records of its own, reads three others, not a replay
    assert out["sb"].count('class="lap"') == 4 and "jonathan-desk" in out["sb"]
    assert "Synced across 4 laptops" in out["sb"]


def test_app_js_version_tag_comes_from_bloom_and_is_left_out_without_it():
    assert '<span class="tag">v2</span>' in run_app()["els"]["props"]
    without = run_app({"bloom": {"versionNumber": False}})["els"]["props"]
    assert 'class="tag"' not in without and "You paste copies from the…" in without


def test_app_js_draws_again_every_second_with_a_fresh_view():
    out = run_app({"steps": [{"clock": 5000}, {"interval": True}]})
    assert out["hasInterval"] and out["steps"][1]["renders"] == out["steps"][0]["renders"] + 1
    assert out["renders"][-2]["view"]["helpers"]["h2"]["line"] == "Not heard for 48 s"
    assert out["renders"][-1]["view"]["helpers"]["h2"]["line"] == "Not heard for 53 s"
    assert "1 not heard for 53 s" in out["tb"]   # h3 runs aider, which has no hooks: it is never late
    # OpenCode has hooks: an OpenCode helper that has not heard is late like any other helper with hooks
    helpers = [{"id": "h2", "name": "emma-claude", "tool": "claude-code", "person": "emma", "laptop": "emma-laptop", "works": []},
               {"id": "h3", "name": "jonathan-opencode", "tool": "opencode", "person": "jonathan", "laptop": "jonathan-laptop", "works": []}]
    late = run_app({"answers": {"/api/helpers": {"helpers": helpers}}, "steps": [{"clock": 5000}, {"interval": True}]})
    assert late["renders"][-1]["view"]["helpers"]["h3"]["line"] == "Not heard for 53 s"
    assert "2 not heard for 53 s" in late["tb"]


def seconds(text):
    return [int(x) for x in re.findall(r"[Nn]ot heard for (\d+) s", text)]


def test_app_js_pill_and_late_helper_label_show_the_same_seconds():
    out = run_app({"steps": [{"clock": 5000}, {"interval": True}]})
    assert seconds(out["tb"]) == [53] == seconds(out["renders"][-1]["view"]["helpers"]["h2"]["line"])
    # the slower poll re-reads the clock from a new copies answer
    slow = run_app({"steps": [{"clock": 5000}, {"interval": True}, {"clock": 6500}, {"fire": 2000}]})
    assert seconds(slow["tb"]) == [48] and seconds(slow["renders"][-1]["view"]["helpers"]["h2"]["line"]) == [48]
    assert slow["renders"][-1]["view"]["helpers"]["h3"]["line"] == "Cannot hear"   # aider has no hooks


def test_app_js_asks_bloom_to_clear_its_own_area_and_never_empties_it():
    out = run_app({"noChange": True})
    assert out["renders"][-1] is None and out["els"]["gwrap"] == ""  # Bloom.render(gwrap, null); the screen left .gwrap alone
    for name in ("app.js", "screen-graph.js"):
        assert "gwrap.innerHTML" not in (APP / name).read_text(encoding="utf-8")


def test_the_graph_names_the_signer_and_the_program_by_the_display_rules():
    card = run_app({"verAt": "2026-11-28T12:00:40Z"})["els"]["props"]
    assert '<span class="av">J</span>Jonathan at 12:00' in card and "jonathan at" not in card
    late = run_app()["els"]["props"]   # the late helper's panel: matthew's helper runs claude-code on matthew-laptop
    assert "Claude Code, on matthew-laptop" in late and "claude-code" not in late


# ---- the frame: routes, watches, links, the foot row ----

PROBE = r"""
// a test screen: shows what the frame hands it, and (for 'notes') watches an address
['product', 'change', 'helpers', 'new', 'notes'].forEach(function (name) {
  App.screen(name, {
    built: true, nav: name === 'change' ? '' : name === 'new' ? 'notes' : name,
    topbar: function (ctx) { return '<div class="crumb">' + App.util.esc(name) + '</div>'; },
    mount: function (el, ctx) { window.mounted = (window.mounted || 0) + 1; if (name === 'notes') App.watch('/api/probe', 1500, function () {}); },
    draw: function (el, ctx) {
      var U = App.util;
      el.innerHTML = '<pre>' + JSON.stringify({ route: ctx.route, params: ctx.params, keys: Object.keys(ctx),
        names: [U.personName('jonathan'), U.personName('McCoy'), U.personName('Jonathan'), U.personName('jonathan-two'), U.personName(null)],
        programs: [U.programName('claude-code'), U.programName('codex'), U.programName('opencode'), U.programName('other-tool')],
        number: [U.versionNumber(ctx.versions, ctx.ver && ctx.ver.id), U.versionNumber(ctx.versions, 'nope'),
                 U.versionNumber([{ id: 'a', replaces: ['b'] }, { id: 'b', replaces: ['c'] }, { id: 'c', replaces: [] }], 'a')],
        mine: (ctx.helpers ? ctx.helpers.helpers : []).map(function (h) { return U.isMine(h); }).concat([U.isMine({ laptop: 'jonathan-desk' }), U.isMine({ laptop: 'x' })]),
        owner: [U.ownerOf({ person: 'matthew' }), U.ownerOf({}), U.ownerOf(null)], letter: U.helperLetter({ person: 'matthew', name: 'x' }) + U.helperLetter({ name: 'Zed' }),
        person: ctx.person, thisLaptop: ctx.thisLaptop }) + '</pre>';
    }
  });
});
"""


@pytest.fixture
def probe(tmp_path):
    f = tmp_path / "screen-probe.js"
    f.write_text(PROBE, encoding="utf-8")
    return f


def probed(out):
    return json.loads(re.search(r"<pre>(.*)</pre>", out["screen"], re.S).group(1).replace("&quot;", '"'))


def test_each_hash_shows_its_screen_and_lights_its_row(STUBS):
    cases = [("", "graph", "#/graph"), ("#/graph", "graph", "#/graph"), ("#/product", "product", "#/product"),
             ("#/product/part-1", "product", "#/product"), ("#/change/version-1", "change", None),
             ("#/helpers", "helpers", "#/helpers"), ("#/helpers/h2", "helpers", "#/helpers"),
             ("#/new", "new", "#/notes"), ("#/notes", "notes", "#/notes"),
             ("#/nothing", "graph", "#/graph"), ("#/", "graph", "#/graph"), ("#/%E0%A4%A", "graph", "#/graph"),
             ("#/change/%E0%A4%A", "change", None)]  # a malformed part in a known route
    for hash_, screen, row in cases:
        out = run_app({"hash": hash_}, *STUBS)
        if hash_ == "#/change/%E0%A4%A":   # an undecodable id is an unknown hash
            screen, row = "graph", "#/graph"
        assert lit(out) == ([row] if row else []), (hash_, lit(out))
        assert ('class="split"' in out["screen"]) == (screen == "graph"), hash_
        if screen != "graph":
            assert out["screen"] == "", hash_
    names = {"#/product": "Product", "#/change/v": "How it got here", "#/helpers": "AI helpers",
             "#/new": "New change", "#/notes": "Notes"}
    for hash_, word in names.items():
        assert word in run_app({"hash": hash_}, *STUBS)["tb"], hash_


def test_without_the_stubs_a_route_is_unknown_and_opens_graph():
    out = run_app({"hash": "#/notes"})
    assert lit(out) == ["#/graph"] and 'class="split"' in out["screen"]


def test_params_are_decoded_and_the_route_is_the_screen_shown(probe):
    out = run_app({"hash": "#/change/version%2Fa%20b/x"}, probe)
    got = probed(out)
    assert got["route"] == "change" and got["params"] == ["version/a b", "x"]
    assert probed(run_app({"hash": "#/product"}, probe))["params"] == []
    assert lit(run_app({"hash": "#/new"}, probe)) == ["#/notes"]


def test_an_empty_hash_opens_product_once_product_is_built(probe):
    out = run_app({}, probe)
    assert probed(out)["route"] == "product" and lit(out) == ["#/product"]
    assert probed(run_app({"hash": "#/nothing"}, probe))["route"] == "product"


def test_the_screen_gets_every_ctx_key_and_the_util_rules(probe):
    out = run_app({"hash": "#/product", "person": "jonathan"}, probe)
    got = probed(out)
    assert got["keys"] == ["route", "params", "section", "ver", "versions", "graph", "work", "now", "lateCount", "longestLate",
                           "copies", "helpers", "person", "thisLaptop"]
    assert got["person"] == "jonathan" and got["thisLaptop"] == "jonathan-desk"
    assert got["names"] == ["Jonathan", "McCoy", "Jonathan", "Jonathan-two", ""]
    assert got["programs"] == ["Claude Code", "Codex", "OpenCode", "other-tool"]
    assert got["number"] == [1, None, 3]
    assert got["mine"] == [False, False, True, True, False]   # jonathan's helper; a helper with no person on this laptop
    assert got["owner"] == ["matthew", None, None] and got["letter"] == "MZ"


def test_app_watch_fetches_now_and_on_its_time_and_stops_when_the_screen_is_left(probe):
    answers = {"/api/probe": {"n": 1}}
    out = run_app({"answers": answers, "steps": [{"hash": "#/notes"}, {"fire": 1500}, {"fire": 1500},
                                                {"hash": "#/graph"}, {"fire": 1500}, {"fire": 1500}]}, probe)
    count = [s["fetched"] for s in out["steps"]]
    probes = lambda n: out["fetched"][:n].count("/api/probe")
    assert probes(count[0]) == 1          # fetched when the screen was entered
    assert probes(count[1]) == 2 and probes(count[2]) == 3   # and on its time
    assert probes(count[3]) == 3          # left: nothing more is asked
    assert probes(count[4]) == 3 and probes(count[5]) == 3
    assert out["fetched"].count("/api/probe") == 3


def test_app_watch_keeps_the_last_good_answer_when_a_fetch_fails(tmp_path):
    f = tmp_path / "screen-w.js"
    f.write_text("""App.screen('notes', { built: true, nav: 'notes', topbar: function () { return ''; },
      mount: function () { window.w = App.watch('/api/probe', 1500, function (j) { window.seen = (window.seen || []).concat([j]); }); },
      draw: function (el) { el.innerHTML = JSON.stringify([window.w && window.w.last(), window.seen]); } });""", encoding="utf-8")
    good = run_app({"hash": "#/notes", "answers": {"/api/probe": {"n": 1}}}, f)
    assert json.loads(good["screen"]) == [{"n": 1}, [{"n": 1}]]
    bad = run_app({"hash": "#/notes"}, f)   # no such address: 404 on every try
    assert json.loads(bad["screen"]) == [None, None]
    # a good answer, then a fetch that fails, then one that answers 500, then a good one again
    answers = {"/api/probe": [{"n": 1}, {"$fail": True}, {"$status": 500, "$body": {"n": 9}}, {"n": 2}]}
    out = run_app({"hash": "#/notes", "answers": answers, "steps": [{"fire": 1500}, {"fire": 1500}, {"fire": 1500}]}, f)
    shown = [json.loads(st["screen"]) for st in out["steps"]]
    assert shown[0] == [{"n": 1}, [{"n": 1}]]                  # the failed fetch: the last good answer stays, onAnswer not called
    assert shown[1] == [{"n": 1}, [{"n": 1}]]                  # a 500 is a failure too
    assert shown[2] == [{"n": 2}, [{"n": 1}, {"n": 2}]]        # and the next good one is taken
    assert out["fetched"].count("/api/probe") == 4


def test_a_hash_with_a_trailing_slash_has_no_empty_param_and_a_changed_param_does_not_mount_again(probe):
    assert probed(run_app({"hash": "#/helpers/"}, probe))["params"] == []
    assert probed(run_app({"hash": "#/helpers/h2/"}, probe))["params"] == ["h2"]
    assert probed(run_app({"hash": "#/helpers/h2"}, probe))["params"] == ["h2"]
    out = run_app({"hash": "#/change/a", "steps": [{"hash": "#/change/b"}, {"eval": "window.mounted"},
                                                    {"hash": "#/notes"}, {"eval": "window.mounted"}]}, probe)
    assert probed({"screen": out["steps"][0]["screen"]})["params"] == ["b"]   # draw sees the new params
    assert out["values"] == [1, 2]   # mount ran once for the screen, not for a change of params; again on a new screen


def test_screen_def_gives_the_registered_definition_so_a_screen_can_hang_functions_on_it(tmp_path):
    f = tmp_path / "screen-d.js"
    f.write_text("""var def = { built: false, nav: 'notes', topbar: function () { return ''; } };
      def.twice = function (n) { return n * 2; };
      App.screen('notes', def);""", encoding="utf-8")
    out = run_app({"steps": [{"eval": "App.screenDef('notes').twice(21)"}, {"eval": "App.screenDef('nope')"},
                             {"eval": "App.screenDef('notes') === App.screenDef('notes')"},
                             {"eval": "({a: [1, undefined], b: 'x'})"}, {"eval": "Promise.resolve(5)"}, {"eval": "nothere()"}]}, f)
    assert out["values"] == [42, None, True, {"a": [1, None], "b": "x"}, 5, None]
    assert out["steps"][0]["value"] == 42 and "evalError" in out["steps"][5] and "nothere" in out["steps"][5]["evalError"]


EVENTS_JS = """
App.screen('notes', { built: true, nav: 'notes', topbar: function () { return ''; },
  mount: function (el) {
    window.log = [];
    el.addEventListener('click', function (e) {
      var b = e.target.closest('[data-act]');
      window.log.push(['click', b ? b.getAttribute('data-act') : null, e.target.getAttribute('nope'), e.target.closest('.x, button.y[data-a="1"]') ? 'm' : '-']);
    });
    el.addEventListener('input', function (e) { window.log.push(['input', e.target.value, e.target.getAttribute('id')]); });
    el.addEventListener('keydown', function (e) { window.log.push(['key', e.key, e.ctrlKey, e.metaKey, e.shiftKey, e.altKey]); if (e.key === 'Enter') e.preventDefault(); });
    document.addEventListener('keydown', window.onDoc = function (e) { window.log.push(['doc', e.key]); });
    window.addEventListener('keydown', function (e) { window.log.push(['win', e.key]); });
  },
  unmount: function () { document.removeEventListener('keydown', window.onDoc); },
  draw: function (el) {} });
"""


def test_synthesized_click_input_and_keydown_reach_the_screens_listeners_and_the_key_listeners_on_the_page(tmp_path):
    f = tmp_path / "screen-e.js"
    f.write_text(EVENTS_JS, encoding="utf-8")
    steps = [{"click": {"attrs": {"data-act": "save", "class": "x b"}}},
             {"click": {"attrs": {"class": "q"}}},
             {"click": {"tag": "button", "attrs": {"class": "y", "data-a": "1"}}},
             {"input": {"attrs": {"id": "f"}, "value": "hello"}},
             {"keydown": {"key": "Enter", "ctrl": True, "meta": True}},
             {"keydown": {"key": "a", "shift": True, "alt": True}},
             {"eval": "window.log"}, {"click": {"attrs": {"data-go": "#/graph"}}}]
    out = run_app({"hash": "#/notes", "steps": steps}, f)
    log = out["values"][0]
    assert log == [["click", "save", None, "m"], ["click", None, None, "-"], ["click", None, None, "m"],
                   ["input", "hello", "f"],
                   ["key", "Enter", True, True, False, False], ["doc", "Enter"], ["win", "Enter"],
                   ["key", "a", False, False, True, True], ["doc", "a"], ["win", "a"]]
    assert out["steps"][4]["prevented"] is True and out["steps"][5]["prevented"] is False
    assert "prevented" not in out["steps"][6]
    assert out["hash"] == "#/graph"   # the click rose to the page's own handler: data-go navigates
    gone = run_app({"hash": "#/notes", "steps": [{"hash": "#/graph"}, {"keydown": {"key": "z"}}, {"eval": "window.log"}]}, f)
    assert ["doc", "z"] not in gone["values"][0] and ["win", "z"] in gone["values"][0]   # a removed listener is not called


def test_an_answer_may_be_a_list_used_one_per_fetch_and_post_paths_answer_with_a_status(tmp_path):
    two = {"changes": []}
    answers = {"/api/changes": [two, {"$fail": True}], "/api/w": [{"$status": 409, "$body": {"ok": False, "reason": "no"}}, {"ok": True}]}
    out = run_app({"answers": answers, "steps": [{"post": "/api/w", "body": {"a": 1}}, {"post": "/api/w", "body": {"a": 2}},
                                                 {"post": "/api/w", "body": {"a": 3}}, {"fire": 1000}, {"fire": 1000}]})
    assert [st.get("fetched") for st in out["steps"]][0] is not None
    assert out["posted"] == [{"path": "/api/w", "body": '{"a":1}'}, {"path": "/api/w", "body": '{"a":2}'},
                             {"path": "/api/w", "body": '{"a":3}'}]
    assert out["postResult"] == {"status": 200, "body": {"ok": True}}   # the last entry repeats
    first = run_app({"answers": answers, "steps": [{"post": "/api/w"}]})
    assert first["postResult"] == {"status": 409, "body": {"ok": False, "reason": "no"}}
    failing = run_app({"answers": {"/api/w": {"$fail": True}}, "steps": [{"post": "/api/w"}]})
    assert "error" in failing["postResult"]


def test_a_data_go_click_navigates_and_the_stub_shows_its_screen(STUBS):
    out = run_app({"steps": [{"click": "#/notes"}]}, *STUBS)
    assert out["hash"] == "#/notes" and lit(out) == ["#/notes"]
    assert out["screen"] == ""
    out = run_app({"hash": "#/notes", "steps": [{"click": "#/graph"}]}, *STUBS)
    assert out["hash"] == "#/graph" and lit(out) == ["#/graph"] and 'class="split"' in out["screen"]


def test_every_side_bar_row_is_a_data_go_link():
    sb = run_app()["sb"]   # Research is switched off until /api/switches says otherwise
    assert re.findall(r'class="ni(?: act)?" data-go="(#/\w+)"', sb) == ["#/event", "#/product", "#/demo", "#/notes", "#/helpers", "#/graph"]
    assert "data-route" not in sb
    on = run_app({"answers": {"/api/switches": {"research": True}}})["sb"]
    assert re.findall(r'class="ni(?: act)?" data-go="(#/\w+)"', on) == ["#/event", "#/product", "#/demo", "#/notes", "#/research", "#/helpers", "#/graph"]


def test_no_top_bar_has_a_new_change_button(STUBS):
    for hash_ in ("#/graph", "#/product", "#/change/v", "#/helpers", "#/notes"):
        out = run_app({"hash": hash_}, *STUBS)
        assert "New change" not in out["tb"] and 'data-go="#/new"' not in out["tb"] and "<kbd>C</kbd>" not in out["tb"], hash_
        assert "searchbox" not in out["tb"] and "ib inert" not in out["tb"] and "<kbd>/</kbd>" not in out["tb"], hash_   # no search box, no braces button


TALK_ON = {"/api/switches": {"talk": True}}


def test_the_key_c_opens_a_change_in_talk_or_new_change_while_talk_is_off(STUBS):
    key = {"keydown": {"key": "c"}}
    on = run_app({"hash": "#/graph", "answers": TALK_ON, "steps": [key]}, *STUBS)
    assert on["steps"][0]["hash"] == "#/talk/change"
    again = run_app({"hash": "#/talk/change", "answers": TALK_ON, "steps": [key]}, *STUBS)
    assert again["steps"][0]["hash"] == "#/talk/change"   # a change is already open: the key does nothing
    off = run_app({"hash": "#/graph", "steps": [key]}, *STUBS)
    assert off["steps"][0]["hash"] == "#/new"
    typing = run_app({"hash": "#/graph", "answers": TALK_ON, "steps": [{"keydown": {"key": "c", "tag": "TEXTAREA"}}]}, *STUBS)
    assert typing["steps"][0]["hash"] == "#/graph"   # a field has the focus


def test_an_old_new_change_address_goes_to_talk_while_talk_is_on_and_stays_while_it_is_off(STUBS):
    for old, now in (("#/new", "#/talk/change"), ("#/new/suggested/x", "#/talk/change/suggested/x"), ("#/new/plan/p1", "#/talk/change/plan/p1"),
                     ("#/new/judgment/j%201", "#/talk/change/judgment/j%201"), ("#/new/crew/r1/0", "#/talk/change/crew/r1/0")):
        assert run_app({"hash": old, "answers": TALK_ON}, *STUBS)["hash"] == now, old
        assert run_app({"hash": "#/graph", "answers": TALK_ON, "steps": [{"hash": old}]}, *STUBS)["hash"] == now, old
        assert run_app({"hash": old}, *STUBS)["hash"] == old, old
    assert lit(run_app({"hash": "#/new"}, *STUBS)) == ["#/notes"]   # with Talk off the old screen is still Notes' child


def test_each_stub_shows_the_frame_its_top_bar_and_an_empty_screen(STUBS):
    tops = {"#/product": "Product", "#/change/v": "How it got here", "#/helpers": "AI helpers",
            "#/new": "New change", "#/notes": "Notes"}
    for hash_, word in tops.items():
        out = run_app({"hash": hash_}, *STUBS)
        assert 'class="ws"' in out["sb"] and "Synced across" in out["sb"], hash_   # the frame
        assert f"<span>{word}</span>" in out["tb"], hash_
        assert out["screen"] == "", hash_
    assert "Notes</span><span class=\"sep\">›</span><span>New change</span>" in run_app({"hash": "#/new"}, *STUBS)["tb"]


def test_the_foot_row_shows_the_person_above_the_synced_line_or_nothing():
    out = run_app({"person": "jonathan"})
    me = '<div class="me"><span class="av">J</span>Jonathan<span class="st">you</span></div>'
    assert me in out["sb"] and out["sb"].index(me) < out["sb"].index("Synced across")
    assert 'class="me"' not in run_app()["sb"]
    assert "Matthew" in run_app({"person": "matthew"})["sb"] and "you</span>" in run_app({"person": "matthew"})["sb"]


def drawn(out):
    """Bloom's renders from the first drawing on (before any change has arrived Bloom is asked to clear its empty area)."""
    first = next(i for i, r in enumerate(out["renders"]) if r is not None)
    return out["renders"][first:]


def test_the_graph_screen_leaves_its_drawing_and_the_opening_light_does_not_play_again_on_return(STUBS):
    out = run_app({"steps": [{"hash": "#/notes"}]}, *STUBS)
    assert out["renders"][-1] is not None   # leaving does not clear Bloom's memory
    assert None not in drawn(out) and 'class="split"' not in out["screen"]
    back = run_app({"verAt": "2026-11-28T12:01:00Z", "steps": [{"hash": "#/notes"}, {"hash": "#/graph"}]}, *STUBS)
    assert 'class="split"' in back["screen"] and back["renders"][-1] is not None and None not in drawn(back)
    # the same drawing area is drawn again, so Bloom has already drawn it: one intro only, at the first drawing
    assert back["intros"].count(True) == 1 and back["intros"][0] is True and len(back["intros"]) == len(drawn(back))
    assert back["els"]["gwrap"] == ""   # and nothing emptied it
    # a screen that is built after a first visit and left again keeps its own place the same way
    twice = run_app({"steps": [{"hash": "#/notes"}, {"hash": "#/graph"}, {"hash": "#/notes"}, {"hash": "#/graph"}]}, *STUBS)
    assert twice["intros"].count(True) == 1 and None not in drawn(twice)


def test_the_graph_keeps_its_drawing_while_the_newest_versions_graph_is_on_its_way():
    new = "version-laptop-new"
    first = {"changes": [{"id": "version-laptop-q7x2k9ab", "sentence": "You paste earlier copies", "idea": "Clipboard",
                          "signer": "jonathan", "at": "2026-11-28T12:00:00Z", "current": True, "replaces": []}]}
    second = {"changes": [{"id": new, "sentence": "Save copies in an app", "idea": "Clipboard", "signer": "jonathan",
                           "at": "2026-11-28T12:05:00Z", "current": True, "replaces": ["version-laptop-q7x2k9ab"]}] + first["changes"]}
    second["changes"][1] = dict(second["changes"][1], current=False)
    out = run_app({"answers": {"/api/changes": [first, second]}, "steps": [{"fire": 1000}, {"fire": 1000}, {"interval": True}]})
    # the second answer names a version whose graph (404 here) has not arrived: the drawing is not touched or emptied
    assert drawn(out) and None not in drawn(out)
    assert len(out["renders"]) == out["steps"][0]["renders"] == out["steps"][2]["renders"]
    assert out["fetched"].count("/api/graph?version=" + new) >= 1
    # no change signed at all: Bloom is asked to clear its own area
    assert run_app({"noChange": True})["renders"][-1] is None


def test_a_failed_fetch_is_kept_out_and_post_answers_status_and_body():
    out = run_app({"answers": {"/api/x": {"ok": True}}, "steps": [{"post": "/api/x", "body": {"a": 1}}]})
    assert out["postResult"] == {"status": 200, "body": {"ok": True}}
    assert out["posted"] == [{"path": "/api/x", "body": '{"a":1}'}]
    assert run_app({"steps": [{"post": "/api/none"}]})["postResult"]["status"] == 404


def test_the_workspace_name_is_one_line_cut_with_an_ellipsis():
    css = (ROOT / "src" / "gatekeeper" / "app" / "look.css").read_text(encoding="utf-8")
    rule = next(line for line in css.splitlines() if line.startswith(".ws b{"))
    assert "text-overflow:ellipsis" in rule and "white-space:nowrap" in rule and "overflow:hidden" in rule


# ---- App.signDraft: the challenge, the passkey, the signature (shared by the Demo screen) ----

HASH = bytes(range(32))
CHALLENGE = base64.urlsafe_b64encode(HASH).rstrip(b"=").decode()
CREDENTIAL = base64.urlsafe_b64encode(b"credential-bytes").rstrip(b"=").decode()
STATEMENT = '{"what":"demo run","step":"s1"}'

# test-only stand-ins for what a browser holds: base64, the encoder, SHA-256 (a fixed answer that records what it
# was given) and the passkey (records what it was asked and answers with fixed bytes, or refuses)
PASSKEY_JS = r"""
window.log = [];
var CH = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
window.btoa = function (bin) {
  var out = '';
  for (var i = 0; i < bin.length; i += 3) {
    var a = bin.charCodeAt(i), b = bin.charCodeAt(i + 1), c = bin.charCodeAt(i + 2), n = (a << 16) | ((b || 0) << 8) | (c || 0);
    out += CH[(n >> 18) & 63] + CH[(n >> 12) & 63] + (i + 1 < bin.length ? CH[(n >> 6) & 63] : '=') + (i + 2 < bin.length ? CH[n & 63] : '=');
  }
  return out;
};
window.atob = function (s) {
  var out = '', bits = 0, acc = 0;
  s = s.replace(/=+$/, '');
  for (var i = 0; i < s.length; i++) { acc = (acc << 6) | CH.indexOf(s[i]); bits += 6; if (bits >= 8) { bits -= 8; out += String.fromCharCode((acc >> bits) & 255); } }
  return out;
};
window.TextEncoder = function () { this.encode = function (s) { var u = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; }; };
window.crypto = { subtle: { digest: function (alg, data) {
  var text = ''; for (var i = 0; i < data.length; i++) text += String.fromCharCode(data[i]);
  window.log.push(['digest', alg, text]);
  var h = new Uint8Array(32); for (var j = 0; j < 32; j++) h[j] = j;
  return Promise.resolve(h.buffer);
} } };
window.navigator = { credentials: { get: function (o) {
  var p = o.publicKey, ch = [], cu = new Uint8Array(p.challenge); for (var i = 0; i < cu.length; i++) ch.push(cu[i]);
  var id = ''; for (var k = 0; k < p.allowCredentials[0].id.length; k++) id += String.fromCharCode(p.allowCredentials[0].id[k]);
  window.log.push(['get', p.rpId, p.userVerification, ch.length, ch[31], id, p.allowCredentials[0].type]);
  if (window.deny) return Promise.reject({ name: 'NotAllowedError' });
  return Promise.resolve({ response: { authenticatorData: new Uint8Array([1, 2, 3]).buffer, clientDataJSON: new Uint8Array([4, 5]).buffer, signature: new Uint8Array([6]).buffer } });
} } };
"""


@pytest.fixture
def passkey(tmp_path):
    f = tmp_path / "screen-passkey.js"
    f.write_text(PASSKEY_JS, encoding="utf-8")
    return f


def sign_spec(challenge=None, sign=None, shown=STATEMENT, pre=None, answers=None):
    chall = challenge if challenge is not None else {"ok": True, "statement": STATEMENT, "challenge": CHALLENGE, "credential": CREDENTIAL}
    answers = dict({"/api/drafts/d%201/challenge": chall, "/api/drafts/d%201/sign": sign or {"ok": True, "outcome": "accepted"}}, **(answers or {}))
    expr = "App.signDraft('d 1', %s)" % json.dumps(shown)
    steps = ([{"eval": pre}] if pre else []) + [{"eval": expr}, {"eval": "window.log"}]
    return {"answers": answers, "steps": steps}


def test_sign_draft_asks_the_challenge_the_passkey_and_signs_the_statement(passkey):
    out = run_app(sign_spec(), passkey)
    assert out["values"][0] == {"ok": True, "outcome": {"ok": True, "outcome": "accepted"}}
    assert [p["path"] for p in out["posted"]] == ["/api/drafts/d%201/challenge", "/api/drafts/d%201/sign"]
    sent = json.loads(out["posted"][1]["body"])
    assert sent == {"statement": STATEMENT, "assertion": {"authenticator_data": "AQID", "client_data_json": "BAU", "signature": "Bg"}}
    # SHA-256 of the statement, then the passkey asked for that hash, for localhost, user verification, that credential
    assert out["values"][1] == [["digest", "SHA-256", STATEMENT], ["get", "localhost", "required", 32, 31, "credential-bytes", "public-key"]]


def test_sign_draft_without_a_shown_statement_signs_the_one_the_server_returns(passkey):
    out = run_app(sign_spec(shown=None), passkey)
    assert out["values"][0]["ok"] is True
    assert json.loads(out["posted"][1]["body"])["statement"] == STATEMENT


def test_sign_draft_gives_a_plain_reason_when_the_server_refuses_the_challenge(passkey):
    refused = {"$status": 409, "$body": {"ok": False, "reason": "the steps name a part that is not live"}}
    out = run_app(sign_spec(challenge=refused), passkey)
    assert out["values"][0] == {"ok": False, "reason": "the steps name a part that is not live", "passkey": False}
    assert [p["path"] for p in out["posted"]] == ["/api/drafts/d%201/challenge"] and out["values"][1] == []   # no passkey asked
    slip = {"$status": 403, "$body": {"ok": False, "reason": "no person slip for jonathan on this copy"}}
    out = run_app(sign_spec(challenge=slip), passkey)
    assert out["values"][0]["ok"] is False and out["values"][0]["passkey"] is True and out["values"][1] == []
    bare = run_app(sign_spec(challenge={"$status": 500, "$body": None}), passkey)
    assert bare["values"][0] == {"ok": False, "reason": "The server answered 500.", "passkey": False}


def test_sign_draft_signs_nothing_when_the_statement_is_not_the_one_shown_or_not_its_fingerprint(passkey):
    out = run_app(sign_spec(shown='{"what":"demo run","step":"s2"}'), passkey)
    assert out["values"][0] == {"ok": False, "reason": "Not confirmed: the server’s statement is not the one shown.", "passkey": False}
    assert out["values"][1] == [] and len(out["posted"]) == 1
    wrong = {"ok": True, "statement": STATEMENT, "challenge": "AAAA", "credential": CREDENTIAL}
    out = run_app(sign_spec(challenge=wrong), passkey)
    assert out["values"][0]["reason"] == "Not confirmed: the statement does not match its fingerprint."
    assert out["values"][1] == [["digest", "SHA-256", STATEMENT]] and len(out["posted"]) == 1   # the passkey was never asked


def test_sign_draft_says_when_the_passkey_was_not_used_or_the_signature_is_refused(passkey):
    out = run_app(sign_spec(pre="window.deny = true"), passkey)
    assert out["values"][1] == {"ok": False, "reason": "Not confirmed: the passkey was not used.", "passkey": False}
    assert len(out["posted"]) == 1   # nothing was sent to /sign
    refused = {"$status": 409, "$body": {"ok": False, "reason": "the passkey signature does not match this demo step or run"}}
    out = run_app(sign_spec(sign=refused), passkey)
    assert out["values"][0] == {"ok": False, "reason": "the passkey signature does not match this demo step or run", "passkey": False}


def test_sign_draft_never_throws_without_a_passkey_api_or_a_server(passkey):
    out = run_app(sign_spec(pre="delete window.navigator.credentials"), passkey)
    assert out["values"][1]["reason"] == "Not confirmed: this browser cannot use a passkey here." and len(out["posted"]) == 1
    bare = run_app(sign_spec())   # no browser stand-ins at all: no crypto, no passkey
    assert bare["values"][0]["ok"] is False and bare["values"][0]["reason"].startswith("Not confirmed:")
    down = run_app(sign_spec(challenge={"$fail": True}), passkey)
    assert down["values"][0] == {"ok": False, "reason": "Not confirmed: network down", "passkey": False}


DESKTOP_JS = """
window.relateDesktop = { confirm: function (id, shown) {
  window.log.push(['confirm', id, shown]);
  if (window.confirmThrows) throw new Error('the bridge is gone');
  return Promise.resolve(window.confirmAnswer);
} };
"""
CONFIRMED = {"ok": True, "outcome": {"ok": True, "outcome": "accepted", "id": "d 1", "seq": 3}}


def test_sign_draft_in_the_desktop_app_uses_confirm_and_never_the_passkey_or_the_server(passkey):
    spec = sign_spec(pre=DESKTOP_JS + "window.confirmAnswer = %s" % json.dumps(CONFIRMED))
    out = run_app(spec, passkey)
    assert out["values"][1] == {"ok": True, "outcome": CONFIRMED["outcome"]}   # the pre step is values[0]
    assert out["values"][2] == [["confirm", "d 1", STATEMENT]]
    assert out["posted"] == [] and "/api/passkey" not in out["fetched"]   # the app asks the server itself; no passkey


def test_sign_draft_in_the_desktop_app_maps_a_refusal_and_a_failure_to_its_own_shape(passkey):
    spec = sign_spec(pre=DESKTOP_JS + 'window.confirmAnswer = {ok: false, reason: "Not confirmed: you pressed Cancel."}')
    out = run_app(spec, passkey)
    assert out["values"][1] == {"ok": False, "reason": "Not confirmed: you pressed Cancel.", "passkey": False}
    spec = sign_spec(pre=DESKTOP_JS + 'window.confirmAnswer = {ok: false, reason: "no person slip for jonathan on this copy"}')
    assert run_app(spec, passkey)["values"][1]["passkey"] is True
    spec = sign_spec(pre=DESKTOP_JS + "window.confirmAnswer = null")
    assert run_app(spec, passkey)["values"][1] == {"ok": False, "reason": "Not confirmed: the app did not confirm the change.", "passkey": False}
    spec = sign_spec(pre=DESKTOP_JS + "window.confirmThrows = true")   # confirm never rejects, but the page does not trust that
    assert run_app(spec, passkey)["values"][1] == {"ok": False, "reason": "Not confirmed: the bridge is gone", "passkey": False}


def test_sign_draft_in_a_browser_for_a_github_person_says_to_use_the_desktop_app(passkey):
    github = {"ok": True, "person": "ann", "state": "github", "github": "ann-gh", "fingerprint": "1a2b 3c4d 5e6f 7a8b"}
    out = run_app(sign_spec(answers={"/api/passkey": github}), passkey)
    assert out["values"][0] == {"ok": False, "passkey": False,
                                "reason": "Not confirmed: this person confirms changes in the desktop app, not in a browser."}
    assert out["posted"] == [] and out["values"][1] == []   # no challenge asked, no passkey asked
    admitted = {"ok": True, "person": "jonathan", "state": "admitted", "fingerprint": "x"}
    out = run_app(sign_spec(answers={"/api/passkey": admitted}), passkey)
    assert out["values"][0]["ok"] is True   # the passkey as before


def test_the_signing_words_are_the_apps_in_the_desktop_app_the_passkeys_in_a_browser_and_say_where_for_a_github_person(passkey):
    spec = {"answers": {"/api/passkey": {"ok": True, "person": "ann", "state": "github"}},
            "steps": [{"eval": "App.signWords()"}, {"eval": "App.signWords()"}, {"eval": DESKTOP_JS + "App.signWords()"}]}
    out = run_app(spec, passkey)
    first, second, desktop = out["values"]
    assert first["will"] == "Your passkey will confirm exactly this text" and first["none"].startswith("You have no admitted passkey")
    assert second["github"] is True and "desktop app" in second["will"] and "desktop app" in second["none"]   # once the page has asked
    assert desktop == {"desktop": True, "will": "You will confirm exactly this text in the app",
                       "none": "You are not admitted on this page yet, so nothing can be confirmed. Ask the team\u2019s owner to admit you with your GitHub login."}


def test_sign_draft_is_on_app_and_the_side_bar_has_a_demo_row_that_lights_on_demo(STUBS):
    out = run_app({"steps": [{"eval": "typeof App.signDraft"}]})
    assert out["values"] == ["function"]
    assert 'data-go="#/demo"' in out["sb"] and ">Demo<" in out["sb"]
