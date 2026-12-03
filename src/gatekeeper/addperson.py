"""`add-person`: a teammate who never opens a terminal joins on the owner's laptop and signs from
the browser (docs/add-person.md).

Run by the owner on the laptop where `start` has run. It starts a page server for the new person on
a port of their own (a passkey is made only for the site `localhost`, and a slip holds the page's
origin, so each person's page has its own port), prints the address, waits for the person's passkey
request with the rules `start` waits by, asks the owner whether the person is beside them and the
fingerprint matches, then signs the person's slip with the owner key and installs it. It makes and
uses no passkey and signs no change. Everything it keeps is in the home `start` made.
"""

import argparse
import contextlib
import os
import shlex
import sys
from pathlib import Path

from . import copy as copy_mod, passkeys, slips
from .copy import Copy, CopyError
from .start import (REPO, Home, StartError, ask, carrier_public_b64, check_helpers, check_person,
                    check_port, check_wait_seconds, command_of, default_home, fresh_requests,
                    need_terminal, not_yours, open_in_browser, pid_gone, port_is_free, project_of,
                    read_json, say, sign_with_owner_key, spawn, up_pid, wait_for_admission,
                    wait_until, write_json, log_tail)

ADD_SCRIPT = REPO / "add-person"
PORT_SPAN = 200   # how far above the owner's port a new person's port is looked for


class AddPersonError(StartError):
    """A plain reason the command cannot go on; printed as one line, exit 1."""


# ---- where a person's page is kept ------------------------------------------------------------

def people_dir(home: Home) -> Path:
    return home.root / "people"


def person_file(home: Home, name: str) -> Path:
    return people_dir(home) / f"{name}.json"


def person_page_pid(home: Home, name: str) -> int | None:
    """The process id of NAME's page server, by the stop rule in CLAUDE.md: its file says it is up and
    `ps -p PID -o command=` shows the page server on this copy with NAME's port and name."""
    try:
        state = read_json(person_file(home, name))
    except StartError:
        return None
    if not state or state.get("up") is not True:
        return None
    cmd = command_of(state.get("pid"))
    ok = cmd and f"gatekeeper.pageserver {home.copy} --port {state.get('port')} --person {name}" in cmd
    return state["pid"] if ok else None


def taken_ports(home: Home, owner_port: int, besides: str) -> set[int]:
    """The owner's port and every port another person's file keeps (kept for good: their slip holds it)."""
    ports = {owner_port}
    folder = people_dir(home)
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if p.stem == besides:
            continue
        with contextlib.suppress(StartError, TypeError):
            port = (read_json(p) or {}).get("port")
            if isinstance(port, int):
                ports.add(port)
    return ports


def pick_port(home: Home, name: str, owner_port: int, wanted: int | None, saved_port: int | None) -> int:
    taken = taken_ports(home, owner_port, name)
    if wanted is not None:
        if wanted in taken:
            raise AddPersonError(f"port {wanted} is already used by this kit's other pages ({sorted(taken)}); "
                                 "pick another with --port. Nothing was made")
        return wanted
    if saved_port is not None and saved_port not in taken:
        return saved_port
    for port in range(owner_port + 1, min(owner_port + PORT_SPAN, 65535) + 1):
        if port not in taken and port_is_free(port):
            return port
    raise AddPersonError(f"no free port from {owner_port + 1} on; close something and run again, or give --port")


def start_person_page(home: Home, name: str, port: int, project: str | None) -> int:
    """Start NAME's page server (`--person NAME`, its own port) so that it keeps running after this
    command ends; its process id is kept at once in `people/NAME.json`."""
    log_path = home.logs / f"pageserver-{name}.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    proc = spawn([sys.executable, "-u", "-m", "gatekeeper.pageserver", str(home.copy), "--port", str(port),
                  "--person", name, *(["--project", project] if project else [])], log_path, home.root)
    people_dir(home).mkdir(exist_ok=True)
    record = {"up": True, "pid": proc.pid, "port": port, "copy": str(home.copy), "person": name,
              "log": str(log_path)}
    write_json(person_file(home, name), record)

    def give_up() -> None:
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
            with contextlib.suppress(Exception):
                proc.wait(timeout=30)
        with contextlib.suppress(OSError):
            write_json(person_file(home, name), {**record, "up": False})

    listening = f"listening on http://localhost:{port}/"
    try:
        ok = wait_until(lambda: proc.poll() is not None or listening in log_tail(log_path, offset, 50), 90)
    except BaseException:   # Ctrl-C included: stop what was started, then let it go on
        give_up()
        raise
    if proc.poll() is not None or not ok:
        give_up()
        raise AddPersonError(f"{name}'s page server did not start (log: {log_path}): {log_tail(log_path, offset)}")
    return proc.pid


