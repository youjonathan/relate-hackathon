"""A note that names people stays on this laptop (docs/research.md, "Notes about named people"): the note command's
`--about-people` saves it only at `DIR/local-notes/<id>.json`, `GET /api/research` lists it with `"local": true` and its
intended links, and `POST /api/research/share` records it and its links through `up` (NOTED by the page server's person) and
removes the file. Against a real running `up` and a real page server in temporary folders; passkeys are software passkeys."""

import json

import pytest

from gatekeeper import eventtext, researchstate
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_crew_routes import Page, page, world  # noqa: F401  (fixtures)
from test_event_statements import LN1
from test_hooks import rows
from test_research_command import notes, note, ready, refused

TEXT = "Dana Reyes judged last year and praised one thing working perfectly.\nShe built the winning scheduler."
SHA = eventtext.sha256_text(TEXT)
TITLE = "Dana Reyes, a judge"


def kept(world, tmp_path, *extra):
    f = tmp_path / "page.txt"
    f.write_text(TEXT, encoding="utf-8")
    return note(world, "--title", TITLE, "--summary", "What last year's judge praised", "--text-file", str(f),
                "--supports", LN1, "--about-people", *extra)


def local_files(world):
    folder = world.laptop / "local-notes"
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def test_about_people_keeps_the_note_on_this_laptop_and_records_nothing(world, ups, tmp_path):
    ready(world, ups)
    before = (world.laptop / "changes.jsonl").read_text()
    done = kept(world, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "Kept on this laptop only" in done.stdout and "It is about named people" in done.stdout
    assert 'supports ScoringLine "Creativity"' in done.stdout and "Share with the team" in done.stdout
    assert notes(world) == [] and rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id") == []
    assert (world.laptop / "changes.jsonl").read_text() == before   # no record was written, so nothing can be synced
    assert TITLE not in "".join(p.read_text() for p in world.laptop.glob("*.jsonl"))
    [path] = local_files(world)
    data = json.loads(path.read_text())
    assert path.name == data["id"] + ".json" and data["id"].startswith("researchnote-laptop-")
    assert (data["title"], data["sha256"], data["read"]) == (TITLE, SHA, data["read"])
    assert data["links"] == [{"stance": "supports", "kind": "ScoringLine", "id": LN1, "name": "Creativity"}]
    assert data["added_by"]["kind"] == "helper" and data["at"].endswith("Z")
    assert (world.laptop / "sources" / f"{SHA}.txt").read_text() == TEXT   # the pasted text is kept as for any note
    assert kept(world, tmp_path).returncode == 0 and len(local_files(world)) == 1   # the same note again is the same file


def test_a_note_without_the_flag_is_recorded_for_the_team_at_once(world, ups, tmp_path):
    ready(world, ups)
    f = tmp_path / "page.txt"
    f.write_text(TEXT, encoding="utf-8")
    done = note(world, "--title", TITLE, "--summary", "s", "--text-file", str(f))
    assert done.returncode == 0 and len(notes(world)) == 1 and local_files(world) == []


def test_about_people_checks_its_links_like_any_note(world, ups, tmp_path):
    ready(world, ups)
    refused(kept(world, tmp_path, "--supports", "line-laptop-nowhere"), "no item has the id line-laptop-nowhere")
    assert local_files(world) == []


def test_the_research_answer_lists_a_kept_note_marked_local_with_its_intended_links(world, ups, tmp_path, page):
    ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    answer = page().research()
    [n] = [n for n in answer["notes"] if n.get("local")]
    assert n["title"] == TITLE and n["local"] is True and n["saved"] is True and n["sha256"] == SHA
    assert n["links"] == [{"id": LN1, "kind": "ScoringLine", "name": "Creativity", "stance": "supports", "dropped": False}]
    assert (n["cited_by"], n["replaces"], n["replaced_by"], n["flags"]) == ([], None, None, [])
    assert set(n) == {"id", "title", "summary", "address", "sha256", "read", "at", "saved", "added_by", "links", "cited_by",
                      "replaces", "replaced_by", "flags", "local"}
    # it is no evidence on the scorecard: it is in no graph
    line = {l["id"]: l for l in answer["scorecard"]["lines"]}[LN1]
    assert all(not v for v in line["evidence"].values())


def test_the_research_command_names_a_kept_note_and_says_it_is_not_shared(world, ups, tmp_path):
    import subprocess, sys
    from test_always_on import ENV
    ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    world.close_all()
    done = subprocess.run([sys.executable, "-m", "gatekeeper", "research", str(world.laptop)], capture_output=True, text=True, env=ENV,
                          timeout=180)
    assert done.returncode == 0 and f'"{TITLE}"' in done.stdout and "kept on this laptop only: names people" in done.stdout


def test_sharing_records_the_note_and_its_links_noted_by_the_person_and_removes_the_file(world, ups, tmp_path, page):
    ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    [path] = local_files(world)
    local_id = path.stem
    p = page()
    status, body = p.call("POST", "/api/research/share", {"note": local_id})
    assert status == 200 and body["ok"] is True and body["note"] == local_id and body["lines"][0].startswith("Recorded note ")
    assert local_files(world) == []
    [n] = notes(world)
    assert n["title"] == TITLE and n["sha"] == SHA
    noted = rows(world, "MATCH (a)-[:NOTED]->(n:ResearchNote) RETURN labels(a)[0] AS kind, a.name AS name, n.id AS id")
    assert noted == [{"kind": "Person", "name": "jonathan", "id": n["id"]}]
    assert [(r["a"], r["b"]) for r in rows(world, "MATCH (a:ResearchNote)-[:SUPPORTS]->(b) RETURN a.id AS a, b.id AS b")] == [(n["id"], LN1)]
    answer = p.research()
    assert [x["id"] for x in answer["notes"]] == [n["id"]] and not any(x.get("local") for x in answer["notes"])
    line = {l["id"]: l for l in answer["scorecard"]["lines"]}[LN1]
    assert [e["id"] for e in line["evidence"]["for"]] == [n["id"]]   # it is evidence now


def test_a_note_shared_twice_or_never_kept_is_refused_in_one_line(world, ups, tmp_path, page):
    ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    local_id = local_files(world)[0].stem
    p = page()
    assert p.call("POST", "/api/research/share", {"note": local_id})[0] == 200
    status, body = p.call("POST", "/api/research/share", {"note": local_id})
    assert status == 409 and body["ok"] is False and "is not kept on this laptop" in body["reason"] and "\n" not in body["reason"]
    assert len(notes(world)) == 1
    for bad in ("researchnote-laptop-0000000000000000", "../../keys/x", "", "A B"):
        assert p.call("POST", "/api/research/share", {"note": bad})[0] == 409, bad
    for body_ in ({}, {"note": 5}, {"note": local_id, "extra": 1}):
        assert p.call("POST", "/api/research/share", body_)[0] == 400, body_


def test_sharing_needs_the_page_servers_person_and_the_pages_own_origin(world, ups, tmp_path, page):
    ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    local_id = local_files(world)[0].stem
    status, body = page(person=None).call("POST", "/api/research/share", {"note": local_id})
    assert status == 422 and "without --person" in body["reason"]
    assert page().call("POST", "/api/research/share", {"note": local_id}, origin=False)[0] == 403
    assert len(local_files(world)) == 1 and notes(world) == []


def test_a_share_the_gatekeeper_cannot_take_leaves_the_file_where_it_is(world, ups, tmp_path, page):
    up = ready(world, ups)
    assert kept(world, tmp_path).returncode == 0
    local_id = local_files(world)[0].stem
    p = page(person="zed")   # a person who has confirmed nothing on this team
    status, body = p.call("POST", "/api/research/share", {"note": local_id})
    assert status == 422 and "zed has confirmed nothing on this team yet" in body["reason"]
    assert len(local_files(world)) == 1 and notes(world) == []
    assert researchstate.kinds_have_notes  # (the read side of the same copy is unchanged)
    assert up is not None


def test_the_share_address_is_listed_among_the_write_addresses():
    from gatekeeper import pageserver
    assert "/api/research/share" in pageserver.WRITE_ADDRESSES
