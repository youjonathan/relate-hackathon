// The Windows build copies every app file the Mac build copies: a file missing from the packaged app throws on open.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

function list(file) {
  const src = fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
  const m = src.match(/for \(const f of \[([^\]]*)\]\) fs\.copyFileSync/);
  assert.ok(m, `${file} has its copy list`);
  return new Set([...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]));
}

test('the Windows build copies every file the Mac build copies', () => {
  const mac = list('build.js'), win = list('build-win.js');
  const missing = [...mac].filter((f) => !win.has(f));
  assert.deepStrictEqual(missing, []);
});

test('every local file main.js requires is in the Windows copy list', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  const needed = [...main.matchAll(/require\('\.\/([^']+)'\)/g)].map((x) => x[1]);
  const win = list('build-win.js');
  assert.deepStrictEqual(needed.filter((f) => f !== 'package.json' && !win.has(f) && !win.has(f + '.js')), []);
});

// electron-builder publishes by default and then fails without a repository in package.json ("Cannot detect repository by .git/config"):
// every workflow step that runs it says --publish never.
test('every electron-builder run in the workflows passes --publish never', () => {
  const dir = path.join(__dirname, '..', '..', '.github', 'workflows');
  let runs = 0;
  for (const file of fs.readdirSync(dir).filter((f) => /\.ya?ml$/.test(f))) {
    for (const line of fs.readFileSync(path.join(dir, file), 'utf8').split('\n').filter((l) => /electron-builder@/.test(l))) {
      runs += 1;
      assert.match(line, /--publish never\b/, `${file}: ${line.trim()}`);
    }
  }
  assert.ok(runs >= 2, 'found the Windows installer steps');
});
