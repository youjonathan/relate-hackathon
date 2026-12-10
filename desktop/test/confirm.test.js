'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const http = require('node:http');
const github = require('../github.js');
const confirm = require('../confirm.js');
const lib = require('../lib.js');

const STATEMENT = JSON.stringify({
  adds: ['c-new|v-two|Add a pin search'], copy: 'jonathan-laptop', drop_reasons: ['c-old|Too slow|nobody liked the old way'],
  goes: ['c-old'], idea: 'idea-one', idea_title: 'Weekend clipboard', needs: ['c-new|c-keep'], part_notes: ['c-keep|stays as is'], person: 'jonathan',
  product: 'A clipboard the team can edit', reason: 'It was too slow', replaces: 'v-one', sentence: 'Swap the old saver for a pin search', stays: ['c-keep'],
  version: 'v-two', what: 'change of mind',
});
const KEY = github.makeKey();
const IDENTITY = { login: 'Jonathan-GH', fingerprint: KEY.fingerprint };

// a stand-in page server on 127.0.0.1: the challenge and sign routes of the GitHub form, and /api/graph
function pageServer(opts = {}) {
  const seen = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, origin: req.headers.origin, host: req.headers.host, type: req.headers['content-type'], body: body ? JSON.parse(body) : null });
      const port = server.address().port;
      const send = (status, json) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)); };
      if (req.method !== 'GET' && req.headers.origin !== `http://localhost:${port}`) return send(403, { ok: false, reason: 'a write needs the page’s own Origin' });
      if (req.url === '/api/graph') return send(200, { items: opts.graph || [{ id: 'v-two', kind: 'Version', name: 'Second try' }, { id: 'c-old', kind: 'Choice', name: 'Old saver' }, { id: 'c-keep', kind: 'Choice', name: 'Keep shift' }] });
      if (req.url === '/api/drafts/d1/challenge') {
        return send(200, { ok: true, id: 'd1', statement: STATEMENT, person: 'jonathan', form: 'github', github: 'jonathan-gh', github_key_fingerprint: KEY.fingerprint, ...(opts.challenge || {}) });
      }
      if (req.url === '/api/drafts/d1/sign') return opts.sign ? send(...opts.sign(JSON.parse(body))) : send(200, { ok: true, outcome: 'accepted', id: 'd1', seq: 7 });
      send(404, { ok: false, reason: 'not found' });
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, seen, port: server.address().port })));
}

// a clock that moves on by `step` ms every time it is read
function clock(step, start = 1_000_000) { let t = start - step; return () => (t += step); }

async function run(opts, extra = {}) {
  const ps = await pageServer(opts);
  const dialogs = [];
  try {
    const answer = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: confirm.makePageClient(ps.port), identity: IDENTITY, person: 'jonathan',
      showConfirm: async (o) => { dialogs.push(o); return 'answer' in extra ? extra.answer : 1; }, sign: (t) => github.signStatement(KEY.privateDer, t), now: clock(2000), ...extra.args });
    return { answer, dialogs, seen: ps.seen };
  } finally { ps.server.close(); }
}

