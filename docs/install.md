# Install: `./setup`, then `./try`

From a fresh clone on a Mac or on Linux:

```
./setup
./try
```

`./setup` needs no sudo and installs nothing system-wide. It writes only inside the clone: two folders, `.venv/` and `.tools/`, both ignored by git. The one exception is the download cache of `pip` or `uv`, which lives in the user's home folder: `uv` keeps its packages in its cache folder (`uv cache dir` shows where; on this Mac it is `~/.cache/uv`), and `pip` in its default cache folder (`~/Library/Caches/pip` on macOS, `~/.cache/pip` on Linux). `./setup` never downloads a Python. It needs `curl`, and either `uv` or a Python 3.11, 3.12 or 3.13 (with its `venv` module; on Debian or Ubuntu that is `apt install python3-venv`).

## What `./setup` does, step by step
1. Works out the platform from `uname` and picks the `relate` 1.3.0 release file for it:

   | Machine | Release file |
   |---|---|
   | macOS arm64 | `relate-darwin-arm64` |
   | macOS x86_64 | `relate-darwin-amd64` |
   | Linux x86_64 | `relate-linux-amd64` |
   | Linux arm64 | `relate-linux-arm64` |

   Any other machine stops with one line saying so. Windows has a release file, but `./setup` is for macOS and Linux; Windows has its own install (`docs/windows.md`).
2. Makes `.venv`. With `uv` on the path it uses `uv venv --no-python-downloads` with a Python from 3.11 to 3.13 already on the machine; if there is none, it stops with one line saying so. Without `uv` it uses the first of `python3.12`, `python3.13`, `python3.11`, `python3` on the path that is 3.11 to 3.13 and runs `python -m venv`. If none is found it says what to install and stops.
3. Installs `requirements.txt` into `.venv` (every package pinned) with `uv pip install`, or with `pip` when there is no `uv`. Python wheels for `relate-db==1.3.0` exist for macOS arm64 and x86_64 and Linux x86_64 and arm64 (`cp39-abi3`, so any Python from 3.9 up), so nothing is compiled.
4. Downloads `SHA256SUMS` from the release. If `.tools/relate` is not already a file that matches, it deletes any `.tools/relate` there is, then downloads the `relate` file for this machine into `.tools/relate.part`.
5. Checks the file's SHA256 against the line for that file in `SHA256SUMS`. If they differ, it deletes the download and stops with one line (`setup stopped: the downloaded relate-... does not match SHA256SUMS (expected ..., got ...); the download and any older .tools/relate were deleted.`), so no program is left in `.tools/`. If they match, it makes the file executable and moves it to `.tools/relate`. A failed download also leaves no `.tools/relate`.
6. Prints how long it took and ends with `Run ./try`.

`DO_NOT_TRACK=1` is set for everything `./setup` runs. `./try` sets it too.

Running `./setup` again skips what is already there: `.venv` when it holds the packages in the current `requirements.txt` (recorded in `.venv/.requirements-sha256`), and `.tools/relate` when its SHA256 matches `SHA256SUMS`. The second run still downloads the small `SHA256SUMS` file. To start over, delete `.venv` and `.tools`.

## What it downloads, and from where
- Python packages from PyPI, the versions pinned in `requirements.txt`.
- `SHA256SUMS` and one `relate` file from `https://github.com/relatedb/relate/releases/download/v1.3.0/` (the release page is `https://github.com/relatedb/relate/releases/tag/v1.3.0`).

`SHA256SUMS` is fetched over HTTPS from the same release as the program. It catches a damaged or swapped download; it does not prove who published the release. The release's signature file (`SHA256SUMS.sig`) is not checked.

For tests, `RELATE_SETUP_RELEASE_URL` replaces the release address (a `file://` folder works), which is how `tests/test_setup_script.py` checks a wrong SHA256 and a second run with no network.

