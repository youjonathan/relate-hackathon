// Loads the app's answers (web/answers/*.js) with the vendored WebAssembly build in node, moves a replay to a
// point in time, and prints the answers the page server gives for the same routes there.
//
//     node tests/js/web_answers_check.mjs web/sessions/example/replay.json web/queries.json [ISO time]
//     node tests/js/web_answers_check.mjs --labels cases.json
//     node tests/js/web_answers_check.mjs --changes case.json
//
// The first form prints one JSON line: {"step", "now", "copies", "changes", "change": {id: ...}, "helpers",
// "graph": {"": ..., id: ...}, "notFound": {"change", "graph"}}; with no time the replay's last step. The
// second reads a list of {"name", "entries", "version"} and prints, for each, the labels of that version's
// pieces of work, or the error's text. The third reads {"rows", "entries"} (the version rows the CHANGES query
// answers and the change log's entries) and prints the ids of the change list, in its order.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { loadRelateNode, openReplay } from '../../web/replay.js';

const require = createRequire(import.meta.url);
require('../../web/answers/labels.js');
require('../../web/answers/sorting.js');
require('../../web/answers/pagedata.js');
const A = globalThis.RelateAnswers;

if (process.argv[2] === '--labels') {
  const cases = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const out = {};
  for (const c of cases) {
    try {
      const found = A.Labels.labelsOf(c.entries, c.version);
      out[c.name] = {
        labels: found.labels.map((w) => [w.work, w.agent, w.label]), total: found.total, coverage: found.coverage(),
        each: Object.fromEntries(found.labels.map((w) => [w.work, A.Labels.labelOf(c.entries, w.work, c.version)])),
      };
    } catch (e) {
      out[c.name] = { error: e.message };
    }
  }
  console.log(JSON.stringify(out));
} else if (process.argv[2] === '--changes') {
  const c = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const ctx = { entries: c.entries, queries: { pagedata: { CHANGES: 'CHANGES', PART_NAMES: 'PART_NAMES' } },
                rows: (q) => (q === 'CHANGES' ? c.rows : []) };
  console.log(JSON.stringify(A.changes(ctx).changes.map((v) => v.id)));
} else {
  const replay = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  const queries = JSON.parse(readFileSync(process.argv[3], 'utf8'));
  const relate = await loadRelateNode();
  const r = openReplay(relate, replay);
  const step = process.argv[4] ? r.stepAtTime(process.argv[4]) : r.count - 1;
  r.seek(step);
  const ctx = r.context(queries);
  const out = { step, now: ctx.now, copies: A.copies(ctx), changes: A.changes(ctx), change: {}, graph: {} };
  out.helpers = A.helpers(ctx);
  out.graph[''] = A.graph(ctx, null);
  for (const v of out.changes.changes) {
    out.change[v.id] = A.change(ctx, v.id);
    out.graph[v.id] = A.graph(ctx, v.id);
  }
  out.notFound = {};
  for (const [name, fn] of [['change', A.change], ['graph', A.graph]]) {
    try {
      fn(ctx, 'nope');
      out.notFound[name] = null;
    } catch (e) {
      out.notFound[name] = { status: e.status, message: e.message, isNotFound: e instanceof A.NotFound || e.isNotFound === true };
    }
  }
  console.log(JSON.stringify(out));
}
