"""The page server's video routes (src/gatekeeper/video/routes.py, wired in pageserver.py; docs/video.md "From the app"):
switched off every `/api/video` address answers like an unknown one; switched on, `GET /api/video`, the file route and
each POST, on a seeded copy (an idea, a demo and a signed event) with a project checkout, a page server in this process
on a port the system gives, and every helper call going to the stand-in `tests/video_standin.py` (the steps run as
`python -m gatekeeper video ...` children, as a person types them, with `--claude` the stand-in). No real `claude`, no
browser. Clipboard's people are Jonathan, Matthew and Emma."""

import http.client
import json
import os
import shutil
import signal
import subprocess
import threading

import pytest

from gatekeeper import crew, pageserver
from gatekeeper.video import check, make, rules
from gatekeeper.video.codechecks import mmss as codechecks_mmss
from test_always_on import wait_for
from test_demo_state import clock, world  # noqa: F401  (fixtures)
from test_talk_facts import played_until
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test starts a real claude)
from test_video_make import CLAUDE, THREE, standin, team, tones  # noqa: F401  (fixtures and the stand-in's command)

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are not installed here, so the video routes have nothing to run")


PLAYED_TO = "2026-11-28T11:05:00Z"     # the saved example's records up to this time


@pytest.fixture(autouse=True)
def stand_in_only(monkeypatch, standin):  # noqa: F811
    """The page server's `claude` is the stand-in; the look at it (`claude --version`) may not reach a real one either."""
    monkeypatch.setenv("RELATE_VIDEO_CLAUDE", CLAUDE)
    real = crew.check_claude

    def guarded(claude):
        assert "video_standin" in claude, f"a test is about to start a real {claude!r}"
        return real(claude)
    monkeypatch.setattr(crew, "check_claude", guarded)


class Page:
    """One page server in this process, in a thread."""

    def __init__(self, copy, project, person="jonathan", gate="admitted"):
        self.copy = copy
        self.server = pageserver.make_server(copy, 0, person, str(project) if project else None)
        if gate:   # who may confirm is the app's own gate (`AppWrites.passkey_state`); the seeded copy has no slips, so it answers as given
            self.server.writes.passkey_state = lambda: (200, {"ok": True, "state": gate})
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def raw(self, method, path, body=None, headers=None):
        """`(status, headers, bytes)`."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        data = b"" if body is None else json.dumps(body).encode("utf-8")
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        c.putheader("Origin", f"http://localhost:{self.port}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        c.endheaders()
        c.send(data)
        r = c.getresponse()
        got = r.read()
        out = (r.status, {k.lower(): v for k, v in r.getheaders()}, got)
        c.close()
        return out

    def request(self, method, path, body=None):
        status, _, got = self.raw(method, path, body)
        text = got.decode("utf-8")
        assert "Traceback" not in text
        try:
            return status, json.loads(text), text
        except ValueError:
            return status, text, text

    def get(self, path):
        return self.request("GET", path)[:2]

    def post(self, path, body):
        return self.request("POST", path, body)[:2]

    def idle(self, timeout=90):
        """The detached step has ended; returns what `last` says about it."""
        def done():
            got = self.get("/api/video")[1]
            return got["last"] if got["running"] is None and got["last"] is not None else None
        return wait_for(done, "the step to end", timeout)

    def stop(self):
        run = self.server.video.running()
        if run:
            try:
                os.kill(run["pid"], signal.SIGTERM)
            except OSError:
                pass
        self.server.shutdown()
        self.thread.join(timeout=10)
        self.server.server_close()
        self.server.data.close()


@pytest.fixture
def page(team):  # noqa: F811
    project, copy = team
    p = Page(copy, project)
    yield p
    p.stop()


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    """The saved example played to 11:05: a plan with a product statement and parts (the seeded team above has none)."""
    return played_until(tmp_path_factory.mktemp("example"), PLAYED_TO)


@pytest.fixture
def plan_page(example, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")
    project = tmp_path / "project"
    project.mkdir()
    rules.init(project)
    p = Page(example, project)
    yield p
    p.stop()
    for name in ("suggestions", "talk"):
        shutil.rmtree(example / name, ignore_errors=True)
    shutil.rmtree(example.parent / "video", ignore_errors=True)


def video_file(tmp_path, seconds=3, name="our-cut.mp4"):
    out = tmp_path / name
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=320x180:r=30:d={seconds}",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest", "-pix_fmt", "yuv420p", str(out)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return out


def drafted(page):
    """A make with its script drafted by the stand-in helper, approved by the page server's person."""
    assert page.post("/api/video/make", {})[0] == 202
    assert page.idle()["ok"] is True
    assert page.post("/api/video/script", {"action": "approve"})[0] == 200


# ---- the switch is off ------------------------------------------------------------------------

