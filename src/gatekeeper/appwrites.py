"""The page server's write side (docs/app-writes.md): drafts, the preview, the confirm step and
signing, and admitting a teammate's passkey.

Every write goes through the running gatekeeper's socket (`client.call`). Nothing here opens the
store, reads a key or signs: the person's passkey signs, in their browser. The only files written
are the copy's `drafts/` (unsigned statements) and `admission/` (a person's passkey request, read
by `person-slip --from FILE`).

Each method returns `(status, answer)`, or raises `WriteError` with a status and a plain reason.
"""

import json
import os
import re
import secrets
import shlex
import threading
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path

from . import actions, assistant, changes, client, passkeys, slips
from .client import GatekeeperDown, NoAnswer
from .copy import Copy, CopyError, load_slipbook
from .pagedata import PageData, PageDataError
from .schema import ITEM_ID
from .store import Store

FIELDS = {"idea", "idea_title", "replaces", "sentence", "reason", "goes", "add", "add_under",
          "product", "part_notes", "drop_reasons"}
PREVIEW_WAIT = 20.0
SIGN_WAIT = 60.0
SUGGESTION_ID = re.compile(r"suggestion-\d{14}-[0-9a-f]{8}")
SUGGESTIONS_AT_ONCE = 3  # suggestions being written at the same time; more would only spend the key
STOPPED = "The page server stopped before the answer came."


