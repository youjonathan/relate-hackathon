// Runs the judges' page's shim (web/shim.js) and the event answer (web/answers/event.js) in node, on a replay, with a
// stand-in for the page's fetch of the app's switch file; tests/test_web_shim_switch.py compares what it prints.
//
//     node tests/js/web_shim_switch_check.mjs web/sessions/example/replay.json MODE
//
// MODE is what the switch file's fetch gives: "true", "false", "missing" (a 404), "throws" (the fetch fails), "other"
// (demo_tests is a string, not true) or "nokey" (a file with no demo_tests). Prints one JSON line:
// {"event": <the body of GET /api/event>, "switches": <the status of GET /api/switches>, "fetched": [addresses]}.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { loadRelateNode, openReplay } from '../../web/replay.js';

const require = createRequire(import.meta.url);
const mode = process.argv[3];
const fetched = [];
const FILES = { true: { demo_tests: true, research: true }, false: { demo_tests: false }, other: { demo_tests: 'true' }, nokey: { research: true } };

globalThis.window = globalThis;
globalThis.fetch = async (input) => {
  const raw = typeof input === 'string' ? input : input.url;
  fetched.push(raw);
  if (!raw.endsWith('switches.json')) throw new Error('unexpected fetch ' + raw);
  if (mode === 'throws') throw new TypeError('network');
  if (mode === 'missing') return new Response('not found', { status: 404 });
  return new Response(JSON.stringify(FILES[mode]), { status: 200 });
};
require('../../web/shim.js');
for (const f of ['labels', 'sorting', 'pagedata', 'event']) require(`../../web/answers/${f}.js`);

const replay = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const queries = JSON.parse(readFileSync(new URL('../../web/queries.json', import.meta.url), 'utf8'));
const r = openReplay(await loadRelateNode(), replay);
r.seek(r.stepAtTime(replay.steps[replay.steps.length - 1].at));
const early = window.fetch('/api/event');   // asked before the page says ready: waits, and still gets the switch
window.RelateShim.ready(() => r.context(queries));
const body = await (await early).json();
const sw = await window.fetch('/api/switches');
console.log(JSON.stringify({ event: body, switches: sw.status, fetched }));
