'use strict';
// One-click confirm: the page asks for a change to be signed, main fetches the statement from the page
// server, shows it in the Confirm window (a sandboxed BrowserWindow) and signs only after the person clicks Confirm. No Electron here:
// the window and the signing key are passed in, so node --test drives it against a stand-in page server.
const http = require('node:http');

const MAX_TEXT = 1_000_000;

// ---- the page server, over plain http on 127.0.0.1 -----------------------------------------------
// Every write carries `Origin: http://localhost:N` (the page server's own address); its Host check wants
// `localhost:N` too.
function makePageClient(port) {
  const origin = `http://localhost:${port}`;
  // `timeoutMs`: how long to wait for the answer; on a time-out or a dropped connection the answer is
  // {status: 0, timedOut} (the caller decides what that means).
  return function request(method, path, body, timeoutMs = 30000) {
    return new Promise((resolve) => {
      const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
      const headers = { Host: `localhost:${port}`, Accept: 'application/json' };
      if (method !== 'GET') headers.Origin = origin;
      if (data) { headers['Content-Type'] = 'application/json'; headers['Content-Length'] = data.length; }
      const req = http.request({ host: '127.0.0.1', port, method, path, headers, timeout: timeoutMs }, (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          let parsed = null;
          try { parsed = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { parsed = null; }
          resolve({ status: res.statusCode, body: parsed });
        });
      });
      req.on('error', () => resolve({ status: 0, body: null, timedOut: timedOut }));
      let timedOut = false;
      req.on('timeout', () => { timedOut = true; req.destroy(); });
      if (data) req.write(data);
      req.end();
    });
  };
}

// ---- the statement as plain labelled lines ----------------------------------------------------------
// Every value and every title is one line: line breaks and other control or invisible characters become
// visible marks, so a value can never pass for two lines of the Confirm window. The window scrolls, so no line or
// length limit of its own applies (see MAX_STATEMENT_BYTES below).

// The gatekeeper's own limit is what counts: a signed record is one sync line of at most 1,000,000 bytes
// (records.MAX_RECORD_LINE). The page server already refuses a draft whose record would pass that
// (changes.size_problem, demo.size_problem in appwrites.py), so MAX_STATEMENT_BYTES (that, less room for the signature
// and the rest of the record) is only a backstop here. Only what the copy's titles add is bounded (MAX_SHOWN characters
// in all), so the window stays usable.
const MAX_STATEMENT_BYTES = 990000;
const MAX_SHOWN = 2400000;  // the lines and the exact text together (a largest statement fills both)
const TITLE_MAX = 50;
const BREAK_MARK = '⏎';   // a line break
const TAB_MARK = '⇥';     // a tab
const OTHER_MARK = '¤';   // any other control or invisible character
// blank-looking characters: spaces of every width, braille blank, hangul fillers, no-break and zero-width ones
// (and every Unicode default-ignorable code point: variation selectors, Mongolian free variation selectors, the fillers,
// zero-width and format ones, the tag characters)
const BLANK_RUN = /[\p{Zs}\u2800\p{Default_Ignorable_Code_Point}]{3,}/gu;
const MARK_MAX = 2;   // combining marks shown on one letter; the rest become a marker

class TooLong extends Error {}

function oneLine(text) {
  return String(text).replace(BLANK_RUN, (run) => `[${[...run].length.toLocaleString('en-US')} blank characters]`)
    .replace(/[\r\n\u0085\u2028\u2029]+/gu, BREAK_MARK).replace(/\t/gu, TAB_MARK)
    .replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}]/gu, OTHER_MARK)
    .replace(/\p{M}{3,}/gu, (run) => { const m = [...run]; return m.slice(0, MARK_MAX).join('') + `[${(m.length - MARK_MAX).toLocaleString('en-US')} more combining marks]`; });
}
function shorten(text, max) {
  const chars = [...text];
  return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : text;
}

