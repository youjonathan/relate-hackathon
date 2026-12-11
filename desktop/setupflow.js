'use strict';
// The setup screens: the Claude Code check and the moves between steps (switch app_setup, docs/app-setup.md).
// `register(ctx)` is called by setupmain.js; `ctx` is documented there. Piece P1 owns this file. The logic is in plain
// functions (`parseCheck`, `go`, `copyInstallLine`, `flowState`) that node tests load with fakes.
const path = require('node:path');

// 'signin' passes a remembered "Continue without GitHub"; 'signin-now' is the person's own press of "Sign in with GitHub" and always
// shows the sign-in page; 'signin-start' is "Start a project" pressed while nobody is signed in: the sign-in page, then Start a project.
const STEPS = ['claude', 'signin', 'signin-now', 'signin-start', 'choose', 'join', 'start-folder', 'start-empty'];
const INSTALL_LINE = 'curl -fsSL https://claude.ai/install.sh | bash';
const CHECK_STEPS = ['install', 'signin', 'ready'];
const CHECK_TIMEOUT_MS = 20000;
// stand-in words (picks page)
const CHECK_FAILED = 'The app could not check Claude Code just now. Trying again.';

// Where the person is, for pages that load without a `?step=`: setup opens on 'choose' (the first screen); a person sent to sign in
// comes back to 'choose', or to 'start-folder' when Start a project sent them.
const flow = { step: 'choose' };

// `gatekeeper.claudecheck`'s one JSON line cut to the fields a page may have; anything else is "could not check".
function parseCheck(raw) {
  let r = null;
  try { r = JSON.parse(String(raw).trim().split('\n').pop()); } catch { r = null; }
  if (!r || typeof r !== 'object' || Array.isArray(r) || typeof r.installed !== 'boolean' || typeof r.signed_in !== 'boolean' || !CHECK_STEPS.includes(r.step)) {
    return { installed: false, path: null, signed_in: false, step: 'unknown', line: CHECK_FAILED };
  }
  return { installed: r.installed, path: typeof r.path === 'string' ? r.path.slice(0, 500) : null, signed_in: r.signed_in, step: r.step,
    line: typeof r.line === 'string' ? r.line.slice(0, 300) : '' };
}

async function claudeCheck(ctx) {
  try { return parseCheck(await ctx.python(['-m', 'gatekeeper.claudecheck'], undefined, CHECK_TIMEOUT_MS)); } catch { return parseCheck(null); }
}

// The clipboard takes the fixed install line and nothing else.
function copyInstallLine(ctx, text) {
  if (text !== INSTALL_LINE) return { ok: false };
  ctx.clipboard.writeText(INSTALL_LINE);
  return { ok: true };
}

function flowState(ctx) {
  const id = ctx.getIdentity();
  return { step: flow.step, signedIn: Boolean(id), login: id ? String(id.login) : null, install: INSTALL_LINE };
}

// Move to `step`. Answers {ok: true, step} (the screen now showing) or {ok: false}.
async function go(ctx, step) {
  if (!STEPS.includes(step)) return { ok: false };
  const win = ctx.getWin();
  if (!win) return { ok: false };
  if (step === 'signin' || step === 'signin-now' || step === 'signin-start') {
    const back = step === 'signin-start' ? 'start-folder' : 'choose';
    if (ctx.getIdentity()) return go(ctx, back);       // already signed in: nothing to do here
    if (step === 'signin' && ctx.isSkipped && ctx.isSkipped()) return go(ctx, 'choose');   // a remembered "Continue without GitHub" holds until the person asks to sign in
    flow.step = back;                                  // the sign-in page hands back to show(), which comes back to this step
    await (ctx.showSignIn || ctx.show)();              // the sign-in page (its "Continue without GitHub" button also comes back to 'choose')
    return { ok: true, step: 'signin' };
  }
  if (step === 'join') {
    flow.step = 'choose';
    await win.loadFile(path.join(__dirname, 'pages', 'none.html'), { query: { mode: 'join' } });
    return { ok: true, step };
  }
  if (step === 'start-empty') {
    flow.step = 'choose';
    await win.loadFile(path.join(__dirname, 'pages', 'start-empty.html'));   // piece P2 builds this page
    return { ok: true, step };
  }
  flow.step = step === 'start-folder' || step === 'claude' ? 'choose' : step;
  await ctx.showSetup(step);
  return { ok: true, step };
}

function register(ctx) {
  const { ipcMain, fromBundledPage, switchesNow } = ctx;
  // every call: from one of the app's own pages, and only while the switch is on
  const allowed = async (e) => fromBundledPage(e) && (await switchesNow()).app_setup === true;
  ipcMain.handle('relate:setup-flow-state', async (e) => ((await allowed(e)) ? flowState(ctx) : null));
  ipcMain.handle('relate:setup-claude-check', async (e) => ((await allowed(e)) ? claudeCheck(ctx) : null));
  ipcMain.handle('relate:setup-copy', async (e, text) => ((await allowed(e)) ? copyInstallLine(ctx, text) : null));
  ipcMain.handle('relate:setup-go', async (e, step) => ((await allowed(e)) ? go(ctx, String(step)) : null));
}

module.exports = { register, parseCheck, claudeCheck, copyInstallLine, flowState, go, flow, STEPS, INSTALL_LINE, CHECK_FAILED };
