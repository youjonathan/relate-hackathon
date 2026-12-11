// Runs the pure logic of web/try.js and the sample story's steps in node, and prints one JSON line.
//
//     node tests/js/web_try.test.mjs tests/fixtures/web_story_sample.json     (the sample is the default)
//     node --test tests/js/web_try.test.mjs                                    (runs it and only checks that it does not fail)
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { loadRelateNode, openReplay } from '../../web/replay.js';
import { pairOf, answersAfter, cleanBody, choiceFor, fingerprintOf, hits, isDecision, rowsFor, saidOf, shortSignature, statementsOf, stepState } from '../../web/try.js';

const story = JSON.parse(readFileSync(process.argv[2] || new URL('../fixtures/web_story_sample.json', import.meta.url), 'utf8'));
const ask = story.beats[0], tap = story.beats[2];
const held = story.held.map((h) => h.text);
const out = {};

out.decision = {
  pick: isDecision(ask.pick, ask.pick),
  case: isDecision(ask.pick.toUpperCase().replace(/[,.]/g, ' !'), ask.pick),
  spaces: isDecision('  ' + ask.pick.replace(/ /g, '   ') + '  ', ask.pick),
  empty: isDecision('', ask.pick),
  noPick: isDecision('anything', ''),
  opposite: ['Keep the app; no keyboard row.', 'No keyboard row.', 'Who takes Keyboard row?', 'You paste from an app, not from the keyboard.', 'keyboard', ask.pick + ' Not.'].map((t) => isDecision(t, ask.pick)),
};

const feed = {
  person: 'jonathan',
  team: { who: 'Jonathan sees this', unread: 0, messages: [
    { id: 'a', from: 'agent', text: held[0], status: 'ready', buttons: [], rests_on: [], note: '' },
    { id: 'b', from: 'agent', text: 'Handed.', status: 'ready', note: 'Brief for the helper: ' + held[0], buttons: [{ id: 'x', label: held[0] }, { id: 'y', label: 'Keep' }], rests_on: [{ label: held[0], href: '' }, { label: 'Line', href: '' }], edit: { text: held[0] } },
  ] },
  you: { who: 'Only you see this', unread: 0, messages: [] },
};
const cleaned = cleanBody(feed, held, new Set([pairOf('b', 'y')]));
out.clean = {
  ids: cleaned.team.messages.map((m) => m.id),
  note: cleaned.team.messages[0].note,
  buttons: cleaned.team.messages[0].buttons.map((b) => b.label),
  rests: cleaned.team.messages[0].rests_on.map((r) => r.label),
  edit: cleaned.team.messages[0].edit.text,
  original: feed.team.messages[0].text === held[0],
  anyHit: JSON.stringify(cleaned).includes(held[0]),
  hitsEmpty: hits('', held), hitsText: hits('x ' + held[0], held),
};

const goLater = { team: { who: 'x', unread: 0, messages: [
  { id: 'n', from: 'agent', text: 'Next: one thing.', status: 'ready', buttons: [{ id: 'go', kind: 'reply', label: 'Go on' }, { id: 'later', kind: 'reply', label: 'Later' }], rests_on: [] },
  { id: 'p', from: 'agent', text: 'Who takes it?', status: 'ready', buttons: [{ id: 'helper:a', kind: 'reply', label: 'a' }, { id: 'notyet', kind: 'reply', label: 'Not yet' }], rests_on: [] },
] }, you: { who: 'y', unread: 0, messages: [] } };
goLater.team.messages[0].buttons.push({ id: 'open', kind: 'open', label: 'Open', href: '#/research' });
goLater.team.messages[0].buttons.push({ id: 'open2', kind: 'open', label: 'Open the demo', href: '#/demo' }, { id: 'open3', kind: 'open', label: 'Open the demo', href: '#/demo/steps' });
goLater.team.messages[0].buttons.push({ id: 'helper:a', kind: 'reply', label: 'a' });   // the same id on another message is not a recorded choice
goLater.team.messages[0].buttons.push({ id: 'notyet', kind: 'reply', label: 'Not yet' });   // the opening message's own "Not yet"
goLater.team.messages[1].buttons.push({ id: 'open', kind: 'open', label: 'Open the change', href: '#/new/x' });
const noGoLater = cleanBody(goLater, held, new Set([pairOf('p', 'helper:a')]));
out.goLater = noGoLater.team.messages.map((m) => m.buttons.map((b) => b.id));

out.statements = { sample: statementsOf(story.beats[1]), none: statementsOf({ statement: 's' }) };

