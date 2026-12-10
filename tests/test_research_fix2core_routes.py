"""A new event draft keeps the line tags of the lines it reuses (docs/app-writes.md): a person whose screen sends no
tags (the `research` switch off) re-confirms the event and the tags survive."""

import json

from test_always_on import ups  # noqa: F401  (a fixture)
from test_app_writes import world  # noqa: F401  (a fixture)
from test_judgment_routes import app, tagged_body  # noqa: F401  (app is a fixture)


def test_a_new_event_draft_that_sends_no_tags_keeps_the_tags_of_the_lines_it_reuses(app):
    app.signed_event(tagged_body(["checkable", "judgment", "mixed", None, "judgment"]))
    now = app.event()
    held = {l["id"]: now["line_kinds"].get(l["id"]) for l in now["lines"]}
    assert sorted(v for v in held.values() if v) == ["checkable", "judgment", "judgment", "mixed"]
    rows = [{"id": l["id"], "source": "a", "name": l["name"], "points": str(l["points"]), "words": l["words"]}
            for l in now["lines"]]
    draft = app.event_draft({**tagged_body([None] * 5), "lines": rows})   # the screen with the switch off: no tags
    d = json.loads(draft["statement"])
    assert d["line_kinds"] == sorted(f"{i}|{k}" for i, k in held.items() if k)
    # a person who picks another tag changes that one only
    rows[0]["kind"] = "mixed"
    d = json.loads(app.event_draft({**tagged_body([None] * 5), "lines": rows})["statement"])
    assert f"{rows[0]['id']}|mixed" in d["line_kinds"]
    assert sorted(x for x in d["line_kinds"] if not x.startswith(rows[0]["id"])) == \
        sorted(f"{i}|{k}" for i, k in held.items() if k and i != rows[0]["id"])
