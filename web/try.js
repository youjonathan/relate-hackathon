// Plays the "Try it yourself" story of docs/web-page.md: the visitor plays the story's person and tells the shared agent a
// decision, confirms it and hands a part to a helper, all from the recorded story in
// web/sessions/try/story.json. page.js loads the story and Relate and calls startTry (address ?try); the database
// and the clock stay in page.js and are used through `api.host`. Every reply of the agent is a recording, tagged
// "Scripted reply"; nothing is sent anywhere and every write goes to the page's in-memory store. ESM; no outside
// library; nothing here touches the page until startTry runs, so node can import it for its tests.

const TAG = 'Scripted reply';
const NO_SCREEN = /^#\/(demo|research)/;   // the Demo and Research screens, which this page does not have
// A feed button Try mode leaves out: a link to a screen the page does not have, and every reply button except the recorded choices of the tap beat (`keep`),
// so "Go on", "Later" (talkchat.py GO_ON, LATER) and "Not yet" on the opening message have none: no recording is behind them.
// `keep` holds the pairs (message id, button id) of the tap's choices (see pairOf): the opening message's own "Not yet" is not one.
export const pairOf = (messageId, buttonId) => `${messageId}\u0000${buttonId}`;
const leftOut = (b, m, keep) => (b.kind === 'open' ? NO_SCREEN.test(String(b.href || '')) : !(keep || new Set()).has(pairOf(m.id, b.id)));
const STATUS = 'On this page the agent’s replies are a recording of one story, and no model is called. Nothing leaves this page.';
const OFF_STORY = (pick) => `This page plays one scripted story, and its decision is: “${pick}”. Type it, or press Pick it to send it`;
const ASKED_ALREADY = 'The decision is told already, and this page plays one story. Press Reset to start again.';
const WAIT_PLAY = 'The helpers are still hearing the change. Wait for them, or skip to the end.';
const OFF_OVERRULE = (said) => `This page plays one scripted story, and the sentence it can play here is: ${said.map((t) => `“${t}”`).join(' or ')}. Type it, or send the one in the box`;   // stand-in words (picks page)
const NOT_NOW = 'This page plays one story, and this is not its next step. Press Reset to start again.';
const STAND_IN = 'a stand-in key made in this page; it protects nothing (on a laptop a real passkey confirms)';
const HEARD_QUERY = 'MATCH (a:Agent)-[:HEARD]->(e:Heard)-[:OF]->(h:Handout) RETURN a.name AS helper, e.at AS at ORDER BY at';
const SIGN_AT_MS = 3500;       // the confirm card stays this long after the click, then closes
const QUERIES_NOTE = 'These queries read this page’s own store, as it stands now.';

// ---- pure helpers (tests/test_web_try.py runs them in node) ----

// The words of a text for matching: lower-case, every run of letters and digits one word (punctuation and spaces
// only separate), joined by single spaces.
function normal(text) {
  return (String(text == null ? '' : text).toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).join(' ');
}

// Typed words are the decision only when, read as normal() reads them, they equal the ask beat's `pick`.
export function isDecision(text, pick) {
  const want = normal(pick);
  return want !== '' && normal(text) === want;
}

// The choice a typed sentence plays: the one whose recorded `said` equals it as isDecision reads it, or undefined.
export function choiceFor(tap, words) {
  return ((tap && tap.choices) || []).find((c) => typeof c.said === 'string' && isDecision(words, c.said));
}

// The sentences the tap beat's choices can play, in the story's order.
export const saidOf = (tap) => ((tap && tap.choices) || []).map((c) => c.said).filter((t) => typeof t === 'string' && t !== '');

// 'now', 'done' or 'next' for one step of the panel, from the visitor's place `st` ({beat, playing, queriesOpened}).
export function stepState(id, st) {
  const b = st.beat, play = st.playing;
  if (id === 'ask') return b === 0 ? 'now' : 'done';
  if (id === 'confirm') return b === 0 ? 'next' : (b === 1 && !play ? 'now' : 'done');
  if (id === 'watch') return b === 0 ? 'next' : (b === 1 && !play ? 'next' : (play && b === 1 ? 'now' : 'done'));
  if (id === 'tap') return b < 2 ? 'next' : (b === 2 ? 'now' : 'done');
  return b < 3 ? 'next' : (st.queriesOpened ? 'done' : 'now');
}

