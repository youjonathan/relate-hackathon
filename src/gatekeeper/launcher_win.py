"""The Windows form of the hooks launcher (docs/hooks.md, "On Windows").

Claude Code runs a hook's `command` through Git Bash on Windows (and `sh -c` elsewhere), so the committed shared
hook files keep the one command every laptop runs, `"$CLAUDE_PROJECT_DIR"/.relate-hook claude-code`, and Git Bash
runs the `/bin/sh` launcher against this laptop's kit file, which on Windows holds Windows paths. `.relate-hook.cmd`
is the same launcher for `cmd.exe`: it reads the same kit file and starts the kit's `python.exe` with the same
arguments. Nothing committed names it; it is for a program that starts hooks without a shell script (`cmd /c`), and
for a clone where Git Bash is not the shell.

Where it differs from `.relate-hook`: before a tool call it always starts Python (the shell launcher skips the start
for a tool that is not a shell command or `mcp__` outside `stop` mode; Python answers nothing for those, so the
result is the same, only slower). It reads only the six names in the kit file's `RELATE_NAME='value'` lines, and
leaves a kit file alone whose value holds an apostrophe (the shell launcher reads those)."""

from pathlib import Path

from .launcher import KIT_NAME

LAUNCHER_CMD_PATH = Path(".relate-hook.cmd")
ATTRIBUTES = Path(".gitattributes")
# git must not turn the shell launcher's line ends into CRLF on a Windows checkout (`#!/bin/sh\r` does not run), and
# must keep the .cmd's CRLF
ATTRIBUTE_LINES = (".relate-hook text eol=lf", ".relate-hook.cmd text eol=crlf")

LAUNCHER_CMD = r'''@echo off
rem Relate hooks launcher for cmd.exe: the Windows form of .relate-hook (same arguments, same kit file).
rem   .relate-hook.cmd claude-code [pre-tool^|wait]      or      .relate-hook.cmd codex
rem with the hook's JSON on stdin. With no kit file for this clone it does nothing and prints nothing.
setlocal EnableExtensions DisableDelayedExpansion
set "program=%~1"
set "moment=%~2"
if /i "%program%"=="claude-code" goto known
if /i "%program%"=="codex" goto known
exit /b 0
:known
set "folder=%~dp0"
if "%folder:~-1%"=="\" set "folder=%folder:~0,-1%"
pushd "%folder%" 2>nul || exit /b 0
set "common="
for /f "usebackq delims=" %%i in (`git rev-parse --git-common-dir 2^>nul`) do if not defined common set "common=%%i"
if not defined common popd & exit /b 0
pushd "%common%" 2>nul || ( popd & exit /b 0 )
set "kit=%CD%\relate-kit.env"
popd
popd
if not exist "%kit%" exit /b 0
findstr /l /c:"'\''" "%kit%" >nul 2>&1 && exit /b 0
set "RELATE_PY="
set "RELATE_SRC="
set "RELATE_PROGRAM="
set "RELATE_COPY="
set "RELATE_MODE="
set "RELATE_PERSON="
for /f "usebackq eol=# tokens=1* delims==" %%a in ("%kit%") do call :take %%a "%%b"
set "via="
set "localfile=%folder%\.claude\settings.local.json"
if /i "%program%"=="codex" set "localfile=%folder%\.codex\hooks.json"
if exist "%localfile%" findstr /r /c:"-m gatekeeper\.hooks run" /c:"-m gatekeeper\.hooks wait" "%localfile%" >nul 2>&1 && set "via=1"
if not defined RELATE_PY goto nopy
if not exist "%RELATE_PY%" goto nopy
if not defined RELATE_SRC goto nosrc
if not exist "%RELATE_SRC%\gatekeeper\" goto nosrc
set "PYTHONPATH=%RELATE_SRC%"
set "DO_NOT_TRACK=1"
set "extra=--program %program%"
if defined via set "extra=%extra% --via-shared "%folder%""
if /i "%moment%"=="wait" goto wait
"%RELATE_PY%" -m gatekeeper.hooks run --copy "%RELATE_COPY%" --mode "%RELATE_MODE%" --person "%RELATE_PERSON%" %extra%
if /i "%moment%"=="pre-tool" exit /b 0
exit /b %errorlevel%
:wait
"%RELATE_PY%" -m gatekeeper.hooks wait --help >nul 2>&1 || exit /b 0
set "RELATE_KIT_FILE=%kit%"
"%RELATE_PY%" -m gatekeeper.hooks wait --copy "%RELATE_COPY%" --mode "%RELATE_MODE%" --person "%RELATE_PERSON%" %extra%
exit /b %errorlevel%
:nopy
echo relate hooks: the python in this clone's kit file is missing (%RELATE_PY%); run the hooks install again 1>&2
exit /b 0
:nosrc
echo relate hooks: the source folder in this clone's kit file is missing (%RELATE_SRC%); run the hooks install again 1>&2
exit /b 0
:take
set "name=%~1"
set "value=%~2"
if not "%value:~0,1%"=="'" goto :eof
set "value=%value:~1,-1%"
for %%n in (RELATE_PY RELATE_SRC RELATE_PROGRAM RELATE_COPY RELATE_MODE RELATE_PERSON) do if /i "%name%"=="%%n" set "%%n=%value%"
goto :eof
'''


