'use strict';
// A stand-in GitHub for the hidden self-test: `node github.js PORT` serves the device flow on
// 127.0.0.1:PORT (github.com's two paths and api.github.com's two, on one port). The first token request
// answers authorization_pending, the next one gives a token. It logs method, path and the key's title
// (never a token) to stdout, and keeps the registered keys at GET /_keys. GET /user answers the login in the
// environment variable RELATE_STANDIN_GITHUB_LOGIN when it is set (the stand-in's built-in default login).
const http = require('node:http');
const port = Number(process.argv[2]);
let polls = 0;
const keys = [];
http.createServer((req, res) => {
  let body = '';
  req.on('data', (c) => { body += c; });
  req.on('end', () => {
    const send = (status, json) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)); };
    const note = (extra = '') => process.stdout.write(`${req.method} ${req.url} accept=${req.headers.accept} ua=${req.headers['user-agent']} ${extra}\n`);
    if (req.method === 'POST' && req.url === '/login/device/code') { note(body); return send(200, { device_code: 'DEVICE', user_code: 'ABCD-1234', verification_uri: `http://127.0.0.1:${port}/login/device`, expires_in: 900, interval: 1 }); }
    if (req.method === 'POST' && req.url === '/login/oauth/access_token') {
      polls += 1; note(`poll ${polls}`);
      return send(200, polls < 2 ? { error: 'authorization_pending' } : { access_token: 'standin-token', token_type: 'bearer', scope: 'write:ssh_signing_key' });
    }
    if (req.method === 'GET' && req.url === '/user') { note(`auth=${req.headers.authorization ? 'bearer' : 'none'}`); return send(200, { login: process.env.RELATE_STANDIN_GITHUB_LOGIN || 'maya-gh', id: 4242 }); }
    if (req.method === 'POST' && req.url === '/user/ssh_signing_keys') { const k = JSON.parse(body); keys.push(k); note(`title=${k.title}`); return send(201, { id: keys.length, title: k.title, key: k.key }); }
    if (req.method === 'GET' && req.url === '/_keys') return send(200, keys);
    note('unknown'); send(404, { message: 'not found' });
  });
}).listen(port, '127.0.0.1');
