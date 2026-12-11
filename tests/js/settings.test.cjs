// The Settings screen (src/gatekeeper/app/screen-settings.js) with screen-rights.js and sky.js, in node against a made-up App
// (node --test tests/js/settings.test.cjs). The switches and the route's section are set here, as the frame does.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs'), path = require('path'), vm = require('vm');

const APP = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');

function rightsAnswer() {
  return { ok: true, source: 'starter', id: '', at: '', signed_by: '',
    lines: [{ key: 'idea', who: 'person', words: 'Choose the idea', kinds: [], fixed: true },
      { key: 'plan', who: 'draft', words: 'Pick the plan', kinds: [], fixed: false }],
    classes: [{ key: 'read', who: 'ai', line: 'idea' }] };
}

// a page: App with the few functions the screens use, the real sky.js, and the two screen files
function page(switches) {
  const screens = {}, scr = { _html: '', innerHTML: '', scrolled: 0, focused: [],
    querySelector(sel) { return sel === '#st-rights' && /id="st-rights"/.test(scr.innerHTML) ? { scrollIntoView() { scr.scrolled++; } } : null; } };
  const posted = [];
  const App = {
    screens, util: { esc: (s) => String(s).replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';'),
      setHtml(el, h) { if (el._html !== h) { el._html = h; el.innerHTML = h; } } },
    screen(n, d) { screens[n] = d; },
    switchOn(n) { return switches[n] === true; },
    get() { return Promise.resolve(rightsAnswer()); },
    post(p, b) { posted.push([p, b]); return Promise.resolve({ status: 500, body: {} }); },
    redraw() { App.cur.draw(scr, App.ctx); },
    signDraft() { return Promise.resolve({ ok: true }); }, signWords() { return {}; }
  };
  const listeners = [];
  const document = { documentElement: { classList: { toggle() {} }, style: { setProperty() {} } }, querySelector() { return null; }, addEventListener(t, f) { listeners.push(f); }, removeEventListener(t, f) { const i = listeners.indexOf(f); if (i >= 0) listeners.splice(i, 1); } };
  const win = { App, document };
  win.window = win; win.globalThis = win;
  const ctx = vm.createContext(Object.assign(win, { App, document, setTimeout() { return 0; }, performance: { now: () => 0 }, console }));
  ['sky.js', 'screen-rights.js', 'screen-settings.js'].forEach((f) => vm.runInContext(fs.readFileSync(path.join(APP, f), 'utf8'), ctx, { filename: f }));
  return { App, scr, listeners, posted, Sky: win.Sky };
}
const tick = () => new Promise((r) => setImmediate(r));
function show(p, name, section) {
  p.App.cur = p.App.screens[name]; p.App.ctx = { section: section || null };
  p.App.cur.mount(p.scr, p.App.ctx); p.App.cur.draw(p.scr, p.App.ctx);
}

test('Settings registers as a built screen lit under settings, with the crumb Settings', () => {
  const p = page({ team_calls: true });
  const d = p.App.screens.settings;
  assert.equal(d.built, true); assert.equal(d.nav, 'settings');
  assert.match(d.topbar({}), /<div class="crumb"><span>Settings<\/span><\/div>/);
});

test('the Claude section comes first, above Rights and Sky', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings'); await tick(); p.App.redraw();
  const h = p.scr.innerHTML;
  const at = (id) => h.indexOf('id="' + id + '"');
  assert.ok(at('st-claude') > 0 && at('st-claude') < at('st-rights') && at('st-rights') < at('st-sky'), h);
});

