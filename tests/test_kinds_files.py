"""The kinds files in kinds/ (docs/kinds.md): format, names, and what each must hold."""

import tomllib
from pathlib import Path

import pytest

from gatekeeper import schema

KINDS_DIR = Path(__file__).parent.parent / "kinds"
PATHS = sorted(KINDS_DIR.glob("*.toml"))


def load(name: str) -> dict:
    with open(KINDS_DIR / f"{name}.toml", "rb") as f:
        return tomllib.load(f)


def test_files_found():
    assert {p.stem for p in PATHS} >= {"shop", "team"}


@pytest.fixture(params=PATHS, ids=lambda p: p.stem)
def data(request):
    return load(request.param.stem)


def test_top_level_keys(data):
    assert set(data) <= {"name", "add_only", "kinds", "links", "signed", "drafts"}
    assert isinstance(data["name"], str) and data["name"] == data["name"].lower()
    assert isinstance(data["add_only"], bool)
    assert isinstance(data["kinds"], dict) and isinstance(data["links"], dict)


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_name_matches_file(path):
    assert load(path.stem)["name"] == path.stem


def test_kind_tables(data):
    for kind, table in data["kinds"].items():
        assert set(table) <= {"fields", "named_by"}, kind
        assert isinstance(table["fields"], list), kind
        assert all(isinstance(f, str) for f in table["fields"]), kind
        if "named_by" in table:
            assert table["named_by"] in table["fields"], kind


def test_names_are_identifiers(data):
    for kind, table in data["kinds"].items():
        assert schema.IDENTIFIER.match(kind), kind
        for field in table["fields"]:
            assert schema.IDENTIFIER.match(field), (kind, field)
    for link in data["links"]:
        assert schema.IDENTIFIER.match(link), link


def test_fields_not_reserved_or_repeated(data):
    for kind, table in data["kinds"].items():
        fields = table["fields"]
        assert not set(fields) & schema.RESERVED_FIELDS, kind
        assert len(fields) == len(set(fields)), kind


def test_no_system_names(data):
    assert not set(data["kinds"]) & set(schema.SYSTEM_KINDS)
    assert not set(data["links"]) & set(schema.SYSTEM_LINKS)


def test_link_pairs(data):
    for link, pairs in data["links"].items():
        assert isinstance(pairs, list), link
        seen = set()
        for pair in pairs:
            assert isinstance(pair, list) and len(pair) == 2, (link, pair)
            assert all(k in data["kinds"] for k in pair), (link, pair)
            assert tuple(pair) not in seen, (link, pair)
            seen.add(tuple(pair))


def test_shop_equals_schema():
    data = load("shop")
    assert data["name"] == "shop"
    assert data["add_only"] is False
    assert all("named_by" not in t for t in data["kinds"].values())
    assert {k: set(t["fields"]) for k, t in data["kinds"].items()} == {
        k: set(v) for k, v in schema.KINDS.items()
    }
    assert {k: {tuple(p) for p in v} for k, v in data["links"].items()} == {
        k: set(v) for k, v in schema.LINKS.items()
    }


