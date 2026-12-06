"""The talk box as a chat (src/gatekeeper/talkchat.py and talkchatwrites.py): the feed for the saved example's people,
each button's reply doing its action, the unread counts and the read route, the item "Who takes <part>?", and the
switch off.

Page servers run in this process on ports from 8790 up, never 8770; the model is the stand-in on 127.0.0.1."""

import json

import pytest

from test_talk_facts import played_until
from test_talk_routes import example, page, standin, Live  # noqa: F401  (fixtures)


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """The saved example played whole: Texts and Groundwork have no builder, priya-claude and theo-codex-1 are free."""
    return played_until(tmp_path_factory.mktemp("full"), None)


@pytest.fixture
def fullpage(full, standin):
    p = Live(full)
    yield p
    p.stop()
    import shutil
    for name in ("talk", "suggestions"):
        shutil.rmtree(full / name, ignore_errors=True)


def test_peek(fullpage):
    status, feed = fullpage.get("/api/talk/chat")
    print(json.dumps([(c, m["id"], m["text"], m["note"], [b["label"] for b in m["buttons"]]) for c in ("team", "you") for m in feed[c]["messages"]], indent=1, ensure_ascii=False))
    assert status == 200
