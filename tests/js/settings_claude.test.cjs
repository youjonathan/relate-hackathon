// The Settings screen's Claude section (src/gatekeeper/app/screen-settings.js), in node against a made-up App
// (node --test tests/js/settings_claude.test.cjs). GET /api/assistant is answered here; nothing is stored or posted.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs'), path = require('path'), vm = require('vm');

const APP = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
const LINE = 'read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY';

function page(answer) {   // answer: an object, or 'fail' for a call that fails
  const screens = {}, scr = { innerHTML: '', _html: '' }, calls = [], posted = [];
  const App = {
    screens, util: { esc: (s) => String(s).replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';'),
      setHtml(el, h) { if (el._html !== h) { el._html = h; el.innerHTML = h; } },
      copyButtonHtml: (t, l) => '<button data-copy="' + t.replace(/"/g, '&quot;') + '">' + l + '</button>' },
    screen(n, d) { screens[n] = d; },
    switchOn() { return false; },
    get(p) { calls.push(p); return answer === 'fail' ? Promise.reject(new Error('down')) : Promise.resolve(answer); },
    post(p, b) { posted.push([p, b]); return Promise.resolve({ status: 500, body: {} }); },
    redraw() { App.cur.draw(scr, App.ctx); }
  };
  const store = { setItem() { throw new Error('stored'); }, getItem() { return null; } };
  const document = { documentElement: { classList: { toggle() {} }, style: { setProperty() {} } }, querySelector() { return null }, addEventListener() {}, removeEventListener() {} };
  const win = { App, document, localStorage: store };
  win.window = win; win.globalThis = win;
  const ctx = vm.createContext(Object.assign(win, { App, document, console }));
  vm.runInContext(fs.readFileSync(path.join(APP, 'screen-settings.js'), 'utf8'), ctx, { filename: 'screen-settings.js' });
  return { App, scr, calls, posted };
}
const tick = () => new Promise((r) => setImmediate(r));
function show(p) { p.App.cur = p.App.screens.settings; p.App.ctx = { section: null }; p.App.cur.mount(p.scr, p.App.ctx); p.App.cur.draw(p.scr, p.App.ctx); }
const NONE = 'None connected.';
const cases = [
  ['key', { source: 'key', model: 'm', relay_host: null }, 'Answering now: your Anthropic key.'],
  ['claude', { source: 'claude', model: 'm', relay_host: null }, 'Answering now: your Claude Code.'],
  ['none', { source: 'none', model: 'm', relay_host: null }, NONE],
  ['relay', { source: 'relay', model: 'm', relay_host: 'example.test' }, NONE],
  ['a failed call', 'fail', NONE]
];
for (const [name, answer, words] of cases) {
  test('Claude section with ' + name + ' says: ' + words, async () => {
    const p = page(answer);
    show(p);
    assert.match(p.scr.innerHTML, /<p class="st-now">Checking…<\/p>/);   // until it answers
    await tick(); await tick();
    const h = p.scr.innerHTML;
    assert.match(h, /<h2 class="st-h2">Claude<\/h2>/);
    assert.match(h, new RegExp('<p class="st-now">' + words.replace(/\./g, '\\.') + '</p>'));
    assert.equal((h.match(/class="st-now"/g) || []).length, 1);
    assert.deepEqual(p.calls, ['/api/assistant']);
    assert.equal(p.posted.length, 0);
  });
}

test('the sentence on what a key runs and the Terminal line are shown, the line exactly', async () => {
  const p = page({ source: 'none' });
  show(p); await tick(); await tick();
  const h = p.scr.innerHTML;
  assert.match(h, /A key runs Talk, drafting a change and the Event fill-in\. Research, Design versions and the overnight run need Claude Code\./);
  assert.match(h, /To use a key, quit All-Nighter, open Terminal, paste this line, paste your key when it asks \(it shows nothing\), then start the app from that same window with: &#34;\/Applications\/All-Nighter\.app\/Contents\/MacOS\/All-Nighter&#34;\. Opening it from the Dock does not pass the key on\./);
  assert.ok(h.includes('<code class="st-code">' + LINE.replace(/"/g, '&#34;') + '</code>'));
  assert.ok(h.includes('data-copy="' + LINE.replace(/"/g, '&quot;') + '"'));
  assert.doesNotMatch(h, /sk-ant|—/);
});

test('an answer that arrives after leaving the screen draws nothing', async () => {
  const p = page({ source: 'key' });
  show(p); p.App.screens.settings.unmount(); p.scr.innerHTML = 'x'; p.scr._html = 'x';
  await tick(); await tick();
  assert.equal(p.scr.innerHTML, 'x');
});
