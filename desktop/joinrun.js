'use strict';
// Runs the repo's `join` for the app and keeps its state (desktop/README.md, "Joining in the app").
// joinArgs(opts) -> string[]: the arguments after the python program, starting ['-u', '-m', 'gatekeeper.join', code, '--events'],
//   then '--no-project' when opts.project is null, '--home', opts.home when given, '--github', g when opts.github, '--person', p when opts.person,
//   '--request-only' when opts.requestOnly, '--wait-seconds', String(n) when opts.waitSeconds.
//   opts: { code, github = null, person = null, project = null (absolute folder), home = null (absolute), requestOnly = false, waitSeconds = null }
// createJoinRunner({ spawn, python, repo, env, onChange }) -> { start(opts) -> Promise<void>, stop() -> Promise<void>, state() }
//   state(): { phase: 'idle'|'starting'|'waiting'|'requested'|'ready'|'failed'|'stopped', keyId, grouped, copy, home, shared,
//              admitted (true once the owner's slips are installed; `up` may still be starting), copyDir, upPid,
//              lines (the last 50 "say" texts), error, stoppedWaiting, pid }
function joinArgs(opts) { throw new Error('join runner: not built yet'); }
function createJoinRunner(deps) { throw new Error('join runner: not built yet'); }
module.exports = { joinArgs, createJoinRunner };