const LABELS = {
  what: 'Kind of change', person: 'Person', copy: 'Laptop (copy)', version: 'New version', idea: 'Idea',
  idea_title: 'Idea title', sentence: 'Sentence', reason: 'Reason', replaces: 'Replaces',
  stays: 'Parts kept', goes: 'Parts dropped', adds: 'Parts added', product: 'What the product is',
  part_notes: 'Notes on parts', drop_reasons: 'Why parts are dropped', needs: 'Parts that need others',
  demo: 'Demo', deadline: 'Deadline', steps: 'Steps', run: 'Run', step: 'Step', result: 'Result',
  event: 'Event', name: 'Name', deadline_words: 'The page’s words for the deadline', sources: 'Pages it was read from',
  lines: 'Scoring lines', items: 'Required items', answers: 'Answers', marks: 'Marks',
  ask: 'Ask answered', answer: 'Answer', askanswer: 'Answer’s id', words: 'Their words',
};
// The most important fields first, in this order; any other field follows in the statement's own order.
const FIRST = {
  'change of mind': ['what', 'person', 'sentence', 'goes', 'drop_reasons', 'stays', 'adds', 'reason'],
  'demo steps': ['what', 'person', 'steps', 'deadline'],
  'demo run': ['what', 'person', 'step', 'result'],
  event: ['what', 'person', 'name', 'deadline', 'lines', 'items'],
  answers: ['what', 'person', 'marks'],
  'ask answer': ['what', 'person', 'answer', 'ask', 'words'],
};
const FALLBACK_FIRST = ['what', 'person'];
const ID_KEYS = new Set(['version', 'idea', 'replaces', 'demo', 'run', 'step', 'event', 'answers', 'ask']);
const ID_LISTS = new Set(['stays', 'goes']);

// An id shown as an id; when the page server's read routes give the id a title, the (shortened) title follows,
// marked as this copy's name for it (it is the copy's text, not part of what is signed).
function withTitle(id, titles) {
  const t = titles && Object.prototype.hasOwnProperty.call(titles, id) ? titles[id] : null;
  const shownId = oneLine(id);
  return t ? `${shownId} (this copy’s name for it: “${shorten(oneLine(t), TITLE_MAX)}”)` : shownId;
}

function entryLine(key, entry, titles) {
  if (typeof entry !== 'string') return oneLine(JSON.stringify(entry));
  const t = (id) => withTitle(id, titles);
  const o = oneLine;
  const split = (n) => { const p = entry.split('|'); return [...p.slice(0, n - 1), p.slice(n - 1).join('|')]; };
  switch (key) {
    case 'stays': case 'goes': return t(entry);
    case 'adds': { const [id, parent, title] = split(3); return `new part ${o(id)}, under ${t(parent)}: “${o(title)}”`; }
    case 'part_notes': { const [part, text] = split(2); return `${t(part)}: ${o(text)}`; }
    case 'drop_reasons': { const [part, reason, words] = split(3); return `${t(part)}: ${o(reason)}${words ? ` (the team’s words: “${o(words)}”)` : ''}`; }
    case 'needs': { const [part, needed] = split(2); return `${t(part)} needs ${t(needed)}`; }
    case 'steps': { const [id, parts, text] = split(3);
      return `step ${o(id)}: ${o(text)} (shows: ${parts ? parts.split(',').map(t).join(', ') : 'no parts'})`; }
    case 'sources': { const [k, date, sha, address] = split(4); return `${o(k)}: ${o(address)} (read ${o(date)}, sha256 ${o(sha)})`; }
    case 'lines': { const [id, source, points, name, words] = split(5); return `${o(id)}: ${o(name)}, ${o(points)} points (from page ${o(source)}): “${o(words)}”`; }
    case 'items': { const [id, source, words] = split(3); return `${o(id)} (from page ${o(source)}): “${o(words)}”`; }
    case 'marks': { const [thing, target] = split(2); return `${t(thing)} marked against ${t(target)}`; }
    default: return o(entry);
  }
}

