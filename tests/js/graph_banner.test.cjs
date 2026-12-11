// The Graph's banner ("<name> made this change. Each AI hears it at its next step: ...") sits in the frame's top band and the
// drawing is kept clear of it (docs/bloom.md, "The area's size"): at the Graph's room for a 1440 x 900 window, with Talk's dock
// closed and open, no mark, label, tag or the card lies under the banner, and the content stays 8 px below it.
//   node --test tests/js/graph_banner.test.cjs
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const Bloom = require('../../src/gatekeeper/app/bloom.js');
const S = require('./bloom_shapes.cjs');

// The Graph's canvas (`.canvas`) in a 1440 x 900 window, from look.css and talk-dock.css:
//   width: 1440 window - 232 (`.sb`, the side bar) - 8 (`.main` right margin) - 2 (`.main` border) - 288 (`.props`, set by screen-graph.js) = 910
//   height: 900 window - 16 (`.main` margins, 8 + 8) - 2 (border) - 44 (`.tb`, the top bar) = 838
//   dock open: `body.td-open .scr{margin-right:420px}` takes 420 px of the width: 490
const CANVAS_H = 838;
const ROOMS = { 'dock closed': { w: 910, h: CANVAS_H }, 'dock open': { w: 910 - 420, h: CANVAS_H } };
// the banner (`.toast` in look.css): top and height read from look.css, centred, one line, at most the canvas width less 32; its width is the padding
// (12 + 12), border (1 + 1), dot (8), bar (64) and three 8 px gaps, plus the two texts
const fs = require('node:fs'), path = require('node:path');
const toastRule = /\.toast\{([^}]*)\}/.exec(fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'look.css'), 'utf8'));
const cssPx = (prop) => { const m = new RegExp('(?:^|;)' + prop + ':(\\d+)px').exec(toastRule && toastRule[1]); assert.ok(m, `look.css .toast has no ${prop} in px`); return Number(m[1]); };
const TOP = cssPx('top'), HEIGHT = cssPx('height'), FIXED_W = 24 + 2 + 8 + 64 + 3 * 8;
const BOLD = '600 13px Atkinson Hyperlegible Next', PLAIN = '400 13px Atkinson Hyperlegible Next';

function bannerBox(room) {
  const w = Math.min(room.w - 32, FIXED_W + S.measure('Jonathan made this change.', BOLD) + S.measure('Each AI hears it at its next step: 2 of 4 so far; 1 cannot hear', PLAIN));
  return { x: (room.w - w) / 2, y: TOP, w, h: HEIGHT, bottom: TOP + HEIGHT };
}

const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

// what the screen does: lay out at the room, then fit with the banner's box
function place(graph, room, banner) {
  const size = Bloom.areaSize(room);
  const L = S.layoutOf(Bloom, graph, size);
  const out = { size: { w: size.w, h: size.h }, scale: size.scale, content: L.content };
  const fit = Bloom.fitInRoom(out, room, banner);
  const r = fit.scale < 1 ? Math.round(fit.scale * 1000) / 1000 : 1;   // the screen sets the scale to three places
  const at = (b) => ({ x: fit.left + b.x * r, y: fit.top + b.y * r, w: b.w * r, h: b.h * r });
  const boxes = [['the card', L.card]];
  for (const m of L.marks) {
    boxes.push([`${m.name} (mark)`, S.markBox(m)]);
    if (m.label) boxes.push([`${m.name} (label)`, m.label]);
  }
  (L.furniture || []).forEach((f, i) => boxes.push([`tag ${i}`, f]));
  return { L, fit, r, boxes: boxes.map(([n, b]) => [n, at(b)]), content: at(L.content) };
}

const plans = [['example', S.fixtures()[0]], ['short', S.fixtures()[1]], ['generated s1-0', S.shapes(1)[0]], ['generated s2-1', S.shapes(2)[1]], ['sixteen helpers', S.awkward()[4]]];

for (const [name, graph] of plans) {
  for (const [roomName, room] of Object.entries(ROOMS)) {
    test(`${name}, ${roomName}: nothing drawn lies under the banner and the content is 8 px below it`, () => {
      const banner = bannerBox(room);
      const p = place(graph, room, banner);
      for (const [what, b] of p.boxes) assert.ok(!hit(banner, b), `the banner covers ${what} (box ${JSON.stringify(b)}, banner ${JSON.stringify(banner)})`);
      assert.ok(p.content.y >= banner.bottom + 8 - 0.01, `the content starts at ${p.content.y}, less than 8 px below the banner (${banner.bottom})`);
      const bare = place(graph, room, null).content;   // where it stands with no banner
      assert.ok(p.content.y + p.content.h <= Math.max(room.h - 56, bare.y + bare.h) + 0.01, 'the content runs into the bottom band');
    });
  }
}

test('with no banner the fit is the centred drawing, as before', () => {
  for (const [, graph] of plans) for (const room of Object.values(ROOMS)) {
    const size = Bloom.areaSize(room), L = S.layoutOf(Bloom, graph, size);
    const out = { size: { w: size.w, h: size.h }, scale: size.scale, content: L.content };
    const today = { left: Math.max(0, Math.round((room.w - size.w * size.scale) / 2)), top: Math.max(0, Math.round((room.h - size.h * size.scale) / 2)), scale: size.scale };
    assert.deepEqual(Bloom.fitInRoom(out, room, null), today);
  }
});

test('a banner the drawing already clears changes nothing', () => {
  const room = ROOMS['dock closed'], size = Bloom.areaSize(room), L = S.layoutOf(Bloom, S.fixtures()[0], size);
  const out = { size: { w: size.w, h: size.h }, scale: size.scale, content: L.content };
  assert.deepEqual(Bloom.fitInRoom(out, room, { bottom: 4 }), Bloom.fitInRoom(out, room, null));
});

test('a banner too tall to move below shrinks the drawing by the least, inside the bottom band', () => {
  const room = ROOMS['dock closed'], size = Bloom.areaSize(room), L = S.layoutOf(Bloom, S.fixtures()[0], size);
  const out = { size: { w: size.w, h: size.h }, scale: size.scale, content: L.content };
  const fit = Bloom.fitInRoom(out, room, { bottom: 300 });
  assert.ok(fit.scale < 1);
  const top = fit.top + L.content.y * fit.scale, bottom = fit.top + (L.content.y + L.content.h) * fit.scale;
  assert.ok(top >= 308 - 0.01, `content top ${top}`);
  assert.ok(bottom <= room.h - 56 + 0.01 && bottom > room.h - 56 - 3, `content bottom ${bottom}`);
});

test('question boxes above the content are kept clear of the banner too', () => {
  const room = ROOMS['dock closed'], size = Bloom.areaSize(room), L = S.layoutOf(Bloom, S.fixtures()[0], size);
  const out = { size: { w: size.w, h: size.h }, scale: size.scale, content: L.content, questions: { count: 1, overlaps: 0, box: { x: 100, y: 20, w: 100, h: 30 } } };
  const fit = Bloom.fitInRoom(out, room, { bottom: 44 }), r = Math.round(fit.scale * 1000) / 1000;
  assert.ok(fit.top + 20 * r >= 52 - 0.01, `the question boxes start at ${fit.top + 20 * r}`);
});