class WriteError(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class Draft:
    id: str
    text: str
    statement: changes.Statement

    def to_dict(self) -> dict:
        st = self.statement
        return {"id": self.id, "statement": self.text, "person": st.person,
                "sentence": st.sentence, "reason": st.reason, "replaces": st.replaces,
                "idea": st.idea}


class _Plain:
    """The read-only connection with rows as plain dicts, so `Store`'s read questions run on it
    (`Store` only reads here; it is never opened)."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, statement, params=None):
        rows = [r.data() for r in self._conn.execute(statement, params or {}).fetchall()]

        class Cursor:
            def fetchall(self_):
                return rows
        return Cursor()


def _strings(value, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise WriteError(400, f"{what} must be a list of text")
    return value


def _tuples(value, what: str, low: int, high: int, shape: str) -> list[list[str]]:
    if not isinstance(value, list) or not all(
            isinstance(p, list) and low <= len(p) <= high and all(isinstance(x, str) for x in p)
            for p in value):
        raise WriteError(400, f"{what} must be a list of {shape}")
    return value


def _text(body: dict, name: str, default: str | None = None) -> str:
    value = body.get(name, default)
    if not isinstance(value, str):
        raise WriteError(400, f"{name} must be text")
    return value


class AppWrites:
    def __init__(self, copy_dir, person: str | None, data: PageData, origin: str):
        self.root = Path(copy_dir)
        self.person = person
        self.data = data
        self.origin = origin  # the page's own origin, such as http://localhost:8770
        self._copy: Copy | None = None
        self._writing: set[str] = set()  # suggestion ids whose call is running in this process
        self._lock = threading.Lock()

    @property
    def copy(self) -> Copy:
        """The copy folder, opened when a write first needs its kinds or slips (reading needs
        neither, so a folder with no owner key still serves reads)."""
        if self._copy is None:
            try:
                self._copy = Copy.open(self.root)
            except CopyError as e:
                raise WriteError(503, f"this folder is not a full copy, so nothing can be drafted "
                                      f"or signed: {e}") from None
        return self._copy

    # ---- helpers -------------------------------------------------------------------------

    def _need_person(self) -> str:
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it signs "
                                  "for nobody")
        return self.person

    def _call(self, request: dict, timeout: float) -> dict:
        try:
            return client.call(self.root, request, timeout=timeout)
        except GatekeeperDown:
            raise WriteError(503, "no gatekeeper (up) is running on this copy, so nothing can "
                                  "be previewed or signed; start it and try again") from None
        except NoAnswer as e:
            raise WriteError(504, f"the gatekeeper gave no answer ({e}); it may have applied "
                                  "the request, so look at the changes before trying again") from None

    def _draft_path(self, draft_id: str) -> Path:
        if not isinstance(draft_id, str) or not ITEM_ID.fullmatch(draft_id) \
                or not draft_id.startswith("version-"):
            raise WriteError(404, "there is no such draft")
        return self.root / "drafts" / f"{draft_id}.json"

    @staticmethod
    def _read_draft_file(path: Path) -> Draft:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            text = body["statement"]
            if set(body) != {"statement"}:
                raise ValueError
            return Draft(path.stem, text, changes.parse_statement(text))
        except (OSError, ValueError, KeyError, TypeError, changes.ChangeError):
            raise WriteError(422, "the draft file cannot be read as a change") from None

    def _draft(self, draft_id: str) -> Draft:
        path = self._draft_path(draft_id)
        if not path.is_file():
            raise WriteError(404, "there is no such draft")
        draft = self._read_draft_file(path)
        if draft.statement.version != draft.id:
            raise WriteError(422, "the draft file's name is not its version id")
        return draft

    # ---- drafts --------------------------------------------------------------------------

    def list_drafts(self) -> tuple[int, dict]:
        folder = self.root / "drafts"
        files = sorted(folder.glob("*.json")) if folder.is_dir() else []
        out = []
        for path in files:
            try:
                out.append(self._draft(path.stem).to_dict())
            except WriteError:
                pass
        return 200, {"drafts": out,
                     "coverage": f"{len(out)} of {len(files)} draft files read (a file that is "
                                 "not a change is not listed)"}

    def get_draft(self, draft_id: str) -> tuple[int, dict]:
        """One draft with its product statement, part descriptions and drop reasons in the
        shape `pagedata` gives a version's (the part names also cover parts the draft adds)."""
        draft = self._draft(draft_id)
        st = draft.statement
        row = {"id": draft.id, "product": st.product,
               "part_notes": changes.stored_part_notes(st),
               "drop_reasons": changes.stored_drop_reasons(st)}
        try:
            extra = self.data._read(lambda: self.data._product_fields([row]))[draft.id]
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        added = {a.id: a.title for a in st.adds}
        for entry in extra["part_notes"] + extra["drop_reasons"]:
            if entry["name"] is None:
                entry["name"] = added.get(entry["part"])
        return 200, {**draft.to_dict(), **extra}

    def make_draft(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        unknown = sorted(set(body) - FIELDS)
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are "
                                  + ", ".join(sorted(FIELDS)))
        sentence, reason = _text(body, "sentence"), _text(body, "reason", "")
        replaces, idea_title = _text(body, "replaces", ""), _text(body, "idea_title", "")
        idea = _text(body, "idea", "")
        goes = _strings(body.get("goes", []), "goes")
        add = _strings(body.get("add", []), "add")
        add_under = body.get("add_under", [])
        if not isinstance(add_under, list) or not all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
                for p in add_under):
            raise WriteError(400, "add_under must be a list of [parent id, title] pairs")
        product = _text(body, "product", "") or None
        part_notes = _tuples(body.get("part_notes", []), "part_notes", 2, 2,
                             "[part id or title, text] pairs")
        drop_reasons = _tuples(body.get("drop_reasons", []), "drop_reasons", 2, 3,
                               "[part id or title, reason] or [part id or title, reason, words]")
        if replaces and idea_title:
            raise WriteError(400, "an idea's first version replaces nothing: give idea_title "
                                  "or replaces, not both")
        if not replaces and not idea_title and not idea:
            raise WriteError(400, "give idea_title (a new idea's first version) or replaces")
        if not replaces and goes:
            raise WriteError(400, "an idea's first version replaces nothing, so no part is dropped")
        name = self.copy.name
        try:
            changes.require_kinds(self.copy.kinds)

            def build():
                store = Store(_Plain(self.data.conn), self.copy.kinds)
                the_idea = idea
                if not the_idea:
                    if replaces:
                        rows = self.data.conn.execute(
                            "MATCH (:Version {id: $v})-[:OF]->(i:Idea) RETURN i.id AS id",
                            {"v": replaces}).fetchall()
                        if len(rows) != 1:
                            raise changes.ChangeError(f"there is no version {replaces} here "
                                                      "to replace")
                        the_idea = rows[0].data()["id"]
                    else:
                        the_idea = actions.new_item_id("Idea", name)
                version = actions.new_item_id("Version", name)
                stays = ([c for c in store.top_choices(replaces) if c not in goes]
                         if replaces else [])
                adds = [(actions.new_item_id("Choice", name), version, t) for t in add]
                adds += [(actions.new_item_id("Choice", name), parent, t)
                         for parent, t in add_under]
                note_ids = changes.name_parts([n[0] for n in part_notes], adds)
                drop_ids = changes.name_parts([d[0] for d in drop_reasons], adds)
                text = changes.build_statement(
                    person, name, version, the_idea, sentence, reason, replaces, stays, goes,
                    adds, idea_title or None, product,
                    [(i, n[1]) for i, n in zip(note_ids, part_notes)],
                    [(i, d[1], d[2] if len(d) == 3 else "") for i, d in zip(drop_ids, drop_reasons)])
                st = changes.parse_statement(text)
                changes.require_fields(st, self.copy.kinds)
                changes.check_facts(st, store.change_facts(st), name)
                if (big := changes.size_problem(text, person, name)) is not None:
                    raise changes.ChangeError(big)
                return version, text

            version, text = self.data._read(build)
        except changes.ChangeError as e:
            raise WriteError(422, str(e)) from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        folder = self.root / "drafts"
        folder.mkdir(exist_ok=True)
        try:
            with open(folder / f"{version}.json", "x", encoding="utf-8") as f:
                f.write(json.dumps({"statement": text}, indent=2) + "\n")
        except FileExistsError:
            raise WriteError(409, "that draft already exists; try again") from None
        except OSError:
            raise WriteError(500, "the draft could not be written to the drafts folder") from None
        return 201, {"ok": True, "id": version, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    # ---- preview, confirm, sign ----------------------------------------------------------

    def preview(self, draft_id: str) -> tuple[int, dict]:
        draft = self._draft(draft_id)
        answer = self._call({"op": "preview", "statement": draft.text}, PREVIEW_WAIT)
        if not answer.get("ok"):
            raise WriteError(422, str(answer.get("error", "the gatekeeper refused the preview")))
        return 200, {"ok": True, "id": draft.id, "preview": answer["preview"],
                     "note": "nothing was saved"}

    def _slip(self, draft: Draft) -> slips.Slip:
        person = self._need_person()
        if draft.statement.person != person:
            raise WriteError(409, f"this draft names {draft.statement.person}, not {person}, "
                                  "who is the person signing on this laptop")
        book, _ = load_slipbook(self.copy)
        slip = book.current(person)
        if slip is None or not slip.is_person:
            raise WriteError(409, f"{person} has no owner-signed person slip with a passkey on "
                                  "this copy yet, so nothing can be signed")
        return slip

    def challenge(self, draft_id: str) -> tuple[int, dict]:
        draft = self._draft(draft_id)
        slip = self._slip(draft)
        if slip.origin != self.origin:
            raise WriteError(409, f"the passkey in {slip.helper}'s slip is for {slip.origin}, "
                                  f"but this page is {self.origin}, so it cannot sign here")
        challenge = passkeys.challenge_for(draft.text.encode("utf-8"))
        return 200, {"ok": True, "id": draft.id, "statement": draft.text,
                     "challenge": passkeys.b64u_encode(challenge),
                     "credential": slip.credential, "origin": slip.origin,
                     "person": slip.helper,
                     "note": "show this exact text and hash it in the page; the hash is the "
                             "passkey's challenge"}

    def sign(self, draft_id: str, body: dict) -> tuple[int, dict]:
        draft = self._draft(draft_id)
        slip = self._slip(draft)
        statement, assertion = body.get("statement"), body.get("assertion")
        if not isinstance(statement, str):
            raise WriteError(400, "give the statement text that was shown, as text")
        if not isinstance(assertion, dict):
            raise WriteError(400, "give the passkey's assertion (an object)")
        if statement.encode("utf-8", "surrogatepass") != draft.text.encode("utf-8"):
            raise WriteError(409, "the text is not the saved draft, byte for byte; nothing was "
                                  "signed. Ask for the draft again.")
        answer = self._call({"op": "change", "person": self.person, "statement": draft.text,
                             "assertion": assertion, "credential": slip.credential}, SIGN_WAIT)
        if not answer.get("ok"):
            raise WriteError(422, str(answer.get("error", "the gatekeeper refused the change")))
        out = answer["outcome"]
        if out.get("outcome") == "accepted":
            return 200, {"ok": True, "outcome": "accepted", "id": draft.id, "seq": out.get("seq")}
        return 409, {"ok": False, "outcome": out.get("outcome"), "headline": out.get("headline"),
                     "reason": out.get("reason"),
                     "note": "nothing was signed or changed"}

    # ---- admitting a teammate's passkey --------------------------------------------------

    def admission(self, body: dict) -> tuple[int, dict]:
        names = {"name", "passkey", "credential", "origin"}
        if set(body) != names or not all(isinstance(body[n], str) for n in names):
            raise WriteError(400, "give exactly name, passkey, credential and origin, each as text")
        name = body["name"]
        if not slips.HELPER_NAME.fullmatch(name):
            raise WriteError(400, "the name is a lowercase name like \"maya\" (letters, digits "
                                  "and hyphens)")
        try:
            passkey, credential, origin, fingerprint = slips._parse_passkey_lines(
                {n: body[n] for n in ("passkey", "credential", "origin")})
        except slips.SlipError as e:
            raise WriteError(422, str(e).removeprefix("slip: ")) from None
        if origin != self.origin:
            raise WriteError(422, f"the origin is {origin}, but this page is {self.origin}; "
                                  "the passkey must be made on this page")
        file_id = f"{name}-{fingerprint.replace(' ', '')}"
        folder = self.root / "admission"
        folder.mkdir(exist_ok=True)
        request = folder / f"{file_id}.json"
        text = json.dumps({"passkey": passkey, "credential": credential, "origin": origin},
                          indent=2) + "\n"
        try:
            with open(request, "x", encoding="utf-8") as f:
                f.write(text)
        except FileExistsError:
            if request.read_text(encoding="utf-8") != text:
                raise WriteError(409, "an admission request with that name and key fingerprint "
                                      "exists with different contents; nothing was changed") from None
        except OSError:
            raise WriteError(500, "the request could not be written to the admission folder") \
                from None
        slip_out = folder / f"{file_id}.slip.toml"
        q = shlex.quote
        commands = [
            f"python -m gatekeeper person-slip {q(str(self.root))} {name} --from {q(str(request))} "
            f"{q(str(slip_out))}",
            f"python -m gatekeeper slip-sign {q(str(slip_out))} --kinds {q(str(self.copy.kinds_path))}",
            f"python -m gatekeeper slip-install {q(str(self.root))} {q(str(slip_out))}  "
            "(on every copy)"]
        return 200, {"ok": True, "name": name, "fingerprint": fingerprint,
                     "request_file": str(request), "owner_commands": commands,
                     "note": "this only wrote a request file. The owner makes the person's "
                             "carrier key, signs the slip and installs it at the command line, "
                             "after comparing the fingerprint with the one the page shows."}

    def passkey_state(self) -> tuple[int, dict]:
        """Where the configured person's passkey stands: files only, nothing written. `none`: no
        request and no usable slip; `waiting`: a request for this page's origin is in admission/ but
        no installed slip carries that key; `admitted`: the person's current owner-signed slip has
        a passkey for this page's origin. A slip for another origin is named in `slip_origin` and
        never counts as admitted."""
        person = self._need_person()
        out = {"ok": True, "person": person, "state": "none", "fingerprint": None, "slip_origin": None}
        try:
            slip = load_slipbook(self.copy)[0].current(person)
        except WriteError:
            slip = None  # not a full copy: reading the request folder still works
        if slip is not None and slip.is_person:
            if slip.origin == self.origin:
                out.update(state="admitted", fingerprint=slip.passkey_fingerprint)
                return 200, out
            out["slip_origin"] = slip.origin
        found = []  # (modified time, fingerprint) of each request of this person for this page
        for path in (self.root / "admission").glob("*.json"):
            if not re.fullmatch(re.escape(person) + r"-[0-9a-f]{16}\.json", path.name):
                continue
            try:
                lines = json.loads(path.read_text(encoding="utf-8"))
                _, _, origin, fingerprint = slips._parse_passkey_lines(
                    {n: lines[n] for n in ("passkey", "credential", "origin")})
                if origin == self.origin:
                    found.append((path.stat().st_mtime, fingerprint))
            except (OSError, ValueError, KeyError, TypeError, slips.SlipError):
                continue
        if found:
            out.update(state="waiting", fingerprint=max(found)[1])
        return 200, out

    # ---- the Notes assistant's suggestions (docs/app-writes.md, assistant.py) ------------------
    # Files only under suggestions/, written whole and moved into place; nothing goes to `up`,
    # nothing is written to graph/ or drafts/, and no key is ever in a file.

    def assistant(self) -> tuple[int, dict]:
        return 200, assistant.info()

    def _suggestion_path(self, suggestion_id) -> Path:
        if not isinstance(suggestion_id, str) or not SUGGESTION_ID.fullmatch(suggestion_id):
            raise WriteError(404, "there is no such suggestion")
        return self.root / "suggestions" / f"{suggestion_id}.json"

    def _save_suggestion(self, record: dict) -> None:
        folder = self.root / "suggestions"
        folder.mkdir(exist_ok=True)
        final = folder / f"{record['id']}.json"
        tmp = folder / f".{record['id']}.{secrets.token_hex(4)}.tmp"
        try:
            tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, final)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def _read_suggestion(self, path: Path) -> dict:
        """The saved record; a file still "writing" that no running call owns is reported failed."""
        # Ask who is running BEFORE reading the file: a call that finishes in between has already
        # saved its end state, so a file read after the answer is never older than the answer.
        with self._lock:
            was_running = path.stem in self._writing
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("id") != path.stem:
                raise ValueError
        except (OSError, ValueError):
            raise WriteError(422, "the suggestion file cannot be read") from None
        if record.get("status") == "writing" and not was_running:
            record = {**record, "status": "failed", "reason": STOPPED}
        return record

    def make_suggestion(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        unknown = sorted(set(body) - {"pasted", "version"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are pasted, version")
        pasted, version = body.get("pasted"), body.get("version")
        if not isinstance(pasted, str) or not isinstance(version, str):
            raise WriteError(400, "give pasted and version, each as text")
        if assistant.source() == "none":
            raise WriteError(503, "no assistant is connected: this page server has no "
                                  "ANTHROPIC_API_KEY and no relay address")
        if assistant._broken(pasted):
            raise WriteError(422, "The pasted text holds a broken character.")
        pasted = pasted.strip()
        if not pasted:
            raise WriteError(422, "there is nothing pasted to read")
        if len(pasted) > assistant.LIMITS["pasted_max_chars"]:
            raise WriteError(422, f"the pasted text is longer than "
                                  f"{assistant.LIMITS['pasted_max_chars']} characters")
        try:
            state = assistant.build_state(self.data, version)
            assistant.check_state(state)
        except assistant.SuggestionError as e:
            raise WriteError(422, str(e)) from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        with self._lock:
            if len(self._writing) >= SUGGESTIONS_AT_ONCE:
                raise WriteError(429, "suggestions are already being written; wait for one to "
                                      "finish and try again")
            now = datetime.now(timezone.utc)
            sid = f"suggestion-{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}"
            record = {"id": sid, "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "person": person,
                      "version": version, "source": assistant.source(), "pasted": pasted,
                      "state": state, "status": "writing"}
            try:
                self._save_suggestion(record)
            except OSError:
                raise WriteError(500, "the suggestion could not be written to the "
                                      "suggestions folder") from None
            self._writing.add(sid)
        threading.Thread(target=self._write_suggestion, args=(record,), daemon=True).start()
        return 202, {"ok": True, "id": sid, "status": "writing"}

    def _write_suggestion(self, record: dict) -> None:
        """The background call: ask, validate, save the end state. Plain failures only."""
        try:
            try:
                done = {**record, "status": "ready",
                        "suggestion": assistant.suggest(record["state"], record["pasted"])}
            except assistant.SuggestionError as e:
                done = {**record, "status": "failed", "reason": str(e)}
            except Exception as e:  # never leave a suggestion "writing"; the message may not be safe
                print(f"suggestion {record['id']} failed: {type(e).__name__}", flush=True)
                done = {**record, "status": "failed",
                        "reason": "Something went wrong while writing the suggestion. Try again."}
            key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if key and key in json.dumps(done):
                done = {**record, "status": "failed",
                        "reason": "Something went wrong while writing the suggestion. Try again."}
            try:
                self._save_suggestion(done)
            except OSError:
                print(f"suggestion {record['id']} could not be saved", flush=True)
        finally:
            with self._lock:
                self._writing.discard(record["id"])

    def list_suggestions(self) -> tuple[int, dict]:
        folder = self.root / "suggestions"
        files = sorted(folder.glob("suggestion-*.json")) if folder.is_dir() else []
        out = []
        for path in files:
            try:
                r = self._read_suggestion(path)
            except WriteError:
                continue
            first = next((l.strip() for l in str(r.get("pasted", "")).splitlines() if l.strip()), "")
            out.append({"id": r["id"], "created_at": r.get("created_at"), "status": r.get("status"),
                        "version": r.get("version"), "first_line": first[:200]})
        out.sort(key=lambda r: (r["created_at"] or "", r["id"]), reverse=True)
        return 200, {"suggestions": out,
                     "coverage": f"{len(out)} of {len(files)} suggestion files read"}

    def get_suggestion(self, suggestion_id: str) -> tuple[int, dict]:
        path = self._suggestion_path(suggestion_id)
        if not path.is_file():
            raise WriteError(404, "there is no such suggestion")
        return 200, self._read_suggestion(path)