export function hits(text, held) {
  return typeof text === 'string' && text !== '' && held.some((h) => h && text.includes(h));
}

// A body with every held line left out: a string that holds one is emptied, and a feed's message, button or
// "rests on" line that has no words left is dropped (the dock then draws nothing in its place). A feed's "Go on"
// and "Later" buttons and its link to Research are dropped too (they are left out, not held).
export function cleanBody(value, held, keep) {
  const clean = (v) => {
    if (typeof v === 'string') return hits(v, held) ? '' : v;
    if (Array.isArray(v)) return v.map(clean);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, clean(x)]));
    return v;
  };
  const out = clean(value);
  if (out && typeof out === 'object' && out.team && out.you) {
    for (const c of ['team', 'you']) {
      if (!out[c] || !Array.isArray(out[c].messages)) continue;
      out[c].messages = out[c].messages
        .filter((m) => !(m && m.text === '' && m.status !== 'waiting'))
        .map((m) => Object.assign({}, m, {
          buttons: (m.buttons || []).filter((b) => b && b.label !== '' && !leftOut(b, m, keep)),
          rests_on: (m.rests_on || []).filter((r) => r && r.label !== '')
        }));
    }
  }
  return out;
}

// The answers in force: the story's own, then each finished beat's (and the tapped choice's). Key by key: a key a
// later one names takes the place of the earlier answer for that key, and a key it does not name stays as it was.
export function answersAfter(story, done, choice) {
  const out = Object.assign({}, story.answers);
  story.beats.slice(0, done).forEach((b) => { if (b.answers) Object.assign(out, b.answers); });
  if (choice && choice.answers) Object.assign(out, choice.answers);
  return out;
}

export function fingerprintOf(bytes) {   // the first six bytes, in groups of two: "a1b2 c3d4 e5f6"
  const hex = Array.from(bytes.slice(0, 6), (b) => b.toString(16).padStart(2, '0')).join('');
  return hex.replace(/(.{4})(?=.)/g, '$1 ');
}

// The row of the chat that holds each message, found by the words of its bubble (a tapped label's own row is skipped).
export function rowsFor(messages, rowTexts) {
  const out = new Map();
  let r = 0;
  for (const m of messages) {
    while (r < rowTexts.length && rowTexts[r] !== m.text) r++;
    if (r >= rowTexts.length) break;
    out.set(m.id, r);
    r++;
  }
  return out;
}

// What one confirm click signs, in order: the beat's own statement, then each `also` statement (the card lists the
// `shows` lines of each `also` under the change's own).
export function statementsOf(confirm) {
  const also = Array.isArray(confirm.also) ? confirm.also : [];
  return { signs: [confirm.statement, ...also.map((a) => a.statement)], alsoShows: also.map((a) => a.shows || []), alsoText: also.map((a) => a.statement) };
}

// A signature's short form: its first 8 bytes in hex, in groups of two bytes.
export function shortSignature(bytes) {
  return Array.from(bytes.slice(0, 8), (b) => b.toString(16).padStart(2, '0')).join('').replace(/(.{4})(?=.)/g, '$1 ');
}

const reply = (status, body) => ({ status, body });
const refuse = (status, reason) => reply(status, { ok: false, reason });

// ---- the page ----

