'use strict';
// The no-copy page's and the join page's own scripts, run in node against a stand-in document and a fake `relateSetup`
// (the real scripts from pages/none.html and pages/join.html, so what a click does is tested, not just read).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const lib = require('../lib.js');

const PAGES = path.join(__dirname, '..', 'pages');
const FIXTURE = path.join(__dirname, 'fixtures', 'none-before.txt');
const BLOCKS = new Set(['p', 'li', 'ul', 'ol', 'h1', 'h2', 'div', 'button', 'body', 'label']);
const VOID = new Set(['meta', 'br', 'input', 'img', 'hr', 'link']);
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this._text = ''; this.textSet = false; this.children = []; this.value = ''; this.disabled = false; this.handlers = {}; this.attrs = {}; }
  get textContent() { return this.textSet ? this._text : this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.textSet = true; this.children = []; }
  append(...nodes) { this.textSet = false; this.children.push(...nodes); }
  appendChild(n) { this.append(n); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }
  focus() {}
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

// A page's script against a stand-in document built from its own html (ids and `hidden` attributes) and a fake clock.
function makePage(file, api = {}) {
  const html = fs.readFileSync(path.join(PAGES, file), 'utf8');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const els = {};
  for (const m of html.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  let now = 0;
  const timers = [];
  const calls = [];
  const fake = new Proxy({ ...api }, { get: (t, k) => (k in t ? t[k] : (...a) => { calls.push([k, ...a]); return Promise.resolve(null); }) });
  const wrapped = new Proxy(fake, { get: (t, k) => { const f = t[k]; return typeof f === 'function' && k in api ? (...a) => { calls.push([k, ...a]); return f(...a); } : f; } });
  const ctx = vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: () => new El(null, false), createTextNode: (s) => String(s) },
    window: { relateSetup: wrapped, addEventListener() {} },
    setTimeout: (fn, ms) => { timers.push({ fn, at: now + ms }); return timers.length; }, clearTimeout() {},
  });
  vm.runInContext(script, ctx);
  return {
    els, calls, html,
    async advance(ms) { now += ms; for (let i = 0; i < 20; i++) { const due = timers.filter((t) => t.at <= now); if (!due.length) break; for (const t of due) { timers.splice(timers.indexOf(t), 1); t.fn(); } await flush(); } await flush(); },
    async settle() { await flush(); await flush(); await flush(); },
    called: (name) => calls.filter((c) => c[0] === name),
  };
}

// What a person sees: the page's html with hidden elements dropped and the script's own text put in place, one block per line.
function render(page) {
  const body = page.html.replace(/<script>[\s\S]*<\/script>/, '').replace(/<style>[\s\S]*<\/style>/, '').replace(/<!--[\s\S]*?-->/g, '').replace(/<!doctype[^>]*>/i, '');
  const out = [];
  let line = '';
  const flushLine = () => { const t = line.replace(/\s+/g, ' ').trim(); if (t) out.push(t); line = ''; };
  const stack = [];
  let skipFrom = null;
  const re = /<(\/?)(\w+)([^>]*)>|([^<]+)/g;
  let m;
  while ((m = re.exec(body))) {
    if (m[4] !== undefined) { if (skipFrom === null) line += m[4].replace(/&rsquo;/g, '’').replace(/&hellip;/g, '…'); continue; }
    const [, close, tag, attrs] = m;
    if (BLOCKS.has(tag)) flushLine();
    if (close) {
      if (VOID.has(tag)) continue;
      const top = stack.pop();
      if (top && skipFrom === stack.length) skipFrom = null;
      continue;
    }
    if (VOID.has(tag)) { if (skipFrom === null && tag === 'input') line += `[input ${/\sid="([^"]+)"/.exec(attrs)?.[1] || ''}]`; continue; }
    const id = /\sid="([^"]+)"/.exec(attrs);
    const el = id ? page.els[id[1]] : null;
    const hidden = el ? el.hidden : /(^|\s)hidden(\s|$|=)/.test(attrs);
    stack.push(tag);
    if (skipFrom === null) {
      if (hidden) skipFrom = stack.length - 1;
      else if (el && (el.textSet || el.children.length)) { flushLine(); line += el.textContent; skipFrom = stack.length - 1; }
    }
  }
  flushLine();
  const title = /<title>([^<]*)<\/title>/.exec(page.html);
  return `title: ${title ? title[1] : ''}\n${out.join('\n')}\n`;
}

