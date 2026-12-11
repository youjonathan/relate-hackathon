# windows-2-procs state
Tip: see `git log -1` on build/windows-2-procs.
Done: claudecode.py (popen_group/kill_group, Windows command lookup .exe/.cmd, override split), demotests.py
(oscompat lock/kill/popen, Windows lock folder + lock, `sh` via which, Windows env names), overnight/* (fcntl, killpg,
getpgrp -> oscompat; popen_group; `python -m gatekeeper.overnight` refuses on Windows with WINDOWS_REFUSAL),
tests/test_win_procs.py. crew/crewwrites/agentroutes/darkline/video routes: only start_new_session, no killpg: untouched.
Left: Modal run result (see report); overnight/checks.py note write still uses dir_fd/O_DIRECTORY (POSIX only; the runner
never runs on Windows); power.py is macOS caffeinate only; Windows-only tests are checked only by the Windows CI job.
