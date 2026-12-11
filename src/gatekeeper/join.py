"""`join`: a second machine joins the team's record with one command the owner's machine prints, and
the owner admits it with one confirmation (docs/join.md).

On the owner's machine, `join invite` prints a line to run on the other machine, waits for that
machine's request in the shared folder, shows its key id for the owner to compare, and (on a yes)
signs one slip for the machine's helper with the owner key, asking its passphrase on the terminal.
With `--github` on the joining side, the request also names a person, her GitHub login and her carrier
key, and the owner also reads the login's `Relate ` key from GitHub, checks its fingerprint with her, and
signs her GitHub-form slip together with the helper's under one passphrase (docs/join.md).
On the joining machine, `join CODE` makes a copy that trusts the owner's public key from the code,
makes the machine's own helper key, asks to be admitted, installs the owner-signed slips that arrive
in the shared folder, then starts `up` and the hooks. It never makes or reads an owner key, and
nothing it keeps holds a secret (the helper's private key stays in the copy's `keys/`).

Everything in the shared folder is untrusted: a slip is installed only when it verifies against the
owner's key the copy was made with, and a request is only a request.
"""

import argparse
import base64
import binascii
import contextlib
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import copy as copy_mod, githubadmit, githubkeys, hooks, keys, release, slips, teamrelease, start, switches, sync
from .cli import CliError, _ask_passphrase, script_command, shell_quote
from .copy import Copy, CopyError
from .invitecodes import (CODE_PREFIX, team_release_fields, install_script_line, own_release, GIT_CODE_PREFIX, GITHUB_FIELDS, HELPER_SUFFIX, JOIN_SCRIPT, NAME_MAX, SMALL,  # noqa: F401
                          JoinError, JoinHome, _checksum, check_name, github_problem, helper_slip_in,
                          invite_line, login_problem, make_code, names_in_use, now_utc, public_from_b64,
                          read_owner_state, read_small, request_id, request_problem, save_entry, script_line,
                          slip_names_in, group4, HEX16, HEX64, parse_code, install_line, person_problem,
                          projectless_home, publish_invite, LEGACY_PREFIX)
from .name import DISPLAY_NAME
from .ownerkeyio import OwnerKeyError, read_owner_key
from .start import StartError, ask, need_terminal, read_json, say, write_json

REPO = start.REPO
TEAM_KINDS = start.TEAM_KINDS
WAIT_SECONDS = 20 * 60         # how long either command waits for the other machine (--wait-seconds)
POLL = 0.5
PASSPHRASE_TRIES = start.PASSPHRASE_TRIES
PERSON_OF_COPY = re.compile(r"\A(?P<person>.+)-m[0-9]+\Z")


# ---- small helpers ------------------------------------------------------------------------------

def atomic_write(path: Path, data: bytes) -> None:
    """Write by a temporary file in the same folder and `os.replace`, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


# ---- the words and the events (the desktop app reads `--events`) ----------------------------------------

WORDS = {
    # stand-in words (picks page)
    "install_lead": "Or give them this one line, which also installs the kit and the app on that machine:",
    # stand-in words (picks page)
    "invite_file": "{login}'s desktop app, signed in with GitHub as {login}, finds this invite in the shared folder; "
                   "nothing needs sending.",
    # stand-in words (picks page)
    "invite_file_failed": "The invite could not be put in the shared folder for the desktop app ({why}); the lines "
                          "above still work.",
    # stand-in words (picks page)
    "no_repo": "This folder is not in a git project, so this machine joins with no project folder.",
    # stand-in words (picks page)
    "no_project_ready": "It joined with no project folder. No agent on this laptop is told about the team's record.",
    # stand-in words (picks page)
    "no_project_had": "{home} joined with the project at {project}, so --no-project cannot be used with it; nothing "
                      "was changed",
    # stand-in words (picks page)
    "project_had": "{home} joined with no project folder, so a project cannot be used with it; nothing was changed",
    # stand-in words (picks page)
    "requested": "The request is made and the key id is above. Run the same command again, without --request-only, "
                 "to wait for the owner's slips and finish.",
    # stand-in words (picks page)
    "own_git_access": "This laptop's own git sign-in is used for the team's repo; the GitHub permission {app} keeps is not used for records.",
    # stand-in words (picks page)
    "needs_person": "Give --person NAME, the name the team will know you by; this run cannot ask. Nothing was made",
    # stand-in words (picks page)
    "stopped": "Stopped. Nothing is half done that the next run cannot carry on from.",
    # stand-in words (picks page)
    "opencode_question": "OpenCode was found in this project ({why}). Write the plugin for OpenCode here too, so "
                         "OpenCode helpers hear a signed change?",
    # stand-in words (picks page)
    "sentences_add": "Add {what} to {path}?",
    # stand-in words (picks page)
    "sentences_create": "Create the file and add {what} to {path}?",
    # stand-in words (picks page)
    "bad_answer": "--answer takes opencode, sentences or sentences_agents, each =yes or =no, not {given}; nothing was made",
    # stand-in words (picks page)
    "opencode_file": "It writes the file {path} in the project's main folder; you commit it yourself.",
    # stand-in words (picks page)
    "agents_only_if": "This applies only if the OpenCode plugin is written too.",
    # stand-in words (picks page)
    "wrote_plugin": "Wrote the OpenCode plugin to {path}. Commit that file so every working folder gets it; nothing is committed for you.",
    # stand-in words (picks page)
    "wrote_sentences": "Added {what} to {path}. Commit that file so helpers in other working folders see it; nothing is committed for you.",
}

WORDS.update({
    # stand-in words (picks page)
    "other_version": "Your team is on another version of All-Nighter than this laptop. Ask the owner to send a new invite. "
                     "Nothing was made",
    # stand-in words (picks page)
    "team_release": "Your team is on {team}: Update",
    # stand-in words (picks page)
    "update_line": "To bring this laptop to it, run: {line}",
})

# stand-in words (picks page)
OWNER_KEY_KEPT_BY_APP = "This project's owner key is kept by the app, so invite from the app. Nothing was made"

ANSWER_KEYS = ("opencode", "sentences", "sentences_agents")


class Refused(JoinError):
    """The owner did not confirm (or the check failed): nothing was admitted. `--events` sends it as `refused`."""

    def __init__(self, text: str, copy: str | None = None):
        super().__init__(text)
        self.copy = copy


class StoppedWaiting(StartError):
    """The wait for the owner's slips ran out or was interrupted; nothing is half done."""

    def __init__(self, text: str, interrupted: bool = False):
        super().__init__(text)
        self.interrupted = interrupted


class Events:
    """`--events`: stdout carries one JSON object per line and nothing else. The real stdout is kept for the
    events; file descriptor 1 now leads to stderr (so a child process that writes to it cannot break the stream)
    and `sys.stdout` turns every line other code prints into a `say` event."""

    def __init__(self):
        self.out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        sys.stdout.flush()
        os.dup2(2, 1)
        self.pending = ""
        self.real_stdout = sys.stdout
        sys.stdout = self

    def send(self, event: str, **fields) -> None:
        self.out.write(json.dumps({"event": event, **fields}) + "\n")
        self.out.flush()

    def write(self, text: str) -> int:
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            if line.strip():
                self.send("say", text=line)
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        if self.pending.strip():
            self.send("say", text=self.pending)
        self.pending = ""
        sys.stdout = self.real_stdout


EVENTS: Events | None = None


def event(name: str, **fields) -> None:
    if EVENTS is not None:
        EVENTS.send(name, **fields)


# ---- the code ---------------------------------------------------------------------------------------

# ---- slips in the shared folder ----------------------------------------------------------------------

class _CopyOnly:
    """What `sync.exchange_slips` needs of a gatekeeper when none is running here: the copy, nothing to
    read again, no slip problems. A running `up` does its own exchange every round."""

    def __init__(self, copy: Copy):
        self.copy, self.slip_errors = copy, []

    def reload_slips(self) -> None:
        pass


def exchange(copy: Copy, shared: Path, state: sync.SlipSharing) -> None:
    """One slip exchange through the slips piece's code (`sync.exchange_slips`): the copy's slips are
    published to `<shared>/slips/` and the ones found there are installed through `copy.install_slip`,
    after its checks. A refused file is named once on stderr (in `state`)."""
    sync.exchange_slips(_CopyOnly(copy), shared, state, warn=say)


# ---- the owner's side: `join invite` ---------------------------------------------------------------------

