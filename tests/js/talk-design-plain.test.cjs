// A design round's message in Talk (src/gatekeeper/app/talk-chat.js) is plain: the version pictures and "Open side by side" stay, and no
// "Pick this" button, mix box or "Pin a note" link is drawn (a pick is typed, pins are made on the Design screen). The real compare view draws it.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const HARNESS = path.join(__dirname, 'app_harness.cjs');
const APP = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');

const COMPARE = {
  kind: 'design', id: 'r1', title: 'the step “Paste”', now: { label: 'Now', url: '/p/now.png', width: 100, height: 80 },
  items: [1, 2].map((n) => ({ n, label: String(n), title: 'Version ' + n, url: '/p/' + n + '.png', width: 100, height: 80, picture: 'pic' + n, files: [], branch: 'b' + n, state: 'open', try: null })),
  advice: { n: 2, why: 'it is clearer', by: 'emma', who: 'emma' }, pick: null, can_pick: true, pick_url: '/api/design/r1/pick', open: '#/compare/r1',
};
const READY = { id: 'design:r1:ready', from: 'agent', by: '', at: '2026-11-28T11:05:00Z', text: 'emma made 2 versions. Reply with pick and a number.', to: '', status: 'ready', note: '', rests_on: [],
  buttons: [{ id: 'open', label: 'Open side by side', kind: 'open', href: '#/compare/r1' }, { id: 'pick:1', label: 'Version 1', kind: 'reply', href: '' }, { id: 'pick:2', label: 'Version 2', kind: 'reply', href: '' }],
  edit: null, compare: COMPARE };

test('a design round in Talk draws the version pictures and no Pick button, mix box or Pin a note link', () => {
  const feed = { person: 'jonathan', can_ask: true, cannot_ask: '', team: { who: 'x', unread: 0, messages: [READY] }, you: { who: 'y', unread: 0, messages: [] }, decided: { count: 0, line: '', link: '' } };
  const spec = { defaults: false, hash: '', answers: { '/api/switches': { pins_options: true } },
    steps: [{ eval: "App.switchOn = function () { return true; }; App.talkChat(document.getElementById('scr'), 'team', " + JSON.stringify(feed) + "); 1" }] };
  const run = spawnSync(process.execPath, [HARNESS, '-', path.join(APP, 'talk-chat.js'), path.join(APP, 'compare-view.js')], { input: JSON.stringify(spec), encoding: 'utf8', env: Object.assign({}, process.env, { TZ: 'UTC' }) });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  const out = JSON.parse(run.stdout.trim().split('\n').pop());
  assert.deepEqual(out.errors, []);
  const html = out.steps[0].els.scr;
  assert.ok(html.includes('data-cv="r1"') && html.includes('/p/1.png') && html.includes('/p/2.png') && html.includes('Version 2'), html);
  assert.ok(html.includes('Reply with pick and a number.'));
  assert.ok(!/Pick this|cv-pick|data-cv-pick|Pin a note|cv-note|cv-mix|<textarea|<button/.test(html), html);
});
