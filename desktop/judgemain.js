'use strict';
// The judge's path handler (switch judge_path, docs/judge-path.md), moved out of main.js unchanged. `register(ctx)` is
// called by setupmain.js; `ctx` is documented there. Piece P6 owns this file.
const os = require('node:os');
const path = require('node:path');
const lib = require('./lib.js');
const ownerkeyReal = require('./ownerkey.js');

// ---- the owner key for a judge's copy (switch app_setup) -----------------------------------------------------
// With app_setup on the copy a judge makes is the judge's OWN: `make FOLDER --owner-key-stdin [--github LOGIN --key-fingerprint FP]`,
// the owner key coming from the login Keychain (ownerkey.js) as one JSON line on the child's stdin, never an argument.
// The fingerprint is the app's own GitHub key (four groups of four): without it judgepath takes the newest key on the account
// under 30 minutes old, which fails for an older sign-in. It goes only together with a login.
const FINGERPRINT = /^[0-9a-f]{4}(?: [0-9a-f]{4}){3}$/;
function makeArgs(folder, opts) {
  const args = ['-m', 'gatekeeper.judgepath', 'make', folder];
  if (opts && opts.ownerKey) args.push('--owner-key-stdin');
  if (opts && opts.ownerKey && lib.judgeLoginOk(opts.github)) {
    args.push('--github', opts.github);
    if (typeof opts.fingerprint === 'string' && FINGERPRINT.test(opts.fingerprint)) args.push('--key-fingerprint', opts.fingerprint);
  }
  return args;
}

// Runs `make` and answers the verdict (never throws). The owner key is chosen by ownerkey.prepare, the same function Start uses. `d`:
// { python(args, input, timeout), folder, github, fingerprint, setup, ownerkey, homedir, product, read }. With setup off: exactly the old command, nothing about keys.
// With setup on, when the owner key cannot be used (no Keychain program, Windows, a key locked with a passphrase, a Keychain that
// fails, a Mac prompt that was refused) the judge gets the viewer copy setup off makes, with one note that it is for looking around.
// The judge's button never sends anyone to Terminal.
async function runMake(d) {
  const run = async (args, input) => lib.judgeVerdict(JSON.parse(await d.python(args, input, 300000)));
  if (!d.setup) { try { return await run(makeArgs(d.folder, {})); } catch { return lib.judgeVerdict(null); } }
  const viewer = async () => {
    let v;
    try { v = await run(makeArgs(d.folder, {})); } catch { return lib.judgeVerdict(null); }
    return v.ok ? { ...v, viewer: true, notes: [lib.JUDGE_WORDS.viewerNote, ...v.notes] } : v;
  };
  const login = lib.judgeLoginOk(d.github) ? d.github : null;
  const ok = d.ownerkey;
  try {
    if (!ok.available()) return await viewer();
    const file = path.join(d.homedir, '.config', d.product, 'owner.key');
    if ((await ownerkeyReal.prepare(ok, file, d.read)) === 'locked') return await viewer();
  } catch { return await viewer(); }
  let made = null, ranPython = false;
  try {
    await ok.use(lib.JUDGE_WORDS.unlockReason, async (pem) => {
      ranPython = true;
      try { made = await run(makeArgs(d.folder, { ownerKey: true, github: login, fingerprint: d.fingerprint }), JSON.stringify({ owner_key_pem: Buffer.from(pem).toString('utf8') }) + '\n'); } catch { made = lib.judgeVerdict(null); }
    });
  } catch { if (!ranPython) return await viewer(); }
  return made || lib.judgeVerdict(null);
}

async function viewerNote(win, note, dialog = null) {
  if (!dialog || !dialog.showMessageBox || !note) return;
  try { await dialog.showMessageBox(win, { type: 'info', message: note.line, detail: note.fix, buttons: [lib.JUDGE_WORDS.viewerOk] }); } catch { /* the copy is made; the tour says the rest */ }
}

function register(ctx) {
  const { ipcMain, dialog, app, fromBundledPage, switchesNow, python, writeJson, show, CHOICE_FILE, DISPLAY } = ctx;

// ---- the judge's path (switch judge_path, docs/judge-path.md) ------------------------------------------------
// The judge's path: "Try this out if you're a Relate judge" on the no-copy page.
// The Mac's folder picker (a save panel, so the name can be new; default "~/All-Nighter Clipboard"), then
// `python -m gatekeeper.judgepath make FOLDER`, which copies templates/clipboard/, makes it a git repo and plays the saved
// example into a team copy; then the app opens that copy on Product. A self-test never opens the picker: an unpackaged
// run may name the folder in RELATE_DESKTOP_TEST_JUDGE_FOLDER instead. Answers {ok, problems, notes} or {cancelled: true}.
let judgeBusy = false;
ipcMain.handle('relate:judge-start', async (e) => {
  if (!fromBundledPage(e) || judgeBusy) return null;
  const selfTestPath = ctx.selfTestPath();   // read now: a self-test's picture path, or null
  const win = ctx.getWin();   // read now: the window may not have existed when this was registered
  if ((await switchesNow()).judge_path !== true) return null;
  let folder = null;
  const testFolder = !app.isPackaged ? process.env.RELATE_DESKTOP_TEST_JUDGE_FOLDER : null;
  if (testFolder) folder = testFolder;
  else if (selfTestPath) return { cancelled: true };
  else {
    const r = await dialog.showSaveDialog(win, { title: lib.JUDGE_WORDS.pickTitle, buttonLabel: lib.JUDGE_WORDS.pickButton,
      defaultPath: lib.judgeFolderDefault(os.homedir(), DISPLAY), properties: ['createDirectory'] });
    if (r.canceled || !r.filePath) return { cancelled: true };
    folder = r.filePath;
  }
  if (!lib.judgeFolderOk(folder)) return lib.judgeVerdict(null);
  judgeBusy = true;
  // with app_setup on the copy is the judge's own (owner key from the Keychain); off: the old command, unchanged
  const setup = await switchesNow().then((sw) => sw.app_setup === true, () => false);
  const id = setup && ctx.getIdentity ? ctx.getIdentity() : null;
  const verdict = await runMake({ python, folder, setup, github: id && id.login, fingerprint: id && id.fingerprint, ownerkey: ownerkeyReal, homedir: os.homedir(), product: ctx.product });
  judgeBusy = false;
  // the viewer copy comes with its one note; the page is about to change, so the note is said in a box first (never in a self-test)
  if (verdict.ok && verdict.viewer && !selfTestPath) await viewerNote(win, verdict.notes[0], dialog);
  if (verdict.ok) { writeJson(CHOICE_FILE, { copy_dir: verdict.copy_dir }); show(); }
  return verdict;
});
}

module.exports = { register, makeArgs, runMake, viewerNote };
