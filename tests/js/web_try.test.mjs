// Runs the pure logic of web/try.js and the sample story's steps in node, and prints one JSON line.
//
//     node tests/js/web_try.test.mjs tests/fixtures/web_story_sample.json
import { readFileSync } from 'node:fs';
import { loadRelateNode, openReplay } from '../../web/replay.js';
import { acceptsWords, answersAfter, cleanBody, fingerprintOf, hits, rowsFor, saidIds } from '../../web/try.js';

const story = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const ask = story.beats[0], tap = story.beats[2];
const held = story.held.map((h) => h.text);
const out = {};

out.accepts = {
  pick: acceptsWords(ask.pick, ask.accepts),
  upper: acceptsWords('Please make it a TEXT MESSAGE', ask.accepts),
  texts: acceptsWords('texts only', ask.accepts),
  off: acceptsWords('what is the weather', ask.accepts),
  empty: acceptsWords('', ask.accepts),
  noLists: acceptsWords('text message', []),
};

const feed = {
  person: 'maya',
  team: { who: 'Maya sees this', unread: 0, messages: [
    { id: 'a', from: 'agent', text: held[0], status: 'ready', buttons: [], rests_on: [], note: '' },
    { id: 'b', from: 'agent', text: 'Handed.', status: 'ready', note: 'Brief for the helper: ' + held[0], buttons: [{ id: 'x', label: held[0] }, { id: 'y', label: 'Keep' }], rests_on: [{ label: held[0], href: '' }, { label: 'Line', href: '' }], edit: { text: held[0] } },
  ] },
  you: { who: 'Only you see this', unread: 0, messages: [] },
};
const cleaned = cleanBody(feed, held);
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

out.answers = {
  start: Object.keys(answersAfter(story, 0, null)).sort(),
  afterAsk: answersAfter(story, 1, null)['GET /api/talk/chat'].body.team.messages.length,
  afterConfirm: answersAfter(story, 2, null)['GET /api/talk/chat'].body.team.messages.length,
  afterTap: answersAfter(story, 3, tap.choices[0])['GET /api/talk/chat'].body.team.messages.length,
  startMessages: answersAfter(story, 0, null)['GET /api/talk/chat'].body.team.messages.length,
  saidStart: [...saidIds(story, 0, null)],
  saidTap: [...saidIds(story, 3, tap.choices[1])].length,
};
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
console.log(JSON.stringify(out));
