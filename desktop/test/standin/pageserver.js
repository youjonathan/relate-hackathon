'use strict';
// A stand-in page server for the hidden Confirm-window self-test: `node pageserver.js PORT STATEMENT_FILE` serves, on
// 127.0.0.1:PORT, the GitHub form of the challenge route for draft d1, the sign route (it only logs the request; the
// self-test answers Cancel, so it is never reached) a small /api/graph and /api/connection (how the laptops are connected). It checks the Origin of every write like the real one.
const fs = require('node:fs');
const http = require('node:http');
const port = Number(process.argv[2]);
const statement = fs.readFileSync(process.argv[3], 'utf8').trim();
const person = JSON.parse(statement).person;
const server = http.createServer((req, res) => {
  req.resume();
  req.on('end', () => {
    const send = (status, json) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)); };
    process.stdout.write(`${req.method} ${req.url} origin=${req.headers.origin || '-'}\n`);
    if (req.method !== 'GET' && req.headers.origin !== `http://localhost:${port}`) return send(403, { ok: false, reason: 'a write needs the page’s own Origin' });
    if (req.url === '/api/graph') return send(200, { items: [{ id: 'event-2026', kind: 'Event', name: 'Relate hackathon' }] });
    if (req.url === '/api/connection') return send(200, { how: 'git', where: 'jonathan-gh/team-project', words: 'Through your repo on GitHub (jonathan-gh/team-project)', laptops: [{ copy: 'jonathan-laptop', last_swap: '2026-12-10T20:15:00Z' }, { copy: 'emma-laptop', last_swap: null }] });
    if (req.url === '/api/drafts/d1/challenge') return send(200, { ok: true, id: 'd1', statement, person, form: 'github', github: 'jonathan-gh', github_key_fingerprint: 'aaaa bbbb cccc dddd' });
    if (req.url === '/api/drafts/d1/sign') return send(200, { ok: true, outcome: 'accepted' });
    send(404, { ok: false, reason: 'not found' });
  });
}).listen(port, '127.0.0.1');
