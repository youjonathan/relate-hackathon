'use strict';
// The sign-in run, apart from Electron so node --test can drive it: one run at a time, cancelled cleanly
// (its wait ends at once and a token that arrives late is dropped), and a fresh one can start at once.
const github = require('./github.js');

function createSignIn({ fetch, base, api, clientId, productName, store, onSignedIn }) {
  const state = { phase: 'idle', code: '', notice: '', message: '', verification: '' };
  let run = null;

  // Stop the running sign-in (its polling and its wait). One already registering the key is left to finish.
  function cancel() {
    if (run && run.phase !== 'registering') { run.cancelled = true; run.wake(); run = null; }
  }

  // Back to the start: cancel, then show `phase` ('idle', 'unconfigured' or 'noencrypt') with nothing left over.
  function reset(phase) {
    cancel();
    if (!run) Object.assign(state, { code: '', notice: '', message: '', phase });
  }

  async function start() {
    if (run || !clientId || !store.available()) return;
    let wake = () => {};
    const me = { cancelled: false, phase: 'starting', wake: () => wake() };
    run = me;
    const mine = () => run === me && !me.cancelled;
    const sleepOrCancel = (ms) => new Promise((resolve) => { const t = setTimeout(resolve, ms); wake = () => { clearTimeout(t); resolve(); }; });
    state.message = '';
    try {
      let token = null;
      while (!token) {
        state.phase = 'starting';
        try {
          const code = await github.requestDeviceCode({ fetch, base, clientId });
          if (!mine()) return;
          state.code = code.userCode;
          state.verification = `${base}/login/device`;
          state.phase = 'code';
          token = await github.pollForToken({ fetch, base, clientId, code, sleep: sleepOrCancel, isCancelled: () => !mine() });
          if (!mine()) return;   // a token that arrives after a cancel is dropped
        } catch (e) {
          if (!mine()) return;
          if (e.code === 'expired' || e.code === 'denied') { state.notice = e.message; continue; }
          throw e;
        }
      }
      me.phase = 'registering';
      state.phase = 'registering';
      state.code = '';
      state.notice = '';
      const identity = await github.finishSignIn({ fetch, api, token, productName, date: new Date(),
        saveKey: (der) => store.saveKey(der), saveIdentity: (id) => store.saveIdentity(id), forgetKey: () => store.forgetKey() });
      token = null;
      state.phase = 'done';
      run = null;
      await onSignedIn(identity);
    } catch (e) {
      if (run !== me) return;
      run = null;
      state.phase = 'error';
      state.code = '';
      state.message = e instanceof github.SignInError ? e.message : 'Signing in failed on this Mac, and nothing was kept. Try again.';
    }
  }

  return { state, start, cancel, reset, running: () => run !== null };
}

module.exports = { createSignIn };
