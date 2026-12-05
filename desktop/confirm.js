'use strict';
// One-click confirm: the page asks for a change to be signed, main fetches the statement from the page
// server, shows it in a native dialog and signs only after the person clicks Confirm. No Electron here:
// the dialog and the signing key are passed in, so node --test drives it against a stand-in page server.
const http = require('node:http');

const MAX_TEXT = 1_000_000;

// ---- the page server, over plain http on 127.0.0.1 -----------------------------------------------
// Every write carries `Origin: http://localhost:N` (the page server's own address); its Host check wants
// `localhost:N` too.
function makePageClient(port) {
  const origin = `http://localhost:${port}`;
  return function request(method, path, body) {
    return new Promise((resolve) => {
      const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
      const headers = { Host: `localhost:${port}`, Accept: 'application/json' };
      if (method !== 'GET') headers.Origin = origin;
      if (data) { headers['Content-Type'] = 'application/json'; headers['Content-Length'] = data.length; }
      const req = http.request({ host: '127.0.0.1', port, method, path, headers, timeout: 30000 }, (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          let parsed = null;
          try { parsed = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { parsed = null; }
          resolve({ status: res.statusCode, body: parsed });
        });
      });
      req.on('error', () => resolve({ status: 0, body: null }));
      req.on('timeout', () => { req.destroy(); });
      if (data) req.write(data);
      req.end();
    });
  };
}

// ---- the statement as plain labelled lines ----------------------------------------------------------

const LABELS = {
  what: 'Kind of change', person: 'Person', copy: 'Laptop (copy)', version: 'New version', idea: 'Idea',
  idea_title: 'Idea title', sentence: 'Sentence', reason: 'Reason', replaces: 'Replaces version',
  stays: 'Parts kept', goes: 'Parts dropped', adds: 'Parts added', product: 'What the product is',
  part_notes: 'Notes on parts', drop_reasons: 'Why parts are dropped', needs: 'Parts that need others',
  demo: 'Demo', deadline: 'Deadline', steps: 'Steps',
};
const ID_KEYS = new Set(['version', 'idea', 'replaces', 'demo']);
const ID_LISTS = new Set(['stays', 'goes']);

// An id shown as an id; when the page server's read routes give the id a title, the title follows,
// marked as this copy's name for it (it is the copy's text, not part of what is signed).
function withTitle(id, titles) {
  const t = titles && Object.prototype.hasOwnProperty.call(titles, id) ? titles[id] : null;
  return t ? `${id} (this copy’s name for it: “${t}”)` : id;
}

function entryLine(key, entry, titles) {
  if (typeof entry !== 'string') return JSON.stringify(entry);
  if (ID_LISTS.has(key)) return withTitle(entry, titles);
  const bar = (n) => entry.split('|', n);
  if (key === 'adds') {
    const [id, parent, ...title] = entry.split('|');
    return `new part ${id}, under ${withTitle(parent, titles)}: “${title.join('|')}”`;
  }
  if (key === 'part_notes') {
    const i = entry.indexOf('|');
    return i < 0 ? entry : `${withTitle(entry.slice(0, i), titles)}: ${entry.slice(i + 1)}`;
  }
  if (key === 'drop_reasons') {
    const [part, reason, ...words] = entry.split('|');
    return `${withTitle(part, titles)}: ${reason}${words.length && words.join('|') ? ` (the team’s words: “${words.join('|')}”)` : ''}`;
  }
  if (key === 'needs') {
    const [part, needed] = bar(2);
    return needed === undefined ? entry : `${withTitle(part, titles)} needs ${withTitle(needed, titles)}`;
  }
  return entry;
}

