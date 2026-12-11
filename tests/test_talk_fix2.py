"""Talk as a plain chat, review fixes: a bare label never answers a helper's question, the "Reply with" sentence ends only the question
waiting now, each demo version gets its own "Open the demo" link, only the words a question names dismiss it, and a design round's
pick is typed ("pick 2") through the route the button on the version used."""

from gatekeeper import designtalk, talkchat


def helperq(mid="t1:helperq"):
    return talkchat.msg(mid, "emma-claude asks the team: “Passkeys?”", "", buttons=[talkchat.button("answer", "Send to emma-claude")],
                        edit={"label": "", "text": "", "max": 500, "placeholder": "Answer emma-claude"})


def test_a_bare_label_does_not_answer_a_helpers_question_but_answer_colon_does():
    m = helperq()
    for typed in ("send", "Send to emma-claude", "send to emma", "answer", "send to emma-claude."):
        assert talkchat.match_typed([m], typed) is None, typed
    found = talkchat.match_typed([m], "answer: use passkeys")
    assert found == (m, "answer", "use passkeys")


# ---- the "Reply with" sentence goes on the question waiting now ----------------------------------------------------------------

def test_only_the_waiting_question_ends_with_the_reply_sentence():
    old = talkchat.msg("take:a:q", "agent", "Who takes A?", "", buttons=[talkchat.button("helper:x", "Xena"), talkchat.button("notyet", "Not yet")])
    handed = talkchat.msg("handed:p", "agent", "Handed A to Xena.", "", buttons=[talkchat.button("brief", "Update the brief")], edit={"text": "b", "label": "", "max": 500})
    now = talkchat.msg("take:b:q", "agent", "Who takes B?", "", buttons=[talkchat.button("helper:y", "Yan"), talkchat.button("notyet", "Not yet")])
    talkchat.say_answers([old, handed, now], {"take:b:q"})
    assert old["text"] == "Who takes A?" and handed["text"] == "Handed A to Xena."
    assert now["text"] == "Who takes B? Reply with yan or not yet."
    assert talkchat.match_typed([old, handed, now], "brief: new words")[0]["id"] == "handed:p"   # an old message still takes its typed answer


def test_the_newest_helper_question_and_the_standing_pull_line_keep_their_sentence():
    a, b = helperq("t1:helperq"), helperq("t2:helperq")   # two questions: only the newest says what to type
    pull = talkchat.msg("pull:q", "agent", "Pull an all-nighter?", "", buttons=[talkchat.button("pull", "Pull an all-nighter")])
    talkchat.say_answers([a, b, pull])
    assert "Reply with" not in a["text"] and b["text"].endswith("Reply with answer: and your own words.")
    assert pull["text"].endswith("Reply with pull an all-nighter.")


def test_the_feed_puts_the_sentence_on_one_question_only():
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[], people=["jonathan"], decided={},
                          notes={"edits": [{"id": "e1", "at": "2026-11-28T11:00:00Z", "who": [], "undecided": ["Who pays?"]}], "seen": None})
    out = talkchat.build(inp)
    texts = [m["text"] for c in ("team", "you") for m in out[c]["messages"]]
    assert sum("reply with" in t.lower() for t in texts) == 1


# ---- one demo link for each demo version ---------------------------------------------------------------------------------------

LINES = [{"id": "a", "line": "A.", "at": "2026-11-28T10:00:00Z", "check": "", "shown": True},
         {"id": "b", "line": "B.", "at": "2026-11-28T10:30:00Z", "check": "", "shown": True},
         {"id": "c", "line": "C.", "at": "2026-11-28T12:30:00Z", "check": "", "shown": True},
         {"id": "d", "line": "D.", "at": "2026-11-28T12:40:00Z", "check": "", "shown": True}]
V1, V2 = "2026-11-28T09:00:00Z", "2026-11-28T12:00:00Z"
LINK = {"label": "Open the demo", "href": "#/demo"}


def linked(out):
    return [m["id"] for m in out if m.get("link")]


def test_a_new_demo_version_gets_its_link_where_it_first_appears():
    out = talkchat.news_messages({"lines": LINES}, [], versions=[V1, V2])
    assert linked(out) == ["news:a", "news:c"]