const NONE_API = (identity, switchOn = false) => ({
  state: async () => ({ identity }),
  commands: async () => lib.noCopyCommands(identity ? identity.login : null),
  hasCopy: async () => false,
  joinSwitches: async () => ({ join_paths: switchOn }),
});
const ME = { login: 'jonathan-gh', fingerprint: 'aaaa bbbb cccc dddd' };

async function renderNone(identity, extra = {}) {
  const page = makePage('none.html', { ...NONE_API(identity), ...extra });
  await page.settle();
  await page.advance(9000);
  return { text: render(page), page };
}

// B2-2: with `join_paths` off the no-copy page shows exactly what it showed at the seam (fixtures/none-before.txt, rendered from
// the page before this build changed it) and asks main for no invite
test('with join_paths off the no-copy page is exactly as it was at the seam, and looks for no invite', async () => {
  const a = await renderNone(null);
  const b = await renderNone(ME);
  assert.equal(`== signed out\n${a.text}== signed in\n${b.text}`, fs.readFileSync(FIXTURE, 'utf8'));
  for (const r of [a, b]) {
    assert.deepEqual(r.page.called('joinInvites'), []);
    assert.deepEqual(r.page.called('joinTestLine'), []);
    assert.equal(r.page.els.joinpaths.hidden, true);
  }
});

// a stand-in for `parse-line`: three kinds of pasted text
const parseLine = (text) => {
  if (text === 'junk') return { ok: false, reason: 'That is not a line the owner’s invite makes.' };
  const g = /--github (\S+)/.exec(text); const p = /--person (\S+)/.exec(text);
  return { ok: true, code: 'rj1.abc', github: g ? g[1] : null, person: p ? p[1] : null, copy: 'clipboard-copy' };
};
const joinLineVia = (identity, started) => async (line, project) => {
  const v = lib.joinLineVerdict(parseLine(line), identity);
  if (v.ok) started.push({ line, project });
  return v;
};

async function onePage(identity, extra = {}) {
  const started = [];
  const page = makePage('none.html', { ...NONE_API(identity, true), joinInvites: async () => ({ invite: null, shared: null, reason: null }), joinTestLine: async () => null,
    joinLine: joinLineVia(identity, started), ...extra });
  await page.settle();
  return { page, started };
}
const paste = async (page, text) => { page.els.line.value = text; page.els.join.onclick(); await page.settle(); };

// B2-1: Way 1 on the no-copy page
test('Way 1: a refused paste shows its one line; an empty box asks for the line; nothing starts', async () => {
  const { page, started } = await onePage(ME);
  assert.equal(page.els.joinpaths.hidden, false);
  await paste(page, 'junk');
  assert.equal(page.els.joinmsg.hidden, false);
  assert.equal(page.els.joinmsg.textContent, 'That is not a line the owner’s invite makes.');
  await paste(page, '   ');
  assert.match(page.els.joinmsg.textContent, /Paste the line/);
  assert.deepEqual(started, []);
});

test('Way 1: a line without --github is refused in one line that says to ask for an invite or use Terminal', async () => {
  const { page, started } = await onePage(ME);
  await paste(page, '~/Relate/join rj1.abc');
  assert.match(page.els.joinmsg.textContent, /no GitHub login/);
  assert.match(page.els.joinmsg.textContent, /invite made with your GitHub login/);
  assert.match(page.els.joinmsg.textContent, /Terminal/);
  assert.deepEqual(started, []);
});