def cmd_bytes() -> bytes:
    """The `.cmd` as written: CRLF line ends."""
    return LAUNCHER_CMD.replace("\n", "\r\n").encode("utf-8")


def _attribute_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines()]


def write_attribute_lines(folder) -> tuple[list[str], list[str]]:
    """The part of `write_extras` that every system writes: the launchers' line-end lines in the project's `.gitattributes`
    (so a Windows checkout keeps `.relate-hook` with LF ends). Returns (what was written, the files to commit)."""
    folder = Path(folder)
    attrs = folder / ATTRIBUTES
    text = attrs.read_text(encoding="utf-8") if attrs.exists() else ""
    have = _attribute_lines(text)
    missing = [line for line in ATTRIBUTE_LINES if line not in have]
    out = []
    if missing:
        text = text + ("" if not text or text.endswith("\n") else "\n") + "".join(line + "\n" for line in missing)
        attrs.write_text(text, encoding="utf-8", newline="\n")
        out.append(f"{folder}: added {len(missing)} line(s) to {ATTRIBUTES}")
    return out, [str(ATTRIBUTES)]


def write_extras(folder) -> tuple[list[str], list[str]]:
    """What `install --shared` adds on Windows: `.relate-hook.cmd` and the lines in the project's `.gitattributes`
    that keep each launcher's line ends. Returns (what was written, the files to commit)."""
    folder = Path(folder)
    out, files = [], []
    cmd = folder / LAUNCHER_CMD_PATH
    if not cmd.exists() or cmd.read_bytes() != cmd_bytes():
        cmd.write_bytes(cmd_bytes())
        out.append(f"{folder}: wrote {LAUNCHER_CMD_PATH}")
    files.append(str(LAUNCHER_CMD_PATH))
    done, more = write_attribute_lines(folder)
    out += done
    files += more
    return out, files


def remove_extras(folder) -> list[str]:
    """`uninstall --shared` on Windows: the `.cmd` when its text is the one install wrote. The `.gitattributes` lines
    stay (they are harmless and the file is the project's)."""
    cmd = Path(folder) / LAUNCHER_CMD_PATH
    if not cmd.exists():
        return []
    if cmd.read_bytes().replace(b"\r\n", b"\n") == LAUNCHER_CMD.encode("utf-8"):
        cmd.unlink()
        return [f"{folder}: deleted {LAUNCHER_CMD_PATH}"]
    return [f"{folder}: left {LAUNCHER_CMD_PATH} (its text is not what install wrote)"]


__all__ = ["ATTRIBUTE_LINES", "KIT_NAME", "LAUNCHER_CMD", "LAUNCHER_CMD_PATH", "cmd_bytes", "remove_extras", "write_attribute_lines", "write_extras"]
