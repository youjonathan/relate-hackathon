"""The page server (docs/page-data.md): each address, a wrong Host, a wrong Origin and a POST."""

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
    assert got["/api/copies"]["copy"] == "maya-laptop"
    assert [c["id"] for c in got["/api/changes"]["changes"]] == ["version-2", "version-1"]
    assert got["/api/changes/version-2"]["coverage"] == "5 of 5 helpers with work sorted; 4 of 5 have heard version-2"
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


APP = ROOT / "src" / "gatekeeper" / "app"
STATIC = {"index.html": "text/html", "look.css": "text/css", "app.js": "text/javascript"}


def test_the_root_is_the_page(server):
    _, port, _ = server
    status, headers, body = call_full(port, "/")
    assert status == 200 and headers["content-type"] == "text/html; charset=utf-8"
    assert body == (APP / "index.html").read_bytes()
    assert call_full(port, "/app/index.html")[2] == body


def test_each_static_file_answers_with_its_type(server):
    _, port, _ = server
    for name, kind in STATIC.items():
        status, headers, body = call_full(port, f"/app/{name}")
        assert status == 200, name
        assert headers["content-type"] == f"{kind}; charset=utf-8", name
        assert body == (APP / name).read_bytes(), name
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
                 "/app/APP.JS", "/app/app.js%00", "/app/..%2fpageserver.py", "/app/__init__.py"):
        status, headers, body = call_full(port, path)
        assert status == 404, (path, status)
        assert b"def " not in body and b"<html" not in body, path