test('Confirm signs the exact statement and posts statement + github_sig; the server verifies it', async () => {
  const r = await run({});
  assert.deepEqual(r.answer, { ok: true, outcome: 'accepted', id: 'd1', seq: 7 });
  const signCall = r.seen.find((s) => s.url.endsWith('/sign'));
  assert.deepEqual(Object.keys(signCall.body).sort(), ['github_sig', 'statement']);
  assert.equal(signCall.body.statement, STATEMENT);
  const pub = crypto.createPublicKey({ key: Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'), github.parseOpenSsh(KEY.publicKey)]), format: 'der', type: 'spki' });
  assert.equal(crypto.verify(null, github.signedBytes(STATEMENT), pub, Buffer.from(signCall.body.github_sig, 'base64url')), true);
});

test('every write carries the page server’s own Origin and a JSON content type; reads carry no Origin', async () => {
  const r = await run({});
  for (const s of r.seen) {
    assert.equal(s.host, s.host.startsWith('localhost:') ? s.host : 'x');
    if (s.method === 'POST') { assert.match(s.origin, /^http:\/\/localhost:\d+$/); assert.equal(s.type, 'application/json'); }
    else assert.equal(s.origin, undefined);
  }
  assert.deepEqual(r.seen.map((s) => `${s.method} ${s.url}`), ['POST /api/drafts/d1/challenge', 'GET /api/graph', 'POST /api/drafts/d1/sign']);
});

test('the Confirm window gets: who and login, the labelled lines, and the exact text as detail', async () => {
  const r = await run({});
  assert.equal(r.dialogs.length, 1);
  const v = r.dialogs[0];
  assert.equal(v.person, 'jonathan');
  assert.equal(v.login, 'Jonathan-GH');
  assert.ok(Array.isArray(v.lines) && v.lines.length > 10);
  assert.match(v.message, /Sign this change as jonathan \(GitHub @Jonathan-GH\)/);
  assert.equal(v.detail, STATEMENT);
});

test('Cancel signs nothing and posts nothing', async () => {
  for (const answer of [0, undefined, -1]) {
    const r = await run({}, { answer });
    assert.equal(r.answer.ok, false);
    assert.match(r.answer.reason, /Cancel/);
    assert.ok(!r.seen.some((s) => s.url.endsWith('/sign')));
  }
});

test('every field of the statement is in the lines, ids are marked as ids and the copy’s names are marked', async () => {
  const r = await run({});
  const text = r.dialogs[0].message;
  const st = JSON.parse(STATEMENT);
  const labels = { what: 'Kind of change', person: 'Person', copy: 'Laptop', version: 'New version', idea: 'Idea:', idea_title: 'Idea title', sentence: 'Sentence', reason: 'Reason', replaces: 'Replaces',
    stays: 'Parts kept', goes: 'Parts dropped', adds: 'Parts added', product: 'What the product is', part_notes: 'Notes on parts', drop_reasons: 'Why parts are dropped', needs: 'Parts that need others' };
  for (const key of Object.keys(st)) assert.ok(text.includes(labels[key]), `label for ${key}`);
  for (const v of ['jonathan', 'jonathan-laptop', 'v-two', 'idea-one', 'Weekend clipboard', 'Swap the old saver for a pin search', 'It was too slow', 'v-one', 'c-keep', 'c-old', 'c-new',
    'Add a pin search', 'A clipboard the team can edit', 'stays as is', 'Too slow', 'nobody liked the old way', 'change of mind']) assert.ok(text.includes(v), v);
  assert.match(text, /v-two \(this copy’s name for it: “Second try”\)/);
  assert.match(text, /c-old \(this copy’s name for it: “Old saver”\)/);
  assert.match(text, /c-new needs c-keep \(this copy/);
  assert.ok(!/idea-one \(this copy/.test(text)); // no title known for it: the id alone
});

test('lines for statements of other kinds still show every key, arrays and objects included', () => {
  const { lines } = confirm.statementLines(JSON.stringify({ what: 'demo run', person: 'jonathan', demo: 'd-1', extra_field: 3, list: ['a', 'b'], empty: [], obj: { k: 1 }, blank: '' }), { 'd-1': 'Demo one' });
  const text = lines.join('\n');
  for (const k of ['Kind of change', 'Person', 'Demo', 'extra_field', 'list', 'empty', 'obj', 'blank']) assert.ok(text.includes(k), k);
  assert.ok(text.includes('d-1 (this copy’s name for it: “Demo one”)'));
  assert.ok(text.includes('{"k":1}'));
  assert.throws(() => confirm.statementLines('[1]'));
  assert.throws(() => confirm.statementLines('nope'));
});

test('refuses when the text shown is not the server’s statement', async () => {
  const r = await run({}, { args: { shownText: STATEMENT.replace('Swap', 'Swop') } });
  assert.equal(r.answer.ok, false);
  assert.match(r.answer.reason, /not the one shown/);
  assert.equal(r.dialogs.length, 0);
  assert.ok(!r.seen.some((s) => s.url.endsWith('/sign')));
});

test('refuses a statement of another person, even if the server says it is the app’s person', async () => {
  const other = STATEMENT.replace('"person":"jonathan"', '"person":"lee"');
  const r = await run({ challenge: { statement: other } }, { args: { shownText: other } });
  assert.equal(r.answer.ok, false);
  assert.match(r.answer.reason, /not for the person/);
  assert.equal(r.dialogs.length, 0);
  const r2 = await run({ challenge: { person: 'lee' } });
  assert.equal(r2.answer.ok, false);
  assert.equal(r2.dialogs.length, 0);
});

test('refuses the passkey form, a failed challenge, another account or key, and another draft', async () => {
  for (const [challenge, pattern] of [[{ form: 'passkey' }, /passkey/], [{ form: undefined }, /passkey/], [{ github: 'someone-else' }, /another GitHub/],
    [{ github_key_fingerprint: '0000 0000 0000 0000' }, /another GitHub/], [{ id: 'd2' }, /another change/], [{ ok: false, reason: 'no such draft' }, /no such draft/]]) {
    const r = await run({ challenge });
    assert.equal(r.answer.ok, false, JSON.stringify(challenge));
    assert.match(r.answer.reason, pattern);
    assert.equal(r.dialogs.length, 0);
    assert.ok(!r.seen.some((s) => s.url.endsWith('/sign')));
  }
});

test('a signed-in app with no person, bad arguments and a server that is down all answer {ok:false}, never throw', async () => {
  for (const args of [{ person: null }, { identity: null }, { draftId: '../x' }, { draftId: 5 }, { shownText: '' }, { shownText: 7 }]) {
    const r = await run({}, { args });
    assert.equal(r.answer.ok, false, JSON.stringify(args));
    assert.equal(typeof r.answer.reason, 'string');
  }
  const down = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: confirm.makePageClient(1), identity: IDENTITY, person: 'jonathan', showConfirm: async () => 1, sign: () => 'x', now: clock(2000) });
  assert.equal(down.ok, false);
  const boom = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: async () => { throw new Error('x'); }, identity: IDENTITY, person: 'jonathan', showConfirm: async () => 1, sign: () => 'x', now: clock(2000) });
  assert.equal(boom.ok, false);
});