def owner_home(args) -> tuple[JoinHome, dict, Path | None]:
    project = start.project_of(Path.cwd())
    home = JoinHome(Path(args.home).expanduser().resolve() if args.home else start.default_home(project))
    saved = read_json(home.state)
    if saved is None:
        raise JoinError(f"no kit was started with this --home ({home.root}): {home.state} is missing. Run start "
                        "there first (or give --home); nothing was made")
    kept = saved.get("key")   # a home the app owns has no key file: its owner key is in the Keychain
    if kept is None and not args.owner_key_stdin:
        raise JoinError(OWNER_KEY_KEPT_BY_APP)
    key_path = Path(args.key).expanduser().resolve() if args.key else (Path(kept) if kept else None)
    if kept and str(key_path) != kept:
        raise JoinError(f"this project's kit uses the owner key at {saved['key']}, not {key_path}; "
                        "nothing was changed")
    return home, saved, key_path


def pick_name(args, home: JoinHome, saved: dict, copy: Copy, state: dict) -> str:
    """The new copy's name: `--name` after the checks, or `<person>-m2`, `-m3` ... (an invite of ours that
    has not been admitted yet is carried on rather than skipped)."""
    if args.name is not None:
        name = check_name(args.name)
        if name == copy.name:
            raise JoinError(f"{name} is this machine's own copy; the new copy needs another name. Nothing was made")
        if name not in state["invites"] and name in names_in_use(home, copy, state):
            raise JoinError(f"the name {name} is already used (by a copy's record file, a join request or a "
                            "slip in the shared folder, or a slip in this copy). Give another --name. Nothing was made")
        return name
    taken = names_in_use(home, copy, state)
    k = 2
    while True:
        name = f"{saved['person']}-m{k}"
        if len(name) > NAME_MAX:
            raise JoinError(f"the name it would have used, {name}, is too long: give --name NAME (at most "
                            f"{NAME_MAX} characters). Nothing was made")
        entry = state["invites"].get(name)
        if entry is not None and not entry.get("admitted") and not helper_slip_in(copy, name + HELPER_SUFFIX):
            return check_name(name)
        if name not in taken:
            return check_name(name)
        k += 1


def wait_for_request(home: JoinHome, name: str, invite: str, kinds_sha256: str, seconds: float, owner_b64: str):
    path = home.requests / f"{name}.json"
    stopped = StartError(f"Stopped waiting for {name}. Nothing was admitted. Run `join invite --name {name}` "
                         "again to carry on (the same code stays good).")
    complained = set()
    end = time.monotonic() + seconds
    try:
        while True:
            try:
                raw = read_small(path)
                if raw is not None:
                    return raw, *request_problem(raw, name, invite, kinds_sha256, owner_b64)
            except JoinError as e:
                seen = hashlib.sha256(str(e).encode()).hexdigest()
                if seen not in complained:
                    complained.add(seen)
                    say(f"{e}. Still waiting.")
            if time.monotonic() >= end:
                raise stopped
            time.sleep(POLL)
    except KeyboardInterrupt:
        raise stopped from None


# ---- who answers the owner's two questions: the Terminal (default) or the desktop app (`--events`) ----------

def key_file_kind(key_path: Path) -> str:
    """"encrypted", "plain" or "none": what is at the owner key's path (the app uses it to word what it shows)."""
    if not key_path.exists():
        return "none"
    try:
        return "encrypted" if keys.is_encrypted(key_path) else "plain"
    except (OSError, keys.KeyFileError):
        return "none"


class TerminalAnswers:
    """The plain command line: both trust checks are asked in Terminal, and the passphrase after them."""

    def key_id(self, name: str, who: str, key_id: str, data: dict, request_file: Path) -> None:
        need_terminal("answer the key id question")
        answer = ask(f"The machine {name}{who} should show the key id {group4(key_id)}. Does it? (yes/no) ")
        if answer.lower() not in ("yes", "y"):
            # stand-in words (picks page)
            raise Refused(f"Nothing was admitted. {name} is not admitted; if its key id differs, something else "
                          f"wrote that request: delete {request_file} and run the machine's "
                          f"join again, then `join invite --name {name}`.", name)

    def finish_checks(self, data: dict) -> None:
        pass

    def fingerprint(self, name: str, user, chosen, data: dict) -> bool:
        return ask(githubadmit.FINGERPRINT_QUESTION.format(name=data["person"])).lower() in ("yes", "y")

    def sign(self, key_path: Path, copy: Copy, name: str, datas: list[bytes]) -> list[str]:
        return sign_slips_with_owner_key(key_path, copy, name, datas)


def read_answer_line() -> str:
    """One JSON line from stdin: {"answer": "yes"|"no"}. Anything else, or no line, is an error (never a yes)."""
    line = sys.stdin.readline(4096)
    try:
        found = json.loads(line) if line.strip() else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or found.get("answer") not in ("yes", "no"):
        raise JoinError("the app's answer did not come as one line of JSON with answer yes or no; nothing was admitted")
    return found["answer"]


class EventsAnswers:
    """`--events --owner-key-stdin`: the app asks both questions at once on one sheet and answers with one line;
    the owner key comes on stdin after a yes. Nothing is ever asked in a terminal."""

    def __init__(self, key_file_state: str):
        self.key_file_state = key_file_state
        self.pending, self.asked = None, False

    def _ask(self, name: str, key_id: str, data: dict, user=None, chosen=None) -> None:
        self.asked = True
        fields = {"copy": name, "key_id": group4(key_id), "owner_key_file": self.key_file_state}
        if "github" in data:
            fields.update(github=user.login if user else data["github"], person=data["person"],
                          fingerprint=chosen.fingerprint if chosen else None, key_title=chosen.title if chosen else None)
        event("request", **fields)
        if read_answer_line() != "yes":
            # stand-in words (picks page)
            raise Refused(f"Not confirmed. Nothing was admitted. {name} is not admitted.", name)

    def key_id(self, name: str, who: str, key_id: str, data: dict, request_file: Path) -> None:
        self.pending = (name, key_id)
        if "github" not in data:
            self._ask(name, key_id, data)

    def finish_checks(self, data: dict) -> None:
        """A GitHub request whose person slip is already installed has no fingerprint to check: ask the key id alone."""
        if not self.asked:
            self._ask(self.pending[0], self.pending[1], data)

    def fingerprint(self, name: str, user, chosen, data: dict) -> bool:
        self._ask(self.pending[0], self.pending[1], data, user, chosen)
        return True

    def sign(self, key_path: Path, copy: Copy, name: str, datas: list[bytes]) -> list[str]:
        try:
            private = read_owner_key(sys.stdin)
        except OwnerKeyError as e:
            raise JoinError(f"{e} Nothing was signed.") from None
        try:
            if keys.public_key_b64(private.public_key()) != keys.public_key_b64(copy.owner_public_key):
                raise JoinError("the owner key given is not the one this copy was made with; nothing was signed")
            return [keys.sign(private, data) for data in datas]
        finally:
            private = None


def sign_slips_with_owner_key(key_path: Path, copy: Copy, name: str, datas: list[bytes]) -> list[str]:
    """Ask the passphrase on the terminal once (three tries), sign each slip, and let the key go."""
    need_terminal("ask the owner key's passphrase")
    for _attempt in range(PASSPHRASE_TRIES):
        try:
            passphrase = _ask_passphrase(f"Owner key passphrase (admits {name}): ")
        except CliError as e:
            raise JoinError(str(e)) from None
        if not passphrase:
            say("Nothing was typed; the owner key's passphrase is not empty. That counts as one wrong try.")
            continue
        try:
            private = keys.load_private_key(key_path, passphrase)
        except keys.WrongPassphrase:
            say("That passphrase does not open the owner key.")
            continue
        except Exception:
            raise JoinError(f"cannot read the owner key at {key_path}") from None
        finally:
            passphrase = None
        try:
            if keys.public_key_b64(private.public_key()) != keys.public_key_b64(copy.owner_public_key):
                raise JoinError(f"the key at {key_path} is not the one this copy was made with; nothing was signed")
            return [keys.sign(private, data) for data in datas]
        finally:
            private = None
    raise JoinError("the passphrase was wrong three times; nothing was signed. Run the same command again")


def sign_slip_with_owner_key(key_path: Path, copy: Copy, name: str, data: bytes) -> str:
    return sign_slips_with_owner_key(key_path, copy, name, [data])[0]


def person_slip_matches(copy: Copy, name: str, data: dict) -> bool:
    """True when the copy already holds the GitHub slip this request asks for (an earlier run signed it and
    stopped before the helper's slip was in): the same person, key, copy and login."""
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(data["person"])
    return (slip is not None and slip.form == "github" and slip.is_login(data["github"]) and slip.copy == name
            and slip.key is not None and keys.public_key_b64(slip.key) == data["person_key"]
            and len(book.history(data["person"])) == 1)


