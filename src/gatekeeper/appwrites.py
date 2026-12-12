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

from . import (actions, assistant, changes, client, hooks, demo, demostate, event, eventstate, eventtext, passkeys,
               queuestate, researchstate, rights, slips, sorting, switches)
from .client import GatekeeperDown, NoAnswer
from .copy import Copy, CopyError, load_slipbook
from .pagedata import PageData, PageDataError
from .schema import ITEM_ID
from .store import Store

FIELDS = {"idea", "idea_title", "replaces", "sentence", "reason", "goes", "add", "add_under",
          "product", "part_notes", "drop_reasons", "needs", "based_on"}
# a draft file whose name starts with one of these is a person's statement (demo steps, a run, an
# event, an answers list), not a change of mind: it is signed on the `person_statement` operation
# and is not counted in a change's "N of M"
PERSON_DRAFTS = ("demo-", "run-", "event-", "answers-", "judgment-", "overturn-", "askanswer-", "agent-", "ending-", "rights-")
DEMO_DRAFT_FIELDS = {"steps", "deadline", "idea"}
DEMO_STEP_FIELDS = {"id", "text", "parts"}
EVENT_DRAFT_FIELDS = {"name", "deadline_words", "deadline", "sources", "lines", "items", "line_kinds"}
OVERTURN_DRAFT_FIELDS = {"target", "words"}
ASK_DRAFT_FIELDS = {"ask", "answer", "words"}
ASK_SENTENCE = {"once": "Allow once: {what}",
                "always": "Always for this team: every {action} action caught by the pattern “{match}”",
                "no": "No: {what}"}   # stand-in
ASK_BAD_BODY = "give ask (the id of the waiting ask), answer (once, always or no) and, if wanted, words"   # stand-in
ASK_BAD_ANSWER = "the answer is once, always or no"   # stand-in
ASK_GONE = "that ask is not waiting (it was answered, or it is not in the record)"   # stand-in
RIGHTS_DRAFT_FIELDS = {"line", "who"}
RIGHTS_BAD_BODY = "give line (the key of one line) and who (person, draft or ai)"   # stand-in words (picks page)
RIGHTS_NO_LINE = "there is no such line"   # stand-in words (picks page)
RIGHTS_FIXED = "this line stays with a person"   # stand-in words (picks page)
RIGHTS_NO_CHANGE = "the line is set that way already"   # stand-in words (picks page)
RIGHTS_STALE = "the team's rights changed since this was drafted; nothing was confirmed. Draft it again"   # stand-in words (picks page)
RIGHTS_NOT_A_FLIP = "this draft changes more than who holds a line, which the screen never does; nothing was confirmed"   # stand-in words (picks page)
RIGHTS_SENTENCE = "{words} Now: {old}. After: {new}."   # stand-in words (picks page)
JUDGMENT_DRAFT_FIELDS = {"line", "answer", "words", "evidence", "replaces", "card"}
EVENT_SOURCE_FIELDS = {"key", "address", "read", "paste", "sha256"}
EVENT_LINE_FIELDS = {"id", "source", "name", "points", "words", "kind"}
EVENT_ITEM_FIELDS = {"id", "source", "words"}
SOURCE_KEY = re.compile(r"[a-z0-9]{1,20}")
SHA256 = re.compile(r"[0-9a-f]{64}")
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


@dataclass(frozen=True)
class DemoDraft:
    """A saved, unsigned person statement: demo steps (`demo-...`), a run (`run-...`), an event
    (`event-...`) or an answers list (`answers-...`)."""
    id: str
    text: str
    statement: demo.Statement


class _PlainRow(dict):
    """A row that reads as a dict (`row["id"]`) and, as the sorting's reads want, has `data()`."""

    def data(self) -> dict:
        return self


