// keepJudgeFocus (src/gatekeeper/app/app.js): a redraw replaces the screen's HTML; the focus must stay on the same fold line
// ([data-fold]), "Show proof" button ([data-pf]) or card box ([data-jf]), found again by its key. The function's own source is
// cut out of app.js and run against a small made-up page, so the test fails if the real code stops keeping the focus.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const src = fs.readFileSync(path.join(__dirname, '../../src/gatekeeper/app/app.js'), 'utf8');
const a = src.indexOf('  function keepJudgeFocus(');
const b = src.indexOf('  function watch(');
assert.ok(a > 0 && b > a, 'keepJudgeFocus is in app.js');

function page(attr, key) {
  const doc = { activeElement: null };
  const make = (k) => {
    const n = { focused: false, getAttribute: (x) => (x === attr ? k : null), focus() { this.focused = true; doc.activeElement = this; },
      selectionStart: 2, selectionEnd: 2, setSelectionRange() {} };
    return n;
  };
  const before = make(key);
  doc.activeElement = before;
  const el = { nodes: [before], querySelectorAll: (sel) => (sel === '[' + attr + ']' ? el.nodes : []),
    querySelector: (sel) => (sel === '[' + attr + '="' + key + '"]' ? el.nodes.find((n) => n.getAttribute(attr) === key) || null : null) };
  const redraw = () => { el.nodes = [make('other'), make(key)]; };   // new elements, the first one a different fold
  const fn = new Function('document', src.slice(a, b) + '; return keepJudgeFocus;')(doc);
  return { doc, el, before, redraw, fn };
}

for (const attr of ['data-fold', 'data-pf', 'data-jf']) {
  test('the focus stays on the same ' + attr + ' element after a redraw', () => {
    const p = page(attr, 'know:line-1');
    p.fn(p.el, p.redraw);
    assert.notStrictEqual(p.doc.activeElement, p.before, 'the old element was replaced');
    assert.strictEqual(p.doc.activeElement.getAttribute(attr), 'know:line-1');
    assert.ok(p.doc.activeElement.focused);
  });
}

test('with nothing focused a redraw focuses nothing', () => {
  const p = page('data-fold', 'k');
  p.doc.activeElement = null;
  p.fn(p.el, p.redraw);
  assert.strictEqual(p.doc.activeElement, null);
});