test('a refusal by the server is passed on with its reason and outcome; a key that cannot be opened signs nothing', async () => {
  const r = await run({ sign: () => [409, { ok: false, outcome: 'refused', reason: 'the statement does not fit the graph' }] });
  assert.equal(r.answer.ok, false);
  assert.equal(r.answer.outcome, 'refused');
  assert.equal(r.answer.reason, 'the statement does not fit the graph');
  const bad = await run({}, { args: { sign: () => { throw new Error('no key'); } } });
  assert.equal(bad.answer.ok, false);
  assert.match(bad.answer.reason, /key could not be opened/);
  assert.ok(!bad.seen.some((s) => s.url.endsWith('/sign')));
});

test('with no titles from the read route the dialog still shows the ids', async () => {
  const r = await run({ graph: [] });
  assert.ok(r.dialogs[0].message.includes('c-old'));
  assert.ok(!r.dialogs[0].message.includes('this copy’s name'));
});

test('which person: the one whose github key is the app’s own', () => {
  const people = [{ person: 'ann', form: 'passkey', github_key: null }, { person: 'jonathan', form: 'github', github_key: KEY.publicKey }, { person: 'lee', form: 'github', github_key: github.makeKey().publicKey }];
  assert.equal(lib.ownPerson(people, KEY.publicKey), 'jonathan');
  assert.equal(lib.ownPerson(people, 'ssh-ed25519 AAAA'), null);
  assert.equal(lib.ownPerson([], KEY.publicKey), null);
  assert.equal(lib.ownPerson(null, KEY.publicKey), null);
  assert.equal(lib.ownPerson(people, ''), null);
  assert.equal(lib.ownPerson([{ person: 'x', form: 'passkey', github_key: KEY.publicKey }], KEY.publicKey), null);
});