def github_person_slip(copy: Copy, home: JoinHome, state: dict, name: str, data: dict, fingerprint: str | None = None,
                       git_url: str | None = None, answers=None):
    """The owner's side of a request for a GitHub person: refuse a name in use, read the login's `Relate `
    key from GitHub, show its fingerprint and ask the owner to compare it by voice, video or in person,
    warn when the login cannot reach the project's repo. Returns the unsigned GitHub-form slip text (None
    when the copy already holds that very slip) and the GitHub user. Every refusal is a JoinError."""
    person = data["person"]
    held = person_slip_matches(copy, name, data)
    if not held:
        book, _errors = copy_mod.load_slipbook(copy)
        if book.history(person) or person in names_in_use(home, copy, state) - {name}:
            raise JoinError(f"the name {person} is already used by a person, copy or helper here, so nothing was "
                            f"signed. Ask the joiner to run join again with another --person NAME (and delete "
                            f"{home.requests / (name + '.json')}), then `join invite --name {name}`.")
    if held:   # an earlier run signed her slip and stopped before the helper's: nothing new is signed for her
        say(f"The slip for {person} is already installed in this copy; nothing new is signed for {person}.")
        return None, None
    from_app = answers is not None   # the app cannot ask; a terminal can
    if answers is None:
        need_terminal("check the key's fingerprint")
        answers = TerminalAnswers()
    try:
        user = githubkeys.read_user(data["github"])
        if git_url is not None:
            start.admit_collaborator(user.login, git_url, from_app)   # git mode: a collaborator of the repo, or not admitted (the app cannot ask: it goes on and says so)
        found = githubkeys.read_relate_keys(user.login)
        if not found:
            raise JoinError(f"{user.login} has no Relate key on GitHub; {person} signs in with GitHub in the "
                            "desktop app first, then run `join invite` again. Nothing was admitted")
        chosen = githubadmit.choose_relate_key(user.login, found, fingerprint)
    except (githubkeys.GitHubError, githubadmit.AdmitError) as e:
        raise JoinError(f"{e}. Nothing was admitted") from None
    say(f"{user.login}'s key for {person}: {chosen.title}")
    say(f"The key's fingerprint:  {chosen.fingerprint}")
    if not answers.fingerprint(name, user, chosen, data):
        # stand-in words (picks page)
        raise Refused("Not confirmed. Nothing was admitted.", name)
    if git_url is None:
        start.warn_repo_access(user.login, start.project_of(Path.cwd()))
    try:
        text = slips.github_slip_text(person, data["person_key"], name, user.login, user.id, chosen.key, 1,
                                      copy.kinds)
        slips.parse_slip(text.encode("utf-8"), kinds=copy.kinds)
    except slips.SlipError as e:
        raise JoinError(f"the slip for {person} cannot be made: {e}. Nothing was admitted") from None
    return text.encode("utf-8"), user


def pending_person_request(home: JoinHome, copy: Copy, name: str, invite: str, kinds_sha256: str,
                           owner_b64: str):
    """The request in `joins/` when it is a good one for this invite that asks for a GitHub person whose slip
    this copy does not hold yet; else None."""
    try:
        raw = read_small(home.requests / f"{name}.json")
        if raw is None:
            return None
        data, _key = request_problem(raw, name, invite, kinds_sha256, owner_b64)
    except JoinError:
        return None
    if "github" not in data or person_slip_matches(copy, name, data):
        return None
    return data


def cmd_invite(args) -> int:
    start.check_wait_seconds(args.wait_seconds)
    if args.person and not args.github:
        raise JoinError("--person goes with --github (the name for the person who signs with that GitHub login); "
                        "nothing was made")
    if args.github is not None and not githubkeys.is_login(args.github):
        raise JoinError(f"{args.github!r} is not a GitHub login (1 to 39 letters, digits and single hyphens); "
                        "nothing was made")
    if args.github and not args.person:
        raise JoinError("--github needs --person NAME, the name the team will know them by (a name nobody on the "
                        "team has); nothing was made")
    if args.events != args.owner_key_stdin:
        raise JoinError("--events and --owner-key-stdin go together (the app answers the questions and gives the "
                        "owner key on stdin); nothing was made")
    home, saved, key_path = owner_home(args)
    pub_path = key_path.parent / "owner.pub" if key_path else None
    if args.events:   # the owner key comes on stdin; a file here is only looked at to say what it is
        key_file_state = key_file_kind(key_path) if key_path else "none"
        answers = EventsAnswers(key_file_state)
        if pub_path is not None and not pub_path.exists():
            pub_path = None
    else:
        start.check_owner_key(key_path)
        answers = TerminalAnswers()
    if not start.check_copy(home, saved["copy"], pub_path):
        raise JoinError(f"{home.copy} holds no copy; nothing was made")
    git_url = saved.get("git_url") if saved.get("share") == "git" else None
    if saved.get("share") == "git" and (not git_url or start.bridge_pid(home) is None):
        raise JoinError(f"this kit shares through git, but its bridge is not running, so the request could not "
                        f"reach this machine. Run {script_command(start.START_SCRIPT)} again (it starts the "
                        "bridge again), then this. Nothing was made")
    copy = Copy.open(home.copy)
    state = read_owner_state(home)
    name = pick_name(args, home, saved, copy, state)
    if args.github:   # the teammate's `join` refuses these, so they are refused here, before a line is printed
        start.check_person(args.person)
        if args.person in (name, name + HELPER_SUFFIX):
            raise JoinError(f"The person {args.person} cannot share a name with the copy that carries them; name the "
                            f"copy another way with --name. Nothing was made")
    helper = name + HELPER_SUFFIX
    kinds_sha = copy.kinds.sha256
    entry = state["invites"].get(name)
    sharing = sync.SlipSharing()

    exchange(copy, home.shared, sharing)
    person_only = False
    if entry is not None and (entry.get("admitted") or helper_slip_in(copy, helper)):
        if pending_person_request(home, copy, name, entry["invite"], kinds_sha,
                                  keys.public_key_b64(copy.owner_public_key)) is None:
            if not entry.get("admitted"):
                entry.update(admitted=True, admitted_at=now_utc())
                save_entry(home, name, entry)
            say(f"{name} is already admitted (its helper slip is in this copy and in the shared folder). "
                "Nothing new was admitted.")
            event("admitted", copy=name, person=entry.get("person"), github=entry.get("github"), already=True)
            return 0
        person_only = True   # the machine joined earlier; its request now asks for a GitHub person too
    if entry is None:
        entry = state["invites"][name] = {"invite": secrets.token_hex(8), "kinds_sha256": kinds_sha,
                                          "created_at": now_utc(), "admitted": False}
        if args.github:
            entry.update(github=args.github, person=args.person)
        save_entry(home, name, entry)
    elif args.github and not entry.get("admitted") and not person_only:
        if entry.get("github") and entry["github"].lower() != args.github.lower():
            raise JoinError(f"the invite for {name} was made for the GitHub login {entry['github']}, not "
                            f"{args.github}; nothing was changed")
        if entry.get("github") is None:
            entry.update(github=args.github, person=args.person)
            save_entry(home, name, entry)
    invite = entry["invite"]
    code = make_code(copy.owner_public_key, kinds_sha, name, invite, git_url, saved.get("branch_prefix"),
                     **team_release_fields(copy))

    install = install_line(code, name, entry) if switches.is_on("join_paths", copy.root) else None
    event("invite", code=code, join_line=invite_line(code, name, entry), install_line=install, copy=name,
          github=entry.get("github"), person=entry.get("person"), already_admitted_as_machine=person_only)
    if person_only:
        say(f"{name} is already admitted as a machine; its request now also asks to admit a person.")
    else:
        say(f"To add the machine {name}, run this on that machine, in the project's folder (its All-Nighter must be on "
            "the same release as this machine's):")
        say("")
        say(f"  {invite_line(code, name, entry)}")
        say("")
        if switches.is_on("join_paths", copy.root):
            say(WORDS["install_lead"])
            say("")
            say(f"  {install_line(code, name, entry)}")
            say("")
            if entry.get("github"):
                try:
                    publish_invite(home.shared, code, entry, saved.get("person"))
                    say(WORDS["invite_file"].format(login=entry["github"]))
                except (JoinError, OSError) as e:
                    say(WORDS["invite_file_failed"].format(why=str(e).rstrip(".")))
        say("The code holds nothing secret: this machine's public key, the kinds file's fingerprint, the new "
            "name and an invite number. Give it to the other machine yourself, straight from you (a chat message "
            "or typed in). Whoever controls the code chooses which owner the new machine trusts, so a code that "
            "came from anywhere else must not be used.")
        if git_url is not None:
            # stand-in words (picks page)
            say(f"The code also holds the repo address ({git_url}); the machine must run this in a clone of that "
                f"repo, or with no project folder (--no-project; the install line does). Everything else travels on the "
                f"branches {saved.get('branch_prefix') or LEGACY_PREFIX}* of that repo, by the bridge (it keeps {home.shared} in step).")
        else:
            say(f"Everything else travels through the shared folder ({home.shared}), by the bridge or any synced folder.")
        say(f"Waiting for {name}'s request. Press Ctrl-C to stop; `join invite --name {name}` carries on.")
    event("waiting", copy=name)

    raw, data, key = wait_for_request(home, name, invite, kinds_sha, args.wait_seconds,
                                      keys.public_key_b64(copy.owner_public_key))
    key_id = data["key_id"]   # worked out again by `request_problem` from the request's own fields
    login_problem(data, args.github or entry.get("github"), home, name)
    person_problem(data, entry.get("person"), home, name)
    if "github" in data:
        start.check_helpers(start.project_of(Path.cwd()), {p for p in (start.up_pid(copy.root),) if p})
        who = f", for the person {data['person']} with the GitHub account {data['github']},"
    else:
        who = ""
    answers.key_id(name, who, key_id, data, home.requests / f"{name}.json")
    person_text, github_user = None, None
    if "github" in data:
        person_text, github_user = github_person_slip(copy, home, state, name, data, args.key_fingerprint, git_url,
                                                      answers if args.events else None)
    answers.finish_checks(data)
    again = read_small(home.requests / f"{name}.json")
    if again != raw:
        raise JoinError(f"The request from {name} changed while you were answering, so nothing was admitted. Run "
                        f"`join invite --name {name}` again and compare the key id it shows.")
    jobs = []   # the person's slip, when there is one, goes first: the helper's slip is the mark of "admitted"
    if not person_only:
        text = start.helper_slip_text(helper, data["key"], name, hooks.SLIP_LINES)
        slips.parse_slip(text, kinds=copy.kinds)   # an unusable slip is found before the passphrase is asked
        jobs.append((helper, text))
    if person_text is not None:
        jobs.insert(0, (data["person"], person_text))
    sigs = answers.sign(key_path, copy, name, [t for _n, t in jobs])
    for (who, slip_text), sig in zip(jobs, sigs):
        try:
            copy_mod.install_slip(copy, slip_text, sig)
        except slips.SlipError as e:
            raise JoinError(f"the slip for {who} was not installed: {e}") from None
    exchange(copy, home.shared, sharing)
    entry.update(admitted=True, admitted_at=now_utc(), key_id=key_id)
    if "github" in data:
        entry.update(person=data["person"], github=data["github"])
    save_entry(home, name, entry)
    event("admitted", copy=name, person=data.get("person"), github=data.get("github"), already=False)
    if person_only:
        say(f"Signed and installed the slip for {data['person']} (GitHub account {github_user.login}), and put it "
            f"in {home.slips}.")
    elif person_text is not None:
        say(f"Signed and installed the slips for {helper} and for {data['person']} (GitHub account "
            f"{github_user.login}), and put them in {home.slips}.")
    else:
        say(f"Signed and installed the slip for {helper}, and put it in {home.slips}.")
    say(f"A running `up` on this machine takes the new slip in by itself; nothing needs restarting. {name} "
        "installs it from the shared folder and starts when the bridge has carried it over.")
    return 0


