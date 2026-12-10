'use strict';
// Drives the desktop app's own confirm path (desktop/confirm.js, github.js, keystore.js) with no Electron and no
// window, for tests/test_desktop_sign_e2e.py. The Confirm window is a fake that answers at once.
//   node desktop_confirm_run.cjs make-key DATA_DIR
//        makes the key with the app's own code, keeps it in the app's (test) key store under DATA_DIR and
//        prints {public_key, fingerprint} as JSON
//   node desktop_confirm_run.cjs confirm DATA_DIR PORT DRAFT_ID PERSON confirm|cancel
//        reads the shown text from stdin, runs the app's confirmer against the page server on PORT and
//        prints {answer, shown} as JSON (shown: the window's view the fake saw)
const fs = require('node:fs');
const path = require('node:path');
const desktop = path.join(__dirname, '..', '..', 'desktop');
const github = require(path.join(desktop, 'github.js'));
const confirm = require(path.join(desktop, 'confirm.js'));
const { createKeyStore } = require(path.join(desktop, 'keystore.js'));

async function main() {
  const [mode, dir, port, draftId, person, choice] = process.argv.slice(2);
  const store = createKeyStore({ dir, plain: true });
  if (mode === 'make-key') {
    const key = github.makeKey();
    store.saveKey(key.privateDer);
    store.saveIdentity({ login: 'jonathan-gh', id: '4242', public_key: key.publicKey, fingerprint: key.fingerprint, title: 'Relate test' });
    process.stdout.write(JSON.stringify({ public_key: key.publicKey, fingerprint: key.fingerprint }));
    return;
  }
  const identity = store.identity();
  if (!identity) throw new Error('no signed-in identity in ' + dir);
  const shownText = fs.readFileSync(0, 'utf8');
  let seen = null;
  const confirmer = confirm.createConfirmer({
    state: () => ({ request: confirm.makePageClient(Number(port)), identity, person }),
    // the fake Confirm window: shown 1.5 seconds ago, answered now
    showConfirm: async (view) => {
      seen = view;
      const answeredAt = Date.now();
      return { answer: choice === 'confirm' ? 1 : 0, shownAt: answeredAt - 1500, answeredAt };
    },
    sign: (text) => store.signStatement(text) });
  const answer = await confirmer.run(draftId, shownText);
  process.stdout.write(JSON.stringify({ answer, shown: seen }));
}
main().catch((e) => { process.stderr.write(String(e && e.stack || e) + '\n'); process.exit(1); });
