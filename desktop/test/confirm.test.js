'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const http = require('node:http');
const github = require('../github.js');
const confirm = require('../confirm.js');
const lib = require('../lib.js');

const STATEMENT = JSON.stringify({
  adds: ['c-new|v-two|Add a lunch rush shift'], copy: 'maya-laptop', drop_reasons: ['c-old|Too slow|nobody liked the old way'],
  goes: ['c-old'], idea: 'idea-one', idea_title: 'Weekend rota', needs: ['c-new|c-keep'], part_notes: ['c-keep|stays as is'], person: 'maya',
  product: 'A rota the team can edit', reason: 'It was too slow', replaces: 'v-one', sentence: 'Swap the old shift for a lunch rush', stays: ['c-keep'],
  version: 'v-two', what: 'change of mind',
});
const KEY = github.makeKey();
const IDENTITY = { login: 'Maya-GH', fingerprint: KEY.fingerprint };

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
      if (req.url === '/api/graph') return send(200, { items: opts.graph || [{ id: 'v-two', kind: 'Version', name: 'Second try' }, { id: 'c-old', kind: 'Choice', name: 'Old shift' }, { id: 'c-keep', kind: 'Choice', name: 'Keep shift' }] });
      if (req.url === '/api/drafts/d1/challenge') {
        return send(200, { ok: true, id: 'd1', statement: STATEMENT, person: 'maya', form: 'github', github: 'maya-gh', github_key_fingerprint: KEY.fingerprint, ...(opts.challenge || {}) });
      }
      if (req.url === '/api/drafts/d1/sign') return opts.sign ? send(...opts.sign(JSON.parse(body))) : send(200, { ok: true, outcome: 'accepted', id: 'd1', seq: 7 });
      send(404, { ok: false, reason: 'not found' });
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve({ server, seen, port: server.address().port })));
}

async function run(opts, extra = {}) {
  const ps = await pageServer(opts);
  const dialogs = [];
  try {
    const answer = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: confirm.makePageClient(ps.port), identity: IDENTITY, person: 'maya',
      showDialog: async (o) => { dialogs.push(o); return 'answer' in extra ? extra.answer : 1; }, sign: (t) => github.signStatement(KEY.privateDer, t), ...extra.args });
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

test('the dialog: Cancel first, default and cancel button; message names person and login; detail is the exact text', async () => {
  const r = await run({});
  assert.equal(r.dialogs.length, 1);
  const o = r.dialogs[0];
  assert.deepEqual(o.buttons, ['Cancel', 'Confirm']);
  assert.equal(o.defaultId, 0);
  assert.equal(o.cancelId, 0);
  assert.match(o.message, /maya/);
  assert.match(o.message, /@Maya-GH/);
  assert.equal(o.detail, STATEMENT);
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
  const labels = { what: 'Kind of change', person: 'Person', copy: 'Laptop', version: 'New version', idea: 'Idea:', idea_title: 'Idea title', sentence: 'Sentence', reason: 'Reason', replaces: 'Replaces version',
    stays: 'Parts kept', goes: 'Parts dropped', adds: 'Parts added', product: 'What the product is', part_notes: 'Notes on parts', drop_reasons: 'Why parts are dropped', needs: 'Parts that need others' };
  for (const key of Object.keys(st)) assert.ok(text.includes(labels[key]), `label for ${key}`);
  for (const v of ['maya', 'maya-laptop', 'v-two', 'idea-one', 'Weekend rota', 'Swap the old shift for a lunch rush', 'It was too slow', 'v-one', 'c-keep', 'c-old', 'c-new',
    'Add a lunch rush shift', 'A rota the team can edit', 'stays as is', 'Too slow', 'nobody liked the old way', 'change of mind']) assert.ok(text.includes(v), v);
  assert.match(text, /v-two \(this copy’s name for it: “Second try”\)/);
  assert.match(text, /c-old \(this copy’s name for it: “Old shift”\)/);
  assert.match(text, /c-new needs c-keep \(this copy/);
  assert.ok(!/idea-one \(this copy/.test(text)); // no title known for it: the id alone
});

test('lines for statements of other kinds still show every key, arrays and objects included', () => {
  const { lines } = confirm.statementLines(JSON.stringify({ what: 'demo run', person: 'maya', demo: 'd-1', extra_field: 3, list: ['a', 'b'], empty: [], obj: { k: 1 }, blank: '' }), { 'd-1': 'Demo one' });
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
  const other = STATEMENT.replace('"person":"maya"', '"person":"lee"');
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
  const down = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: confirm.makePageClient(1), identity: IDENTITY, person: 'maya', showDialog: async () => 1, sign: () => 'x' });
  assert.equal(down.ok, false);
  const boom = await confirm.confirmChange({ draftId: 'd1', shownText: STATEMENT, request: async () => { throw new Error('x'); }, identity: IDENTITY, person: 'maya', showDialog: async () => 1, sign: () => 'x' });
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
  const people = [{ person: 'ann', form: 'passkey', github_key: null }, { person: 'maya', form: 'github', github_key: KEY.publicKey }, { person: 'lee', form: 'github', github_key: github.makeKey().publicKey }];
  assert.equal(lib.ownPerson(people, KEY.publicKey), 'maya');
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
