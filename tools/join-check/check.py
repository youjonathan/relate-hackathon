"""Hidden self-test of the desktop app's join pages (the switch `join_paths`): a picture of the no-copy page with its two ways
to join (`none.png`) and of the join page showing the key id (`join.png`), taken by an unpackaged Electron that is never shown
or focused. Everything is stand-ins: the GitHub of `desktop/test/standin/github.js`, the join program of
`desktop/test/standin/join.js`, a temporary HOME per run.

Run from the repo root:
    .venv/bin/python tools/join-check/check.py OUT_DIR --electron PATH/TO/Electron.app [--size WxH]

`--electron` is an unpackaged Electron.app (an unzipped `electron-v<version>-darwin-arm64.zip`; nothing is downloaded). It is
copied into a temporary folder, given `LSUIElement` (no Dock icon) and re-signed there, so the one given is never changed.
Leaves `none.png`, `join.png` and `check.json` (what was shown, the process ids it started and whether each is gone) in OUT_DIR,
prints one line per step, stops everything it started by its process id (also on Ctrl-C) and deletes its temporary folder.
Exit 0 only when both pictures exist and nothing it started is left running."""
import argparse, json, os, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = str(REPO / ".venv" / "bin" / "python")
LOGIN, PERSON, COPY = "emma-gh", "emma", "emma-laptop"
RUN_LIMIT = 100          # seconds; the app's own limit is RELATE_DESKTOP_SELFTEST_LIMIT, set below it
started = []             # {"what", "pid", "gone"}
temp = [None]


def say(text):
    print(text, flush=True)


def alive(pid):
    return subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0


def stop(pid):
    """Stop one process by its own process id: SIGTERM, then SIGKILL after 10 seconds."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if not alive(pid):
            return
        try:
            os.kill(pid, sig)
        except OSError:
            return
        end = time.monotonic() + 10
        while time.monotonic() < end and alive(pid):
            time.sleep(0.1)


def stop_child(proc):
    """Stop a process this script started, by its own handle (so it is also reaped)."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def start(what, argv, **kw):
    proc = subprocess.Popen(argv, **kw)
    started.append({"what": what, "pid": proc.pid, "proc": proc})
    return proc


def free_port():
    for port in range(8900, 9000):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit("no free port from 8900 up")


def prepare_electron(source, folder):
    app = folder / "Electron.app"
    subprocess.run(["ditto", str(source), str(app)], check=True)
    plist = app / "Contents" / "Info.plist"
    subprocess.run(["/usr/libexec/PlistBuddy", "-c", "Add :LSUIElement bool true", str(plist)], check=True)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True, capture_output=True)
    return app / "Contents" / "MacOS" / "Electron"


def make_line():
    """A valid join line for the made-up owner: the code has the right checksum (the app reads it with `parse-line`)."""
    code = (
        "import hashlib, secrets, sys; from pathlib import Path; from gatekeeper import invitecodes, keys; "
        "sha = hashlib.sha256((Path(sys.argv[1]) / 'kinds' / 'team.toml').read_bytes()).hexdigest(); "
        f"print(invitecodes.make_code(keys.generate_keypair()[1], sha, '{COPY}', secrets.token_hex(8)))")
    done = subprocess.run([PY, "-c", code, str(REPO)], capture_output=True, text=True, timeout=60,
                          env={"PATH": os.environ["PATH"], "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1"})
    if done.returncode != 0:
        raise SystemExit(f"could not make a code: {done.stderr.strip()[-300:]}")
    return f"{done.stdout.strip()} --github {LOGIN} --person {PERSON}"


