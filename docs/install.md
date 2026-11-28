# Install: `./setup`, then `./try`

From a fresh clone on a Mac or on Linux:

```
./setup
./try
```

`./setup` needs no sudo and installs nothing system-wide. It writes only two folders inside the clone, `.venv/` and `.tools/`, both ignored by git. It needs `curl`, and either `uv` or a Python 3.11, 3.12 or 3.13 (with its `venv` module; on Debian or Ubuntu that is `apt install python3-venv`).

## What `./setup` does, step by step
1. Works out the platform from `uname` and picks the `relate` 1.3.0 release file for it:

   | Machine | Release file |
   |---|---|
   | macOS arm64 | `relate-darwin-arm64` |
   | macOS x86_64 | `relate-darwin-amd64` |
   | Linux x86_64 | `relate-linux-amd64` |
   | Linux arm64 | `relate-linux-arm64` |

   Any other machine stops with one line saying so. Windows has a release file but is not supported here.
2. Makes `.venv`. With `uv` on the path it uses `uv venv` with a Python from 3.11 to 3.13 already on the machine (a managed Python download is the last resort); without `uv` it uses the first of `python3.12`, `python3.13`, `python3.11`, `python3` on the path that is 3.11 to 3.13 and runs `python -m venv`. If none is found it says what to install and stops.
3. Installs `requirements.txt` into `.venv` (every package pinned) with `uv pip install`, or with `pip` when there is no `uv`. Python wheels for `relate-db==1.3.0` exist for macOS arm64 and x86_64 and Linux x86_64 and arm64 (`cp39-abi3`, so any Python from 3.9 up), so nothing is compiled.
4. Downloads `SHA256SUMS` from the release, then the `relate` file for this machine, into `.tools/relate.part`.
5. Checks the file's SHA256 against the line for that file in `SHA256SUMS`. If they differ, it deletes the downloaded file and stops with one line (`setup stopped: the downloaded relate-... does not match SHA256SUMS (expected ..., got ...); it was deleted.`). If they match, it makes the file executable and moves it to `.tools/relate`.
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
| 2026-11-28 | macOS arm64 (Apple silicon), `uv` on the path | 3.11.15 (found by `uv`) | 3 s | 4 s, nothing changed | exit 0; output identical to the main checkout's |
| 2026-11-28 | Linux x86_64: `python:3.12-slim` container (emulated on the Apple silicon Mac), `git`, `curl`, `ca-certificates` added with `apt-get`, no `uv` | 3.12.16 | 62 s | 2 s, nothing changed | exit 0; output identical |
| 2026-11-28 | Linux arm64: the same image, arm64 | 3.12.16 | 36 s | 0 s, nothing changed | exit 0; output identical |

Also run by hand on 2026-11-28: a wrong SHA256 in a local copy of the release (stops with one line, no file left in `.tools/`), and `./try` on macOS arm64 under Python 3.12.8 and 3.13.2 (identical output). The test suite (`tests/test_setup_script.py`) repeats the wrong-SHA256 and second-run checks without a network.

## Not tested
- Windows (a `relate` release file exists, but `./setup` does not handle it and nothing was run).
- macOS x86_64 and Linux arm64 on real hardware. The macOS x86_64 file is in the release and listed in `./setup`, but was not run; Linux arm64 ran in an arm64 container on an Apple silicon Mac, not on a separate Linux machine.
- Linux distributions other than Debian (the `python:3.12-slim` image), and Linux machines whose `python3` is older than 3.11 with no `uv`.
- A run with no network after the first `./setup`: the second `./setup` fetches `SHA256SUMS` again.
