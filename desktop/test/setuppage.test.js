'use strict';
// The setup screens' pages (switch app_setup): the real scripts of pages/setup.html, pages/none.html (join-only mode) and
// pages/notadmitted.html, run in node against a stand-in document and a fake `relateSetup`, as joinpage.test.js does.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const flow = require('../setupflow.js');

const PAGES = path.join(__dirname, '..', 'pages');
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this._text = ''; this.children = []; this.value = ''; this.disabled = false; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...n) { this.children.push(...n); }
  appendChild(n) { this.children.push(n); }
  replaceChildren(...n) { this._text = ''; this.children = n; }
  setAttribute() {}
  addEventListener() {}
  focus() {}
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

function makePage(file, api = {}, { search = '', storage = null } = {}) {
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
  const fake = new Proxy({}, { get: (t, k) => (...a) => { calls.push([k, ...a]); return k in api ? api[k](...a) : Promise.resolve(null); } });
  const context = { document: { getElementById: (id) => els[id] || null, createElement: () => new El(null, false), createTextNode: (s) => String(s) },
    window: { relateSetup: fake, location: { search }, addEventListener() {} },
    setTimeout: (fn, ms) => { timers.push({ fn, at: now + ms }); return timers.length; }, clearTimeout() {} };
  if (storage) context.sessionStorage = storage;
  vm.runInContext(script, vm.createContext(context));
  return {
    els, calls, html, timers,
    async settle() { for (let i = 0; i < 6; i++) await flush(); },
    async advance(ms) { now += ms; for (let i = 0; i < 20; i++) { const due = timers.filter((t) => t.at <= now); if (!due.length) break; for (const t of due) { timers.splice(timers.indexOf(t), 1); t.fn(); } await flush(); } await flush(); },
    called: (name) => calls.filter((c) => c[0] === name),
  };
}
const INSTALL = { installed: false, path: null, signed_in: false, step: 'install', line: "Claude Code isn't installed. Open Terminal and paste this line:" };
const NOTSIGNED = { installed: true, path: '/x/claude', signed_in: false, step: 'signin', line: 'Claude Code is installed but not signed in. Open Terminal, type claude and sign in once' };
const READY = { installed: true, path: '/x/claude', signed_in: true, step: 'ready', line: 'ready' };
const BASE = { setupState: async () => ({ step: 'choose', signedIn: false }), joinSwitches: async () => ({ app_setup: true, judge_path: true, join_paths: true }) };
const shown = (page) => ['claude', 'choose', 'startway'].filter((s) => !page.els[s].hidden);

test('every line of the setup page is marked stand-in and the page holds the same install line as main', () => {
  const html = fs.readFileSync(path.join(PAGES, 'setup.html'), 'utf8');
  assert.match(html, /stand-in words \(picks page\)/);
  assert.ok(html.includes(`const INSTALL_LINE = '${flow.INSTALL_LINE}'`));
  assert.match(html, /Content-Security-Policy" content="default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self'; script-src 'unsafe-inline'"/);
  assert.match(html, /<link rel="stylesheet" href="app.css">/);
});

test('first launch: the first screen alone, with the three ways in and a quiet Claude Code line, no wall in front', async () => {
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => INSTALL });
  await page.settle();
  assert.deepEqual(shown(page), ['choose']);
  assert.equal(page.els.signinbox.hidden, true);
  assert.equal(page.called('claudeCheck').length, 1);
  assert.equal(page.els.claudequiet.textContent, 'Talk needs Claude Code. It is not on this Mac yet.');
  assert.equal(page.els.claudehow.hidden, false);
  await page.advance(30000);
  assert.equal(page.called('claudeCheck').length, 1, 'the first screen checks once and does not keep asking');
  const ready = makePage('setup.html', { ...BASE, claudeCheck: async () => READY });
  await ready.settle();
  assert.equal(ready.els.claudequiet.textContent, 'Claude Code is ready for Talk.');
  assert.equal(ready.els.claudehow.hidden, true);
});

