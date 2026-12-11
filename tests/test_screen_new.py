"""The New change screen (src/gatekeeper/app/screen-new.js) run in node against a made-up page (no browser).

The seam's harness (tests/js/app_harness.cjs) drives clicks on data-go only, so this file carries its own
small driver (DRIVER below, written to a temp folder): it loads app.js, screen-graph.js and screen-new.js,
answers GETs from canned answers and POSTs from canned replies, presses the screen's own controls
(`data-nw`), types into its fields (`data-f`), presses keys, and stands in for the passkey and for
crypto.subtle. It prints one JSON line: the screen's HTML after each step, every POST sent, the hash.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess

import pytest

from pathlib import Path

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
const context = {
  addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
  console: { log: console.log, error: (m) => errors.push(String(m)) },
  Promise, Date, Object, JSON, Math, String, Array, Number, isNaN, parseInt, encodeURIComponent, decodeURIComponent, RegExp, Error, TypeError,
  Uint8Array, ArrayBuffer, TextEncoder, btoa, atob,
  crypto: { subtle: crypto.subtle, getRandomValues: (a) => crypto.getRandomValues(a) },
  navigator: { credentials },
  document: { readyState: 'loading', getElementById: elFor,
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
const node = (attrs, extra) => Object.assign({ closest: () => node(attrs, extra), getAttribute: (k) => (k in attrs ? attrs[k] : null) }, extra || {});
function fire(type, ev) { ((type === 'keydown' ? [] : (elFor('scr').listeners[type] || [])).concat(docL[type] || [])).slice().forEach((f) => f(ev)); }
const snap = () => ({ hash, tb: els.tb ? els.tb.innerHTML : '', screen: els.scr ? els.scr.innerHTML : '', sb: els.sb ? els.sb.innerHTML : '' });
(async () => {
  await wait(30);
  const steps = [];
  for (const s of spec.steps || []) {
    if (s.nw) fire('click', { target: node(Object.assign({ 'data-nw': s.nw }, s.id ? { 'data-id': s.id } : {}, s.key ? { 'data-key': String(s.key) } : {}, s.to ? { 'data-to': s.to } : {})) });
    if (s.f) fire('input', { target: node({ 'data-f': s.f }, { value: s.value }) });
    if (s.key_) fire('keydown', { key: s.key_, metaKey: !!s.meta, shiftKey: !!s.shift, target: {}, preventDefault() {} });
    if (s.hash) location.hash = s.hash;
    if (s.tick) timeouts.splice(0).forEach((t) => t.f());   // the waiting polls run now
    await wait(40);
    if (s.snap) steps.push(snap());
  }
  await wait(40);
  console.log(JSON.stringify(Object.assign(snap(), { posted, errors, credCalls, fetched, confirms, steps })));
})();
"""

VER = "version-jonathan-aaaa1111"
SERVED = "2026-12-01T12:00:00Z"


def fingerprint_of(raw: bytes) -> str:
    h = hashlib.sha256(raw).hexdigest()[:16]
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


