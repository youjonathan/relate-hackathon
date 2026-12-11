'use strict';
// A stand-in for /usr/bin/security, for tests: `node security.js ARGS`. Its items live in the JSON file named by
// RELATE_STANDIN_KEYCHAIN. Every run appends one line to <that file>.log: the JSON of its argv, nothing else
// (with RELATE_STANDIN_KEYCHAIN_ENVLOG=1 the line is {argv, envKeys}: names of its environment, never values).
// RELATE_STANDIN_KEYCHAIN_LOCKED=1 makes `-i` store nothing, like a locked Keychain.
const fs = require('node:fs');

const file = process.env.RELATE_STANDIN_KEYCHAIN;
if (!file) { process.stderr.write('security stand-in: RELATE_STANDIN_KEYCHAIN is not set\n'); process.exit(2); }
const argv = process.argv.slice(2);
fs.appendFileSync(file + '.log', JSON.stringify(process.env.RELATE_STANDIN_KEYCHAIN_ENVLOG === '1' ? { argv, envKeys: Object.keys(process.env).sort() } : argv) + '\n');

const load = () => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return {}; } };
const save = (items) => fs.writeFileSync(file, JSON.stringify(items));
const key = (s, a) => JSON.stringify([s, a]);

// split a line the way `security -i` reads it: words, with "double quoted" parts and backslash escapes
function words(line) {
  const out = []; let cur = null; let q = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (q) { if (c === '\\' && i + 1 < line.length) cur += line[++i]; else if (c === '"') q = false; else cur += c; }
    else if (c === '"') { q = true; if (cur === null) cur = ''; }
    else if (/\s/.test(c)) { if (cur !== null) { out.push(cur); cur = null; } }
    else cur = (cur === null ? '' : cur) + c;
  }
  if (cur !== null) out.push(cur);
  return out;
}
const opt = (w, name) => { const i = w.indexOf(name); return i >= 0 ? w[i + 1] : undefined; };

function command(w) {
  const items = load();
  const s = opt(w, '-s'); const a = opt(w, '-a');
  switch (w[0]) {
    case 'add-generic-password': {
      if (process.env.RELATE_STANDIN_KEYCHAIN_LOCKED === '1') return 0;
      const v = opt(w, '-w');
      if (s === undefined || a === undefined || v === undefined) return 1;
      items[key(s, a)] = v;
      // the access list: the item's `-T` words (an empty one is `-T ""`), kept beside the item for tests that look at it
      const t = []; w.forEach((x, i) => { if (x === '-T') t.push(w[i + 1]); });
      if (t.length) items[key('-T', s + '\n' + a)] = t; else delete items[key('-T', s + '\n' + a)];
      save(items); return 0;
    }
    case 'find-generic-password': {
      const k = key(s, a);
      if (!(k in items)) return 44;
      if (w.includes('-w')) process.stdout.write(items[k] + '\n');
      else process.stdout.write(`keychain: "login.keychain-db"\nclass: "genp"\nattributes:\n    "acct"<blob>="${a}"\n    "svce"<blob>="${s}"\n`);
      return 0;
    }
    case 'delete-generic-password': {
      const k = key(s, a);
      if (!(k in items)) return 44;
      delete items[k]; delete items[key('-T', s + '\n' + a)]; save(items); return 0;
    }
    default: return 1;
  }
}

if (argv[0] === '-i') {
  let text = '';
  process.stdin.on('data', (b) => { text += b; });
  process.stdin.on('end', () => { for (const line of text.split('\n')) if (line.trim()) command(words(line)); process.exit(0); });
} else {
  process.exit(command(argv));
}