def run_app(name, electron, port, out_dir, size, extra):
    home = temp[0] / f"{name}-home"
    home.mkdir()
    picture = out_dir / f"{name}.png"
    picture.unlink(missing_ok=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CFFIXED_USER_HOME": str(home), "RELATE_NO_BROWSER": "1",
           "RELATE_ASSISTANT_CLAUDE": "/usr/bin/false", "RELATE_SWITCHES_ON": "join_paths",
           "RELATE_GITHUB_BASE": f"http://127.0.0.1:{port}", "RELATE_GITHUB_API": f"http://127.0.0.1:{port}",
           "RELATE_GITHUB_CLIENT_ID": "standin-client", "RELATE_DESKTOP_TEST_STORE": "plain",
           "RELATE_DESKTOP_SELFTEST": str(picture), "RELATE_DESKTOP_SELFTEST_SIZE": size,
           "RELATE_DESKTOP_SELFTEST_LIMIT": str(RUN_LIMIT - 10), **extra}
    out, err = temp[0] / f"{name}.out", temp[0] / f"{name}.err"
    with open(out, "wb") as o, open(err, "wb") as e:
        proc = start(f"electron:{name}", [str(electron), str(REPO / "desktop")], cwd=str(REPO), env=env,
                     stdin=subprocess.DEVNULL, stdout=o, stderr=e)
        try:
            code = proc.wait(timeout=RUN_LIMIT)
        except subprocess.TimeoutExpired:
            code = None
    say(f"{name}: electron pid {proc.pid} ended with {code}")
    return {"exit": code, "picture": str(picture) if picture.is_file() else None,
            "stdout": out.read_text(errors="replace").splitlines()[-20:], "stderr": err.read_text(errors="replace").splitlines()[-30:]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Hidden self-test of the app's join pages.")
    ap.add_argument("out_dir")
    ap.add_argument("--electron", required=True, help="an unpackaged Electron.app (never downloaded here)")
    ap.add_argument("--size", default="1000x640")
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    source = Path(args.electron)
    if not (source / "Contents" / "MacOS" / "Electron").is_file():
        raise SystemExit(f"{source} is not an Electron.app")
    temp[0] = Path(tempfile.mkdtemp(prefix="join-check-"))
    result = {"electron_app": str(source), "login": LOGIN, "size": args.size, "runs": {}}
    try:
        electron = prepare_electron(source, temp[0])
        say("electron prepared (LSUIElement, re-signed) in a temporary folder")
        port = free_port()
        result["standin_port"] = port
        github = start("standin-github", ["node", str(REPO / "desktop" / "test" / "standin" / "github.js"), str(port)],
                       env={"PATH": os.environ["PATH"], "RELATE_STANDIN_GITHUB_LOGIN": LOGIN},
                       stdout=open(temp[0] / "standin.log", "wb"), stderr=subprocess.STDOUT)
        end = time.monotonic() + 15
        while socket.socket().connect_ex(("127.0.0.1", port)) != 0 and time.monotonic() < end:
            time.sleep(0.1)
        say(f"stand-in GitHub on port {port}, pid {github.pid}")
        line = make_line()
        result["line_shown_to_the_app"] = line
        standin_join = str(REPO / "desktop" / "test" / "standin" / "join.js")
        result["runs"]["none"] = run_app("none", electron, port, out_dir, args.size, {"RELATE_DESKTOP_SELFTEST_UNTIL": "none.html"})
        result["runs"]["join"] = run_app("join", electron, port, out_dir, args.size, {
            "RELATE_DESKTOP_SELFTEST_UNTIL": "join.html", "RELATE_DESKTOP_TEST_JOIN": standin_join,
            "RELATE_STANDIN_JOIN": "request", "RELATE_DESKTOP_SELFTEST_JOIN_LINE": line})
    finally:
        for item in reversed(started):
            stop_child(item["proc"])
        for item in started:
            item["gone"] = not alive(item["pid"])
        left = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
        named = [ln.strip() for ln in left if temp[0] and str(temp[0]) in ln and f" {os.getpid()} " not in f" {ln.strip()} "]
        for ln in named:   # a helper process of the app that still names this run's folder: stopped by its own id
            pid = int(ln.split(None, 1)[0])
            if pid != os.getpid():
                stop(pid)
        result["processes"] = [{"what": i["what"], "pid": i["pid"], "gone": i["gone"]} for i in started]
        result["still_naming_the_temporary_folder"] = [ln[:120] for ln in named if alive(int(ln.split(None, 1)[0]))]
        if temp[0]:
            shutil.rmtree(temp[0], ignore_errors=True)
        (out_dir / "check.json").write_text(json.dumps(result, indent=2) + "\n")
    ok = all(out_dir.joinpath(f"{n}.png").is_file() for n in ("none", "join")) and all(p["gone"] for p in result["processes"]) \
        and not result["still_naming_the_temporary_folder"]
    say(f"{'PASS' if ok else 'FAIL'}: pictures {[n for n in ('none', 'join') if (out_dir / (n + '.png')).is_file()]}, "
        f"{len(started)} processes started, all gone: {all(p['gone'] for p in result['processes'])}")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        for item in reversed(started):
            stop_child(item["proc"])
        sys.exit(130)