def shared_files_there(main: Path) -> bool:
    """The project already has the shared hook files with our entries: the launcher and `.claude/settings.json`."""
    return (main / hooks.LAUNCHER_PATH).is_file() and hooks.shared_present(main, hooks.SHARED_SETTINGS)


def join_hooks(project: Path, copy_root: Path, person: str, mode: str) -> None:
    """join's hooks step. The project's committed shared hook files are the owner's to change: where they are
    there only this clone's kit file is written (with one line when they are older than the code's groups);
    they are written only when missing."""
    try:
        _join_hooks(project, copy_root, person, mode)
    finally:
        for line in hooks.statusline_sync(project, copy_root):  # on this laptop, whatever the committed files say
            say(line)


def _join_hooks(project: Path, copy_root: Path, person: str, mode: str) -> None:
    if start.hooks_in_place(project, copy_root, person, mode):
        return
    main = hooks.worktrees(project)[0]
    if shared_files_there(main):
        hooks.write_kit(main, copy_root, person, mode)
        if not hooks.shared_current(main, hooks.SHARED_SETTINGS, False, copy_root):
            say("The project's committed hook files do not match this code and this run's switches (they have fewer moments "
                "than this laptop's switches want, or more), so only this clone's kit file was written; the next `start` run "
                "with these switches rewrites the committed files, and until then helpers here run the moments the files have.")
        rows = start.hook_rows(project)
        say(f"Wrote this clone's kit file: {sum(1 for r in rows if r['installed'])} of {len(rows)} working folder(s) covered.")
    else:
        changed = start.install_hooks(project, copy_root, person, mode)
        rows = start.hook_rows(project)
        say(f"Installed the hooks: {sum(1 for r in rows if r['installed'])} of {len(rows)} working folder(s) covered.")
        for line in start.commit_note(hooks.worktrees(project)[0], changed):
            say(line)


# ---- the joining machine: `join CODE` ----------------------------------------------------------------------

def in_git_repo(folder: Path) -> bool:
    try:
        return subprocess.run(["git", "-C", str(folder), "rev-parse", "--git-dir"], capture_output=True,
                              check=False).returncode == 0
    except OSError:
        return False


def joiner_home(args, project: Path | None) -> JoinHome:
    default = projectless_home() if project is None else start.default_home(project)
    home = JoinHome(Path(args.home).expanduser().resolve() if args.home else default)
    if home.state.exists():
        raise JoinError(f"{home.root} belongs to a kit that `start` made (the owner's machine); join needs a home of "
                        "its own: give --home with a new folder. Nothing was changed")
    return home


def check_existing_copy(home: JoinHome, code: dict) -> bool:
    """True when this home already holds the copy the code names; False when there is none. A copy of
    another team, another name or another kinds file is never touched."""
    toml_path = home.copy / "copy.toml"
    if not toml_path.exists():
        return False
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        theirs = (home.copy / "owner.pub").read_text().strip()
    except (OSError, ValueError):
        raise JoinError(f"{home.copy} cannot be read; nothing was changed") from None
    if theirs != code["owner_b64"]:
        raise JoinError(f"{home.root} already holds a copy of a different team (it trusts another owner key than "
                        "the one in this code), so nothing was changed. Use --home with a new folder for this "
                        "team, or check that the code came from your owner")
    if data.get("name") != code["copy"]:
        raise JoinError(f"{home.root} holds the copy {data.get('name')!r}, not {code['copy']!r}; nothing was "
                        "changed. Use --home with a new folder to join as another machine")
    if data.get("kinds_sha256") != code["kinds_sha256"]:
        raise JoinError(f"the copy at {home.copy} was made with another kinds file than the code's; nothing was "
                        "changed. Use --home with a new folder")
    return True


def request_bytes(code: dict, helper_b64: str, key_id: str, old: bytes | None, github: dict | None = None) -> bytes:
    """The join request's text: kept as it is when it already says the same thing (a second run changes
    nothing), else made fresh."""
    fields = {"copy": code["copy"], "helper": code["copy"] + HELPER_SUFFIX, "key": helper_b64, "key_id": key_id,
              "kinds_sha256": code["kinds_sha256"], "invite": code["invite"], **(github or {})}
    if old is not None:
        with contextlib.suppress(ValueError, UnicodeDecodeError, AttributeError):
            current = json.loads(old.decode("utf-8"))
            if (all(current.get(k) == v for k, v in fields.items()) and isinstance(current.get("made_at"), str)
                    and (github is not None or not any(f in current for f in GITHUB_FIELDS))):
                return old
    return (json.dumps({**fields, "made_at": now_utc()}, indent=2, sort_keys=True) + "\n").encode("utf-8")


def person_for(args, saved: dict | None, copy_name: str) -> str:
    if saved and args.person and args.person != saved["person"] and not args.github:
        raise JoinError(f"this machine joined as {saved['person']!r}, so {args.person!r} cannot be used with it; "
                        "nothing was changed")
    person = args.person or (saved or {}).get("person")
    if person is None:
        m = PERSON_OF_COPY.fullmatch(copy_name)
        if m:
            person = m["person"]
        elif EVENTS is not None:
            raise JoinError(WORDS["needs_person"])
        else:
            need_terminal("ask your name")
            person = ask("Your name, for the hooks (lowercase, like jonathan): ")
    return start.check_person(person)


def own_slip_state(copy: Copy, helper: str, helper_b64: str) -> bool:
    """True when the owner's slip for this machine's helper is installed and names this machine's key and
    copy; False when it has not arrived; a slip that names another key is a stop."""
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(helper)
    if slip is None:
        return False
    if slip.copy != copy.name or slip.key is None or keys.public_key_b64(slip.key) != helper_b64:
        raise JoinError(f"the owner's slip for {helper} names another key or copy than this machine's. Nothing "
                        "was started. Tell the owner: the request they admitted is not this machine's")
    return True


