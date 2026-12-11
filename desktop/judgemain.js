'use strict';
// The judge's path handler (switch judge_path, docs/judge-path.md), moved out of main.js unchanged. `register(ctx)` is
// called by setupmain.js; `ctx` is documented there. Piece P6 owns this file.
const os = require('node:os');
const fs = require('node:fs');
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

// Whether the owner key file the CLI keeps (~/.config/<product>/owner.key) is locked with a passphrase: its text starts with "{".
function lockedKeyFile(homedir, product, read = (f) => fs.readFileSync(f)) {
  try { return read(path.join(homedir, '.config', product, 'owner.key')).toString('utf8', 0, 64).trimStart().startsWith('{'); } catch { return false; }
}

// Runs `make` and answers the verdict (never throws). `d`: { python(args, input, timeout), folder, github, fingerprint, setup, ownerkey,
// homedir, product, read }. With setup off: exactly the old command, nothing about keys.
async function runMake(d) {
  const run = async (args, input) => lib.judgeVerdict(JSON.parse(await d.python(args, input, 300000)));
  if (!d.setup) { try { return await run(makeArgs(d.folder, {})); } catch { return lib.judgeVerdict(null); } }
  const login = lib.judgeLoginOk(d.github) ? d.github : null;
  const terminalLine = lib.noCopyCommands(login).owner;
  const ok = d.ownerkey;
  try {
    if (!ok.available()) return lib.judgeTerminalVerdict(lib.JUDGE_WORDS.noKeychain, terminalLine);
    if (!(await ok.has())) {
      if (lockedKeyFile(d.homedir, d.product, d.read)) return lib.judgeTerminalVerdict(lib.JUDGE_WORDS.lockedKey, terminalLine);
      await ok.make();
    }
  } catch { return lib.judgeVerdict(null); }
  let made = null, ranPython = false;
  try {
    await ok.use(lib.JUDGE_WORDS.unlockReason, async (pem) => {
      ranPython = true;
      try { made = await run(makeArgs(d.folder, { ownerKey: true, github: login, fingerprint: d.fingerprint }), JSON.stringify({ owner_key_pem: Buffer.from(pem).toString('utf8') }) + '\n'); } catch { made = lib.judgeVerdict(null); }
    });
  } catch { if (!ranPython) return { ok: false, problems: [{ line: lib.JUDGE_WORDS.notUnlocked, fix: lib.JUDGE_WORDS.notUnlockedFix }], notes: [] }; }
  return made || lib.judgeVerdict(null);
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
  if (verdict.ok) { writeJson(CHOICE_FILE, { copy_dir: verdict.copy_dir }); show(); }
  return verdict;
});
}

module.exports = { register, makeArgs, lockedKeyFile, runMake };
