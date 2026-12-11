"""The change block (App.changeBlock in src/gatekeeper/app/screen-new.js) run in node against a made-up page (no browser).

It copies the approach of tests/test_screen_new.py: DRIVER loads app.js, screen-graph.js and screen-new.js, answers GETs
and POSTs from canned replies, and stands in for the passkey and crypto.subtle. A stand-in element is the host Talk would
give; the driver attaches a block to it, types into its fields, presses its controls and prints the block's HTML after each step.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from pathlib import Path

from test_screen_new import PREVIEW, VER, answers, b64u, challenge_of, statement
from test_screen_suggested import ROUTE as _ROUTE, SUG_ID, SUG_URL, saved

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "gatekeeper" / "app"

DRIVER = r"""
'use strict';
const fs = require('fs'), vm = require('vm'), path = require('path');
const APP_DIR = process.argv[3];
const spec = JSON.parse(process.argv[2]);
const real = { setTimeout };
const answers = spec.answers;
const els = {}, posted = [], errors = [], timeouts = [], docL = {}, winL = {}, credCalls = [], fetched = [];
let hash = spec.hash || '#/new', clock = 0;
const postQueues = {}, asked = {};
Object.keys(spec.posts || {}).forEach((k) => { postQueues[k] = [].concat(spec.posts[k]); });
function elFor(id) {
  if (els[id]) return els[id];
  const e = { id, innerHTML: '', style: {}, listeners: {}, addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
    querySelector(sel) { return sel.charAt(0) === '#' ? elFor(sel.slice(1)) : null; }, closest() { return null; } };
  els[id] = e; return e;
}
const location = { get hash() { return hash; }, set hash(v) { hash = v; (winL.hashchange || []).forEach((f) => f()); }, origin: 'http://localhost:8770' };
const bytes = (arr) => Uint8Array.from(arr);
const credentials = {
  get(opts) {
    credCalls.push({ kind: 'get', rpId: opts.publicKey.rpId, uv: opts.publicKey.userVerification,
      challenge: Buffer.from(new Uint8Array(opts.publicKey.challenge)).toString('base64url'),
      allow: opts.publicKey.allowCredentials.map((a) => ({ type: a.type, id: Buffer.from(a.id).toString('base64url') })) });
    if (spec.getFails) { const e = new Error('The operation either timed out or was not allowed.'); e.name = spec.getFails; return Promise.reject(e); }
    return Promise.resolve({ response: { authenticatorData: bytes([1, 2, 3]).buffer, clientDataJSON: bytes([4, 5, 6]).buffer, signature: bytes([7, 8, 9]).buffer } });
  },
  create(opts) {
    const p = opts.publicKey;
    credCalls.push({ kind: 'create', rp: p.rp.id, uv: p.authenticatorSelection.userVerification, alg: p.pubKeyCredParams.map((x) => x.alg),
      user: p.user.name, attestation: p.attestation });
    return Promise.resolve({ rawId: bytes([10, 11, 12]).buffer, response: { getPublicKey() { return bytes([20, 21, 22, 23]).buffer; } } });
  },
};
function mkEl(tag) {
  const e = { tag, innerHTML: '', children: [], parentNode: null, listeners: {}, className: '', style: {},
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = e; e.children.push(c); return c; },
    removeChild(c) { e.children = e.children.filter((x) => x !== c); c.parentNode = null; return c; },
    contains(n) { return n === e; }, querySelector() { return null; }, closest(sel) { return sel === '.cb' && e.className === 'cb' ? e : null; } };
  return e;
}
const context = {
  addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
  console: { log: console.log, error: (m) => errors.push(String(m)) },
  Promise, Date, Object, JSON, Math, String, Array, Number, isNaN, parseInt, encodeURIComponent, decodeURIComponent, RegExp, Error, TypeError,
  Uint8Array, ArrayBuffer, TextEncoder, btoa, atob,
  crypto: { subtle: crypto.subtle, getRandomValues: (a) => crypto.getRandomValues(a) },
  navigator: { credentials },
  document: { readyState: 'loading', getElementById: elFor, activeElement: null,
    createElement(tag) { return mkEl(tag); },
    addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); },
    removeEventListener(t, f) { docL[t] = (docL[t] || []).filter((x) => x !== f); } },
  location, performance: { now: () => clock },
  Bloom: { render() {}, versionNumber: () => 1 }, matchMedia: () => ({ matches: false }),
  fetch(p, o) {
    const method = (o && o.method) || 'GET';
    if (method === 'GET') fetched.push(p);
    if (method === 'POST') {
      posted.push({ path: p, body: JSON.parse(o.body) });
      const q = postQueues[p];
      if (!q) return Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
      const r = q.length > 1 ? q.shift() : q[0];
      const body = JSON.stringify(r.body);
      return Promise.resolve({ ok: r.status < 400, status: r.status, text: () => Promise.resolve(body) });
    }
    const lists = spec.answerLists || {};   // a path answered one entry per ask, the last one repeating
    if (!(p in answers) && !(p in lists)) return Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    let given = answers[p];
    if (p in lists) { asked[p] = (asked[p] || 0) + 1; given = lists[p][Math.min(asked[p] - 1, lists[p].length - 1)]; }
    const body = JSON.stringify(given);
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(body)), text: () => Promise.resolve(body) });
  },
  setTimeout(f, ms) { timeouts.push({ f, ms }); return timeouts.length; },
  setInterval() { return 1; },
};
const confirms = [];
if (spec.desktop) context.relateDesktop = { confirm(id, shown) { confirms.push({ id, shown }); return Promise.resolve(spec.desktop); } };
if (spec.history) context.history = { length: 2, back() { posted.push({ path: 'history.back' }); } };
context.window = context;
vm.createContext(context);
['app.js', 'screen-graph.js', 'screen-new.js'].forEach((n) => {
  const p = path.join(APP_DIR, n); vm.runInContext(fs.readFileSync(p, 'utf8'), context, { filename: p });
});
(docL.DOMContentLoaded || []).forEach((f) => f());
const wait = (ms) => new Promise((r) => real.setTimeout(r, ms));
let lastCtx = null;
context.App.screen('product', { built: true, nav: 'product', draw(el, ctx) { lastCtx = ctx; } });
const host = mkEl('div'), host2 = mkEl('div');
const blockEl = () => (host.children[0] || host2.children[0] || null);
const node = (attrs, extra) => {
  const n = Object.assign({ getAttribute: (k) => (k in attrs ? attrs[k] : null),
    closest: (sel) => (sel === '.cb' ? blockEl() : sel === '[data-nw]' ? (attrs['data-nw'] ? n : null) : null) }, extra || {});
  return n;
};
const L = (t) => ((blockEl() && blockEl().listeners[t]) || []).slice();
const snap = () => ({ hash, html: blockEl() ? blockEl().innerHTML : null, hosts: [host.children.length, host2.children.length], open: context.App.changeBlock.open(spec.key || ''), posted: posted.length });
(async () => {
  await wait(60);
  const steps = [];
  const key = () => (spec.key == null ? '' : spec.key);
  for (const s of spec.steps || []) {
    if ('attach' in s) context.App.changeBlock.attach(s.host === 2 ? host2 : host, s.attach, lastCtx);
    if (s.click) L('click').forEach((f) => f({ target: node(s.click) }));
    if (s.input) L('input').forEach((f) => f({ target: node({ 'data-f': s.input.f }, { value: s.input.value, tagName: 'TEXTAREA' }) }));
    if (s.blur) L('focusout').forEach((f) => f({}));
    if (s.key_) { const ev = { key: s.key_, metaKey: !!s.meta, shiftKey: !!s.shift, target: node({ 'data-f': s.field || 'sentence' }, { tagName: 'TEXTAREA', blur() { posted.push({ path: 'blur' }); } }), preventDefault() {} };
      (docL.keydown || []).slice().forEach((f) => f(ev)); }
    if (s.forget != null) context.App.changeBlock.forget(s.forget);
    if (s.hash) location.hash = s.hash;
    if (s.tick) timeouts.splice(0).forEach((t) => t.f());
    await wait(60);
    if (s.attach_again) context.App.changeBlock.attach(host, s.attach_again, lastCtx);
    if (s.snap) steps.push(snap());
  }
  await wait(40);
  console.log(JSON.stringify(Object.assign(snap(), { posted, errors, credCalls, fetched, confirms, steps, keyListeners: (docL.keydown || []).length })));
})();
"""

BREAKS = {"break": [{"number": "2", "text": "Open the background saver", "reasons": [{"part": "choice-bgs", "cut_part": "choice-bgs"}]}],
          "run_again": [], "already_broken": []}
SIGN_OK = {"status": 200, "body": {"ok": True, "outcome": "accepted", "id": "version-jonathan-bbbb2222"}}


def run(spec, tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the app is not run without a browser")
    driver = tmp_path / "driver.cjs"
    driver.write_text(DRIVER, encoding="utf-8")
    spec = dict(spec)
    spec.setdefault("answers", answers())
    proc = subprocess.run([node, str(driver), json.dumps(spec), str(APP)], capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, TZ="UTC"), cwd=str(tmp_path))
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["errors"] == [], out["errors"]
    return out


def drafts(out):
    return [p for p in out["posted"] if p["path"] == "/api/drafts"]


def paths(out):
    return [p["path"] for p in out["posted"]]


def attach(key="", **kw):
    return {"attach": key, **kw}


def typ(f, value):
    return {"input": {"f": f, "value": value}}


def nw(action, **attrs):
    return {"click": dict({"data-nw": action}, **{"data-" + k: v for k, v in attrs.items()})}


SENTENCE = "You paste earlier copies from the keyboard"
REASON = "Nobody opens a clipboard app in the middle of typing"
FILL = [typ("sentence", SENTENCE), typ("reason", REASON)]


def made(st=None, breaks=BREAKS):
    st = st or statement()
    text = json.dumps(st, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    v = st["version"]
    return text, {"/api/drafts": {"status": 201, "body": {"ok": True, "id": v, "statement": text}},
                  "/api/drafts/" + v + "/preview": {"status": 200, "body": {"ok": True, "preview": PREVIEW, "breaks": breaks}}}


def confirm_posts(st=None):
    text, posts = made(st)
    v = (st or statement())["version"]
    posts["/api/drafts/" + v + "/challenge"] = {"status": 200, "body": {
        "ok": True, "id": v, "statement": text, "challenge": challenge_of(text), "credential": b64u(b"\x0a\x0b\x0c"),
        "origin": "http://localhost:8770", "person": "jonathan"}}
    posts["/api/drafts/" + v + "/sign"] = SIGN_OK
    return text, posts


def buttons(html):
    return re.findall(r'class="btn[^"]*"|<button', html)


def test_attaching_twice_keeps_one_element_and_its_state(tmp_path):
    steps = [attach(), typ("sentence", "Half a sentence"), attach(), attach(), {"attach": "", "host": 2, "snap": True}]
    out = run({"steps": steps}, tmp_path)
    assert out["hosts"] == [0, 1] and out["open"] is True       # moved into the second host, not copied
    assert "Half a sentence" in out["html"]                      # the state outlived every attach
    again = run({"steps": [attach(), attach(), attach()]}, tmp_path)
    assert again["hosts"] == [1, 0] and again["keyListeners"] == 1


def test_a_second_key_adds_a_second_block_and_one_key_listener(tmp_path):
    out = run({"steps": [attach(""), attach("question/x", host=2), attach("")]}, tmp_path)
    assert out["keyListeners"] == 1


def test_the_empty_block_fills_by_hand_and_makes_the_draft_and_preview_by_itself(tmp_path):
    text, posts = made()
    steps = [attach()] + FILL + [nw("cb-toggle", id="choice-bgs"), {"blur": True}, attach(), attach()]
    out = run({"steps": steps, "posts": posts}, tmp_path)
    v = statement()["version"]
    assert paths(out) == ["/api/drafts", f"/api/drafts/{v}/preview"]
    body = drafts(out)[0]["body"]
    assert body["sentence"] == SENTENCE and body["reason"] == REASON and body["goes"] == ["choice-bgs"] and body["replaces"] == VER
    html = out["html"]
    assert "Before the cut" in html and "Open the background saver" in html and "This cut breaks" in html and "On confirming" in html
    assert "emma-claude" in html and "cb-part cut" in html
    assert not any("/api/suggestions" in f or "/api/assistant" in f for f in out["fetched"])   # no assistant is read or called


def test_nothing_is_drafted_while_the_person_is_typing_or_before_both_lines_are_filled(tmp_path):
    text, posts = made()
    out = run({"steps": [attach(), typ("sentence", SENTENCE), {"blur": True}, attach()], "posts": posts}, tmp_path)
    assert paths(out) == []                                      # no why yet
    out = run({"steps": [attach()] + FILL + [attach()], "posts": posts}, tmp_path)
    assert paths(out) == []                                      # still typing: no blur and no pause yet
    out = run({"steps": [attach()] + FILL + [{"tick": True}, attach()], "posts": posts}, tmp_path)
    assert len(drafts(out)) == 1                                 # a pause of about a second is enough


def test_confirm_is_the_only_button_and_it_is_off_until_the_preview_is_back(tmp_path):
    text, posts = made()
    steps = [attach(), {"snap": True}] + FILL + [{"blur": True, "snap": True}, attach(), attach(), {"snap": True}]
    out = run({"steps": steps, "posts": posts}, tmp_path)
    s = out["steps"]
    assert len(buttons(s[0]["html"])) == 1 and 'data-nw="cb-confirm"' in s[0]["html"] and "btn pri off" in s[0]["html"]
    assert "btn pri off" not in out["html"] and len(buttons(out["html"])) == 1 and "<button" not in out["html"]
    assert "Confirm" in out["html"]


def test_an_edit_after_the_preview_turns_confirm_off_and_makes_a_new_draft(tmp_path):
    st2 = statement(sentence="You paste from the row")
    text, posts = made()
    text2, posts2 = made(st2)
    posts["/api/drafts"] = [posts["/api/drafts"], posts2["/api/drafts"]]
    steps = [attach()] + FILL + [{"blur": True}, attach(), attach(), {"snap": True},
                                 typ("sentence", "You paste from the row"), attach(), {"snap": True},
                                 {"blur": True}, attach(), attach(), {"snap": True}]
    out = run({"steps": steps, "posts": posts}, tmp_path)
    a, b, c = out["steps"]
    assert "btn pri off" not in a["html"]
    assert "btn pri off" in b["html"]                            # typing again: the old draft is not the fields now
    assert [d["body"]["sentence"] for d in drafts(out)] == [SENTENCE, "You paste from the row"]
    assert "btn pri off" not in c["html"]


def test_confirm_sends_the_same_challenge_and_sign_posts_as_the_screen_and_settles_the_block(tmp_path):
    text, posts = confirm_posts()
    v = statement()["version"]
    steps = [attach()] + FILL + [{"blur": True}, attach(), attach(), nw("cb-confirm"), attach()]
    out = run({"steps": steps, "posts": posts}, tmp_path)
    assert paths(out) == ["/api/drafts", f"/api/drafts/{v}/preview", f"/api/drafts/{v}/challenge", f"/api/drafts/{v}/sign"]
    assert out["posted"][3]["body"] == {"statement": text, "assertion": {
        "authenticator_data": b64u(bytes([1, 2, 3])), "client_data_json": b64u(bytes([4, 5, 6])), "signature": b64u(bytes([7, 8, 9]))}}
    assert out["credCalls"] == [{"kind": "get", "rpId": "localhost", "uv": "required", "challenge": challenge_of(text),
                                 "allow": [{"type": "public-key", "id": b64u(b"\x0a\x0b\x0c")}]}]
    assert out["hash"] == "#/product"                            # a block never leaves the page
    assert "Confirmed." in out["html"] and "is live" in out["html"] and f"#/change/{v}" in out["html"]
    assert buttons(out["html"]) == [] and "<textarea" not in out["html"] and out["open"] is False


def test_a_refused_confirm_shows_one_plain_line_and_keeps_the_block(tmp_path):
    text, posts = confirm_posts()
    v = statement()["version"]
    posts["/api/drafts/" + v + "/sign"] = {"status": 409, "body": {"ok": False, "outcome": "refused", "headline": "the passkey does not match", "reason": "the challenge differs"}}
    steps = [attach()] + FILL + [{"blur": True}, attach(), attach(), nw("cb-confirm"), attach()]
    out = run({"steps": steps, "posts": posts}, tmp_path)
    assert "the passkey does not match: the challenge differs" in out["html"] and out["open"] is True


def test_a_server_refusal_of_the_draft_shows_one_line(tmp_path):
    posts = {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "a change must say why"}}}
    out = run({"steps": [attach()] + FILL + [{"blur": True}, attach(), attach()], "posts": posts}, tmp_path)
    assert "a change must say why" in out["html"] and "btn pri off" in out["html"]


def suggested_spec(sug, **extra):
    a = answers()
    a[SUG_URL] = sug
    text, posts = made()
    key = "suggested/" + SUG_ID
    return {"answers": a, "posts": posts, "key": key, "person": "jonathan", **extra}, key


def test_a_suggested_key_fills_from_the_suggestion_with_the_ai_marks_and_drafts_by_itself(tmp_path):
    spec, key = suggested_spec(saved("ready"))
    spec["steps"] = [attach(key), attach(key), attach(key), attach(key)]
    out = run(spec, tmp_path)
    html = out["html"]
    assert SENTENCE in html and "Written by the AI; you have not changed it" in html
    body = drafts(out)[0]["body"]
    assert body["goes"] == ["choice-bgs"] and body["add"] == ["Keyboard row"] and body["sentence"] == SENTENCE
    assert 'class="cb-part cut"' in html and "Open the background saver" in html


def test_a_suggestion_still_being_written_shows_one_quiet_line(tmp_path):
    spec, key = suggested_spec(saved("writing"))
    spec["steps"] = [attach(key), attach(key)]
    out = run(spec, tmp_path)
    assert "Writing the change." in out["html"] and buttons(out["html"]) == [] and paths(out) == []


def test_a_stale_suggestion_shows_one_quiet_line_and_no_confirm(tmp_path):
    spec, key = suggested_spec(saved("ready", version="version-jonathan-old00000"))
    spec["steps"] = [attach(key), attach(key), attach(key)]
    out = run(spec, tmp_path)
    assert "A newer version replaced this suggestion." in out["html"]
    assert "cb-confirm" not in out["html"] and buttons(out["html"]) == [] and paths(out) == []


def test_the_block_with_no_passkey_shows_the_passkey_panel_in_place_of_confirm(tmp_path):
    a = answers()
    a["/api/passkey"] = {"person": "jonathan", "state": "none", "fingerprint": None, "slip_origin": False}
    steps = [attach(), attach(), attach()]
    out = run({"answers": a, "steps": steps}, tmp_path)
    assert "Make a passkey for this laptop" in out["html"] and 'data-nw="pk-make"' in out["html"] and "cb-confirm" not in out["html"]
    assert len(buttons(out["html"])) == 1


def test_escape_in_a_field_closes_an_empty_hand_opened_block_and_leaves_the_route(tmp_path):
    out = run({"hash": "#/product/change", "steps": [attach(), attach(), {"key_": "Escape"}]}, tmp_path)
    assert out["open"] is False and out["hash"] == "#/product" and out["hosts"] == [0, 0]


def test_escape_leaves_a_block_the_person_has_typed_in_open_and_cmd_enter_fires_once(tmp_path):
    text, posts = confirm_posts()
    v = statement()["version"]
    steps = [attach(), {"key_": "Escape"}, typ("sentence", "x"), {"key_": "Escape"}] + FILL + [{"blur": True}, attach(), attach(),
             {"key_": "Enter", "meta": True}]
    out = run({"hash": "#/product/change", "steps": steps, "posts": posts}, tmp_path)
    assert out["open"] is False   # the confirm went through, once
    assert paths(out).count(f"/api/drafts/{v}/sign") == 1 and paths(out).count("blur") == 2


def test_a_key_outside_every_block_is_left_alone(tmp_path):
    out = run({"steps": [attach(), attach(key="question/x", host=2)]}, tmp_path)
    assert out["keyListeners"] == 1 and out["open"] is True


def test_a_question_key_reads_the_draft_and_has_its_own_confirm_as_the_only_button(tmp_path):
    text = json.dumps({"asks": ["q1|version-x|Which colour?"], "options": [], "picks": []}, separators=(",", ":"))
    a = answers()
    a["/api/drafts/draft-q1"] = {"id": "draft-q1", "statement": text, "sentence": "Ask which colour", "reason": "We need to pick one"}
    posts = {"/api/drafts/draft-q1/challenge": {"status": 200, "body": {"ok": True, "id": "draft-q1", "statement": text,
                                                                         "challenge": challenge_of(text), "credential": b64u(b"\x0a\x0b\x0c")}},
             "/api/drafts/draft-q1/sign": {"status": 200, "body": {"ok": True, "outcome": "accepted", "id": "draft-q1"}}}
    key = "question/draft-q1"
    out = run({"answers": a, "posts": posts, "key": key, "steps": [attach(key), attach(key), {"snap": True}, nw("qd-confirm"), attach(key)]}, tmp_path)
    first = out["steps"][0]["html"]
    assert "Ask which colour" in first and "Asks: Which colour?" in first and len(buttons(first)) == 1 and 'data-nw="qd-confirm"' in first
    assert paths(out) == ["/api/drafts/draft-q1/challenge", "/api/drafts/draft-q1/sign"]
    assert "Confirmed." in out["html"] and out["open"] is False


def test_forget_drops_the_block_and_its_element(tmp_path):
    out = run({"steps": [attach(), attach(), {"forget": ""}]}, tmp_path)
    assert out["open"] is False and out["hosts"] == [0, 0]


def test_the_first_version_block_asks_for_a_name_and_drafts_without_a_preview(tmp_path):
    st = statement(replaces=None, stays=None, goes=None, drop_reasons=None, idea_title="Clipboard")
    text, posts = made(st)
    out = run({"answers": answers(first=True), "posts": posts,
               "steps": [attach(), typ("name", "Clipboard")] + FILL + [{"blur": True}, attach(), attach()]}, tmp_path)
    assert paths(out) == ["/api/drafts"] and drafts(out)[0]["body"]["idea_title"] == "Clipboard"
    assert "btn pri off" not in out["html"]
