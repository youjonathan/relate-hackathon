// Runs RelateAnswers.notes (web/answers/notes.js) in node, with the vendored WebAssembly build; tests/test_web_notes.py
// compares what it prints with the page server's.
//
//     node tests/js/web_notes_check.mjs replay web/sessions/example/replay.json '["2026-11-28T11:03:30Z", ...]'
//     node tests/js/web_notes_check.mjs rows ROWS.json
//     node tests/js/web_notes_check.mjs shim web/sessions/example/replay.json
//
// replay: prints {"now": [...], "answers": [...]} (the answer at each time). rows: ROWS.json is {"rows": [...], "kinds": {...}}, the
// rows the edits read gives; prints the answer. shim: prints {"get": {status, body}, "seen": {status, body}, "bad": {...},
// "text": the Cypher text}, from the page's shim with the replay at its last step.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { loadRelateNode, openReplay } from '../../web/replay.js';

const require = createRequire(import.meta.url);
const answers = require('../../web/answers/notes.js');
if (answers !== globalThis.RelateAnswers) throw new Error('the script must set globalThis.RelateAnswers');
const mode = process.argv[2];

if (mode === 'rows') {
  const spec = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const ctx = { rows: (cypher) => { if (cypher !== answers.notes.texts.EDITS) throw new Error('unexpected query'); return spec.rows; }, kinds: spec.kinds };
  console.log(JSON.stringify({ answer: answers.notes(ctx) }));
} else {
  const replay = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const queries = JSON.parse(readFileSync(new URL('../../web/queries.json', import.meta.url), 'utf8'));
  const r = openReplay(await loadRelateNode(), replay);
  if (mode === 'replay') {
    const out = { now: [], answers: [], text: answers.notes.texts.EDITS };
    for (const at of JSON.parse(process.argv[4])) {
      r.seek(r.stepAtTime(at));
      const ctx = r.context(queries);
      out.now.push(ctx.now);
      out.answers.push(answers.notes(ctx));
    }
    console.log(JSON.stringify(out));
  } else {
    globalThis.window = globalThis;
    globalThis.fetch = async () => new Response('{}', { status: 200 });
    require('../../web/shim.js');
    r.seek(r.count - 1);
    window.RelateShim.ready(() => r.context(queries));
    const call = async (path, method, body) => {
      const res = await window.fetch(path, { method, body });
      return { status: res.status, body: await res.json() };
    };
    const out = { get: await call('/api/notes', 'GET'),
                  seen: await call('/api/notes/seen', 'POST', JSON.stringify({ edit: 'notesedit-jonathan-0123456789abcdef', version: '' })),
                  after: await call('/api/notes', 'GET') };
    console.log(JSON.stringify(out));
  }
}