def person_slip_state(copy: Copy, github: dict) -> bool:
    """True when the owner's GitHub slip for the person is installed and names this machine's carrier key,
    this copy and this login; False when it has not arrived; a slip that names anything else is a stop."""
    person = github["person"]
    book, _errors = copy_mod.load_slipbook(copy)
    slip = book.current(person)
    if slip is None:
        return False
    if (slip.copy != copy.name or slip.key is None or keys.public_key_b64(slip.key) != github["person_key"]
            or slip.form != "github" or not slip.is_login(github["github"])):
        raise JoinError(f"the owner's slip for {person} names another key, copy or GitHub account than this "
                        "machine's. Nothing was started. Tell the owner: the request they admitted is not this "
                        "machine's")
    return True


def wait_for_own_slip(copy: Copy, home: JoinHome, helper: str, helper_b64: str, seconds: float, again: str,
                      github: dict | None = None) -> None:
    sharing = sync.SlipSharing()
    end = time.monotonic() + seconds
    interrupted = False
    try:
        while True:
            exchange(copy, home.shared, sharing)
            if own_slip_state(copy, helper, helper_b64) and (github is None or person_slip_state(copy, github)):
                return
            if time.monotonic() >= end:
                break
            time.sleep(POLL)
    except KeyboardInterrupt:
        interrupted = True
    lacking = []
    if not own_slip_state_quiet(copy, helper, helper_b64):
        lacking.append(f"the machine's helper {helper}")
    if github is not None and not own_slip_state_quiet(copy, helper, helper_b64, github) and not lacking:
        lacking.append(f"the person {github['person']}")
    running = start.up_pid(home.copy) is not None
    raise StoppedWaiting(f"Stopped waiting for the owner's slip for {' and '.join(lacking) or 'this machine'}. "
                         + ("This machine's `up` is still running as it was; nothing is half done. " if running else
                            "Nothing is running yet and nothing is half done. ")
                         + f"Run the same command again to carry on: {again}", interrupted)


def parse_answers(given: list[str] | None) -> dict:
    """`--answer KEY=yes|no` (repeatable, the last one for a key wins) as {key: "yes"|"no"}; anything else is refused."""
    answers = {}
    for item in given or []:
        key, _, value = item.partition("=")
        if key not in ANSWER_KEYS or value not in ("yes", "no"):
            raise JoinError(WORDS["bad_answer"].format(given=item))
        answers[key] = value
    return answers


def join_opencode(project: Path, home: JoinHome, state: dict, person: str, mode: str, again: str | None = None,
                  answers: dict | None = None, offers: list | None = None) -> bool:
    """join's OpenCode step. Our plugin committed in the project is all OpenCode needs (the kit file join already
    wrote): nothing more. Where it is absent and OpenCode is found on this laptop, asked once on a terminal (the
    answer kept in `state["opencode_hooks"]`); yes writes only the plugin file and its exclude line, a missing
    committed file and never a rewrite of the owner's files. An `--answer opencode=...` is used as if typed, with or
    without a terminal; with no terminal and no answer, a question not asked is added to `offers` (for `--events`).
    True when `state` changed."""
    main = hooks.worktrees(project)[0]
    plugin = hooks.opencode_plugin_state(main)
    if plugin in ("current", "older") or state.get("opencode_hooks") == "no":
        return False
    if plugin == "foreign":
        # stand-in words (picks page)
        say(f"{main / hooks.OPENCODE_PLUGIN_PATH} is a file that is not ours, so the OpenCode plugin was not written.")
        return False
    given = (answers or {}).get("opencode")
    answered_now = state.get("opencode_hooks") != "yes"   # written because of an answer this run, not a kept one
    if state.get("opencode_hooks") != "yes":
        why = start.opencode_found(project)
        if why is None:
            return False
        if given is None and not (sys.stdin.isatty() and sys.stdout.isatty()):
            # (`hooks install --shared` would rewrite the files the owner committed, which join never does: join, run
            # again in a terminal, asks and writes only the plugin file)
            # stand-in words (picks page)
            say(f"Not asked (no terminal): OpenCode was found in this project ({why}). To be asked, and to install "
                f"the plugin for OpenCode, run this again in a terminal: {again or 'the join command you ran'}")
            if offers is not None:
                path = str(main / hooks.OPENCODE_PLUGIN_PATH)
                offers.append({"key": "opencode", "kind": "opencode", "why": why, "file": path,
                               "text": WORDS["opencode_question"].format(why=why) + " " + WORDS["opencode_file"].format(path=path)})
            return False
        answer = given if given is not None else ask(WORDS["opencode_question"].format(why=why) + " (yes/no) ")
        state["opencode_hooks"] = "yes" if answer.lower() in ("yes", "y") else "no"
        if state["opencode_hooks"] == "no":
            return True
    wrote = hooks.write_opencode_plugin(main)
    if wrote:
        # stand-in words (picks page)
        say(f"Wrote the OpenCode plugin. {start.commit_note(main, [hooks.OPENCODE_PLUGIN_PATH])[0]}")
        if answered_now:
            path = str(main / hooks.OPENCODE_PLUGIN_PATH)
            event("wrote", text=WORDS["wrote_plugin"].format(path=path), files=[path])
    return True


def sentences_not_asked(project: Path, state: dict, filename: str, suffix: str = "", key: str = "sentences",
                        note: str = "") -> dict | None:
    """The `offer` event (answered by `--answer KEY=...`) for the standing sentences of `filename` that
    `start.offer_sentences` could not ask (no terminal) and so left unanswered in `state`; None when none is left
    or the file cannot be read. `note` is added to the text."""
    todo = [item for item in start.SENTENCES if not state.get(item[0] + suffix)]
    path = project / filename
    try:
        if path.exists():
            path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not todo:
        return None
    what = "these sentences" if len(todo) > 1 else "this sentence"
    words = WORDS["sentences_add" if path.exists() else "sentences_create"].format(what=what, path=path)
    return {"key": key, "kind": "sentences", "text": f"{words} {note}".strip(), "file": str(path),
            "sentences": [item[1] for item in todo]}


def sentences_in_file(project: Path, state: dict, filename: str, suffix: str, key: str, answers: dict | None,
                      offers: list | None) -> bool:
    """`start.offer_sentences` for one file, answered only by its own `--answer KEY` (`sentences` for `CLAUDE.md`,
    `sentences_agents` for `AGENTS.md`); with no terminal and no answer the sentences not asked go to `offers`.
    A file the sentences were written to because of the answer is told as a `wrote` event."""
    given = (answers or {}).get(key)
    before = {item[0]: state.get(item[0] + suffix) for item in start.SENTENCES}
    changed = start.offer_sentences(project, state, start.SENTENCES, filename, suffix, answer=given)
    if given is None and offers is not None and (item := sentences_not_asked(project, state, filename, suffix, key)):
        offers.append(item)
    added = [item[1] for item in start.SENTENCES if before[item[0]] != "added" and state.get(item[0] + suffix) == "added"]
    if added:
        path = str(project / filename)
        what = "the sentences" if len(added) > 1 else "the sentence"
        event("wrote", text=WORDS["wrote_sentences"].format(what=what, path=path), files=[path])
    return changed


def join_sentences(project: Path, state: dict, answers: dict | None = None, offers: list | None = None) -> bool:
    """The standing sentences join offers, as start does: `CLAUDE.md` (answer `sentences`), and `AGENTS.md`
    (answer `sentences_agents`) when OpenCode is in place (our plugin committed, or wanted here) and the project
    has one. Each answer applies only to its own file. With no terminal and no answer each file's sentences not
    asked are added to `offers`; the `AGENTS.md` ones too when the OpenCode question was offered and a yes to it
    would make `AGENTS.md` wanted, so the person can answer both in one go. True when `state` changed."""
    changed = sentences_in_file(project, state, "CLAUDE.md", "", "sentences", answers, offers)
    main = hooks.worktrees(project)[0]
    opencode = state.get("opencode_hooks") == "yes" or hooks.opencode_plugin_state(main) in ("current", "older")
    if start.agents_offer_wanted(project, {"opencode_hooks": "yes" if opencode else state.get("opencode_hooks")}):
        changed = sentences_in_file(project, state, "AGENTS.md", "_agents", "sentences_agents", answers, offers) or changed
    elif (offers is not None and any(o["key"] == "opencode" for o in offers) and "sentences_agents" not in (answers or {})
          and start.agents_offer_wanted(project, {"opencode_hooks": "yes"})
          and (item := sentences_not_asked(project, state, "AGENTS.md", "_agents", "sentences_agents", WORDS["agents_only_if"]))):
        offers.append(item)
    return changed


