// The browser replay page (docs/web-page.md), kept for its parity and story tests and not part of the judges' path: loads the Relate WebAssembly build and a saved
// session's replay, keeps the page's own clock, and runs the control bar and the query drawer. The
// app's screens read their answers through shim.js from the database this file holds at the clock's
// step. ESM; no outside library.
import { openReplay, loadRelateBrowser } from './replay.js';

const FAST = 40;              // quiet stretches run this many times faster than real time (tools/graph-recording PACE)
const BEFORE_MS = 30 * 1000;  // real time from this long before a signed change of mind ...
const AFTER_MS = 60 * 1000;   // ... to this long after it
const LEAD_MS = 3 * 1000;     // the page opens this long before the newest signed change and plays on by itself
const LIGHT_MS = 30 * 1000;   // a signed change shows its opening light for this long after it is signed
const DRAG_PAUSE_MS = 150;    // a drag of the slider moves the database once it has paused this long
const LIFT_MS = 120;          // the app draws what it was given within this long of the last answer
const VEIL_MAX_MS = 5000;     // the veil never stays longer than this
const APP_W = 1440, APP_H = 900;   // the app is drawn for exactly this frame (look.css)
const TICK_MS = 100;
const ROW_CAP = 200;
const DOCS_PAGE = '../docs/look-at-the-graph.md';
const DOCS_VERSION_AT = /Version \{id: '([^']+)'\}/;   // the docs' queries name the version they are written for
const NEWEST_REPLACING = 'MATCH (v:Version)-[:REPLACES]->(:Version) RETURN v.id AS id ORDER BY v.at DESC, v.id DESC LIMIT 1';
const NEWEST_ANY = 'MATCH (v:Version) RETURN v.id AS id ORDER BY v.at DESC, v.id DESC LIMIT 1';
const LOCAL_RUN = 'To run it from a folder on your laptop: `python3 -m http.server 8000` in the repo\'s top folder, then open http://localhost:8000/web/ (browsers do not load WebAssembly from file://).';

const $ = (id) => document.getElementById(id);

let relate = null;      // the imported relate.js
let replay = null;      // the session's replay.json
let replayer = null;    // openReplay(...): the database and its position
let queries = null;     // web/queries.json
let first = 0, last = 0;       // the session's first and last step times (ms)
let times = [];                // the distinct step times (ms), ascending
let signs = [];                // the times (ms) of the signed changes of mind
let windows = [];              // [start, end] ms around each signed change of mind
let docVersion = null;         // the version id the docs' queries are written for
let wipePending = false;       // the Graph starts fresh at the next chance, so a version's opening light plays
let veilToken = 0, veilTimer = null, afterLift = null;
let dragging = false, dragTimer = null;
let autoPending = false;       // the page plays by itself once the first drawing is up, unless the judge acts first
let statusLocked = false;      // an error line is showing ('replay' when the replay stopped, which Reset clears)
let clock = 0;                 // the page's clock (ms)
if (window.Sky) window.Sky.setNow(() => clock);   // the sky's moon follows the replay's clock, not the wall's
let playing = false, timer = null, lastWall = 0;
let capStep = null;            // Try mode: the database never goes past this step, whatever the clock says
let paceScale = 1;             // Try mode: wall time is run this many times faster, so a play ends in time
let onPlayEnd = null;          // Try mode: called when a play reaches its end
let redact = null;             // Try mode: leaves a held line out of a query's table
let resetHook = null;          // Try mode: the Reset buttons put the story back instead of replaying the session
let versionId = null;          // the id the drawer's queries use
let docQueries = [];           // [{label, text}] read from the docs page