def test_the_page_has_a_security_header(server):
    _, port, _ = server
    for path in ("/", "/app/index.html", "/app/look.css", "/app/app.js"):
        policy = call_full(port, path)[1]["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self'" in policy, path
        assert "https://fonts.googleapis.com" in policy and "https://fonts.gstatic.com" in policy, path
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



# ---- app.js run in node against a made-up page (no browser) -----------------------------

APP_HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const opts = JSON.parse(process.argv[3]);
const src = fs.readFileSync(process.argv[2], 'utf8');
const els = {};
let clock = 0, interval = null;
const renders = [], timeouts = [];
const el = (id) => els[id] || (els[id] = { id, innerHTML: '', style: {}, addEventListener() {}, closest() { return null; } });
const served = Date.parse('2026-11-28T12:01:00Z');
const answers = {
  '/api/changes': { changes: opts.noChange ? [] : [{ id: 'version-laptop-q7x2k9ab', sentence: 'Volunteers sign up by text',
    idea: 'Shift Match', signer: 'maya', at: opts.verAt || '2026-11-28T12:00:00Z', current: true }] },
  '/api/graph?version=version-laptop-q7x2k9ab': { version: 'version-laptop-q7x2k9ab', items: [], links: [], parts: {},
    paths: [{ helper: 'h1', name: 'Priya helper', answer: 'stop', lit: true, heard_at: '2026-11-28T12:00:07Z',
              path: { items: [], links: [] } },
            { helper: 'h2', name: 'Theo helper', answer: null, lit: false, heard_at: null,
              path: { items: [{ kind: 'Version', id: 'version-laptop-q7x2k9ab' }, { kind: 'Agent', id: 'h2', name: 'Theo helper' }], links: [] } }] },
  '/api/helpers': { helpers: [{ id: 'h1', person: 'priya', laptop: 'priya-laptop', works: [] },
                              { id: 'h2', person: 'theo', laptop: 'theo-laptop', works: [] },
                              { id: 'h3', person: 'maya', laptop: 'maya-laptop', works: [] }] },
  '/api/copies': { copy: opts.replay ? 'maya-laptop-replay' : 'maya-desk', replay_of: opts.replay ? 'maya-laptop' : null, served_at: new Date(served).toISOString(), own_records: opts.own || 0,
    others: ['maya-laptop', 'priya-laptop', 'theo-laptop'].map((c) => ({ copy: c, newest_record_at: '2026-11-28T12:00:48Z',
      last_received_at: new Date(served).toISOString() })) },
};
answers['/api/graph?version=version-laptop-q7x2k9ab'].paths.push(
  { helper: 'h3', name: 'Maya helper', answer: null, lit: false, heard_at: null, path: { items: [], links: [] } });
const win = { Bloom: { render(g, d) { renders.push(d); }, versionNumber: opts.noVersion ? undefined : () => 2 },
              matchMedia: () => ({ matches: false }), addEventListener() {} };
if (opts.noVersion) delete win.Bloom.versionNumber;
const ctx = {
  window: win, console, Promise, Date, Object, JSON, Math, String, Array, isNaN, parseInt, encodeURIComponent,
  document: { getElementById: el },
  location: { hash: '' }, performance: { now: () => clock },
  fetch: (p) => Promise.resolve(p in answers ? { ok: true, json: () => Promise.resolve(answers[p]) } : { ok: false, status: 404 }),
  setTimeout(f, ms) { timeouts.push([f, ms]); }, setInterval(f) { interval = f; },
};
vm.createContext(ctx);
vm.runInContext(src, ctx);
const settle = () => new Promise((r) => setImmediate(r));
(async () => {
  for (let i = 0; i < 6; i++) await settle();
  const before = renders.length, first = renders.slice(-1)[0];
  clock = 5000;
  interval();
  let slow = null;
  if (opts.slowPoll) {   // the slower poll (2 s) runs at a later clock reading than the drawing's last redraw
    clock = 6500;
    const f = timeouts.filter((t) => t[1] === 2000).slice(-1)[0][0];
    f();
    for (let i = 0; i < 6; i++) await settle();
    slow = { tb: els.tb.innerHTML, last: renders.slice(-1)[0] };
  }
  const out = { sb: els.sb.innerHTML, props: els.props.innerHTML, tb: els.tb.innerHTML, before, after: renders.length,
                first, last: renders.slice(-1)[0], slow, hasInterval: !!interval, gwrap: els.gwrap.innerHTML };
  console.log(JSON.stringify(out));
})();
"""


def run_app_js(tmp_path, **opts):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so app.js is not run without a browser")
    harness = tmp_path / "harness.cjs"
    harness.write_text(APP_HARNESS, encoding="utf-8")
    run = subprocess.run([node, str(harness), str(ROOT / "src" / "gatekeeper" / "app" / "app.js"), json.dumps(opts)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_app_js_side_bar_and_panel_agree_on_the_laptops_in_a_replay(tmp_path):
    out = run_app_js(tmp_path, own=0, replay=True)
    # the replay's copy is left out; the laptop it replays is listed once, in its place, as this laptop
    assert out["sb"].count('class="lap"') == 3 and "maya-laptop-replay" not in out["sb"]
    assert out["sb"].count("this laptop") == 1
    assert 'maya-laptop<span class="st">this laptop</span>' in out["sb"]
    assert "Synced across 3 laptops" in out["sb"]
    card = run_app_js(tmp_path, own=0, replay=True, verAt="2026-11-28T12:00:40Z")["props"]  # nobody late: the change card
    assert "3 AI helpers, 3 laptops" in card


def test_app_js_lists_a_real_laptop_that_has_only_read_its_teammates_records(tmp_path):
    out = run_app_js(tmp_path, own=0)   # no records of its own, reads three others, not a replay
    assert out["sb"].count('class="lap"') == 4 and "maya-desk" in out["sb"]
    assert "Synced across 4 laptops" in out["sb"]


def test_app_js_version_tag_comes_from_bloom_and_is_left_out_without_it(tmp_path):
    assert '<span class="tag">v2</span>' in run_app_js(tmp_path)["props"]
    without = run_app_js(tmp_path, noVersion=True)["props"]
    assert 'class="tag"' not in without and "Volunteers sign up by text" in without


def test_app_js_draws_again_every_second_with_a_fresh_view(tmp_path):
    out = run_app_js(tmp_path)
    assert out["hasInterval"] and out["after"] == out["before"] + 1
    assert out["first"]["view"]["helpers"]["h2"]["line"] == "Not heard for 48 s"
    assert out["last"]["view"]["helpers"]["h2"]["line"] == "Not heard for 53 s"
    assert "2 not heard for 53 s" in out["tb"]


def seconds(text):
    return [int(x) for x in re.findall(r"[Nn]ot heard for (\d+) s", text)]


def test_app_js_pill_and_late_helper_label_show_the_same_seconds(tmp_path):
    out = run_app_js(tmp_path)
    assert seconds(out["tb"]) == [53] == seconds(out["last"]["view"]["helpers"]["h2"]["line"])
    slow = run_app_js(tmp_path, slowPoll=True)["slow"]   # the slower poll re-reads the clock from a new copies answer
    assert seconds(slow["tb"]) == [48] and seconds(slow["last"]["view"]["helpers"]["h2"]["line"]) == [48]
    assert seconds(slow["last"]["view"]["helpers"]["h3"]["line"]) == [48]


def test_app_js_asks_bloom_to_clear_its_own_area_and_never_empties_it(tmp_path):
    out = run_app_js(tmp_path, noChange=True)
    assert out["last"] is None and out["gwrap"] == ""  # Bloom.render(gwrap, null); app.js left .gwrap alone
    src = (ROOT / "src" / "gatekeeper" / "app" / "app.js").read_text(encoding="utf-8")
    assert "gwrap.innerHTML" not in src


def test_the_workspace_name_is_one_line_cut_with_an_ellipsis():
    css = (ROOT / "src" / "gatekeeper" / "app" / "look.css").read_text(encoding="utf-8")
    rule = next(line for line in css.splitlines() if line.startswith(".ws b{"))
    assert "text-overflow:ellipsis" in rule and "white-space:nowrap" in rule and "overflow:hidden" in rule
