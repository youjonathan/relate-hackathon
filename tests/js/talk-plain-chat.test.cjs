// The Talk chat is plain (src/gatekeeper/app/talk-chat.js), drawn in node through tests/js/app_harness.cjs on a made-up feed whose
// data still carries buttons and edit boxes: none is drawn, a link field is one <a>, his own message is a bubble, a report link opens
// the report, a group folds, and a message of kind "change" is drawn by App.talkChangeBlock when that exists.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const HARNESS = path.join(__dirname, 'app_harness.cjs');
const CHAT = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'talk-chat.js');

function msg(id, text, extra) {
  return Object.assign({ id, from: 'agent', by: '', at: '2026-11-28T11:05:00Z', text, to: '', status: 'ready', note: '', rests_on: [], buttons: [], edit: null }, extra || {});
}
const BUTTONS = [
  { id: 'emma', label: 'Emma', kind: 'reply', href: '' }, { id: 'notyet', label: 'Not yet', kind: 'reply', href: '' },
  { id: 'talk', label: 'Talk about it', kind: 'fill', href: '', text: 'x' },
  { id: 'demo', label: 'Open the demo', kind: 'open', href: '#/demo' }, { id: 'rep', label: 'Open report', kind: 'report', href: '' },
];
const MESSAGES = [
  msg('me1', 'Who should take the keyboard row?', { from: 'me' }),
  msg('q1', 'Who takes the keyboard row? Reply with emma, matthew, or not yet.', { buttons: BUTTONS, edit: { text: 'Brief words', label: 'Brief', opener: 'Edit brief', max: 500 } }),
  msg('l1', 'The demo moved.', { link: { label: 'See the demo', href: '#/demo' }, buttons: BUTTONS }),
  msg('news:report:r9', 'A part report came in.', { link: { label: 'Open report', href: '', report: 'r9' } }),
  msg('c1', 'A change is drafted.', { kind: 'change', change: { id: 'x' } }),
  msg('g1', '2 things done', { kind: 'acts', summary: '2 things done', acts: [msg('a1', 'Helper wrote tests.', { act: { line: 'Helper wrote tests.', names: ['Helper'], brief: 'Write tests', reassign: 'reassign it', stop: true } })] }),
];
const FEED = {
  person: 'jonathan', can_ask: true, cannot_ask: '',
  team: { who: 'x', unread: 0, messages: MESSAGES }, you: { who: 'y', unread: 0, messages: [] },
  decided: { count: 0, line: '', link: '' },
};

function draw(steps, pre) {
  const first = (pre || '') + "window.__feed = " + JSON.stringify(FEED) + "; App.talkChat(document.getElementById('scr'), 'team', window.__feed); 1";
  const spec = { defaults: false, hash: '', answers: { '/api/switches': {} }, steps: [{ eval: first }].concat(steps || []) };
  const run = spawnSync(process.execPath, [HARNESS, '-', CHAT], { input: JSON.stringify(spec), encoding: 'utf8', env: Object.assign({}, process.env, { TZ: 'UTC' }) });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  const out = JSON.parse(run.stdout.trim().split('\n').pop());
  assert.deepEqual(out.errors, []);
  return out.steps.map((s) => s.els.scr);
}
const rows = (html) => html.split('<div class="tc-row').slice(1);

test('a feed with buttons and edit boxes in its data draws no pill, no textarea, no input', () => {
  const [html] = draw();
  assert.ok(!/tc-pill|<textarea|<input|data-tc-reply|data-tc-fill|data-tc-edit|Not yet|Talk about it|Edit brief/.test(html));
  assert.ok(html.includes('Reply with emma, matthew, or not yet.'));
  assert.ok(!/<button[^>]*tc-pill/.test(html));
});

test('his own message is a bubble and the app\'s reply is plain text', () => {
  const [html] = draw();
  assert.ok(/<div class="tc-b">Who should take the keyboard row\?<\/div>/.test(html));
  assert.ok(/<div class="tc-say">Who takes the keyboard row\?/.test(html));
  assert.ok(!/class="tc-b[ "][^>]*>Who takes/.test(html));
});

test('a link field draws as one <a> after the text, and a message with many buttons still has at most one link', () => {
  const [html] = draw();
  const r = rows(html).filter((x) => x.includes('The demo moved.'))[0];
  assert.equal((r.match(/<a /g) || []).length, 1);
  assert.ok(r.includes('href="#/demo"') && r.indexOf('The demo moved.') < r.indexOf('See the demo'));
  rows(html).forEach((x) => assert.ok((x.match(/<a class="tc-lk"/g) || []).length <= 1));
});

test('a report link opens the report in the chat and Close puts it away', () => {
  const [shut, opened, closed] = draw([
    { click: { attrs: { 'data-tc-report': 'r9' }, tag: 'A' } },
    { click: { attrs: { 'data-tc-rclose': 'r9' }, tag: 'A' } },
  ], "window.__orig = App.get; App.get = function (u) { return Promise.resolve({ ok: true, text: 'Full report words', branch: 'b', commit: 'c', tests: 't' }); }; ");
  assert.ok(shut.includes('data-tc-report="r9"') && !shut.includes('Full report words'));
  assert.ok(opened.includes('Reading the report') || opened.includes('Full report words'));
  assert.ok(!closed.includes('Full report words'));
});

test('a group still folds and opens, with Reassign and Stop as plain links', () => {
  const OPENG = { click: { attrs: { 'data-tc-line': 'g1' }, tag: 'BUTTON' } };
  const OPENR = { click: { attrs: { 'data-tc-row': 'a1' }, tag: 'BUTTON' } };
  const [shut, one, two] = draw([OPENG, OPENR]);
  assert.ok(shut.includes('2 things done') && !shut.includes('wrote tests.'));
  assert.ok(one.includes('wrote tests.') && one.includes('tc-step'));
  assert.ok(/<a class="tc-link"[^>]*data-tc-reassign/.test(two) && /<a class="tc-link"[^>]*data-tc-stop/.test(two) && two.includes('Brief: Write tests'));
  assert.ok(!/<textarea|tc-pill/.test(two));
});

test('a message of kind change draws nothing without App.talkChangeBlock and goes through it when it exists', () => {
  const [none] = draw();
  assert.ok(!none.includes('A change is drafted.') && !none.includes('CHANGE-BLOCK'));
  const [some] = draw([], "window.__asked = []; App.talkChangeBlock = function (m) { window.__asked.push(m.id); return '<div class=\"cb\">CHANGE-BLOCK ' + m.id + '</div>'; }; ");
  assert.ok(some.includes('CHANGE-BLOCK c1'));
});