TEAM_KINDS = {
    "Idea": ["title", "text"],
    "Version": ["sentence", "reason", "at", "product", "part_notes", "drop_reasons"],
    "Choice": ["title", "text"],
    "Work": ["title", "at"],
    "File": ["path"],
    "Heard": ["at"],
    "Session": ["session", "reach", "folder"],
    "Ended": ["at"],
    "SaidBack": ["line", "at"],
    "Decided": ["chose", "why", "over", "type", "at"],
    "Person": ["name"],
    "Agent": ["name", "tool"],
    "Demo": ["at", "deadline", "order"],
    "DemoStep": ["title"],
    "Run": ["at"],
    "TestRun": ["at", "result", "commit", "dirty", "seconds", "exit_code", "output"],
    "Event": ["at", "name", "deadline", "deadline_words", "sources", "line_order", "item_order"],
    "ScoringLine": ["name", "points", "words", "source"],
    "RequiredItem": ["words", "source"],
    "Answers": ["at"],
    "Mark": ["at"],
    "ResearchNote": ["title", "summary", "address", "sha256", "read", "at"],
    "ResearchRun": ["at", "rules", "jobs"],
    "ResearchReport": ["at", "stopped_by", "text", "suggestions", "marks"],
    "LineKinds": ["at", "line_kinds"],
    "Check": ["at", "found", "proof", "given"],
    "Card": ["at", "question"],
    "Judgment": ["at", "answer", "words"],
    "Overturn": ["at", "words"],
    "Rights": ["at", "line_order", "class_order"],
    "RightsLine": ["key", "who", "words", "kinds"],
    "RightsClass": ["key", "who", "line", "bash", "tools"],
    "Ask": ["action", "match", "what", "at"],
    "AskAnswer": ["at", "answer", "words"],
    "TalkTurn": ["at", "by", "asked", "answered", "answer", "rests_on", "drafted", "version", "kind"],
    "NotesEdit": ["at", "by", "who", "undecided", "said", "from", "seq"],
    "Handout": ["at", "laptop", "by", "why", "brief"],
    "Message": ["at", "by", "words"],
    "Question": ["title", "at"],
    "Option": ["title", "at"],
    "Pick": ["at", "rested"],
    "Dependency": ["name"],
    "Room": ["tool", "reading", "left", "at"],
    "Taking": ["at", "until", "helpers", "free"],
    "ReportWriting": ["at", "title", "short"],
    "ReportSection": ["at", "order", "heading", "text"],
    "Quote": ["at", "by", "text", "start", "end", "words"],
    "Reading": ["at", "by", "until"],
    "RunChange": ["at", "setting", "value", "laptop", "by", "why"],
    "Picture": ["at", "by", "hash", "ext", "width", "height", "source", "seconds", "address"],
    "Pin": ["at", "by", "n", "x", "y", "w", "h", "words", "drawn"],
    "PinReply": ["at", "by", "words"],
    "PinState": ["at", "by", "state"],
    "ProductDrawing": ["at", "by", "source", "frame", "hash", "ext", "regions"],
    "DesignRound": ["at", "by", "count"],
    "DesignVersion": ["at", "by", "n", "title", "branch", "base", "commit", "files"],
    "DesignAdvice": ["at", "by", "n", "why"],
    "DesignPick": ["at", "by", "n", "words", "message"],
    "Raised": ["options", "at"],
    "SignIn": ["tool", "label", "at"],
    "GiveBack": ["at", "reason", "why", "note", "branch", "commit", "tests", "by"],
    "PartReport": ["at", "end", "by", "title", "branch", "commit", "tests", "text", "note"],
}

