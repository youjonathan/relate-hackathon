"""The page server's routes for a person who signs with a GitHub key (docs/app-writes.md): the
challenge, a good signature accepted through a real `up`, a bad one, the wrong form either way,
`/api/passkey` and the admission route. The signature here is made by an ordinary Ed25519 key in
memory, as the desktop app's would be; nothing calls GitHub."""

import pytest

import test_changes
from test_always_on import ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, free_port
from test_changes import L, JONATHAN
from test_github_slips import ANN, GWorld
from test_githubkeys import new_ssh_key

from gatekeeper import githubkeys, passkeys


@pytest.fixture
def gworld(tmp_path, monkeypatch):
    port = free_port()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = GWorld(tmp_path)
    w.port = port
    yield w
    w.close_all()


@pytest.fixture
def ann(gworld, ups):  # noqa: F811
    up = ups(gworld.laptop, gworld.shared, L, every="30").ready()
    page = Page(gworld.laptop, gworld.port, person=ANN)
    try:
        yield App(gworld, up, page)
    finally:
        page.stop()


def gsig(world, text, private=None):
    return world.gsign(text, private)


def ann_sign(a, draft_id, **kw):
    shown = a.confirm(draft_id)["statement"]
    body = {"statement": kw.pop("text", shown), "github_sig": kw.pop("sig", None) or gsig(a.world, shown)}
    body.update(kw)
    return a.page.post(f"/api/drafts/{draft_id}/sign", body)


def test_the_challenge_for_a_github_person_has_no_passkey_and_no_origin_check(ann):
    draft_id, text = ann.first_draft()
    status, answer = ann.page.post(f"/api/drafts/{draft_id}/challenge", origin="own")
    assert status == 200, answer
    slip = ann.world.ann_slip
    assert answer["ok"] and answer["id"] == draft_id and answer["statement"] == text
    assert answer["form"] == "github" and answer["person"] == ANN and answer["github"] == "ann-gh"
    assert answer["github_key_fingerprint"] == githubkeys.key_fingerprint(ann.world.ann_key_text())
    assert not {"challenge", "credential", "origin"} & set(answer)


def test_a_good_signature_is_accepted_by_a_real_up_and_the_change_is_in_the_graph(ann):
    draft_id, _ = ann.first_draft()
    status, answer = ann_sign(ann, draft_id)
    assert status == 200 and answer["outcome"] == "accepted", answer
    wait_for(lambda: draft_id in ann.change_ids(), "the signed change on /api/changes")
    change = next(c for c in ann.page.get("/api/changes")[1]["changes"] if c["id"] == draft_id)
    assert change["signer"] == ANN


def test_a_bad_signature_is_refused_and_changes_nothing(ann):
    draft_id, _ = ann.first_draft()
    other, _ = new_ssh_key()
    shown = ann.confirm(draft_id)["statement"]
    before = (ann.world.laptop / "changes.jsonl").read_bytes() \
        if (ann.world.laptop / "changes.jsonl").exists() else b""
    status, answer = ann_sign(ann, draft_id, sig=gsig(ann.world, shown, other))
    assert status == 409 and answer["outcome"] == "refused", answer
    assert "GitHub signature does not match" in answer["headline"]
    assert draft_id not in ann.change_ids()
    after = (ann.world.laptop / "changes.jsonl").read_bytes() \
        if (ann.world.laptop / "changes.jsonl").exists() else b""
    assert before == after


def test_a_signature_for_other_text_and_changed_text_are_refused(ann):
    draft_id, _ = ann.first_draft()
    shown = ann.confirm(draft_id)["statement"]
    status, answer = ann_sign(ann, draft_id, text=shown + " ")
    assert status == 409 and "byte for byte" in answer["reason"]
    status, answer = ann_sign(ann, draft_id, sig=gsig(ann.world, shown + " "))
    assert status == 409 and answer["outcome"] == "refused"
    assert draft_id not in ann.change_ids()


def test_the_wrong_form_for_the_slip_is_a_409_and_nothing_is_signed(ann, gworld):
    draft_id, _ = ann.first_draft()
    shown = ann.confirm(draft_id)["statement"]
    # a passkey assertion for a GitHub person
    assertion = gworld.passkey.assertion(shown.encode(), ann.page.origin)
    status, answer = ann.page.post(f"/api/drafts/{draft_id}/sign",
                                   {"statement": shown, "assertion": assertion})
    assert status == 409 and "GitHub in the desktop app, not with a passkey" in answer["reason"]
    status, answer = ann.page.post(f"/api/drafts/{draft_id}/sign", {"statement": shown})
    assert status == 400 and "github_sig" in answer["reason"]
    assert draft_id not in ann.change_ids()


def test_a_github_signature_for_a_passkey_person_is_a_409(gworld, ups):  # noqa: F811
    ups(gworld.laptop, gworld.shared, L, every="30").ready()
    page = Page(gworld.laptop, gworld.port, person=JONATHAN)
    try:
        a = App(gworld, None, page)
        draft_id, _ = a.first_draft()
        status, answer = page.post(f"/api/drafts/{draft_id}/challenge")
        assert status == 200 and answer["form"] == "passkey" and answer["origin"] == page.origin
        shown = answer["statement"]
        status, answer = page.post(f"/api/drafts/{draft_id}/sign", {
            "statement": shown, "github_sig": gworld.gsign(shown)})
        assert status == 409 and "confirms with a passkey, not with GitHub" in answer["reason"]
        assert draft_id not in a.change_ids()
    finally:
        page.stop()


def test_passkey_state_for_a_github_person_and_admission_makes_nothing(ann):
    status, answer = ann.page.get("/api/passkey")
    assert status == 200
    assert answer["state"] == "github" and answer["github"] == "ann-gh" and answer["person"] == ANN
    assert answer["fingerprint"] == githubkeys.key_fingerprint(ann.world.ann_key_text())
    body = {"name": ANN, "passkey": "x", "credential": "y", "origin": ann.page.origin}
    status, answer = ann.page.post("/api/admission", body)
    assert status == 409 and "admitted with GitHub" in answer["reason"]
    assert not (ann.world.laptop / "admission").exists()


def test_the_writes_keep_the_origin_and_host_checks_for_a_github_person(ann):
    draft_id, _ = ann.first_draft()
    for kw in ({"origin": "http://evil.example"}, {"origin": None}, {"host": "evil.example"}):
        status, _ = ann.page.post(f"/api/drafts/{draft_id}/challenge", **kw)
        assert status == 403
    shown = ann.confirm(draft_id)["statement"]
    status, _ = ann.page.post(f"/api/drafts/{draft_id}/sign",
                              {"statement": shown, "github_sig": gsig(ann.world, shown)},
                              origin="http://evil.example")
    assert status == 403 and draft_id not in ann.change_ids()