test('"Set it up" on the first screen opens the Claude Code step; not installed shows the install line and a Copy button', async () => {
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => INSTALL });
  await page.settle();
  await page.els.claudehow.onclick();
  await page.settle();
  assert.deepEqual(shown(page), ['claude']);
  assert.equal(page.els.claudeline.textContent, INSTALL.line);
  assert.equal(page.els.installbox.hidden, false);
  assert.equal(page.els.installline.textContent, 'curl -fsSL https://claude.ai/install.sh | bash');
  await page.els.copy.onclick();
  assert.deepEqual(page.called('copyText'), [['copyText', flow.INSTALL_LINE]]);
});

test('installed but not signed in: its line, no install line, and it looks again every 3 seconds', async () => {
  let n = 0;
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => { n += 1; return NOTSIGNED; } }, { search: '?step=claude' });
  await page.settle();
  assert.equal(page.els.installbox.hidden, true);
  assert.equal(page.els.claudeline.textContent, NOTSIGNED.line);
  assert.equal(n, 1);
  await page.advance(2900);
  assert.equal(n, 1);
  await page.advance(200);
  assert.equal(n, 2);
});

test('when the check passes the page goes back to the first screen by itself, once, and stops looking', async () => {
  let n = 0;
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => { n += 1; return n < 3 ? INSTALL : READY; } }, { search: '?step=claude' });
  await page.settle();
  await page.advance(3000);
  assert.deepEqual(shown(page), ['claude']);
  await page.advance(3000);
  assert.deepEqual(shown(page), ['choose']);
  assert.equal(page.called('setupGo').length, 0);
  await page.advance(30000);
  assert.equal(n, 4);   // three on the Claude Code step, then the first screen's one quiet check
  assert.equal(page.els.claudequiet.textContent, 'Claude Code is ready for Talk.');
});

test('a check that cannot be read shows "Checking" and keeps looking; Back returns to the first screen without it', async () => {
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => null }, { search: '?step=claude' });
  await page.settle();
  assert.equal(page.els.claudeline.textContent, 'Checking Claude Code…');
  await page.advance(3000);
  assert.equal(page.called('claudeCheck').length, 2);
  page.els.skipclaude.onclick();
  assert.deepEqual(shown(page), ['choose']);
  assert.equal(page.called('setupGo').length, 0);
});

test('the first screen: Try the example on top, then Start a project, then Join with a code', async () => {
  const page = makePage('setup.html', BASE, { search: '?step=choose' });
  await page.settle();
  assert.deepEqual(shown(page), ['choose']);
  assert.equal(page.els.judge.hidden, false);
  const html = page.html;
  assert.ok(html.indexOf('id="judgego"') < html.indexOf('id="startproject"') && html.indexOf('id="startproject"') < html.indexOf('id="joincode"'));
  assert.match(html, /<button id="judgego" class="action">.*<span class="t">Try the example<\/span>/);
  assert.match(html, /<span class="d">A finished project with a short tour\. Sign in first to make changes\.<\/span>/);   // the example does not promise changes without a sign-in
  assert.match(html, /<span class="t">Start a project<\/span>/);
  assert.match(html, /<span class="t">Join with a code<\/span>/);
  assert.match(html, /<p class="tagline">Keeps every AI agent on your team working from the latest plan.<\/p>/);
  page.els.joincode.onclick();
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'join']]);
});

test('with judge_path off the judge buttons stay hidden', async () => {
  const page = makePage('setup.html', { ...BASE, joinSwitches: async () => ({ app_setup: true, judge_path: false }) }, { search: '?step=choose' });
  await page.settle();
  assert.equal(page.els.judge.hidden, true);
});

