# Releases

A release is a version of All-Nighter that has a name, a Mac app attached to it, and a place in the order of versions. Installers install a release, never whatever is newest on `main`.

## What a tag looks like
`vMAJOR.MINOR.PATCH`: `v1.0.0`, `v1.2.0`, `v1.10.3`. Numbers only, ordered as version numbers (`v1.10.0` is newer than `v1.9.0`). A name with a suffix (`v1.0.0-rc1`) or no `v` is not a release tag. `src/gatekeeper/release.py` has the rules for code: `TAG_RE`, `current(kit)`, `ref_of(kit)`, `newest_tag(remote_url)`, `compare(a, b)`, `words(ref)`.

A kit folder whose checkout has no release tag exactly at it is a development copy. It is named by its full commit id, and `words` says "a development copy (abc1234)". A kit at a release is named by the tag: "All-Nighter v1.2.0". An invite names the owner's kit by `ref_of`.

## How a release is made
1. The runner (not a person's hand) pushes a tag on a commit of `main`, for example `v1.2.0`.
2. `.github/workflows/release.yml` starts on a pushed tag matching `v*.*.*`. Its Mac job checks out the tag, runs `npm --prefix desktop ci` and `npm --prefix desktop run build` (Node 24.23.0, the version `install.sh` pins), zips `All-Nighter.app` with `ditto -c -k --keepParent`, and writes a SHA-256 file. It creates the GitHub release for the tag if there is none (`gh release create TAG --verify-tag`, with the workflow's own token) and attaches `All-Nighter-TAG-mac.zip` and `All-Nighter-TAG-mac.zip.sha256`.
3. The Windows job runs on every pushed tag. It builds the unsigned installer and attaches it as `All-Nighter-Setup.exe` with its checksum, waiting for the Mac job to make the release first.

## What installs which release
| Way in | Installs |
| --- | --- |
| The install line (`curl ... | bash`), no options | the newest release tag on the remote, detached. With no release tag, `main`, and one line says so (the line stops once a release exists) |
| `bash install.sh --release v1.2.0` (or `curl ... | bash -s -- --release v1.2.0`) | exactly that tag, detached, older or newer than what the folder has |
| `bash install.sh --release COMMIT` | exactly that commit, detached |
| `RELATE_REF=main bash install.sh` | that branch, tag or commit (`RELATE_REF` overrides the default) |
| `bash install.sh --update` | no download: the kit folder as it is, built and copied (below) |

A release the remote does not have stops with one line: `Stopped: the project has no release or version called 'v9.9.9'.` Run as a file from a normal checkout of the project (not a git worktree) with `RELATE_DIR` unset, `install.sh` uses that checkout: with no `--release` it is built as it is, with `--release REF` it first fetches the tags, stops with one plain line when the checkout has changes of the person's own, and runs `git checkout --detach REF`; the remaining steps run as usual. This is what the update line printed for a Terminal user does (`~/All-Nighter/install.sh --release vX`).

## The updater's contract: `install.sh --update`
The app's updater fetches the release into the kit folder and checks it out, then runs `bash <kit>/install.sh --update` (add `RELATE_APPS_DIR` to choose the apps folder). The script then:

- never clones, fetches or opens the app, and reads no terminal (its input is `/dev/null`);
- takes the kit folder from where `install.sh` is (or `RELATE_DIR`), and stops with one line if that is not the project's folder;
- runs five steps, each announced on stdout in this shape, one line per step (`N` from 1 to 5; the seconds are whole seconds since the start):

  ```
  Step N of 5 (S s so far): <what the step does>
  ```

  The steps are, in order: uv, Python 3.12 and `./setup`, Node, the build, the copy into the apps folder. The words after the colon can change; the shape and the five-step count do not;
- ends with exactly one line, the last on stdout, when everything worked:

  ```
  UPDATE DONE <ref> <app path>
  ```

  `<ref>` is the release tag exactly at the kit's checkout, else its full commit id; `<app path>` is the installed app (for example `/Applications/All-Nighter.app`). The line is printed once, and never on failure or with `--dry`.
- exit code 0 on success. On failure it prints one plain line on stderr starting `Stopped: ` (after whatever `npm` or `./setup` printed) and exits 1; there is no `UPDATE DONE` line. Running it again carries on from what is already done.
- takes no other option but `--dry` (`--update` with `--release`, `--join`, `--stop-after` or `RELATE_REF` set exits 1 with `Stopped: --update goes with no other option but --dry.`). `--dry` prints the five `Step N of 5` lines, does nothing, and prints no `UPDATE DONE`.

The app replaces its own running copy: `install.sh --update` swaps the app bundle in the apps folder while the app runs, and the app quits and opens the new copy after it reads `UPDATE DONE`.

## The team's release
An invite names the owner's release (`docs/join.md`, "Joining on another release"), and each laptop tells the team which release it runs, so a laptop that is behind knows.

- **The marker.** `start`, `join` and `up` (when it starts) write `release/<copy>.json` in the shared folder: `{"copy", "release", "at", "helper", "sig"}`. `release` is `release.ref_of()` of this kit; `at` is the time it was written; `sig` is the copy's helper key's signature over the canonical text of `copy`, `release` and `at` (`teamrelease.write_marker`). A marker that already names this release is left alone, so nothing new is pushed. While `up` runs it looks at its kit's commit about once a minute (`always_on.follow_kit`); when the kit is at another commit than `up` started at (`release.same`: a new tag on the same commit is no move) and the kit is ready (`always_on.kit_ready`: `.venv/bin/python` imports `gatekeeper.always_on` and `.venv/.requirements-sha256` is the sha256 of `requirements.txt`, as `setup` writes it; while an update has the kit half installed `up` keeps running and looks again) it writes the new marker, closes, and starts itself again with the same command line, so records waiting for the catch-up are taken in by the new code. When the start fails, `up` says so in one line and carries on, opening itself again on the code already loaded. In git mode the file travels with that copy's other files on its records branch.
- **Reading it.** `teamrelease.read_marker` takes a laptop's marker only when its signature checks against the key in that laptop's helper slip (the owner signed the slip; the reader's copy holds it); a marker whose `at` is older than the newest marker already taken from that laptop (kept per laptop in `release-seen.json` in the home, beside its copy folder) is ignored, so an old signed marker put back cannot roll the team back; a file that is not JSON, is over 4 KB, names another copy, or names a release that is not a tag or a 40-character commit id is ignored. Nothing else is ever passed to git or an installer.
- **The owner laptop.** An owner's home knows it by its own copy (`start.json`); a joiner's by the owner copy name in the code (`join.json` `owner_copy`). A home made from a code with no release has no owner copy, so no team release.
- **`python -m gatekeeper.desktop release HOME`** prints `{"team": "<ref>" or null, "have": "<ref>", "owner": bool, "behind": bool, "quiet": bool, "words": "Your team is on ...: Update" or ""}`: `owner` is true for the owner's own home (it has `start.json`); `behind` is team set, not the same release as `have`, and `owner` false (the owner's laptop is never behind); `words` is empty when not behind. Two names are the same release when their text is equal or both resolve to the same commit in the kit (`release.same`: `git rev-parse NAME^{commit}`, fetching a tag the kit does not know); a name that cannot be resolved is different. `join` compares the code's release with the kit's the same way.
- **Quiet.** `quiet` is true when no agent is mid-step on this laptop: none of the hook session files in the project's working folder or in any other worktree of the project (`git worktree list`; `hooks.session_files`, one per session, saved at every hook run, that is every tool call) changed in the last 10 minutes. A home with no project folder, or no session file, is quiet.
- **Records from a newer release wait.** See `docs/sync.md`, "A copy that is behind".

Tests: `tests/test_release.py`, `tests/test_install_sh.py`, `tests/test_team_release.py`, `tests/test_team_release_e2e.py`, `tests/test_team_release_waiting.py`.

## Notes for agents (from CLAUDE.md)

- `src/gatekeeper/release.py` release names (`docs/releases.md`): `TAG_RE` (`vMAJOR.MINOR.PATCH`), `current(kit)` (the release tag exactly at a checkout, else None), `ref_of(kit)` (that tag, else the full commit id: what an invite names), `newest_tag(remote_url)` (the highest tag by `git ls-remote --tags`, None when none or no answer), `compare(a, b)`, `words(ref)`, `is_ref(ref)` (a tag or a full commit id, the only names ever passed on); local git reads but for `newest_tag` (asks a remote) and `resolve` (fetches one release tag from `origin` when the kit lacks it); `.github/workflows/release.yml` builds and attaches the Mac app to each pushed `v*.*.*` tag. `src/gatekeeper/teamrelease.py` is the team's release: each laptop's signed marker `release/<copy>.json` (written by `start`, `join` and `up`; `up` looks at its kit's release about once a minute and, when it is another commit and the kit is ready (its `.venv` runs `gatekeeper` and matches `requirements.txt`), writes the new marker and starts itself again with the same command line; when the start fails it carries on with the code it has), `read_marker` (ignores a marker older than the newest taken from that laptop, kept in `release-seen.json` in the home), `release.same(a, b)` (two release names are one release when both resolve to the same commit), and `status(home)` behind `python -m gatekeeper.desktop release HOME` (`{team, have, owner, behind, quiet, words}`; the owner's own home is never behind; `quiet` is no hook run in any worktree of the project in the last 10 minutes). The desktop app updates itself to the team's release with `desktop/update.js` (fetches the tag, refuses a kit with changes of the person's own, runs `install.sh --update`), `desktop/follow.js` (when the app does it) and the page `desktop/pages/updating.html`; `install.sh --release REF` run from a normal kit checkout brings that checkout to REF first.