def test_switched_off_every_video_address_answers_like_an_unknown_address(team, monkeypatch):  # noqa: F811
    project, copy = team
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    page = Page(copy, project)
    try:
        assert pageserver.switches().get("video") is False
        for method, path, body in (("GET", "/api/video", None), ("GET", "/api/video/", None),
                                   ("GET", "/api/video/file/x/picks.html", None), ("GET", "/api/video/anything", None),
                                   ("POST", "/api/video/make", {}), ("POST", "/api/video/check", {"file": "/x.mp4"}),
                                   ("POST", "/api/video/script", {"action": "approve"}), ("POST", "/api/video/pick", {}),
                                   ("POST", "/api/video/file/x/pick", {}), ("POST", "/api/video/voice", {}),
                                   ("POST", "/api/video/note", {}), ("POST", "/api/video/keep", {}),
                                   ("POST", "/api/video/rules", {}), ("POST", "/api/video/notes/N1/part", {})):
            unknown = "/api/nothing-here" + path[len("/api/video"):]
            got, want = page.request(method, path, body), page.request(method, unknown, body)
            assert got[0] == want[0] and got[2] == want[2], (method, path, got, want)
        assert page.get("/api/video")[0] == 404 and page.post("/api/video/make", {})[0] == 405
        assert page.get("/api/switches")[1]["video"] is False
        assert not (copy.parent / "video").exists() and not (project / "demo-video" / "script.toml").exists()
    finally:
        page.stop()


# ---- GET /api/video ---------------------------------------------------------------------------

def test_the_read_has_the_whole_shape_and_never_a_starter_rules_quote(page):
    status, got = page.get("/api/video")
    assert status == 200 and got["switch"] is True and got["project"] is True
    assert got["can_make"] is True and got["why_not"] is None and got["running"] is None and got["last"] is None
    assert got["make"] is None and got["script"] is None and got["moments"] == [] and got["check"] is None and got["notes"] == []
    assert isinstance(got["why_not_pages"], (str, type(None)))
    assert len(got["rules"]) == 32
    r14 = next(r for r in got["rules"] if r["id"] == "R14")
    assert set(r14) == {"id", "words", "why", "check", "on", "scope", "source", "evidence", "pieces"}
    assert r14["evidence"] == f"from {r14['pieces']} pieces of feedback" and r14["pieces"] > 0
    assert '"' not in r14["evidence"] and all("quote" not in r for r in got["rules"])


def test_without_a_project_nothing_can_be_made_and_every_write_says_why(team):  # noqa: F811
    _, copy = team
    page = Page(copy, None)
    try:
        got = page.get("/api/video")[1]
        assert got["project"] is False and got["can_make"] is False and "--project" in got["why_not"]
        assert len(got["rules"]) == 32 and got["script"] is None
        for path, body in (("make", {}), ("check", {"file": "/x.mp4"}), ("script", {"action": "approve"}), ("pick", {"moment": "M1", "option": "plain"}),
                           ("voice", {"take": "/x.wav"}), ("note", {"at": "0:01", "words": "x"}), ("keep", {"note": "N1", "no": True}),
                           ("rules", {"action": "off", "id": "R1"})):
            status, answer = page.post(f"/api/video/{path}", body)
            assert status == 422 and "--project" in answer["reason"], (path, answer)
    finally:
        page.stop()


# ---- make, script, moments, pick, voice -----------------------------------------------------------

def test_make_drafts_the_script_then_the_next_steps_follow_the_approval(page, team):  # noqa: F811
    project, _ = team
    status, started = page.post("/api/video/make", {})
    assert status == 202 and started["what"] == "script" and isinstance(started["pid"], int)
    assert page.idle()["ok"] is True
    got = page.get("/api/video")[1]
    assert got["make"]["steps"]["script"]["state"] == "needs a person" and got["script"]["approved"] is False
    assert [x["words"] for x in got["script"]["lines"]] == [x["words"] for x in THREE]
    assert (project / "demo-video" / "script.toml").is_file()
    status, answer = page.post("/api/video/make", {})   # not approved yet: the next step is a person's
    assert status == 422 and "approval" in answer["reason"]
    status, answer = page.post("/api/video/script", {"action": "edit", "id": "L2", "words": "Jonathan opens the board."})
    assert status == 200 and answer["approved"] is False and answer["lines"][1]["words"] == "Jonathan opens the board."
    status, answer = page.post("/api/video/script", {"action": "add", "id": "L1", "words": "A new line."})
    assert status == 200 and answer["added"] == "L4" and len(answer["lines"]) == 4
    assert page.post("/api/video/script", {"action": "drop", "id": "L4"})[1]["lines"] == page.get("/api/video")[1]["script"]["lines"]
    status, answer = page.post("/api/video/script", {"action": "approve"})
    assert status == 200 and answer["approved"] is True
    got = page.get("/api/video")[1]["script"]
    assert got["approved_by"] == "jonathan" and got["approved"] is True and len(got["sha256"]) == 64
    assert page.post("/api/video/script", {"action": "edit", "id": "L1", "words": "A changed line."})[1]["approved"] is False
    assert page.post("/api/video/script", {"action": "approve"})[0] == 200
    # the next step builds the moments
    assert page.post("/api/video/make", {})[1]["what"] == "moments"
    assert page.idle()["ok"] is True
    got = page.get("/api/video")[1]
    assert [m["id"] for m in got["moments"]] == ["M1", "M2", "M3"] and got["make"]["steps"]["moments"]["state"] == "done"
    assert all(m["open"] for m in got["moments"]) and got["moments"][0]["words"] == "A changed line."
    assert got["make"]["steps"]["picks"]["state"] == "needs a person"
    # every open choice is the team's: the next step is the filming, which needs an address
    status, answer = page.post("/api/video/make", {})
    assert status == 202 and answer["what"] == "film"
    assert page.idle()["ok"] is False   # no address yet: the step's own refusal comes back as `last.line`