test('with team_calls on, a Rights section holds the Rights lines and the three-way switches', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings'); await tick(); p.App.redraw();
  const h = p.scr.innerHTML;
  assert.match(h, /<section class="st-sec" id="st-rights"[^>]*><h2 class="st-h2">What AI helpers may do<\/h2>/);
  assert.match(h, /Choose the idea/); assert.match(h, /Pick the plan/);
  assert.equal((h.match(/data-rt="set"/g) || []).length, 6);   // 2 lines x person, draft, ai
  assert.match(h, /These are the starting rules\. No one has confirmed them yet\./);
  assert.match(h, /These are the rules your team’s AI helpers follow\. On each line, pick who decides: a person, an AI helper with a person’s yes, or the AI helper alone\./);
  assert.match(h, /class="rt-class" data-class="read"/);
});

test('with tabs_seven on the Rights section says agents', async () => {
  const p = page({ team_calls: true, tabs_seven: true });
  show(p, 'settings'); await tick(); p.App.redraw();
  const h = p.scr.innerHTML;
  assert.match(h, /<h2 class="st-h2">What agents may do<\/h2>/);
  assert.match(h, /your team’s agents follow\. On each line, pick who decides: a person, an agent with a person’s yes, or the agent alone\./);
  assert.doesNotMatch(h, /AI helper/);
});

test('with team_calls off there is no Rights section', async () => {
  const p = page({});
  show(p, 'settings'); await tick(); p.App.redraw();
  assert.doesNotMatch(p.scr.innerHTML, /st-rights|rt-row/);
  assert.match(p.scr.innerHTML, /Sky behind the app/);
  assert.equal(p.listeners.length, 0);
});

test('a press in the Rights section asks for the draft as on the Rights screen', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings'); await tick(); p.App.redraw();
  const t = { closest: () => t, hasAttribute: () => false, getAttribute: (n) => ({ 'data-line': 'plan', 'data-who': 'ai' })[n] };
  p.listeners.forEach((f) => f({ target: t }));
  await tick();
  assert.equal(JSON.stringify(p.posted[0]), JSON.stringify(['/api/rights/drafts', { line: 'plan', who: 'ai' }]));
});

test('the Sky switch is on the page and pressing it changes the sky and the drawn switch', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings');
  assert.match(p.scr.innerHTML, /<section class="st-sec st-sky"[^>]*><div class="foot sky-switch" role="switch" tabindex="0" aria-checked="true" data-sky="toggle">/);
  p.Sky.setOn(false);   // what sky.js's click and Enter/Space listener calls
  assert.equal(p.Sky.isOn(), false);
  assert.match(p.scr.innerHTML, /aria-checked="false"/);
  p.Sky.setOn(true);
  assert.match(p.scr.innerHTML, /aria-checked="true"/);
});

test('section rights scrolls Rights into view once; no section does not', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings', 'rights'); await tick(); p.App.redraw(); p.App.redraw();
  assert.equal(p.scr.scrolled, 1);
  const q = page({ team_calls: true });
  show(q, 'settings'); await tick(); q.App.redraw();
  assert.equal(q.scr.scrolled, 0);
});

test('#/rights, then #/settings, then #/rights scrolls Rights into view the second time too', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings', 'rights'); await tick(); p.App.redraw();
  assert.equal(p.scr.scrolled, 1);
  p.App.ctx = { section: null }; p.App.redraw();   // the route changes with the screen still mounted
  assert.equal(p.scr.scrolled, 1);
  p.App.ctx = { section: 'rights' }; p.App.redraw(); p.App.redraw();
  assert.equal(p.scr.scrolled, 2);
});

test('leaving Settings stops the Rights reading; the Rights screen alone still draws its heading and lines', async () => {
  const p = page({ team_calls: true });
  show(p, 'settings'); await tick();
  p.App.screens.settings.unmount();
  assert.equal(p.listeners.length, 0);
  show(p, 'rights'); await tick(); p.App.redraw();
  assert.match(p.scr.innerHTML, /<h1 class="rt-h1">What AI helpers may do<\/h1>/);
  assert.match(p.scr.innerHTML, /Choose the idea/);
  p.App.screens.rights.unmount();
  assert.equal(p.listeners.length, 0);
});
