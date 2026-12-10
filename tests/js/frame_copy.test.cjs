// The frame's shared copy button and its "c" key (copyButtonHtml, copyPress, onKeyC in src/gatekeeper/app/app.js).
// Their source is cut out of app.js and run against a small made-up page and a stand-in clipboard.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const src = fs.readFileSync(path.join(__dirname, '../../src/gatekeeper/app/app.js'), 'utf8');
const a = src.indexOf('  function topRight(');
const b = src.indexOf('  // ---- state: the last good answer');
assert.ok(a > 0 && b > a, 'the frame functions are in app.js');
const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ico = (p) => '<svg class="ico">' + p + '</svg>';
const ICON = { copy: '<path d="copy"/>', plus: '<path d="plus"/>' };

function frame(opts) {
  opts = opts || {};
  const went = [], timers = [], copied = [], fallbackCopies = [];
  const label = { textContent: 'Copy a message for Matthew', getAttribute: (k) => (k === 'data-label' ? 'Copy a message for Matthew' : null) };
  const button = { _t: null, getAttribute: (k) => (k === 'data-copy' ? opts.text || 'Matthew, please stop.' : null), querySelector: (s) => (s === '.cp-l' ? label : null) };
  const ta = { style: {}, setAttribute() {}, select() {} };
  const document = { querySelector: opts.hidden ? () => ({}) : undefined, createElement: () => ta, body: { appendChild() {}, removeChild() {} }, execCommand: (c) => { fallbackCopies.push([c, ta.value]); return true; } };
  document.execCommand = document.execCommand.bind(document);
  const navigator = opts.noClipboard ? {} : { clipboard: { writeText: (t) => (opts.refuse ? Promise.reject(new Error('no')) : (copied.push(t), Promise.resolve())) } };
  const location = { hash: opts.hash || '#/product' };
  const setTimeout = (f, ms) => { timers.push({ f, ms }); return timers.length; };
  const mk = new Function('esc', 'ico', 'ICON', 'go', 'document', 'navigator', 'location', 'setTimeout', 'clearTimeout', 'getComputedStyle',
    src.slice(a, b) + '; return { topRight: topRight, copyButtonHtml: copyButtonHtml, copyPress: copyPress, onKeyC: onKeyC };');
  const f = mk(esc, ico, ICON, (h) => went.push(h), document, navigator, location, setTimeout, () => {}, opts.hidden ? () => ({ display: 'none' }) : undefined);
  return Object.assign(f, { went, timers, copied, fallbackCopies, label, button, location });
}
const press = (f) => f.copyPress({ target: { closest: (s) => (s === '[data-copy]' ? f.button : null) } });
const tick = () => new Promise((r) => setImmediate(r));

test('the copy button is a real button with the copy icon and the label, its text set as an attribute never as HTML', () => {
  const f = frame();
  const h = f.copyButtonHtml('<b>"hi"</b> & more', 'Copy a message for <Matthew>');
  assert.match(h, /^<button type="button" class="btn sm" data-copy="/);
  assert.ok(h.includes('<svg class="ico"><path d="copy"/></svg>'));
  assert.ok(h.includes('data-copy="&lt;b&gt;&quot;hi&quot;&lt;/b&gt; &amp; more"'));
  assert.ok(h.includes('Copy a message for &lt;Matthew&gt;</span></button>'));
  assert.ok(!h.includes('<b>'));
});

test('a press copies the text, shows Copied, and puts the label back after 2 s', async () => {
  const f = frame();
  assert.strictEqual(press(f), true);
  await tick();
  assert.deepStrictEqual(f.copied, ['Matthew, please stop.']);
  assert.strictEqual(f.label.textContent, 'Copied');
  assert.strictEqual(f.timers[0].ms, 2000);
  f.timers[0].f();
  assert.strictEqual(f.label.textContent, 'Copy a message for Matthew');
});

test('with no clipboard, or one that refuses, a hidden textarea copies', async () => {
  for (const o of [{ noClipboard: true }, { refuse: true }]) {
    const f = frame(o);
    press(f);
    await tick(); await tick();
    assert.deepStrictEqual(f.fallbackCopies, [['copy', 'Matthew, please stop.']]);
    assert.strictEqual(f.label.textContent, 'Copied');
  }
});

test('a press on anything else is not a copy', () => {
  const f = frame();
  assert.strictEqual(f.copyPress({ target: { closest: () => null } }), false);
});

test('the key c opens New change, but not in a field, with a modifier, or on New change', () => {
  const ev = (o) => Object.assign({ key: 'c', target: { tagName: 'DIV' }, preventDefault() {} }, o);
  const f = frame();
  f.onKeyC(ev());
  assert.deepStrictEqual(f.went, ['#/new']);
  for (const t of ['INPUT', 'TEXTAREA', 'SELECT']) f.onKeyC(ev({ target: { tagName: t } }));
  f.onKeyC(ev({ target: { tagName: 'DIV', isContentEditable: true } }));
  f.onKeyC(ev({ target: { tagName: 'DIV', getAttribute: () => 'true' } }));
  f.onKeyC(ev({ metaKey: true })); f.onKeyC(ev({ ctrlKey: true })); f.onKeyC(ev({ altKey: true }));
  f.onKeyC(ev({ key: 'x' }));
  assert.deepStrictEqual(f.went, ['#/new']);
  for (const h of ['#/new', '#/new/suggested/s1']) { f.location.hash = h; f.onKeyC(ev()); }
  assert.deepStrictEqual(f.went, ['#/new']);
});

test('the key c does nothing where the page hides New change (the judges\' page)', () => {
  const f = frame({ hidden: true });
  f.onKeyC({ key: 'c', target: { tagName: 'DIV' }, preventDefault() { throw new Error('must not take the key'); } });
  assert.deepStrictEqual(f.went, []);
});

test('the top bar draws New change and nothing that does nothing', () => {
  const h = frame().topRight();
  assert.match(h, /data-go="#\/new"/);
  assert.ok(h.includes('New change<kbd>C</kbd>'));
  assert.ok(!/inert|searchbox|<kbd>\/<\/kbd>/.test(h));
});
