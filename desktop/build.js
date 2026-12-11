'use strict';
// Builds out/<DISPLAY_NAME>.app: `npm --prefix desktop ci && npm --prefix desktop run build`.
// The product's names (code name and display name) are read here from ../src/gatekeeper/name.py and nowhere else.
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const lib = require('./lib.js');

// The tools need Node 22.12 or newer (their `engines`); one of them is an ES module, so they load by import().
const MIN_NODE = [22, 12];
function checkNode(version) {
  const [major, minor] = version.replace(/^v/, '').split('.').map(Number);
  if (major < MIN_NODE[0] || (major === MIN_NODE[0] && minor < MIN_NODE[1])) {
    console.error(`The desktop app needs Node ${MIN_NODE.join('.')} or newer to build; this is Node ${version.replace(/^v/, '')}.`);
    process.exit(1);
  }
}
checkNode(process.version);

const HERE = __dirname;
const REPO = fs.realpathSync(path.join(HERE, '..'));
const OUT = path.join(HERE, 'out');
const HARDENED = true; // hardened runtime on the ad-hoc signature (README.md says what was tried)

async function main() {
  const { packager } = await import('@electron/packager');
  const { flipFuses, FuseVersion, FuseV1Options } = await import('@electron/fuses');
  if (process.platform !== 'darwin') throw new Error('the desktop app is built on a Mac');
  const namePy = fs.readFileSync(path.join(REPO, 'src', 'gatekeeper', 'name.py'), 'utf8');
  const name = lib.productNameFrom(namePy);   // the code name: bundle id, data folder, package name
  const display = lib.displayNameFrom(namePy); // what people see: the .app, its executable, the window
  const commit = execFileSync('git', ['-C', REPO, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  const electronVersion = require('electron/package.json').version;
  const version = require('./package.json').version;

  fs.rmSync(OUT, { recursive: true, force: true });
  const stage = path.join(OUT, '.stage');
  const pack = path.join(OUT, '.pack');
  fs.mkdirSync(stage, { recursive: true });
  for (const f of ['main.js', 'lib.js', 'github.js', 'keystore.js', 'confirm.js', 'signin.js', 'preload.js', 'preload-confirm.js', 'preload-admit.js', 'keep.js', 'joinrun.js', 'keepwin.js', 'winproc.js', 'update.js', 'follow.js', 'repocreate.js', 'setupmain.js', 'setupflow.js', 'startrun.js', 'inviterun.js', 'ownerkey.js', 'judgemain.js', 'github-oauth.json']) fs.copyFileSync(path.join(HERE, f), path.join(stage, f));
  fs.cpSync(path.join(HERE, 'pages'), path.join(stage, 'pages'), { recursive: true });
  fs.writeFileSync(path.join(stage, 'package.json'), JSON.stringify({ name: `${name}-desktop`, productName: display, version, main: 'main.js' }, null, 2));

  const [built] = await packager({
    dir: stage, out: pack, name: display, platform: 'darwin', arch: process.arch, electronVersion, asar: true,
    appBundleId: `local.${name}.desktop`, appVersion: version, overwrite: true, prune: false, quiet: true,
    osxSign: false,
    // the Mac icon: build/icon.icns, made from build/icon-1024.png (CLAUDE.md says how)
    icon: path.join(HERE, 'build', 'icon.icns'),
    // LSUIElement: macOS never registers the app as a Dock app at launch; main.js turns the Dock icon on for a person's launch
    extendInfo: { LSUIElement: true },
    // the packager's Electron download goes where `npm ci`'s electron install step puts its own (electron_config_cache)
    ...(process.env.electron_config_cache ? { download: { cacheRoot: process.env.electron_config_cache } } : {}),
  });
  const app = path.join(built, `${display}.app`);
  const exe = path.join(app, 'Contents', 'MacOS', display);

  fs.writeFileSync(path.join(app, 'Contents', 'Resources', 'build-info.json'),
    JSON.stringify({ name, displayName: display, version, repo: REPO, commit }, null, 2) + '\n');

  await flipFuses(exe, {
    version: FuseVersion.V1,
    resetAdHocDarwinSignature: true,
    [FuseV1Options.RunAsNode]: false,
    [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
    [FuseV1Options.EnableNodeCliInspectArguments]: false,
    [FuseV1Options.OnlyLoadAppFromAsar]: true,
    [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  });

  const sign = ['--force', '--deep', '--sign', '-'];
  if (HARDENED) sign.push('--options', 'runtime', '--entitlements', path.join(HERE, 'entitlements.plist'));
  execFileSync('codesign', [...sign, app], { stdio: 'inherit' });
  execFileSync('codesign', ['--verify', '--deep', '--strict', app], { stdio: 'inherit' });

  fs.renameSync(app, path.join(OUT, `${display}.app`));
  fs.rmSync(stage, { recursive: true, force: true });
  fs.rmSync(pack, { recursive: true, force: true });
  console.log(`built ${path.join(OUT, `${display}.app`)} (electron ${electronVersion}, commit ${commit.slice(0, 7)})`);
}

main().catch((e) => { console.error(e); process.exit(1); });