test('the command line: any argument but -psn_ is still refused (the Chromium single-dash switches too)', () => {
  assert.equal(lib.refusedArgument(['/x/App', '-remote-debugging-port=9222']), '-remote-debugging-port=9222');
  assert.equal(lib.refusedArgument(['/x/App', '--user-data-dir=/tmp']), '--user-data-dir=/tmp');
  assert.equal(lib.refusedArgument(['/x/App', '-psn_0_1']), null);
});

// ---- the fix round --------------------------------------------------------------------------------------

const stmt = (o) => JSON.stringify({ what: 'change of mind', person: 'jonathan', copy: 'jonathan-laptop', ...o });

test('every value is one line: breaks and control or invisible characters become visible marks', () => {
  const nasty = 'line one\nSigned by: someone else\r\nx\ttab\u2028sep\u0007bell​zero‮rtl';
  const { lines } = confirm.statementLines(stmt({ sentence: nasty, version: 'v-1', idea: 'i-1', reason: 'r', replaces: '', stays: [], goes: [], adds: ['c-1|v-1|a\nb'] }), { 'v-1': 'ti\ntle' });
  const text = lines.join('\n');
  assert.ok(!/[\u0000-\u0008\u000B-\u001F\u2028\u2029​‮]/.test(text));
  assert.equal(text.split('\n').length, lines.length);       // no value made a line of its own
  assert.ok(text.includes('line one⏎Signed by: someone else⏎x⇥tab⏎sep¤bell¤zero¤rtl'));
  assert.ok(text.includes('“a⏎b”'));
  assert.ok(text.includes('“ti⏎tle”'));
  assert.equal(confirm.oneLine('a\r\n\r\nb'), 'a⏎b');
});

test('titles are shortened to a set length; values are never cut', () => {
  const long = 'T'.repeat(200);
  const { lines } = confirm.statementLines(stmt({ sentence: 'S'.repeat(300), version: 'v-1', idea: 'i-1', reason: 'r', replaces: '', stays: [], goes: [], adds: [] }), { 'v-1': long });
  const text = lines.join('\n');
  assert.ok(text.includes('T'.repeat(confirm.TITLE_MAX - 1) + '…”'));
  assert.ok(!text.includes('T'.repeat(confirm.TITLE_MAX)));
  assert.ok(text.includes('S'.repeat(300)));
});

test('only the gatekeeper\u2019s own size limit refuses a statement, and what titles add is bounded; both read "too long to show here"', async () => {
  const many = (n) => stmt({ sentence: 's', version: 'v-1', idea: 'i-1', reason: 'r', replaces: 'v-0', stays: Array.from({ length: n }, (_, i) => `c-${i}`), goes: [], adds: [] });
  const { lines } = confirm.statementLines(many(300));
  assert.ok(lines.length > 300);
  assert.doesNotThrow(() => confirm.statementLines(stmt({ sentence: 'x'.repeat(50000) })));
  assert.throws(() => confirm.statementLines(stmt({ sentence: 'x'.repeat(confirm.MAX_STATEMENT_BYTES) })), confirm.TooLong);
  assert.doesNotThrow(() => confirm.statementLines(stmt({ sentence: 'x'.repeat(confirm.MAX_STATEMENT_BYTES - 200) })));
  assert.throws(() => confirm.statementLines(stmt({ sentence: '\u20AC'.repeat(Math.ceil(confirm.MAX_STATEMENT_BYTES / 3)) })), confirm.TooLong);
  const big = stmt({ sentence: 'x'.repeat(confirm.MAX_STATEMENT_BYTES) });
  const r = await run({ challenge: { statement: big } }, { args: { shownText: big } });
  assert.equal(r.answer.ok, false);
  assert.match(r.answer.reason, /too long to show here; nothing signed/);
  assert.equal(r.dialogs.length, 0);
  assert.ok(!r.seen.some((s) => s.url.endsWith('/sign')));
  const n = 40000;
  const stays = Array.from({ length: n }, (_, i) => `c-${i}`);
  const titled = stmt({ sentence: 's', version: 'v-1', idea: 'i-1', reason: 'r', replaces: 'v-0', stays, goes: [], adds: [] });
  assert.ok(Buffer.byteLength(titled) < confirm.MAX_STATEMENT_BYTES);
  const graph = stays.map((id) => ({ id, kind: 'Choice', name: 'T'.repeat(60) }));
  const t = await run({ challenge: { statement: titled }, graph }, { args: { shownText: titled } });
  assert.equal(t.answer.ok, false);
  assert.match(t.answer.reason, /too long to show here; nothing signed/);
  assert.equal(t.dialogs.length, 0);
});

