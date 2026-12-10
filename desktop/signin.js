'use strict';
// The sign-in run, apart from Electron so node --test can drive it: one run at a time, cancelled cleanly
// (its wait ends at once and a token that arrives late is dropped), and a fresh one can start at once.
const github = require('./github.js');

// `keep` is the kept-permission store (null: today's sign-in, the key only); `existingIdentity()` is who is already signed in here.
function createSignIn({ fetch, base, api, clientId, productName, store, onSignedIn, keep = null, existingIdentity = () => null }) {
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
    let finish;
    const me = { cancelled: false, phase: 'starting', wake: () => wake(), finished: new Promise((resolve) => { finish = resolve; }) };
    run = me;
    const mine = () => run === me && !me.cancelled;
    const sleepOrCancel = (ms) => new Promise((resolve) => { const t = setTimeout(resolve, ms); wake = () => { clearTimeout(t); resolve(); }; });
    state.message = '';
    // stand-in words (picks page)
    if (keep && typeof keep.wideDropped === 'function' && keep.wideDropped()) state.notice = 'All-Nighter asks GitHub for less than before. Sign in once more to keep going.';
    try {
      let token = null;
      let grant = null;   // with `keep`: everything GitHub granted; dropped as soon as it is used
      while (!token) {
        state.phase = 'starting';
        try {
          const code = await github.requestDeviceCode({ fetch, base, clientId });
          if (!mine()) return;
          state.code = code.userCode;
          state.verification = `${base}/login/device`;
          state.phase = 'code';
          const poll = { fetch, base, clientId, code, sleep: sleepOrCancel, isCancelled: () => !mine() };
          if (keep) { grant = await github.pollForGrant(poll); token = grant.accessToken; } else token = await github.pollForToken(poll);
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
        saveKey: (der) => store.saveKey(der), saveIdentity: (id) => store.saveIdentity(id), forgetKey: () => store.forgetKey(),
        ...(keep ? { keep, grant, existing: existingIdentity() } : {}) });
      token = null;
      grant = null;
      state.phase = 'done';
      run = null;
      await onSignedIn(identity);
    } catch (e) {
      if (run !== me) return;
      run = null;
      state.phase = 'error';
      state.code = '';
      state.message = e instanceof github.SignInError ? e.message : 'Signing in failed on this Mac, and nothing was kept. Try again.';
    } finally {
      finish();
    }
  }

  // Sign out: stop a run still waiting for its code (one already registering is waited for), then forget the kept
  // permission and the key. All or nothing: when the permission cannot be removed, the key and identity stay.
  async function signOut() {
    if (run && run.phase === 'registering') await run.finished; else cancel();
    let result = { ok: true };
    try {
      if (keep) await keep.forget();
      await store.forgetKey();
    } catch (e) {
      // stand-in words (picks page)
      result = { ok: false, message: 'Signing out did not finish on this Mac, so you are still signed in. Try again.' };
    }
    Object.assign(state, { phase: 'idle', code: '', notice: '', message: '', verification: '' });
    return result;
  }

  return { state, start, cancel, reset, signOut, running: () => run !== null };
}

module.exports = { createSignIn };