test('the judge button asks main once, says nothing on success, and shows problems as the no-copy page does', async () => {
  const bad = { ok: false, problems: [{ line: 'No room.', fix: 'Free some space.' }] };
  let answer = bad;
  const page = makePage('setup.html', { ...BASE, judgeStart: async () => answer }, { search: '?step=choose' });
  await page.settle();
  await page.els.judgego.onclick();
  assert.equal(page.els.judgemsg.textContent, 'The Clipboard project was not made:');
  assert.equal(page.els.judgefix.children.length, 1);
  assert.equal(page.els.judgefix.children[0].textContent, 'No room. To fix it: Free some space.');
  answer = { ok: true, problems: [] };
  await page.els.judgego.onclick();
  assert.equal(page.els.judgemsg.hidden, true);
  assert.equal(page.els.judgego.disabled, false);
  answer = null;
  await page.els.judgego.onclick();
  assert.equal(page.els.judgefix.children[0].textContent, 'The app could not make the Clipboard project. To fix it: Press the button again.');
  answer = { cancelled: true };
  await page.els.judgego.onclick();
  assert.equal(page.els.judgemsg.hidden, true);
});

test('Start a project, signed in, opens its second choice, without the judge button; Back returns', async () => {
  const page = makePage('setup.html', { ...BASE, setupState: async () => ({ step: 'choose', signedIn: true }) }, { search: '?step=choose' });
  await page.settle();
  page.els.startproject.onclick();
  assert.deepEqual(shown(page), ['startway']);
  assert.ok(!('judge2' in page.els));
  assert.ok(!/id="judgego2"/.test(page.html));
  page.els.backchoose.onclick();
  assert.deepEqual(shown(page), ['choose']);
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'choose']]);   // main forgets the way to Start a project
  page.els.startproject.onclick();
  page.els.startempty.onclick();
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'choose'], ['setupGo', 'start-empty']]);
});

test('a folder that already has a project: pick it, start it, and plain lines tick over until it ends', async () => {
  let state = { phase: 'working', lines: ['Reading your folder'], error: null };
  const page = makePage('setup.html', { ...BASE,
    startPick: async () => ({ folder: '/Users/emma/clip' }),
    startProject: async () => ({ ok: true }),
    startState: async () => state }, { search: '?step=start-folder' });
  await page.settle();
  assert.deepEqual(shown(page), ['startway']);
  await page.els.startfolder.onclick();
  await page.settle();
  assert.deepEqual(page.called('startPick'), [['startPick', 'project']]);
  assert.equal(JSON.stringify(page.called('startProject')), JSON.stringify([['startProject', { way: 'folder', folder: '/Users/emma/clip' }]]));   // the page runs in its own realm
  assert.equal(page.els.startbusy.hidden, false);
  assert.equal(page.els.startfolder.disabled, true);
  assert.equal(page.els.startlines.children[0].textContent, 'Reading your folder');
  state = { phase: 'working', lines: ['Reading your folder', 'Making the team copy'], error: null };
  await page.advance(1100);
  assert.equal(page.els.startlines.children.length, 2);
  // the run goes on in the background: its failure comes in the state, not in the answer to startProject
  state = { phase: 'failed', lines: ['Reading your folder'], error: 'The project did not start (that folder is not a project).' };
  await page.advance(1100);
  assert.equal(page.els.startbusy.hidden, true);
  assert.equal(page.els.startmsg.textContent, 'Your project was not started:');
  assert.equal(page.els.startfix.children[0].textContent, 'The project did not start (that folder is not a project). To fix it: Try again.');
  assert.equal(page.els.startfolder.disabled, false);
  const polls = page.called('startState').length;
  await page.advance(5000);
  assert.equal(page.called('startState').length, polls, 'polling stops when the start has ended');
});

test('a folder start the app refuses at once says its reason; a finished one just stops polling', async () => {
  const refused = makePage('setup.html', { ...BASE, startPick: async () => ({ folder: '/Users/emma/clip' }),
    startProject: async () => ({ ok: false, reason: 'Sign in with GitHub first; then you can start a project.' }) }, { search: '?step=start-folder' });
  await refused.settle();
  await refused.els.startfolder.onclick();
  assert.equal(refused.els.startbusy.hidden, true);
  assert.equal(refused.els.startfix.children[0].textContent, 'Sign in with GitHub first; then you can start a project. To fix it: Try again.');
  assert.equal(refused.called('startState').length, 0);
  const done = makePage('setup.html', { ...BASE, startPick: async () => ({ folder: '/Users/emma/clip' }), startProject: async () => ({ ok: true }),
    startState: async () => ({ phase: 'done', lines: [], error: null }) }, { search: '?step=start-folder' });
  await done.settle();
  await done.els.startfolder.onclick();
  await done.settle();
  assert.equal(done.els.startbusy.hidden, true);
  assert.equal(done.els.startmsg.hidden, true);
  assert.equal(done.els.startfolder.disabled, false);
});

