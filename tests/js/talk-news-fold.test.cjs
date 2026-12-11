// The You tab's folded news (src/gatekeeper/app/talk-chat.js, a message of kind "news"), drawn in node through tests/js/app_harness.cjs
// on a made-up feed: one summary line shut, the lines with their buttons when it is opened, and no Talk scoring card left in the chat.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const HARNESS = path.join(__dirname, 'app_harness.cjs');
const CHAT = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'talk-chat.js');

function msg(id, text, extra) {
  return Object.assign({ id, from: 'agent', by: '', at: '2026-11-28T11:05:00Z', text, to: '', status: 'ready', note: '', rests_on: [], buttons: [], edit: null }, extra || {});
}
const LATER = { id: 'later', label: 'Later', kind: 'reply', href: '' };
const LINES = [
  msg('news:a', 'Emma handed Keyboard row to a helper.', { buttons: [{ id: 'demo', label: 'Open the demo', kind: 'open', href: '#/demo' }, LATER] }),
  msg('news:b', 'The live frame moved to Product.', { buttons: [{ id: 'product', label: 'Open the product', kind: 'open', href: '#/product' }, LATER] }),
  msg('news:more', 'and 4 more'),
];
const GROUP = msg('newsgroup:news:a', '6 updates from the team', { kind: 'news', summary: '6 updates from the team', lines: LINES });
const FEED = {
  person: 'jonathan', can_ask: true, cannot_ask: '',
  team: { who: 'x', unread: 0, messages: [] }, you: { who: 'Only you see this', unread: 1, messages: [GROUP] },
  decided: { count: 0, line: '', link: '' },
};

function draw(steps) {
  const first = "window.__calls = []; window.__feed = " + JSON.stringify(FEED) + "; App.talkChat(document.getElementById('scr'), 'you', window.__feed, function (m, b) { window.__calls.push([m, b]); return new Promise(function () {}); }); 1";
  const spec = { defaults: false, hash: '', answers: { '/api/switches': {} }, steps: [{ eval: first }].concat(steps || []) };
  const run = spawnSync(process.execPath, [HARNESS, '-', CHAT], { input: JSON.stringify(spec), encoding: 'utf8', env: Object.assign({}, process.env, { TZ: 'UTC' }) });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  const out = JSON.parse(run.stdout.trim().split('\n').pop());
  assert.deepEqual(out.errors, []);
  return out.steps.map((s) => s.els.scr);
}

const OPEN = { click: { attrs: { 'data-tc-line': 'newsgroup:news:a' }, tag: 'BUTTON' } };

test('the folded news is one summary line, shut, with no rows or buttons drawn', () => {
  const [html] = draw();
  assert.equal((html.match(/class="tc-sum"/g) || []).length, 1);
  assert.ok(html.includes('6 updates from the team') && html.includes('aria-expanded="false"'));
  assert.ok(!html.includes('Emma handed') && !html.includes('Later') && !html.includes('and 4 more'));
});

test('opened, it draws every line in order with its own buttons, and a tap on Later inside it reaches the reply', () => {
  const tap = { click: { attrs: { 'data-tc-reply': 'later', 'data-tc-msg': 'news:b' }, tag: 'BUTTON' } };
  const [, open, tapped] = draw([OPEN, tap]);
  assert.ok(open.includes('aria-expanded="true"') && open.includes('Emma handed Keyboard row') && open.includes('The live frame moved to Product.') && open.includes('and 4 more'));
  assert.equal((open.match(/data-tc-reply="later"/g) || []).length, 2);
  assert.ok(open.includes('href="#/demo"') && open.includes('Open the demo'));
  assert.ok(open.indexOf('Emma handed') < open.indexOf('The live frame'));
  assert.ok(tapped.includes('Later'));   // the tap shows at once as the person's own bubble
});

test('a second tap on the summary shuts it again', () => {
  const [, one, two] = draw([OPEN, OPEN]);
  assert.ok(one.includes('Emma handed') && !two.includes('Emma handed'));
});

test('talk-chat.js draws no scoring card of its own', () => {
  const src = fs.readFileSync(CHAT, 'utf8');
  assert.ok(!/jcards|judgeHtml|m\.judge|data-judge-line|talk\/ask/.test(src));
});