test('Way 1: the GitHub login must be the app’s own (case does not matter); not signed in offers the sign-in; another login is refused', async () => {
  let r = await onePage(ME);
  await paste(r.page, '~/All-Nighter/join rj1.abc --github Jonathan-GH --person jonathan-opencode');
  assert.equal(r.page.els.joinmsg.hidden, true);
  assert.deepEqual(r.started, [{ line: '~/All-Nighter/join rj1.abc --github Jonathan-GH --person jonathan-opencode', project: null }]);
  r = await onePage(ME);
  await paste(r.page, '~/All-Nighter/join rj1.abc --github emma-gh --person emma-claude');
  assert.match(r.page.els.joinmsg.textContent, /emma-gh/);
  assert.match(r.page.els.joinmsg.textContent, /signed in as jonathan-gh/);
  assert.equal(r.page.els.signin.hidden, true);
  assert.deepEqual(r.started, []);
  r = await onePage(null);
  await paste(r.page, '~/All-Nighter/join rj1.abc --github jonathan-gh --person jonathan-opencode');
  assert.match(r.page.els.joinmsg.textContent, /Sign in to GitHub in this app as jonathan-gh/);
  assert.equal(r.page.els.signin.hidden, false);
  r.page.els.signin.onclick();
  assert.equal(r.page.called('joinSignIn').length, 1);
  assert.deepEqual(r.started, []);
});

test('Way 1: the chosen project folder is shown and passed; none chosen passes null', async () => {
  const { page, started } = await onePage(ME, { joinChooseFolder: async () => '/Users/jonathan/Clipboard' });
  assert.equal(page.els.folder.textContent, 'No folder chosen.');
  await page.els.choose.onclick(); await page.settle();
  assert.equal(page.els.folder.textContent, '/Users/jonathan/Clipboard');
  await paste(page, 'rj1.abc --github jonathan-gh --person jonathan-opencode');
  assert.equal(started[0].project, '/Users/jonathan/Clipboard');
});

test('Way 1: a self-test line is submitted by the page itself', async () => {
  const { page, started } = await onePage(ME, { joinTestLine: async () => 'rj1.abc --github jonathan-gh --person jonathan-opencode' });
  assert.equal(page.els.line.value, 'rj1.abc --github jonathan-gh --person jonathan-opencode');
  assert.equal(started.length, 1);
});

// B2-1: Way 2, the invite finder
const INVITES = [
  { code: 'rj1.old', github: 'jonathan-gh', person: 'jonathan-opencode', owner: 'Matthew', made_at: '2026-12-08T10:00:00Z', file: '/h/no-project/shared/invites/jonathan-gh.old.json' },
  { code: 'rj1.new', github: 'jonathan-gh', person: 'jonathan-codex', owner: '<img src=x onerror=alert(1)>', made_at: '2026-12-09T10:00:00Z', file: '/h/no-project/shared/invites/jonathan-gh.new.json' },
];
test('Way 2: the newest invite shows its person, the owner’s own words as text, the shared folder path and the Join button', async () => {
  const found = { on: true, shared: '/h/no-project/shared', invites: INVITES };
  const asked = [];
  const { page } = await onePage(ME, { joinInvites: async () => { asked.push(1); const i = lib.pickInvite(found, []); return { invite: { person: i.person, owner: i.owner, file: i.name }, shared: found.shared, reason: null }; },
    joinFound: async (file) => { asked.push(file); return { ok: true }; } });
  await page.advance(0);
  assert.equal(page.els.found.hidden, false);
  assert.equal(page.els.foundwho.textContent, 'Your owner invited you as jonathan-codex.');
  assert.equal(page.els.foundowner.textContent, 'From the invite, in the owner’s own words: “<img src=x onerror=alert(1)>”');
  assert.equal(page.els.foundshared.textContent, '/h/no-project/shared');
  assert.match(page.els.foundlink.textContent, /links this folder/);
  await page.els.foundjoin.onclick(); await page.settle();
  assert.deepEqual(asked.slice(-1), ['jonathan-gh.new.json']);
  const before = asked.length;
  await page.advance(4100);
  assert.ok(asked.length > before, 'it looks again every 4 seconds');
});

