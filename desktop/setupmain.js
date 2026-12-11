'use strict';
// Setup in the app (switch app_setup, row app-onboarding). main.js calls `register(ctx)` once, after its own ipc handlers;
// each piece registers its own handlers from one module, so no two builders edit the same file.
//
// `ctx` (all of these come from main.js; the functions read the live value each time they are called):
//   ipcMain, dialog, app, clipboard, BrowserWindow, shell   Electron's own
//   getWin()            the main window, or null
//   fromBundledPage(e)  true when an ipc call comes from one of the app's own file: pages (check on EVERY call)
//   fromTeamPage(e)     true when it comes from the team page the page server serves
//   switchesNow()       Promise of the switches object (`gatekeeper.desktop switches`); {} when it cannot be read
//   python(args, input, timeout)   Promise of stdout of the .venv python run in the repo with PYTHONPATH=src; rejects on failure
//   pythonPath, repoRoot, dataDir   the .venv python path, the repo folder, the app's data folder
//   product (the code name), DISPLAY (the name people see), CHOICE_FILE (the file that holds the chosen team copy)
//   selfTestPath()      the self-test's picture path, or null (a self-test never opens a picker or a real program)
//   readJson(file), writeJson(file, data)
//   show()              queue the app's normal "which screen" decision; showSetup(step) loads pages/setup.html for a step
//   showTeamHome(copyDir, hash)   make that team copy the chosen one and show it; `hash` is '#/first-plan' or '#/product' (the
//                       page to open it on; anything else is ignored)
//   showSignIn()        show the GitHub sign-in page now (setup's 'signin' step); with app_setup on and no team copy, show()
//                       alone shows setup first, so this is the way to the sign-in page. Done or "Continue without GitHub"
//                       returns to setup's 'choose'.
//   githubClientId, githubAddresses ({base, api}), fetch   what desktop/repocreate.js needs to make a team repository
//   isSkipped()         true while "Continue without GitHub" is remembered (setup's 'signin' step then goes to 'choose'; 'signin-now' still shows the sign-in page)
//   getIdentity()       the GitHub identity the app is signed in as ({login, fingerprint, ...}), or null (also null
//                       after "Continue without GitHub")
//
// Channel names: the sign-in screens already own `relate:setup-state` and `relate:setup-start`, so the contract's
// setupState() is `relate:setup-flow-state` and startProject() is `relate:setup-start-project`.

function register(ctx) {
  require('./setupflow.js').register(ctx);
  require('./startrun.js').register(ctx);
  require('./inviterun.js').register(ctx);
  require('./judgemain.js').register(ctx);
}

module.exports = { register };
