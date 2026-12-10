'use strict';
// Drives the desktop app's own sign-in and its "do I need to sign in?" decision (desktop/signin.js, github.js, keystore.js,
// keep.js, lib.js) with no Electron and no window, for tests/test_desktop_github_keep.py. HOME, RELATE_STANDIN_KEYCHAIN
// and the stand-in GitHub's address come in as arguments or the environment; the Keychain program is always the stand-in
// desktop/test/standin/security.js. Nothing printed holds a token.
//   node desktop_keep_run.cjs sign-in DATA_DIR KEYCHAIN_FILE GITHUB_BASE
//        signs in once with the permission kept (the switch on) and prints {login, id, public_key, fingerprint, phase}
//   node desktop_keep_run.cjs reopen DATA_DIR KEYCHAIN_FILE GITHUB_BASE
//        a new process, as after a quit: reads `gatekeeper.desktop people` JSON from stdin and prints what the app would
//        do: {needs_sign_in, person (lib.ownPerson), requests (the stand-in GitHub's count so far)}
const fs = require('node:fs');
const path = require('node:path');
const desktop = path.join(__dirname, '..', '..', 'desktop');
const { createSignIn } = require(path.join(desktop, 'signin.js'));
const { createKeyStore } = require(path.join(desktop, 'keystore.js'));
const keep = require(path.join(desktop, 'keep.js'));
const lib = require(path.join(desktop, 'lib.js'));

const PRODUCT = 'relate-hackathon';
const SECURITY = path.join(desktop, 'test', 'standin', 'security.js');

async function main() {
  const [mode, dir, keychain, base] = process.argv.slice(2);
  const store = createKeyStore({ dir, plain: true });
  const kept = keep.createKeptPermission({ service: keep.serviceName(PRODUCT), program: SECURITY, env: { HOME: process.env.HOME, RELATE_STANDIN_KEYCHAIN: keychain } });
  if (mode === 'sign-in') {
    const run = createSignIn({ fetch, base, api: base, clientId: 'cid', productName: PRODUCT, store, keep: kept, existingIdentity: () => store.identity(), onSignedIn: async () => {} });
    await run.start();
    const id = store.identity();
    if (run.state.phase !== 'done' || !id) throw new Error('the sign-in ended in ' + run.state.phase + ': ' + run.state.message);
    process.stdout.write(JSON.stringify({ login: id.login, id: id.id, public_key: id.public_key, fingerprint: id.fingerprint, phase: run.state.phase }));
    return;
  }
  const identity = store.identity();
  const people = JSON.parse(fs.readFileSync(0, 'utf8'));
  const needs = keep.needsSignIn({ identity, keepOn: true, kept: await kept.has() });
  const requests = (await (await fetch(base + '/_count')).json()).requests;
  process.stdout.write(JSON.stringify({ needs_sign_in: needs, person: identity ? lib.ownPerson(people, identity.public_key) : null, requests }));
}
main().catch((e) => { process.stderr.write(String(e && e.stack || e) + '\n'); process.exit(1); });
