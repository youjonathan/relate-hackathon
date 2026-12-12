'use strict';
const { contextBridge, ipcRenderer } = require('electron');

// A sandboxed preload cannot read files, so the app's version comes in as a start argument.
const version = (process.argv.find((a) => a.startsWith('--relate-desktop-version=')) || '').split('=')[1] || '';

// What the team's page (served by the app's own page server) can reach. Nothing here signs arbitrary
// bytes: `confirm(draftId, shownText)` asks main to fetch the change, show it in the Confirm window (a
// sandboxed BrowserWindow) and sign only after the person clicks Confirm there. Main refuses any caller that is not the page server.
//   relateDesktop.signedIn    boolean, read when the page loads
//   relateDesktop.login       the GitHub login, or null
//   relateDesktop.fingerprint the key's fingerprint (four groups of four), or null
//   relateDesktop.state()     Promise of {signedIn, login, fingerprint}, read now
//   relateDesktop.confirm(draftId, shownText)  Promise of {ok: true, outcome, ...} or {ok: false, reason}; never rejects
const read = () => { try { return ipcRenderer.sendSync('relate:state') || {}; } catch { return {}; } };
const first = read();
contextBridge.exposeInMainWorld('relateDesktop', {
  isDesktop: true,
  version,
  signedIn: first.signedIn === true,
  login: typeof first.login === 'string' ? first.login : null,
  fingerprint: typeof first.fingerprint === 'string' ? first.fingerprint : null,
  state: async () => {
    const s = read();
    return { signedIn: s.signedIn === true, login: typeof s.login === 'string' ? s.login : null, fingerprint: typeof s.fingerprint === 'string' ? s.fingerprint : null };
  },
  // the team page's Invite control (switch app_setup): makes the invite and confirms the joiner in the app
  invite: (opts) => ipcRenderer.invoke('relate:invite-make', opts),
  inviteState: () => ipcRenderer.invoke('relate:invite-state'),
  inviteCancel: () => ipcRenderer.invoke('relate:invite-cancel'),
  confirm: async (draftId, shownText) => {
    try {
      const answer = await ipcRenderer.invoke('relate:confirm', String(draftId), String(shownText));
      return answer && typeof answer === 'object' && typeof answer.ok === 'boolean' ? answer : { ok: false, reason: 'Not signed: the app gave no answer.' };
    } catch {
      return { ok: false, reason: 'Not signed: the app could not be reached.' };
    }
  },
});

// The app's own bundled pages (file:) also get the sign-in screens' few controls. Main checks the
// sender again on every call. The team's page never sees these.
if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('relateSetup', {
    state: () => ipcRenderer.invoke('relate:setup-state'),
    start: () => ipcRenderer.invoke('relate:setup-start'),
    openGitHub: () => ipcRenderer.invoke('relate:setup-open'),
    continueWithout: (o) => ipcRenderer.invoke('relate:setup-skip', { remember: Boolean(o) && o.remember === true, stay: Boolean(o) && o.stay === true, forget: Boolean(o) && o.forget === true }),   // remember: only the sign-in page asks; stay: keep this page (the judge's button runs on it); forget: take the remembered skip back
    recheck: () => ipcRenderer.invoke('relate:setup-recheck'),
    signOut: () => ipcRenderer.invoke('relate:setup-signout'),
    commands: () => ipcRenderer.invoke('relate:setup-commands'),
    hasCopy: () => ipcRenderer.invoke('relate:setup-has-copy'),
    // joining in the app: main checks the sender and every argument again
    joinSwitches: () => ipcRenderer.invoke('relate:join-switches'),
    joinChooseFolder: () => ipcRenderer.invoke('relate:join-choose-folder'),
    joinLine: (line, project) => ipcRenderer.invoke('relate:join-line', String(line), project === null || project === undefined ? null : String(project)),
    joinSignIn: () => ipcRenderer.invoke('relate:join-signin'),
    joinInvites: () => ipcRenderer.invoke('relate:join-invites'),
    joinLook: (project, repo) => ipcRenderer.invoke('relate:join-look', project === null || project === undefined ? null : String(project), repo === null || repo === undefined ? null : String(repo)),
    joinFound: (file) => ipcRenderer.invoke('relate:join-found', String(file)),
    joinState: () => ipcRenderer.invoke('relate:join-state'),
    joinMatch: () => ipcRenderer.invoke('relate:join-match'),
    joinNoMatch: () => ipcRenderer.invoke('relate:join-nomatch'),
    joinAnswers: (answers) => ipcRenderer.invoke('relate:join-answers', answers),
    joinOpen: () => ipcRenderer.invoke('relate:join-open'),
    joinWaitAgain: () => ipcRenderer.invoke('relate:join-wait-again'),
    joinBack: () => ipcRenderer.invoke('relate:join-back'),
    // updating to the team's release: main checks the sender again
    updateState: () => ipcRenderer.invoke('relate:update-state'),
    updateRetry: () => ipcRenderer.invoke('relate:update-retry'),
    updateBack: () => ipcRenderer.invoke('relate:update-back'),
    joinTestLine: () => ipcRenderer.invoke('relate:join-test-line'),
    // the judge's path (switch judge_path): the folder picker, the Clipboard project and the played example
    judgeStart: () => ipcRenderer.invoke('relate:judge-start'),
    // setup in the app (switch app_setup): main checks the sender and every argument again
    setupState: () => ipcRenderer.invoke('relate:setup-flow-state'),   // not `relate:setup-state`: the sign-in screens own that name
    claudeCheck: () => ipcRenderer.invoke('relate:setup-claude-check'),
    copyText: (text) => ipcRenderer.invoke('relate:setup-copy', String(text)),
    setupGo: (step) => ipcRenderer.invoke('relate:setup-go', String(step)),
    startPick: (kind) => ipcRenderer.invoke('relate:setup-start-pick', String(kind)),
    startProject: (opts) => ipcRenderer.invoke('relate:setup-start-project', opts),   // not `relate:setup-start`: the sign-in screens own that name
    startState: () => ipcRenderer.invoke('relate:setup-start-state'),
    startAnswer: (key, value) => ipcRenderer.invoke('relate:setup-start-answer', String(key), String(value)),   // the answer to a question the run asked (the public-repo question)
  });
}
