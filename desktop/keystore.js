'use strict';
// Where the signing key lives on this Mac. The private key is saved only encrypted with Electron's
// safeStorage (its key sits in the login Keychain, limited to this app); login, id, public key and
// fingerprint go in a plain JSON beside it. `safeStorage` is passed in, so node --test uses a stand-in.
// The test store (unpackaged only, RELATE_DESKTOP_TEST_STORE=plain) keeps the key unencrypted in the
// data folder so no test touches the login Keychain; it is never used by a packaged app.
const fs = require('node:fs');
const path = require('node:path');
const github = require('./github.js');

const KEY_FILE = 'signing-key.enc';
const TEST_KEY_FILE = 'signing-key.test-plain';
const IDENTITY_FILE = 'github-identity.json';

function createKeyStore({ dir, safeStorage = null, plain = false }) {
  const keyPath = path.join(dir, plain ? TEST_KEY_FILE : KEY_FILE);
  const identityPath = path.join(dir, IDENTITY_FILE);
  const write = (file, data) => { fs.writeFileSync(file + '.tmp', data, { mode: 0o600 }); fs.renameSync(file + '.tmp', file); };

  return {
    // Whether a key can be kept encrypted here. Never true by keeping the key in memory only.
    available() {
      if (plain) return true;
      try { return Boolean(safeStorage && safeStorage.isEncryptionAvailable()); } catch { return false; }
    },
    // The identity {login, id, public_key, fingerprint, title}, or null when not signed in on this Mac.
    // It checks that both files are there and that the public key and fingerprint agree; it never
    // decrypts the private key (that happens only when a change is signed).
    identity() {
      let id;
      try { id = JSON.parse(fs.readFileSync(identityPath, 'utf8')); } catch { return null; }
      if (!fs.existsSync(keyPath)) return null;
      if (!id || typeof id.login !== 'string' || typeof id.id !== 'string' || typeof id.public_key !== 'string') return null;
      try { if (github.fingerprint(id.public_key) !== id.fingerprint) return null; } catch { return null; }
      return id;
    },
    // Keep the private key (PKCS#8 bytes). Throws when it cannot be kept encrypted.
    saveKey(privateDer) {
      if (!this.available()) throw new Error('this Mac cannot keep the key encrypted');
      fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
      const text = Buffer.from(privateDer).toString('base64');
      write(keyPath, plain ? text : safeStorage.encryptString(text));
    },
    forgetKey() { fs.rmSync(keyPath, { force: true }); fs.rmSync(identityPath, { force: true }); },
    saveIdentity(id) { write(identityPath, JSON.stringify(id, null, 2) + '\n'); },
    // The private key's PKCS#8 bytes, decrypted now; used only to sign one statement in main.
    privateKey() {
      if (!this.available()) throw new Error('this Mac cannot decrypt the key');
      const raw = fs.readFileSync(keyPath);
      const text = plain ? raw.toString('utf8') : safeStorage.decryptString(raw);
      return Buffer.from(text, 'base64');
    },
    // Sign a statement's text; returns the signature as unpadded base64url. The key never leaves this module's caller.
    signStatement(statement) { return github.signStatement(this.privateKey(), statement); },
  };
}

module.exports = { createKeyStore, KEY_FILE, TEST_KEY_FILE, IDENTITY_FILE };
