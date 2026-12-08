// Runs RelateAnswers.event (web/answers/event.js) on a replay in node, with the vendored WebAssembly
// build, and prints the answers for a list of cases; tests/test_web_event.py compares them with the page
// server's.
//
//     node tests/js/web_event_check.mjs web/sessions/example/replay.json CASES.json
//
// CASES.json: {"cases": [{"at": "2026-11-28T11:26:00Z", "idea": null}, ...], "clock": [[deadline, words, seconds_before], ...]}.
// Prints one JSON line: {"answers": [{"answer": {...}} or {"status": 404, "reason": "..."}], "texts": {...},
// "on_answers" (the cases of "on_cases", with the switch on), "clock": [...], "sha": [[text, hex], ...]}.
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { loadRelateNode, openReplay } from '../../web/replay.js';

const require = createRequire(import.meta.url);
const answers = require('../../web/answers/event.js');
if (answers !== globalThis.RelateAnswers) throw new Error('the script must set globalThis.RelateAnswers');

const replay = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const spec = JSON.parse(readFileSync(process.argv[3], 'utf8'));
const queries = JSON.parse(readFileSync(new URL('../../web/queries.json', import.meta.url), 'utf8'));
const relate = await loadRelateNode();
const r = openReplay(relate, replay);

const out = { answers: [], texts: answers.event.texts };
for (const c of spec.cases) {
  r.seek(r.stepAtTime(c.at));
  const ctx = r.context(queries);
  try {
    out.answers.push({ now: ctx.now, answer: answers.event(ctx, c.idea) });
  } catch (e) {
    if (typeof e.status !== 'number') throw e;
    out.answers.push({ now: ctx.now, status: e.status, reason: e.message });
  }
}

// the same cases with the switch `demo_tests` on: a context that carries `switches` (the judges' page carries none)
out.on_answers = [];
for (const c of spec.on_cases || []) {
  r.seek(r.stepAtTime(c.at));
  const ctx = { ...r.context(queries), switches: { demo_tests: true } };
  try {
    out.on_answers.push({ now: ctx.now, answer: answers.event(ctx, c.idea) });
  } catch (e) {
    if (typeof e.status !== 'number') throw e;
    out.on_answers.push({ now: ctx.now, status: e.status, reason: e.message });
  }
}

// the same reads with the switch on and made-up TestRun rows and log entries (tests/test_demo_tests_trust.py):
// each case {"at", "idea", "test_rows": [rows the TestRun read answers], "entries": [log entries added]}
out.trust_answers = [];
for (const c of spec.trust_cases || []) {
  r.seek(r.stepAtTime(c.at));
  const base = r.context(queries);
  const ctx = { ...base, switches: { demo_tests: true }, entries: [...base.entries, ...c.entries],
    rows: (cypher, params) => (cypher === answers.event.texts.TEST_RUNS ? c.test_rows : base.rows(cypher, params)) };
  out.trust_answers.push({ now: ctx.now, answer: answers.event(ctx, c.idea) });
}

// the clock alone, on made-up times: [deadline, words, seconds before the deadline]
out.clock = (spec.clock || []).map(([deadline, words, before]) => {
  const due = Date.parse(deadline) / 1000;
  const now = new Date((due - before) * 1000).toISOString().replace('.000Z', 'Z');
  return [now, answers.event.deadlineLine(null, now, { id: 'e', name: 'e', deadline, words })];
});
out.sha = (spec.sha || []).map((t) => [t, answers.event.sha256Hex(t), createHash('sha256').update(t, 'utf8').digest('hex')]);

console.log(JSON.stringify(out));