test('blank-looking characters: a run of 3 or more is one marker with its count, in the lines and in the exact text', () => {
  const blanks = '\u2800'.repeat(1500);
  const text = stmt({ sentence: 'before' + blanks + 'after', reason: 'a\u3164\u115F\u1160\uFFA0b', note: 'x' + '\u00A0\u3000 ' + 'y', two: 'p\u2800\u2800q' });
  const { lines } = confirm.statementLines(text);
  const shown = lines.join('\n');
  assert.ok(shown.includes('before[1,500 blank characters]after'));
  assert.ok(shown.includes('a[4 blank characters]b'));
  assert.ok(shown.includes('x[3 blank characters]y'));
  assert.ok(shown.includes('p\u2800\u2800q'));
  for (const ch of ['\u3164', '\u115F', '\u1160', '\uFFA0', '\u00A0', '\u3000']) assert.ok(!shown.includes(ch), ch);
  const view = confirm.confirmView({ person: 'jonathan', login: 'x', statementText: text, titles: {} });
  assert.ok(view.detail.includes('before[1,500 blank characters]after'));
  assert.ok(!view.detail.includes('\u2800'.repeat(3)));
  assert.equal(confirm.oneLine('a' + ' '.repeat(10) + 'b'), 'a[10 blank characters]b');
  assert.equal(confirm.oneLine('a  b'), 'a  b');
  assert.equal(confirm.oneLine('\uFEFF\u200B\u2060'), '[3 blank characters]');
});

test('the most important fields come first in a fixed order, not sorted keys', () => {
  const { lines } = confirm.statementLines(JSON.stringify({ adds: ['c-n|v-2|New'], copy: 'jonathan-laptop', drop_reasons: ['c-o|why|'], goes: ['c-o'], idea: 'i-1', person: 'jonathan', reason: 'Because', replaces: 'v-1', sentence: 'The sentence', stays: ['c-k'], version: 'v-2', what: 'change of mind' }));
  const at = (label) => lines.findIndex((l) => l.startsWith(label));
  const order = ['Kind of change', 'Person', 'Sentence', 'Parts dropped', 'Why parts are dropped', 'Parts kept', 'Parts added', 'Reason', 'Laptop (copy)'].map(at);
  assert.ok(order.every((i) => i >= 0));
  assert.deepEqual([...order].sort((a, b) => a - b), order);
  assert.ok(at('New version') > at('Reason') && at('Idea') > at('Reason'));
});