// ---- small helpers ----
function iso(ms) { return new Date(Math.floor(ms / 1000) * 1000).toISOString().replace('.000Z', 'Z'); }
function whenText(ms) {
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  const zone = (new Intl.DateTimeFormat([], { timeZoneName: 'short' }).formatToParts(d).find((x) => x.type === 'timeZoneName') || {}).value || '';
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${zone ? ' ' + zone : ''}`;
}
function setStatus(text, bad, kind) {
  const el = $('rp-status');
  el.textContent = text;
  el.classList.toggle('rp-error', !!bad);
  if (bad) statusLocked = kind || true;
}
function refreshStatus() {   // the one line of what is going on
  if (statusLocked || document.body.dataset.rpState !== 'ready' || document.body.dataset.rpMode === 'try') return;
  setStatus('Relate is running in this page: the saved session’s records were replayed into it. ' +
    (playing ? 'Play is running; pause it, drag the slider or step at any time.' : 'Drag the slider or press Play.'));
}
function fail(text) {
  document.body.dataset.rpState = 'failed';
  $('rp-veil').hidden = true;
  setStatus(text, true);
  if (window.RelateShim) window.RelateShim.fail(text);
}
async function getJson(url, what) {
  let r;
  try { r = await fetch(url); } catch (e) { throw new Error(`${what} did not load (${e.message || e}). ${LOCAL_RUN}`); }
  if (!r.ok) throw new Error(`${what} did not load (${r.status} for ${url}). ${LOCAL_RUN}`);
  try { return await r.json(); } catch (e) { throw new Error(`${what} is not valid JSON (${url}).`); }
}

// ---- the clock and the database ----
function stepNumber() {
  const n = replayer.stepAtTime(iso(clock));
  return capStep === null ? n : Math.min(n, capStep);
}
// Moves the clock. `jump` is a move the judge made (a drag, a step, Reset, a start): a signed change it
// lands on within its opening light's time starts the Graph fresh, as does any move across a signing.
function setClock(ms, jump) {
  const was = clock;
  clock = Math.min(last, Math.max(first, ms));
  if (signs.some((t) => (was < t && clock >= t) || (jump && clock >= t && clock < t + LIGHT_MS))) wipePending = true;
  const n = stepNumber();
  if (n !== replayer.position()) {
    try { replayer.seek(n); } catch (e) { stop(); setStatus(`The replay stopped: ${e.message}`, true, 'replay'); }
  }
  draw();
}
function draw() {
  const s = replay.steps[Math.max(0, replayer.position())];
  if (!dragging) $('rp-slider').value = String(Math.round((clock - first) / 1000));
  $('rp-time').textContent = whenText(clock);
  if (window.Sky) window.Sky.repaint();
  $('rp-time').title = `${iso(clock)} (UTC)`;
  const who = s.origin && !s.what.toLowerCase().startsWith(s.origin.toLowerCase() + ' ') ? `${s.origin}: ` : '';   // the line says the name once
  $('rp-step').textContent = `Step ${s.n} of ${replay.steps.length - 1}. ${who}${s.what}${s.at ? ' at ' + whenText(Date.parse(s.at)) : ''}`;
  $('rp-step').title = `${s.n}. ${who}${s.what}${s.at ? ' at ' + s.at : ''}`;
  $('rp-back').disabled = clock <= first;
  $('rp-fwd').disabled = clock >= last;
}
function context() {
  const c = replayer.context(queries);
  c.now = iso(clock);
  return c;
}

// ---- the Graph's opening light, the veil, and the fit of the app's frame ----
function wipeGraph() {   // Bloom marks a version's opening light done when it first draws it and forgets when its area is emptied
  const w = document.getElementById('gwrap');
  if (!w) return false;
  w.replaceChildren();
  wipePending = false;
  return true;
}
function needed() {   // the answers the app asks for that the shown screen draws from
  const need = ['copies', 'changes', 'graph'];
  if (/^#\/change\//.test(location.hash)) need.push('change');
  if (/^#\/helpers/.test(location.hash)) need.push('helpers');
  return need;
}
// After a jump the app still shows the old clock until its next poll (1 s for changes and the graph, 2 s
// for copies). The veil covers the frame until the shim has answered each for the new clock.
function veilOn() {
  const token = ++veilToken;
  $('rp-veil').hidden = false;
  document.body.dataset.rpVeil = 'on';
  window.RelateShim.expect(needed(), () => liftSoon(token));
  clearTimeout(veilTimer);
  veilTimer = setTimeout(() => liftSoon(token), VEIL_MAX_MS);
}
function liftSoon(token) {
  setTimeout(() => {
    if (token !== veilToken) return;   // a newer jump has its own veil
    clearTimeout(veilTimer);
    window.RelateShim.cancel();
    if (wipePending && wipeGraph() && window.App) window.App.redraw();   // the light plays in view
    $('rp-veil').hidden = true;
    $('rp-veil').classList.remove('rp-first');
    document.body.dataset.rpVeil = 'off';
    const f = afterLift;
    afterLift = null;
    if (f) f();
  }, LIFT_MS);
}
function jump(ms) {
  stop();
  autoPending = false;
  veilOn();
  setClock(ms, true);
}
function fit() {   // the app's frame keeps its own size and is scaled as a whole to the room under the bar
  const root = $('root');
  const w = root.clientWidth, h = root.clientHeight;
  if (!w || !h) return;
  const k = Math.min(1, w / APP_W, h / APP_H);
  root.style.setProperty('--fs', String(k));
  root.style.setProperty('--fx', ((w - APP_W * k) / 2) + 'px');
  root.style.setProperty('--fy', ((h - APP_H * k) / 2) + 'px');
}

// ---- Play ----
function advance(wallMs, from = clock) {   // moves the clock by wallMs of watching; real time in a window, FAST outside
  let left = wallMs * paceScale, t = from, guard = 0;
  while (left > 0 && t < last && guard++ < 50) {
    const w = windows.find((x) => t >= x[0] && t < x[1]);
    if (w) {
      const use = Math.min(left, w[1] - t);
      t += use; left -= use;
    } else {
      const next = windows.filter((x) => x[0] > t).map((x) => x[0]).sort((a, b) => a - b)[0];
      const room = (next === undefined ? last : next) - t;
      const use = Math.min(left * FAST, room);
      t += use; left -= use / FAST;
    }
  }
  return Math.min(t, last);
}
function setPlaying(on) {
  playing = on;
  $('rp-play').querySelector('span').textContent = on ? 'Pause' : 'Play';
  $('rp-play').setAttribute('aria-label', on ? 'Pause' : 'Play');
  $('rp-play').firstElementChild.innerHTML = on ? '<path d="M4.5 3h2v8h-2zM8 3h2v8H8z"/>' : '<path d="M4.5 3v8l6-4z"/>';
  clearInterval(timer);
  refreshStatus();
  if (on) {
    lastWall = performance.now();
    timer = setInterval(() => {
      const now = performance.now();
      const wall = now - lastWall;
      lastWall = now;
      setClock(advance(wall), false);
      if (clock >= last) { setPlaying(false); if (onPlayEnd) onPlayEnd(); }
    }, TICK_MS);
  }
}
function stop() { autoPending = false; if (playing) setPlaying(false); }
function togglePlay() {
  if (playing) { stop(); return; }
  autoPending = false;
  if (clock >= last) jump(first);
  setPlaying(true);
}
function stepTo(dir) {
  if (dir < 0) {
    const t = times.filter((x) => x < clock).pop();
    jump(t === undefined ? first : t);
  } else {
    const t = times.find((x) => x > clock);
    jump(t === undefined ? last : t);
  }
}
function commitSlider() {   // the drag has paused or been let go
  clearTimeout(dragTimer);
  if (!dragging) return;
  dragging = false;
  jump(first + Number($('rp-slider').value) * 1000);
}

// ---- the control bar ----
function buildTicks() {
  const span = Math.max(1, last - first);
  const sign = new Set(signs);
  $('rp-ticks').innerHTML = times.map((t) =>
    `<i class="rp-tick${sign.has(t) ? ' sign' : ''}" style="left:${((t - first) / span * 100).toFixed(3)}%"></i>`).join('');
}
function buildSwitch(index, name) {
  $('rp-switch').innerHTML = index.sessions.map((s) =>
    `<a href="?session=${encodeURIComponent(s.name)}"${s.name === name ? ' class="on" aria-current="true"' : ''}>${esc(s.name)}</a>`).join('');
}
function esc(t) {
  return String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// ---- the query drawer ----
async function readDocQueries() {
  const text = await (await fetch(DOCS_PAGE)).text();
  const out = [];
  let label = 'What the version drops';   // the first query has no bold line before it
  for (const line of text.split('\n')) {
    const bold = [...line.matchAll(/\*\*([^*]+?):\*\*/g)];
    if (bold.length) label = bold[bold.length - 1][1];
    if (line.startsWith('.tools/relate ')) {
      const m = /--mode table "(.*)"\s*$/.exec(line);   // the query is the last quoted part of the command
      if (m) out.push({ label: label.replace(/^\w/, (c) => c.toUpperCase()), text: m[1] });
    }
  }
  if (!out.length) throw new Error('no queries found');
  const named = DOCS_VERSION_AT.exec(out.map((q) => q.text).join('\n'));
  docVersion = named ? named[1] : null;
  return out;
}
function findVersion() {
  for (const q of [NEWEST_REPLACING, NEWEST_ANY]) {
    const r = replayer.run(q);
    if (!r.error && r.rows.length) return r.rows[0].id;
  }
  return null;
}
function drawQueryList() {
  $('rp-d-id').innerHTML = versionId
    ? `Queries use the newest change that replaces another.`
    : 'This session has no change yet that replaces another, so the queries run as the docs write them.';
  $('rp-d-list').innerHTML = docQueries.map((q, i) =>
    `<button class="rp-q" type="button" data-q="${i}"><span class="rp-qn">${i + 1}</span>${esc(q.label)}</button>`).join('');
}
function queryText(i) {
  const t = docQueries[i].text;
  return versionId && docVersion ? t.split(docVersion).join(versionId) : t;
}
function cell(v) {
  if (v === null || v === undefined) return '<span class="t3">null</span>';
  const s = typeof v === 'string' ? v : JSON.stringify(v);
  return esc(redact ? redact(s) : s);
}
function beforeNote(text, out) {   // no rows because the clock stands before the change the query names
  if (out.error || out.rows.length || !versionId || !text.includes(versionId)) return '';
  const r = replayer.run(`MATCH (v:Version {id: '${versionId.replace(/['\\]/g, '')}'}) RETURN v.id AS id`);
  return !r.error && !r.rows.length ? ' The slider stands before this change is confirmed.' : '';
}
function showResult(text, out) {
  const el = $('rp-d-out');
  if (out.error) {
    el.innerHTML = `<div class="rp-d-err">${esc(out.error)}</div>`;
    return;
  }
  if (!out.columns.length) {
    const st = Object.entries(out.stats || {}).filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join(', ');
    const before = beforeNote(text, out);
    el.innerHTML = `<div class="note">${before ? '0 rows.' + before : `Done${st ? ' (' + esc(st) + ')' : ''}. It returned no rows.`}</div>`;
    return;
  }
  const rows = out.rows.slice(0, ROW_CAP);
  el.innerHTML = `<table><thead><tr>${out.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>` +
    rows.map((r) => `<tr>${out.columns.map((c) => `<td>${cell(r[c])}</td>`).join('')}</tr>`).join('') +
    `</tbody></table><div class="note">${out.rows.length} row${out.rows.length === 1 ? '' : 's'}${out.rows.length > ROW_CAP ? `, the first ${ROW_CAP} shown` : ''}.${beforeNote(text, out)}</div>`;
}
function runText(text) {
  if (!text.trim()) return;
  showResult(text, replayer.run(text));
}
function openDrawer(on) {
  $('rp-drawer').hidden = !on;
  $('rp-queries-btn').setAttribute('aria-expanded', String(on));
  document.body.classList.toggle('rp-drawer-open', on);
}
function reset() {   // the database again from step 0 to the clock's step; whatever a judge wrote is gone
  if (resetHook) { resetHook(); return; }
  stop();
  const n = stepNumber();
  const old = replayer;
  replayer = openReplay(relate, replay);
  old.close();
  if (statusLocked === 'replay') { statusLocked = false; $('rp-status').classList.remove('rp-error'); refreshStatus(); }
  try { replayer.seek(n); } catch (e) { setStatus(`The replay stopped: ${e.message}`, true, 'replay'); }
  $('rp-d-out').innerHTML = `<div class="note">Reset: the database was replayed from step 0 to step ${n}.</div>`;
  jump(clock);
}
function wire() {
  $('rp-play').addEventListener('click', togglePlay);
  $('rp-back').addEventListener('click', () => stepTo(-1));
  $('rp-fwd').addEventListener('click', () => stepTo(1));
  $('rp-slider').addEventListener('input', (e) => {   // the time shows at once; the database moves when the drag pauses or ends
    stop();
    dragging = true;
    $('rp-time').textContent = whenText(first + Number(e.target.value) * 1000);
    clearTimeout(dragTimer);
    dragTimer = setTimeout(commitSlider, DRAG_PAUSE_MS);
  });
  $('rp-slider').addEventListener('change', commitSlider);
  if (window.ResizeObserver) new ResizeObserver(fit).observe($('root'));
  window.addEventListener('resize', fit);
  window.addEventListener('hashchange', () => setTimeout(() => { if (wipePending && wipeGraph() && window.App) window.App.redraw(); }, 0));
  $('rp-queries-btn').addEventListener('click', () => openDrawer($('rp-drawer').hidden));
  $('rp-d-close').addEventListener('click', () => openDrawer(false));
  $('rp-d-list').addEventListener('click', (e) => {
    const b = e.target.closest('[data-q]');
    if (!b) return;
    const text = queryText(Number(b.dataset.q));
    $('rp-d-box').value = text;
    runText(text);
  });
  $('rp-d-run').addEventListener('click', () => runText($('rp-d-box').value));
  $('rp-d-box').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runText($('rp-d-box').value); }
  });
  $('rp-d-reset').addEventListener('click', reset);
}

