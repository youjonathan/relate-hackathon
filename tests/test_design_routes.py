"""The page server's design routes (src/gatekeeper/designroutes.py, wired in pageserver.py; docs/pins.md): switched off every
`/api/design` address answers like an unknown one (GET 404, POST 405); the reads; a pick records the pick and a Talk message
from the person to the owner helper with the brief; a mix; a round with no owner; every refusal and its status. Real `up`,
real records, page servers in this process on a port the system gives."""

import http.client
import json

import pytest

from gatekeeper import design, designroutes
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_design_records import a_round, a_version, a_version_picture
from test_pins_records import a_picture, make, pin_body, running  # noqa: F401  (`running` is a fixture)
from test_talk_messages_records import LAPTOP_AGENT, query, world  # noqa: F401  (fixtures)
from test_talk_routes import Live


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")


def ready_round(world, **kw):
    """A round with two versions (the first with a picture) and the helper's advice: its id."""
    rnd = a_round(world, **kw)
    a_version(world, rnd, 1, title="Paste above the row", picture=a_version_picture(world))
    a_version(world, rnd, 2, title="Paste below the row")
    design.record_advice(world.laptop, round=rnd, agent=LAPTOP_AGENT, n=2, why="it keeps the row in view")
    return rnd


def refused(answer, status):
    code, body = answer
    assert code == status and body["ok"] is False and isinstance(body["reason"], str), (code, body)
    assert "\n" not in body["reason"] and "Traceback" not in body["reason"]
    return body["reason"]


def no_origin_post(page, path, body):
    c = http.client.HTTPConnection("127.0.0.1", page.port, timeout=60)
    data = json.dumps(body).encode()
    c.putrequest("POST", path, skip_host=True)
    for k, v in {"Host": f"localhost:{page.port}", "Content-Type": "application/json", "Content-Length": str(len(data))}.items():
        c.putheader(k, v)
    c.endheaders()
    c.send(data)
    status = c.getresponse().status
    c.close()
    return status


def test_switched_off_every_design_address_answers_like_an_unknown_one(world, running, options_off):
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        for path in ("/api/design", f"/api/design/{rnd}"):
            want = page.request("GET", "/api/nothing-here" + path[4:])
            got = page.request("GET", path)
            assert got[0] == 404 and got[0] == want[0] and got[2] == want[2], path
        path = f"/api/design/{rnd}/pick"
        want = page.request("POST", "/api/nothing-here" + path[4:], {"n": 1})
        got = page.request("POST", path, {"n": 1})
        assert got[0] == 405 and got[0] == want[0] and got[2] == want[2]
        assert query(world.laptop, "MATCH (k:DesignPick) RETURN count(k) AS n") == [{"n": 0}]
    finally:
        page.stop()


def test_the_reads_give_the_rounds_and_one_round_with_its_compare(world, running, on):
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        status, body = page.get("/api/design")
        assert status == 200 and body["switched_on"] is True and [r["id"] for r in body["rounds"]] == [rnd]
        assert isinstance(body["owners"], dict)
        status, body = page.get(f"/api/design/{rnd}")
        assert status == 200 and set(body) == {"round", "compare"} and body["round"]["id"] == rnd and body["round"]["state"] == "ready"
        c = body["compare"]
        assert c["kind"] == "design" and c["id"] == rnd and c["can_pick"] is True
        assert c["pick_url"] == f"/api/design/{rnd}/pick" and c["open"] == f"#/compare/{rnd}"
        assert [i["n"] for i in c["items"]] == [1, 2] and [i["state"] for i in c["items"]] == ["open", "open"]
        assert c["advice"]["n"] == 2 and c["pick"] is None
        assert refused(page.get("/api/design/designround-nope"), 404) == "there is no such round"
        assert refused(page.get("/api/design/Not%20An%20Id"), 404) == "there is no such round"
    finally:
        page.stop()


def test_a_plain_pick_records_the_pick_and_the_brief_to_the_owner(world, running, on):
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        status, body = page.post(f"/api/design/{rnd}/pick", {"n": 2})[:2]
        assert status == 200 and body["pick"].startswith("designpick-") and body["message"]
        [row] = query(world.laptop, "MATCH (m:Message {id: $i})-[:SENT_TO]->(a:Agent) RETURN m.words AS w, m.by AS by, a.id AS a", i=body["message"])
        assert row["a"] == LAPTOP_AGENT and row["by"] == JONATHAN
        assert row["w"].startswith("Jonathan picked version 2 of ") and "‘Paste below the row’, branch design/ab12cd34-v2" in row["w"]
        assert "The other versions' branches stay as they are." in row["w"] and len(row["w"]) <= 500
        [pick] = query(world.laptop, "MATCH (k:DesignPick {id: $i}) RETURN k.n AS n, k.words AS w, k.message AS m, k.by AS by", i=body["pick"])
        assert pick == {"n": "2", "w": "", "m": body["message"], "by": JONATHAN}
        got = page.get(f"/api/design/{rnd}")[1]
        assert got["round"]["state"] == "picked" and got["compare"]["pick"]["n"] == 2
        assert [i["state"] for i in got["compare"]["items"]] == ["kept", "picked"] and got["compare"]["can_pick"] is True
    finally:
        page.stop()