out.answers = {
  start: Object.keys(answersAfter(story, 0, null)).sort(),
  afterAsk: answersAfter(story, 1, null)['GET /api/talk/chat'].body.team.messages.length,
  afterConfirm: answersAfter(story, 2, null)['GET /api/talk/chat'].body.team.messages.length,
  afterTap: answersAfter(story, 3, tap.choices[0])['GET /api/talk/chat'].body.team.messages.length,
  startMessages: answersAfter(story, 0, null)['GET /api/talk/chat'].body.team.messages.length,
};
// the overrule: the sample's helper choices get the sentence a person sends in the talk box
const overrule = { choices: tap.choices.map((c) => (c.heard ? Object.assign({}, c, { said: 'give Keyboard row to ' + c.label }) : c)) };
const first = overrule.choices[0], second = overrule.choices[1];
const place = (beat) => ({ beat, playing: false, queriesOpened: false });
const panel = (beat) => ['ask', 'confirm', 'watch', 'tap', 'queries'].map((id) => stepState(id, place(beat)));
out.overrule = {
  said: saidOf(overrule),
  firstButton: (choiceFor(overrule, 'give Keyboard row to ' + first.label) || {}).button === first.button,
  secondTyped: (choiceFor(overrule, '  Give keyboard row to ' + second.label.toUpperCase() + '. ') || {}).button === second.button,
  other: ['', 'give Groundwork to ' + first.label, 'Who takes Keyboard row?', ask.pick, 'give Keyboard row to'].map((t) => choiceFor(overrule, t) === undefined),
  noSaid: choiceFor(tap, 'give Keyboard row to ' + first.label) === undefined,
  panelAtOverrule: panel(2),
  panelAfterOverrule: panel(3),
  panelAfterQueries: stepState('queries', { beat: 3, playing: false, queriesOpened: true }),
};
out.signature = shortSignature(new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]));
out.fingerprint = fingerprintOf(new Uint8Array([0xa1, 0xb2, 0xc3, 0xd4, 0xe5, 0xf6, 0x07, 0x08]));
out.rows = [...rowsFor([{ id: 'm1', text: 'one' }, { id: 'm2', text: 'two' }, { id: 'm3', text: 'three' }], ['one', 'pending label', 'two', 'three'])];

// the story's steps run, and each choice's steps follow the trunk
const relate = await loadRelateNode();
const HEARD = 'MATCH (a:Agent)-[:HEARD]->(e:Heard)-[:OF]->(h:Handout) RETURN a.name AS helper, e.at AS at ORDER BY at';
out.plays = [];
for (const choice of tap.choices) {
  const rep = { copy: story.copy, kinds: story.kinds, first_at: story.first_at, last_at: story.last_at, steps: story.steps.slice() };
  const r = openReplay(relate, rep);
  r.seek(story.start);
  const atStart = r.run('MATCH (v:Version) RETURN count(v) AS n').rows[0].n;
  r.seek(story.beats[1].run);
  const afterConfirm = r.run('MATCH (v:Version) RETURN count(v) AS n').rows[0].n;
  r.seek(story.beats[1].play);
  rep.steps.push(...choice.steps);
  if (choice.steps.length) r.seek(choice.play);
  out.plays.push({ button: choice.button, atStart, afterConfirm, position: r.position(), heard: r.run(HEARD).rows,
    queries: story.queries.map((q) => r.run(q.text).rows.length), heardAt: choice.heard || null });
  r.close();
}
// the shim: a route function that throws is answered with 500 and a small JSON body, and fetch does not throw
const logged = [];
const sandbox = { location: { search: '?try' }, console: { error: (m) => logged.push(String(m)) }, URL, Response, Promise, JSON, Object, setTimeout, clearTimeout };
sandbox.window = { fetch: async () => new Response('real') };
vm.createContext(sandbox);
vm.runInContext(readFileSync(new URL('../../web/shim.js', import.meta.url), 'utf8'), sandbox);
const shim = sandbox.window.RelateShim;
const shimOut = {};
shim.route((req) => { if (req.path === '/api/boom') throw new Error('boom'); if (req.path === '/api/later') return Promise.reject(new Error('later')); return { status: 200, body: { ok: true } }; });
for (const path of ['/api/boom', '/api/later', '/api/fine']) {
  const r = await sandbox.window.fetch(path);
  shimOut[path] = { status: r.status, body: await r.json() };
}
out.shim = { answers: shimOut, logged, realFetch: await (await sandbox.window.fetch('/other')).text() };
console.log(JSON.stringify(out));
