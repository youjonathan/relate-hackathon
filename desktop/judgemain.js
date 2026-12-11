'use strict';
// The judge's path handler (switch judge_path, docs/judge-path.md), moved out of main.js unchanged. `register(ctx)` is
// called by setupmain.js; `ctx` is documented there. Piece P6 owns this file.
const os = require('node:os');
const lib = require('./lib.js');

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
  let verdict;
  try { verdict = lib.judgeVerdict(JSON.parse(await python(['-m', 'gatekeeper.judgepath', 'make', folder], undefined, 300000))); } catch { verdict = lib.judgeVerdict(null); }
  judgeBusy = false;
  if (verdict.ok) { writeJson(CHOICE_FILE, { copy_dir: verdict.copy_dir }); show(); }
  return verdict;
});
}

module.exports = { register };