# What git and ssh say when this laptop's git has no sign-in that reaches the host (it is checked first), and when it is
# signed in but the repo is not found or refused for that sign-in (the person is not added to the repo yet).
NOT_SIGNED_IN = ("permission denied (publickey", "could not read username", "could not read password",
                 "authentication failed", "terminal prompts disabled", "host key verification failed",
                 "invalid username or password", "bad credentials")
NOT_ADDED = ("repository not found", "returned error: 403", "returned error: 404", "access denied",
             "does not appear to be a git repository", "' not found")


REWRITE_KEY = r"^(url\..*\.(push)?insteadof|remote\..*\.(push)?url)$"


def find_rewrite(https_url: str, config=()):
    """The address change git would apply to this address, or None: `(kind, target, base)`. Kinds: `insteadOf` and
    `pushInsteadOf` for the longest matching `url.<base>.insteadOf` (applied to every use of the address) or
    `url.<base>.pushInsteadOf` (applied only to pushes), where the setting's value is a prefix of the address (git's rule), the
    target being the address after the change; `url` and `pushurl` for a saved remote named by the address itself
    (`remote.<address>.url` or `.pushurl`: git takes an address on the command line as the name of a saved remote, and only
    the exact same text names it, with or without a trailing slash or `.git` it is another name), the target being the setting's
    value. Read at every level git reads in the same environment (system, global, the `config` settings kept for the project).
    Offline."""
    try:
        done = subprocess.run(["git", "config", "-z", "--get-regexp", REWRITE_KEY], capture_output=True, timeout=30,
                              stdin=subprocess.DEVNULL, env=start.git_env(config))
    except (OSError, subprocess.SubprocessError):
        return None
    best = None
    for entry in done.stdout.decode("utf-8", "replace").split("\0"):
        key, sep, value = entry.partition("\n")
        if not sep:
            continue
        if key.lower().startswith("remote."):
            name, _dot, variable = key[7:].rpartition(".")
            if name == https_url and value.rstrip("/") != https_url.rstrip("/"):   # set to the address itself: changes nothing
                return ("pushurl" if variable.lower() == "pushurl" else "url", value, name)
            continue
        if not key.lower().startswith("url.") or not https_url.startswith(value):
            continue
        base, _dot, variable = key[4:].rpartition(".")
        if base + https_url[len(value):] == https_url:
            continue   # a rewrite to the same address changes nothing
        kind = "pushInsteadOf" if variable.lower() == "pushinsteadof" else "insteadOf"
        if best is None or len(value) > best[0]:
            best = (len(value), kind, base + https_url[len(value):], base)
    return None if best is None else (best[1], best[2], best[3])


def check_repo_sign_in(url: str, config=(), prefix: str = LEGACY_PREFIX) -> None:
    """Before anything is made: this laptop's git (its own sign-in: credential helpers, ssh keys; nothing is printed or
    kept) must reach the repo. A JoinError, one plain line, when it cannot: the first when git has no sign-in that
    reaches the host (also when the two cannot be told apart), the second when it is signed in but the repo is not
    found or refused for that sign-in. `config` (`KEY=VALUE` git settings) is given to git."""
    try:
        done = subprocess.run(["git", "ls-remote", "--heads", "--", url, f"refs/heads/{prefix}*"], capture_output=True,
                              timeout=60, stdin=subprocess.DEVNULL, env=start.git_env(config))
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is not None and done.returncode == 0:
        return
    said = "" if done is None else done.stderr.decode("utf-8", "replace").lower()
    if said and not any(x in said for x in NOT_SIGNED_IN) and any(x in said for x in NOT_ADDED):
        # stand-in words (picks page)
        raise JoinError(f"git on this Mac is signed in, but {url} was not found or was refused for that sign-in: "
                        "the owner may not have added you to the repo yet. Ask the owner to add you on GitHub (the repo's "
                        "Settings, then Collaborators), then run the same join line again. Nothing was made")
    # stand-in words (picks page)
    raise JoinError(f"git on this Mac cannot reach {url}: it has no GitHub sign-in, or the owner has not added you to the "
                    "repo yet. Ask the owner to add you on GitHub (the repo's Settings, then Collaborators). Then sign git in "
                    "on this Mac once, for example with GitHub's `gh` tool "
                    "(https://cli.github.com, then run `gh auth login`), and run the same join line again. Nothing was made")


def release_gate(code: dict) -> int | None:
    """When the code names the owner's release and this kit is at another, nothing is made: with `--events` one
    `release` event (`team` and `have` are releases, `words` is what the app shows beside its Update button), else the
    same words and the line that updates this kit; the answer is exit status 3. None when the kit is at the team's
    release, the code names none, or this folder cannot be named (not a git checkout)."""
    team = code.get("release")
    have = own_release()
    if team is None or have is None or release.same(team, have):
        return None
    words = WORDS["team_release"].format(team=release.words(team))
    if EVENTS is not None:
        event("release", team=team, have=have, words=words)
    else:
        say(words)
        say(WORDS["update_line"].format(line=f"{install_script_line()} --release {team}"))
        say("Nothing was made.")
    return 3