def test_the_script_routes_refuse_each_bad_shape(page):
    drafted(page)
    for body, word in (({"action": "dance"}, "action must be"), ({"action": "edit", "id": "L1"}, "words must be text"),
                       ({"action": "edit", "id": "L9", "words": "x"}, "L9"), ({"action": "edit", "id": "L1", "words": "x" * 1001}, "at most"),
                       ({"action": "drop", "id": 3}, "id must be text"), ({"action": "edit", "id": "L1", "words": "a\x00b"}, "control"),
                       ({"action": "approve", "stray": 1}, "takes only these fields")):
        status, answer = page.post("/api/video/script", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    assert page.post("/api/video/make", {"step": "dance"})[1]["reason"].startswith("step must be")
    assert page.post("/api/video/make", {"address_base": "ftp://x"})[0] == 422
    assert page.post("/api/video/make", {"minutes": 0})[0] == 422 and page.post("/api/video/make", {"cap_usd": True})[0] == 422
    for cap in (0, 0.001, -1):     # a cap under a cent would count as no cap at all
        assert page.post("/api/video/make", {"cap_usd": cap})[0] == 422, cap
        assert page.post("/api/video/check", {"file": "/x.mp4", "cap_usd": cap})[0] == 422, cap
    assert page.post("/api/video/make", {"new": "yes"})[0] == 422 and page.post("/api/video/make", {"step": "script"})[0] == 422


def test_approving_needs_the_page_servers_person(team):  # noqa: F811
    project, copy = team
    page = Page(copy, project, person=None)
    try:
        assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
        status, answer = page.post("/api/video/script", {"action": "approve"})
        assert status == 422 and "--person" in answer["reason"]
        assert page.get("/api/video")[1]["script"]["approved"] is False
    finally:
        page.stop()


def test_approving_goes_through_the_apps_own_gate_for_who_may_confirm(team):  # noqa: F811
    project, copy = team
    for gate, status, word in (("admitted", 200, None), ("github", 403, "desktop app, not in a browser"), ("none", 403, "no admitted passkey"),
                               ("waiting", 403, "no admitted passkey"), (None, 403, "no admitted passkey")):   # None: the app's real answer for a copy with no slips
        page = Page(copy, project, gate=gate)
        try:
            if page.get("/api/video")[1]["script"] is None:
                assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
            got, answer = page.post("/api/video/script", {"action": "approve"})
            assert got == status, (gate, got, answer)
            if word:
                assert word in answer["reason"], (gate, answer)
                assert page.get("/api/video")[1]["script"]["approved"] is False
            else:
                assert answer["approved"] is True
                page.post("/api/video/script", {"action": "edit", "id": "L1", "words": "Changed " + gate})   # clears it for the next round
        finally:
            page.stop()


def test_a_pick_is_saved_through_both_addresses_and_a_bad_one_is_refused(page, team):  # noqa: F811
    project, _ = team
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
    make_id = page.get("/api/video")[1]["make"]["id"]
    status, answer = page.post("/api/video/pick", {"moment": "M1", "option": "plain"})
    assert status == 200 and answer == {"ok": True, "moment": "M1", "option": "plain"}
    moments = make.load_moments(project)["moments"]
    assert moments[0]["pick"] == "plain" and moments[0]["template"] == "plain"
    assert page.post(f"/api/video/file/{make_id}/pick", {"moment": "M3", "option": "ending"})[0] == 200   # the picks page's own address
    assert next(m for m in page.get("/api/video")[1]["moments"] if m["id"] == "M3")["pick"] == "ending"
    for body, word in (({"moment": "M9", "option": "plain"}, "no moment M9"), ({"moment": "M1", "option": "dance"}, "not an option"),
                       ({"moment": "M1"}, "option must be text"), ({"moment": "M1", "option": "plain", "x": 1}, "takes only")):
        status, answer = page.post("/api/video/pick", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    assert page.post("/api/video/file/no-such-make/pick", {"moment": "M1", "option": "plain"})[0] == 404
    assert page.post("/api/video/file/..%2f..%2fx/pick", {"moment": "M1", "option": "plain"})[0] == 404


def test_a_pick_through_a_makes_own_address_goes_to_that_make(page, team, monkeypatch):  # noqa: F811
    _, copy = team
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
    old = make.newest(copy)
    newer = make.new_make(copy)
    assert newer.name > old.name and make.newest(copy) == newer
    seen = []
    monkeypatch.setattr(make, "pick", lambda project, moment, option, mk=None: seen.append(mk))
    assert page.post(f"/api/video/file/{old.name}/pick", {"moment": "M1", "option": "plain"})[0] == 200
    assert page.post("/api/video/pick", {"moment": "M1", "option": "plain"})[0] == 200
    assert seen == [old, newer]
    check_id = next(check.checks_dir(copy).glob("*"), None)
    assert check_id is None or page.post(f"/api/video/file/{check_id.name}/pick", {"moment": "M1", "option": "plain"})[0] == 404


def test_keep_makes_the_rules_file_when_the_team_has_none(page, team):  # noqa: F811
    project, _ = team
    (project / "demo-video" / "rules.toml").unlink()
    assert page.post("/api/video/note", {"at": "0:41", "words": "the label leaves too soon", "ask": False})[0] == 201
    status, answer = page.post("/api/video/keep", {"note": "N1", "yes": True, "words": "Keep each label up long enough"})
    assert status == 200 and answer["rule"] == "T1", answer
    assert rules.find(rules.load(rules.rules_path(project)), "T1")["words"] == "Keep each label up long enough"


def test_the_voice_by_path_is_a_take_for_a_file_and_clips_for_a_folder(page, tmp_path):
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
    status, answer = page.post("/api/video/voice", {"path": str(tones(tmp_path, 3))})
    assert status == 200 and answer["lines"] == 3
    for body in ({"path": "x.wav"}, {"path": str(tmp_path / "none")}, {"path": "/a", "take": "/b"}, {}):
        assert page.post("/api/video/voice", body)[0] == 422, body
    assert "needs one file" in page.post("/api/video/voice", {"path": str(tmp_path)})[1]["reason"]   # a folder was taken as clips


def test_the_voice_is_given_by_path_and_refused_when_the_pieces_do_not_match(page, tmp_path):
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True
    for body, word in (({}, "one of path, take or clips"), ({"take": "x.wav"}, "whole path"), ({"take": str(tmp_path / "none.wav")}, "no recording"),
                       ({"clips": str(tmp_path)}, "needs one file"), ({"take": "/a.wav", "clips": "/b"}, "one of path, take or clips")):
        status, answer = page.post("/api/video/voice", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    status, answer = page.post("/api/video/voice", {"take": str(tones(tmp_path, 3))})
    assert status == 200 and answer["lines"] == 3 and answer["seconds"] > 2
    assert page.get("/api/video")[1]["make"]["voice"] is True


def test_the_film_entries_are_read_and_one_address_is_edited(page, team):  # noqa: F811
    project, copy = team
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True   # the moments
    assert page.post("/api/video/make", {})[0] == 202   # the film step plans film.toml, then waits for addresses
    page.idle()
    film = page.get("/api/video")[1]["film"]
    assert film and all(set(e) == {"id", "moment", "address", "seconds"} for e in film) and all(e["address"] == "" for e in film)
    first = film[0]["id"]
    status, answer = page.post("/api/video/film", {"id": first, "address": " http://localhost:8770/plan "})
    assert status == 200 and answer == {"ok": True, "id": first, "address": "http://localhost:8770/plan"}
    assert page.get("/api/video")[1]["film"][0]["address"] == "http://localhost:8770/plan"
    assert [e["address"] for e in make.load_film(project)][0] == "http://localhost:8770/plan"
    assert page.post("/api/video/film", {"id": first, "address": ""})[0] == 200   # an empty address clears it
    for body, code, word in (({"id": first, "address": "ftp://x/y"}, 422, "http or https"), ({"id": first, "address": "javascript:alert(1)"}, 422, "http or https"),
                             ({"id": first, "address": "http://a b/"}, 422, "http or https"), ({"id": first, "address": 3}, 422, "address must be text"),
                             ({"id": "F99", "address": "http://x/"}, 404, "no film entry"), ({"id": first}, 422, "address must be text"),
                             ({"id": first, "address": "http://x/", "stray": 1}, 422, "takes only")):
        status, answer = page.post("/api/video/film", body)
        assert status == code and word in answer["reason"], (body, status, answer)


def test_a_new_film_address_makes_that_entrys_clip_stale(page, team):  # noqa: F811
    project, copy = team
    drafted(page)
    assert page.post("/api/video/make", {})[0] == 202 and page.idle()["ok"] is True   # the moments
    assert page.post("/api/video/make", {})[0] == 202   # the film step plans film.toml
    page.idle()
    entries = make.load_film(project)
    mk = make.newest(copy)
    first, second = entries[0], entries[1] if len(entries) > 1 else None
    assert page.post("/api/video/film", {"id": first["id"], "address": "http://localhost:8770/plan"})[0] == 200
    clips = [make.clip_of(mk, e) for e in entries]
    for clip in clips:
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"x")
        clip.with_suffix(".png").write_bytes(b"x")
    assert page.post("/api/video/film", {"id": first["id"], "address": "http://localhost:8770/plan"})[0] == 200   # the same address: still filmed
    assert clips[0].is_file() and clips[0].with_suffix(".png").is_file()
    assert page.post("/api/video/film", {"id": first["id"], "address": "http://localhost:8770/graph"})[0] == 200
    assert not clips[0].exists() and not clips[0].with_suffix(".png").exists()
    assert all(c.is_file() for c in clips[1:])   # only that entry's clip
    assert page.get("/api/video")[1]["make"]["steps"]["film"]["state"] != "done"


def test_a_film_address_is_not_changed_while_a_step_runs(page, tmp_path, standin):  # noqa: F811
    set_script, _ = standin
    set_script({"judge": {"default": {"sleep": 4}}})
    assert page.post("/api/video/check", {"file": str(video_file(tmp_path)), "limit_seconds": 100})[0] == 202
    status, answer = page.post("/api/video/film", {"id": "F1", "address": "http://x/"})
    assert status == 409 and "running" in answer["reason"]
    assert page.idle(180)["ok"] is True


def test_a_pick_through_a_makes_address_is_409_while_a_step_runs(page, tmp_path, team, standin):  # noqa: F811
    _, copy = team
    drafted(page)
    set_script, _ = standin
    set_script({"judge": {"default": {"sleep": 4}}})
    mk = make.newest(copy)
    assert page.post("/api/video/check", {"file": str(video_file(tmp_path)), "limit_seconds": 100})[0] == 202
    status, answer = page.post(f"/api/video/file/{mk.name}/pick", {"moment": "M1", "option": "plain"})
    assert status == 409 and "running" in answer["reason"]
    assert page.idle(180)["ok"] is True


# ---- the check, the files, a step running ------------------------------------------------------------

def test_a_check_runs_detached_and_its_notes_come_with_the_rules_words(page, tmp_path):
    clip = video_file(tmp_path)
    status, started = page.post("/api/video/check", {"file": str(clip), "no_helpers": True, "limit_seconds": 1})
    assert status == 202 and started["what"] == "check"
    assert page.idle()["ok"] is True
    got = page.get("/api/video")[1]["check"]
    assert got["input"]["name"] == "our-cut.mp4" and got["helpers"]["state"] == "not run"
    length = next(n for n in got["notes"] if n["rule"] == "R12")
    assert length["by"] == "code" and length["words"] and length["evidence"].startswith("from ") and '"' not in length["evidence"]
    assert length["frame"] in got["frames"] and got["for_a_person"] and all("words" in x for x in got["for_a_person"])
    status, headers, body = page.raw("GET", f"/api/video/file/{got['id']}/{length['frame']}")
    assert status == 200 and headers["content-type"] == "image/jpeg" and body[:2] == b"\xff\xd8"
    last = page.get("/api/video")[1]["last"]
    assert last["what"] == "check" and last["ok"] is True


def test_a_check_with_helpers_goes_to_the_stand_in_and_a_second_step_is_409(page, tmp_path, standin):  # noqa: F811
    set_script, read_log = standin
    set_script({"judge": {"default": {"sleep": 4}}})
    clip = video_file(tmp_path)
    status, started = page.post("/api/video/check", {"file": str(clip), "limit_seconds": 100})
    assert status == 202
    assert page.get("/api/video")[1]["running"]["what"] == "check"
    for path, body in (("check", {"file": str(clip)}), ("make", {}), ("script", {"action": "approve"}),
                       ("pick", {"moment": "M1", "option": "plain"})):
        status, answer = page.post(f"/api/video/{path}", body)
        assert status == 409 and "running" in answer["reason"], (path, status, answer)
    assert page.idle(180)["ok"] is True
    got = page.get("/api/video")[1]["check"]
    assert got["helpers"]["state"] == "done" and any(n["by"] == "helper" for n in got["notes"])
    assert read_log() and all(c["job"] == "judge" for c in read_log())


def test_a_step_that_fails_says_why_in_last(page, tmp_path):
    clip = tmp_path / "not-a-video.mp4"
    clip.write_text("this is not a video", encoding="utf-8")
    assert page.post("/api/video/check", {"file": str(clip), "no_helpers": True})[0] == 202
    last = page.idle()
    assert last["ok"] is False and last["what"] == "check" and last["line"]


def test_each_bad_check_is_refused_before_anything_starts(page, tmp_path):
    clip = video_file(tmp_path)
    for body, word in (({}, "give one of"), ({"file": str(clip), "url": "https://example.com/a.mp4"}, "give one of"),
                       ({"file": "relative.mp4"}, "whole path"), ({"file": str(tmp_path / "none.mp4")}, "no video file"),
                       ({"url": "http://127.0.0.1:9/a.mp4"}, "private network"), ({"url": "http://localhost/a.mp4"}, "private network"),
                       ({"url": "http://192.168.1.5/a.mp4"}, "private network"), ({"url": "file:///etc/passwd"}, "http or https"),
                       ({"url": "ftp://example.com/a.mp4"}, "http or https"), ({"make": "x"}, "give one of"),
                       ({"make": "no-such", "cut": "cut-1.mp4"}, "no such cut"), ({"make": "..", "cut": "cut-1.mp4"}, "no such cut"),
                       ({"file": str(clip), "limit_seconds": -1}, "limit_seconds must be"), ({"file": str(clip), "minutes": "x"}, "minutes must be a number"),
                       ({"file": str(clip), "stray": 1}, "takes only"), ({"file": str(clip), "transcript": "/none.srt"}, "no transcript"),
                       ({"file": str(clip), "no_helpers": "yes"}, "true or false")):
        status, answer = page.post("/api/video/check", body)
        assert status == 422 and word in answer["reason"], (body, status, answer)
    assert page.get("/api/video")[1]["running"] is None and page.get("/api/video")[1]["last"] is None


def test_the_file_route_serves_only_the_folders_own_files(page, tmp_path, team):  # noqa: F811
    _, copy = team
    clip = video_file(tmp_path)
    page.post("/api/video/check", {"file": str(clip), "no_helpers": True, "limit_seconds": 1})
    page.idle()
    cid = page.get("/api/video")[1]["check"]["id"]
    folder = check.checks_dir(copy) / cid
    frame = sorted((folder / "frames").glob("*.jpg"))[0].name
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"\xff\xd8secret")
    (folder / "frames" / "linked.jpg").symlink_to(secret)
    assert page.raw("GET", f"/api/video/file/{cid}/{frame}")[0] == 200
    assert page.raw("GET", f"/api/video/file/{cid}/input.mp4")[1]["content-type"] == "video/mp4"
    for path in (f"/api/video/file/{cid}/..%2freport.json", f"/api/video/file/{cid}/..%2f..%2f{cid}%2fframes%2f{frame}",
                 f"/api/video/file/{cid}/report.json", f"/api/video/file/{cid}/helpers", f"/api/video/file/..%2f{cid}/{frame}",
                 f"/api/video/file/%2e%2e/{frame}", f"/api/video/file/{cid}/{secret.name}", f"/api/video/file/{cid}/linked.jpg",
                 f"/api/video/file/no-such-id/{frame}", f"/api/video/file/{cid}/frames", f"/api/video/file/{cid}",
                 f"/api/video/file/{cid}/{frame}/more", f"/api/video/file/{cid}/%2e%2e%2fframes%2f{frame}"):
        status, _, body = page.raw("GET", path)
        assert status == 404 and b"secret" not in body, path
    # a checked input is never served as a page: not by its name, not even when it is called picks.html
    (folder / "input.html").write_bytes(b"<script>alert(1)</script>")
    (folder / "picks.html").write_bytes(b"<script>alert(1)</script>")
    for name in ("input.html", "picks.html"):
        status, headers, body = page.raw("GET", f"/api/video/file/{cid}/{name}")
        assert status == 200 and headers["content-type"] == "application/octet-stream", name
        assert headers["content-disposition"] == "attachment" and headers["x-content-type-options"] == "nosniff", name
        assert "content-security-policy" not in headers
    status, headers, body = page.raw("GET", f"/api/video/file/{cid}/input.mp4")
    assert headers["x-content-type-options"] == "nosniff"
    size = len(body)
    assert headers["accept-ranges"] == "bytes" and int(headers["content-length"]) == size
    status, headers, part = page.raw("GET", f"/api/video/file/{cid}/input.mp4", headers={"Range": "bytes=10-109"})
    assert status == 206 and part == body[10:110] and headers["content-range"] == f"bytes 10-109/{size}" and headers["content-length"] == "100"
    status, headers, part = page.raw("GET", f"/api/video/file/{cid}/input.mp4", headers={"Range": f"bytes={size - 50}-"})
    assert status == 206 and part == body[-50:] and headers["content-range"] == f"bytes {size - 50}-{size - 1}/{size}"
    status, headers, part = page.raw("GET", f"/api/video/file/{cid}/input.mp4", headers={"Range": "bytes=-20"})
    assert status == 206 and part == body[-20:]
    for bad in (f"bytes={size + 10}-", "bytes=5-2", "bytes=-", "bytes=-0", "items=0-5", "bytes=a-b"):
        status, headers, _ = page.raw("GET", f"/api/video/file/{cid}/input.mp4", headers={"Range": bad})
        assert status == 416 and headers["content-range"] == f"bytes */{size}", bad


def test_the_picks_page_is_served_with_its_own_policy_and_a_cut_can_be_checked_by_name(page, tmp_path, team):  # noqa: F811
    project, copy = team
    drafted(page)
    mk = make.newest(copy)
    (mk / "picks.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
    shutil.copy(video_file(tmp_path), mk / "cut-1.mp4")
    (mk / "cut-1.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nOne line.\n", encoding="utf-8")
    state = make.load_state(mk)
    state["cuts"].append("cut-1.mp4")
    make.save_state(mk, state)
    status, headers, body = page.raw("GET", f"/api/video/file/{mk.name}/picks.html")
    assert status == 200 and headers["content-type"] == "text/html; charset=utf-8" and b"<title>x</title>" in body
    assert "script-src 'unsafe-inline'" in headers["content-security-policy"] and "connect-src 'self'" in headers["content-security-policy"]
    got = page.get("/api/video")[1]["make"]
    assert got["picks_page"] == f"/api/video/file/{mk.name}/picks.html" and got["cuts"] == [{"name": "cut-1.mp4", "url": f"/api/video/file/{mk.name}/cut-1.mp4"}]
    assert page.raw("GET", f"/api/video/file/{mk.name}/cut-1.mp4", headers={"Range": "bytes=0-9"})[0] == 206
    status, _ = page.post("/api/video/check", {"make": mk.name, "cut": "cut-1.mp4", "no_helpers": True})
    assert status == 202 and page.idle()["ok"] is True
    got = page.get("/api/video")[1]["check"]
    assert got["input"]["name"] == "cut-1.mp4" and got["input"]["make"] == mk.name and got["input"]["cut"] == "cut-1.mp4"
    assert [n["id"] for n in got["notes"]] == [f"{got['id']}:{i}" for i in range(len(got["notes"]))]
    # a note written against that check belongs to its cut; one written against a check of another video belongs to no cut
    assert page.post("/api/video/note", {"at": "0:01", "words": "on the cut", "check": got["id"], "ask": False})[0] == 201
    assert page.post("/api/video/note", {"at": "0:02", "words": "no check", "ask": False})[0] == 201
    notes = {n["words"]: n for n in page.get("/api/video")[1]["notes"]}
    assert notes["on the cut"]["of"] == {"make": mk.name, "cut": "cut-1.mp4"} and notes["no check"]["of"] is None and notes["no check"]["check"] is None
    assert page.post("/api/video/check", {"make": mk.name, "cut": "state.json"})[0] == 422


# ---- the notes, the rules --------------------------------------------------------------------------

def test_a_note_is_added_the_reviewer_proposes_and_a_yes_makes_a_team_rule(page, team):  # noqa: F811
    project, _ = team
    status, answer = page.post("/api/video/note", {"at": "0:41", "words": "the label leaves before it can be read", "ask": False})
    assert status == 201 and answer == {"ok": True, "note": "N1", "at": "0:41", "asking": "no"}
    status, answer = page.post("/api/video/note", {"at": "1:05", "words": "the ending is too quiet"})
    assert status == 201 and answer["note"] == "N2" and answer["asking"] == "yes"
    notes = wait_for(lambda: (lambda n: n if n[1]["proposed"] else None)(page.get("/api/video")[1]["notes"]), "the reviewer's proposal")
    assert notes[0]["words"] == "the label leaves before it can be read" and notes[0]["by"] == "jonathan" and notes[0]["proposed"] is None
    assert notes[1]["proposed"]["keep"] is True and notes[1]["proposed"]["words"] == "the ending is too quiet"
    status, answer = page.post("/api/video/keep", {"note": "N2", "yes": True})
    assert status == 200 and answer["rule"] == "T1"
    team_rule = next(r for r in page.get("/api/video")[1]["rules"] if r["id"] == "T1")
    assert team_rule["source"] == "team note N2" and team_rule["evidence"] == '"the ending is too quiet"'   # a team rule keeps its note as its quote
    assert page.post("/api/video/keep", {"note": "N1", "no": True})[1] == {"ok": True, "note": "N1", "rule": None}
    for body, word in (({"note": "N2", "yes": True}, "already answered"), ({"note": "N9", "yes": True}, "no note N9"),
                       ({"note": "N1"}, "one of them true"), ({"note": "N1", "yes": True, "no": True}, "one of them true"),
                       ({"note": "N1", "yes": 1}, "true or false"), ({"yes": True}, "note must be text")):
        status, answer = page.post("/api/video/keep", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    assert make.load_script(project) is None


def test_each_bad_note_is_refused(page):
    for body, word in (({"at": "soon", "words": "x"}, "cannot read the time"), ({"at": "0:10"}, "words must be text"),
                       ({"at": "0:10", "words": "x" * 301}, "at most"), ({"at": "0:10", "words": "x", "check": "none-here"}, "no check"),
                       ({"at": "0:10", "words": "x", "ask": 1}, "ask must be"), ({"words": "x"}, "at must be text"),
                       ({"at": "0:10", "words": "x", "by": "emma"}, "takes only")):
        status, answer = page.post("/api/video/note", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    assert page.get("/api/video")[1]["notes"] == []


def test_the_rules_route_turns_edits_adds_and_drops(page, team):  # noqa: F811
    project, _ = team
    status, answer = page.post("/api/video/rules", {"action": "off", "id": "R1"})
    assert status == 200 and next(r for r in answer["rules"] if r["id"] == "R1")["on"] is False
    assert next(r for r in page.post("/api/video/rules", {"action": "on", "id": "R1"})[1]["rules"] if r["id"] == "R1")["on"] is True
    status, answer = page.post("/api/video/rules", {"action": "edit", "id": "R2", "words": "a new line of words"})
    assert status == 200 and next(r for r in answer["rules"] if r["id"] == "R2")["words"] == "a new line of words"
    status, answer = page.post("/api/video/rules", {"action": "add", "words": "no word is on screen for under a second", "why": "it cannot be read", "check": "frames"})
    assert status == 200 and answer["added"] == "T1" and len(answer["rules"]) == 33
    assert page.post("/api/video/rules", {"action": "drop", "id": "T1"})[1]["rules"] == page.get("/api/video")[1]["rules"] and len(page.get("/api/video")[1]["rules"]) == 32
    for body, word in (({"action": "dance"}, "action must be"), ({"action": "off", "id": "R99"}, "R99"), ({"action": "add", "words": "x", "check": "frames"}, "why must be"),
                       ({"action": "add", "words": "x", "why": "y", "check": "dance"}, "check"), ({"action": "off"}, "id must be text"),
                       ({"action": "edit", "id": "R2", "scope": "everyone"}, "scope")):
        status, answer = page.post("/api/video/rules", body)
        assert status == 422 and word in answer["reason"], (body, answer)
    assert rules.load(rules.rules_path(project))["rules"][0]["id"] == "R1"


def test_a_team_without_a_rules_file_gets_the_starter_when_it_first_changes_a_rule(page, team):  # noqa: F811
    project, _ = team
    rules.rules_path(project).unlink()
    assert len(page.get("/api/video")[1]["rules"]) == 32
    assert page.post("/api/video/rules", {"action": "off", "id": "R3"})[0] == 200 and rules.rules_path(project).is_file()


# ---- a note becomes a part on the plan ----------------------------------------------------------------

def test_a_note_becomes_a_drafted_change_and_nothing_is_written_to_the_plan(plan_page):
    plan_page.post("/api/video/note", {"at": "0:41", "words": "the label leaves before it can be read", "ask": False})
    before = plan_page.get("/api/changes")[1]
    listed = plan_page.get("/api/suggestions")[1]["suggestions"]
    status, answer = plan_page.post("/api/video/notes/N1/part", {})
    assert status == 201 and answer["note"] == "N1" and answer["draft"].startswith("suggestion-"), answer
    draft = plan_page.get(f"/api/suggestions/{answer['draft']}")[1]
    assert draft["status"] == "ready" and draft["kind"] == "video" and draft["note"] == "N1" and draft["version"]
    part = draft["suggestion"]["new_parts"]
    assert len(part) == 1 and part[0]["title"] == "the label leaves before it can be read" and "0:41" in part[0]["description"]
    assert all(p["keep"] for p in draft["suggestion"]["parts"]) and draft["suggestion"]["fits"] is True
    assert [s["id"] for s in plan_page.get("/api/suggestions")[1]["suggestions"]] == [answer["draft"], *[s["id"] for s in listed]]
    assert plan_page.get("/api/changes")[1] == before


def test_a_checks_own_note_becomes_a_drafted_part_too(plan_page, tmp_path):
    clip = video_file(tmp_path)
    assert plan_page.post("/api/video/check", {"file": str(clip), "no_helpers": True, "limit_seconds": 1})[0] == 202
    assert plan_page.idle()["ok"] is True
    got = plan_page.get("/api/video")[1]["check"]
    note = next(n for n in got["notes"] if n["rule"] == "R12")
    status, answer = plan_page.post(f"/api/video/notes/{note['id']}/part", {})
    assert status == 201 and answer["note"] == note["id"], answer
    from urllib.parse import quote
    assert plan_page.post(f"/api/video/notes/{quote(note['id'], safe='')}/part", {})[0] == 201   # the screen sends the colon encoded
    part = plan_page.get(f"/api/suggestions/{answer['draft']}")[1]["suggestion"]["new_parts"][0]
    assert part["title"] == note["says"][:80] and codechecks_mmss(note["at"]) in part["description"] and note["words"] in part["description"]
    for bad in (f"{got['id']}:999", f"{got['id']}:x", "nosuchcheck:0", f"{got['id']}:-1", ":0", f"{got['id']}:\u00b2", f"{got['id']}:1234567"):
        assert plan_page.post(f"/api/video/notes/{quote(bad, safe=':')}/part", {})[0] == 404, bad


def test_a_long_note_makes_a_title_of_at_most_80_characters_and_bad_ones_are_refused(plan_page):
    long = "the end card stays up " + "and on " * 30 + "so long that nobody reads it"
    plan_page.post("/api/video/note", {"at": "0:10", "words": long[:300], "ask": False})
    status, answer = plan_page.post("/api/video/notes/N1/part", {})
    assert status == 201
    title = plan_page.get(f"/api/suggestions/{answer['draft']}")[1]["suggestion"]["new_parts"][0]["title"]
    assert 0 < len(title) <= 80 and title.endswith("…")
    assert plan_page.post("/api/video/notes/N9/part", {})[0] == 404 and plan_page.post("/api/video/notes/x/part", {})[0] == 404
    assert plan_page.post("/api/video/notes/N1/part", {"stray": 1})[0] == 422
    plan_page.post("/api/video/note", {"at": "0:11", "words": long[:300], "ask": False})
    status, answer = plan_page.post("/api/video/notes/N2/part", {})
    assert status == 201   # a second part with the same title would be refused by the plan's own rules, not made twice here
