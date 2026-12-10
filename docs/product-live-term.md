# The live terminal (server side)

`src/gatekeeper/liveterm.py` takes over one WebSocket upgrade on `GET /api/product/live/term` and runs the team's own
command-line tool in a pseudo-terminal, streaming it to the Product screen's terminal widget. Standard library only
(RFC 6455 by hand). `liveterm.handle(handler, runner, token)` is called by the page server on the request's own thread and
keeps the connection until the socket closes.

## The upgrade

The upgrade is refused with a plain 403 (no 101, no body but one word) unless all of these hold:

- `Host` is `localhost:<port>` or `127.0.0.1:<port>`, the page server's own port.
- `Origin` is exactly `http://localhost:<port>`.
- `Sec-WebSocket-Protocol` offers exactly two protocols: `an-live` and `an-token.<token>`. The token is compared with
  `hmac.compare_digest`.

The answer is 101 with `Sec-WebSocket-Protocol: an-live` (the token is never echoed). A request that passes those checks but
is not a proper version-13 upgrade gets a 400. Nothing of the token, the typed text or the output is printed or logged; the
403, 101 and 400 are written straight to the socket, not through the handler's request log.

## The frames

Text frames carry one JSON object each. Client frames must be masked (else close 1002). Ping is answered with pong, pong is
ignored, close is answered with close. Fragmented messages are joined. A frame or a joined message over 1 MB is refused with
close 1009; a binary frame with 1003; text that is not UTF-8 with 1007.

## The messages

Client to server: `run` (`line`), `in` (`d`, raw keys, only used while a program runs), `size` (`cols`, `rows`, 1 to 1000),
`stop`. Server to client: `ready` (`prompt`), `out` (`d`), `exit` (`code`), `error` (`line`), `bye` (`why`: `idle`, `stopped`
or `replaced`). The exit code of a program ended by a signal is 128 plus the signal (143 after a stop).

On connect the server asks `runner.found()`. When nothing is found, or what is found is not a command-line tool, or it has a
`missing` reason, it sends one `error` line (the `missing` text as it is) and closes. Otherwise it asks `runner.checkout()`
(an error becomes one `error` line) and sends `ready` with the prompt `$ <name> `.

## The safety rule as built

- A typed line is split into words with `shlex.split`. An unbalanced quote is an `error` line and nothing runs. The words are
  appended to the fixed `Found.argv` and the program starts directly (`subprocess.Popen` with a list, never a shell).
  `;`, `&&`, `|`, `>`, `$(...)` and `*` reach the tool as plain words.
- When `Found.argv[0]` is `make` and the line has words, the answer is the `error` line "this tool takes no arguments here"
  and nothing runs.
- The working folder is the checkout's product folder (`runner.checkout()`), a throwaway worktree of main.
- The environment is `productlive.clean_env({"TERM": "xterm-256color", "COLUMNS": ..., "LINES": ...})`, so no key or token.
  For a python `-c` tool, `PYTHONPATH` is `<checkout>/src` plus `<checkout>`, computed from the checkout (the `Found` has no
  field for it).
- The program is in its own session and process group, with the pseudo-terminal as stdin, stdout and stderr.

## Output, size, input

Output is read from the pseudo-terminal, decoded as UTF-8 incrementally (bad bytes replaced, colour codes kept) and sent as
`out` messages in batches of about 15 ms or 16 KB. The window size starts at 80 by 24 and follows the last `size` message
(`TIOCSWINSZ`; the program gets SIGWINCH). `in` is written to the pseudo-terminal only while a program runs. One program runs at
a time; `run` while one runs is ignored. When the program exits, the rest of its output is sent, anything left in its group
is killed, then `exit` is sent and the prompt can run again.

## Stop, idle, leaving

- `stop` sends SIGTERM to the program's process group and SIGKILL after `liveterm.KILL_AFTER` (5 s).
- No `in` or `run` for `productlive.IDLE_SECONDS` sends `bye` with `idle`, kills the group and closes the socket.
- The socket closing (or a close frame) kills the group at once. Nothing is left running.
- One terminal per page server: a new connection sends the old one `bye` with `replaced`, stops its program and closes it.

## The opening capture

The first run of each terminal session (its line and output) is written when the program exits or is stopped to
`productlive.state_dir(runner.copy_dir)/cli-capture.json` as `{"at", "line", "output"}` (see the live-files list). Line and
output go through `demotests.clean_output` (control codes and secret shapes removed) and the output keeps its last 2000
characters. The file is written whole to a temporary name and renamed over. The next session's first run replaces it. The
runner must keep a `copy_dir` attribute.

## Windows

When `os.name == "nt"` the program runs in ConPTY through `winpty` (pywinpty); if it does not import, the `ready` step sends
the error line "the live terminal needs pywinpty on Windows" and closes. The Windows class is small and separate
(`WindowsProgram`) and is not tested on Mac or Linux.

## Testing

`tests/test_product_live_term.py` starts a small socket server with a minimal handler, a fake runner (`found`, `checkout`,
`copy_dir`) and a fixture Python tool, and drives them with a masking WebSocket client written in the test. It needs a POSIX
pseudo-terminal, so it runs on Modal like every pytest file:

    /private/tmp/.../mrun.sh <worktree> "tests/test_product_live_term.py" <out file>