# ---- the owner's question ------------------------------------------------------------------------

def beside_question(name: str) -> str:
    return f"Is {name} beside you, and does {name}'s page show this fingerprint? (yes/no) "


def confirm_beside(name: str, der: bytes, question: str | None = None) -> bool:
    """Show the fingerprint and ask the owner. Anything but yes or y admits nothing."""
    need_terminal("compare the passkey's fingerprint")
    say(f"The passkey that was made has the fingerprint:  {passkeys.key_fingerprint(der)}")
    for _ in range(3):
        answer = ask(question or beside_question(name)).lower()
        if answer in ("yes", "y"):
            return True
        if answer in ("no", "n"):
            return False
        say("Please type yes or no.")
    return False


def choose_request(name: str, requests, reload):
    """Which request is NAME's. As `start` decides it: the folder is read again before each decision;
    one request: the owner compares its fingerprint with NAME's page, with NAME beside them; several:
    every fingerprint is listed and the owner types the first four characters of the one NAME's page
    shows, the folder is read again, only a group matching exactly one request goes on, and that
    request's whole fingerprint gets a last yes/no. The newest is never picked silently."""
    current = reload() or requests
    if len(current) == 1:
        path, _data, der = current[0]
        if not confirm_beside(name, der):
            raise not_yours(path)
        again = reload()    # one more look: a second request may have come while they compared
        if len(again) == 1 and again[0][0] == path:
            return current[0]
        if not again:
            raise AddPersonError(f"the passkey request at {path} is gone; nothing was admitted. "
                                 "Run the same command again")
        current = again
    need_terminal(f"choose which passkey is {name}'s")
    say(f"There {'is' if len(current) == 1 else 'are'} {len(current)} passkey "
        f"{'request' if len(current) == 1 else 'requests'} for this name. Their fingerprints:")
    for _path, _data, der in current:
        say(f"  {passkeys.key_fingerprint(der)}")
    say(f"Only one is {name}'s: the one {name}'s page shows as \"Your passkey's fingerprint\". Any other was "
        "made by something else on this laptop.")
    typed = "".join(ask(f"Type the first four characters of the fingerprint {name}'s page shows: ").lower().split())
    fresh = reload()    # NAME's own request may have arrived only now: match against what is there now
    hits = [r for r in fresh if passkeys.key_fingerprint(r[2]).split()[0] == typed]
    if len(typed) != 4 or not hits:
        raise AddPersonError(f"Nothing was admitted: {typed or 'nothing'!r} is not the first four characters of "
                             "any of the fingerprints in the folder now. Check NAME's page, and run the same "
                             "command again.".replace("NAME", name))
    if len(hits) > 1:
        files = "\n".join(f"  {r[0]}" for r in hits)
        raise AddPersonError(
            f"Nothing was admitted: more than one request for this name starts with {typed!r}. That can mean "
            "another program on this laptop sent one. The files are:\n"
            f"{files}\n"
            f"Delete the requests that were not made by {name} (they are only requests), have {name} make the "
            "passkey again on the page, and run the same command again.")
    path, _data, der = hits[0]
    say("One request starts that way. Check its whole fingerprint against the page's.")
    if not confirm_beside(name, der, beside_question(name).replace("this fingerprint", "exactly this fingerprint")):
        raise not_yours(path)
    return hits[0]


# ---- the closing words ---------------------------------------------------------------------------