test('Way 2: no invite hides the block; a refused start shows its line under the invite', async () => {
  const { page } = await onePage(ME);
  await page.advance(0);
  assert.equal(page.els.found.hidden, true);
  const two = await onePage(ME, { joinInvites: async () => ({ invite: { person: 'jonathan-codex', owner: null, file: 'a.json' }, shared: '/s', reason: null }), joinFound: async () => ({ ok: false, reason: 'That invite is not there any more. Look again.' }) });
  await two.page.advance(0);
  assert.equal(two.page.els.foundowner.hidden, true);
  await two.page.els.foundjoin.onclick(); await two.page.settle();
  assert.equal(two.page.els.foundmsg.textContent, 'That invite is not there any more. Look again.');
});

// B2-1: the join page
const STATE = { way: 1, confirmed: false, github: 'jonathan-gh', person: 'jonathan-opencode', project: null, phase: 'waiting', keyId: 'abcd1234efgh5678', grouped: 'abcd 1234 efgh 5678',
  shared: '/h/no-project/shared', admitted: false, lines: [], error: null, stoppedWaiting: false, ownFingerprint: 'aaaa bbbb cccc dddd', notice: null };
async function joinPage(state, extra = {}) {
  const box = { state };
  const page = makePage('join.html', { joinState: async () => box.state, joinMatch: async () => ({ ok: true }), joinNoMatch: async () => ({ ok: true }), joinWaitAgain: async () => ({ ok: true }), joinBack: async () => {}, ...extra });
  await page.settle();
  page.box = box;
  page.next = async (patch) => { box.state = { ...box.state, ...patch }; await page.advance(600); };
  return page;
}
const buttons = (page) => ['match', 'nomatch', 'again', 'back'].filter((id) => !page.els[id].hidden);

test('join page: the key id shows grouped, with the line to read it by voice, the app’s own fingerprint, the step and the shared folder', async () => {
  const page = await joinPage(STATE);
  assert.equal(page.els.keyblock.hidden, false);
  assert.equal(page.els.keyid.textContent, 'abcd 1234 efgh 5678');
  assert.equal(page.els.keyhead.textContent, 'Read this key id to the owner by voice or video.');
  assert.equal(page.els.own.textContent, 'Your app’s own key fingerprint: aaaa bbbb cccc dddd');
  assert.match(page.els.step.textContent, /Waiting for the owner/);
  assert.equal(page.els.shared.textContent, '/h/no-project/shared');
  assert.deepEqual(buttons(page), []);                       // Way 1 waits by itself: no buttons
  await page.next({ admitted: true });
  assert.match(page.els.step.textContent, /The owner said yes/);
});

test('join page, Way 2: both buttons only after `requested`; It matches runs the wait-mode join; It does not match calls set-aside and shows the one line', async () => {
  const page = await joinPage({ ...STATE, way: 2, phase: 'waiting' });
  assert.deepEqual(buttons(page), []);                       // not yet requested: nothing to press
  await page.next({ phase: 'requested' });
  assert.deepEqual(buttons(page), ['match', 'nomatch']);
  assert.equal(page.els.match.textContent, 'It matches');
  assert.equal(page.els.nomatch.textContent, 'It does not match');
  await page.els.match.onclick(); await page.settle();
  assert.equal(page.called('joinMatch').length, 1);
  assert.equal(page.called('joinNoMatch').length, 0);
  await page.next({ confirmed: true, phase: 'waiting' });
  assert.deepEqual(buttons(page), []);                       // confirmed: back to waiting
  const other = await joinPage({ ...STATE, way: 2, phase: 'requested' });
  await other.els.nomatch.onclick(); await other.settle();
  assert.equal(other.called('joinNoMatch').length, 1);
  assert.equal(other.called('joinMatch').length, 0);
  await other.next({ way: null, notice: 'Ask the owner for the join line and paste it on the first page instead.' });
  assert.equal(other.els.note.textContent, 'Ask the owner for the join line and paste it on the first page instead.');
  assert.deepEqual(buttons(other), ['back']);
  assert.equal(other.els.keyblock.hidden, true);
});