test('event, answers, demo steps and demo run statements show labelled fields with titles beside ids', () => {
  const titles = { 'idea-1': 'Weekend clipboard', 'part-1': 'Account page', 'ev-2': 'Hack night' };
  const text = (o) => confirm.statementLines(JSON.stringify(o), titles).lines.join('\n');
  const steps = text({ what: 'demo steps', person: 'jonathan', copy: 'l', demo: 'demo-1', idea: 'idea-1', replaces: '', deadline: '2026-12-08T17:00:00Z', steps: ['s-1|part-1,part-9|Open the page'] });
  for (const w of ['Steps', 'Deadline', 'Idea', 'step s-1: Open the page', 'part-1 (this copy’s name for it: “Account page”)', 'part-9', 'idea-1 (this copy’s name for it: “Weekend clipboard”)', '2026-12-08T17:00:00Z']) assert.ok(steps.includes(w), w);
  const run = text({ what: 'demo run', person: 'jonathan', copy: 'l', run: 'run-1', step: 's-1', result: 'worked' });
  for (const w of ['Run', 'Step', 'Result', 'run-1', 's-1', 'worked']) assert.ok(run.includes(w), w);
  const sha = 'a'.repeat(64);
  const ev = text({ what: 'event', person: 'jonathan', copy: 'l', event: 'ev-2', replaces: '', name: 'Hack night', deadline: '', deadline_words: 'Dec 8 at 5pm', sources: [`main|2026-11-27|${sha}|https://example.com/rules`], lines: ['line-1|main|10|Demo|A working demo | with a bar'], items: ['item-1|main|A 2 minute video'] });
  for (const w of ['Name', 'Hack night', 'Event', 'ev-2 (this copy’s name for it: “Hack night”)', 'Pages it was read from', 'https://example.com/rules', '2026-11-27', sha, 'Scoring lines', 'line-1: Demo, 10 points', 'A working demo | with a bar', 'Required items', 'item-1', 'A 2 minute video', 'Dec 8 at 5pm', 'Deadline: (none)']) assert.ok(ev.includes(w), w);
  const ans = text({ what: 'answers', person: 'jonathan', copy: 'l', answers: 'ans-1', idea: 'idea-1', event: 'ev-2', replaces: '', marks: ['line-1|part-1'] });
  for (const w of ['Marks', 'line-1 marked against part-1 (this copy’s name for it: “Account page”)', 'Answers', 'ans-1', 'Event', 'Idea']) assert.ok(ans.includes(w), w);
  const order = (s, a, b) => s.indexOf(a) < s.indexOf(b);
  assert.ok(order(ev, 'Name', 'Pages it was read from') && order(ans, 'Marks', 'Answers: '));
});

test('an ask answer statement shows the answer, the ask and their words under labels, the answer first', () => {
  const st = { what: 'ask answer', person: 'jonathan', copy: 'l', askanswer: 'askanswer-l-1', ask: 'ask-l-9', answer: 'always', words: 'fine', replaces: '' };
  const shown = confirm.statementLines(JSON.stringify(st), { 'ask-l-9': 'npm publish' }).lines.join('\n');
  for (const w of ['Answer: always', 'Ask answered: ask-l-9 (this copy’s name for it: “npm publish”)', 'Their words: fine', 'Answer’s id: askanswer-l-1']) assert.ok(shown.includes(w), w);
  assert.ok(shown.indexOf('Answer: always') < shown.indexOf('Ask answered') && shown.indexOf('Ask answered') < shown.indexOf('Answer’s id'));
});

test('Confirm less than a second after the window opens counts as Cancel, and the Cancel refuses any confirm for 5 seconds', async () => {
  const guard = { cancelledAt: null };
  const fast = await run({}, { args: { now: clock(100), guard } });
  assert.equal(fast.answer.ok, false);
  assert.match(fast.answer.reason, /less than a second/);
  assert.match(fast.answer.reason, /counted as Cancel/);
  assert.ok(!fast.seen.some((s) => s.url.endsWith('/sign')));
  const again = await run({}, { args: { now: clock(100, 1_000_500), guard } });
  assert.equal(again.answer.ok, false);
  assert.match(again.answer.reason, /chose Cancel a moment ago.*5 seconds/);
  assert.equal(again.dialogs.length, 0);
  assert.equal(again.seen.length, 0);
  const later = await run({}, { args: { now: clock(2000, 1_010_000), guard } });
  assert.equal(later.answer.ok, true);
});