def command_line(home: Home, tail: str) -> str:
    return " ".join([shlex.quote(str(ADD_SCRIPT)), "--home", shlex.quote(str(home.root)), tail])


def ready_words(home: Home, name: str, port: int, page: int, copy_up: int | None) -> list[str]:
    lines = [
        "",
        f"Ready. {name} is admitted on this laptop and can now sign in New change.",
        "",
        f"  {name}'s page:   http://localhost:{port}/   (New change: http://localhost:{port}/#/new)",
        f"  Page server:     running, process id {page}",
        "",
        f"{name} signs with the passkey made on that page, on this laptop only: the address works only here.",
    ]
    if copy_up is None:
        lines.append("`up` is not running for this copy; run the start command (from the project's folder) so "
                     "that a signed change is applied.")
    else:
        lines.append("`up` takes the slip in; nothing to restart.")
    lines += [
        "",
        f"To stop {name}'s page: {command_line(home, '--stop ' + shlex.quote(name))}",
        "(`start --stop` stops the owner's page and `up`; it leaves this page alone.)",
    ]
    return lines


# ---- stopping ------------------------------------------------------------------------------------

def stop_person(home: Home, name: str) -> int:
    """Stop only NAME's page server, by the stop rule: the process id from its file, only if the file
    says it is up and `ps` shows the page server on this copy with NAME's port and name; then SIGTERM."""
    if not home.root.is_dir():
        raise AddPersonError(f"nothing was started with this --home ({home.root}); nothing to stop")
    label = f"{name}'s page server"
    state = read_json(person_file(home, name))
    note = "(`start --stop` stops the owner's page and `up`.)"
    if not state or state.get("up") is not True:
        say(f"{label}: not running (its file does not say it is up). {note}")
        return 0
    pid = person_page_pid(home, name)
    if pid is None:
        say(f"{label}: its file says it is up, but process {state.get('pid')} is not that program running on "
            f"{home.copy}; stopped nothing of it. If it died, run the add-person command again. {note}")
        return 1
    try:
        os.kill(pid, 15)
    except ProcessLookupError:
        pass
    except OSError as e:
        say(f"{label}: could not stop process id {pid} ({e.strerror or e}); stopped nothing more of it.")
        return 1
    if not wait_until(lambda: pid_gone(pid), 90):
        say(f"{label}: sent it a stop (process id {pid}) but it is still running; stopped nothing more of it.")
        return 1
    write_json(person_file(home, name), {**state, "up": False})
    say(f"{label}: stopped (process id {pid}). {note}")
    return 0


# ---- the run ---------------------------------------------------------------------------------------