test('join page: a join that stopped waiting offers Wait again; any other failure shows its line and Back only', async () => {
  const page = await joinPage({ ...STATE, phase: 'failed', error: 'The owner did not answer in time.', stoppedWaiting: true });
  assert.equal(page.els.step.textContent, 'The owner did not answer in time.');
  assert.deepEqual(buttons(page), ['again', 'back']);
  assert.equal(page.els.again.textContent, 'Wait again');
  await page.els.again.onclick(); await page.settle();
  assert.equal(page.called('joinWaitAgain').length, 1);
  const other = await joinPage({ ...STATE, phase: 'failed', error: 'The join stopped before it finished (exit code 1).', stoppedWaiting: false });
  assert.deepEqual(buttons(other), ['back']);
  other.els.back.onclick();
  assert.equal(other.called('joinBack').length, 1);
});

test('every value a child or the server supplies is set as text, never as markup', async () => {
  const bad = '<img src=x onerror=alert(1)>';
  const page = await joinPage({ ...STATE, way: 2, phase: 'requested', grouped: bad, ownFingerprint: bad, shared: bad, lines: [bad, bad], error: bad });
  for (const id of ['keyid', 'own', 'shared', 'lines']) assert.ok(page.els[id].textContent.includes(bad), id);
  await page.next({ phase: 'failed' });
  assert.equal(page.els.step.textContent, bad);
  assert.equal(page.els.lines.textContent, `${bad}\n${bad}`);
  // the stand-in document throws on any innerHTML write, so reaching here means none happened; and the scripts never name it
  for (const f of ['none.html', 'join.html']) assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(fs.readFileSync(path.join(PAGES, f), 'utf8')), f);
});

test('join page: only the last few lines show', async () => {
  const page = await joinPage({ ...STATE, lines: ['1', '2', '3', '4', '5', '6', '7'] });
  assert.equal(page.els.lines.textContent, '3\n4\n5\n6\n7');
});

// Y2-3: the offers step on the join page
const OFFERS = [
  { key: 'opencode', kind: 'opencode', text: 'Add the OpenCode plugin to this project? It writes /p/clipboard/.opencode/plugins/relate.ts.', why: 'OpenCode was found on this laptop.', file: '/p/clipboard/.opencode/plugins/relate.ts' },
  { key: 'sentences', kind: 'sentences', text: 'Add these sentences to /p/clipboard/CLAUDE.md?', file: '/p/clipboard/CLAUDE.md', sentences: ['Ask the person before you change a shared file.', 'Say what you did in one line.'] },
];
const AGENTS_OFFER = { key: 'sentences_agents', kind: 'sentences', text: 'Add these sentences to /p/clipboard/AGENTS.md? This applies only if the OpenCode plugin is written too.', file: '/p/clipboard/AGENTS.md', sentences: ['Ask the person before you change a shared file.', 'Say what you did in one line.'] };
const READY = { ...STATE, phase: 'ready', admitted: true, project: '/p/clipboard', offers: OFFERS };
const find = (el, id) => { if (!el || typeof el === 'string') return null; if (el.id === id) return el; for (const c of el.children) { const f = find(c, id); if (f) return f; } return null; };
const allText = (el) => (typeof el === 'string' ? el : el.textContent);