test('a picker that is closed starts nothing', async () => {
  const page = makePage('setup.html', { ...BASE, startPick: async () => ({ cancelled: true }) }, { search: '?step=start-folder' });
  await page.settle();
  await page.els.startfolder.onclick();
  assert.equal(page.called('startProject').length, 0);
  assert.equal(page.els.startmsg.hidden, true);
});

test('opened from the File menu (?step=join) the page hands straight to the join screen', async () => {
  const page = makePage('setup.html', BASE, { search: '?step=join' });
  await page.settle();
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'join']]);
  assert.equal(page.called('claudeCheck').length, 0);
});

test('without a step in the address the page follows setupState (back from sign-in: choose)', async () => {
  const page = makePage('setup.html', { ...BASE, setupState: async () => ({ step: 'choose', signedIn: true }) });
  await page.settle();
  assert.deepEqual(shown(page), ['choose']);
});

// ---- pages/none.html in join-only mode ------------------------------------------------------------------------

const NONE_API = (on) => ({ state: async () => ({ identity: null }), commands: async () => null, hasCopy: async () => false, joinSwitches: async () => on });

test('none.html ?mode=join with app_setup on shows only the join ways and a Back to setup button', async () => {
  const page = makePage('none.html', NONE_API({ join_paths: true, judge_path: true, app_setup: true }), { search: '?mode=join' });
  await page.settle();
  assert.equal(page.els.joinpaths.hidden, false);
  for (const id of ['top', 'terminal', 'terminalh', 'judge']) assert.equal(page.els[id].hidden, true, id);
  assert.equal(page.els.backhome.hidden, false);
  page.els.back.onclick();
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'choose']]);
  assert.equal(page.called('judgeStart').length, 0);
});

test('none.html with app_setup off ignores ?mode=join: nothing is hidden and there is no way back', async () => {
  for (const search of ['?mode=join', '']) {
    const page = makePage('none.html', NONE_API({ join_paths: true, judge_path: true, app_setup: false }), { search });
    await page.settle();
    assert.equal(page.els.joinpaths.hidden, false);
    for (const id of ['top', 'terminal', 'terminalh']) assert.equal(page.els[id].hidden, false, id);
    assert.equal(page.els.judge.hidden, false);
    assert.equal(page.els.backhome.hidden, true);
  }
});

test('none.html join-only mode with join_paths off falls back to the whole page', async () => {
  const page = makePage('none.html', NONE_API({ join_paths: false, app_setup: true }), { search: '?mode=join' });
  await page.settle();
  assert.equal(page.els.terminal.hidden, false);
  assert.equal(page.els.backhome.hidden, true);
});

// ---- pages/notadmitted.html: "Check again" -------------------------------------------------------------------

function memoryStorage() { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; }

test('Check again remembers the press across the reload it causes, and the reloaded page says the owner has not admitted you yet', async () => {
  const storage = memoryStorage();
  const api = { state: async () => ({ identity: { login: 'emma-gh', fingerprint: 'aa bb' } }) };
  const first = makePage('notadmitted.html', api, { storage });
  await first.settle();
  assert.equal(first.els.msg.textContent, '');
  first.els.check.onclick();
  assert.equal(first.els.msg.textContent, 'Checking…');
  assert.equal(first.called('recheck').length, 1);
  const second = makePage('notadmitted.html', api, { storage });   // main loads the same page again: still not admitted
  await second.settle();
  assert.match(second.els.msg.textContent, /not admitted you yet/);
  const third = makePage('notadmitted.html', api, { storage });    // a later plain visit shows nothing left over
  await third.settle();
  assert.equal(third.els.msg.textContent, '');
});