def run(args) -> int:
    project = project_of(Path.cwd())
    home = Home(Path(args.home).expanduser().resolve() if args.home else default_home(project))
    name = args.name
    if args.stop:
        if not isinstance(name, str) or not slips.HELPER_NAME.fullmatch(name):
            raise AddPersonError(f"{name!r} is not a name this can use; nothing was stopped")
        return stop_person(home, name)
    if args.port is not None:
        check_port(args.port)
    check_wait_seconds(args.wait_seconds)
    saved = read_json(home.state)
    if not saved:
        raise AddPersonError(f"no kit has been started with this --home ({home.root}); run the start command "
                             "first (it makes the copy and your own passkey). Nothing was made")
    if args.key and str(Path(args.key).expanduser().resolve()) != saved["key"]:
        raise AddPersonError(f"this project's kit uses the owner key at {saved['key']}, not {args.key}; "
                             "nothing was changed")
    name = check_person(name)
    owner = saved["person"]
    if name == owner:
        raise AddPersonError(f"{name!r} is the owner's own name, and the owner's passkey is made by the start "
                             "command; give the new person's name. Nothing was made")
    key_path = Path(saved["key"])
    try:
        copy = Copy.open(home.copy)
    except CopyError as e:
        raise AddPersonError(f"the copy at {home.copy} cannot be opened ({e}); nothing was changed") from None
    book, _errors = copy_mod.load_slipbook(copy)
    own = book.current(owner)
    if own is None or not own.is_person:
        raise AddPersonError(f"{owner}'s own passkey is not admitted in this copy yet; run the start command "
                             "first. Nothing was made")
    owner_port = saved["port"]
    slip = book.current(name)
    if slip is not None and not slip.is_person:
        raise AddPersonError(f"the copy already holds a slip named {name!r} that is not a person's; give "
                             "another name. Nothing was made")
    try:
        file_state = read_json(person_file(home, name))
    except StartError:
        file_state = None
    if slip is not None:
        slip_port = int(slip.origin.rsplit(":", 1)[-1])
        if args.port is not None and args.port != slip_port:
            raise AddPersonError(f"{name}'s passkey slip is for {slip.origin} and keeps that port (the passkey "
                                 f"is tied to that address), so --port {args.port} cannot be used; nothing was changed")
        port = slip_port
    else:
        port = pick_port(home, name, owner_port, args.port, (file_state or {}).get("port"))
    origin = f"http://localhost:{port}"
    page = person_page_pid(home, name)
    if page is None and not port_is_free(port):
        raise AddPersonError(f"Port {port} is taken by something else; nothing was changed. Close what uses it "
                             "and run the same command again" + ("" if slip is not None else ", or pick another with --port"))

    home.logs.mkdir(exist_ok=True)
    if slip is not None:   # admitted already: no new slip; the page is started again if it is down
        say(f"{name} is already admitted in this copy; no new slip was made.")
        if page is None:
            page = start_person_page(home, name, port, saved.get("project"))
            say(f"Started {name}'s page server at {origin}/ (process id {page}).")
        for line in ready_words(home, name, port, page, up_pid(home.copy)):
            say(line)
        return 0

    # -- the owner confirms nobody else's helper is running, then NAME's page is started --
    check_helpers(Path(saved["project"]), {p for p in (up_pid(home.copy),) if p})
    if page is None:
        page = start_person_page(home, name, port, saved.get("project"))
        say(f"Started {name}'s page server at {origin}/ (process id {page}).")
    url = f"{origin}/#/new"
    say(f"{name}: open this address on this laptop and make your passkey: {url}")
    if args.no_open:
        say("(--no-open: nothing was opened for you.)")
    else:
        open_in_browser(url)
    say(f"{name} has to be here, beside you: the passkey is made with {name}'s own fingerprint or device password "
        "on this laptop.")
    say("Waiting for it. Press Ctrl-C to stop; the next run carries on from here.")
    requests = wait_for_admission(copy, name, origin, args.wait_seconds)
    _path, data, _der = choose_request(name, requests, lambda: fresh_requests(copy, name, origin))
    text = slips.person_slip_text(name, carrier_public_b64(copy, name), copy.name, data["passkey"],
                                  data["credential"], data["origin"], copy.kinds)
    sig = sign_with_owner_key(key_path, [text.encode("utf-8")])[0]
    try:
        copy_mod.install_slip(copy, text.encode("utf-8"), sig)
    except slips.SlipError as e:
        raise AddPersonError(f"the slip for {name} was not installed: {e}") from None
    say(f"Signed and installed the slip for {name}.")
    for line in ready_words(home, name, port, page, up_pid(home.copy)):
        say(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="add-person",
        description="Let a person who never opens a terminal join on this laptop and sign changes from the "
                    "browser. Run it where the start command has run, with the person beside you. Safe to run again.")
    p.add_argument("name", metavar="NAME", help="the new person's name (lowercase, like noor)")
    p.add_argument("--home", metavar="DIR", help="where this project's kit lives (as for start)")
    p.add_argument("--key", metavar="PATH", help="the owner key (as for start; only checked against the kit's)")
    p.add_argument("--port", type=int, metavar="N", help="the port of NAME's page (default: the first free one "
                   "after the owner's page's port; kept for good)")
    p.add_argument("--no-open", action="store_true", help="do not open the browser; just print the address")
    p.add_argument("--wait-seconds", type=float, default=20 * 60, metavar="N",
                   help="how long to wait for the passkey (default 1200)")
    p.add_argument("--stop", action="store_true", help="stop NAME's page server, and nothing else")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except StartError as e:
        print(str(e), file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Nothing is half done that the next run cannot carry on from.", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