test('join page: a ready join with offers shows each offer with Yes and No, not the team page line; Done only once each has an answer', async () => {
  const page = await joinPage(READY);
  await page.advance(600);
  assert.equal(page.els.offers.hidden, false);
  assert.equal(page.els.step.hidden, true);                  // no "Opening your team page…"
  assert.doesNotMatch(page.els.offers.textContent, /Opening your team page/);
  const text = page.els.offers.textContent;
  for (const t of ['Add the OpenCode plugin to this project?', '.opencode/plugins/relate.ts', 'OpenCode was found on this laptop.', 'Add these sentences to /p/clipboard/CLAUDE.md?', 'Ask the person before you change a shared file.', 'Say what you did in one line.']) assert.ok(text.includes(t), t);
  for (const id of ['offer-opencode-yes', 'offer-opencode-no', 'offer-sentences-yes', 'offer-sentences-no']) assert.ok(find(page.els.offers, id), id);
  assert.equal(find(page.els.offers, 'offer-opencode-yes').textContent, 'Yes');
  assert.equal(find(page.els.offers, 'offer-opencode-no').textContent, 'No');
  assert.equal(page.els.done.hidden, true);
  find(page.els.offers, 'offer-opencode-yes').onclick(); await page.advance(600);
  assert.equal(page.els.done.hidden, true);                  // one still unanswered
  find(page.els.offers, 'offer-sentences-no').onclick(); await page.advance(600);
  assert.equal(page.els.done.hidden, false);
  assert.equal(page.els.done.textContent, 'Done');
  assert.equal(page.called('joinAnswers').length, 0);        // nothing sent before Done
});

test('join page: Done sends exactly the answers given, and the page then follows the rerun to its own ready', async () => {
  const page = await joinPage(READY, { joinAnswers: async () => ({ ok: true }) });
  await page.advance(600);
  find(page.els.offers, 'offer-opencode-yes').onclick();
  find(page.els.offers, 'offer-sentences-no').onclick();
  find(page.els.offers, 'offer-opencode-no').onclick();      // a changed mind: the last press counts
  await page.advance(600);
  await page.els.done.onclick(); await page.settle();
  assert.equal(JSON.stringify(page.called('joinAnswers')), JSON.stringify([['joinAnswers', { opencode: 'no', sentences: 'no' }]]));
  await page.next({ phase: 'waiting', admitted: false, offers: [] });      // the rerun is running: no offers, the waiting line
  assert.equal(page.els.offers.hidden, true);
  assert.equal(page.els.done.hidden, true);
  assert.match(page.els.step.textContent, /Waiting for the owner/);
  await page.next({ phase: 'ready', offers: [] });                          // its ready with no offers: today's line (main opens the team page)
  assert.equal(page.els.offers.hidden, true);
  assert.equal(page.els.step.textContent, 'Done. Opening your team page…');
});

test('join page: with no offers a ready join shows today’s line and no offers block', async () => {
  const page = await joinPage({ ...STATE, phase: 'ready', admitted: true, offers: [] });
  assert.equal(page.els.offers.hidden, true);
  assert.equal(page.els.done.hidden, true);
  assert.equal(page.els.step.textContent, 'Done. Opening your team page…');
  const none = await joinPage({ ...STATE, phase: 'ready' });                 // an older state with no offers field at all
  assert.equal(none.els.offers.hidden, true);
});

test('join page: offer values are set as text, never as markup, and an unknown kind is not shown', async () => {
  const bad = '<img src=x onerror=alert(1)>';
  const page = await joinPage({ ...READY, offers: [{ key: 'opencode', kind: 'opencode', text: bad, why: bad }, { key: 'sentences', kind: 'sentences', text: bad, file: bad, sentences: [bad] }, { key: '__proto__', kind: '__proto__', text: 'nope' }, { kind: 'sentences', text: 'nokey' }] });
  await page.advance(600);
  assert.ok(page.els.offers.textContent.includes(bad));
  assert.ok(!page.els.offers.textContent.includes('nope') && !page.els.offers.textContent.includes('nokey'));
  assert.equal(page.els.offers.textContent.split(bad).length - 1, 5);
});