// The labelled lines of every field of a statement, in the statement's own order. `titles` maps an id to
// the copy's title for it. Throws when the text is not a statement object.
function statementLines(statementText, titles = {}) {
  let st;
  try { st = JSON.parse(statementText); } catch { st = null; }
  if (!st || typeof st !== 'object' || Array.isArray(st)) throw new Error('the statement is not something this app can show');
  const lines = [];
  for (const [key, value] of Object.entries(st)) {
    const label = LABELS[key] || key;
    if (Array.isArray(value)) {
      if (value.length === 0) { lines.push(`${label}: none`); continue; }
      lines.push(`${label}:`);
      for (const entry of value) lines.push(`    • ${entryLine(key, entry, titles)}`);
    } else if (typeof value === 'string') {
      lines.push(`${label}: ${ID_KEYS.has(key) && value ? withTitle(value, titles) : (value === '' ? '(none)' : value)}`);
    } else {
      lines.push(`${label}: ${JSON.stringify(value)}`);
    }
  }
  return { lines, person: typeof st.person === 'string' ? st.person : null };
}

// The options of the native dialog. Cancel is the first button, the default and the cancel button.
function dialogOptions({ person, login, statementText, titles }) {
  const { lines } = statementLines(statementText, titles);
  return {
    type: 'question',
    buttons: ['Cancel', 'Confirm'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
    message: `Sign this change as ${person} (GitHub @${login})?\n\n${lines.join('\n')}`,
    detail: statementText,
  };
}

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

// Resolves {ok: true, ...server's answer} or {ok: false, reason}; never rejects.
//   request(method, path, body) -> {status, body}   the page server (makePageClient)
//   identity {login, fingerprint}                    who the app is signed in as
//   person                                           the person the app's page server runs as
//   showDialog(options) -> Promise<index>            0 Cancel, 1 Confirm
//   sign(statementText) -> github_sig                signs with the app's key
async function confirmChange({ draftId, shownText, request, identity, person, showDialog, sign }) {
  try {
    if (typeof draftId !== 'string' || !/^[A-Za-z0-9_.-]{1,200}$/.test(draftId) || /^\.+$/.test(draftId)) return refuse('Not signed: the change’s id is not one this app can use.');
    if (typeof shownText !== 'string' || !shownText || shownText.length > MAX_TEXT) return refuse('Not signed: the text shown is missing.');
    if (!identity || !person) return refuse('Not signed: this app is not signed in as a person of this team.');
    const path = `/api/drafts/${encodeURIComponent(draftId)}`;
    const ch = await request('POST', `${path}/challenge`, {});
    if (ch.status !== 200 || !ch.body || ch.body.ok !== true) return refuse(`Not signed: ${reasonOf(ch, 'the page server did not answer.')}`);
    const c = ch.body;
    if (c.form !== 'github') return refuse('Not signed: this person signs with a passkey, not with GitHub.');
    if (typeof c.statement !== 'string' || c.statement !== shownText) return refuse('Not signed: the server’s statement is not the one shown.');
    if (c.id !== draftId) return refuse('Not signed: the server answered about another change.');
    let lines;
    try { lines = statementLines(c.statement); } catch (e) { return refuse(`Not signed: ${e.message}.`); }
    if (lines.person !== person || c.person !== person) return refuse('Not signed: the statement is not for the person this app is signed in as.');
    if (typeof c.github !== 'string' || c.github.toLowerCase() !== identity.login.toLowerCase()
      || c.github_key_fingerprint !== identity.fingerprint) return refuse('Not signed: the server names another GitHub account or key than this app’s.');
    const titles = await fetchTitles(request);
    const answer = await showDialog(dialogOptions({ person, login: identity.login, statementText: c.statement, titles }));
    if (answer !== 1) return refuse('Not signed: you chose Cancel.');
    let github_sig;
    try { github_sig = sign(c.statement); } catch { return refuse('Not signed: the key could not be opened on this Mac.'); }
    const s = await request('POST', `${path}/sign`, { statement: c.statement, github_sig });
    if (s.status === 200 && s.body && s.body.ok === true) return s.body;
    return { ...(s.body && typeof s.body === 'object' ? s.body : {}), ok: false, reason: reasonOf(s, 'the page server refused the change.') };
  } catch (e) {
    return refuse('Not signed: something went wrong in the app.');
  }
}

module.exports = { makePageClient, statementLines, dialogOptions, confirmChange, fetchTitles, withTitle };
