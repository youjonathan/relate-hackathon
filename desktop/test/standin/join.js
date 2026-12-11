'use strict';
// A stand-in for `python -m gatekeeper.join --events`: prints a scripted event sequence chosen by RELATE_STANDIN_JOIN
// (ready | request | fail | slow | garbage | split | offer | release) and appends its arguments and working folder as one JSON line to
// RELATE_STANDIN_JOIN_LOG when that is set. `slow` waits for SIGINT and exits 130 on it.
const fs = require('node:fs');

const mode = process.env.RELATE_STANDIN_JOIN || 'ready';
if (process.env.RELATE_STANDIN_JOIN_LOG) {
  fs.appendFileSync(process.env.RELATE_STANDIN_JOIN_LOG,
    JSON.stringify({ argv: process.argv.slice(2), cwd: process.cwd(), env: { PYTHONPATH: process.env.PYTHONPATH, DO_NOT_TRACK: process.env.DO_NOT_TRACK } }) + '\n');
}
const out = (o) => process.stdout.write(`${typeof o === 'string' ? o : JSON.stringify(o)}\n`);
const keyId = { event: 'key_id', key_id: 'abcd1234efgh5678', grouped: 'abcd 1234 efgh 5678', copy: 'jonathan-opencode',
  home: '/h/no-project', shared: '/h/no-project/shared', github: null, person: null };

if (mode === 'ready') {
  out({ event: 'say', text: 'Made the copy.' }); out(keyId); out({ event: 'waiting' }); out({ event: 'admitted' });
  out({ event: 'ready', copy_dir: '/h/no-project/copy', up_pid: 4242, project: null });
} else if (mode === 'offer') {
  // a join in a project: with no --answer it offers the plugin and the standing sentences (CLAUDE.md, AGENTS.md) before `ready`;
  // with --answer it says what it wrote for each yes (a `wrote` event) and goes ready with no offer
  out(keyId); out({ event: 'waiting' }); out({ event: 'admitted' });
  const answers = {};
  process.argv.forEach((a, i) => { if (a === '--answer') { const [k, v] = String(process.argv[i + 1]).split('='); answers[k] = v; } });
  if (!process.argv.includes('--answer')) {
    out({ event: 'offer', key: 'opencode', kind: 'opencode', text: 'Add the OpenCode plugin to this project? It writes the file /p/clipboard/.opencode/plugins/relate.ts in the project\'s main folder; you commit it yourself.',
      why: 'OpenCode was found on this laptop.', file: '/p/clipboard/.opencode/plugins/relate.ts' });
    out({ event: 'offer', key: 'sentences', kind: 'sentences', text: 'Add these sentences to /p/clipboard/CLAUDE.md?', file: '/p/clipboard/CLAUDE.md',
      sentences: ['Ask the person before you change a shared file.', 'Say what you did in one line.'] });
    out({ event: 'offer', key: 'sentences_agents', kind: 'sentences', text: 'Add these sentences to /p/clipboard/AGENTS.md? This applies only if the OpenCode plugin is written too.',
      file: '/p/clipboard/AGENTS.md', sentences: ['Ask the person before you change a shared file.', 'Say what you did in one line.'] });
  } else {
    if (answers.opencode === 'yes') out({ event: 'wrote', text: 'Wrote the OpenCode plugin to /p/clipboard/.opencode/plugins/relate.ts. Commit that file.', files: ['/p/clipboard/.opencode/plugins/relate.ts'] });
    if (answers.sentences === 'yes') out({ event: 'wrote', text: 'Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.', files: ['/p/clipboard/CLAUDE.md'] });
    if (answers.sentences_agents === 'yes' && answers.opencode === 'yes') out({ event: 'wrote', text: 'Added the sentences to /p/clipboard/AGENTS.md. Commit that file.', files: ['/p/clipboard/AGENTS.md'] });
  }
  out({ event: 'ready', copy_dir: '/h/clipboard/copy', up_pid: 4242, project: '/p/clipboard' });
} else if (mode === 'release') {
  // the team is on another release: nothing made, one `release` event, exit 3 (RELATE_STANDIN_RELEASE_TEAM names it)
  const team = process.env.RELATE_STANDIN_RELEASE_TEAM || 'v1.2.0';
  out({ event: 'release', team, have: 'v1.0.0', words: `Your team is on ${team}: Update` });
  process.exitCode = 3;
} else if (mode === 'request') {
  out(keyId); out({ event: 'requested' });
} else if (mode === 'fail') {
  out(keyId); out({ event: 'error', text: 'The owner did not answer in time.', stopped_waiting: true });
  process.exitCode = 1;
} else if (mode === 'garbage') {
  out('Traceback (most recent call last):'); out('{"event": "mystery", "x": 1}'); out('[1, 2]'); out('{not json'); out({ event: 'say', text: 'still here' });
  out({ event: 'requested' });
} else if (mode === 'split') {
  // one event written in two pieces, then two events in one write
  const line = JSON.stringify({ event: 'say', text: 'in two pieces' }) + '\n';
  const last = JSON.stringify({ event: 'requested' }) + '\n';
  process.stdout.write(line.slice(0, 9));
  setTimeout(() => {
    process.stdout.write(line.slice(9) + JSON.stringify({ event: 'say', text: 'second' }) + '\n' + last.slice(0, 12));
    setTimeout(() => process.stdout.write(last.slice(12)), 30);
  }, 30);
} else if (mode === 'slow') {
  out(keyId); out({ event: 'waiting' });
  process.on('SIGINT', () => { out({ event: 'say', text: 'stopped by Ctrl-C' }); process.exit(130); });
  setInterval(() => {}, 1000);
} else if (mode === 'stubborn') {   // ignores SIGINT, so the runner has to follow with SIGTERM
  out(keyId); out({ event: 'waiting' });
  process.on('SIGINT', () => {});
  setInterval(() => {}, 1000);
}