test('join page: the two sentence offers have their own ids and answers, so one Yes or No never answers both', async () => {
  const page = await joinPage({ ...READY, offers: [...OFFERS, AGENTS_OFFER] }, { joinAnswers: async () => ({ ok: true }) });
  await page.advance(600);
  for (const id of ['offer-sentences-yes', 'offer-sentences-no', 'offer-sentences_agents-yes', 'offer-sentences_agents-no']) assert.ok(find(page.els.offers, id), id);
  assert.ok(page.els.offers.textContent.includes('This applies only if the OpenCode plugin is written too.'));
  find(page.els.offers, 'offer-opencode-yes').onclick();
  find(page.els.offers, 'offer-sentences-yes').onclick(); await page.advance(600);
  assert.equal(page.els.done.hidden, true);                  // the AGENTS.md one is still unanswered
  assert.notEqual(find(page.els.offers, 'offer-sentences_agents-yes').className, 'chosen');
  find(page.els.offers, 'offer-sentences_agents-no').onclick(); await page.advance(600);
  assert.equal(page.els.done.hidden, false);
  await page.els.done.onclick(); await page.settle();
  assert.equal(JSON.stringify(page.called('joinAnswers')), JSON.stringify([['joinAnswers', { opencode: 'yes', sentences: 'yes', sentences_agents: 'no' }]]));
});

test('join page: after a No to the OpenCode plugin the AGENTS.md sentences are not asked', async () => {
  const page = await joinPage({ ...READY, offers: [...OFFERS, AGENTS_OFFER] }, { joinAnswers: async () => ({ ok: true }) });
  await page.advance(600);
  find(page.els.offers, 'offer-opencode-no').onclick();
  find(page.els.offers, 'offer-sentences-yes').onclick(); await page.advance(600);
  assert.equal(find(page.els.offers, 'offer-sentences_agents-yes'), null);
  assert.equal(page.els.done.hidden, false);
  await page.els.done.onclick(); await page.settle();
  assert.equal(JSON.stringify(page.called('joinAnswers')[0][1]), JSON.stringify({ opencode: 'no', sentences: 'yes' }));
});

test('join page: an offer that first appears on a later state is asked, with the earlier answers kept', async () => {
  const page = await joinPage(READY, { joinAnswers: async () => ({ ok: true }) });
  await page.advance(600);
  find(page.els.offers, 'offer-opencode-yes').onclick(); find(page.els.offers, 'offer-sentences-yes').onclick(); await page.advance(600);
  await page.next({ phase: 'ready', offers: [...OFFERS, AGENTS_OFFER] });
  assert.equal(page.els.offers.hidden, false);
  assert.equal(page.els.done.hidden, true);
  assert.equal(find(page.els.offers, 'offer-opencode-yes').className, 'chosen');
});

// Fix-2 finding 3: what was written where, then one button to the team page
test('join page: a rerun that wrote files shows each line as text with one button, not the team page line', async () => {
  const bad = '<img src=x onerror=alert(1)>';
  const lines = ['Wrote the OpenCode plugin to /p/clipboard/.opencode/plugins/relate.ts. Commit that file.', 'Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.', bad];
  let opened = 0;
  const page = await joinPage({ ...STATE, phase: 'ready', admitted: true, offers: [], wrote: lines }, { joinOpen: async () => { opened += 1; return { ok: true }; } });
  await page.advance(600);
  assert.equal(page.els.wrote.hidden, false);
  for (const l of lines) assert.ok(page.els.wrote.textContent.includes(l), l);
  assert.equal(page.els.step.hidden, true);
  assert.doesNotMatch(page.els.wrote.textContent, /Opening your team page/);
  assert.equal(page.els.offers.hidden, true);
  assert.equal(page.els.open.hidden, false);
  assert.equal(page.els.open.textContent, 'Open your team page');
  assert.deepEqual(buttons(page), []);                       // the join page's other buttons stay away
  assert.equal(opened, 0);
  await page.els.open.onclick(); await page.settle();
  assert.equal(opened, 1);
});