export async function startTry(api) {
  const { story, host, shim, relate, openReplay } = api;
  const $ = (id) => document.getElementById(id);
  const beats = story.beats || [];
  const ask = beats.find((b) => b.does === 'ask');
  const confirm = beats.find((b) => b.does === 'confirm');
  const tap = beats.find((b) => b.does === 'tap');
  if (!ask || !confirm || !tap || beats.indexOf(ask) !== 0 || beats.indexOf(confirm) !== 1 || beats.indexOf(tap) !== 2) {
    throw new Error('Try it yourself is not ready: its story does not have the three beats (ask, confirm, tap) in that order.');
  }
  const keep = new Set((tap.choices || []).map((c) => pairOf(tap.message, c.button)));   // the reply buttons that have a recording behind them
  const held = [...(story.held || []).map((h) => h.text)].filter((t) => typeof t === 'string' && t !== '');

  const who = (story.person && story.person.display) || 'the person';   // `person` is an object: {id, name, display}
  const { signs, alsoShows, alsoText } = statementsOf(confirm);
  let st = null;   // the visitor's place in the story, made again by Reset

  function replayOf() {
    return { copy: story.copy, kinds: story.kinds, first_at: story.first_at, last_at: story.last_at, steps: story.steps.slice() };
  }
  async function makeKey() {   // the stand-in key: made in this page, not extractable, protects nothing
    const subtle = window.crypto && window.crypto.subtle;
    if (!subtle) return null;
    const pair = await subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign', 'verify']);
    const raw = new Uint8Array(await subtle.exportKey('raw', pair.publicKey));
    const digest = new Uint8Array(await subtle.digest('SHA-256', raw));
    return { pair, fingerprint: fingerprintOf(digest) };
  }
  function fresh() {
    return { beat: 0, playing: false, choice: null, proof: '', heard: '', heardShown: false, queriesOpened: false, key: makeKey() };
  }
  const answers = () => answersAfter(story, st.beat, st.beat > 2 ? st.choice : null);

  // ---- the routes ----
  function chatFor(path) {
    const hit = answers()['GET ' + path];
    if (!hit) return path.indexOf('/api/talk/') === 0 && path !== '/api/talk/chat' ? refuse(404, 'There is no such turn on this page.') : refuse(404, 'This page has nothing recorded for that.');
    return reply(hit.status, cleanBody(hit.body, held, keep));
  }
  function runAsk() {
    const key = 'POST /api/talk';
    const hit = ask.answers && ask.answers[key];
    st.beat = 1;
    host.go(ask.run, ask.play, () => { paint(); refreshDock(); });
    return hit ? reply(hit.status, cleanBody(hit.body, held, keep)) : reply(202, { id: 'turn' });
  }
  function route(req) {
    const { path, method, body } = req;
    if (method === 'GET' && path === '/api/switches') return reply(200, story.switches || {});
    if (method === 'GET' && (path === '/api/talk' || path.indexOf('/api/talk/') === 0)) return chatFor(path);
    if (method === 'POST' && path === '/api/talk/chat/read') return reply(200, { ok: true });
    if (method === 'POST' && path === '/api/talk') {
      const words = body && typeof body.asked === 'string' ? body.asked : '';
      if (st.beat === 2 && !st.playing) {   // the person overrules in words: the sentence of one recorded choice
        const choice = choiceFor(tap, words);
        return choice ? runChoice(choice, 'POST /api/talk') : refuse(422, OFF_OVERRULE(saidOf(tap)));
      }
      if (st.beat !== 0) return refuse(409, ASKED_ALREADY);
      if (!isDecision(words, ask.pick)) return refuse(422, OFF_STORY(ask.pick));
      return runAsk();
    }
    if (method === 'POST' && path === '/api/talk/reply') {
      if (st.playing) return refuse(409, WAIT_PLAY);
      if (st.beat !== 2 || !body || body.message !== tap.message) return refuse(409, NOT_NOW);
      const choice = (tap.choices || []).find((c) => c.button === body.button);
      if (!choice) return refuse(422, NOT_NOW);
      return runChoice(choice);
    }
    return null;   // every other address goes on as in the saved session, where a write is refused
  }

  function runChoice(choice, key = 'POST /api/talk/reply') {
    st.choice = choice;
    st.beat = 3;
    if ((choice.steps || []).length) {
      host.append(choice.steps);
      st.playing = true;
      host.go(choice.run, choice.play, () => { st.playing = false; showHeard(); paint(); });
    }
    paint();
    const hit = choice.answers && choice.answers[key];
    return hit ? reply(hit.status, cleanBody(hit.body, held, keep)) : reply(200, { ok: true });
  }
  function showHeard() {
    if (!st.choice || !st.choice.heard || st.heardShown) return;
    const h = st.choice.heard;
    const rows = host.run(HEARD_QUERY).rows || [];
    const row = rows.find((r) => r.helper === h.helper);
    if (!row) return;
    st.heardShown = true;
    st.heard = `${h.helper} heard the hand-off at ${api.whenText(Date.parse(row.at))}.`;
    paint();
  }

  // ---- the dock ----
  function refreshDock() {   // the dock reads the feed every 4 s; this shows the new one at once
    const app = window.App, ui = app && app.talkDock && app.talkDock.state();
    if (!ui) return;
    fetch('/api/talk/chat').then((r) => r.json()).then((f) => {
      if (f && f.team && f.you) { ui.feed = f; ui.rev++; app.redraw(); }
    }, () => {});
  }
  function openDock(app) {   // the Hide button keeps "hidden" in localStorage; this mode shows the panel
    const ui = app && app.talkDock && app.talkDock.state();
    if (!ui) return;
    ui.open = true;
    try { localStorage.setItem('td-open', '1'); } catch (e) { /* the choice just is not kept */ }
    if (app.redraw) app.redraw();
  }
  function pick() {   // the Pick control: the box is filled with the decision and sent
    const app = window.App, ui = app && app.talkDock && app.talkDock.state();
    if (!ui || st.beat !== 0) return;
    openDock(app);
    ui.tab = 'team';
    ui.text = ask.pick;
    app.redraw();
    const send = document.querySelector('[data-td="ask"]');
    if (send) send.click();
  }

  function fillOverrule() {   // the Talk box is filled with the overrule sentence; the person sends it
    const app = window.App, ui = app && app.talkDock && app.talkDock.state();
    const said = saidOf(tap)[0];
    if (!ui || !said || st.beat !== 2) return;
    openDock(app);
    ui.tab = 'team';
    ui.text = said;
    app.redraw();
    const body = $('td-body');   // the hand-out happened and its line is hidden while it is a stand-in: show the newest line that is shown
    if (body) setTimeout(() => { body.scrollTop = body.scrollHeight; }, 50);
  }

  // ---- the confirm card ----
  function openCard() {
    if (st.beat !== 1 || st.playing) return;
    closeCard();
    const card = document.createElement('div');
    card.id = 'tr-card';
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-label', 'Confirm the change');
    const list = (lines) => `<ul class="tr-shows">${(lines || []).map((l) => `<li>${esc(l)}</li>`).join('')}</ul>`;
    const exact = (text) => `<blockquote class="tr-statement">${esc(text)}</blockquote>`;
    const more = alsoShows.length ? '<p class="tr-small">This click also confirms:</p>' +
      alsoShows.map((lines, i) => `${list(lines)}<p class="tr-small">Its exact words:</p>${exact(alsoText[i])}`).join('') : '';
    card.innerHTML = `<h2>Confirm the change</h2>${list(confirm.shows)}` +
      `<p class="tr-small">Your click confirms exactly this:</p>${exact(confirm.statement)}${more}` +
      `<div class="tr-acts"><button type="button" class="btn sm pri" id="tr-confirm">Confirm as ${esc(who)}</button><button type="button" class="btn sm" id="tr-cancel">Not now</button></div>` +
      '<p class="tr-small" id="tr-proof" hidden></p><ul class="tr-sigs" id="tr-sigs" hidden></ul>';
    document.body.appendChild(card);
    $('tr-confirm').focus();
  }
  function closeCard() { const c = $('tr-card'); if (c) c.remove(); }
  async function confirmClick() {
    const btn = $('tr-confirm');
    if (!btn || btn.disabled || st.beat !== 1) return;
    btn.disabled = true;
    const proof = $('tr-proof');
    let line;
    const sigs = [];   // shown under the fingerprint, never kept
    try {
      const key = await st.key;
      if (!key) throw new Error('this browser has no WebCrypto here');
      for (const text of signs) {   // the change, then each further statement
        const data = new TextEncoder().encode(text);
        const sig = await window.crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, key.pair.privateKey, data);
        const ok = await window.crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, key.pair.publicKey, sig, data);
        if (!ok) throw new Error('the check of the stand-in key failed');
        sigs.push(shortSignature(new Uint8Array(sig)));
      }
      line = `Confirmed as ${who} with ${STAND_IN}. Its fingerprint: ${key.fingerprint}.`;
    } catch (e) {
      proof.hidden = false;
      proof.textContent = `The stand-in key could not confirm (${e.message || e}), so nothing changed.`;
      btn.disabled = false;
      return;
    }
    st.proof = line;
    proof.hidden = false;
    proof.textContent = line;
    const ul = $('tr-sigs');
    ul.innerHTML = sigs.map((g, i) => `<li>${i === 0 ? 'Proof of the change' : `Proof of confirmed statement ${i}`} (first 8 bytes): <code>${esc(g)}</code></li>`).join('');
    ul.hidden = false;
    $('tr-cancel').textContent = 'Close';
    st.playing = true;
    host.go(confirm.run, confirm.play, () => {
      st.playing = false;
      st.beat = 2;
      paint();
      refreshDock();
      fillOverrule();
    });
    paint();
    setTimeout(closeCard, SIGN_AT_MS);
  }

  // ---- the panel ----
  const steps = [
    ['ask', 'Tell All-Nighter the decision'],
    ['confirm', 'Confirm it'],
    ['watch', 'Watch the helpers hear it'],
    ['tap', 'Change who takes Keyboard row'],   // stand-in words (picks page)
    ['queries', 'Open Queries']
  ];
  const stateOf = (id) => stepState(id, st);
  function buildPanel() {
    const bar = $('rp-bar');
    const panel = document.createElement('div');
    panel.id = 'tr-panel';
    bar.insertBefore(panel, $('rp-status'));
    panel.addEventListener('click', (e) => {
      const t = e.target.closest('[data-tr]');
      if (!t) return;
      const what = t.dataset.tr;
      if (what === 'pick') pick();
      else if (what === 'fill') fillOverrule();
      else if (what === 'skip') host.skip();
      else if (what === 'queries') $('rp-queries-btn').click();
      else if (what === 'reset') reset();
    });
  }
  function paint() {
    const panel = $('tr-panel');
    if (!panel) return;
    const chips = steps.map(([id, label], i) => {
      const s = stateOf(id);
      let extra = '';
      if (id === 'ask' && s === 'now') extra = ' <button type="button" class="btn sm" data-tr="pick">Pick it</button>';
      if (id === 'watch' && s === 'now') extra = ' <button type="button" class="btn sm" data-tr="skip">Skip to the end</button>';
      if (id === 'tap' && s === 'now' && saidOf(tap).length) extra = ' <button type="button" class="btn sm" data-tr="fill">Fill it in</button>';   // stand-in words (picks page)
      if (id === 'queries' && s === 'now') extra = ' <button type="button" class="btn sm" data-tr="queries">Open</button>';
      const said = id === 'tap' ? saidOf(tap)[0] : '';
      const words = id === 'ask' ? `${label}: “${esc(ask.pick)}”` : (said ? `${esc(label)}: “${esc(said)}”` : esc(label));
      return `<li class="tr-${s}"${s === 'now' ? ' aria-current="step"' : ''}><i>${s === 'done' ? '✓' : i + 1}</i><span>${words}</span>${extra}</li>`;
    }).join('');
    const lines = [st.proof, st.heard].filter(Boolean).map((l) => `<span class="tr-line">${esc(l)}</span>`).join('');
    panel.innerHTML = `<ol class="tr-steps">${chips}</ol><button type="button" class="btn sm" data-tr="reset" title="Put the story back to its start">Reset</button>` +
      (lines ? `<div class="tr-lines">${lines}</div>` : '');
  }
  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // ---- what the page leaves out and what it adds after the dock draws ----
  function scrub() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const empty = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const tag = n.parentNode && n.parentNode.nodeName;
      if (tag !== 'SCRIPT' && tag !== 'STYLE' && hits(n.nodeValue, held)) empty.push(n);
    }
    empty.forEach((n) => { n.nodeValue = ''; });
    document.querySelectorAll('[placeholder],[aria-label],[title]').forEach((el) => {
      ['placeholder', 'aria-label', 'title'].forEach((a) => {
        if (el.hasAttribute(a) && hits(el.getAttribute(a), held)) el.setAttribute(a, '');
      });
    });
  }
  function tagReplies() {   // every agent message gets its tag after the dock has drawn it
    const ui = window.App && window.App.talkDock && window.App.talkDock.state();
    if (!ui || !ui.feed) return;
    document.querySelectorAll('.tc[data-tc-conv]').forEach((box) => {
      const conv = ui.feed[box.getAttribute('data-tc-conv')];
      if (!conv) return;
      const rows = Array.from(box.querySelectorAll(':scope > .tc-row'));
      const texts = rows.map((r) => { const b = r.querySelector('.tc-b'); return b ? b.textContent : null; });
      const where = rowsFor(conv.messages.filter((m) => m.from === 'agent' || m.from === 'me' || m.from === 'person'), texts);
      conv.messages.forEach((m) => {
        if (m.from !== 'agent' || !where.has(m.id)) return;
        const col = rows[where.get(m.id)].querySelector('.tc-col');
        if (col && !col.querySelector(':scope > .tr-tag')) {
          const tag = document.createElement('span');
          tag.className = 'tr-tag';
          tag.textContent = TAG;
          col.insertBefore(tag, col.firstChild);
        }
      });
    });
  }
  function after() { scrub(); tagReplies(); }

  // ---- Reset ----
  function reset() {
    closeCard();
    st = fresh();
    host.begin(replayOf(), story.start, false);
    host.note('Reset: the story is back at its start.');
    const ui = window.App && window.App.talkDock && window.App.talkDock.state();
    if (ui) { ui.text = ''; ui.err = ''; }
    const body = $('td-body');   // the chat's state (error lines, taps going) lives on the dock's body, the parent of the .tc elements
    if (body && body.__talkChat) { body.__talkChat.errors = {}; body.__talkChat.pending = {}; }
    openDock(window.App);
    paint();
    refreshDock();
    api.setStatus(STATUS);
  }

  // ---- start ----
  st = fresh();
  $('rp-title').textContent = story.title || 'Try it yourself';
  $('rp-note').textContent = story.note || '';
  $('rp-about').hidden = !story.note;
  $('rp-about').querySelector('summary').textContent = 'About this story';
  host.setQueries(story.queries || [], QUERIES_NOTE);
  host.redact((s) => (hits(s, held) ? '' : s));
  shim.clean((body) => cleanBody(body, held, keep));   // the screens' own answers (Graph, Product, the change page, AI helpers) are cleaned too
  host.onReset(reset);
  shim.route(route);
  buildPanel();
  paint();
  host.begin(replayOf(), story.start, true);
  api.setStatus(STATUS);
  openDock(window.App);
  document.addEventListener('click', (e) => {   // the drafted change's "Open in New change" link opens the confirm card here
    const a = e.target.closest && e.target.closest('a.tc-open');
    if (a && /#\/new\//.test(a.getAttribute('href') || '') && a.getAttribute('href').includes(confirm.draft)) {
      e.preventDefault();
      e.stopPropagation();
      openCard();
      return;
    }
    if (e.target.closest && e.target.closest('#tr-confirm')) confirmClick();
    else if (e.target.closest && e.target.closest('#tr-cancel')) closeCard();
    else if (e.target.closest && e.target.closest('#rp-queries-btn')) { st.queriesOpened = true; paint(); }
  }, true);
  new MutationObserver(after).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['placeholder', 'aria-label', 'title'] });
  setInterval(() => { if (st.choice && !st.heardShown && st.choice.heard && host.position() >= st.choice.heard.step) showHeard(); }, 250);
  after();
}
