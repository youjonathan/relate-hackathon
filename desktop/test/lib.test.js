'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const lib = require('../lib.js');

test('port choice starts at 8800 and skips 8770', async () => {
  assert.equal(await lib.firstFreePort(async () => true), 8800);
  assert.equal(await lib.firstFreePort(async (p) => p >= 8803), 8803);
  const asked = [];
  await lib.firstFreePort(async (p) => { asked.push(p); return p === 8770; }, 8768, 8772).catch(() => {});
  assert.ok(!asked.includes(8770));
  await assert.rejects(lib.firstFreePort(async () => false, 8800, 8802));
});

test('stop rule needs the pid, the copy and the port in the command', () => {
  const rec = { pid: 123, port: 8801, copy: '/h/copy' };
  const cmd = '/r/.venv/bin/python -u -m gatekeeper.pageserver /h/copy --port 8801 --person jonathan';
  assert.equal(lib.leftoverPid(rec, () => cmd), 123);
  assert.equal(lib.leftoverPid(rec, () => null), null);
  assert.equal(lib.leftoverPid(rec, () => '/usr/bin/vim'), null);
  assert.equal(lib.leftoverPid(rec, () => cmd.replace('8801', '8802')), null);
  assert.equal(lib.leftoverPid(rec, () => cmd.replace('/h/copy', '/h/other')), null);
  assert.equal(lib.leftoverPid({ ...rec, pid: 0 }, () => cmd), null);
  assert.equal(lib.leftoverPid({ ...rec, pid: '123' }, () => cmd), null);
  assert.equal(lib.leftoverPid(null, () => cmd), null);
});

test('every argument after the program is refused, except -psn_', () => {
  const run = (...rest) => lib.refusedArgument(['/x/app/Contents/MacOS/app', ...rest]);
  assert.equal(run(), null);
  assert.equal(run('-psn_0_12345'), null);
  assert.equal(run('-psn_0_12345', '--inspect'), '--inspect');
  for (const s of ['--remote-debugging-port=9222', '-remote-debugging-port=9222', '-remote-debugging-pipe',
    '--inspect=9229', '--no-sandbox', '--user-data-dir=/x', 'file.txt', '-psn_x', '-psn_']) {
    assert.equal(run(s), s);
  }
  // an unpackaged run skips Electron's own leading arguments: the program and the app path
  assert.equal(lib.refusedArgument(['electron', '/r/desktop'], true), null);
  assert.equal(lib.refusedArgument(['electron', '.', '-remote-debugging-port=1'], true), '-remote-debugging-port=1');
  assert.equal(lib.refusedArgument(['electron', '.', '--inspect'], false), '.');
  assert.equal(lib.refusedArgument([], true), null);
});

test('window content size keeps the page shape and the zoom shows the whole page', () => {
  assert.deepEqual(lib.contentSizeFor({ width: 1512, height: 944 }), { width: 1280, height: 800 });
  assert.deepEqual(lib.contentSizeFor({ width: 1280, height: 700 }), { width: 1068, height: 668 });   // a shorter screen: smaller, never larger
  assert.deepEqual(lib.contentSizeFor({ width: 1280, height: 1000 }), { width: 1280, height: 800 });
  assert.deepEqual(lib.contentSizeFor({ width: 300, height: 300 }), { width: lib.MIN_WIDTH, height: lib.MIN_HEIGHT });
  assert.deepEqual(lib.projectSizeFor({ width: 1728, height: 1084 }), { width: 1600, height: 1000 });
  assert.deepEqual(lib.projectSizeFor({ width: 1512, height: 944 }), { width: 1459, height: 912 });
  assert.deepEqual(lib.projectSizeFor({ width: 300, height: 300 }), { width: lib.MIN_WIDTH, height: lib.MIN_HEIGHT });
  assert.equal(lib.zoomFor(1440, 900), 1);
  assert.equal(lib.zoomFor(720, 450), 0.5);
  assert.equal(lib.zoomFor(1440, 450), 0.5);   // the smaller side decides
  assert.equal(lib.zoomFor(720, 900), 0.5);
});