TEAM_LINKS = {
    "OF": {("Version", "Idea"), ("Heard", "Version"), ("SaidBack", "Version"), ("Demo", "Idea"),
           ("Run", "DemoStep"),
           ("Heard", "Message"), ("SaidBack", "Message"),
           ("SaidBack", "Overturn"), ("Heard", "Handout"), ("TestRun", "DemoStep"),
           ("Picture", "DemoStep"), ("PinReply", "Pin"), ("PinState", "Pin"), ("Heard", "Pin")},
    "REPLACES": {("Version", "Version"), ("Demo", "Demo"), ("ResearchNote", "ResearchNote"),
                 ("Handout", "Handout")},
    "PART_OF": {("Choice", "Version"), ("Choice", "Choice"), ("ReportSection", "ReportWriting")},
    "DROPS": {("Version", "Choice")},
    "NEEDS": {("Choice", "Choice")},
    "SERVES": {("Work", "Choice"), ("Work", "Option")},
    "TOOK": {("Agent", "Work")},
    "CHANGED": {("Work", "File")},
    "HEARD": {("Agent", "Heard")},
    "SAID": {("Agent", "SaidBack")},
    "REGISTERED": {("Agent", "Session")},
    "ENDED": {("Agent", "Ended")},
    "DECIDED": {("Agent", "Decided")},
    "ABOUT": {("Decided", "Work"), ("Ask", "Work"), ("Pin", "Choice"), ("Picture", "Choice")},
    "STEP_OF": {("DemoStep", "Demo")},
    "SHOWS": {("DemoStep", "Choice")},
    "SIGNED_BY": {("Version", "Person"), ("Demo", "Person"), ("Run", "Person")},
    "WORKS_FOR": {("Agent", "Person")},
    "SUPERSEDES": {("Event", "Event"), ("Answers", "Answers"), ("Judgment", "Judgment"),
                   ("Rights", "Rights"), ("AskAnswer", "AskAnswer")},
    "RECORDED_BY": {("Event", "Person"), ("Answers", "Person"), ("Judgment", "Person"),
                    ("Rights", "Person"), ("AskAnswer", "Person"), ("Overturn", "Person")},
    "LISTED_IN": {("ScoringLine", "Event"), ("RequiredItem", "Event"), ("RightsLine", "Rights"),
                  ("RightsClass", "Rights")},
    "ANSWERS_IDEA": {("Answers", "Idea")},
    "ANSWERS_EVENT": {("Answers", "Event")},
    "MARK_IN": {("Mark", "Answers")},
    "MARK_THING": {("Mark", "Choice"), ("Mark", "DemoStep")},
    "MARK_TARGET": {("Mark", "ScoringLine"), ("Mark", "RequiredItem")},
    "NOTED": {("Agent", "ResearchNote"), ("Person", "ResearchNote")},
    **{stance: {("ResearchNote", t) for t in ("ScoringLine", "Choice", "Version", "Idea", "Option")}
       for stance in ("SUPPORTS", "CONTRADICTS", "CONCERNS")},
    "BASED_ON": {("Version", "ResearchNote")},
    "RUN_OF": {("ResearchRun", "Idea"), ("ResearchRun", "Version")},
    "STARTED_BY": {("ResearchRun", "Person")},
    "FOUND_IN": {("ResearchNote", "ResearchRun")},
    "REPORTS_ON": {("ResearchReport", "ResearchRun"), ("PartReport", "Choice")},
    "TAGS": {("LineKinds", "Event")},
    "CHECKS": {("Check", "ScoringLine")},
    "CHECKED_IN": {("Check", "ResearchRun")},
    "ASKS_ABOUT": {("Card", "ScoringLine")},
    "CARD_IN": {("Card", "ResearchRun")},
    "JUDGES": {("Judgment", "ScoringLine")},
    "WEIGHED": {("Judgment", "ResearchNote")},
    "ANSWERS": {("Judgment", "Card"), ("AskAnswer", "Ask")},
    "OVERTURNS": {("Overturn", "Decided"), ("Overturn", "SaidBack")},
    "ASKED": {("Agent", "Ask"), ("Person", "TalkTurn")},
    "RESTS_ON": {("TalkTurn", t) for t in ("Version", "Choice", "Agent", "Work", "ScoringLine", "RequiredItem",
                                           "TalkTurn", "ResearchReport")},
    "HANDS": {("Handout", "Choice")},
    "SENT_TO": {("Message", "Agent"), ("Pin", "Agent")},
    "PINNED_ON": {("Pin", "Picture")},
    "REPLIED": {("Agent", "PinReply")},
    "DRAWS": {("ProductDrawing", "Version")},
    "DRAWN_ON": {("ProductDrawing", "Picture")},
    "ROUND_ON": {("DesignRound", "Pin")},
    "ROUND_FOR": {("DesignRound", "Agent")},
    "ROUND_AFTER": {("DesignRound", "DesignVersion")},
    "VERSION_OF": {("DesignVersion", "DesignRound")},
    "SHOWN_AS": {("DesignVersion", "Picture")},
    "MADE_VERSION": {("Agent", "DesignVersion")},
    "ADVICE_OF": {("DesignAdvice", "DesignRound")},
    "ADVISED": {("Agent", "DesignAdvice")},
    "PICK_IN": {("DesignPick", "DesignRound")},
    "ASKED_IN": {("Message", "TalkTurn"), ("ResearchReport", "TalkTurn"), ("ResearchRun", "TalkTurn")},
    "FOR": {("TalkTurn", "Person")},
    "MENTIONS": {("TalkTurn", "Choice")},
    "DECIDED_IN": {("Decided", "TalkTurn")},
    "LED_TO": {("TalkTurn", "Version")},
    "ASKED_TEAM": {("Agent", "TalkTurn")},
    "ASKS": {("Version", "Question")},
    "ASKED_UNDER": {("Question", "Choice")},
    "OPTION_OF": {("Option", "Question")},
    "OFFERS_OPTION": {("Version", "Option")},
    "PICKS": {("Version", "Pick")},
    "PICK_OF": {("Pick", "Question")},
    "PICKED": {("Pick", "Option")},
    "BECAME": {("Pick", "Choice")},
    "RESTED_ON": {("Pick", "ResearchNote")},
    "LISTED_BY": {("Agent", "Person")},
    "ENDED_BY": {("Agent", "Person")},
    "WROTE_NOTES": {("Agent", "NotesEdit")},
    "NOTES_FROM": {("NotesEdit", "TalkTurn")},
    "ADDED": {("Work", "Dependency")},
    "CREATED": {("Work", "File")},
    "READ_ROOM": {("Agent", "Room"), ("SignIn", "Room")},
    "TAKES": {("Agent", "Taking")},
    "WRITES_UP": {("ReportWriting", "ResearchReport")},
    "CITES": {("ReportSection", "ResearchNote")},
    "FOLLOWS_UP": {("ResearchReport", "ResearchReport")},
    "COMPARES": {("ResearchReport", "ResearchReport")},
    "QUOTES": {("Quote", "ReportSection")},
    "QUOTED_IN": {("Quote", "TalkTurn")},
    "READS": {("Reading", "ResearchReport")},
    "CHANGES_RUN": {("Agent", "RunChange")},
    "RUNS_UNDER": {("Agent", "SignIn")},
    "TO_SIGNIN": {("Handout", "SignIn")},
    "GIVES_BACK": {("GiveBack", "Choice")},
    "RETURNS": {("GiveBack", "Handout")},
    "GAVE_BACK": {("Agent", "GiveBack")},
    "CARRIES": {("Handout", "GiveBack")},
    "REPORTED": {("Agent", "PartReport")},
    "REPORT_OF": {("PartReport", "GiveBack")},
    "RAISES": {("Raised", "SaidBack")},
    "RAISED_ON": {("Raised", "Work")},
    "ASKED_FROM": {("Question", "Raised")},
}


