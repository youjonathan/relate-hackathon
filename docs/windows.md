# All-Nighter on Windows

Windows is built and tested by GitHub's Windows machines; no person has clicked through it on a real Windows computer yet.

## Install

Open PowerShell (Windows 10 or newer, 64-bit; on an ARM computer the 64-bit Intel build runs under Windows' own emulation) and paste one line:

```
irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex
```

No administrator rights and no winget or Microsoft Store. It is safe to paste again: each step skips what is already done. `RELATE_DIR` (default `$HOME\All-Nighter`), `RELATE_REPO_URL` and `RELATE_REF` change where it goes and what it gets. From a clone: `.\install.ps1 [-Dry] [-StopAfter N]`; run from inside a clone with `RELATE_DIR` unset, it uses that clone as it is.

## What each step does and writes

1. Checks this is 64-bit Windows 10 or newer. Writes nothing.
2. Python 3.12. A Python 3.11, 3.12 or 3.13 already there (`py`, Python's own per-user folder, or `python` on the PATH) is used. Otherwise it downloads python.org's Python 3.12.10 64-bit installer into the temp folder, checks its SHA256 against the value pinned in `install.ps1`, runs it quietly for this user only (`/quiet InstallAllUsers=0 InstallLauncherAllUsers=0 AssociateFiles=0 Shortcuts=0 PrependPath=0 Include_launcher=0 Include_test=0`: no administrator prompt, no `py` launcher, no file associations, no shortcuts, nothing added to the PATH; the option names are from "Installing Without UI" in docs.python.org/3.12/using/windows.html). The install writes only `%LOCALAPPDATA%\Programs\Python\Python312` and the per-user registry entries Python's installer keeps under HKEY_CURRENT_USER (its `Software\Python\PythonCore\3.12` entry and its uninstall entry). `install.ps1` then runs that `python.exe` by its full path, so it needs neither the `py` launcher nor the PATH. It and deletes the installer.
3. git. The one on the PATH is used. If there is none it stops and names Git for Windows (https://git-scm.com/download/win; Claude Code needs it too). It does not install git.
4. The project. Clones the repository into `RELATE_DIR`, or fast-forwards an existing clone of it.
5. `setup.cmd`, which runs `src/gatekeeper/setupkit.py`: makes `.venv` with that Python, installs `requirements.txt` into it, and downloads the `relate` program as `.tools\relate.exe`, checked against the release's `SHA256SUMS` (a mismatch or a failed download leaves no program). Both folders are inside the clone.
6. The Windows app. Downloads the release's `All-Nighter-Setup.exe` and its `.sha256`, checks the file against the checksum (a mismatch deletes it, unrun), and runs the installer for this user only. A release with no Windows installer, or no release at all, is one line and not a failure.

`try.cmd`, `start.cmd`, `join.cmd` and `all-nighter.cmd` are the Windows twins of the shell scripts of the same name. `all-nighter.cmd` starts the overnight runner, which refuses on Windows (see below).

In a team of Mac and Windows computers, the owner's invite line shows the owner's own system's form; a teammate on the other system types their own folder's `join` (Mac) or `join.cmd` (Windows) followed by the code, and pasting just the code into the app works on both.

## The unsigned installer

The app installer built from the release is not signed: Windows shows "Windows protected your PC". Choose "More info", then "Run anyway". A signing certificate is not part of this.

## What is built and what is not yet

Windows-ready (built, and run by GitHub's Windows machine): `install.ps1` and `setup.cmd`; `oscompat.py` (locks, `replace`, paths, named pipes, job objects); `secretstore.py` (the key store; tests use `RELATE_SECRETSTORE=standin:<path>`); the hooks for Claude Code; `up` (the always-on loop) over a named pipe; start and join; Talk; the GitHub permission, kept in Windows' Credential Manager; and the desktop app, built as an unsigned installer from the release (`desktop/build-win.js`, named from `src/gatekeeper/name.py`) with its own node tests. Talk works with `claude.exe` (the native installer) and with the npm `claude.cmd`: the code runs node on the script the shim names, so Talk's limits arrive intact, and it refuses a shim it cannot read. Claude Code hooks run from the same committed `.relate-hook` under Git Bash, which Claude Code on Windows uses for hooks. The GitHub permission is in Credential Manager; the owner key is the same passphrase-protected file as on the Mac. `up` uses a named pipe only the user can open.

Not on Windows: the overnight runner refuses there with the line "The overnight runner runs on the Mac laptops for now; on Windows, All-Nighter works by day and in Talk." (the app's overnight button gives the same line), so Mac laptops run the nights. Codex hooks on Windows are not tested; Codex's own Windows hook support decides.

The Mac and Linux keep the shell scripts (`setup`, `install.sh`, `try`, ...) exactly as they were.

## How the Windows job runs

`.github/workflows/windows.yml` runs on a push to `main`, on a push to a `build/windows-*` branch, on a pull request only when it touches a platform path (`oscompat.py`, `secretstore.py`, `setupkit.py`, any file with `win` in its name, `install.ps1`, `*.cmd`, `desktop/`, the workflow, `tests/conftest.py`, `tests/test_win_*.py`, `tests/windows_suite.txt`, `checks/crossplatform_records.py`), once a day, and by hand (`workflow_dispatch`). A newer run on the same branch cancels the older one.

After `install.ps1` it runs every test file listed in `tests/windows_suite.txt` (the one list; one path per line, `#` comments) with `tests/conftest.py` loaded, then `npm ci` once, the desktop app's `node --test`, and the installer build.

## One Linux copy and one Windows copy

`checks/crossplatform_records.py` is the check that a Windows copy and a POSIX copy exchange signed records through a shared folder and end the same. The Linux job (`ubuntu-latest`) stands for the Mac: the Mac and Linux share every POSIX code path, and a macOS runner costs ten times the minutes. The Linux copy signs records (code areas whose paths come from files in subfolders), the Windows job replays them, signs its own, and replays both into a fresh copy; the Linux job replays both too. Each prints one `DIGEST` line of the resulting graph; the last job fails if the two lines differ, and any recorded path with a backslash stops the replay. `tests/test_crossplatform_records.py` runs the same script twice on one machine, so it also runs on Modal and in the Windows suite. This has run only on GitHub's machines and Modal, never on a Mac laptop with a Windows laptop.

## What the Windows job runs of `install.ps1`

Step 2 waits for Python's installer holding the process handle (so Windows always gives an exit code); if the installer still stops with a nonzero code, or gives no code and `python.exe` is missing, it runs once more with `/log` and keeps that log (`python-install.log` in the temp folder), and a second failure stops with the code and the log's path. The stand-in test covers exit 0, failure then success, and failure twice; the real `$null` exit code cannot be forced, so only the `python-download` job's real installer run shows the handle fix.

Exercised: the whole script run from the checkout (all steps but the last, which only prints a line); the step list in Windows PowerShell 5.1 and through `iex`; and, in a second job on a clean machine, the whole script with `RELATE_TEST_NO_PYTHON=1` and every PATH folder that holds `py.exe` removed: the Python download (SHA256 check, quiet per-user install), a real `git clone` into a fresh `RELATE_DIR` at the PR's commit, and `setup.cmd` run with the downloaded `python.exe` (found on the PATH, no `py` launcher reachable). The job then checks that `.venv` was made by that Python and that `.venv` and `.tools\relate.exe` exist.

Not exercised: a person's own machine with an older or different Python than the runner's, an existing clone being updated by `git fetch`, a missing git, the failure messages (bad checksum, no internet), and an ARM computer.

Test-only environment variable: `RELATE_TEST_NO_PYTHON=1` makes step 2 act as if no Python were installed, so the download path runs even where Python is present.

Test-only environment variable: `RELATE_TEST_PYTHON_INSTALLER=<path>` makes step 2 run that program instead of the downloaded installer (no download, no checksum). `tests/ps/test-install-python.ps1` uses it with stand-in installers to check the retry.

## Notes for agents (from CLAUDE.md)

- Windows (`docs/windows.md`): `install.ps1` (the one PowerShell line, also run as a file from a clone), the `.cmd` wrappers (`setup.cmd`, `try.cmd`, `start.cmd`, `join.cmd`, `all-nighter.cmd`), `src/gatekeeper/setupkit.py` (`setup`'s work in Python, standard library only; the Mac keeps the shell `setup`), `src/gatekeeper/oscompat.py` (the platform functions: on POSIX the very same system calls as before) and `src/gatekeeper/secretstore.py` (the key store; tests use `RELATE_SECRETSTORE=standin:<path>`, never the real Keychain). They are tested by `.github/workflows/windows.yml` on GitHub's Windows machine: it runs on a push to `main` or a `build/windows-*` branch, on a pull request only when it touches a platform path (the workflow's `paths` list), daily, and by hand. Its test list is the one file `tests/windows_suite.txt` (one path per line; `tests/conftest.py` loads on Windows), followed by the desktop app's `node --test` and the installer build. `checks/crossplatform_records.py` (also run by `tests/test_crossplatform_records.py`) has a Linux copy (which stands for the Mac) and a Windows copy exchange signed records, each replay both, and the job fails if the two digest lines differ or a recorded path has a backslash. `checks/modal_tests.py` runs every `tests/test_*.py`, so the suite also runs on Modal. Windows-only tests skip elsewhere. `RELATE_TEST_NO_PYTHON=1` is a test-only switch of `install.ps1` that makes it act as if no Python were installed. `RELATE_TEST_PYTHON_INSTALLER=<path>` is a test-only switch that makes its Python step run that program (a stand-in from `tests/ps/`) instead of the downloaded installer. The key store has a command line, `python -m gatekeeper.secretstore get|put|delete github` (the value only on stdin for `put` and stdout for `get`, never an argument; exit 0 ok, 1 for a `get` with nothing stored, 2 when the system store is unavailable), which is how the desktop app (`desktop/keepwin.js`) keeps GitHub's permission on Windows; `RELATE_SECRETSTORE=standin:<path>` points it at a plain file for tests. The desktop tests' stand-in store (`desktop/test/standin/secretstore.js`) honours `RELATE_STANDIN_STORE_DOWN=1`: it then prints "the key store is not available" and exits 2, so a test can see the app's answer to a store that cannot be reached (a read says none, a save stops with a plain line).