test('navigation rule', () => {
  assert.equal(lib.classifyNavigation('http://localhost:8801/', 8801), 'allow');
  assert.equal(lib.classifyNavigation('http://localhost:8801/#/new', 8801), 'allow');
  assert.equal(lib.classifyNavigation('http://localhost:8802/', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://127.0.0.1:8801/', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://localhost:8801.evil.com/', 8801), 'deny');
  assert.equal(lib.classifyNavigation('https://example.com/x', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://localhost:8801/', null), 'external');
  for (const u of ['file:///etc/passwd', 'javascript:alert(1)', 'ftp://x/', 'not a url', 'data:text/html,hi']) {
    assert.equal(lib.classifyNavigation(u, 8801), 'deny', u);
  }
});

test('pick links', () => {
  assert.equal(lib.pickFromUrl('file:///a/pick.html?x=1#pick=1', 2), 1);
  assert.equal(lib.pickFromUrl('file:///a/pick.html#pick=2', 2), null);
  assert.equal(lib.pickFromUrl('file:///a/pick.html', 2), null);
});

test('home choice', () => {
  const a = { copy_dir: '/a/copy' }; const b = { copy_dir: '/b/copy' };
  assert.deepEqual(lib.chooseHome([], null), { kind: 'none' });
  assert.deepEqual(lib.chooseHome(null, null), { kind: 'none' });
  assert.deepEqual(lib.chooseHome([a], '/zzz'), { kind: 'one', home: a });
  assert.deepEqual(lib.chooseHome([a, b], null), { kind: 'pick' });
  assert.deepEqual(lib.chooseHome([a, b], '/gone/copy'), { kind: 'pick' });
  assert.deepEqual(lib.chooseHome([a, b], '/b/copy'), { kind: 'one', home: b });
});

test('a copy appeared', () => {
  assert.equal(lib.copyAppeared([]), false);
  assert.equal(lib.copyAppeared(null), false);
  assert.equal(lib.copyAppeared({}), false);
  assert.equal(lib.copyAppeared([{ copy_dir: '/a/copy' }]), true);
});

test('the no-copy page’s lines: GitHub forms only when signed in', () => {
  assert.deepEqual(lib.noCopyCommands('jonathan-gh'), { owner: '~/All-Nighter/start --github jonathan-gh', teammate: '~/All-Nighter/join CODE --github jonathan-gh --person NAME' });
  for (const none of [null, undefined, '']) assert.deepEqual(lib.noCopyCommands(none), { owner: '~/All-Nighter/start', teammate: '~/All-Nighter/join CODE' });
});

test('title, data folder, product name', () => {
  assert.equal(lib.windowTitle('x', '/p/my-team'), 'x — my-team');
  assert.equal(lib.windowTitle('x', null), 'x');
  assert.equal(lib.dataDir('/tmp/h', 'x', 'darwin'), path.join('/tmp/h', 'Library', 'Application Support', 'x-desktop'));
  assert.equal(lib.productNameFrom('# c\nPRODUCT_NAME = "abc-d"\n'), 'abc-d');
  assert.throws(() => lib.productNameFrom('nothing'));
  const py = '# c\nDISPLAY_NAME = "All-Nighter"\nPRODUCT_NAME = "abc-d"\n';
  assert.equal(lib.displayNameFrom(py), 'All-Nighter');
  assert.equal(lib.productNameFrom(py), 'abc-d');
  assert.throws(() => lib.displayNameFrom('PRODUCT_NAME = "abc-d"\n'));
});

// ---- joining in the app (B2-3) ----
test('join-state.json: the shape, and a missing or damaged file is the empty, finished state', () => {
  const empty = lib.emptyJoinState();
  assert.deepEqual(Object.keys(empty).sort(), [...lib.JOIN_STATE_KEYS].sort());
  assert.equal(empty.finished, true);
  for (const bad of [null, undefined, 'x', [], 7, {}, { way: 3, code: 'c' }, { way: 1 }, { way: 1, code: '' }]) assert.deepEqual(lib.normalizeJoinState(bad), empty, JSON.stringify(bad));
  const kept = lib.normalizeJoinState({ way: 2, code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', owner: 'matthew', project: null, home: '/h/no-project', copy: 'clipboard',
    file: 'jonathan-gh.x.json', confirmed: true, finished: false, refused: ['a.json', 7, 'a.json', '', 'b.json'], extra: 'dropped', token: 'dropped' });
  assert.deepEqual(kept, { way: 2, code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', owner: 'matthew', project: null, home: '/h/no-project', copy: 'clipboard',
    file: 'jonathan-gh.x.json', confirmed: true, finished: false, answers: null, wrote: [], refused: ['a.json', 'b.json'] });
  assert.equal(lib.normalizeJoinState({ way: 1, code: 'c', confirmed: 'yes', finished: 1 }).confirmed, false);   // only a real true counts
  assert.equal(lib.normalizeJoinState({ refused: ['k.json'] }).refused[0], 'k.json');                           // refused survives a cleared join
  assert.equal(lib.normalizeJoinState({ refused: Array.from({ length: 500 }, (_, i) => `f${i}.json`) }).refused.length, 200);
});

test('resume decision: nothing, wait mode again, or the key id and two buttons again', () => {
  const run = (o) => lib.newJoinState(o.way, { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: o.project || null }, []);
  assert.equal(lib.resumeDecision(null), 'none');
  assert.equal(lib.resumeDecision(lib.emptyJoinState()), 'none');
  assert.equal(lib.resumeDecision(run({ way: 1 })), 'wait');
  assert.equal(lib.resumeDecision(run({ way: 2 })), 'request');
  assert.equal(lib.resumeDecision({ ...run({ way: 2 }), confirmed: true }), 'wait');
  assert.equal(lib.resumeDecision({ ...run({ way: 1 }), finished: true }), 'none');
  assert.equal(lib.resumeDecision(lib.endedJoinState(run({ way: 1 }), true)), 'none');
  assert.deepEqual(lib.endedJoinState(lib.newJoinState(1, { code: 'c' }, ['r.json']), false), lib.emptyJoinState(['r.json']));
});

test('the runner’s options for a kept join: Way 1 keeps its project, Way 2 never has one and is request-only until confirmed', () => {
  const w1 = lib.newJoinState(1, { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard' }, []);
  assert.deepEqual(lib.joinRunOptions(w1), { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard', home: null, requestOnly: false, waitSeconds: 1200 });
  assert.equal(lib.joinRunOptions({ ...w1, project: null }).project, null);
  const w2 = lib.newJoinState(2, { code: 'rj1.y', github: 'jonathan-gh', person: 'jonathan-codex', project: '/never/used', file: 'f.json' }, []);
  assert.equal(lib.joinRunOptions(w2).project, null);          // a found invite never passes a project, whatever the state holds
  assert.equal(lib.joinRunOptions(w2).requestOnly, true);
  assert.equal(lib.joinRunOptions({ ...w2, confirmed: true }).requestOnly, false);
});

test('set-aside clears the join and adds its invite file to refused (once)', () => {
  const w2 = { ...lib.newJoinState(2, { code: 'rj1.y', github: 'g', person: 'p', file: 'f.json' }, ['old.json']), home: '/h' };
  const cleared = lib.setAsideJoinState(w2);
  assert.deepEqual(cleared, lib.emptyJoinState(['old.json', 'f.json']));
  assert.deepEqual(lib.setAsideJoinState({ ...w2, refused: ['f.json', 'old.json'] }).refused, ['old.json', 'f.json']);
  assert.equal(lib.resumeDecision(cleared), 'none');
});

test('a refused invite file is not offered again; the newest of the rest is', () => {
  const inv = (name, made, person = 'jonathan-codex') => ({ code: `rj1.${name}`, github: 'jonathan-gh', person, owner: null, made_at: made, file: `/h/no-project/shared/invites/${name}.json` });
  const found = { on: true, shared: '/h/no-project/shared', invites: [inv('c', '2026-12-09T12:00:00Z'), inv('b', '2026-12-09T11:00:00Z'), inv('a', '2026-12-09T10:00:00Z')] };
  assert.equal(lib.pickInvite(found, []).name, 'c.json');
  assert.equal(lib.pickInvite(found, ['c.json']).name, 'b.json');
  assert.equal(lib.pickInvite(found, ['c.json', 'b.json', 'a.json']), null);
  assert.equal(lib.pickInvite({ invites: [] }, []), null);
  assert.equal(lib.pickInvite({ on: false, shared: null, invites: [] }, []), null);
  assert.equal(lib.pickInvite(null, []), null);
  assert.equal(lib.pickInvite({ invites: [{ code: 5, file: 'x', person: 'p' }, null, 'x'] }, []), null);   // malformed entries are skipped
  assert.equal(lib.pickInvite({ invites: [inv('a', '2026-12-09T10:00:00Z'), inv('z', '2026-12-09T10:00:00Z')] }, []).name, 'a.json'); // a tie keeps the order given
});

test('a pasted line: a refusal keeps its line; GitHub login and person are required; the login is the app’s own (any case)', () => {
  const ok = { ok: true, code: 'rj1.x', github: 'Jonathan-GH', person: 'jonathan-opencode', copy: 'clipboard' };
  const me = { login: 'jonathan-gh' };
  assert.deepEqual(lib.joinLineVerdict({ ok: false, reason: 'That is too long.' }, me), { ok: false, reason: 'That is too long.' });
  assert.match(lib.joinLineVerdict({ ...ok, github: null, person: null }, me).reason, /Ask the owner for an invite made with your GitHub login, or run the line in Terminal/);
  assert.equal(lib.joinLineVerdict({ ...ok, person: null }, me).ok, false);
  const out = lib.joinLineVerdict(ok, me);
  assert.deepEqual(out, { ok: true, code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', copy: 'clipboard', owner: null });
  assert.equal(lib.joinLineVerdict({ ...ok, owner: 'matthew' }, me).owner, 'matthew');   // the owner's person name, when the line's parse knows it
  const signedOut = lib.joinLineVerdict(ok, null);
  assert.equal(signedOut.ok, false); assert.equal(signedOut.signIn, true);
  const other = lib.joinLineVerdict({ ...ok, github: 'emma-gh' }, me);
  assert.equal(other.ok, false); assert.equal(other.signIn, undefined); assert.match(other.reason, /emma-gh.*jonathan-gh/);
  assert.equal(lib.joinLineVerdict(undefined, me).ok, false);
});

test('the IPC argument checks: types, lengths, absolute folders, plain file names', () => {
  const c = lib.joinCheck;
  assert.ok(c.line('rj1.x --github a --person b')); assert.ok(!c.line('')); assert.ok(!c.line(5)); assert.ok(!c.line('x'.repeat(4097))); assert.ok(!c.line('a\0b'));
  assert.ok(c.folder(null)); assert.ok(c.folder('/Users/jonathan/Clipboard')); assert.ok(!c.folder('rel/dir')); assert.ok(!c.folder('')); assert.ok(!c.folder({})); assert.ok(!c.folder('/a\0b'));
  assert.ok(c.fileName('jonathan-gh.abc_1.json')); for (const bad of ['../x.json', 'a/b.json', '', '..', '.', 'a b.json', 7, null, 'x'.repeat(301)]) assert.ok(!c.fileName(bad), String(bad));
});

test('the self-test overrides work only unpackaged and are ignored when packaged', () => {
  assert.equal(lib.testJoinScript({ RELATE_DESKTOP_TEST_JOIN: '/r/desktop/test/standin/join.js' }, false), '/r/desktop/test/standin/join.js');
  assert.equal(lib.testJoinScript({ RELATE_DESKTOP_TEST_JOIN: '/r/desktop/test/standin/join.js' }, true), null);
  for (const bad of [undefined, '', 'join.js', '/r/join.py', '/r/a\0.js']) assert.equal(lib.testJoinScript({ RELATE_DESKTOP_TEST_JOIN: bad }, false), null, String(bad));
  const env = { RELATE_DESKTOP_SELFTEST: '/x.png', RELATE_DESKTOP_SELFTEST_JOIN_LINE: 'rj1.x --github jonathan-gh --person jonathan-opencode' };
  assert.equal(lib.selfTestJoinLine(env, false), env.RELATE_DESKTOP_SELFTEST_JOIN_LINE);
  assert.equal(lib.selfTestJoinLine(env, true), null);
  assert.equal(lib.selfTestJoinLine({ RELATE_DESKTOP_SELFTEST_JOIN_LINE: env.RELATE_DESKTOP_SELFTEST_JOIN_LINE }, false), null);   // not a self-test
  assert.equal(lib.selfTestJoinLine({ ...env, RELATE_DESKTOP_SELFTEST_JOIN_LINE: '' }, false), null);
  const until = { RELATE_DESKTOP_SELFTEST: '/x.png' };
  assert.equal(lib.selfTestUntil({ ...until, RELATE_DESKTOP_SELFTEST_UNTIL: 'join.html' }, false), 'join.html');
  assert.equal(lib.selfTestUntil({ ...until, RELATE_DESKTOP_SELFTEST_UNTIL: 'none.html' }, false), 'none.html');
  assert.equal(lib.selfTestUntil({ ...until, RELATE_DESKTOP_SELFTEST_UNTIL: 'join.html' }, true), null);
});

test('node is found on a PATH string by an injected file test; relative entries are skipped', () => {
  const d = path.delimiter;
  const usr = path.resolve('/usr/bin'); const opt = path.resolve('/opt/bin');
  const have = new Set([path.join(opt, 'node')]);
  assert.equal(lib.findOnPath('node', [usr, opt].join(d), (f) => have.has(f)), path.join(opt, 'node'));
  assert.equal(lib.findOnPath('node', [usr, 'bin', ''].join(d), (f) => have.has(f)), null);
  assert.equal(lib.findOnPath('node', undefined, () => true), null);
});

// Y2-2: the answers kept in join-state.json and sent to `join --answer`
test('join-state.json keeps answers only as {opencode?, sentences?, sentences_agents?} of "yes" or "no"; the runner gets them; offers are pending until answered', () => {
  const base = { way: 1, code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard', finished: false };
  assert.deepEqual(lib.normalizeJoinState({ ...base, answers: { sentences: 'no', opencode: 'yes' } }).answers, { opencode: 'yes', sentences: 'no' });
  for (const bad of [{ opencode: 'maybe' }, { opencode: 'yes', extra: 'yes' }, { other: 'yes' }, {}, [], 'yes', 7, null, { opencode: true }]) assert.equal(lib.normalizeJoinState({ ...base, answers: bad }).answers, null, JSON.stringify(bad));
  assert.equal(lib.emptyJoinState().answers, null);
  assert.deepEqual(lib.joinCheck.answers({ opencode: 'yes' }), { opencode: 'yes' });
  assert.deepEqual(lib.joinCheck.answers({ sentences_agents: 'no', opencode: 'yes', sentences: 'yes' }), { opencode: 'yes', sentences: 'yes', sentences_agents: 'no' });
  for (const bad of [{ opencode: 'maybe' }, { sentences: 'yes', x: 'no' }, { sentences_agents: 'maybe' }, {}, [], null, 'yes', undefined]) assert.equal(lib.joinCheck.answers(bad), null, JSON.stringify(bad));
  const w1 = lib.newJoinState(1, base, []);
  assert.equal('answers' in lib.joinRunOptions(w1), false);                    // no answers: the options are as before
  assert.deepEqual(lib.joinRunOptions({ ...w1, answers: { opencode: 'no' } }).answers, { opencode: 'no' });
  const offers = [{ key: 'opencode', kind: 'opencode', text: 't' }];
  assert.equal(lib.offersPending(offers, w1), true);
  assert.equal(lib.offersPending(offers, { ...w1, answers: { opencode: 'yes' } }), false);
  assert.equal(lib.offersPending([{ kind: 'opencode', text: 't' }], w1), false);          // an offer with no key cannot be answered
  assert.equal(lib.offersPending([], w1), false);
  assert.equal(lib.offersPending(undefined, w1), false);
  assert.equal(lib.resumeDecision({ ...w1, answers: { opencode: 'yes' } }), 'wait');   // a relaunch mid-way runs the join again, with the answers
});

// Fix-2 finding 2 and 8: the decision main makes at Ready, as a pure helper
test('offersPending: an offer that first appears on a rerun is pending though the earlier ones are answered', () => {
  const w1 = { ...lib.newJoinState(1, { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard' }, []), answers: { opencode: 'yes', sentences: 'yes' } };
  const first = [{ key: 'opencode', kind: 'opencode' }, { key: 'sentences', kind: 'sentences' }];
  assert.equal(lib.offersPending(first, w1), false);
  assert.equal(lib.offersPending([...first, { key: 'sentences_agents', kind: 'sentences' }], w1), true);
  assert.equal(lib.offersPending([...first, { key: 'sentences_agents', kind: 'sentences' }], { ...w1, answers: { ...w1.answers, sentences_agents: 'no' } }), false);
  assert.equal(lib.offersPending([{ key: 'other', kind: 'x' }], w1), false);
});

test('joinReadyStep: none unless the join is unfinished and at Ready; then offers, wrote or finish', () => {
  const live = lib.newJoinState(1, { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard' }, []);
  const offer = { key: 'sentences', kind: 'sentences', text: 't' };
  const ready = { phase: 'ready', offers: [], wrote: [] };
  assert.equal(lib.joinReadyStep({ ...ready, phase: 'waiting' }, live), 'none');
  assert.equal(lib.joinReadyStep(ready, { ...live, finished: true }), 'none');
  assert.equal(lib.joinReadyStep(ready, lib.emptyJoinState()), 'none');
  assert.equal(lib.joinReadyStep(ready, live), 'finish');
  assert.equal(lib.joinReadyStep({ phase: 'ready' }, live), 'finish');                       // an older state with no lists at all
  assert.equal(lib.joinReadyStep({ ...ready, offers: [offer] }, live), 'offers');
  assert.equal(lib.joinReadyStep({ ...ready, offers: [offer] }, { ...live, answers: { sentences: 'yes' } }), 'finish');
  assert.equal(lib.joinReadyStep({ ...ready, offers: [offer] }, { ...live, answers: { opencode: 'yes' } }), 'offers');   // a new offer on a rerun is asked, not dropped
  assert.equal(lib.joinReadyStep({ ...ready, wrote: ['Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.'] }, { ...live, answers: { sentences: 'yes' } }), 'wrote');
  assert.equal(lib.joinReadyStep({ ...ready, offers: [offer], wrote: ['x'] }, live), 'offers');   // asking comes first
});

test('joinReadyStep and keptWrote: lines kept from earlier reruns win over "finish", also after a relaunch, and offers still come first', () => {
  const live = lib.newJoinState(1, { code: 'rj1.x', github: 'jonathan-gh', person: 'jonathan-opencode', project: '/p/clipboard' }, []);
  const offer = { key: 'sentences', kind: 'sentences', text: 't' };
  const plugin = 'Wrote the OpenCode plugin to /p/clipboard/.opencode/plugins/relate.ts. Commit that file.';
  const kept = { ...live, wrote: [plugin], answers: { opencode: 'yes' } };
  // a rerun writes only the newly answered file and a new offer is pending: the offer is asked, the kept line stays
  assert.equal(lib.joinReadyStep({ phase: 'ready', offers: [offer], wrote: [] }, kept), 'offers');
  assert.deepEqual(lib.keptWrote(kept, ['Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.']), [plugin, 'Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.']);
  // the next rerun writes nothing and a relaunch resumes it: the kept line still shows at 'wrote'
  assert.equal(lib.joinReadyStep({ phase: 'ready', offers: [], wrote: [] }, kept), 'wrote');
  assert.deepEqual(lib.keptWrote(kept, []), [plugin]);
  assert.deepEqual(lib.keptWrote(kept, [plugin]), [plugin]);                 // a line already kept is not kept twice
  // opening the team page, or a new join, clears them
  assert.deepEqual(lib.endedJoinState(kept, true).wrote, []);
  assert.deepEqual(lib.newJoinState(1, { code: 'rj1.y' }, []).wrote, []);
  assert.equal(lib.joinReadyStep({ phase: 'ready', offers: [], wrote: [] }, lib.endedJoinState(kept, true)), 'none');
});

test('join-state.json: `wrote` is kept as text only, at most 10 lines, each cut to 500 characters', () => {
  const lines = ['ok line', '', 7, null, { text: 'x' }, 'y'.repeat(900), ...Array.from({ length: 12 }, (_, i) => `line ${i}`)];
  const n = lib.normalizeJoinState({ way: 1, code: 'rj1.x', finished: false, wrote: lines });
  assert.equal(n.wrote.length, 10);
  assert.equal(n.wrote[0], 'ok line');
  assert.equal(n.wrote[1].length, 500);
  assert.deepEqual(lib.normalizeJoinState({ way: 1, code: 'rj1.x', wrote: 'nope' }).wrote, []);
  assert.deepEqual(lib.normalizeJoinState({ way: 1, code: 'rj1.x' }).wrote, []);        // an older file has none
  const many = lib.keptWrote({ wrote: lines.filter((l) => typeof l === 'string' && l) }, Array.from({ length: 12 }, (_, i) => `more ${i}`));
  assert.equal(many.length, 10);
  assert.ok(many.every((l) => l.length <= 500));
});

// ---- the integration fixes: the page a team copy opens on, and the judge's own copy ----
test('homeUrl: only the two known pages are opened by hash; a judge copy opens on Product', () => {
  assert.equal(lib.homeUrl(8800, { kind: 'start' }), 'http://localhost:8800/');
  assert.equal(lib.homeUrl(8800, { kind: 'start' }, '#/first-plan'), 'http://localhost:8800/#/first-plan');
  assert.equal(lib.homeUrl(8800, { kind: 'start' }, '#/product'), 'http://localhost:8800/#/product');
  for (const bad of ['#/talk', 'first-plan', '#/first-plan/../x', '#/product?x=1', 'http://evil.example/', '', null, undefined, 7, {}]) assert.equal(lib.homeUrl(8800, { kind: 'start' }, bad), 'http://localhost:8800/', String(bad));
  assert.equal(lib.homeUrl(8800, { kind: 'judge' }), 'http://localhost:8800/#/product');
  assert.equal(lib.homeUrl(8800, { kind: 'judge' }, '#/first-plan'), 'http://localhost:8800/#/first-plan');
  assert.deepEqual(lib.HOME_HASHES, ['#/first-plan', '#/product']);
});

test('needsPersonCheck: a viewed judge copy has none; an owned judge copy with a GitHub person has the usual one', () => {
  const me = { login: 'emma-gh' };
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, me, false), true);
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, null, false), false);
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, me, true), false);
  assert.equal(lib.needsPersonCheck({ kind: 'judge', person: 'judge' }, me, false), false);                                  // the viewer
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: false, person: 'emma-gh' }, me, false), false);
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: true, person: 'emma-gh' }, me, false), true);                  // the judge's own
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: true, person: 'emma-gh' }, me, true), false);                  // not signed in this run
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: true, person: null }, me, false), false);                      // owned, no GitHub person
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: true, person: 'judge' }, me, false), true);   
  assert.equal(lib.needsPersonCheck({ kind: 'judge', owned: true, person: 'emma-gh' }, null, false), false);
});