def test_an_older_kept_link_does_not_take_the_new_versions_link_and_its_own_version_is_not_linked_twice():
    kept = [{"id": "news:a", "at": LINES[0]["at"], "text": "A.", "note": "", "buttons": [], "link": LINK}]
    out = talkchat.news_messages({"lines": LINES[1:]}, [], kept, versions=[V1, V2])
    assert linked(out) == ["news:a", "news:c"]   # b is the first version's too: already linked in a
    out = talkchat.news_messages({"lines": LINES[1:]}, [], kept)   # no version known: one demo for the conversation, as before
    assert linked(out) == ["news:a"]


# ---- only the named words dismiss a question ------------------------------------------------------------------------------------

def test_no_and_the_other_loose_words_do_not_dismiss_a_question():
    q = talkchat.msg("take:a:q", "agent", "Who takes A?", "", buttons=[talkchat.button("helper:x", "Xena"), talkchat.button("notyet", "Not yet")])
    step = talkchat.msg("take:a:step", "agent", "Next: ...", "", buttons=[talkchat.button("go", "Go on"), talkchat.button("later", "Later")])
    for typed in ("no", "nope", "pass", "skip", "nah", "no thanks"):
        assert talkchat.match_typed([q], typed) is None, typed
    for typed in ("yes", "ok", "sure", "go", "continue"):
        assert talkchat.match_typed([step], typed) is None, typed
    assert talkchat.match_typed([q], "not yet")[1] == "notyet" and talkchat.match_typed([q], "later")[1] == "notyet"
    assert talkchat.match_typed([step], "go on")[1] == "go" and talkchat.match_typed([step], "later")[1] == "later"


# ---- a design round: a typed pick -----------------------------------------------------------------------------------------------

def round_(state="ready", pick=None):
    return {"id": "r1", "at": "2026-11-28T11:00:00Z", "by": "jonathan", "pin": {"words": "Bigger"}, "state": state, "owner": {"id": "h1", "name": "emma-claude"},
            "parts": [], "picture": None, "pick": pick, "advice": {"n": 2, "why": "clearer", "by": "emma", "who": "emma-claude", "at": "2026-11-28T11:30:00Z"},
            "versions": [{"n": 1, "title": "Plain", "branch": "b1", "files": [], "picture": {}}, {"n": 2, "title": "Bold", "branch": "b2", "files": [], "picture": {}}]}


def ready(r):
    return next(m for m in designtalk.messages([r], "jonathan") if m["id"].endswith(":ready"))


def test_a_round_waiting_for_a_pick_takes_a_typed_pick_and_says_so():
    m = ready(round_())
    talkchat.say_answers([m], set())
    assert m["text"].endswith("Reply with pick and a number.")
    for typed, n in (("pick 2", "2"), ("2", "2"), ("Pick 1.", "1"), ("bold", "2"), ("version 1", "1")):
        assert talkchat.match_typed([m], typed)[1] == "pick:" + n, typed
    for typed in ("pick 3", "0", "pick", "maybe"):
        assert talkchat.match_typed([m], typed) is None, typed


def test_a_picked_round_has_no_pick_buttons_and_no_sentence():
    m = ready(round_("picked", {"n": 1, "words": "", "by": "jonathan", "at": "2026-11-28T11:40:00Z", "message": ""}))
    assert [b["kind"] for b in m["buttons"]] == ["open"]
    talkchat.say_answers([m], set())
    assert "Reply with" not in m["text"] and talkchat.match_typed([m], "pick 2") is None


def test_a_typed_pick_goes_through_the_design_route_the_button_used():
    from gatekeeper.talkchatwrites import TalkChatWrites
    w = object.__new__(TalkChatWrites)
    calls = []

    class Routes:
        def post(self, name, argument, body, data):
            calls.append((name, argument, body, data))
            return 200, {"pick": "x", "message": ""}
    w.server = type("S", (), {"design": Routes()})()
    w.data = "DATA"
    assert w._do("design:r1:ready", "pick:2", None, {"edit": None}, "team", None, None, None, None, {}) is None
    assert calls == [("pick", "r1", {"n": 2}, "DATA")]