MADE_KEY = bytes([20, 21, 22, 23])   # the key the driver's stand-in passkey makes
MADE_FP = fingerprint_of(MADE_KEY)   # what the page must work out from it


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def canon(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def challenge_of(text: str) -> str:
    return b64u(hashlib.sha256(text.encode("utf-8")).digest())


PARTS = [("choice-bgs", "Background saver", VER), ("choice-alert", "Copy alerts", "choice-bgs"),
         ("choice-acct", "Account sign-in", VER), ("choice-link", "Laptop link", VER), ("choice-pins", "Pins", VER)]
NOTES = [{"part": "choice-link", "name": "Laptop link", "text": "Laptop link follows your copies by Account sign-in"},
         {"part": "choice-pins", "name": "Pins", "text": "Pinned copies stay at the top"}]
PRODUCT = "A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices."


def answers(first=False, person="jonathan", helpers=None):
    a = {
        "/api/copies": {"copy": "jonathan-desk", "replay_of": None, "served_at": SERVED, "own_records": 1, "person": person, "others": []},
        "/api/helpers": {"helpers": helpers if helpers is not None else [
            {"id": "h-emma", "name": "emma-claude", "tool": "claude-code", "person": "emma", "laptop": "emma-laptop", "works": []},
            {"id": "h-matthew", "name": "matthew-codex-1", "tool": "codex", "person": "matthew", "laptop": "matthew-laptop", "works": []},
            {"id": "h-jonathan", "name": "jonathan-opencode", "tool": "opencode", "person": "jonathan", "laptop": "jonathan-laptop", "works": []},
            {"id": "h-none", "name": "loose-helper", "tool": "codex", "person": None, "laptop": "other", "works": []}]},
    }
    if first:
        a["/api/changes"] = {"changes": []}
        return a
    a["/api/changes"] = {"changes": [{"id": VER, "sentence": "An app saves everything you copy", "idea": "Clipboard", "signer": "jonathan",
                                      "at": SERVED, "current": True, "replaces": [], "product": PRODUCT,
                                      "part_notes": NOTES, "drop_reasons": []}]}
    a["/api/graph?version=" + VER] = {
        "version": VER, "paths": [],
        "items": [{"id": i, "kind": "Choice", "name": n} for i, n, _ in PARTS],
        "links": [{"from": i, "to": p, "link": "PART_OF"} for i, _, p in PARTS],
        "parts": {i: "kept" for i, _, _ in PARTS}}
    return a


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


def drafts_posts(out):
    return [p for p in out["posted"] if p["path"] == "/api/drafts"]


def paths(out):
    return [p["path"] for p in out["posted"]]


def type_(f, value):
    return {"f": f, "value": value}


def click(nw, **kw):
    return {"nw": nw, **kw}


# ---- the statement the server would return, and the canned replies ----

def statement(**over):
    st = {"what": "change of mind", "person": "jonathan", "copy": "jonathan-desk", "version": "version-jonathan-bbbb2222", "idea": "idea-jonathan-1",
          "sentence": "You paste earlier copies from the keyboard", "reason": "Nobody opens a clipboard app in the middle of typing", "replaces": VER,
          "stays": ["choice-pins", "choice-acct", "choice-link"], "goes": ["choice-bgs"],
          "adds": ["choice-jonathan-t1|version-jonathan-bbbb2222|Keyboard row"],
          "product": "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop.",
          "part_notes": ["choice-pins|Pinned copies stay at the top", "choice-jonathan-t1|Tap a copy to paste it",
                         "choice-link|Laptop link follows your copies by device name"],
          "drop_reasons": ["choice-bgs|Nobody opens a saver|"]}
    st.update(over)
    return {k: v for k, v in st.items() if v is not None}


PREVIEW = {"agents": [
    {"id": "h-emma", "name": "emma-claude", "answer": "stop"},
    {"id": "h-matthew", "name": "matthew-codex-1", "answer": "stop"},
    {"id": "h-jonathan", "name": "jonathan-opencode", "answer": "warning"},
    {"id": "h-none", "name": "loose-helper", "answer": "carry on"}], "coverage": {}}


def drafted(st, preview=PREVIEW, first=False):
    text = canon(st)
    posts = {"/api/drafts": {"status": 201, "body": {"ok": True, "id": st["version"], "statement": text}}}
    if not first:
        posts["/api/drafts/" + st["version"] + "/preview"] = {"status": 200, "body": {"ok": True, "preview": preview}}
    return text, posts


FILL = [type_("sentence", "You paste earlier copies from the keyboard"), type_("reason", "Nobody opens a clipboard app in the middle of typing")]


# ---- 1. step 1: the fields sent ----

def test_a_replacing_version_sends_exactly_the_draft_the_person_wrote(tmp_path):
    steps = FILL + [
        click("drop", id="choice-bgs"), type_("dw:choice-bgs", "Nobody opens a saver"),
        click("add"), type_("at:1", "Keyboard row"), type_("ad:1", "Tap a copy to paste it"),
        click("add"), type_("at:2", "Plain"),
        type_("product", "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop."),
        {"nw": "review"}]
    out = run({"steps": steps, "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    body = drafts_posts(out)[0]["body"]
    assert body == {
        "sentence": "You paste earlier copies from the keyboard", "reason": "Nobody opens a clipboard app in the middle of typing", "replaces": VER,
        "goes": ["choice-bgs"], "drop_reasons": [["choice-bgs", "Nobody opens a saver", ""]],
        "add": ["Keyboard row", "Plain"],
        # every kept part carries its current description; the dropped part and the part nested under it carry none
        "part_notes": [["choice-link", NOTES[0]["text"]], ["choice-pins", NOTES[1]["text"]], ["Keyboard row", "Tap a copy to paste it"]],
        "product": "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop."}
    assert "person" not in body


def test_nothing_dropped_and_the_product_left_alone_carries_the_current_text(tmp_path):
    out = run({"steps": FILL + [click("review")], "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    assert drafts_posts(out)[0]["body"] == {
        "sentence": "You paste earlier copies from the keyboard", "reason": "Nobody opens a clipboard app in the middle of typing", "replaces": VER,
        "part_notes": [["choice-link", NOTES[0]["text"]], ["choice-pins", NOTES[1]["text"]]], "product": PRODUCT}


def test_keep_after_drop_undoes_it_and_an_empty_drop_reason_is_not_sent(tmp_path):
    steps = FILL + [click("drop", id="choice-acct"), click("drop", id="choice-bgs"), click("keep", id="choice-bgs"), click("review")]
    out = run({"steps": steps, "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    body = drafts_posts(out)[0]["body"]
    assert body["goes"] == ["choice-acct"] and "drop_reasons" not in body


def test_an_added_part_without_a_description_or_a_title_and_a_removed_one(tmp_path):
    steps = FILL + [click("add"), type_("at:1", "Keyboard row"), click("add"), type_("ad:2", "no title, so it is not sent"),
                    click("add"), type_("at:3", "Gone"), click("rm", key=3), click("review")]
    out = run({"steps": steps, "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    body = drafts_posts(out)[0]["body"]
    assert body["add"] == ["Keyboard row"]
    assert [n for n in body["part_notes"] if n[0] == "Keyboard row"] == []


def test_a_first_version_sends_the_idea_name_and_only_added_parts(tmp_path):
    steps = [type_("name", "Clipboard"), type_("sentence", "An app saves everything you copy"),
             type_("product", "An app saves your copies."), click("add"), type_("at:1", "Background saver"), type_("ad:1", "Pick a copy"),
             click("review")]
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason="", part_notes=[], drop_reasons=[],
                   adds=["choice-jonathan-c1|version-jonathan-bbbb2222|Background saver"])
    text, posts = drafted(st, first=True)
    out = run({"answers": answers(first=True), "steps": steps, "posts": posts}, tmp_path)
    assert drafts_posts(out)[0]["body"] == {
        "sentence": "An app saves everything you copy", "reason": "", "idea_title": "Clipboard", "add": ["Background saver"],
        "part_notes": [["Background saver", "Pick a copy"]], "product": "An app saves your copies."}
    assert "/api/drafts/" + st["version"] + "/preview" not in paths(out)   # nothing to compare
    assert "You are about to confirm" in out["screen"] and "On confirming" not in out["screen"]


def test_a_first_version_step_has_no_keep_or_drop_list_and_asks_for_a_name(tmp_path):
    out = run({"answers": answers(first=True), "steps": []}, tmp_path)
    s = out["screen"]
    assert 'data-f="name"' in s and "Add a part" in s and "Keep" not in s and "What should change<span" not in s
    assert "What it is" in s and 'placeholder="Say the change in one sentence"' in s


def test_the_crumb_and_side_bar_follow_tabs_seven(tmp_path):
    off = run({"steps": []}, tmp_path)
    assert 'data-go="#/notes">Notes</span>' in off["tb"] and re.search(r'class="ni act" data-go="#/notes"', off["sb"])
    a = answers()
    a["/api/switches"] = {"tabs_seven": True}
    on = run({"steps": [], "answers": a}, tmp_path)
    assert 'data-go="#/product">Product</span>' in on["tb"] and "Notes" not in on["tb"] and "New change" in on["tb"]
    assert re.search(r'class="ni act" data-go="#/product"', on["sb"])


def test_step_one_is_drawn_from_the_data(tmp_path):
    out = run({"steps": [click("drop", id="choice-bgs"), click("add"), type_("at:1", "Keyboard row"), {"nw": "keep", "id": "none", "snap": True}]}, tmp_path)
    s = out["steps"][-1]["screen"]
    assert "What Clipboard becomes" in s and 'placeholder="Say why"' in s and '<span class="tag">Draft</span>' in s
    assert "Background saver" in s and "dropped with Background saver" in s and "Why it goes" in s
    assert "Kept: Account sign-in, Laptop link, Pins" in s
    assert "2 dropped, 1 new, 3 kept" in s and "Confirming as" in s and "Jonathan" in s and "Review and confirm" in s
    assert "What you gave it" not in s and "Accept all" not in s
    assert out["tb"].count("Discard") == 1 and 'data-go="#/notes"' in out["tb"]
    assert 'data-nw="drop" data-id="choice-bgs"' in s


def test_the_old_product_text_is_struck_through_only_once_it_is_edited(tmp_path):
    out = run({"steps": [{"nw": "none", "snap": True}, type_("product", "New words"), {"nw": "none", "snap": True}]}, tmp_path)
    before, after = out["steps"][0]["screen"], out["steps"][1]["screen"]
    assert '<div class="was">' not in before and '<div class="was">' in after
    assert PRODUCT in before and "New words" in after


def test_signing_as_is_left_out_when_the_server_has_no_person(tmp_path):
    out = run({"answers": answers(person=None), "steps": []}, tmp_path)
    assert "Confirming as" not in out["screen"]


# ---- 2. a refusal, and the move to step 2 ----

def test_a_422_refusal_stays_on_step_one_with_the_servers_reason_in_the_foot(tmp_path):
    reason = "every top-level part of the replaced version must be kept or dropped"
    out = run({"steps": FILL + [click("review")], "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": reason}}}}, tmp_path)
    assert reason in out["screen"] and "nw-warn" in out["screen"] and "You are about to confirm" not in out["screen"]
    assert paths(out) == ["/api/drafts"]


@pytest.mark.parametrize("status", [400, 503])
def test_other_refusals_show_their_reason(tmp_path, status):
    out = run({"steps": FILL + [click("review")], "posts": {"/api/drafts": {"status": status, "body": {"ok": False, "reason": "plain words " + str(status)}}}}, tmp_path)
    assert "plain words " + str(status) in out["screen"]


def test_a_preview_refusal_stays_on_step_one(tmp_path):
    text, posts = drafted(statement())
    posts["/api/drafts/" + statement()["version"] + "/preview"] = {"status": 503, "body": {"ok": False, "reason": "All-Nighter is not running"}}
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    assert "All-Nighter is not running" in out["screen"] and "You are about to confirm" not in out["screen"]


def test_an_empty_sentence_or_reason_is_not_sent(tmp_path):
    out = run({"steps": [type_("reason", "why"), click("review")]}, tmp_path)
    assert paths(out) == [] and "Say the change in one sentence" in out["screen"].split("nw-warn")[1]
    out = run({"steps": [type_("sentence", "x"), click("review")]}, tmp_path)
    assert paths(out) == [] and "nw-warn\">Say why" in out["screen"]


def test_step_two_shows_what_the_statement_holds_not_what_the_form_held(tmp_path):
    st = statement(sentence="Words only the server's statement has")
    text, posts = drafted(st)
    out = run({"steps": FILL + [click("review", snap=True)], "posts": posts}, tmp_path)
    s = out["screen"]
    assert "Words only the server&#39;s statement has" in s or "Words only the server's statement has" in s
    assert "You paste earlier copies from the keyboard</div>" not in s    # the form's sentence is not shown
    assert paths(out) == ["/api/drafts", "/api/drafts/" + st["version"] + "/preview"]
    assert "You are about to confirm" in s
    # the summary row: dropped (with what is nested under it), new, kept
    assert '<span class="k red">Dropped</span><span class="nw-cut" title="Background saver">Background saver,</span> <span class="nw-cut" title="Copy alerts">' in s
    assert '<span class="k acc">New</span><span class="nw-cut" title="Keyboard row">Keyboard row</span>' in s and "3 kept" in s
    assert '<span class="t3">Why</span><span>Nobody opens a clipboard app in the middle of typing' in s   # the signed reason, read from the statement
    assert "Clipboard becomes: " in s and "one tap away while you type, on your phone and your laptop." in s
    assert "Confirmed changes can’t be edited, only replaced." in s and "Confirm as Jonathan" in s and "See what it reaches" not in s
    assert out["tb"].count("Discard") == 0


def test_step_two_groups_the_preview_and_names_who_sees_why(tmp_path):
    text, posts = drafted(statement())
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert "Will stop<span class=\"n\">2</span>" in s and "Will be warned<span class=\"n\">1</span>" in s and "Will carry on<span class=\"n\">1</span>" in s
    assert "emma-claude" in s and "matthew-codex-1" in s
    assert '<b>jonathan-opencode</b><span class="o">yours</span>' in s
    assert "Emma and Matthew see why on their laptops." in s and "A stopped helper pauses. Nothing is deleted." in s


def test_the_see_why_half_is_left_out_when_a_stopped_helper_has_no_owner(tmp_path):
    preview = {"agents": [{"id": "h-emma", "name": "emma-claude", "answer": "stop"}, {"id": "h-none", "name": "loose-helper", "answer": "stop"}]}
    text, posts = drafted(statement(), preview=preview)
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert "A stopped helper pauses. Nothing is deleted.</div>" in s and "see why" not in s and "sees why" not in s


def test_step_two_note_rows_show_only_descriptions_that_differ_and_the_drop_reasons(tmp_path):
    text, posts = drafted(statement())
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert s.count('<span class="tag">Note</span>') == 2
    assert "Keyboard row: Tap a copy to paste it" in s and "Laptop link: Laptop link follows your copies by device name" in s
    assert s.index("Laptop link: ") < s.index("Keyboard row: ")      # the parts list's order: existing parts, then new ones
    assert "Pinned copies stay at the top" not in s               # unchanged from the current version
    assert '<span class="tag nw-cut" title="Background saver">Background saver</span><span class="s12 t2">Nobody opens a saver' in s


def test_step_two_for_a_first_version_has_no_on_signing(tmp_path):
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason="", drop_reasons=[], part_notes=["choice-jonathan-t1|Tap to paste"])
    text, posts = drafted(st, first=True)
    out = run({"answers": answers(first=True), "steps": [type_("name", "Clipboard"), type_("sentence", "x"), click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert "On confirming" not in s and "Clipboard becomes: " in s and s.count('<span class="tag">Note</span>') == 1
    assert "kept" not in s.split("You are about to confirm")[1].split("np-f")[0]


def test_back_returns_to_step_one_with_the_form_as_it_was_and_esc_does_the_same(tmp_path):
    text, posts = drafted(statement())
    out = run({"steps": FILL + [click("review"), {"nw": "back", "snap": True}, click("review"), {"key_": "Escape", "snap": True}], "posts": posts}, tmp_path)
    for snap in out["steps"]:
        assert "You paste earlier copies from the keyboard" in snap["screen"] and "Review and confirm" in snap["screen"]
        assert "You are about to confirm" not in snap["screen"] and snap["hash"] == "#/new"


def test_keys_command_return_reviews_and_esc_discards(tmp_path):
    text, posts = drafted(statement())
    out = run({"steps": FILL + [{"key_": "Enter", "meta": True}], "posts": posts}, tmp_path)
    assert "/api/drafts" in paths(out) and "You are about to confirm" in out["screen"]
    out = run({"steps": [{"key_": "Escape"}]}, tmp_path)
    assert out["hash"] == "#/product"
    out = run({"steps": [{"key_": "Escape"}], "history": True}, tmp_path)
    assert "history.back" in paths(out)


# ---- 3. signing ----

def signing_spec(st, **kw):
    text, posts = drafted(st)
    chal = kw.pop("challenge", challenge_of(text))
    posts["/api/drafts/" + st["version"] + "/challenge"] = kw.pop("challenge_reply", {"status": 200, "body": {
        "ok": True, "id": st["version"], "statement": text, "challenge": chal, "credential": b64u(b"\x0a\x0b\x0c"), "origin": "http://localhost:8770", "person": "jonathan"}})
    if "sign_reply" in kw:
        posts["/api/drafts/" + st["version"] + "/sign"] = kw.pop("sign_reply")
    else:
        posts["/api/drafts/" + st["version"] + "/sign"] = {"status": 200, "body": {"ok": True, "outcome": "accepted", "id": st["version"]}}
    return text, {"steps": FILL + [click("review"), click("sign")], "posts": posts, **kw}


def test_signing_hashes_the_exact_text_and_sends_the_assertion_and_goes_to_the_graph(tmp_path):
    st = statement()
    text, spec = signing_spec(st)
    out = run(spec, tmp_path)
    v = st["version"]
    assert paths(out) == ["/api/drafts", f"/api/drafts/{v}/preview", f"/api/drafts/{v}/challenge", f"/api/drafts/{v}/sign"]
    assert out["posted"][3]["body"] == {"statement": text, "assertion": {
        "authenticator_data": b64u(bytes([1, 2, 3])), "client_data_json": b64u(bytes([4, 5, 6])), "signature": b64u(bytes([7, 8, 9]))}}
    assert out["credCalls"] == [{"kind": "get", "rpId": "localhost", "uv": "required", "challenge": challenge_of(text),
                                 "allow": [{"type": "public-key", "id": b64u(b"\x0a\x0b\x0c")}]}]
    assert out["hash"] == "#/graph"


def test_a_challenge_that_is_not_the_hash_of_the_text_is_refused_before_the_passkey(tmp_path):
    text, spec = signing_spec(statement(), challenge=b64u(b"\x00" * 32))
    out = run(spec, tmp_path)
    assert out["credCalls"] == [] and not any(p["path"].endswith("/sign") for p in out["posted"])
    assert "Not confirmed: the statement does not match its fingerprint." in out["screen"] and out["hash"] == "#/new"


def test_a_409_from_the_gatekeeper_shows_its_headline_and_reason_and_stays(tmp_path):
    text, spec = signing_spec(statement(), sign_reply={"status": 409, "body": {
        "ok": False, "outcome": "refused", "headline": "the passkey signature does not match this change", "reason": "the challenge differs"}})
    out = run(spec, tmp_path)
    assert "the passkey signature does not match this change: the challenge differs" in out["screen"]
    assert "nw-warn" in out["screen"] and out["hash"] == "#/new" and "You are about to confirm" in out["screen"]


def test_a_503_from_the_server_shows_its_reason(tmp_path):
    text, spec = signing_spec(statement(), sign_reply={"status": 503, "body": {"ok": False, "reason": "All-Nighter is not running"}})
    out = run(spec, tmp_path)
    assert "All-Nighter is not running" in out["screen"] and out["hash"] == "#/new"


def test_a_cancelled_passkey_prompt_is_a_plain_line(tmp_path):
    text, spec = signing_spec(statement(), getFails="NotAllowedError")
    out = run(spec, tmp_path)
    assert "Not confirmed: the passkey was not used." in out["screen"] and out["hash"] == "#/new"
    assert not any(p["path"].endswith("/sign") for p in out["posted"])


def test_the_sign_key_is_command_shift_return(tmp_path):
    st = statement()
    text, spec = signing_spec(st)
    spec["steps"] = FILL + [click("review"), {"key_": "Enter", "meta": True}, {"key_": "Enter", "meta": True, "shift": True}]
    out = run(spec, tmp_path)
    assert out["hash"] == "#/graph" and paths(out)[-1].endswith("/sign")


def test_the_passkey_link_is_always_there_and_the_panel_opens_with_a_refusal_for_no_slip(tmp_path):
    st = statement()
    refusal = {"status": 409, "body": {"ok": False, "reason": "jonathan has no owner-signed person slip with a passkey on this copy yet, so nothing can be confirmed"}}
    text, spec = signing_spec(st, challenge_reply=refusal)
    out = run(spec, tmp_path)
    s = out["screen"]
    assert "no owner-signed person slip" in s and 'class="box nw-pk"' in s and 'data-nw="pk-make"' in s
    assert 'data-nw="pk-open">Make a passkey for this laptop' in s
    # always there: also with the first sign not tried
    text, spec = signing_spec(st)
    spec["steps"] = FILL + [click("review", snap=True)]
    assert 'data-nw="pk-open">Make a passkey for this laptop' in run(spec, tmp_path)["screen"]


def test_the_passkey_link_is_left_out_with_no_person(tmp_path):
    st = statement()
    text, spec = signing_spec(st)
    spec["answers"] = answers(person=None)
    spec["steps"] = [type_("sentence", "x"), type_("reason", "y"), click("review")]
    s = run(spec, tmp_path)["screen"]
    assert "You are about to confirm" not in s or "Make a passkey for this laptop" not in s


def test_making_a_passkey_posts_the_admission_and_shows_the_fingerprint_and_the_commands(tmp_path):
    st = statement()
    commands = ["python -m gatekeeper person-slip /t/jonathan jonathan --from /t/jonathan/admission/jonathan-x.json /t/x.slip.toml",
                "python -m gatekeeper slip-sign /t/x.slip.toml --kinds /t/kinds.toml",
                "python -m gatekeeper slip-install /t/jonathan /t/x.slip.toml  (on every copy)"]
    text, spec = signing_spec(st)
    spec["posts"]["/api/admission"] = {"status": 200, "body": {"ok": True, "name": "jonathan", "fingerprint": MADE_FP, "request_file": "/t/r.json",
                                                              "owner_commands": commands, "note": "n"}}
    spec["steps"] = FILL + [click("review"), click("pk-open"), click("pk-make")]
    out = run(spec, tmp_path)
    adm = [p for p in out["posted"] if p["path"] == "/api/admission"][0]["body"]
    assert adm == {"name": "jonathan", "passkey": b64u(bytes([20, 21, 22, 23])), "credential": b64u(bytes([10, 11, 12])), "origin": "http://localhost:8770"}
    assert out["credCalls"] == [{"kind": "create", "rp": "localhost", "uv": "required", "alg": [-7], "user": "jonathan", "attestation": "none"}]
    s = out["screen"]
    assert f"Fingerprint: <b>{MADE_FP}</b>" in s
    for c in commands:
        assert f'<div class="nw-code">{c}</div>' in s
    assert "The owner runs the first command once on this laptop, the second once where the owner key is, and the third on every laptop, then restarts All-Nighter on each; then you can confirm." in s


def test_an_admission_refusal_is_shown_in_the_panel(tmp_path):
    text, spec = signing_spec(statement())
    spec["posts"]["/api/admission"] = {"status": 400, "body": {"ok": False, "reason": "the key is not P-256"}}
    spec["steps"] = FILL + [click("review"), click("pk-open"), click("pk-make")]
    assert "the key is not P-256" in run(spec, tmp_path)["screen"]


def test_the_screen_registers_built_with_the_notes_row_lit(tmp_path):
    out = run({"steps": []}, tmp_path)
    assert 'class="ni act" data-go="#/notes"' in out["sb"] and out["screen"] != ""


def test_the_shared_harness_drives_the_screen_with_its_click_and_input_steps():
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from test_pageserver import run_app
    reason = "the harness answer"
    out = run_app({"hash": "#/new", "person": "jonathan",
                   "answers": {"/api/drafts": {"$status": 422, "$body": {"ok": False, "reason": reason}}},
                   "steps": [{"input": {"attrs": {"data-f": "sentence"}, "value": "A change"}},
                             {"input": {"attrs": {"data-f": "reason"}, "value": "A reason"}},
                             {"click": {"attrs": {"data-nw": "review"}}}]}, "screen-new.js")
    sent = [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/drafts"]
    assert [(b["sentence"], b["reason"], b["replaces"]) for b in sent] == [("A change", "A reason", "version-laptop-q7x2k9ab")]
    assert reason in out["screen"] and "nw-warn" in out["screen"]


def test_parts_stay_in_the_list_when_the_graph_holds_the_links_of_three_versions(tmp_path):
    a = answers()
    g = a["/api/graph?version=" + VER]
    # links of two older versions, one sorting before and one after the current id, listed before and after the current links
    g["links"] = ([{"from": "choice-acct", "to": "version-aaa-old", "link": "PART_OF"},
                   {"from": "choice-alert", "to": "version-zzz-old", "link": "PART_OF"}] + g["links"] +
                  [{"from": "choice-bgs", "to": "version-zzz-old", "link": "PART_OF"},
                   {"from": "choice-link", "to": "version-aaa-old", "link": "PART_OF"},
                   {"from": "choice-pins", "to": "version-aaa-old", "link": "PART_OF"}])
    steps = FILL + [click("review")]
    out = run({"answers": a, "steps": [click("drop", id="choice-bgs", snap=True)] + steps[:-1] + [{"nw": "none", "snap": True}],
               "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    s = out["steps"][-1]["screen"]
    for pid in ("choice-bgs", "choice-acct", "choice-link", "choice-pins"):
        assert f'data-nw="drop" data-id="{pid}"' in s
    assert 'data-id="choice-alert"' not in s and "dropped with Background saver" in s    # nested, not top-level
    assert s.index("Background saver") < s.index("Copy alerts") < s.index("Why it goes")  # the reason row after the children


def test_a_nested_kept_part_carries_its_description(tmp_path):
    a = answers()
    ch = a["/api/changes"]["changes"][0]
    ch["part_notes"] = NOTES + [{"part": "choice-alert", "name": "Copy alerts", "text": "See an alert for a copy"}]
    out = run({"answers": a, "steps": FILL + [click("review")], "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    body = drafts_posts(out)[0]["body"]
    assert ["choice-alert", "See an alert for a copy"] in body["part_notes"]
    # dropped with its parent, it carries nothing
    out = run({"answers": a, "steps": FILL + [click("drop", id="choice-bgs"), click("review")], "posts": {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}}, tmp_path)
    assert all(n[0] != "choice-alert" for n in drafts_posts(out)[0]["body"]["part_notes"])


def test_a_challenge_whose_statement_is_not_the_one_shown_is_refused(tmp_path):
    st = statement()
    text, spec = signing_spec(st, challenge_reply={"status": 200, "body": {
        "ok": True, "id": st["version"], "statement": canon(statement(sentence="Another")), "challenge": "x", "credential": "AA", "origin": "o"}})
    out = run(spec, tmp_path)
    assert "Not confirmed: the server’s statement is not the one shown." in out["screen"]
    assert out["credCalls"] == [] and not any(p["path"].endswith("/sign") for p in out["posted"])


def test_step_two_shows_a_first_versions_name_and_every_signed_fact(tmp_path):
    long = "A" * 80
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason="the first plan", drop_reasons=[],
                   adds=["choice-jonathan-c1|version-jonathan-bbbb2222|" + long], part_notes=["choice-jonathan-c1|Pick a copy"])
    text, posts = drafted(st, first=True)
    out = run({"answers": answers(first=True), "steps": [type_("name", "Clipboard"), type_("sentence", "x"), click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert '<span class="t3">Name</span><span>Clipboard' in s and '<span class="t3">Why</span><span>the first plan' in s
    assert f'title="{long}"' in s and f"{long}: Pick a copy" in s


def test_a_drop_reason_with_the_teams_words_shows_them(tmp_path):
    text, posts = drafted(statement(drop_reasons=["choice-bgs|Nobody opens a saver|by device name"]))
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    assert "Nobody opens a saver The team said: by device name" in out["screen"]


def test_a_kept_part_whose_description_the_statement_drops_gets_a_row(tmp_path):
    # Laptop link and Pins had descriptions; the statement carries only Pins'
    text, posts = drafted(statement(part_notes=["choice-pins|Pinned copies stay at the top"]))
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert "Laptop link: no description" in s and "Pins: no description" not in s
    # a dropped part is not "kept", so no row for it
    text, posts = drafted(statement(goes=["choice-link"], stays=["choice-bgs", "choice-pins", "choice-acct"], part_notes=["choice-pins|Pinned copies stay at the top"],
                                    drop_reasons=[]))
    assert "Laptop link: no description" not in run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)["screen"]


def test_the_passkey_panel_does_not_shrink_inside_the_scrolling_column():
    css = (APP / "screen-new.css").read_text(encoding="utf-8")
    assert ".nw-r>*{flex-shrink:0}" in css


# ---- the passkey panel on step 1 (GET /api/passkey, polled while the screen is open) ----

FP = "ab12 cd34 ef56 7890"
HARNESS_VER = "version-laptop-q7x2k9ab"


def pk_app(states, steps=(), person="jonathan", **extra):
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from test_pageserver import run_app
    spec = {"hash": "#/new", "person": person, "answers": {"/api/passkey": states}, "steps": list(steps)}
    spec["answers"].update(extra)
    return run_app(spec, "screen-new.js")


def waiting(fp=FP, **kw):
    return {"ok": True, "person": "jonathan", "state": "waiting", "fingerprint": fp, "slip_origin": None, **kw}


NONE = {"ok": True, "person": "jonathan", "state": "none", "fingerprint": None, "slip_origin": None}
ADMITTED = {"ok": True, "person": "jonathan", "state": "admitted", "fingerprint": FP, "slip_origin": None}
TICK = {"fire": 2000}


def test_the_panel_is_the_first_thing_on_step_one_when_there_is_no_passkey_and_the_form_stays_below_it():
    s = pk_app([NONE])["screen"]
    assert 'class="nw-pk nw-pk1"' in s and 'data-nw="pk-make">Make a passkey' in s
    assert "Changes on this laptop are confirmed with your passkey. You unlock it with your fingerprint, device password or PIN." in s
    assert "Waiting to be admitted" not in s
    assert s.index('data-f="sentence"') < s.index('data-f="reason"') < s.index('<aside class="nw-side">') < s.index("nw-pk1")   # the prompt is the right column's first block
    assert s.index('class="np-h hd">New change') < s.index("nw-pk1")


def test_waiting_after_a_reload_shows_no_fingerprint_as_the_persons_and_offers_a_new_passkey():
    s = pk_app([waiting()])["screen"]
    assert FP not in s and "nw-fp" not in s and "Waiting to be admitted." not in s
    assert "This page cannot show which key is yours" in s and 'data-nw="pk-make">Make a passkey' in s
    assert 'data-f="sentence"' in s   # the first version can still be written


def made_waiting(*polls, **kw):
    """The page makes its passkey (the driver's stand-in), then each poll answers in turn."""
    return {"answers": {**answers(), "/api/passkey": NONE}, "answerLists": {"/api/passkey": [NONE, *polls]},
            "posts": {"/api/admission": {"status": 200, "body": {"ok": True, "name": "jonathan", "fingerprint": MADE_FP, "request_file": "r",
                                                                  "owner_commands": ["cmd-one"], "note": "n"}}}, **kw}


def test_after_the_page_makes_its_key_it_shows_the_fingerprint_it_worked_out_from_that_key_and_both_ways_of_being_admitted(tmp_path):
    spec = made_waiting(waiting(MADE_FP), steps=[click("pk-make"), {"tick": True}])
    s = run(spec, tmp_path)["screen"]
    assert f'<div class="nw-fp">{MADE_FP}</div>' in s and "Waiting to be admitted." in s and "Another request" not in s
    start, team = s.index("If you started the kit with the start command"), s.index("On a team, the owner admits you with three commands.")
    assert "asks you to compare it with the one above" in s and start < team and 'data-nw="pk-make"' not in s
    # the fingerprint and "compare it with your terminal" come before everything else the panel says
    assert s.index("nw-fp") < start < s.index("Changes on this laptop are confirmed with your passkey")
    assert s.index("Your passkey’s fingerprint") < s.index("Changes on this laptop are confirmed with your passkey")
    # the team sentence is one line, folded: a closed disclosure the person opens
    assert '<details class="nw-team"><summary data-nw="team-toggle">On a team, the owner admits you with three commands.</summary>' in s
    assert "<details class=\"nw-team\" open>" not in s
    s = run({**spec, "steps": [*spec["steps"], click("team-toggle")]}, tmp_path)["screen"]
    assert '<details class="nw-team" open>' in s and '<div class="nw-code">cmd-one</div>' in s
    s = run({**spec, "steps": [*spec["steps"], click("team-toggle"), click("team-toggle")]}, tmp_path)["screen"]
    assert '<details class="nw-team">' in s


def test_a_newer_request_after_the_page_made_its_key_does_not_replace_the_pages_fingerprint_and_is_called_out(tmp_path):
    other = "dead beef 0123 4567"
    spec = made_waiting(waiting(MADE_FP), waiting(other), steps=[click("pk-make"), {"tick": True}, {"tick": True}])
    s = run(spec, tmp_path)["screen"]
    assert f'<div class="nw-fp">{MADE_FP}</div>' in s and f'<div class="nw-fp">{other}</div>' not in s
    assert f"Another request for Jonathan arrived, with the fingerprint <b>{other}</b>" in s
    assert "Do not answer yes to it on the terminal" in s and "Waiting to be admitted." not in s


def test_a_reload_after_making_a_key_shows_no_fingerprint_until_the_person_makes_one_again(tmp_path):
    spec = made_waiting(waiting(MADE_FP), steps=[click("pk-make"), {"tick": True}, {"hash": "#/graph"}, {"hash": "#/new"}, {"tick": True}])
    s = run(spec, tmp_path)["screen"]
    assert "nw-fp" not in s and "This page cannot show which key is yours" in s and 'data-nw="pk-make">Make a passkey' in s


def test_the_panel_is_gone_when_admitted_and_nothing_about_a_passkey_shows_on_step_one():
    s = pk_app([ADMITTED])["screen"]
    assert "nw-pk" not in s and "passkey" not in s.lower() and "Admitted" not in s and 'data-f="sentence"' in s


def test_it_polls_every_two_seconds_says_admitted_in_one_line_and_stops_when_the_screen_is_left():
    out = pk_app([waiting(), waiting(), ADMITTED], [{}, TICK, TICK, TICK])
    first, second, third = out["steps"][0]["screen"], out["steps"][1]["screen"], out["steps"][2]["screen"]
    assert "nw-pk1" in first and "nw-pk1" in second and "nw-pk1" not in third
    assert third.count("Your passkey is admitted. Write the change below and confirm it.") == 1 and 'data-f="sentence"' in third
    asked = out["fetched"].count("/api/passkey")
    assert asked == 4 and "nw-pk1" not in out["screen"]
    left = pk_app([waiting(), ADMITTED], [{}, {"hash": "#/graph"}, TICK, TICK, TICK])
    assert left["fetched"].count("/api/passkey") == 1


def test_a_person_who_was_admitted_when_the_screen_opened_sees_no_line_about_it():
    s = pk_app([ADMITTED], [{}, TICK])["screen"]
    assert "is admitted" not in s


def test_nothing_shows_with_no_person_or_before_the_first_answer():
    no_person = pk_app([NONE], [{}, TICK, TICK], person=None)
    assert "nw-pk1" not in no_person["screen"] and "/api/passkey" not in no_person["fetched"]   # no person: the 503 is never asked for
    assert "nw-pk1" not in pk_app([{"$status": 503, "$body": {"ok": False, "reason": "no person"}}])["screen"]


def test_a_slip_for_another_page_is_said_plainly_and_a_new_passkey_can_be_made():
    s = pk_app([{**NONE, "slip_origin": "http://localhost:9999"}])["screen"]
    assert "was made for a different address than the one this page is opened from, so it cannot confirm changes here" in s and 'data-nw="pk-make"' in s
    assert "localhost" not in s and "9999" not in s   # the address is never on screen


def test_the_fingerprint_and_the_name_are_text_never_markup_and_the_origin_is_not_shown(tmp_path):
    evil = '<img src=x onerror=alert(1)>'
    spec = made_waiting(waiting(evil), steps=[click("pk-make"), {"tick": True}])
    s = run(spec, tmp_path)["screen"]
    assert evil not in s and "&lt;img src=x onerror=alert(1)&gt;" in s
    s = pk_app([{**NONE, "person": "ma<i>ya", "slip_origin": "http://x/<b>"}], person="ma<i>ya")["screen"]
    assert "<b>" not in s and "http://x/" not in s


def test_step_two_keeps_its_own_passkey_link_when_admitted_and_never_the_first_panel(tmp_path):
    st = statement()
    text, spec = signing_spec(st)
    spec["answers"] = {**answers(), "/api/passkey": ADMITTED}
    spec["steps"] = FILL + [click("review", snap=True)]
    s = run(spec, tmp_path)["screen"]
    assert 'data-nw="pk-open">Make a passkey for this laptop' in s and "nw-pk1" not in s
    spec["answers"] = {**answers(), "/api/passkey": waiting()}
    s = run(spec, tmp_path)["screen"]
    assert 'data-nw="pk-open">Make a passkey for this laptop' in s and "nw-pk1" not in s


def test_making_a_passkey_from_step_one_posts_the_same_admission_and_then_waits_with_the_commands_under_the_team_sentence(tmp_path):
    commands = ["python -m gatekeeper person-slip /t/jonathan jonathan --from /t/r.json /t/x.slip.toml",
                "python -m gatekeeper slip-sign /t/x.slip.toml --kinds /t/kinds.toml",
                "python -m gatekeeper slip-install /t/jonathan /t/x.slip.toml  (on every copy)"]
    spec = {"answers": {**answers(), "/api/passkey": NONE}, "steps": [click("pk-make")],
            "posts": {"/api/admission": {"status": 200, "body": {"ok": True, "name": "jonathan", "fingerprint": MADE_FP, "request_file": "/t/r.json",
                                                                  "owner_commands": commands, "note": "n"}}}}
    out = run(spec, tmp_path)
    adm = [p for p in out["posted"] if p["path"] == "/api/admission"]
    assert [p["body"] for p in adm] == [{"name": "jonathan", "passkey": b64u(bytes([20, 21, 22, 23])), "credential": b64u(bytes([10, 11, 12])),
                                         "origin": "http://localhost:8770"}]
    s = out["screen"]
    assert f'<div class="nw-fp">{MADE_FP}</div>' in s and "Waiting to be admitted." in s and 'data-nw="pk-make"' not in s
    assert '<details class="nw-team"><summary' in s   # folded away (closed) until the person opens it
    s = run({**spec, "steps": [click("pk-make"), click("team-toggle")]}, tmp_path)["screen"]
    team = s.index("On a team, the owner admits you with three commands.")
    assert all(s.index(f'<div class="nw-code">{c}</div>') > team for c in commands)
    assert paths(out) == ["/api/admission"]   # the page signs and installs nothing
    # an admission refusal shows in the panel and the panel stays
    spec["posts"]["/api/admission"] = {"status": 422, "body": {"ok": False, "reason": "the passkey must be made on this page"}}
    s = run(spec, tmp_path)["screen"]
    assert "the passkey must be made on this page" in s and 'data-nw="pk-make"' in s


def test_a_refused_first_sign_still_opens_step_twos_own_panel_after_a_passkey_was_made_on_step_one(tmp_path):
    st = statement()
    refusal = {"status": 409, "body": {"ok": False, "reason": "jonathan has no owner-signed person slip with a passkey on this copy yet, so nothing can be confirmed"}}
    text, spec = signing_spec(st, challenge_reply=refusal)
    spec["answers"] = {**answers(), "/api/passkey": NONE}
    spec["posts"]["/api/admission"] = {"status": 200, "body": {"ok": True, "name": "jonathan", "fingerprint": MADE_FP, "request_file": "r", "owner_commands": [], "note": "n"}}
    spec["steps"] = [click("pk-make")] + FILL + [click("review"), click("sign")]
    s = run(spec, tmp_path)["screen"]
    assert 'class="box nw-pk"' in s and "no owner-signed person slip" in s


# ---- the needs control (step 1) and the cut's breaks (step 2) ----

def sent(out):
    return drafts_posts(out)[0]["body"]


def refused():
    return {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}


def test_a_need_between_kept_parts_is_sent_by_part_ids(tmp_path):
    steps = FILL + [click("need-open", id="p:choice-link"), click("need", id="p:choice-link", to="p:choice-acct"),
                    click("need", id="p:choice-link", to="p:choice-pins"), click("review")]
    out = run({"steps": steps, "posts": refused()}, tmp_path)
    assert sent(out)["needs"] == [["choice-link", "choice-acct"], ["choice-link", "choice-pins"]]


def test_a_need_that_involves_a_new_part_is_sent_by_the_new_parts_title_at_either_end(tmp_path):
    steps = FILL + [click("add"), type_("at:1", "Keyboard row"), click("add"), type_("at:2", "Device names"),
                    click("need", id="n:1", to="p:choice-link"), click("need", id="p:choice-pins", to="n:1"),
                    click("need", id="n:1", to="n:2"), click("review")]
    out = run({"steps": steps, "posts": refused()}, tmp_path)
    assert sent(out)["needs"] == [["Keyboard row", "choice-link"], ["choice-pins", "Keyboard row"], ["Keyboard row", "Device names"]]


def test_no_needs_key_when_none_is_chosen_and_choosing_twice_takes_it_back(tmp_path):
    steps = FILL + [click("need", id="p:choice-link", to="p:choice-acct"), click("need", id="p:choice-link", to="p:choice-acct"), click("review")]
    out = run({"steps": steps, "posts": refused()}, tmp_path)
    assert "needs" not in sent(out)


def test_a_need_on_a_part_that_is_then_dropped_or_removed_is_not_sent(tmp_path):
    steps = FILL + [click("add"), type_("at:1", "Keyboard row"),
                    click("need", id="p:choice-link", to="p:choice-acct"), click("need", id="p:choice-pins", to="n:1"),
                    click("need", id="n:1", to="p:choice-link"),
                    click("drop", id="choice-acct"), click("rm", key=1), click("review")]
    out = run({"steps": steps, "posts": refused()}, tmp_path)
    assert "needs" not in sent(out)
    # and it comes back, as chosen, when the part is kept again
    out = run({"steps": FILL + [click("need", id="p:choice-link", to="p:choice-acct"), click("drop", id="choice-acct"),
                                 click("keep", id="choice-acct"), click("review")], "posts": refused()}, tmp_path)
    assert sent(out)["needs"] == [["choice-link", "choice-acct"]]


def test_a_need_that_names_a_part_by_its_title_follows_the_title_as_it_is_typed(tmp_path):
    steps = FILL + [click("add"), type_("at:1", "Tex"), click("need", id="n:1", to="p:choice-link"), type_("at:1", "Keyboard row"), click("review")]
    out = run({"steps": steps, "posts": refused()}, tmp_path)
    assert sent(out)["needs"] == [["Keyboard row", "choice-link"]]


def test_the_picker_never_offers_a_dropped_part_a_part_nested_under_one_or_the_part_itself(tmp_path):
    steps = FILL + [click("drop", id="choice-bgs"), click("need-open", id="p:choice-link"), {"nw": "none", "snap": True}]
    out = run({"steps": steps}, tmp_path)
    s = out["steps"][-1]["screen"]
    picker = s.split('data-nw="need" data-id="p:choice-link"')
    offered = [c.split('data-to="')[1].split('"')[0] for c in picker[1:]]
    assert offered == ["p:choice-acct", "p:choice-pins"]   # the parts list's order
    assert "p:choice-bgs" not in s.split("nw-need")[1] and "p:choice-alert" not in s.split("nw-need")[1]
    # a dropped part and what is nested under it carry no control of their own
    assert 'data-nw="need-open" data-id="p:choice-bgs"' not in s and 'data-nw="need-open" data-id="p:choice-alert"' not in s
    assert 'data-nw="need-open" data-id="p:choice-link"' in s


def test_a_new_part_is_offered_once_it_has_a_title_and_can_be_picked(tmp_path):
    steps = FILL + [click("add"), click("need-open", id="p:choice-link"), {"nw": "none", "snap": True},
                    type_("at:1", "Keyboard row"), {"nw": "none", "snap": True}]
    out = run({"steps": steps}, tmp_path)
    assert 'data-to="n:1"' not in out["steps"][0]["screen"] and 'data-nw="need-open" data-id="n:1"' not in out["steps"][0]["screen"]
    after = out["steps"][1]["screen"]
    assert 'data-to="n:1"' in after and 'data-nw="need-open" data-id="n:1"' in after
    # a new part is not offered to itself
    out = run({"steps": [click("add"), type_("at:1", "Keyboard row"), click("need-open", id="n:1"), {"nw": "none", "snap": True}]}, tmp_path)
    assert 'data-to="n:1"' not in out["steps"][-1]["screen"]


def test_a_need_the_graph_already_holds_is_not_offered_again(tmp_path):
    a = answers()
    a["/api/graph?version=" + VER]["links"].append({"from": "choice-link", "to": "choice-acct", "link": "NEEDS"})
    out = run({"answers": a, "steps": [click("need-open", id="p:choice-link"), {"nw": "none", "snap": True}]}, tmp_path)
    s = out["steps"][-1]["screen"]
    assert 'data-id="p:choice-link" data-to="p:choice-acct"' not in s and 'data-id="p:choice-link" data-to="p:choice-pins"' in s
    # the other way round is a different need
    out = run({"answers": a, "steps": [click("need-open", id="p:choice-acct"), {"nw": "none", "snap": True}]}, tmp_path)
    assert 'data-id="p:choice-acct" data-to="p:choice-link"' in out["steps"][-1]["screen"]


def test_the_needs_button_shows_how_many_and_the_chosen_names_stay_in_a_line_when_the_picker_is_closed(tmp_path):
    steps = FILL + [click("need", id="p:choice-link", to="p:choice-acct"), click("need", id="p:choice-link", to="p:choice-pins"), {"nw": "none", "snap": True}]
    s = run({"steps": steps}, tmp_path)["steps"][-1]["screen"]
    assert 'data-nw="need-open" data-id="p:choice-link" title="Say which other part this one needs">Needs <span class="t3">2</span>' in s
    assert "Needs Account sign-in, Pins</span>" in s and 'data-nw="need"' not in s


def test_a_first_version_can_say_one_new_part_needs_another(tmp_path):
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason="", part_notes=[], drop_reasons=[],
                   adds=["choice-jonathan-c1|version-jonathan-bbbb2222|Background saver", "choice-jonathan-c2|version-jonathan-bbbb2222|Keyboard row"])
    text, posts = drafted(st, first=True)
    steps = [type_("name", "Clipboard"), type_("sentence", "x"), click("add"), type_("at:1", "Background saver"), click("add"), type_("at:2", "Keyboard row"),
             click("need", id="n:1", to="n:2"), click("review")]
    out = run({"answers": answers(first=True), "steps": steps, "posts": posts}, tmp_path)
    assert sent(out)["needs"] == [["Background saver", "Keyboard row"]]


def test_the_suggested_form_has_the_control_too_and_sends_needs(tmp_path):
    out = run({"hash": "#/new", "steps": FILL + [click("need", id="p:choice-link", to="p:choice-pins"), click("review")], "posts": refused()}, tmp_path)
    assert sent(out)["needs"] == [["choice-link", "choice-pins"]]


def test_a_need_is_a_row_on_step_two_read_from_the_statement(tmp_path):
    st = statement(needs=["choice-jonathan-t1|choice-link", "choice-pins|choice-acct"])
    text, posts = drafted(st)
    out = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)
    s = out["screen"]
    assert '<span class="tag">Needs</span><span class="s12 t2">Keyboard row needs Laptop link</span>' in s
    assert "Pins needs Account sign-in" in s


def reason(part, within=None, needed=None, via=(), cut=None, nested=False):
    def p(i):
        return {"id": i, "title": i.upper() if not i.startswith("T:") else i[2:]}
    return {"part": p(part), "within": p(within) if within else None, "needed": p(needed) if needed else None,
            "via": [p(v) for v in via], "culprit": p(needed or within or part),
            "cut_part": p(cut) if cut else None, "nested": nested, "version": None}


def step(n, text, **over):
    return {"number": n, "id": "step-%d" % n, "text": text, "parts": [], **over}


BREAKS = {
    "break": [
        step(1, "Save a copy", reasons=[reason("bgs", cut="bgs")]),
        step(2, "See an alert for a copy", reasons=[reason("alert", cut="bgs", nested=True)]),
        step(3, "See the history", reasons=[reason("pins", within="tile", cut="bgs", nested=True)]),
        step(4, "See a copy on the laptop", reasons=[reason("link", needed="acct", cut="acct")]),
        step(5, "Paste from the keyboard row", reasons=[reason("link", needed="bgs", via=("mid", "far"), cut="cal"),
                                       reason("link", within="inner", needed="acct", cut="bgs", nested=True)])],
    "run_again": [step(6, "Pick a copy", dropped=[{"part": {"id": "x", "title": "Copy picker"}, "how": "nested under a part",
                                                     "cut_part": {"id": "cal", "title": "BGS"}, "nested": True, "version": None}]),
                  step(7, "Pay", dropped=[{"part": {"id": "y", "title": "Card"}, "how": "needed",
                                           "cut_part": {"id": "y", "title": "Card"}, "nested": False, "version": None}])],
    "already_broken": [step(8, "Export the history")],
    "unaffected": 2, "cut": [], "queries": [], "reads": 5}


def with_breaks(breaks, inside=False):
    st = statement()
    text, posts = drafted(st)
    pv = "/api/drafts/" + st["version"] + "/preview"
    if inside:
        posts[pv]["body"]["preview"] = dict(PREVIEW, breaks=breaks)
    else:
        posts[pv]["body"]["breaks"] = breaks
    return posts


def screen2(breaks, tmp_path, inside=False):
    return run({"steps": FILL + [click("review")], "posts": with_breaks(breaks, inside)}, tmp_path)["screen"]


def test_the_review_lists_each_step_the_cut_breaks_with_why(tmp_path):
    s = screen2(BREAKS, tmp_path)
    assert 'This cut breaks<span class="n">5</span>' in s
    for n, text in [(1, "Save a copy"), (2, "See an alert for a copy"), (3, "See the history"), (4, "See a copy on the laptop"), (5, "Paste from the keyboard row")]:
        assert '<span class="tag">%d</span><span class="nw-bt">%s</span>' % (n, text) in s
    why = lambda t: '<div class="nw-bw">' + t + '</div>'
    assert why("\u201cBGS\u201d is dropped.") in s                                                           # the part itself
    assert why("\u201cALERT\u201d is dropped with \u201cBGS\u201d.") in s                                       # nested under a dropped part
    assert why("\u201cTILE\u201d (nested under the step\u2019s part \u201cPINS\u201d) is dropped with \u201cBGS\u201d.") in s
    assert why("\u201cLINK\u201d needs \u201cACCT\u201d, which is dropped.") in s                              # needs a dropped part
    assert why("\u201cLINK\u201d needs \u201cBGS\u201d, through \u201cMID\u201d, \u201cFAR\u201d, which is dropped.") in s
    assert "\u201cINNER\u201d (nested under the step\u2019s part \u201cLINK\u201d) needs \u201cACCT\u201d, which is dropped" in s
    # the steps come after the preview groups
    assert s.index("On confirming") < s.index("This cut breaks")


def test_steps_sent_back_to_run_again_are_separate_and_quieter(tmp_path):
    s = screen2(BREAKS, tmp_path)
    assert 'nw-quiet">It sends back to run it again<span class="n">2</span>' in s
    assert s.index("This cut breaks") < s.index("It sends back to run it again")
    again = s.split("It sends back to run it again")[1]
    assert '<span class="tag">6</span><span class="nw-bt">Pick a copy</span>' in again
    assert "\u201cCopy picker\u201d (nested under the step\u2019s part) is dropped with \u201cBGS\u201d." in again
    assert "\u201cCard\u201d (a part the step needs) is dropped." in again
    assert "Pick a copy" not in s.split("It sends back to run it again")[0]


def test_already_broken_steps_are_listed_apart_without_a_reason(tmp_path):
    s = screen2(BREAKS, tmp_path)
    tail = s.split('nw-quiet">Already broken<span class="n">1</span>')[1]
    assert '<span class="tag">8</span><span class="nw-bt">Export the history</span>' in tail
    assert "Export the history" not in s.split("Already broken")[0]
    s = screen2({"break": [], "run_again": [], "already_broken": []}, tmp_path)
    assert "No demo step is broken by this change." in s and "run it again" not in s and "Already broken" not in s


def test_with_no_demo_steps_nothing_about_steps_shows(tmp_path):
    for none in (None,):
        s = screen2(none, tmp_path)
        assert "This cut breaks" not in s and "run it again" not in s and "Already broken" not in s and "No demo step" not in s
        assert "On confirming" in s
    # an answer with no `breaks` at all (a server that does not send it) is the same
    st = statement()
    text, posts = drafted(st)
    s = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)["screen"]
    assert "This cut breaks" not in s


def test_a_note_beside_the_cut_is_one_quiet_line_with_or_without_the_breaks(tmp_path):
    for note, breaks in (("This cut could not be read against the demo steps: x.", None),
                         ("This cut was read against all 2 current versions of the idea.",
                          {"break": [], "run_again": [], "already_broken": []})):
        st = statement()
        text, posts = drafted(st)
        pv = posts["/api/drafts/" + st["version"] + "/preview"]["body"]
        pv["breaks"], pv["breaks_note"] = breaks, note
        s = run({"steps": FILL + [click("review")], "posts": posts}, tmp_path)["screen"]
        assert s.count(note) == 1 and 'class="note nw-bn nw-quiet"' in s
        assert ("This cut breaks" in s) == (breaks is not None)


def test_breaks_inside_the_preview_are_read_too(tmp_path):
    s = screen2(BREAKS, tmp_path, inside=True)
    assert 'This cut breaks<span class="n">5</span>' in s


def test_graph_text_in_the_breaks_is_set_as_text_never_markup(tmp_path):
    evil = '<img src=x onerror=alert(1)>'
    b = {"break": [step(1, evil, reasons=[{**reason("a", cut="a"), "part": {"id": "a", "title": evil}}])],
         "run_again": [step(2, evil, dropped=[{"part": {"id": "b", "title": evil}, "how": evil, "cut_part": {"id": "c", "title": evil},
                                               "nested": True, "version": None}])],
         "already_broken": [step(3, evil)]}
    s = screen2(b, tmp_path)
    assert "<img" not in s and s.count("&lt;img src=x onerror=alert(1)&gt;") >= 6


def test_the_breaks_never_block_signing(tmp_path):
    st = statement()
    text, posts = drafted(st)
    posts["/api/drafts/" + st["version"] + "/preview"]["body"]["breaks"] = BREAKS
    posts["/api/drafts/" + st["version"] + "/challenge"] = {"status": 200, "body": {"ok": True, "statement": text, "challenge": challenge_of(text), "credential": b64u(b"cred")}}
    posts["/api/drafts/" + st["version"] + "/sign"] = {"status": 200, "body": {"ok": True}}
    out = run({"steps": FILL + [click("review"), click("sign")], "posts": posts}, tmp_path)
    assert paths(out)[-2:] == ["/api/drafts/" + st["version"] + "/challenge", "/api/drafts/" + st["version"] + "/sign"]
    assert out["hash"] == "#/graph"
    s = run({"steps": FILL + [click("review", snap=True)], "posts": posts}, tmp_path)["steps"][-1]["screen"]
    assert 'data-nw="sign"' in s and 'btn pri off' not in s and "Confirm as Jonathan" in s


def test_going_back_and_reviewing_again_reads_the_new_breaks(tmp_path):
    st = statement()
    text, posts = drafted(st)
    pv = "/api/drafts/" + st["version"] + "/preview"
    posts[pv] = [{"status": 200, "body": {"ok": True, "preview": PREVIEW, "breaks": BREAKS}},
                 {"status": 200, "body": {"ok": True, "preview": PREVIEW, "breaks": None}}]
    out = run({"steps": FILL + [click("review", snap=True), click("back"), click("review", snap=True)], "posts": posts}, tmp_path)
    assert "This cut breaks" in out["steps"][0]["screen"] and "This cut breaks" not in out["steps"][1]["screen"]


# ---- GitHub-form person: New change in a plain browser, and in the desktop app ----

GITHUB = {"ok": True, "person": "jonathan", "state": "github", "github": "jonathan-gh", "fingerprint": "1a2b 3c4d 5e6f 7a8b"}
BROWSER_LINE = "Not confirmed: this person confirms changes in the desktop app, not in a browser."


def github_spec(st, **kw):
    text, spec = signing_spec(st, **kw)
    spec["answers"] = dict(answers(), **{"/api/passkey": GITHUB})
    return text, spec


def test_a_github_person_in_a_plain_browser_has_the_sign_button_off_and_the_plain_line(tmp_path):
    st = statement()
    text, spec = github_spec(st)
    spec["steps"] = FILL + [click("review"), {"tick": True}, click("sign")]
    out = run(spec, tmp_path)
    s = out["screen"]
    assert "You are about to confirm" in s and BROWSER_LINE in s
    assert re.search(r'class="btn pri off" data-nw="sign"', s)
    assert "Make a passkey" not in s   # nothing to make for this person
    assert not any(p["path"].endswith(("/challenge", "/sign")) for p in out["posted"]) and out["credCalls"] == []


def test_in_the_desktop_app_new_change_signs_through_confirm_and_goes_to_the_graph(tmp_path):
    st = statement()
    text, spec = github_spec(st)
    spec["desktop"] = {"ok": True, "outcome": {"ok": True, "outcome": "accepted"}}
    spec["steps"] = FILL + [click("review"), click("sign")]
    out = run(spec, tmp_path)
    assert out["confirms"] == [{"id": st["version"], "shown": text}]
    assert not any(p["path"].endswith(("/challenge", "/sign")) for p in out["posted"]) and out["credCalls"] == []
    assert out["hash"] == "#/graph"


def test_in_the_desktop_app_a_refused_confirm_stays_with_its_plain_reason(tmp_path):
    st = statement()
    text, spec = github_spec(st)
    spec["desktop"] = {"ok": False, "reason": "Not confirmed: you pressed Cancel."}
    spec["steps"] = FILL + [click("review"), click("sign")]
    out = run(spec, tmp_path)
    assert "Not confirmed: you pressed Cancel." in out["screen"] and out["hash"] == "#/new"
