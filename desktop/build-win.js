'use strict';
// Packages the desktop app for Windows (x64) into out/win-app: `npm --prefix desktop ci && node desktop/build-win.js`.
// Mirrors build.js without its Mac-only steps (entitlements, codesign, Info.plist). Reads the names the same way, through lib.js.
// Copied from build.js: the Node version check, the list of files staged into the app, and the stage/packager calls.
// electron-builder wraps the folder this writes into the unsigned installer, with out/electron-builder.json: electron-builder.json plus the
// display name from name.py (productName, the program's file name, the installer's file name), so the name is written only in name.py.
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const lib = require('./lib.js');

const MIN_NODE = [22, 12];
const [major, minor] = process.version.replace(/^v/, '').split('.').map(Number);
if (major < MIN_NODE[0] || (major === MIN_NODE[0] && minor < MIN_NODE[1])) {
  console.error(`The desktop app needs Node ${MIN_NODE.join('.')} or newer to build; this is Node ${process.version.replace(/^v/, '')}.`);
  process.exit(1);
}

const HERE = __dirname;
const REPO = fs.realpathSync(path.join(HERE, '..'));
const OUT = path.join(HERE, 'out');
const APP = path.join(OUT, 'win-app');

async function main() {
  const { packager } = await import('@electron/packager');
  const namePy = fs.readFileSync(path.join(REPO, 'src', 'gatekeeper', 'name.py'), 'utf8');
  const name = lib.productNameFrom(namePy);
  const display = lib.displayNameFrom(namePy);
  const commit = execFileSync('git', ['-C', REPO, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  const electronVersion = require('electron/package.json').version;
  const version = require('./package.json').version;

  fs.rmSync(OUT, { recursive: true, force: true });
  const stage = path.join(OUT, '.stage');
  const pack = path.join(OUT, '.pack');
  fs.mkdirSync(stage, { recursive: true });
  for (const f of ['main.js', 'lib.js', 'github.js', 'keystore.js', 'confirm.js', 'signin.js', 'preload.js', 'preload-confirm.js', 'keep.js', 'keepwin.js', 'winproc.js', 'joinrun.js', 'update.js', 'follow.js', 'repocreate.js', 'preload-admit.js', 'setupmain.js', 'setupflow.js', 'startrun.js', 'inviterun.js', 'ownerkey.js', 'judgemain.js', 'github-oauth.json']) fs.copyFileSync(path.join(HERE, f), path.join(stage, f));
  fs.cpSync(path.join(HERE, 'pages'), path.join(stage, 'pages'), { recursive: true });
  fs.writeFileSync(path.join(stage, 'package.json'), JSON.stringify({ name: `${name}-desktop`, productName: display, version, author: display, main: 'main.js' }, null, 2));

  const [built] = await packager({
    dir: stage, out: pack, name: display, platform: 'win32', arch: 'x64', electronVersion, asar: true,
    appVersion: version, overwrite: true, prune: false, quiet: true,
    ...(process.env.electron_config_cache ? { download: { cacheRoot: process.env.electron_config_cache } } : {}),
  });
  fs.writeFileSync(path.join(built, 'resources', 'build-info.json'),
    JSON.stringify({ name, displayName: display, version, repo: REPO, commit }, null, 2) + '\n');

  fs.renameSync(built, APP);
  const config = JSON.parse(fs.readFileSync(path.join(HERE, 'electron-builder.json'), 'utf8'));
  config.appId = `local.${name}.desktop`;   // the same id build.js gives the Mac app; the name comes only from name.py
  config.productName = display;
  config.directories = { ...config.directories, output: path.join(OUT, 'installer') };
  config.win = { ...config.win, executableName: display };
  config.nsis = { ...config.nsis, artifactName: `${display}-Setup-\${version}.\${ext}` };
  fs.writeFileSync(path.join(OUT, 'electron-builder.json'), JSON.stringify(config, null, 2) + '\n');
  fs.rmSync(stage, { recursive: true, force: true });
  fs.rmSync(pack, { recursive: true, force: true });
  console.log(`built ${APP} (electron ${electronVersion}, win32 x64, commit ${commit.slice(0, 7)})`);
}

main().catch((e) => { console.error(e); process.exit(1); });
