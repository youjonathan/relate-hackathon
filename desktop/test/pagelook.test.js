// The desktop pages share one stylesheet (pages/app.css) and the app's own font files; this pins that they ship together.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const PAGES = path.join(__dirname, '..', 'pages');
const APP = path.join(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
const CSS = fs.readFileSync(path.join(PAGES, 'app.css'), 'utf8');
const RESTYLED = ['none.html', 'setup.html', 'starting.html', 'pick.html', 'start-empty.html', 'signin.html', 'admit.html', 'join.html', 'notadmitted.html'];

test('the stylesheet reads only font files that sit beside it, and they are the app\'s own bytes', () => {
  const urls = [...CSS.matchAll(/url\("([^"]+)"\)/g)].map((m) => m[1]);
  assert.ok(urls.length >= 2);
  for (const u of urls) {
    assert.ok(/^fonts\/[a-z-]+\/[A-Za-z-]+\.woff2$/.test(u), u);
    assert.ok(fs.readFileSync(path.join(PAGES, u)).equals(fs.readFileSync(path.join(APP, u))), `${u} matches the app's copy`);
  }
  for (const d of ['atkinson-hyperlegible-next', 'pt-serif-caption']) assert.ok(fs.readdirSync(path.join(PAGES, 'fonts', d)).some((f) => /OFL|LICENSE/.test(f)), d);
  assert.ok(!/https?:|@import/.test(CSS));
});

test('the restyled pages link the stylesheet, allow only their own folder for styles and fonts, and load nothing remote', () => {
  for (const f of RESTYLED) {
    const html = fs.readFileSync(path.join(PAGES, f), 'utf8');
    assert.match(html, /<link rel="stylesheet" href="app.css">/, f);
    assert.match(html, /style-src 'self' 'unsafe-inline'; font-src 'self'/, f);
    assert.ok(!/(src|href)="https?:/.test(html), f);
    assert.ok(!/prefers-color-scheme/.test(html), `${f} is always dark`);
  }
});

test('the packaged app copies the pages folder, which holds the stylesheet and the fonts', () => {
  for (const f of ['build.js', 'build-win.js']) assert.match(fs.readFileSync(path.join(__dirname, '..', f), 'utf8'), /fs\.cpSync\(path\.join\(HERE, 'pages'\), path\.join\(stage, 'pages'\), \{ recursive: true \}\)/, f);
}
);