def cmd_join(args) -> int:
    start.check_wait_seconds(args.wait_seconds)
    answers = parse_answers(args.answer)
    code = parse_code(args.code)
    stop = release_gate(code)
    if stop is not None:
        return stop
    if args.github is not None and not args.person:
        raise JoinError("--github needs --person NAME, the name the team will know you by (a name nobody on the "
                        "team has, such as noor); nothing was made")
    ours = hashlib.sha256(TEAM_KINDS.read_bytes()).hexdigest()
    if ours != code["kinds_sha256"]:
        raise JoinError(WORDS["other_version"])
    git = code["transport"] == "git"
    no_project = args.no_project
    if not no_project and switches.is_on("join_paths") and not in_git_repo(Path.cwd()):
        no_project = True
        if not git:
            say(WORDS["no_repo"])
    project = None if no_project else start.project_of(Path.cwd())
    git_url = None
    if git and project is None:   # no project folder: the code's own address, this laptop's own git sign-in
        git_url = code["repo"]
    elif git:   # the code is for the owner's repo: the project here must be a clone of it
        try:
            origin = start.project_origin(project)
        except StartError:
            origin = None
        relation = start.repo_relation(origin, code["repo"]) if origin is not None else "different"
        if relation == "different":
            raise JoinError(f"this code is for the repo {code['repo']}, but this project folder's origin is "
                            f"{origin or 'not set'}; run join in a clone of that repo. Nothing was made")
        if relation == "other-host":   # the same owner and repo name behind two addresses: only the person can tell
            need_terminal("answer whether these two addresses are the same repo")
            say(f"The code's repo is {code['repo']} and this project folder's origin is {origin}: the same owner and "
                "repo name at different hosts (an ssh alias set up only in ~/.ssh/config looks like this).")
            if ask("Are they the same repo? Type yes to carry on: ").lower() != "yes":
                raise JoinError("Not carried on: the two addresses were not confirmed to be one repo. Nothing was made")
        git_url = origin   # after the check, this machine's own form of the address is the one it uses
    home = joiner_home(args, project)
    saved = read_json(home.join)
    if saved is not None and saved.get("role") != "joiner":
        raise JoinError(f"{home.join} is not a joining machine's file; nothing was changed")
    if saved and no_project and saved.get("project") is not None:
        raise JoinError(WORDS["no_project_had"].format(home=home.root, project=saved["project"]))
    if saved and not no_project and "project" in saved and saved["project"] is None:
        raise JoinError(WORDS["project_had"].format(home=home.root))
    if saved and not no_project and saved.get("project") != str(project):
        raise JoinError(f"{home.root} belongs to the project at {saved.get('project')}; nothing was changed")
    if saved and (saved.get("share") or "folder") != code["transport"]:
        raise JoinError(f"this machine joined through {'git' if saved.get('share') == 'git' else 'a folder'}, "
                        f"and this code is for {'git' if git else 'a folder'}; nothing was changed. Use --home "
                        "with a new folder")
    name, helper = code["copy"], code["copy"] + HELPER_SUFFIX
    copy_exists = check_existing_copy(home, code)
    home_id = None
    prefix = LEGACY_PREFIX
    if git:   # fetch first: a copy name another home already uses on the remote is refused, before anything is made
        home_id = (saved or {}).get("home_id") or start.new_home_id()
        prefix = (saved or {}).get("branch_prefix") or code["prefix"] or LEGACY_PREFIX   # a rerun keeps what the home first used
        git_url = (saved or {}).get("git_url") or git_url   # a rerun keeps the address it first used
        if args.app_permission or (saved or {}).get("git_permission") == "app":   # the flag is still accepted; it changes nothing
            # stand-in words (picks page)
            say(WORDS["own_git_access"].format(app=DISPLAY_NAME))
        # read once, shown, kept; later runs keep them (no project folder: none, git's own settings are used)
        git_config = (list((saved or {}).get("git_config") or []) if project is None
                      else start.git_settings_step(project, saved))
        git_config_used = git_config
        if saved is None:   # only the run that makes the copy
            check_repo_sign_in(git_url, git_config_used, prefix=prefix)   # before anything is made: git must be signed in and allowed to read the repo
            start.check_copy_name_free(git_url, name, home_id,
                                       "If it is not yours, stop here and ask the owner for a new code with another --name.", git_config_used, prefix)
        publish = start.publish_step(git_url, (saved or {}).get("publish"), start.bridge_blocked(home),
                                     also=(code["repo"],), prefix=prefix)   # public or unknown: asked, once, before anything is pushed
    person = person_for(args, saved, name)
    login = args.github
    if saved and saved.get("github") and login is not None and login.lower() != saved["github"].lower():
        raise JoinError(f"this machine joined with the GitHub account {saved['github']}, so {login} cannot be "
                        "used with it; nothing was changed")
    login = login or (saved or {}).get("github")
    if login is not None and not githubkeys.is_login(login):
        raise JoinError(f"{login!r} is not a GitHub login (1 to 39 letters, digits and single hyphens); "
                        "nothing was changed")
    if login is not None and person in (name, helper):
        raise JoinError(f"the person {person!r} would be the same as the copy or its helper: give --person NAME "
                        "with the person's own name; nothing was changed")
    mode = args.mode or (saved or {}).get("mode") or start.DEFAULT_MODE

    # -- make: the copy, the helper's key, the request --
    home.root.mkdir(parents=True, exist_ok=True)
    os.chmod(home.root, 0o700)
    home.shared.mkdir(exist_ok=True)
    home.logs.mkdir(exist_ok=True)
    if git:
        start.write_publish(home, publish)
    if not copy_exists:
        pub_path = home.root / "owner.pub.incoming"
        keys.save_public_key(code["owner_public"], pub_path)
        try:
            copy_mod.init_copy(home.copy, name, pub_path, TEAM_KINDS)
        except CopyError as e:
            raise JoinError(str(e)) from None
        finally:
            with contextlib.suppress(OSError):
                pub_path.unlink()
        say(f"Made the copy {name} at {home.copy}, trusting the owner key that is in the code "
            f"(key id {group4(keys.key_id(code['owner_public']))}).")
    copy = Copy.open(home.copy)
    helper_b64 = start.carrier_public_b64(copy, helper)
    teamrelease.write_marker(copy, helper, home.shared)   # this laptop's release, for the team to read
    github = None
    if login is not None:   # the person's own carrier key lives here, in this copy's `keys/`
        github = {"person": person, "person_key": start.carrier_public_b64(copy, person), "github": login}
    key_id = request_id(helper_b64, github, owner_b64=code["owner_b64"], invite=code["invite"], copy=name,
                        kinds_sha256=code["kinds_sha256"])
    request_path = home.requests / f"{name}.json"
    old = read_small(request_path)
    wanted = request_bytes(code, helper_b64, key_id, old, github)
    if wanted != old:
        atomic_write(request_path, wanted)
    state = {"version": 1, "role": "joiner", "project": None if project is None else str(project), "person": person, "copy": name,
             "helper": helper, "mode": mode, "home": str(home.root), "copy_dir": str(home.copy),
             "shared": str(home.shared), "invite": code["invite"],
             "owner_key_id": keys.key_id(code["owner_public"])}
    owner_copy = code["owner_copy"] or (saved or {}).get("owner_copy")
    if owner_copy:
        state["owner_copy"] = owner_copy   # whose release marker says which release the team is on
    if login is not None:
        state["github"] = login
    if git:
        state.update(share="git", home_id=home_id, git_url=git_url, git_config=git_config, git_store=str(home.plan),
                     publish=publish)
        if (saved or {}).get("branch_prefix") or code["prefix"] != LEGACY_PREFIX:
            state["branch_prefix"] = prefix   # kept only when it is not the old default: an older home's file stays as it was
    for key, *_ in start.SENTENCES:   # answers kept across runs: this state is rebuilt each run
        for kept in (key, key + "_agents"):
            if saved and saved.get(kept):
                state[kept] = saved[kept]
    if saved and saved.get("opencode_hooks"):
        state["opencode_hooks"] = saved["opencode_hooks"]
    if saved != state:
        write_json(home.join, state)
    say(f"Tell the owner this machine's key id: {group4(key_id)}")
    event("key_id", key_id=key_id, grouped=group4(key_id), copy=name, home=str(home.root), shared=str(home.shared),
          github=login, person=person)
    if github is not None:
        say(f"(This id covers the machine's key, the name {person}, your GitHub login {login} and your key, so "
            "the owner can tell if any of them was changed on the way.)")
        say(f"Open the desktop app on this Mac and sign in with GitHub as {login}. The owner will read your key's "
            "fingerprint to you by voice, video or in person; check it matches the one the app shows.")

    # -- git mode: the bridge, before this machine waits for its slips (the request and the slips travel by it) --
    bridge = None
    if git:
        bridge = start.bridge_pid(home)
        if bridge is None:
            bridge = start.start_bridge(home, name, home_id, git_url, git_config_used, prefix)
            say(f"Started the bridge to {git_url} (process id {bridge}).")

    # -- the owner's slip for this machine's helper --
    if args.request_only:   # the request is made; the owner's slips are neither waited for nor installed
        say(WORDS["requested"])
        event("requested")
        return 0
    again = (f"{script_command(JOIN_SCRIPT)} {args.code.strip()}" + (" --no-project" if no_project else "")
             + (f" --home {shell_quote(home.root)}" if args.home else ""))
    if not own_slip_state_quiet(copy, helper, helper_b64, github):
        say(f"Waiting for the owner to admit {name}: the owner's machine shows the key id and asks; the slip "
            f"comes back through {home.shared}. Press Ctrl-C to stop; the same command carries on.")
        event("waiting")
    wait_for_own_slip(copy, home, helper, helper_b64, args.wait_seconds, again, github)
    say(f"The owner's slip for {helper} is installed.")
    if github is not None:
        say(f"The owner's slip for {person} (GitHub account {login}) is installed.")
    event("admitted")

    # -- up, then the hooks --
    up = start.up_pid(home.copy)
    if up is None:
        marker = start.push_marker_path(home) if git else None
        up = (start_up_without_project(home, copy, helper, marker) if project is None
              else start.start_up(home, copy, helper, project, marker))
        say(f"Started up for {helper} (process id {up}).")
    stop = f"{script_command(JOIN_SCRIPT)} --stop --home {shell_quote(home.root)}"
    if project is None:   # no project folder: no hooks, no CLAUDE.md sentences, no status line
        say("")
        say(f"Ready. The machine {name} has joined the team's record for {person}.")
        say(WORDS["no_project_ready"])
        say(f"  The copy folder: {home.copy}")
        say(f"  up (All-Nighter): running, process id {up}")
        say(f"  Logs:            {home.logs}")
        say(f"To stop it (from any folder): {stop}")
        event("ready", copy_dir=str(home.copy), up_pid=up, project=None)
        return 0
    join_hooks(project, home.copy, person, mode)
    rows = start.hook_rows(project)
    offers: list | None = [] if EVENTS is not None else None   # what `--events` could not ask, for the app to ask
    changed = join_opencode(project, home, state, person, mode, again, answers, offers)
    changed = join_sentences(project, state, answers, offers) or changed
    if changed:
        write_json(home.join, state)
    opencode_have, _total = start.opencode_count(project)
    have = sum(1 for r in rows if r["installed"])
    say("")
    say(f"Ready. The machine {name} has joined the team's record for {person}.")
    say(f"  The copy folder: {home.copy}")
    say(f"  up (All-Nighter): running, process id {up}")
    if bridge is not None:
        say(f"  Bridge (git):    running, process id {bridge}; the team's plan travels on {prefix}* branches of {git_url}")
    say(f"  Hooks:           {have} of {len(rows)} working folders of {project} covered now, in {mode} mode")
    for line in start.uncovered_lines(rows):
        say(line)
    if opencode_have:
        say(start.opencode_closing_line(state))
    say(f"  Logs:            {home.logs}")
    say(f"To stop it (from any folder): {stop}")
    for item in offers or []:
        event("offer", **item)
    event("ready", copy_dir=str(home.copy), up_pid=up, project=str(project))
    return 0