def test_team_content():
    data = load("team")
    assert data["name"] == "team"
    assert data["add_only"] is True
    assert {k: t["fields"] for k, t in data["kinds"].items()} == TEAM_KINDS
    assert {k: t["named_by"] for k, t in data["kinds"].items() if "named_by" in t} == {
        "File": "path", "Person": "name", "Dependency": "name"
    }
    assert {k: {tuple(p) for p in v} for k, v in data["links"].items()} == TEAM_LINKS
    assert len(data["kinds"]) == 62 and len(data["links"]) == 103

TEAM_SIGNED_KINDS = {"Idea", "Version", "Person", "Demo", "DemoStep", "Run", "Event", "ScoringLine",
                     "RequiredItem", "Answers", "Mark", "LineKinds", "Judgment", "Overturn", "Rights",
                     "RightsLine", "RightsClass", "AskAnswer", "Question", "Option", "Pick"}
TEAM_SIGNED_LINKS = {
    ("OF", "Version", "Idea"), ("REPLACES", "Version", "Version"),
    ("PART_OF", "Choice", "Version"), ("PART_OF", "Choice", "Choice"),
    ("DROPS", "Version", "Choice"), ("SIGNED_BY", "Version", "Person"),
    ("OF", "Demo", "Idea"), ("OF", "Run", "DemoStep"), ("REPLACES", "Demo", "Demo"),
    ("STEP_OF", "DemoStep", "Demo"), ("SHOWS", "DemoStep", "Choice"),
    ("SIGNED_BY", "Demo", "Person"), ("SIGNED_BY", "Run", "Person"),
    ("SUPERSEDES", "Event", "Event"), ("SUPERSEDES", "Answers", "Answers"),
    ("RECORDED_BY", "Event", "Person"), ("RECORDED_BY", "Answers", "Person"),
    ("LISTED_IN", "ScoringLine", "Event"), ("LISTED_IN", "RequiredItem", "Event"),
    ("ANSWERS_IDEA", "Answers", "Idea"), ("ANSWERS_EVENT", "Answers", "Event"),
    ("MARK_IN", "Mark", "Answers"), ("MARK_THING", "Mark", "Choice"),
    ("MARK_THING", "Mark", "DemoStep"), ("MARK_TARGET", "Mark", "ScoringLine"),
    ("MARK_TARGET", "Mark", "RequiredItem"), ("BASED_ON", "Version", "ResearchNote"),
    ("SUPERSEDES", "Judgment", "Judgment"), ("RECORDED_BY", "Judgment", "Person"),
    ("TAGS", "LineKinds", "Event"), ("JUDGES", "Judgment", "ScoringLine"),
    ("WEIGHED", "Judgment", "ResearchNote"), ("ANSWERS", "Judgment", "Card"),
    ("SUPERSEDES", "Rights", "Rights"), ("RECORDED_BY", "Rights", "Person"),
    ("LISTED_IN", "RightsLine", "Rights"), ("LISTED_IN", "RightsClass", "Rights"),
    ("SUPERSEDES", "AskAnswer", "AskAnswer"), ("RECORDED_BY", "AskAnswer", "Person"),
    ("ANSWERS", "AskAnswer", "Ask"),
    ("RECORDED_BY", "Overturn", "Person"), ("OVERTURNS", "Overturn", "Decided"),
    ("OVERTURNS", "Overturn", "SaidBack"),
    ("ASKS", "Version", "Question"), ("ASKED_UNDER", "Question", "Choice"),
    ("OPTION_OF", "Option", "Question"), ("OFFERS_OPTION", "Version", "Option"),
    ("PICKS", "Version", "Pick"), ("PICK_OF", "Pick", "Question"), ("PICKED", "Pick", "Option"),
    ("BECAME", "Pick", "Choice"), ("RESTED_ON", "Pick", "ResearchNote"),
    ("ASKED_FROM", "Question", "Raised"),
    ("LISTED_BY", "Agent", "Person"), ("ENDED_BY", "Agent", "Person"),
}