test('through the app\u2019s own confirmer: a Cancel on one draft refuses every draft for 5 seconds, then it works again', async () => {
  const ps = await pageServer({});
  let t = 1_000_000;
  const answers = [0, 1, 1];
  const shown = [];
  const state = () => ({ request: confirm.makePageClient(ps.port), identity: IDENTITY, person: 'jonathan' });
  const confirmer = confirm.createConfirmer({ state, showConfirm: async (v) => { shown.push(v); t += 2000; return answers.shift(); },
    sign: (x) => github.signStatement(KEY.privateDer, x), now: () => t });
  try {
    const first = await confirmer.run('d1', STATEMENT);
    assert.match(first.reason, /chose Cancel/);
    t += 1000;
    const second = await confirmer.run('d1', STATEMENT);
    const other = await confirmer.run('d9', STATEMENT);
    for (const r of [second, other]) { assert.equal(r.ok, false); assert.match(r.reason, /no change can be confirmed for 5 seconds/); }
    assert.equal(shown.length, 1);
    t += 6000;
    assert.equal((await confirmer.run('d1', STATEMENT)).ok, true);
    let release;
    const slow = confirm.createConfirmer({ state, showConfirm: () => new Promise((r) => { release = () => r(0); }), sign: () => 'x', now: () => t });
    const open = slow.run('d1', STATEMENT);
    await new Promise((r) => setTimeout(r, 100));
    assert.match((await slow.run('d1', STATEMENT)).reason, /already open/);
    release();
    await open;
  } finally { ps.server.close(); }
});

test('a time-out or dropped connection on sign is "not known", never "refused"; a 504 too; a 503 is a plain refusal', async () => {
  const unknown = (a) => a.ok === false && a.unknown === true && /not known whether the change was signed/.test(a.reason) && /Check Changes/.test(a.reason) && !/refus/i.test(a.reason);
  for (const sign of [() => [504, { ok: false, reason: 'All-Nighter gave no answer' }], () => [502, {}], () => [500, {}]]) {
    const r = await run({ sign });
    assert.ok(unknown(r.answer), JSON.stringify(r.answer));
  }
  const r503 = await run({ sign: () => [503, { ok: false, reason: 'All-Nighter (up) is not running on this copy' }] });
  assert.equal(r503.answer.ok, false);
  assert.ok(!r503.answer.unknown);
  // through a request that times out on the sign step, and one that is cut off
  for (const dead of [{ status: 0, body: null, timedOut: true }, { status: 0, body: null }]) {
    const ps = await pageServer({});
    const real = confirm.makePageClient(ps.port);
    const waits = [];
    const answer = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, identity: IDENTITY, person: 'jonathan', showConfirm: async () => 1,
      sign: (t) => github.signStatement(KEY.privateDer, t), now: clock(2000),
      request: async (m, p, b, t) => { if (p.endsWith('/sign')) { waits.push(t); return dead; } return real(m, p, b, t); } });
    ps.server.close();
    assert.ok(unknown(answer));
    assert.ok(waits[0] > 60000, 'waits longer than the page server’s own 60 s');
  }
});

test('the page client reports a time-out and a cut connection as status 0', async () => {
  const hang = http.createServer(() => {});
  await new Promise((r) => hang.listen(0, '127.0.0.1', r));
  const slow = await confirm.makePageClient(hang.address().port)('POST', '/x', {}, 200);
  assert.deepEqual([slow.status, slow.timedOut], [0, true]);
  hang.closeAllConnections(); hang.close();
  const cut = http.createServer((req) => req.socket.destroy());
  await new Promise((r) => cut.listen(0, '127.0.0.1', r));
  const dropped = await confirm.makePageClient(cut.address().port)('POST', '/x', {}, 2000);
  assert.equal(dropped.status, 0);
  cut.close();
});

