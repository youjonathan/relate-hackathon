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
2. Python 3.12. A Python 3.11, 3.12 or 3.13 already there (`py`, Python's own per-user folder, or `python` on the PATH) is used. Otherwise it downloads python.org's Python 3.12.10 64-bit installer into the temp folder, checks its SHA256 against the value pinned in `install.ps1`, runs it quietly for this user only (`/quiet InstallAllUsers=0 InstallLauncherAllUsers=0 AssociateFiles=0 Shortcuts=0 PrependPath=0 Include_launcher=1 Include_test=0`: no administrator prompt, the `py` launcher for this user only, no file associations or shortcuts, nothing on the PATH; it writes only into `%LOCALAPPDATA%\Programs\Python` and the per-user entries Python's installer keeps (its uninstall entry); the option names are from "Installing Without UI" in docs.python.org/3.12/using/windows.html) and deletes the installer.
3. git. The one on the PATH is used. If there is none it stops and names Git for Windows (https://git-scm.com/download/win; Claude Code needs it too). It does not install git.
4. The project. Clones the repository into `RELATE_DIR`, or fast-forwards an existing clone of it.
5. `setup.cmd`, which runs `src/gatekeeper/setupkit.py`: makes `.venv` with that Python, installs `requirements.txt` into it, and downloads the `relate` program as `.tools\relate.exe`, checked against the release's `SHA256SUMS` (a mismatch or a failed download leaves no program). Both folders are inside the clone.
6. The Windows app. Not built yet: this step only says so.

Today only `setup.cmd` (the way `install.ps1` runs it) works on Windows. `try.cmd`, `start.cmd`, `join.cmd` and `all-nighter.cmd` are in place for the next slice, which makes the programs behind them run on Windows; until then they stop with a Python error, so `install.ps1` does not send anyone to them. Each is the Windows twin of the shell script of the same name and, like it, does not check `.venv` first.

## What is built and what is not yet

Built and tested on GitHub's Windows machine: `install.ps1` (see below for which paths), `setup.cmd`, `setupkit.py`, `oscompat.py` (locks, `replace`, paths, named pipes, job objects), `secretstore.py` (the key store; tests use `RELATE_SECRETSTORE=standin:<path>`), and the unsigned installer build of the desktop app (`desktop/build-win.js`, named from `src/gatekeeper/name.py`). The other `.cmd` wrappers are not run by CI.

Not Windows-ready yet: the app step of `install.ps1`, the hooks, `up`, the overnight runner, and so the `.cmd` wrappers that start them. The Mac and Linux keep the shell scripts (`setup`, `install.sh`, `try`, ...) exactly as they were.

## What the Windows job runs of `install.ps1`

Exercised: the whole script run from the checkout (all steps but the last, which only prints a line); the step list in Windows PowerShell 5.1 and through `iex`; and, in a second job on a clean machine, the Python download path (download, SHA256 check, quiet per-user install, then `py` and `python.exe` run) and a real `git clone` into a fresh `RELATE_DIR` at the PR's commit.

Not exercised: a person's own machine with an older or different Python than the runner's, an existing clone being updated by `git fetch`, a missing git, the failure messages (bad checksum, no internet), and an ARM computer.

Test-only environment variable: `RELATE_TEST_NO_PYTHON=1` makes step 2 act as if no Python were installed, so the download path runs even where Python is present.