## Python versions
`./try` was run against `.venv` on Python 3.11.15, 3.12.8 and 3.13.2 on macOS arm64 and gave identical output; the container runs below use 3.12. Only `.venv` as made by `./setup` is exercised on each; the test suite was not run on each version.

## Platforms tested
Dates and runs are from `checks/fresh_clone.sh`, whose output is saved in `checks/output/fresh-clone-mac.txt` and `checks/output/fresh-clone-linux.txt`. Each run is a `git clone` of the committed branch into a new empty folder (or container), then `./setup`, a second `./setup`, then `./try`.

| Date | Machine | Python | First `./setup` | Second `./setup` | `./try` |
|---|---|---|---|---|---|
| 2026-12-03 (09:40) | macOS arm64 (Apple silicon), `uv` on the path; clone at commit `edfabf0` | 3.13.11 | 3 s | 1 s, nothing changed | exit 0; output identical to the main checkout's |
| 2026-12-03 (09:40) | Linux x86_64: `python:3.12-slim` container (emulated on the Apple silicon Mac), `git`, `curl`, `ca-certificates` added with `apt-get`, no `uv`; clone at commit `edfabf0` | 3.12.16 | 24 s | 1 s, nothing changed | exit 0; output identical |
| 2026-12-03 (09:40) | Linux arm64: the same image, arm64; clone at commit `edfabf0` | 3.12.16 | 16 s | 1 s, nothing changed | exit 0; output identical |

Also run by hand on 2026-11-28: a wrong SHA256 in a local copy of the release (stops with one line, no file left in `.tools/`), and `./try` on macOS arm64 under Python 3.12.8 and 3.13.2 (identical output). The test suite (`tests/test_setup_script.py`) repeats the wrong-SHA256 and second-run checks without a network, and checks that a wrong old `.tools/relate` plus a failed or mismatched download leaves no `.tools/relate`.

`checks/fresh_clone.sh` compares the answers. It runs `./try` once in the checkout it is started from, then, in each fresh clone, compares that clone's `./try` output with it. Each run prints the Python version it used and then either `IDENTICAL` or `FAILED: the answers differ` followed by the difference; a difference makes the script exit 1.

## Not tested
- Windows by `./setup` (a `relate` release file exists, but `./setup` does not handle it). The Windows install is `docs/windows.md`; no person has clicked through it on a real Windows computer.
- macOS x86_64 and Linux arm64 on real hardware. The macOS x86_64 file is in the release and listed in `./setup`, but was not run; Linux arm64 ran in an arm64 container on an Apple silicon Mac, not on a separate Linux machine.
- Linux distributions other than Debian (the `python:3.12-slim` image), and Linux machines whose `python3` is older than 3.11 with no `uv`.
- A run with no network after the first `./setup`: the second `./setup` fetches `SHA256SUMS` again.

## After `./setup`: `start`
`./setup` makes the kit's program; `start` makes it run for you and your project (`docs/start.md`). Run it in your project's folder, by the path of this repo's `start` script.