class _Plain:
    """The read-only connection with rows as plain dicts, so `Store`'s read questions run on it
    (`Store` only reads here; it is never opened)."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, statement, params=None):
        rows = [_PlainRow(r.data()) for r in self._conn.execute(statement, params or {}).fetchall()]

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
    def __init__(self, copy_dir, person: str | None, data: PageData, origin: str,
                 project: str | os.PathLike | None = None):
        self.root = Path(copy_dir)
        self.person = person
        self.data = data
        self.project = Path(project) if project is not None else None  # for file times (demostate)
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
                                      f"or confirmed: {e}") from None
        return self._copy

    # ---- helpers -------------------------------------------------------------------------

    def _need_person(self) -> str:
        if self.person is None:
            from . import judgecopy
            raise WriteError(503, judgecopy.no_person_words(self.root, "this page server was started without --person, so it confirms "
                                                                      "for nobody"))
        return self.person

    def _call(self, request: dict, timeout: float) -> dict:
        try:
            return client.call(self.root, request, timeout=timeout)
        except GatekeeperDown:
            raise WriteError(503, "All-Nighter (up) is not running on this copy, so nothing can "  # stand-in words (picks page)
                                  "be previewed or confirmed; start it and try again") from None
        except NoAnswer as e:
            raise WriteError(504, f"All-Nighter gave no answer ({e}); it may have applied "
                                  "the request, so look at the changes before trying again") from None

    def _draft_path(self, draft_id: str, prefixes=("version-",)) -> Path:
        if not isinstance(draft_id, str) or not ITEM_ID.fullmatch(draft_id) \
                or not draft_id.startswith(prefixes):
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

    def _demo_draft(self, draft_id: str) -> DemoDraft:
        path = self._draft_path(draft_id, PERSON_DRAFTS)
        if not path.is_file():
            raise WriteError(404, "there is no such draft")
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            text = body["statement"]
            if set(body) != {"statement"}:
                raise ValueError
            st = demo.parse_statement(text)
        except (OSError, ValueError, KeyError, TypeError, changes.ChangeError):
            raise WriteError(422, "the draft file cannot be read as a person's statement") from None
        if st.item_id != draft_id:
            raise WriteError(422, "the draft file's name is not its statement's id")
        return DemoDraft(draft_id, text, st)

    def _signable(self, draft_id: str) -> Draft | DemoDraft:
        """A change draft or a demo draft, whichever the id names."""
        if isinstance(draft_id, str) and draft_id.startswith(PERSON_DRAFTS):
            return self._demo_draft(draft_id)
        return self._draft(draft_id)

    # ---- drafts --------------------------------------------------------------------------

    def list_drafts(self) -> tuple[int, dict]:
        folder = self.root / "drafts"
        files = sorted(p for p in folder.glob("*.json")
                       if not p.name.startswith(PERSON_DRAFTS)) if folder.is_dir() else []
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
        shape `pagedata` gives a version's (the part names also cover parts the draft adds). An `askanswer-` draft is
        a person's answer to an ask: its id, statement and person, with a `sentence` and `reason` the confirm card shows."""
        if isinstance(draft_id, str) and draft_id.startswith("askanswer-"):
            return self._get_ask_draft(draft_id)
        if isinstance(draft_id, str) and draft_id.startswith("rights-"):
            return self._get_rights_draft(draft_id)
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

    def _get_ask_draft(self, draft_id: str) -> tuple[int, dict]:
        draft = self._demo_draft(draft_id)
        st = draft.statement
        if not isinstance(st, rights.AskAnswerStatement):
            raise WriteError(404, "there is no such draft")
        rows = self._rights_read(lambda conn: sorting.run(
            conn, "MATCH (k:Ask {id: $i}) RETURN k.action AS action, k.match AS match, k.what AS what", {"i": st.ask}))
        ask = rows[0] if rows else {}
        sentence = ASK_SENTENCE[st.answer].format(what=ask.get("what") or st.ask, action=ask.get("action") or "",
                                                  match=ask.get("match") or "")
        return 200, {"id": draft.id, "statement": draft.text, "person": st.person, "sentence": sentence,
                     "reason": st.words, "replaces": st.replaces, "idea": ""}

    def _get_rights_draft(self, draft_id: str) -> tuple[int, dict]:
        """A `rights-` draft: the team's rights with one line changed. The `sentence` is that line's words and its
        `who` now and in the draft."""
        draft = self._demo_draft(draft_id)
        st = draft.statement
        if not isinstance(st, rights.RightsStatement):
            raise WriteError(404, "there is no such draft")
        force = self._rights_read(rights.in_force)
        self._check_rights_flip(st, force)
        now = force["lines"]
        changed = [e for e in st.lines if e.key in now and e.who != now[e.key]["who"]]
        sentence = " ".join(RIGHTS_SENTENCE.format(words=e.words, old=now[e.key]["who"], new=e.who) for e in changed)
        return 200, {"id": draft.id, "statement": draft.text, "person": st.person, "sentence": sentence,
                     "reason": "", "replaces": st.replaces, "idea": ""}

    def _rights_read(self, read):
        """`read(conn)` on the page's read-only connection, as a write error when it cannot answer."""
        try:
            return self.data._read(lambda: read(self.data.conn))
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None

    def get_rights(self) -> tuple[int, dict]:
        """`GET /api/rights`: the rights in force, the 14 lines in the starter's order (each `fixed` where the copy's
        floor lets only a person hold it), the 4 classes, and who signed the record in force."""
        signed = self.copy.kinds.signed_kinds
        return 200, {"ok": True, **self._rights_read(lambda conn: rights.page_read(conn, signed))}

    def make_rights_draft(self, body: dict) -> tuple[int, dict]:
        """`POST /api/rights/drafts`: the rights in force with one line's `who` changed, saved unsigned as `rights-...`
        (docs/rights.md, "The Rights screen")."""
        person = self._need_person()
        if set(body) != RIGHTS_DRAFT_FIELDS or not all(isinstance(body[k], str) for k in body):
            raise WriteError(400, RIGHTS_BAD_BODY)
        line, who = body["line"], body["who"]
        if who not in rights.WHO_VALUES:
            raise WriteError(422, RIGHTS_BAD_BODY)
        if line not in rights.line_keys():
            raise WriteError(422, RIGHTS_NO_LINE)
        signed = self.copy.kinds.signed_kinds
        base = self._rights_read(rights.in_force)
        if rights.is_fixed(base["lines"][line]["kinds"], signed):
            raise WriteError(422, RIGHTS_FIXED)
        if base["lines"][line]["who"] == who:
            raise WriteError(422, RIGHTS_NO_CHANGE)
        copy_name = self.copy.name
        try:
            text = rights.build_from(person, copy_name, actions.new_item_id("Rights", copy_name), base,
                                     base["id"] or "", {line: who})
            st = rights.parse_rights(text)
            if (problem := rights.starter_problem(st)) is not None:
                raise WriteError(422, problem)
        except changes.ChangeError as e:  # a DemoError is one
            raise WriteError(422, str(e)) from None
        self._check_text(text)  # the gatekeeper's own checks, the floor among them, before anything is saved
        self._save_demo_draft(text, st.rights)
        return 201, {"ok": True, "id": st.rights, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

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
        needs = _tuples(body.get("needs", []), "needs", 2, 2,
                        "[part id or title, part id or title it needs] pairs")
        based_on = _strings(body.get("based_on", []), "based_on")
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
                need_ids = changes.name_parts([p for n in needs for p in n], adds)
                text = changes.build_statement(
                    person, name, version, the_idea, sentence, reason, replaces, stays, goes,
                    adds, idea_title or None, product,
                    [(i, n[1]) for i, n in zip(note_ids, part_notes)],
                    [(i, d[1], d[2] if len(d) == 3 else "") for i, d in zip(drop_ids, drop_reasons)],
                    list(zip(need_ids[0::2], need_ids[1::2])), sorted(based_on))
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

    # ---- pending listings (docs/listed-helpers.md) -----------------------------------------

    def _listing_draft(self, draft_id: str) -> event.ListingStatement:
        """The listing a draft file holds, or a WriteError (404 for no such draft, 422 for a file that is no listing)."""
        path = self._draft_path(draft_id, ("agent-",))
        if not path.is_file():
            raise WriteError(404, "there is no such draft")
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            if set(body) != {"statement"}:
                raise ValueError
            st = event.parse_listing(body["statement"])
        except (OSError, ValueError, KeyError, TypeError, demo.DemoError, changes.ChangeError):
            raise WriteError(422, "the draft file cannot be read as a listing") from None
        if st.agent != draft_id:
            raise WriteError(422, "the draft file's name is not its listing's id")
        return st

    def _listing_problem(self, st: event.ListingStatement, store: Store, facts) -> tuple[str | None, str | None]:
        """`(part title, problem)` for a listing against this copy's graph: why it cannot be confirmed now, in plain
        words, else None. Called inside a read. The row and the challenge's refusal say the same words."""
        rows = _Plain(self.data.conn).execute(
            "MATCH (c:Choice {id: $id}) RETURN c.title AS title", {"id": st.part}).fetchall()
        part = rows[0]["title"] if rows else None
        problem = None
        try:
            event.require_kinds(self.copy.kinds, st)
            demo.check_facts(st, facts, self.copy.name)
        except (demo.DemoError, changes.ChangeError, actions.InvalidAction) as e:
            problem = (f"a helper named {st.name} is already here. Drop this listing and list it again under another name"
                       if getattr(e, "code", None) == "name-taken" else str(e))
            if part:
                problem = problem.replace(f"part {st.part}", f"part \u201c{part}\u201d")
        if problem is None and self.person and st.person != self.person:
            problem = (f"this listing is for {hooks.person_name(st.person)}, but {hooks.person_name(self.person)} is the "
                       f"person confirming on this laptop, so only {hooks.person_name(st.person)} can confirm it here")
        return part, problem

    def listings(self) -> tuple[int, dict]:
        """`GET /api/listings`: each listing a person has asked for that nobody has confirmed yet, one row each,
        with the words that say what confirming records and `problem`: why it cannot be confirmed now (the part
        is gone from the current version, the name is taken, ...), else null. A draft whose helper is already
        listed is not shown. Nothing is written."""
        folder = self.root / "drafts"
        paths = sorted(folder.glob("agent-*.json")) if folder.is_dir() else []

        def build():
            store = Store(_Plain(self.data.conn), self.copy.kinds)
            out = []
            for path in paths:
                try:
                    st = self._listing_draft(path.stem)
                except WriteError:
                    continue
                facts = store.demo_facts(st)
                if facts.kind_of.get(st.agent) is not None:
                    continue  # confirmed already
                part, problem = self._listing_problem(st, store, facts)
                out.append({"id": st.agent, "name": st.name, "program": st.program, "task": st.title,
                            "part": st.part, "part_title": part, "laptop": st.copy, "person": st.person,
                            "statement": event.to_text(st), "problem": problem})
            return out

        try:
            rows = self.data._read(build)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        return 200, {"listings": rows,
                     "note": "a pending listing is an unsigned draft: nothing is recorded until its person confirms it"}

    def drop_listing(self, draft_id: str) -> tuple[int, dict]:
        """`POST /api/drafts/<id>/drop`: delete a pending listing's draft file and nothing else. Only a listing draft
        can be dropped here, and only by the person it names, as only that person confirms it; a confirmed listing
        is not ended (docs/listed-helpers.md)."""
        person = self._need_person()
        st = self._listing_draft(draft_id)
        if st.person != person:
            raise WriteError(409, f"this listing is for {hooks.person_name(st.person)}, but {hooks.person_name(person)} is "
                                  f"the person on this laptop, so only {hooks.person_name(st.person)} can drop it here")
        try:
            self._draft_path(draft_id, ("agent-",)).unlink()
        except OSError:
            raise WriteError(500, "the draft could not be removed from the drafts folder") from None
        return 200, {"ok": True, "id": draft_id, "note": "only the unsigned draft was removed; nothing was recorded"}

    def end_listing(self, agent_id: str) -> tuple[int, dict]:
        """`POST /api/listings/<agent id>/end`: the draft that ends a confirmed listing, saved unsigned as
        `ending-<agent id>` for the person to confirm as any person's draft is (`/challenge`, then `/sign`). Only
        the person who listed the helper can end it (409 for another person, 503 for a page server without
        `--person`); nothing is recorded until it is confirmed."""
        person = self._need_person()
        if not isinstance(agent_id, str) or not ITEM_ID.fullmatch(agent_id):
            raise WriteError(404, "There is no listed helper with this name.")
        copy_name = self.copy.name
        st = event.EndingStatement(person, copy_name, agent_id)

        def ask():
            store = Store(_Plain(self.data.conn), self.copy.kinds)
            facts = store.demo_facts(st)
            if facts.listed_by is None:
                if facts.kind_of.get(agent_id) == "Agent":
                    return 404, "There is no listed helper with this name."
                if (self.root / "drafts" / f"{agent_id}.json").exists():
                    return 409, "This listing is still waiting to be confirmed, so it cannot be ended. Drop it instead."
                return 404, "This listing was dropped, so there is nothing to end."
            if facts.ended:
                return 409, "This listing has already ended."
            if facts.listed_by != person:
                return 409, (f"This listing was made by {hooks.person_name(facts.listed_by)}, so only "
                             f"{hooks.person_name(facts.listed_by)} can end it; {hooks.person_name(person)} is the "
                             "person on this laptop.")
            try:
                event.require_kinds(self.copy.kinds, st)
            except demo.DemoError as e:
                return 409, str(e)
            return None
        try:
            problem = self.data._read(ask)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        if problem:
            raise WriteError(*problem)
        text = event.build_ending(person, copy_name, agent_id)
        self._check_text(text)
        folder = self.root / "drafts"
        folder.mkdir(exist_ok=True)
        try:
            (folder / f"{st.item_id}.json").write_text(json.dumps({"statement": text}, indent=2) + "\n", encoding="utf-8")
        except OSError:
            raise WriteError(500, "the draft could not be written to the drafts folder") from None
        return 201, {"ok": True, "id": st.item_id, "statement": text,
                     "note": "a draft is not a team record; nothing is recorded until the person confirms it"}

    # ---- preview, confirm, sign ----------------------------------------------------------

    def preview(self, draft_id: str) -> tuple[int, dict]:
        if isinstance(draft_id, str) and draft_id.startswith(PERSON_DRAFTS):
            self._demo_draft(draft_id)
            raise WriteError(422, "a demo, event or answers draft has no preview; it is checked "
                                  "when the passkey is asked for")
        draft = self._draft(draft_id)
        answer = self._call({"op": "preview", "statement": draft.text}, PREVIEW_WAIT)
        if not answer.get("ok"):
            raise WriteError(422, str(answer.get("error", "All-Nighter refused the preview")))
        breaks, breaks_note = self._breaks(draft.statement)
        out = {"ok": True, "id": draft.id, "preview": answer["preview"], "breaks": breaks,
               "note": "nothing was saved"}
        if breaks_note:
            out["breaks_note"] = breaks_note
        return 200, out

    def _breaks(self, st: changes.Statement) -> tuple[dict | None, str | None]:
        """What the draft's cut would do to the idea's current demo (`demostate.cut_breaks`):
        `({"break", "run_again", "already_broken"}, note)`. The first is None when the idea has no
        Demo (the note is None) or when the cut cannot be read against it (the note says why).
        `note` is one plain line or None: why the cut could not be read, or that it was read against
        all of the idea's current versions when there are several."""
        def ask():
            reader = demostate.Reader(self.data.conn)
            if demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": st.idea})) is None:
                return None, None
            try:
                cut = demostate.cut_breaks(reader, st.idea, cut=list(st.goes),
                                           adds=[a.id for a in st.adds],
                                           needs=[(n.part, n.needs) for n in st.needs])
            except demostate.DemoStateError as e:
                return None, f"This cut could not be read against the demo steps: {e}."
            note = (f"This cut was read against all {len(cut['versions'])} current versions of the idea."
                    if len(cut["versions"]) > 1 else None)
            return {"break": cut["breaks"], "run_again": cut["run_again"],
                    "already_broken": cut["already_broken"]}, note
        try:
            return self.data._read(ask)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None

    def _slip(self, draft: Draft | DemoDraft) -> slips.Slip:
        person = self._need_person()
        named = draft.statement.person
        if named != person:
            raise WriteError(409, f"this draft names {hooks.person_name(named)}, not {hooks.person_name(person)}, "
                                  "who is the person confirming on this laptop")
        book, _ = load_slipbook(self.copy)
        slip = book.current(person)
        if slip is None or not slip.is_person:
            raise WriteError(409, f"{person} has no passkey or GitHub account added by the owner on this copy yet, "
                                  "so nothing can be confirmed")
        return slip

    def _check_listing(self, st: event.ListingStatement) -> None:
        """A listing that no longer fits is refused in the row's own words (409)."""
        def ask():
            store = Store(_Plain(self.data.conn), self.copy.kinds)
            return self._listing_problem(st, store, store.demo_facts(st))[1]
        try:
            problem = self.data._read(ask)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        if problem:
            raise WriteError(409, "This cannot be confirmed now: " + (problem if problem[-1] in ".!?" else problem + "."))

    def _check_demo(self, draft: DemoDraft) -> None:
        """Ask `up` whether a demo statement still fits, before any passkey is asked for."""
        answer = self._call({"op": "check_statement", "statement": draft.text}, PREVIEW_WAIT)
        if not answer.get("ok"):
            raise WriteError(409, str(answer.get("error", "All-Nighter refused the statement")))

    def _check_ask_waiting(self, draft) -> None:
        """An `ask answer` draft whose Ask was answered since (or is not in the record) is not signed: 404, as the draft route says."""
        st = getattr(draft, "statement", None)
        if isinstance(st, rights.AskAnswerStatement):
            rows = self._rights_read(lambda conn: sorting.run(
                conn, "MATCH (k:Ask {id: $i}) WHERE NOT EXISTS { MATCH (:AskAnswer)-[:ANSWERS]->(k) } RETURN k.id AS id", {"i": st.ask}))
            if not rows:
                raise WriteError(404, ASK_GONE)

    @staticmethod
    def _check_rights_flip(st, force: dict) -> None:
        """The confirm sentence shows only the lines' `who`, so a `rights-` draft that differs from the rights in force in
        anything else (classes, patterns, words, kinds) is refused (422): the screen never makes one."""
        flips = {e.key: e.who for e in st.lines if e.key in force["lines"] and e.who != force["lines"][e.key]["who"]}
        try:
            same = rights.parse_rights(rights.build_from(st.person, st.copy, st.rights, force, st.replaces, flips))
        except changes.ChangeError:   # a DemoError is one
            raise WriteError(422, RIGHTS_NOT_A_FLIP) from None
        if same != st:
            raise WriteError(422, RIGHTS_NOT_A_FLIP)

    def _check_rights_current(self, draft) -> None:
        """A `rights` draft replaces the record in force when it was made; if another was signed since, it is not
        signed (409), and no passkey is asked for. A draft that is more than a flip of lines' `who` is refused too."""
        st = getattr(draft, "statement", None)
        if isinstance(st, rights.RightsStatement):
            force = self._rights_read(rights.in_force)
            if (force["id"] or "") != st.replaces:
                raise WriteError(409, RIGHTS_STALE)
            self._check_rights_flip(st, force)

    def challenge(self, draft_id: str) -> tuple[int, dict]:
        draft = self._signable(draft_id)
        self._check_ask_waiting(draft)
        self._check_rights_current(draft)
        if isinstance(draft, DemoDraft):
            self._need_person()
            if isinstance(draft.statement, event.ListingStatement):
                self._check_listing(draft.statement)
            self._check_demo(draft)
        slip = self._slip(draft)
        if slip.form == "github":  # signed in the desktop app, no passkey and no origin
            return 200, {"ok": True, "id": draft.id, "statement": draft.text,
                         "person": slip.helper, "form": "github", "github": slip.github,
                         "github_key_fingerprint": slip.github_fingerprint,
                         "note": "show this exact text; the person's GitHub key signs it in the "
                                 "desktop app"}
        if slip.origin != self.origin:
            raise WriteError(409, f"the passkey in {slip.helper}'s slip is for {slip.origin}, "
                                  f"but this page is {self.origin}, so it cannot confirm here")
        challenge = passkeys.challenge_for(draft.text.encode("utf-8"))
        return 200, {"ok": True, "id": draft.id, "statement": draft.text,
                     "challenge": passkeys.b64u_encode(challenge),
                     "credential": slip.credential, "origin": slip.origin,
                     "person": slip.helper, "form": "passkey",
                     "note": "show this exact text and hash it in the page; the hash is the "
                             "passkey's challenge"}

    def sign(self, draft_id: str, body: dict) -> tuple[int, dict]:
        draft = self._signable(draft_id)
        self._check_ask_waiting(draft)
        self._check_rights_current(draft)
        slip = self._slip(draft)
        statement, assertion = body.get("statement"), body.get("assertion")
        sig = body.get("github_sig")
        github = slip.form == "github"
        if not isinstance(statement, str):
            raise WriteError(400, "give the statement text that was shown, as text")
        if github:
            if assertion is not None or "credential" in body:
                raise WriteError(409, f"{slip.helper} confirms changes with GitHub in the desktop "
                                      "app, not with a passkey; nothing was confirmed")
            if not isinstance(sig, str):
                raise WriteError(400, "give the github_sig (text) the desktop app made")
        else:
            if sig is not None:
                raise WriteError(409, f"{slip.helper} confirms with a passkey, not with GitHub; "
                                      "nothing was confirmed")
            if not isinstance(assertion, dict):
                raise WriteError(400, "give the passkey's assertion (an object)")
        if statement.encode("utf-8", "surrogatepass") != draft.text.encode("utf-8"):
            raise WriteError(409, "the text is not the saved draft, byte for byte; nothing was "
                                  "confirmed. Ask for the draft again.")
        op = "person_statement" if isinstance(draft, DemoDraft) else "change"
        if github:
            request = {"op": op, "person": self.person, "statement": draft.text,
                       "github_sig": sig}
        else:
            request = {"op": op, "person": self.person, "statement": draft.text,
                       "assertion": assertion, "credential": slip.credential}
        answer = self._call(request, SIGN_WAIT)
        if not answer.get("ok"):
            raise WriteError(422, str(answer.get("error", "All-Nighter refused the change")))
        out = answer["outcome"]
        if out.get("outcome") == "accepted":
            return 200, {"ok": True, "outcome": "accepted", "id": draft.id, "seq": out.get("seq")}
        return 409, {"ok": False, "outcome": out.get("outcome"), "headline": out.get("headline"),
                     "reason": out.get("reason"),
                     "note": "nothing was signed or changed"}

    # ---- the demo (docs/demo-check.md, docs/demo.md) -------------------------------------

    def _idea_of(self, reader, idea) -> str | None:
        """The idea a demo request is about: the one asked for (404 if it is not here), else the
        copy's only idea; None for a copy with no idea yet; 422 when there are several."""
        ideas = [r["id"] for r in reader(demostate.IDEAS)]
        if idea is not None:
            if idea not in ideas:
                raise WriteError(404, f"there is no idea {idea} in this copy")
            return idea
        if len(ideas) > 1:
            raise WriteError(422, "this copy has more than one idea (" + ", ".join(ideas)
                                  + "): give idea=ID")
        return ideas[0] if ideas else None

    def demo(self, idea: str | None = None) -> tuple[int, dict]:
        """`GET /api/demo`: the current demo's state (`demostate.demo_and_cut`, one call), the
        parts live under the idea's current versions and the configured person."""
        def ask():
            reader = demostate.Reader(self.data.conn)
            the_idea = self._idea_of(reader, idea)
            # the deadline line is always here, with or without a demo: the event's when one is signed, else the demo's
            current = demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": the_idea})) if the_idea else None
            demo_deadline = reader(demostate.DEMO_FACTS, {"d": current})[0]["deadline"] if current else None
            clock = demostate.deadline_line(demo_deadline, None, demostate.event_deadline(reader))
            if the_idea is None:
                return {"ok": True, "idea": None, "demo": None, "parts": [], "person": self.person,
                        "deadline": clock}
            versions = [r["id"] for r in reader(demostate.IDEA_VERSIONS, {"i": the_idea})]
            parts = {}
            for v in versions:
                parts.update({c: f["title"] for c, f in sorting.live_under(reader, v)[0].items()})
            out = {"ok": True, "idea": the_idea, "demo": None,
                   "parts": [{"id": c, "title": t} for c, t in sorted(parts.items())],
                   "person": self.person, "deadline": clock}
            if current is not None:
                out["demo"] = demostate.demo_and_cut(
                    reader, self.root / "changes.jsonl", the_idea, project=self.project,
                    tests=switches.is_on("demo_tests", self.root))["state"]
            return out
        try:
            return 200, self.data._read(ask)
        except demostate.DemoStateError as e:
            raise WriteError(422, str(e)) from None
        except (OSError, ValueError) as e:
            raise WriteError(503, f"the change log cannot be read: {e}") from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None

    def _save_demo_draft(self, text: str, item_id: str) -> None:
        folder = self.root / "drafts"
        folder.mkdir(exist_ok=True)
        try:
            with open(folder / f"{item_id}.json", "x", encoding="utf-8") as f:
                f.write(json.dumps({"statement": text}, indent=2) + "\n")
        except FileExistsError:
            raise WriteError(409, "that draft already exists; try again") from None
        except OSError:
            raise WriteError(500, "the draft could not be written to the drafts folder") from None

    def _demo_text(self, build) -> tuple[str, str]:
        """Build a demo statement (`build(store, reader, name)` returns its text), check it as the
        copy's graph would, and return `(item id, text)`. Plain 422 for anything that does not fit."""
        name = self.copy.name

        def ask():
            store = Store(_Plain(self.data.conn), self.copy.kinds)
            text = build(store, demostate.Reader(self.data.conn), name)
            st = demo.parse_statement(text)
            demo.require_kinds(self.copy.kinds, st)
            demo.check_facts(st, store.demo_facts(st), name)
            if (big := demo.size_problem(text, st.person, name)) is not None:
                raise demo.DemoError(big)
            return st.item_id, text
        try:
            return self.data._read(ask)
        except changes.ChangeError as e:  # a DemoError is one
            raise WriteError(422, str(e)) from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None

    def make_demo_draft(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        unknown = sorted(set(body) - DEMO_DRAFT_FIELDS)
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are "
                                  + ", ".join(sorted(DEMO_DRAFT_FIELDS)))
        deadline = _text(body, "deadline", "")
        idea = body.get("idea")
        if idea is not None and not isinstance(idea, str):
            raise WriteError(400, "idea must be text")
        raw = body.get("steps")
        if not isinstance(raw, list) or not raw or not all(isinstance(e, dict) for e in raw):
            raise WriteError(400, "steps must be a list of steps, each {id (optional), text, parts}")
        steps = []
        for e in raw:
            extra = sorted(set(e) - DEMO_STEP_FIELDS)
            if extra:
                raise WriteError(400, f"unknown field {extra[0]!r} in a step; the fields are "
                                      "id, text, parts")
            step_id = e.get("id")
            if step_id is not None and not isinstance(step_id, str):
                raise WriteError(400, "a step's id must be text")
            steps.append((step_id, _text(e, "text"), _strings(e.get("parts"), "a step's parts")))

        def build(store, reader, name):
            the_idea = self._idea_of(reader, idea)
            if the_idea is None:
                raise demo.DemoError("this copy has no idea yet, so there is nothing to demo")
            replaces = demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": the_idea})) or ""
            listed = [(sid or actions.new_item_id("DemoStep", name), parts, text)
                      for sid, text, parts in steps]
            return demo.build_steps(person, name, actions.new_item_id("Demo", name), the_idea,
                                    listed, replaces, deadline)
        item_id, text = self._demo_text(build)
        self._save_demo_draft(text, item_id)
        return 201, {"ok": True, "id": item_id, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    def make_demo_run(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        if set(body) != {"step"} or not isinstance(body["step"], str):
            raise WriteError(400, "give exactly step (the id of the demo step that was run), as text")
        step = body["step"]

        def build(store, reader, name):
            return demo.build_run(person, name, actions.new_item_id("Run", name), step)
        item_id, text = self._demo_text(build)
        self._save_demo_draft(text, item_id)
        return 201, {"ok": True, "id": item_id, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    # ---- the event (docs/event-screen.md, docs/event.md) ---------------------------------------
    # An event draft is checked word for word against the pasted pages before anything is saved;
    # the pastes go to `sources/<sha256>.txt` and the unsigned statement to `drafts/`.

    def _check_text(self, text: str) -> None:
        """Ask `up` whether a person's statement fits, before any passkey is asked for (409)."""
        self._check_demo(DemoDraft("", text, None))

    def _source_text(self, key: str, raw: dict) -> str:
        """The page a source entry stands for: its paste, or the paste saved earlier under its sha256."""
        paste, sha = raw.get("paste"), raw.get("sha256")
        if (paste is None) == (sha is None):
            raise WriteError(400, f"source {key} gives either paste or sha256, not both and not neither")
        if paste is not None:
            if not isinstance(paste, str):
                raise WriteError(400, f"the paste of source {key} must be text")
            if assistant._broken(paste):
                raise WriteError(422, "The pasted text holds a broken character.")
            paste = paste.strip()
            if not paste:
                raise WriteError(422, f"the page pasted for source {key} is empty")
            if len(paste) > eventtext.PASTE_MAX:
                raise WriteError(422, f"the page pasted for source {key} is longer than "
                                      f"{eventtext.PASTE_MAX:,} characters")
            return paste
        if not isinstance(sha, str) or not SHA256.fullmatch(sha):
            raise WriteError(400, f"the sha256 of source {key} must be 64 lowercase hex characters")
        try:
            text = (self.root / "sources" / f"{sha}.txt").read_text(encoding="utf-8")
        except OSError:
            text = None
        if text is None or eventtext.sha256_text(text) != sha:
            raise WriteError(422, f"the page for source {key} is not saved on this laptop: paste it again")
        return text

    def _save_source(self, sha: str, text: str) -> None:
        folder = self.root / "sources"
        final = folder / f"{sha}.txt"
        if final.is_file():
            return
        tmp = folder / f".{sha}.{secrets.token_hex(4)}.tmp"
        try:
            folder.mkdir(exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, final)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise WriteError(500, "the pasted page could not be written to the sources folder") from None

    @staticmethod
    def _shown(words: str) -> str:
        words = eventtext.normal(words)
        return words if len(words) <= 80 else words[:80].rstrip() + "…"

    def make_event_suggestion(self, body: dict) -> tuple[int, dict]:
        """`POST /api/event/suggest`: the assistant's suggestion for one pasted page, through Claude Code or the person's own key."""
        person = self._need_person()
        if set(body) != {"source", "paste"}:
            raise WriteError(400, "give exactly source (the page's key) and paste, each as text")
        key, paste = body["source"], body["paste"]
        if not isinstance(key, str) or not isinstance(paste, str):
            raise WriteError(400, "give exactly source (the page's key) and paste, each as text")
        if not SOURCE_KEY.fullmatch(key):
            raise WriteError(422, "a source key is 1 to 20 lowercase letters or digits")
        if not assistant.connected():
            raise WriteError(503, assistant.NEEDS_KEY)
        try:
            rec = assistant.begin_event(self.root, paste, person)
        except assistant.EventBusy as e:
            raise WriteError(429, str(e)) from None
        except assistant.SuggestionError as e:
            why = str(e)
            if why == assistant.NEEDS_KEY:
                raise WriteError(503, why) from None
            raise WriteError(413 if "longer than" in why else 422, why) from None
        threading.Thread(target=self._finish_event_suggestion, args=(rec,), daemon=True).start()
        return 202, {"ok": True, "id": rec["id"], "source": key, "status": "writing"}

    def _finish_event_suggestion(self, rec: dict) -> None:
        """The background call of an event suggestion; `assistant.finish_event` saves the end state."""
        try:
            assistant.finish_event(self.root, rec)
        except Exception as e:  # the record stays "writing" on disk and is read as failed (STOPPED)
            print(f"event suggestion {rec['id']} could not be saved: {type(e).__name__}", flush=True)

    def get_event_suggestion(self, suggestion_id: str) -> tuple[int, dict]:
        """`GET /api/event/suggest/<id>`: 200 `{"ok", "id", "status": "writing"}` while the call runs; 200 with
        the suggestion (as the screen fills rows from it) when ready; 200 with status "failed" and the plain reason when it failed."""
        path = self._suggestion_path(suggestion_id)
        if not path.is_file():
            raise WriteError(404, "there is no such suggestion")
        rec = self._read_suggestion(path)
        if rec.get("kind") != "event":
            raise WriteError(404, "there is no such suggestion")
        if rec.get("status") == "writing":
            return 200, {"ok": True, "id": rec["id"], "status": "writing"}
        if rec.get("status") != "ready":
            return 200, {"ok": True, "id": rec["id"], "status": "failed",
                         "reason": str(rec.get("reason", "the suggestion could not be written"))}
        s = rec["suggestion"]
        return 200, {"ok": True, "id": rec["id"], "status": "ready", "sha256": rec["pasted_sha256"],
                     "name": s["name"], "deadline": s["deadline"],
                     "lines": [{"name": x["name"], "points": x["points"], "words": x["sentence"]}
                               for x in s["scoring"]],
                     "items": [{"words": x["words"]} for x in s["items"]], "left_out": s["left_out"],
                     "note": "a suggestion is not a team record; check every line against the page "
                             "before signing"}

    def make_event_draft(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        unknown = sorted(set(body) - EVENT_DRAFT_FIELDS)
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are "
                                  + ", ".join(sorted(EVENT_DRAFT_FIELDS)))
        name = _text(body, "name")
        words = _text(body, "deadline_words", "")
        deadline = _text(body, "deadline", "")

        def rows(field, allowed, low, high):
            raw = body.get(field)
            if not isinstance(raw, list) or not low <= len(raw) <= high \
                    or not all(isinstance(e, dict) for e in raw):
                raise WriteError(400, f"{field} must be a list of {low} to {high} entries, each an object")
            for e in raw:
                extra = sorted(set(e) - allowed)
                if extra:
                    raise WriteError(400, f"unknown field {extra[0]!r} in an entry of {field}; the fields are "
                                          + ", ".join(sorted(allowed)))
            return raw
        raw_sources = rows("sources", EVENT_SOURCE_FIELDS, 1, event.MAX_SOURCES)
        raw_lines = rows("lines", EVENT_LINE_FIELDS, 0, eventtext.LINES_MAX)
        raw_items = rows("items", EVENT_ITEM_FIELDS, 0, eventtext.ITEMS_MAX)
        by_id = body.get("line_kinds", {})
        if not isinstance(by_id, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in by_id.items()):
            raise WriteError(400, "line_kinds must be an object of line id to tag, each text")
        for tag in (*by_id.values(), *(e["kind"] for e in raw_lines if "kind" in e)):
            if tag not in event.LINE_KIND_VALUES:
                raise WriteError(422, f"a line's tag is one of {', '.join(event.LINE_KIND_VALUES)}, "
                                      f"not {self._shown(str(tag))!r}")

        pastes: dict[str, str] = {}   # source key -> the page
        sources = []
        for raw in raw_sources:
            key = _text(raw, "key")
            if not SOURCE_KEY.fullmatch(key):
                raise WriteError(422, "a source key is 1 to 20 lowercase letters or digits")
            if key in pastes:
                raise WriteError(422, f"source key {key} is used twice")
            pastes[key] = self._source_text(key, raw)
            sources.append((key, _text(raw, "read"), eventtext.sha256_text(pastes[key]), _text(raw, "address", "")))

        def on_page(source, text, what):
            if source not in pastes:
                raise WriteError(422, f"{what} names source {source!r}, which is not one of the pages given")
            if not eventtext.found(pastes[source], text):
                raise WriteError(422, f"{what}: not in the page: {self._shown(text)}")

        if not eventtext.name_ok(name):
            raise WriteError(422, f"the event's name is one line of 1 to {eventtext.NAME_MAX} characters "
                                  "with no bar")
        if not any(eventtext.found(p, name) for p in pastes.values()):
            raise WriteError(422, f"the event's name: not in the page: {self._shown(name)}")
        if words:
            if not any(eventtext.found(p, words) for p in pastes.values()):
                raise WriteError(422, f"the deadline's words: not in the page: {self._shown(words)}")
            read = eventtext.deadline_utc(words)
            if deadline and read and deadline != read:
                raise WriteError(422, f"the deadline's UTC time ({deadline}) is not the time its words give "
                                      f"({read}): clear the UTC time and the page will read the words")
            if not deadline:
                deadline = read or ""
                if not deadline:
                    raise WriteError(422, "type the deadline as a UTC time: this page could not read "
                                          f"{self._shown(words)} with certainty")

        lines = []
        for n, e in enumerate(raw_lines, 1):
            what = f"scoring line {n}"
            lwords, lname, source = _text(e, "words"), _text(e, "name"), _text(e, "source")
            points = e.get("points")
            if isinstance(points, int) and not isinstance(points, bool):
                points = str(points)
            if not isinstance(points, str):
                raise WriteError(400, f"the points of {what} must be a number or text")
            on_page(source, lwords, what)
            if not eventtext.name_ok(lname) or eventtext.normal(lname) not in eventtext.normal(lwords):
                raise WriteError(422, f"{what}: its name is not inside its words: {self._shown(lname)}")
            if not re.fullmatch(r"[1-9]\d{0,3}", points) or int(points) not in eventtext.points_in(lwords):
                raise WriteError(422, f"{what}: its points ({self._shown(points)}) are not a number in its words")
            tag, given = e.get("kind"), e.get("id")
            if given is not None and given in by_id and tag is not None and by_id[given] != tag:
                raise WriteError(400, f"{what} is tagged {tag} in its row and {by_id[given]} in line_kinds")
            lines.append([given, source, points, lname, lwords, tag if tag is not None else by_id.get(given)])
        items = []
        for n, e in enumerate(raw_items, 1):
            what = f"required item {n}"
            source = _text(e, "source")
            iwords = eventtext.clean_item(_text(e, "words"))
            on_page(source, iwords, what)
            items.append([e.get("id"), source, iwords])
        for row in lines + items:
            if row[0] is not None and not isinstance(row[0], str):
                raise WriteError(400, "an id must be text")

        copy_name = self.copy.name

        def build(reader):
            current = demo.pick_current(reader(event.CURRENT_EVENTS))
            now = eventstate.read_event(reader, current) if current else None
            held_lines = {l["id"]: l for l in (now["lines"] if now else [])}
            held_items = {i["id"]: i for i in (now["items"] if now else [])}
            out_lines, out_items = [], []
            tags = {}
            held_tags = researchstate.read_line_kinds(reader, None, current)   # a tag a person gave stays
            for n, (lid, source, points, lname, lwords, tag) in enumerate(lines, 1):
                if lid is None:
                    lid = actions.new_item_id("Line", copy_name)
                else:
                    h = held_lines.get(lid)
                    if h is None:
                        raise WriteError(422, f"scoring line {n}: {lid} is not a line of the current event; "
                                              "leave its id out")
                    if (h["source"], str(h["points"]), h["name"], h["words"]) != (source, points, lname, lwords):
                        lid = actions.new_item_id("Line", copy_name)
                    elif tag is None and lid in held_tags:
                        tag = held_tags[lid]   # a reused line the request does not tag keeps its tag
                out_lines.append((lid, source, points, lname, lwords))
                if tag is not None:
                    tags[lid] = tag
            unused = sorted(set(by_id) - {e[0] for e in lines})
            if unused:
                raise WriteError(422, f"line_kinds names {unused[0]}, which is not one of the lines given")
            for n, (iid, source, iwords) in enumerate(items, 1):
                if iid is None:
                    iid = actions.new_item_id("Item", copy_name)
                else:
                    h = held_items.get(iid)
                    if h is None:
                        raise WriteError(422, f"required item {n}: {iid} is not an item of the current "
                                              "event; leave its id out")
                    if (h["source"], h["words"]) != (source, iwords):
                        iid = actions.new_item_id("Item", copy_name)
                out_items.append((iid, source, iwords))
            try:
                return event.build_event(person, copy_name, actions.new_item_id("Event", copy_name), name,
                                         sources, out_lines, out_items, replaces=current or "",
                                         deadline=deadline, deadline_words=words, line_kinds=tags)
            except changes.ChangeError as e:  # a DemoError is one
                raise WriteError(422, str(e)) from None
        text = self._read_with(build)
        st = event.parse_event(text)
        self._check_text(text)
        for key, _, sha, _ in sources:
            self._save_source(sha, pastes[key])
        self._save_demo_draft(text, st.event)
        return 201, {"ok": True, "id": st.event, "statement": text, "deadline": st.deadline,
                     "deadline_words": st.deadline_words,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    def _read_with(self, build):
        """Run `build(reader)` on the read-only connection; plain 503 when it cannot answer."""
        try:
            return self.data._read(lambda: build(demostate.Reader(self.data.conn)))
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None

    def make_answers_draft(self, body: dict) -> tuple[int, dict]:
        person = self._need_person()
        if "marks" not in body or set(body) - {"marks", "idea"}:
            raise WriteError(400, "give marks, a list of [thing id, target id] pairs, and optionally idea")
        marks = _tuples(body["marks"], "marks", 2, 2, "[thing id, target id] pairs")
        asked = body.get("idea")
        if asked is not None and not isinstance(asked, str):
            raise WriteError(400, "idea must be an idea's id as text")
        copy_name = self.copy.name

        def build(reader):
            try:
                idea = eventstate.resolve_idea(reader, asked)
            except eventstate.EventStateError as e:
                raise WriteError(e.status, str(e)) from None
            if idea is None:
                raise WriteError(409, "this copy has no idea yet, so nothing can be marked")
            current = demo.pick_current(reader(event.CURRENT_EVENTS))
            if current is None:
                raise WriteError(409, "no event has been confirmed yet, so there is nothing to mark; set the event first")
            replaces = demo.pick_current(reader(event.CURRENT_ANSWERS, {"i": idea})) or ""
            try:
                return event.build_answers(person, copy_name, actions.new_item_id("Answers", copy_name),
                                           idea, current, [tuple(m) for m in marks], replaces)
            except changes.ChangeError as e:
                raise WriteError(422, str(e)) from None
        text = self._read_with(build)
        st = event.parse_answers(text)
        self._check_text(text)
        self._save_demo_draft(text, st.answers)
        return 201, {"ok": True, "id": st.answers, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    def make_judgment_draft(self, body: dict) -> tuple[int, dict]:
        """`POST /api/judgments/drafts`: a person's judgment on one scoring line, saved unsigned as `judgment-...`."""
        person = self._need_person()
        unknown = sorted(set(body) - JUDGMENT_DRAFT_FIELDS)
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are "
                                  + ", ".join(sorted(JUDGMENT_DRAFT_FIELDS)))
        for need in ("line", "answer", "words", "evidence"):
            if need not in body:
                raise WriteError(400, f"give {need}")
        line, answer, words = _text(body, "line"), _text(body, "answer"), _text(body, "words")
        replaces = _text(body, "replaces", "")
        card = body.get("card")
        if card is not None and not isinstance(card, str):
            raise WriteError(400, "card must be a card's id as text")
        evidence = _strings(body["evidence"], "evidence")
        copy_name = self.copy.name
        try:
            text = event.build_judgment(person, copy_name, actions.new_item_id("Judgment", copy_name), line,
                                        answer, words, evidence, replaces, card)
        except changes.ChangeError as e:  # a DemoError is one
            raise WriteError(422, str(e)) from None
        st = event.parse_judgment(text)
        self._check_text(text)
        self._save_demo_draft(text, st.judgment)
        return 201, {"ok": True, "id": st.judgment, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    def make_overturn_draft(self, body: dict) -> tuple[int, dict]:
        """`POST /api/overturns/drafts`: a person's words on one Decided or SaidBack line, saved unsigned as `overturn-...`."""
        person = self._need_person()
        if set(body) != OVERTURN_DRAFT_FIELDS:
            raise WriteError(400, "give exactly target (the id of the line overturned) and words, as text")
        target, words = _text(body, "target"), _text(body, "words")
        copy_name = self.copy.name
        try:
            text = event.build_overturn(person, copy_name, actions.new_item_id("Overturn", copy_name), target, words)
        except changes.ChangeError as e:  # a DemoError is one
            raise WriteError(422, str(e)) from None
        st = event.parse_overturn(text)
        self._check_text(text)
        self._save_demo_draft(text, st.overturn)
        return 201, {"ok": True, "id": st.overturn, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    def make_ask_draft(self, body: dict) -> tuple[int, dict]:
        """`POST /api/asks/drafts`: a person's answer to one waiting Ask (`once`, `always` or `no`, with their own words
        if they give any), saved unsigned as `askanswer-...` (docs/rights.md, "ask answer")."""
        person = self._need_person()
        unknown = sorted(set(body) - ASK_DRAFT_FIELDS)
        if unknown or not {"ask", "answer"} <= set(body):
            raise WriteError(400, ASK_BAD_BODY)
        ask, answer, words = _text(body, "ask"), _text(body, "answer"), _text(body, "words", "")
        if answer not in rights.ANSWER_VALUES:
            raise WriteError(422, ASK_BAD_ANSWER)
        try:
            waiting = queuestate.waiting_asks(self.data)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        if not any(k["id"] == ask for k in waiting):
            raise WriteError(404, ASK_GONE)
        copy_name = self.copy.name
        try:
            text = rights.build_ask_answer(person, copy_name, actions.new_item_id("AskAnswer", copy_name), ask, answer, words)
        except changes.ChangeError as e:  # a DemoError is one
            raise WriteError(422, str(e)) from None
        st = rights.parse_ask_answer(text)
        self._check_text(text)
        self._save_demo_draft(text, st.askanswer)
        return 201, {"ok": True, "id": st.askanswer, "statement": text,
                     "note": "a draft is not a team record; it is saved unsigned in the copy's "
                             "drafts folder"}

    # ---- admitting a teammate's passkey --------------------------------------------------

    def admission(self, body: dict) -> tuple[int, dict]:
        if self.person is not None:
            try:
                current = load_slipbook(self.copy)[0].current(self.person)
            except WriteError:
                current = None
            if current is not None and current.form == "github":
                raise WriteError(409, f"{self.person} is admitted with GitHub and confirms changes "
                                      "in the desktop app, so there is no passkey to make")
        names = {"name", "passkey", "credential", "origin"}
        if set(body) != names or not all(isinstance(body[n], str) for n in names):
            raise WriteError(400, "give exactly name, passkey, credential and origin, each as text")
        name = body["name"]
        if not slips.HELPER_NAME.fullmatch(name):
            raise WriteError(400, "the name is a lowercase name like \"jonathan\" (letters, digits "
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
        """Where the configured person's passkey stands: files only, nothing written. `github`: the
        person's current slip is the GitHub form (`github` is the login, `fingerprint` the key's);
        no passkey is made. `none`: no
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
        if slip is not None and slip.form == "github":
            out.update(state="github", fingerprint=slip.github_fingerprint, github=slip.github)
            return 200, out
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
        was_running = was_running or assistant.event_running(path.stem)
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
            raise WriteError(503, assistant.NOT_CONNECTED)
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
            key = assistant._key()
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