test('the first screen asks for no sign-in; Start a project, while nobody is signed in, leads to the sign-in page and back', async () => {
  const page = makePage('setup.html', BASE, { search: '?step=choose' });
  await page.settle();
  assert.equal(page.els.signinbox.hidden, true);
  assert.match(page.html, /<button id="signinbtn" class="wide">Sign in with GitHub<\/button>/);
  page.els.startproject.onclick();
  assert.deepEqual(shown(page), ['choose']);
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'signin-start']]);
  page.els.signinbtn.onclick();
  assert.deepEqual(page.called('setupGo')[1], ['setupGo', 'signin-now']);
  const signed = makePage('setup.html', { ...BASE, setupState: async () => ({ step: 'choose', signedIn: true, login: 'emma-gh' }) }, { search: '?step=choose' });
  await signed.settle();
  assert.equal(signed.els.signinbox.hidden, true);
  assert.equal(signed.els.signinbox2.hidden, true);
});

test('Start a project has the same button next to its "Sign in with GitHub first" line while nobody is signed in', async () => {
  const page = makePage('setup.html', { ...BASE, startPick: async () => ({ folder: '/Users/emma/clip' }),
    startProject: async () => ({ ok: false, reason: 'Sign in with GitHub first; then you can start a project.' }) }, { search: '?step=start-folder' });
  await page.settle();
  assert.equal(page.els.signinbox2.hidden, false);
  await page.els.startfolder.onclick();
  assert.equal(page.els.startfix.children[0].textContent, 'Sign in with GitHub first; then you can start a project. To fix it: Try again.');
  assert.equal(page.els.signinbox2.hidden, false);
  page.els.signinbtn2.onclick();
  assert.deepEqual(page.called('setupGo'), [['setupGo', 'signin-start']]);   // after the sign-in the person comes back to Start a project
});

test('the public-repo question on the folder way: the text, Yes, go on and No; an answer is sent once', async () => {
  let state = { phase: 'asking', lines: [], error: null, ask: { key: 'publish', text: 'This repo is public. Push the plan there?' } };
  const answers = [];
  const page = makePage('setup.html', { ...BASE, startPick: async () => ({ folder: '/Users/emma/clip' }), startProject: async () => ({ ok: true }),
    startState: async () => state, startAnswer: async (k, v) => { answers.push([k, v]); return { ok: true }; } }, { search: '?step=start-folder' });
  await page.settle();
  await page.els.startfolder.onclick();
  await page.settle();
  assert.equal(page.els.startask.hidden, false);
  assert.equal(page.els.asktext.textContent, 'This repo is public. Push the plan there?');
  assert.match(page.html, />Yes, go on</);
  await page.els.askyes.onclick();
  assert.deepEqual(answers, [['publish', 'yes']]);
  assert.equal(page.els.askyes.disabled, true);
  state = { phase: 'failed', lines: [], error: 'You chose No, so nothing was made.', ask: null };
  await page.advance(1100);
  assert.equal(page.els.startask.hidden, true);
  assert.equal(page.els.startfix.children[0].textContent, 'You chose No, so nothing was made. To fix it: Try again.');
});

test('a Claude Code check that cannot be read is asked again up to three times on the first screen, then the line says so', async () => {
  const page = makePage('setup.html', { ...BASE, claudeCheck: async () => null });
  await page.settle();
  assert.equal(page.els.claudequiet.textContent, 'Checking Claude Code…');
  await page.advance(3000);
  assert.equal(page.els.claudequiet.textContent, 'Checking Claude Code…');
  await page.advance(3000);
  assert.equal(page.called('claudeCheck').length, 3);
  assert.equal(page.els.claudequiet.textContent, 'Could not check Claude Code.');
  assert.equal(page.els.claudehow.hidden, false);
  await page.advance(30000);
  assert.equal(page.called('claudeCheck').length, 3);
});