**What it needs beyond `./setup`.** Nothing to install. It uses the same `.venv` and `.tools/relate`, a terminal (it asks your name once, the owner key's passphrase, and "yes" to the key's fingerprint), `git` if your project is a git repo (it puts the hooks in each of the repo's working folders). On the GitHub way (`--github LOGIN`, signed in to the desktop app) there is no passkey and no browser. On the passkey way it also needs a browser on the same laptop with a passkey, which is a fingerprint reader, a device password or a security key; it opens the browser with the system's `open` (macOS) or `xdg-open`, and `--no-open` only prints the address.

**Where it writes.** Inside your project only what the hooks write, in each working folder of the repo: `.claude/settings.local.json` (the hooks themselves) and the folder `.claude/relate-hooks/` (their install record, `install.json`, a small note so that uninstalling can tell what was there before; and each helper session's state and lock files), plus lines for them in the repo's `.git/info/exclude`. On your yes it also writes, for you to commit, the files of the shared install (`docs/hooks.md`), `.opencode/plugins/relate.ts` when OpenCode is found in the project, and the standing sentences in your `CLAUDE.md` (and `AGENTS.md` where `docs/start.md` says); `join` offers the same on a second laptop. Everything else is in one home folder outside the project: by default `~/.local/share/relate-hackathon/<project folder name>-<8 hex of the project's path>/` (or the folder you give `--home`), holding the copy, the shared folder, the logs, `start.json` and `pageserver.json`. The owner key is at `~/.config/relate-hackathon/owner.key` with `owner.pub` beside it (or the path you give `--key`); it is made with a passphrase, and a key with no passphrase is refused. Details and the table of paths: `docs/start.md`.

**Tested on.**

| Date | Machine | Commit | What was run |
|---|---|---|---|
| 2026-12-03 | MacBook, Apple M5, 24 GB, macOS 26.6.2; the repo's `.venv` on Python 3.12.8; Chromium headless shell 1255 | `336724a` (the start command, the passkey panel, `tools/start-check/`, and the second review's fixes) | `/opt/miniconda3/bin/python tools/start-check/start_check.py`, once, every check passed (25 lines of `ok:`, exit 0); `.venv/bin/python -m pytest -m quick tests/test_start.py tests/test_passkey_state.py tests/test_screen_new.py` (1104 passed in 183.21 s); and `tests/test_start.py` alone three times in a row (32 passed each time, about 68 to 71 s) |

The check runs the real `start` under a pseudo-terminal in a temporary project (a git repo with a second working folder) and drives the real page in headless Chromium with its virtual authenticator: the passkey is made on the page, the fingerprint on the page and on the terminal is the same, "yes" admits it, the page turns to "Your passkey is admitted" by itself, a first version is signed in New change and shows on `/api/changes` signed by `jonathan`, a second `start` asks nothing and changes no byte of the slips, `start.json` or the two settings files, and `start --stop` stops the page server and `up` and nothing else. `tests/test_start.py` covers the command's other paths (a wrong passphrase, a "no" to the fingerprint, a key with no passphrase, a taken port, a restart) with a software passkey posted to the page server. Steps and what the check does not prove: `tools/start-check/README.md`.

**Not tested.**
- `start` on Linux, end to end (its pieces are Linux-neutral and `./setup` ran in Linux containers, but `start` itself was not run there).
- A real fingerprint reader, Touch ID, a security key or the system's own passkey prompt: the check uses Chromium's virtual authenticator, which answers at once. `tools/passkey-check/` is the check for a real device.
- Two laptops: `start` makes a one-person kit on one laptop, and joining a second laptop is done with `join` (`docs/join.md`) and has only been run with several copies on one Mac.
- A passphrase typed by a person, and a non-test browser (Safari, Chrome, Firefox) for the passkey.

## Installing a release on a Mac
The desktop app's one-line installer (`install.sh`, `docs/desktop.md`) installs the newest release tag (`vMAJOR.MINOR.PATCH`) on the remote, detached, and `--release REF` installs a given tag or commit. `./setup` and `./try` work on any checkout. Releases, their names and what installs which: `docs/releases.md`.

## Notes for agents (from CLAUDE.md)

Then `./try`. `./setup` makes `.venv` (with `uv`, or a Python 3.11 to 3.13 on the path; it never downloads a Python), installs `requirements.txt`, and downloads the `relate` 1.3.0 program for this machine (macOS arm64 or x86_64, Linux x86_64 or arm64) into `.tools/relate`, checking its SHA256 against the release's `SHA256SUMS`; a mismatch or a failed download leaves no `.tools/relate`. No sudo, nothing system-wide; running it twice changes nothing. Do not install the project in editable mode. Steps, platforms tested and not tested: `docs/install.md`; repeat the checks with `checks/fresh_clone.sh` (it downloads and uses Docker). In a git worktree whose `.venv` and `.tools` are links to the main checkout's, never run `./setup`.