// The opening play starts once the tab is showing, so a judge who opens the link in a background tab sees it on switching to it.
function openingPlay() {
  if (!autoPending || playing) return;
  if (document.visibilityState !== 'visible') {
    document.addEventListener('visibilitychange', openingPlay, { once: true });
    return;
  }
  autoPending = false;
  setPlaying(true);
}

// ---- Try it yourself (?try): everything it needs is here and in try.js; the saved session's path below is untouched ----
const PLAY_MAX_MS = 30 * 1000;   // a play after a click ends within about this long (the visitor can also skip to its end)
let pending = null;              // Try mode: the play that is running, { play, done }
function stepAt(n) { return Date.parse(replay.steps[n].at); }
function timeline() {            // the clock's reach and the real-time windows, from the steps the story holds now
  const stamped = replay.steps.filter((s) => s.at);
  first = Date.parse(stamped[0].at);
  times = [...new Set(stamped.map((s) => Date.parse(s.at)))].sort((a, b) => a - b);
  signs = [...new Set(stamped.filter((s) => s.entry && s.entry.record && s.entry.record.action &&
    s.entry.record.action.action === 'change_of_mind').map((s) => Date.parse(s.at)))].sort((a, b) => a - b);
  windows = signs.map((t) => [t - BEFORE_MS, t + AFTER_MS]);
}
function wallEstimate(from, to) {   // how long a play from one time to another takes to watch, at the page's own pace
  const keep = [paceScale, last];
  paceScale = 1; last = to;
  let t = from, wall = 0;
  while (t < to && wall < 3600000) { t = advance(TICK_MS, t); wall += TICK_MS; }
  [paceScale, last] = keep;
  return wall;
}
// What try.js uses of the page: the database and the clock (moved by step number), the drawer, the veil.
function tryHost() {
  return {
    stepTime: (n) => stepAt(n),
    position: () => replayer.position(),
    run: (cypher) => replayer.run(cypher),
    // a fresh database for these steps, standing at step n; the app draws it (first: the page has not drawn yet)
    begin(rep, n, firstTime) {
      stop();
      pending = null; onPlayEnd = null; paceScale = 1; afterLift = null;
      const old = replayer;
      replay = rep;
      replayer = openReplay(relate, rep);
      if (old) old.close();
      timeline();
      capStep = n;
      last = stepAt(n);
      replayer.seek(n);
      wipePending = true;
      if (firstTime) {
        clock = last;
        draw();
        fit();
        document.body.dataset.rpState = 'ready';
        window.RelateShim.onAnswer((name, phase) => {
          if (name === 'graph' && phase === 'before' && wipePending && document.body.dataset.rpVeil !== 'on') wipeGraph();
        });
        veilOn();
        window.RelateShim.ready(context);
      } else {
        jump(last);
      }
    },
    append(steps) { replay.steps.push(...steps); timeline(); },   // the chosen helper's steps follow the trunk
    // the step `run` at once, then play up to `play` at the page's own pace; done runs when it has played
    go(run, play, done) {
      stop();
      last = stepAt(play);
      pending = { play, done };
      const start = () => {
        capStep = play;
        if (!pending) return;
        if (play === run || clock >= last) { const p = pending; pending = null; p.done(); return; }
        paceScale = Math.max(1, wallEstimate(clock, last) / PLAY_MAX_MS);
        onPlayEnd = () => { const p = pending; pending = null; onPlayEnd = null; paceScale = 1; if (p) p.done(); };
        setPlaying(true);
      };
      capStep = run;
      if (replayer.position() >= run) { start(); return; }
      afterLift = start;
      jump(stepAt(run));
    },
    playing: () => pending !== null,
    skip() {   // the visitor jumps to the end of the play
      if (!pending) return;
      const p = pending;
      pending = null; onPlayEnd = null; paceScale = 1;
      stop();
      capStep = p.play;
      afterLift = p.done;
      jump(last);
    },
    setQueries(list, line) {
      docQueries = list; versionId = null; docVersion = null;
      drawQueryList();
      $('rp-d-id').textContent = line;
    },
    onReset(fn) { resetHook = fn; },
    redact(fn) { redact = fn; },
    note(text) { $('rp-d-out').innerHTML = `<div class="note">${esc(text)}</div>`; }
  };
}
async function mainTry() {
  document.body.dataset.rpMode = 'try';
  const link = $('rp-try');
  link.textContent = 'Back to the saved session';   // the link stays and points at the page with no ?try, so the default session opens
  link.setAttribute('href', '?');
  let story;
  try {
    try {
      story = await getJson('sessions/try/story.json', 'Try it yourself');
    } catch (e) {
      if (/\b404\b/.test(e.message)) throw new Error('Try it yourself is not ready: its story file, web/sessions/try/story.json, is not made yet.');
      throw e;
    }
    if (!story || story.format !== 1 || story.kind !== 'story') throw new Error('Try it yourself is not ready: its story file, web/sessions/try/story.json, is not in a format this page reads (format 1, kind "story").');
    queries = await getJson('queries.json', 'The queries file');
    relate = await loadRelateBrowser();
    const mod = await import('./try.js');
    await mod.startTry({ relate, story, openReplay, setStatus, shim: window.RelateShim, root: $('root'), host: tryHost(), whenText });
  } catch (e) { fail(e.message || String(e)); }
}