def test_team_signed_table():
    signed = load("team")["signed"]
    assert set(signed) == {"kinds", "links"}
    assert set(signed["kinds"]) == TEAM_SIGNED_KINDS
    assert {tuple(t) for t in signed["links"]} == TEAM_SIGNED_LINKS


def test_said_back_is_in_the_team_file_and_not_signed():
    data = load("team")
    assert data["kinds"]["SaidBack"]["fields"] == ["line", "at"]
    assert data["links"]["SAID"] == [["Agent", "SaidBack"]]
    assert ["SaidBack", "Version"] in data["links"]["OF"]
    assert "SaidBack" not in data["signed"]["kinds"]
    assert not any(("SaidBack" in t and t[0] != "OVERTURNS") or t[0] == "SAID" for t in data["signed"]["links"])  # an overturn of a line is the one signed link to it


def test_signed_names_exist_in_the_file(data):
    signed = data.get("signed", {"kinds": [], "links": []})
    assert all(k in data["kinds"] for k in signed["kinds"])
    for link, a, b in signed["links"]:
        assert [a, b] in data["links"][link]


def test_shop_has_no_signed_table():
    assert "signed" not in load("shop")


def test_the_demo_kinds_are_signed_and_needs_is_not():
    data = load("team")
    assert {"Demo", "DemoStep", "Run"} <= set(data["signed"]["kinds"])
    assert ["NEEDS", "Choice", "Choice"] not in [t[:1] + t[1:] for t in data["signed"]["links"]]
    assert not any(t[0] == "NEEDS" for t in data["signed"]["links"])
    for name in ("Demo", "DemoStep", "Run"):
        assert name.lower() + "-" not in schema.SYSTEM_ID_PREFIXES
        assert name not in schema.SYSTEM_KINDS
    assert "STEP_OF" not in schema.SYSTEM_LINKS and "SHOWS" not in schema.SYSTEM_LINKS


def test_team_drafts_table():
    data = load("team")
    assert data["drafts"] == {"Ask": "AskAnswer", "Card": "Judgment"}
    signed = set(data["signed"]["kinds"])
    for draft, accepts in data["drafts"].items():
        assert draft in data["kinds"] and draft not in signed
        assert accepts in signed


def test_drafts_table_follows_signed_in_the_file():
    text = (KINDS_DIR / "team.toml").read_text()
    assert text.index("\n[signed]\n") < text.index("\n[drafts]\n")


def test_shop_has_no_drafts_table():
    assert "drafts" not in load("shop")