test('join page: with nothing written there is no wrote block and no open button', async () => {
  const page = await joinPage({ ...STATE, phase: 'ready', admitted: true, offers: [], wrote: [] });
  assert.equal(page.els.wrote.hidden, true);
  assert.equal(page.els.open.hidden, true);
  assert.equal(page.els.step.textContent, 'Done. Opening your team page…');
  const waiting = await joinPage({ ...STATE, phase: 'waiting', wrote: ['stale'] });      // lines count only at Ready
  assert.equal(waiting.els.wrote.hidden, true);
});

// the heading while the owner is to confirm (switch app_setup, the in-app confirmation)
test('join page: while waiting the heading says who is to confirm, with the key id and the app’s fingerprint the owner checks', async () => {
  const page = await joinPage({ ...STATE, appSetup: true });
  assert.equal(page.els.head.textContent, 'Waiting for your owner to confirm');
  assert.equal(page.els.keyid.textContent, 'abcd 1234 efgh 5678');
  assert.equal(page.els.own.textContent, 'Your app’s own key fingerprint: aaaa bbbb cccc dddd');
  await page.next({ owner: 'Matthew' });
  assert.equal(page.els.head.textContent, 'Waiting for Matthew to confirm');
  await page.next({ owner: '<img src=x onerror=alert(1)>' });
  assert.equal(page.els.head.textContent, 'Waiting for <img src=x onerror=alert(1)> to confirm');
  await page.next({ admitted: true });
  assert.equal(page.els.head.textContent, 'Joining the team');
  const choosing = await joinPage({ ...STATE, appSetup: true, way: 2, phase: 'requested' });   // Way 2 before "It matches": the person is to compare first
  assert.equal(choosing.els.head.textContent, 'Joining the team');
  await choosing.next({ confirmed: true });
  assert.equal(choosing.els.head.textContent, 'Waiting for your owner to confirm');
});

test('join page: with app_setup off the heading is always the old one, whoever the owner is', async () => {
  const page = await joinPage({ ...STATE, owner: 'Matthew' });
  assert.equal(page.els.head.textContent, 'Joining the team');
  await page.next({ phase: 'requested' });
  assert.equal(page.els.head.textContent, 'Joining the team');
  const off = await joinPage({ ...STATE, appSetup: false });
  assert.equal(off.els.head.textContent, 'Joining the team');
});

// the owner's name: parse-line's answer -> the verdict -> the kept join -> the join page's view -> the heading
test('join page: the owner parse-line names reaches the heading (with app_setup on) through the verdict and the kept join', async () => {
  const python = async () => JSON.stringify({ ok: true, code: 'rj1.abc', github: 'jonathan-gh', person: 'jonathan-opencode', copy: 'jonathan-m2', owner: 'Matthew' });   // the fake child's answer
  const verdict = lib.joinLineVerdict(JSON.parse(await python()), { login: 'jonathan-gh' });
  assert.equal(verdict.ok, true);
  assert.equal(verdict.owner, 'Matthew');
  const kept = lib.normalizeJoinState(lib.newJoinState(1, { code: verdict.code, github: verdict.github, person: verdict.person, owner: verdict.owner, project: null, copy: verdict.copy }, []));
  assert.equal(kept.owner, 'Matthew');
  const view = { ...STATE, owner: kept.owner, appSetup: true };
  assert.equal((await joinPage(view)).els.head.textContent, 'Waiting for Matthew to confirm');
  const none = lib.joinLineVerdict({ ok: true, code: 'rj1.abc', github: 'jonathan-gh', person: 'p' }, { login: 'jonathan-gh' });   // an older answer without an owner
  assert.equal((await joinPage({ ...STATE, owner: none.owner || null, appSetup: true })).els.head.textContent, 'Waiting for your owner to confirm');
});
