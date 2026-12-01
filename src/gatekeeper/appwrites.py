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
import shlex
from dataclasses import dataclass
from pathlib import Path

from . import actions, changes, client, passkeys, slips
from .client import GatekeeperDown, NoAnswer
from .copy import Copy, CopyError, load_slipbook
from .pagedata import PageData, PageDataError
from .schema import ITEM_ID
from .store import Store

FIELDS = {"idea", "idea_title", "replaces", "sentence", "reason", "goes", "add", "add_under",
          "product", "part_notes", "drop_reasons"}
PREVIEW_WAIT = 20.0
SIGN_WAIT = 60.0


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
            raise WriteError(422, "the draft file cannot be read as a change of mind") from None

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
                                 "not a change of mind is not listed)"}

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
            raise WriteError(400, "an idea's first version replaces nothing, so no choice goes")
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