// ---- start ----
async function main() {
  wire();
  if (new URLSearchParams(location.search).has('try')) { await mainTry(); return; }
  document.body.dataset.rpMode = 'replay';
  let index;
  try {
    index = await getJson('sessions/index.json', 'The list of saved sessions');
    queries = await getJson('queries.json', 'The queries file');
  } catch (e) { fail(e.message); return; }
  const wanted = new URLSearchParams(location.search).get('session') || index.default;
  const entry = index.sessions.find((s) => s.name === wanted);
  buildSwitch(index, entry ? entry.name : null);
  if (!entry) {
    fail(`There is no saved session called "${wanted}". The saved sessions are: ${index.sessions.map((s) => s.name).join(', ')}.`);
    return;
  }
  $('rp-title').textContent = entry.title || entry.name;
  $('rp-note').textContent = entry.note || '';
  $('rp-about').hidden = !entry.note;
  try {
    replay = await getJson(`sessions/${encodeURIComponent(entry.name)}/replay.json`, 'The saved session');
  } catch (e) { fail(e.message); return; }
  const stamped = replay.steps.filter((s) => s.at);
  if (!stamped.length || !(Date.parse(replay.first_at) <= Date.parse(replay.last_at))) {
    fail(`The saved session “${entry.title || entry.name}” has no records, so there is nothing to replay.`);
    return;
  }
  try {
    relate = await loadRelateBrowser();
  } catch (e) { fail(`Relate's WebAssembly build did not load (${e.message || e}). ${LOCAL_RUN}`); return; }
  try {
    replayer = openReplay(relate, replay);
    replayer.seek(replay.steps.length - 1);   // the whole replay runs once here, so a broken one shows before anything else
  } catch (e) { fail(`The saved session did not replay: ${e.message}. ${LOCAL_RUN}`); return; }

  first = Date.parse(replay.first_at);
  last = Date.parse(replay.last_at);
  times = [...new Set(stamped.map((s) => Date.parse(s.at)))].sort((a, b) => a - b);
  signs = [...new Set(stamped.filter((s) => s.entry && s.entry.record && s.entry.record.action &&
    s.entry.record.action.action === 'change_of_mind').map((s) => Date.parse(s.at)))].sort((a, b) => a - b);
  windows = signs.map((t) => [t - BEFORE_MS, t + AFTER_MS]);
  versionId = findVersion();
  try { docQueries = await readDocQueries(); } catch (e) { docQueries = []; setStatus(`The queries did not load from ${DOCS_PAGE} (${e.message}).`, true); }
  drawQueryList();
  $('rp-slider').max = String(Math.round((last - first) / 1000));
  buildTicks();
  // opens a few seconds before the newest signed change, and plays on by itself once the app has drawn
  clock = signs.length ? Math.max(first, signs[signs.length - 1] - LEAD_MS) : last;
  try { replayer.seek(stepNumber()); } catch (e) { fail(`The saved session did not replay: ${e.message}. ${LOCAL_RUN}`); return; }
  draw();
  fit();
  document.body.dataset.rpState = 'ready';
  window.RelateShim.onAnswer((name, phase) => {   // a Graph answer after the clock crossed a signing: start the drawing fresh
    if (name === 'graph' && phase === 'before' && wipePending && document.body.dataset.rpVeil !== 'on') wipeGraph();
  });
  autoPending = signs.length > 0;
  afterLift = openingPlay;
  veilOn();   // the veil has covered the app since the page opened; it lifts after the first answers
  window.RelateShim.ready(context);
  refreshStatus();
}
main();
