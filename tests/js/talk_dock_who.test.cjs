// The Talk dock's one small grey line of which one answers (src/gatekeeper/app/talk-dock.js): read from GET /api/assistant `source`
// when the dock mounts, again when the feed's can_ask changes; stores nothing. Run in node through tests/js/app_harness.cjs.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const APP = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
const HARNESS = path.join(__dirname, 'app_harness.cjs');

const STUB = [
  "window.__store = {}; window.__cls = {}; window.clearTimeout = function () {};",
  "document.body = { classList: { add: function (n) { window.__cls[n] = true; }, remove: function (n) { delete window.__cls[n]; } } };",
  "window.localStorage = { getItem: function (k) { return k in window.__store ? window.__store[k] : null; }, setItem: function (k, v) { window.__store[k] = String(v); } };",
  "(function () { var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; }; window.__store['td-day'] = d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); })();",
  "window.__store['td-tab-product'] = 'team';",
  "App.screen('product', { built: false, nav: 'product', topbar: function () { return ''; } });",
].join('\n');

function feed(canAsk) {
  return { person: 'jonathan', can_ask: canAsk, cannot_ask: canAsk ? '' : 'Talk is not connected on this laptop.',
    team: { who: 'Jonathan, Emma and Matthew see this', unread: 0, messages: [] }, you: { who: 'Only you see this', unread: 0, messages: [] },
    decided: { count: 0, line: '', link: '' } };
}

function run(answers, steps) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'talk-who-'));
  const stub = path.join(dir, 'stub.js');
  fs.writeFileSync(stub, STUB);
  const spec = { defaults: false, hash: '#/product', person: 'jonathan', answers: Object.assign({ '/api/switches': { talk: true } }, answers), steps: steps || [] };
  const r = spawnSync(process.execPath, [HARNESS, '-', stub, path.join(APP, 'talk-record.js'), path.join(APP, 'talk-dock.js')],
    { input: JSON.stringify(spec), encoding: 'utf8', env: Object.assign({}, process.env, { TZ: 'UTC' }) });
  fs.rmSync(dir, { recursive: true, force: true });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const out = JSON.parse(r.stdout.trim().split('\n').pop());
  assert.deepEqual(out.errors, []);
  return out;
}
const text = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

const CASES = [
  ['key', { source: 'key' }, 'Answering: your Anthropic key'],
  ['claude', { source: 'claude' }, 'Answering: your Claude Code'],
  ['none', { source: 'none', step: 'signin' }, 'None connected. Settings shows how to connect.'],
  ['relay', { source: 'relay', relay_host: 'x' }, 'None connected. Settings shows how to connect.'],
  ['a call that failed', { $fail: true }, 'None connected. Settings shows how to connect.'],
];
for (const [name, answer, words] of CASES) {
  test('source ' + name + ' says: ' + words, () => {
    const out = run({ '/api/talk/chat': feed(true), '/api/assistant': answer });
    const foot = out.els['td-foot'];
    assert.ok(text(foot).includes(words), foot);
    assert.equal((foot.match(/td-answer/g) || []).length, 1);
    assert.ok(foot.includes('Jonathan, Emma and Matthew see this'));   // the who line stays
    assert.ok(foot.indexOf('td-who">Jonathan') < foot.indexOf('td-answer'));
  });
}

const OR_KEY = 'Or use an Anthropic key. See Settings.';
for (const [name, answer, shown] of [['none', { source: 'none', step: 'signin' }, true], ['a call that failed', { $fail: true }, true], ['key', { source: 'key' }, false], ['claude', { source: 'claude' }, false]]) {
  test('with can_ask false and source ' + name + ' the cannot_ask box stays and the key line is ' + (shown ? 'drawn once, linked to Settings' : 'not drawn'), () => {
    const out = run({ '/api/talk/chat': feed(false), '/api/assistant': answer });
    const foot = out.els['td-foot'];
    assert.ok(foot.includes('td-cant') && text(foot).includes('Talk is not connected on this laptop.'));
    assert.ok(!text(foot).includes('None connected') && !text(foot).includes('Answering:'));
    assert.equal(foot.replace(/<[^>]+>/g, '').split(OR_KEY).length - 1, shown ? 1 : 0);   // the tags stripped with no space, as a reader sees it
    if (shown) assert.ok(/<a [^>]*href="#\/settings"[^>]*>See Settings<\/a>/.test(foot), foot);
    else assert.ok(!foot.includes('#/settings'));
  });
}

test('it is read once at the mount and again only when can_ask changes; nothing is stored or posted', () => {
  const steady = run({ '/api/talk/chat': feed(true), '/api/assistant': { source: 'claude' } }, [{ fire: 4000 }, { fire: 4000 }]);
  assert.equal(steady.fetched.filter((p) => p === '/api/assistant').length, 1);
  assert.deepEqual(steady.posted, []);
  const changed = run({ '/api/talk/chat': [feed(false), feed(true)], '/api/assistant': [{ source: 'none', step: 'signin' }, { source: 'claude' }] },
    [{ fire: 4000 }, { eval: "Object.keys(window.__store).sort()" }]);
  assert.equal(changed.fetched.filter((p) => p === '/api/assistant').length, 2);
  assert.ok(text(changed.els['td-foot']).includes('Answering: your Claude Code'));
  assert.deepEqual(changed.steps[1].value, ['td-day', 'td-tab-product']);   // only what the stand-in put there: no new storage
  assert.deepEqual(changed.posted, []);
});

test('a read that failed is tried again on the next feed, and the later answer shows', () => {
  const out = run({ '/api/talk/chat': feed(true), '/api/assistant': [{ $fail: true }, { source: 'claude' }] }, [{ fire: 4000 }]);
  assert.equal(out.fetched.filter((p) => p === '/api/assistant').length, 2);
  assert.ok(text(out.els['td-foot']).includes('Answering: your Claude Code'), out.els['td-foot']);
  assert.deepEqual(out.posted, []);
});
