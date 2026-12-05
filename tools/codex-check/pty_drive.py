#!/usr/bin/env python3
"""Drive an interactive program in a pseudo-terminal (no visible window), controlled through files.
Usage: PYTHONPATH=<dir with pyte> pty_drive.py CTRLDIR -- cmd args...
Writes CTRLDIR/screen.txt (current rendered screen) and CTRLDIR/snaps/NAME.txt.
Append lines to CTRLDIR/cmd:  send <json string> | snap NAME | quit
Env is inherited. Stop with `quit` or kill <pid>."""
import os, sys, pty, json, time, select, signal, fcntl, termios, struct, pyte
ctrl = sys.argv[1]; cmd = sys.argv[sys.argv.index("--") + 1:]
os.makedirs(ctrl + "/snaps", exist_ok=True)
ROWS, COLS = 45, 140
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
screen = pyte.Screen(COLS, ROWS); stream = pyte.ByteStream(screen)
open(ctrl + "/cmd", "w").close(); pos = 0
def render():
    return "\n".join(l.rstrip() for l in screen.display).rstrip() + "\n"
alive = True
while True:
    r, _, _ = select.select([fd], [], [], 0.3)
    if r:
        try:
            d = os.read(fd, 65536)
            if not d: alive = False
            else: stream.feed(d)
        except OSError:
            alive = False
    open(ctrl + "/screen.txt", "w").write(render() + ("[process exited]\n" if not alive else ""))
    lines = open(ctrl + "/cmd").read().splitlines()
    for ln in lines[pos:]:
        op, _, arg = ln.partition(" ")
        if op == "send" and alive:
            try: os.write(fd, json.loads(arg).encode())
            except Exception as e: open(ctrl + "/errors.log", "a").write(repr(e) + "\n")
        elif op == "snap": open(ctrl + "/snaps/" + arg + ".txt", "w").write(render())
        elif op == "quit":
            try: os.kill(pid, signal.SIGTERM)
            except OSError: pass
            sys.exit(0)
    pos = len(lines)
    if not alive:
        time.sleep(0.5)
