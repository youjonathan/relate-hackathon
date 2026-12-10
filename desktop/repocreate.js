'use strict';
// Makes one private repository on the person's GitHub account, only when she chooses it. Its own GitHub sign-in asks for
// `repo` and nothing else; the ordinary sign-in (github.js) never does. The access token is a local variable of
// `createTeamRepo`: it is never written to the Keychain, a file, a log, an environment, a page or an error message.
//
// How to call it (the setup screens call it when the person picks "make a team repo for me"):
//   const { createTeamRepo } = require('./repocreate.js');
//   const repo = await createTeamRepo({ name, description, onCode: ({ userCode, address }) => showOnPage(userCode, address),
//     fetch, base, api, clientId, sleep, isCancelled });
//   -> { fullName: 'jonathan/team-repo', cloneUrl, sshUrl, htmlUrl }
// `onCode` is called once with the code the person types on GitHub's own page, and the address of that page. `fetch`, `base`,
// `api`, `clientId`, `sleep`, `now` and `isCancelled` are passed in like github.js's functions (main.js has them; `github.addresses`
// gives `base` and `api`). Rejects `SignInError` with a code ('denied', 'taken', 'network', 'expired', 'cancelled', 'setup', 'github')
// and a plain message.
const github = require('./github.js');

const REPO_SCOPE = 'repo';

async function createTeamRepo({ name, description = '', onCode, fetch = globalThis.fetch, base = github.GITHUB, api = github.API, clientId,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)), now = Date.now, isCancelled = () => false }) {
  if (typeof name !== 'string' || !/^[A-Za-z0-9._-]{1,100}$/.test(name)) throw new github.SignInError('name', 'That repository name will not work. Use letters, numbers, dashes and dots.');
  const code = await github.requestDeviceCode({ fetch, base, clientId, scope: REPO_SCOPE });
  if (typeof onCode === 'function') onCode({ userCode: code.userCode, address: `${base}/login/device` });
  let token;
  try {
    token = await github.pollForToken({ fetch, base, clientId, code, sleep, now, isCancelled });
  } catch (e) {
    if (e && e.code === 'denied') throw new github.SignInError('denied', 'You chose Cancel on GitHub, so no repository was made.');
    if (e && e.code === 'expired') throw new github.SignInError('expired', 'The code ran out of time, so no repository was made. Try again.');
    throw e;
  }
  const { status, data } = await github.call(fetch, `${api}/user/repos`, { method: 'POST', token, json: { name, description: String(description).slice(0, 350), private: true } });
  if (status === 201 && data && typeof data.full_name === 'string') {
    return { fullName: data.full_name, cloneUrl: String(data.clone_url || ''), sshUrl: String(data.ssh_url || ''), htmlUrl: String(data.html_url || '') };
  }
  if (status === 422) throw new github.SignInError('taken', `You already have a repository called ${name} on GitHub. Pick another name.`);
  if (status === 401 || status === 403) throw new github.SignInError('github', `GitHub did not let All-Nighter make the repository (HTTP ${status}).`);
  throw new github.SignInError('github', `GitHub would not make the repository (HTTP ${status}). Try again in a minute.`);
}

module.exports = { createTeamRepo, REPO_SCOPE };