def test_a_mix_in_words_names_the_versions_and_picks_none(world, running, on):
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        status, body = page.post(f"/api/design/{rnd}/pick", {"words": "left side of 1, right side of 2"})[:2]
        assert status == 200
        [row] = query(world.laptop, "MATCH (m:Message {id: $i}) RETURN m.words AS w", i=body["message"])
        assert "‘left side of 1, right side of 2’" in row["w"] and "1 ‘Paste above the row’ on design/ab12cd34-v1" in row["w"]
        assert "2 ‘Paste below the row’ on design/ab12cd34-v2" in row["w"] and len(row["w"]) <= 500
        [pick] = query(world.laptop, "MATCH (k:DesignPick {id: $i}) RETURN k.n AS n, k.words AS w", i=body["pick"])
        assert pick == {"n": "", "w": "left side of 1, right side of 2"}
        got = page.get(f"/api/design/{rnd}")[1]["compare"]
        assert [i["state"] for i in got["items"]] == ["kept", "kept"] and got["pick"]["n"] is None
        # words that name only one version name only that one
        status, body = page.post(f"/api/design/{rnd}/pick", {"words": "just the 2 please"})[:2]
        [row] = query(world.laptop, "MATCH (m:Message {id: $i}) RETURN m.words AS w", i=body["message"])
        assert "2 ‘Paste below the row’" in row["w"] and "1 ‘Paste above" not in row["w"]
    finally:
        page.stop()


def test_a_long_mix_keeps_the_brief_within_500_characters(world, running, on):
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        words = "take the left side of 1 and the right side of 2, " + "x" * 440
        status, body = page.post(f"/api/design/{rnd}/pick", {"words": words})[:2]
        assert status == 200
        [row] = query(world.laptop, "MATCH (m:Message {id: $i}) RETURN m.words AS w", i=body["message"])
        assert len(row["w"]) <= 500
    finally:
        page.stop()


def test_a_round_with_no_owner_records_the_pick_with_no_message(world, running, on):
    rnd = ready_round(world, owner=None)
    page = Live(world.laptop)
    try:
        status, body = page.post(f"/api/design/{rnd}/pick", {"n": 1})[:2]
        assert status == 200 and body["message"] == "" and body["pick"]
        assert query(world.laptop, "MATCH (m:Message) RETURN count(m) AS n") == [{"n": 0}]
        assert query(world.laptop, "MATCH (k:DesignPick {id: $i}) RETURN k.message AS m", i=body["pick"]) == [{"m": ""}]
    finally:
        page.stop()


def test_every_refusal_has_its_status_and_records_nothing(world, running, on):
    waiting = a_round(world)
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        path = f"/api/design/{rnd}/pick"
        assert refused(page.post(f"/api/design/{waiting}/pick", {"n": 1})[:2], 409) == designroutes.NOT_READY
        assert refused(page.post("/api/design/designround-nope/pick", {"n": 1})[:2], 404) == "there is no such round"
        assert refused(page.post(path, {"n": 7})[:2], 422).startswith("version 7 is not one of")
        for body in ({}, {"words": ""}, {"words": "   "}, {"n": None}):
            assert refused(page.post(path, body)[:2], 422) == designroutes.NEITHER, body
        for body in ({"n": "2"}, {"n": True}, {"n": 1.5}, {"words": 5}, {"words": "x" * 501}):
            assert refused(page.post(path, body)[:2], 422), body
        assert no_origin_post(page, path, {"n": 1}) == 403
        assert query(world.laptop, "MATCH (k:DesignPick) RETURN count(k) AS n") == [{"n": 0}]
        assert query(world.laptop, "MATCH (m:Message) RETURN count(m) AS n") == [{"n": 0}]
    finally:
        page.stop()


def test_a_page_with_no_person_answers_503_to_a_pick_and_still_reads(world, running, on):
    rnd = ready_round(world)
    page = Live(world.laptop, person=None)
    try:
        assert page.get("/api/design")[0] == 200
        status, body = page.get(f"/api/design/{rnd}")
        assert status == 200 and body["compare"]["can_pick"] is False
        assert refused(page.post(f"/api/design/{rnd}/pick", {"n": 1})[:2], 503) == designroutes.NO_PERSON
    finally:
        page.stop()


def test_the_brief_is_cut_to_fit_and_names_the_versions():
    rnd = {"picture": {"step_title": "Paste"},
           "versions": [{"n": i, "title": "T" * 120, "branch": f"design/ab12cd34-v{i}"} for i in (1, 2, 3, 4)]}
    plain = designroutes.brief(rnd, "Emma", 2, "")
    assert plain.startswith("Emma picked version 2 of the options for the step ‘Paste’ (‘") and "branch design/ab12cd34-v2)" in plain
    assert "“" not in plain and "”" not in plain
    mix = designroutes.brief(rnd, "Emma", None, "left side of 1, right side of 3")
    assert len(mix) <= 500 and "design/ab12cd34-v1" in mix and "design/ab12cd34-v3" in mix and "v2" not in mix
    everything = designroutes.brief(rnd, "Emma", None, "make it calmer")
    assert len(everything) <= 500 and all(f"v{i}" in everything for i in (1, 2, 3, 4))


def test_the_brief_has_no_double_quotes_inside_and_no_full_stop_before_a_closing_quote():
    rnd = {"picture": {"step_title": "Paste"},
           "versions": [{"n": 1, "title": "The “calm” one.", "branch": "design/ab12cd34-v1"},
                        {"n": 2, "title": "Bigger.", "branch": "design/ab12cd34-v2"}]}
    plain = designroutes.brief(rnd, "Emma", 1, "")
    assert "‘The ‘calm’ one’" in plain and "“" not in plain and "”" not in plain and ".’" not in plain
    mix = designroutes.brief(rnd, "Emma", None, "the “calm” header of 1, bigger text of 2.")
    assert "‘the ‘calm’ header of 1, bigger text of 2’" in mix and "‘The ‘calm’ one’" in mix and "‘Bigger’" in mix
    assert "“" not in mix and "”" not in mix and ".’" not in mix