// The labelled lines of every field of a statement: the important ones first in a fixed order, then the rest
// in the statement's own order. `titles` maps an id to the copy's title for it. Throws TooLong past the limits above,
// and an Error when the text is not a statement object.
function statementLines(statementText, titles = {}) {
  let st;
  try { st = JSON.parse(statementText); } catch { st = null; }
  if (!st || typeof st !== 'object' || Array.isArray(st)) throw new Error('the statement is not something this app can show');
  const first = FIRST[st.what] || FALLBACK_FIRST;
  const keys = [...first.filter((k) => Object.prototype.hasOwnProperty.call(st, k)), ...Object.keys(st).filter((k) => !first.includes(k))];
  const lines = [];
  for (const key of keys) {
    const value = st[key];
    const label = oneLine(LABELS[key] || key);
    if (Array.isArray(value)) {
      if (value.length === 0) { lines.push(`${label}: none`); continue; }
      lines.push(`${label}:`);
      for (const entry of value) lines.push(`    • ${entryLine(key, entry, titles)}`);
    } else if (typeof value === 'string') {
      lines.push(`${label}: ${value === '' ? '(none)' : ID_KEYS.has(key) ? withTitle(value, titles) : oneLine(value)}`);
    } else {
      lines.push(`${label}: ${oneLine(JSON.stringify(value))}`);
    }
  }
  if (Buffer.byteLength(statementText, 'utf8') > MAX_STATEMENT_BYTES) throw new TooLong('this change is too long to show here');
  if (lines.reduce((n, l) => n + l.length + 1, 0) + statementText.length > MAX_SHOWN) throw new TooLong('this change is too long to show here');
  return { lines, person: typeof st.person === 'string' ? st.person : null };
}

// What the Confirm window shows: who at the top, the labelled lines in their fixed order, then the exact statement
// text (blank runs and control characters shown as marks, as in the lines). Throws TooLong or Error as statementLines.
function confirmView({ person, login, statementText, titles }) {
  const { lines } = statementLines(statementText, titles);
  const detail = oneLine(statementText);
  return { person: oneLine(person), login: oneLine(login), lines, detail,
    message: `Sign this change as ${oneLine(person)} (GitHub @${oneLine(login)})?\n\n${lines.join('\n')}` };
}

// A Confirm pressed less than MIN_DIALOG_MS after the window was shown and focused is too soon.
function tooSoon(shownAt, answeredAt) { return !(answeredAt - shownAt >= MIN_DIALOG_MS); }

// ---- the confirm flow ---------------------------------------------------------------------------------

const refuse = (reason) => ({ ok: false, reason });
const reasonOf = (r, fallback) => (r && r.body && (r.body.reason || r.body.headline || r.body.error)) || fallback;

// Fetch the copy's titles for ids from the page server's read route; none when it cannot be read.
async function fetchTitles(request) {
  try {
    const r = await request('GET', '/api/graph');
    const items = r.status === 200 && r.body && Array.isArray(r.body.items) ? r.body.items : [];
    const titles = Object.create(null);
    for (const it of items) if (it && typeof it.id === 'string' && typeof it.name === 'string' && it.name) titles[it.id] = it.name;
    return titles;
  } catch { return {}; }
}

const MIN_DIALOG_MS = 1000;     // a Confirm sooner than this after the dialog opened counts as Cancel
const AFTER_CANCEL_MS = 5000;   // after any Cancel, every confirm is refused for this long
const SIGN_WAIT_MS = 150000;    // longer than the page server's own 60 s wait for the gatekeeper
// answers of the sign route that do not say whether the change was signed
const UNKNOWN_STATUS = new Set([0, 500, 502, 504]);
const UNKNOWN = { ok: false, unknown: true, reason: 'It is not known whether the change was signed: the page server did not answer in time or the connection dropped. Check Changes before trying again.' };