def start_up_without_project(home: JoinHome, copy: Copy, helper: str, push_marker: Path | None = None) -> int:
    """`start.start_up` for a machine with no project folder: the same start and the same checks, but `up` gets no
    `--project` (`start.start_up` would fall back to the working folder, which is not this machine's project)."""
    log_path = home.logs / "up.log"
    offset = log_path.stat().st_size if log_path.exists() else 0
    proc = start.spawn([sys.executable, "-m", "gatekeeper", "up", str(home.copy), "--shared", str(home.shared),
                        "--helper", helper, *(["--push-marker", str(push_marker)] if push_marker is not None else [])],
                       log_path, home.root, drop=("ANTHROPIC_API_KEY",))

    def ready():
        if proc.poll() is not None:
            return True
        try:
            state = read_json(copy.state_path)
        except StartError:
            return False
        return bool(state and state.get("up") is True and start.is_started_up(state.get("pid"), proc)
                    and copy.socket_path.exists())

    try:
        start.wait_until(ready, 180)
    except BaseException:   # Ctrl-C included: `up` has no process id kept yet, so stop what was started
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
        raise
    running = start.up_pid(home.copy)
    if proc.poll() is not None or running is None or not start.is_started_up(running, proc):
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
        raise StartError(f"`up` did not start (log: {log_path}): {start.log_tail(log_path, offset)}")
    return running


def own_slip_state_quiet(copy: Copy, helper: str, helper_b64: str, github: dict | None = None) -> bool:
    with contextlib.suppress(JoinError):
        return own_slip_state(copy, helper, helper_b64) and (github is None or person_slip_state(copy, github))
    return False


def cmd_stop(args) -> int:
    """Stop this machine's `up` (and, in git mode, its bridge) by the rule in CLAUDE.md, and nothing else."""
    if args.home:
        home = JoinHome(Path(args.home).expanduser().resolve())
    elif args.no_project:
        home = JoinHome(projectless_home())
    else:
        home = JoinHome(start.default_home(start.project_of(Path.cwd())))
    if not home.root.is_dir():
        raise JoinError(f"nothing was started with this --home ({home.root}); nothing to stop")
    code = stop_up(home)
    if home.bridge.exists():
        code = max(code, start.stop_bridge(home, "bridge"))
    return code


def stop_up(home: JoinHome) -> int:
    try:
        state = read_json(home.copy / "state.json")
    except StartError as e:
        raise JoinError(f"up: {e}; stopped nothing of it") from None
    if not state or state.get("up") is not True:
        say("up: not running (its file does not say it is up).")
        return 0
    pid = start.up_pid(home.copy)
    if pid is None:
        say(f"up: its file says it is up, but process {state.get('pid')} is not that program running on "
            f"{home.copy}; stopped nothing of it. If it died, run the join command again.")
        return 1
    try:
        os.kill(pid, 15)
    except ProcessLookupError:
        pass
    except OSError as e:
        say(f"up: could not stop process id {pid} ({e.strerror or e}); stopped nothing more of it.")
        return 1
    if not start.wait_until(lambda: start.pid_gone(pid), 90):
        say(f"up: sent it a stop (process id {pid}) but it is still running; stopped nothing more of it.")
        return 1
    say(f"up: stopped (process id {pid}).")
    return 0


# ---- the command line -------------------------------------------------------------------------------------

def invite_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="join invite",
        description="On the owner's machine: print the line that adds a second machine, wait for its request, "
                    "and admit it after you compare its key id.")
    p.add_argument("--home", metavar="DIR", help="the owner's home (default: the one start made for this project)")
    p.add_argument("--key", metavar="PATH", help="the owner key (default: the one start used)")
    p.add_argument("--name", metavar="COPY", help=f"the new copy's name (default <person>-m2, -m3 ...; at most {NAME_MAX} characters)")
    p.add_argument("--github", metavar="LOGIN", help="the invite is for a person who signs with this GitHub login: the "
                   "line then carries --github and --person, and a request from another login is refused")
    p.add_argument("--person", metavar="NAME", help="with --github: the name the team will know the person by")
    p.add_argument("--key-fingerprint", metavar="FP", help="for a GitHub person: the fingerprint of the `Relate ` key "
                   "to admit, when the newest was not made in the last 30 minutes or there are several")
    p.add_argument("--wait-seconds", type=float, default=WAIT_SECONDS, metavar="N",
                   help=f"how long to wait for the other machine (default {WAIT_SECONDS})")
    p.add_argument("--events", action="store_true", help="for the desktop app (with --owner-key-stdin): one JSON object "
                   "per line on stdout, nothing else, and never a question in a terminal")
    p.add_argument("--owner-key-stdin", action="store_true", help="for the desktop app (with --events): the answers "
                   "come as JSON lines on stdin, then the owner key as one more line (docs/join.md)")
    return p


def key_store_words() -> str:
    return "this PC's Credential Manager" if start.oscompat.IS_WINDOWS else "this Mac's Keychain"   # stand-in words (picks page)


def join_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="join",
        description="On a second machine, in the project's folder: join the team's record with the code the "
                    "owner's `join invite` printed (`join invite --help` is the owner's side). Safe to run again.")
    p.add_argument("code", nargs="?", help="the code from the owner (rj1.…)")
    p.add_argument("--home", metavar="DIR", help="where this machine's copy, shared folder and logs live "
                   "(default under ~/.local/share/%s)" % start.PRODUCT_NAME)
    p.add_argument("--person", metavar="NAME", help="your name for the hooks (default: the name before -m in the copy name); "
                   "required with --github, as a name nobody on the team has")
    p.add_argument("--github", metavar="LOGIN", help="also be admitted as a person who signs with this GitHub "
                   "login in the desktop app (the owner reads its key's fingerprint to you; docs/join.md)")
    p.add_argument("--mode", choices=hooks.MODES, help=f"what the hooks do (default {start.DEFAULT_MODE}; kept)")
    p.add_argument("--wait-seconds", type=float, default=WAIT_SECONDS, metavar="N",
                   help=f"how long to wait for the owner's slip (default {WAIT_SECONDS})")
    p.add_argument("--stop", action="store_true", help="stop this machine's up, and nothing else")
    p.add_argument("--no-project", action="store_true", help="this machine has no project folder: join with a home of "
                   "its own, install no hooks and start up with no --project (also what happens outside any git repo)")
    p.add_argument("--app-permission", action="store_true", help="with a git code (rj2) for a repo on GitHub: use the GitHub "
                   f"permission the desktop app keeps in {key_store_words()}, with no git sign-in of this laptop's own "
                   "(kept for every later run of this home; the desktop app passes it)")
    p.add_argument("--request-only", action="store_true", help="make the request and show the key id, then stop; run "
                   "again without this to wait for the owner's slips and finish")
    p.add_argument("--answer", action="append", metavar="KEY=yes|no", help="answer a question join would ask, in advance "
                   "(opencode=yes|no for the OpenCode plugin, sentences=yes|no for the standing sentences in CLAUDE.md, sentences_agents=yes|no for those in AGENTS.md; repeatable)")
    p.add_argument("--events", action="store_true", help="for the desktop app: one JSON object per line on stdout, "
                   "nothing else, and never a question")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    global EVENTS
    try:
        if argv and argv[0] == "invite":
            invite_args = invite_parser().parse_args(argv[1:])
            if invite_args.events:
                signal.signal(signal.SIGINT, signal.default_int_handler)   # a background run may have it ignored
                EVENTS = Events()
            return cmd_invite(invite_args)
        parser = join_parser()
        args = parser.parse_args(argv)
        if args.stop:
            return cmd_stop(args)
        if args.events:
            signal.signal(signal.SIGINT, signal.default_int_handler)   # a background start may have it ignored
            EVENTS = Events()
        if not args.code:
            if EVENTS is not None:
                raise JoinError("give the code the owner sent; nothing was made")
            parser.error("give the code the owner's `join invite` printed (or --stop)")
        return cmd_join(args)
    except StartError as e:
        if EVENTS is None:
            print(str(e), file=sys.stderr, flush=True)
        else:
            stopped = isinstance(e, StoppedWaiting)
            if stopped and e.interrupted:
                say(WORDS["stopped"])
            if isinstance(e, Refused):
                event("refused", copy=e.copy, text=str(e))
            else:
                event("error", text=str(e), stopped_waiting=stopped)
        return 1
    except KeyboardInterrupt:
        if EVENTS is None:
            print("Stopped. Nothing is half done that the next run cannot carry on from.", file=sys.stderr, flush=True)
        else:
            say(WORDS["stopped"])
            event("error", text=WORDS["stopped"], stopped_waiting=True)
        return 1
    except Exception as e:   # `--events` keeps its promise that stdout is only events
        if EVENTS is None:
            raise
        event("error", text=f"{type(e).__name__}: {e}", stopped_waiting=False)
        return 1
    finally:
        if EVENTS is not None:
            EVENTS.close()
            EVENTS = None


if __name__ == "__main__":
    sys.exit(main())
