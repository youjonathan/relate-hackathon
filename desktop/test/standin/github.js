'use strict';
// A stand-in GitHub for the hidden self-test: `node github.js PORT` serves the device flow on
// 127.0.0.1:PORT (github.com's two paths and api.github.com's two, on one port). The first token request
// answers authorization_pending, the next one gives a token. It logs method, path and the key's title
// (never a token) to stdout, and keeps the registered keys at GET /_keys. GET /user answers the login in the
// environment variable RELATE_STANDIN_GITHUB_LOGIN when it is set (it wins over STANDIN_GITHUB_LOGIN).
// Optional variables (none set: exactly as above): STANDIN_GITHUB_SCOPE (the scope the token answer names; default: what
// the device-code request asked for, comma-separated as GitHub writes it), STANDIN_GITHUB_TOKEN (default standin-token),
// STANDIN_GITHUB_LOGIN and STANDIN_GITHUB_ID (default jonathan-gh and 4242), STANDIN_GITHUB_EXPIRING=1 (the token answer adds
// expires_in, refresh_token and refresh_token_expires_in). GET /_scopes answers the scope of each device-code request, GET /_repos the repos made by POST /user/repos (a name used twice answers 422). GET /_count answers {requests: N}: the requests so far other
// than the /_ ones, so a test can prove a step made no GitHub request. GET /_pid answers {pid}: the stand-in's own process id.
const http = require('node:http');
const port = Number(process.argv[2]);
const env = process.env;
const login = env.STANDIN_GITHUB_LOGIN || 'jonathan-gh';
const userId = env.STANDIN_GITHUB_ID ? Number(env.STANDIN_GITHUB_ID) : 4242;
let polls = 0;
let requests = 0;
let asked = 'write:ssh_signing_key';   // what the last device-code request asked for
const keys = [];
const scopes = [];   // the scope of each device-code request, in order (GET /_scopes)
const repos = [];    // each repo made by POST /user/repos, as sent (GET /_repos)
http.createServer((req, res) => {
  let body = '';
  req.on('data', (c) => { body += c; });
  req.on('end', () => {
    const send = (status, json) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)); };
    const note = (extra = '') => process.stdout.write(`${req.method} ${req.url} accept=${req.headers.accept} ua=${req.headers['user-agent']} ${extra}\n`);
    if (!req.url.startsWith('/_')) requests += 1;
    if (req.method === 'POST' && req.url === '/login/device/code') {
      note(body);
      asked = new URLSearchParams(body).get('scope') || asked;
      scopes.push(new URLSearchParams(body).get('scope') || '');
      return send(200, { device_code: 'DEVICE', user_code: 'ABCD-1234', verification_uri: `http://127.0.0.1:${port}/login/device`, expires_in: 900, interval: 1 });
    }
    if (req.method === 'POST' && req.url === '/login/oauth/access_token') {
      polls += 1; note(`poll ${polls}`);
      if (polls < 2) return send(200, { error: 'authorization_pending' });
      const answer = { access_token: env.STANDIN_GITHUB_TOKEN || 'standin-token', token_type: 'bearer', scope: env.STANDIN_GITHUB_SCOPE || asked.split(/[\s,]+/).filter(Boolean).join(',') };
      if (env.STANDIN_GITHUB_EXPIRING === '1') Object.assign(answer, { expires_in: 28800, refresh_token: 'ghr_standinrefreshtoken', refresh_token_expires_in: 15897600 });
      return send(200, answer);
    }
    if (req.method === 'GET' && req.url === '/user') { note(`auth=${req.headers.authorization ? 'bearer' : 'none'}`); return send(200, { login: env.RELATE_STANDIN_GITHUB_LOGIN || login, id: userId }); }
    if (req.method === 'POST' && req.url === '/user/ssh_signing_keys') { const k = JSON.parse(body); keys.push(k); note(`title=${k.title}`); return send(201, { id: keys.length, title: k.title, key: k.key }); }
    if (req.method === 'POST' && req.url === '/user/repos') {
      const r = JSON.parse(body); note(`repo=${r.name} private=${r.private}`);
      if (repos.some((x) => x.name === r.name)) return send(422, { message: 'Repository creation failed.', errors: [{ resource: 'Repository', code: 'custom', field: 'name', message: 'name already exists on this account' }] });
      repos.push(r); const full = `${login}/${r.name}`;
      return send(201, { full_name: full, private: r.private, clone_url: `https://github.com/${full}.git`, ssh_url: `git@github.com:${full}.git`, html_url: `https://github.com/${full}` });
    }
    if (req.method === 'GET' && req.url === '/_scopes') return send(200, scopes);
    if (req.method === 'GET' && req.url === '/_repos') return send(200, repos);
    if (req.method === 'GET' && req.url === '/_keys') return send(200, keys);
    if (req.method === 'GET' && req.url === '/_pid') return send(200, { pid: process.pid });   // lets a test tell its own child from another one on the same port
    if (req.method === 'GET' && req.url === '/_count') return send(200, { requests });
    note('unknown'); send(404, { message: 'not found' });
  });
}).listen(port, '127.0.0.1');
