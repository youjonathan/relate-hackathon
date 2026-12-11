'use strict';
// A stand-in for the kit's Python running `-m gatekeeper.secretstore`, for tests: `node secretstore.js -m gatekeeper.secretstore get|put|delete github`.
// It keeps the contract of src/gatekeeper/secretstore.py's command line: `get` prints the value (exit 1 and nothing when none), `put` reads the
// value on stdin, `delete` removes it, exit 2 when the store is unavailable (RELATE_STANDIN_STORE_DOWN=1), one error line on stderr naming the item.
// Its items live in the JSON file named by RELATE_SECRETSTORE=standin:<absolute path>. Every run appends one line to <that file>.log:
// {argv, envKeys, envValues} where envValues is every environment value joined, so a test can look for a secret in it.
const fs = require('node:fs');

const spec = String(process.env.RELATE_SECRETSTORE || '');
const file = spec.startsWith('standin:') ? spec.slice('standin:'.length) : '';
if (!file) { process.stderr.write('secretstore stand-in: RELATE_SECRETSTORE is not set\n'); process.exit(2); }
const argv = process.argv.slice(2);
fs.appendFileSync(file + '.log', JSON.stringify({ argv, envKeys: Object.keys(process.env).sort(), envValues: Object.values(process.env).join('\n') }) + '\n');
if (process.env.RELATE_STANDIN_STORE_DOWN === '1') { process.stderr.write('the key store is not available\n'); process.exit(2); }

const [dash, mod, verb, item] = argv;
if (dash !== '-m' || mod !== 'gatekeeper.secretstore' || item !== 'github' || !['get', 'put', 'delete'].includes(verb)) {
  process.stderr.write('secretstore stand-in: unknown command\n'); process.exit(64);
}
const load = () => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return {}; } };
const save = (items) => fs.writeFileSync(file, JSON.stringify(items));

if (verb === 'get') {
  const items = load();
  if (!(item in items)) process.exit(1);
  process.stdout.write(items[item] + '\n');
} else if (verb === 'delete') {
  const items = load(); delete items[item]; save(items);
} else {
  let data = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (c) => { data += c; });
  process.stdin.on('end', () => { const items = load(); items[item] = data.replace(/\r?\n$/, ''); save(items); });
}