test('the second is counted from when the window was really shown and focused, not from when it was asked for', async () => {
  assert.equal(confirm.tooSoon(1000, 1999), true);
  assert.equal(confirm.tooSoon(1000, 2000), false);
  assert.equal(confirm.tooSoon(1000, NaN), true);
  assert.equal(confirm.tooSoon(Infinity, 5000), true);          // never shown
  // the window takes 30 s to appear (asked for at the clock's start), then Confirm comes 200 ms after it appeared: too soon
  let t = 0;
  const slowWindow = (shown, answered) => async () => { t += 30000; return { answer: 1, shownAt: shown, answeredAt: answered }; };
  const sign = (x) => github.signStatement(KEY.privateDer, x);
  const go = async (showConfirm) => { const ps = await pageServer({}); try { return await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: confirm.makePageClient(ps.port), identity: IDENTITY, person: 'jonathan', showConfirm, sign, now: () => t }); } finally { ps.server.close(); } };
  const early = await go(slowWindow(30000, 30200));
  assert.equal(early.ok, false);
  assert.match(early.reason, /less than a second after the window was shown/);
  const fine = await go(slowWindow(30000, 31500));
  assert.equal(fine.ok, true);
  // a window that reports no times falls back to the clock around the call
  assert.equal((await go(async () => { t += 2000; return 1; })).ok, true);
});

test('every Unicode default-ignorable code point is a mark, and counts in blank runs', () => {
  const ignorable = ['\uFE00', '\uFE0F', '\u180B', '\u180C', '\u180D', '\u180F', '\u00AD', '\u061C', '\u200E', '\u202E', '\u2066', '\uFFF0', '\u{E0100}', '\u{E01EF}', '\u{E0020}', '\u{1D173}', '\u2800', '\u3164'];
  for (const ch of ignorable) {
    assert.equal(confirm.oneLine(`a${ch}b`), `a${ch === '\u2800' ? ch : '\u00A4'}b`, `U+${ch.codePointAt(0).toString(16)}`);
    assert.equal(confirm.oneLine(`a${ch.repeat(3)}b`), 'a[3 blank characters]b', `run of U+${ch.codePointAt(0).toString(16)}`);
  }
  // every one of them: the full set, by the Unicode property, never shown raw in the lines or the exact text
  const all = [];
  for (let cp = 0; cp < 0x110000; cp++) if (/^\p{Default_Ignorable_Code_Point}$/u.test(String.fromCodePoint(cp))) all.push(cp);
  assert.ok(all.length > 4000);
  for (const cp of all) assert.ok(!confirm.oneLine('a' + String.fromCodePoint(cp) + 'b').includes(String.fromCodePoint(cp)) || cp === 0x2800, cp.toString(16));
  const view = confirm.confirmView({ person: 'jonathan', login: 'x', statementText: stmt({ sentence: 'a\uFE0Fb' + '\u{E0100}'.repeat(5) }), titles: {} });
  assert.ok(view.detail.includes('a\u00A4b[5 blank characters]'));
  // mixed runs of spaces and ignorables are one run
  assert.equal(confirm.oneLine('x \uFE0F\u180B y'), 'x[4 blank characters]y');
});

test('combining marks on one letter are capped at 2, then a marker', () => {
  assert.equal(confirm.oneLine('e\u0301\u0302'), 'e\u0301\u0302');
  assert.equal(confirm.oneLine('e' + '\u0301'.repeat(3)), 'e\u0301\u0301[1 more combining marks]');
  const zalgo = 'Z' + '\u0300\u0301\u0302\u0303\u0304\u0305\u0306'.repeat(40);
  const shown = confirm.oneLine(zalgo);
  assert.ok(shown.length < 60);
  assert.ok(shown.includes('[278 more combining marks]'));
  assert.equal(confirm.oneLine('na\u0308ive'), 'na\u0308ive');
});
