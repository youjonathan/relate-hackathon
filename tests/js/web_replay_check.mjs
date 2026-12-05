// Loads web/replay.js with the vendored WebAssembly build in node, moves a replay to its last step,
// and prints what the database holds there (items and links, the two queries of
// demo/store/make_store.py's `dump`), then checks seeking back and forward.
//
//     node tests/js/web_replay_check.mjs web/sessions/example/replay.json
//
// Prints one JSON line: {"last", "middle", "step", "back", "fresh", "again", "count", "stepAtTime", "error"}.
import { readFileSync } from 'node:fs';
import { loadRelateNode, openReplay, ReplayError } from '../../web/replay.js';

const ITEMS = 'MATCH (n) RETURN labels(n) AS kind, properties(n) AS props';
const LINKS = 'MATCH (a)-[r]->(b) RETURN type(r) AS type, labels(a) AS from_kind, properties(a).id AS from_id, '
  + 'labels(b) AS to_kind, properties(b).id AS to_id, properties(r) AS props';

const dump = (r) => ({ items: r.rows(ITEMS), links: r.rows(LINKS) });

const replay = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const relate = await loadRelateNode();
const r = openReplay(relate, replay);
const last = replay.steps.length - 1;
const middle = Math.floor(last / 2);

r.seek(last);
const out = { count: r.count, last: dump(r), middle };
r.seek(middle);
out.step = r.position();
out.back = dump(r);
out.fresh = dump((() => { const f = openReplay(relate, replay); f.seek(middle); return f; })());
r.seek(last);
out.again = dump(r);
out.stepAtTime = [r.stepAtTime(replay.last_at), r.stepAtTime('1999-01-01T00:00:00Z'), r.stepAtTime(replay.steps[middle].at)];
out.entries = r.entries().length;

// an engine error comes back in `run`, and throws from `rows`
out.runError = r.run('BAD QUERY').error;
try { r.rows('BAD QUERY'); out.rowsThrew = false; } catch (e) { out.rowsThrew = e instanceof ReplayError; }
try { r.seek(replay.steps.length); out.seekThrew = false; } catch (e) { out.seekThrew = e instanceof ReplayError; }

console.log(JSON.stringify(out));