// Resolves {ok: true, ...server's answer} or {ok: false, reason}; never rejects. `unknown: true` marks "not
// known whether it was signed" (a time-out or dropped connection on the sign step), never a refusal.
//   request(method, path, body, timeoutMs) -> {status, body}   the page server (makePageClient)
//   identity {login, fingerprint}                    who the app is signed in as
//   person                                           the person the app's page server runs as
//   showConfirm(view) -> Promise<index>              0 Cancel, 1 Confirm (the Confirm window)
//   sign(statementText) -> github_sig                signs with the app's key
//   guard {cancelledAt}                              when the last Cancel was (shared by every draft; kept by the caller)
//   now() -> ms                                      the clock
async function confirmChange({ draftId, shownText, request, identity, person, showConfirm, sign, guard = { cancelledAt: null }, now = Date.now }) {
  try {
    if (typeof draftId !== 'string' || !/^[A-Za-z0-9_.-]{1,200}$/.test(draftId) || /^\.+$/.test(draftId)) return refuse('Not signed: the change’s id is not one this app can use.');
    if (typeof shownText !== 'string' || !shownText || shownText.length > MAX_TEXT) return refuse('Not signed: the text shown is missing.');
    if (!identity || !person) return refuse('Not signed: this app is not signed in as a person of this team.');
    if (guard.cancelledAt !== null && now() - guard.cancelledAt < AFTER_CANCEL_MS) return refuse('Not signed: you chose Cancel a moment ago, so no change can be confirmed for 5 seconds. Wait a few seconds and ask again.');
    const path = `/api/drafts/${encodeURIComponent(draftId)}`;
    const ch = await request('POST', `${path}/challenge`, {});
    if (ch.status !== 200 || !ch.body || ch.body.ok !== true) return refuse(`Not signed: ${reasonOf(ch, 'the page server did not answer.')}`);
    const c = ch.body;
    if (c.form !== 'github') return refuse('Not signed: this person signs with a passkey, not with GitHub.');
    if (typeof c.statement !== 'string' || c.statement !== shownText) return refuse('Not signed: the server’s statement is not the one shown.');
    if (c.id !== draftId) return refuse('Not signed: the server answered about another change.');
    let lines;
    try { lines = statementLines(c.statement); } catch (e) {
      if (e instanceof TooLong) return refuse('Not signed: this change is too long to show here; nothing signed.');
      return refuse(`Not signed: ${e.message}.`);
    }
    if (lines.person !== person || c.person !== person) return refuse('Not signed: the statement is not for the person this app is signed in as.');
    if (typeof c.github !== 'string' || c.github.toLowerCase() !== identity.login.toLowerCase()
      || c.github_key_fingerprint !== identity.fingerprint) return refuse('Not signed: the server names another GitHub account or key than this app’s.');
    const titles = await fetchTitles(request);
    let view;
    try { view = confirmView({ person, login: identity.login, statementText: c.statement, titles }); } catch (e) {
      if (e instanceof TooLong) return refuse('Not signed: this change is too long to show here; nothing signed.');
      return refuse(`Not signed: ${e.message}.`);
    }
    // showConfirm resolves 1 or 0, or {answer, shownAt, answeredAt}: the times the window was really shown and focused
    // and answered (the window may take a while to appear, so the second is counted from when it did)
    const opened = now();
    const got = await showConfirm(view);
    const answer = typeof got === 'object' && got !== null ? got.answer : got;
    const shownAt = typeof got === 'object' && got !== null && Number.isFinite(got.shownAt) ? got.shownAt : opened;
    const answeredAt = typeof got === 'object' && got !== null && Number.isFinite(got.answeredAt) ? got.answeredAt : now();
    if (answer !== 1) { guard.cancelledAt = now(); return refuse('Not signed: you chose Cancel.'); }
    if (tooSoon(shownAt, answeredAt)) {
      guard.cancelledAt = now();
      return refuse('Not signed: Confirm was pressed less than a second after the window was shown, so it was counted as Cancel (a stray click must not sign). Read the change and press Confirm again.');
    }
    let github_sig;
    try { github_sig = sign(c.statement); } catch { return refuse('Not signed: the key could not be opened on this Mac.'); }
    const s = await request('POST', `${path}/sign`, { statement: c.statement, github_sig }, SIGN_WAIT_MS);
    if (s.status === 200 && s.body && s.body.ok === true) return s.body;
    if (UNKNOWN_STATUS.has(s.status)) return { ...UNKNOWN };
    return { ...(s.body && typeof s.body === 'object' ? s.body : {}), ok: false, reason: reasonOf(s, 'the page server refused the change.') };
  } catch (e) {
    return refuse('Not signed: something went wrong in the app.');
  }
}

// The one confirmer of the app: it holds the shared guard (a Cancel anywhere refuses every confirm for 5 seconds)
// and allows one confirmation at a time. `state()` gives {request, identity, person}; `showConfirm` and `sign` as above.
function createConfirmer({ state, showConfirm, sign, now = Date.now }) {
  const guard = { cancelledAt: null };
  let busy = false;
  return {
    guard,
    async run(draftId, shownText) {
      if (busy) return refuse('Not signed: another confirmation is already open.');
      busy = true;
      try { return await confirmChange({ draftId, shownText, ...state(), showConfirm, sign, guard, now }); } finally { busy = false; }
    },
  };
}

module.exports = { makePageClient, statementLines, confirmView, createConfirmer, confirmChange, MAX_STATEMENT_BYTES, MAX_SHOWN, tooSoon, fetchTitles, withTitle, oneLine, TooLong, TITLE_MAX, MIN_DIALOG_MS, AFTER_CANCEL_MS, SIGN_WAIT_MS };
