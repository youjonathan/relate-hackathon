"""The team's rights (docs/rights.md): the kinds, links and `[signed]` entries, the `[drafts]` table, the
starter copy `kinds/rights-starter.json`, and the shapes of the two statements the next builds follow."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from gatekeeper import kinds as kinds_mod, kindsupgrade, passkeys

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
STARTER_FILE = REPO / "kinds" / "rights-starter.json"
BEFORE = REPO / "tests" / "fixtures" / "team-before-rights.toml"  # the team kinds before the rights
DOC = (REPO / "docs" / "rights.md").read_text()

TEAM = kinds_mod.load(TEAM_FILE)
STARTER = json.loads(STARTER_FILE.read_text())

LINE_KEYS = ["idea", "judgment", "plan", "voice", "taste", "demo", "time", "money", "public", "people",
             "signin", "smaller", "meant", "confirm"]
CLASS_KEYS = ["publish", "send", "spend", "delete"]
WHO = {"person", "draft", "ai"}
TESTS = {"", "remote-public", "other-repo", "outside-folder"}
NAME = re.compile(r"[a-z0-9-]{1,40}")
SIGNED_RIGHTS_KINDS = {"Rights", "RightsLine", "RightsClass", "AskAnswer"}


# ---- the kinds and links -----------------------------------------------------------------------

def test_the_new_kinds_and_their_fields():
    assert TEAM.fields["Rights"] == {"at", "line_order", "class_order"}
    assert TEAM.fields["RightsLine"] == {"key", "who", "words", "kinds"}
    assert TEAM.fields["RightsClass"] == {"key", "who", "line", "bash", "tools"}
    assert TEAM.fields["Ask"] == {"action", "match", "what", "at"}
    assert TEAM.fields["AskAnswer"] == {"at", "answer", "words"}


def test_the_person_kinds_are_signed_and_the_ask_is_not():
    assert SIGNED_RIGHTS_KINDS <= TEAM.signed_kinds
    assert "Ask" not in TEAM.signed_kinds
    for link, a, b in [("SUPERSEDES", "Rights", "Rights"), ("RECORDED_BY", "Rights", "Person"),
                       ("LISTED_IN", "RightsLine", "Rights"), ("LISTED_IN", "RightsClass", "Rights"),
                       ("SUPERSEDES", "AskAnswer", "AskAnswer"), ("RECORDED_BY", "AskAnswer", "Person"),
                       ("ANSWERS", "AskAnswer", "Ask")]:
        assert (a, b) in TEAM.links[link] and (link, a, b) in TEAM.signed_links
    # the helper's own links are not signed: a slip grants them
    assert ("Agent", "Ask") in TEAM.links["ASKED"] and ("Ask", "Work") in TEAM.links["ABOUT"]
    assert not any(t[0] == "ASKED" or "Ask" in t[1:2] for t in TEAM.signed_links)
    assert ("ABOUT", "Ask", "Work") not in TEAM.signed_links


def test_the_names_are_free_of_the_gatekeepers_own():
    from gatekeeper import schema
    for kind in ("Rights", "RightsLine", "RightsClass", "Ask", "AskAnswer"):
        assert kind not in schema.SYSTEM_KINDS and len(kind) <= schema.KIND_NAME_MAX
        assert not f"{kind.lower()}-".startswith(schema.SYSTEM_ID_PREFIXES)
    assert "ASKED" not in schema.SYSTEM_LINKS


def test_the_newer_file_only_adds_to_the_one_before():
    before = kinds_mod.load(BEFORE)
    assert kindsupgrade.problems(before, TEAM) == []
    lines = kindsupgrade.additions(before, TEAM)
    assert any(l.startswith("new kind Rights:") for l in lines)
    assert any("Ask is a draft kind" in l for l in lines) and any("Card is a draft kind" in l for l in lines)


def test_the_drafts_table_names_the_accepting_kinds():
    assert dict(TEAM.drafts) == {"Ask": "AskAnswer", "Card": "Judgment"}
    for draft, accepts in TEAM.drafts.items():
        assert draft not in TEAM.signed_kinds and accepts in TEAM.signed_kinds
        assert any((accepts, draft) in pairs for pairs in TEAM.links.values())  # the answer links to it


def test_a_drafts_table_in_the_teams_own_file_that_names_a_signed_kind_is_refused():
    text = TEAM_FILE.read_text().replace('Ask  = "AskAnswer"', 'Ask  = "AskAnswer"\nJudgment = "AskAnswer"')
    with pytest.raises(kinds_mod.KindsError, match="Judgment, which is under"):
        kinds_mod.loads(text.encode(), "team.toml")
    text = TEAM_FILE.read_text().replace('Card = "Judgment"', 'Card = "Check"')
    with pytest.raises(kinds_mod.KindsError, match="Check, which is not under"):
        kinds_mod.loads(text.encode(), "team.toml")


def test_the_drafts_table_comes_after_signed_so_the_unsigned_test_copy_cuts_it():
    from conftest import unsigned_team_kinds
    k = kinds_mod.load(unsigned_team_kinds())
    assert k.signed_kinds == frozenset() and dict(k.drafts) == {}


# ---- the starter copy --------------------------------------------------------------------------

def test_the_starter_has_the_14_lines_in_order():
    assert set(STARTER) == {"version", "lines", "classes"} and STARTER["version"] == 1
    assert [l["key"] for l in STARTER["lines"]] == LINE_KEYS
    for line in STARTER["lines"]:
        assert set(line) == {"key", "who", "kinds", "words"}
        assert line["who"] in WHO
        words = line["words"]
        assert 1 <= len(words) <= 200 and words == words.strip() and "\n" not in words
        assert not any(ord(c) < 32 for c in words)
        assert len(set(line["kinds"])) == len(line["kinds"])


def test_the_starter_defaults_are_all_person():
    assert {l["who"] for l in STARTER["lines"]} == {"person"}
    assert {c["who"] for c in STARTER["classes"]} == {"person"}


def test_every_kind_a_line_names_is_a_kind_under_signed_and_the_line_is_person():
    named = set()
    for line in STARTER["lines"]:
        for kind in line["kinds"]:
            assert kind in TEAM.fields and kind in TEAM.signed_kinds, (line["key"], kind)
            named.add(kind)
        if any(k in TEAM.signed_kinds for k in line["kinds"]):
            assert line["who"] == "person"
    by_key = {l["key"]: l["kinds"] for l in STARTER["lines"]}
    assert "Version" in by_key["plan"] and by_key["judgment"] == ["Judgment"]
    assert {"Event", "ScoringLine", "RequiredItem", "Answers", "Mark"} <= set(by_key["idea"])  # the event and marks
    assert {"Demo", "DemoStep", "Run"} == set(by_key["demo"])
    assert not any(k in named for k in SIGNED_RIGHTS_KINDS)  # the rights' own kinds are no line's


def test_the_starter_has_the_four_classes_in_order_with_patterns():
    assert [c["key"] for c in STARTER["classes"]] == CLASS_KEYS
    for c in STARTER["classes"]:
        assert set(c) == {"key", "who", "line", "bash", "tools"}
        assert c["line"] == "" or c["line"] in LINE_KEYS
        assert c["bash"] or c["tools"]
        names = [p["name"] for p in c["bash"]] + [p["name"] for p in c["tools"]]
        assert len(set(names)) == len(names) and all(NAME.fullmatch(n) for n in names)
        assert len(c["bash"]) <= 30 and len(c["tools"]) <= 30
        for p in c["bash"]:
            assert set(p) == {"name", "test", "regex"} and p["test"] in TESTS
        for p in c["tools"]:
            assert set(p) == {"name", "regex"}
    assert {c["key"]: c["line"] for c in STARTER["classes"]} == {
        "publish": "public", "send": "public", "spend": "money", "delete": ""}


def all_patterns():
    for c in STARTER["classes"]:
        for p in c["bash"]:
            yield c["key"], "bash", p
        for p in c["tools"]:
            yield c["key"], "tools", p


def test_every_regex_compiles_is_short_and_does_not_match_nothing():
    for cls, how, p in all_patterns():
        assert 1 <= len(p["regex"]) <= 300, p["name"]
        rx = re.compile(p["regex"])
        assert rx.match("") is None, p["name"]
        assert rx.fullmatch("") is None, p["name"]


def test_each_classs_pattern_lists_fit_the_2000_character_fields():
    for c in STARTER["classes"]:
        assert len(json.dumps([[p["name"], p["test"], p["regex"]] for p in c["bash"]])) <= 2000
        assert len(json.dumps([[p["name"], p["regex"]] for p in c["tools"]])) <= 2000


# ---- how a hook takes a command apart, as docs/rights.md says (a reference for the hooks build) ----

WRAPPERS = {"sudo", "env", "command", "time", "nohup", "exec", "nice"}
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=\S*")


def split_simple(text: str) -> list[str]:
    """Split at ; && || | & and line breaks outside quotes."""
    parts, cur, quote, i = [], [], None, 0
    while i < len(text):
        c = text[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < len(text):
                i += 1
                cur.append(text[i])
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c == "\\" and i + 1 < len(text):
            cur.append(c + text[i + 1])
            i += 1
        elif c in ";&|\n":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def simple_commands(text: str, depth: int = 0) -> list[str]:
    out = []
    for part in split_simple(text[:4000]):
        words = part.split()
        while words and (ASSIGN.fullmatch(words[0]) or words[0] in WRAPPERS):
            words = words[1:]
        if not words:
            continue
        out.append(" ".join(words))
        m = re.match(r"(?:bash|sh|zsh)\s+-c\s+(['\"])(.*)\1\s*$", out[-1])
        if m and depth < 2:
            out += simple_commands(m.group(2), depth + 1)
    return out


def matches(cls: str, command: str) -> list[str]:
    """The names of the class's bash patterns that match some simple command (the tests are not run)."""
    c = next(c for c in STARTER["classes"] if c["key"] == cls)
    cmds = simple_commands(command)
    return [p["name"] for p in c["bash"] if any(re.match(p["regex"], s) for s in cmds)]


def tool_matches(cls: str, tool: str) -> list[str]:
    c = next(c for c in STARTER["classes"] if c["key"] == cls)
    return [p["name"] for p in c["tools"] if re.fullmatch(p["regex"], tool)]


@pytest.mark.parametrize("cls, command, name", [
    ("publish", "git push", "git-push"),
    ("publish", "git push -u origin main", "git-push"),
    ("publish", "cd app && git push origin main", "git-push"),
    ("publish", "git -c user.name=x push origin main", "git-push"),
    ("publish", "GIT_SSH_COMMAND=ssh git push", "git-push"),
    ("publish", "bash -c 'git push origin main'", "git-push"),
    ("publish", "gh repo edit --visibility public --accept-visibility-change-consequences", "gh-visibility"),
    ("publish", "gh repo create team-app --public --source=.", "gh-visibility"),
    ("publish", "gh release create v1.0 --notes hi", "gh-release"),
    ("publish", "npm publish --access public", "pkg-publish"),
    ("publish", "docker push ghcr.io/x/y:latest", "docker-push"),
    ("publish", "vercel --prod", "deploy"),
    ("publish", "wrangler deploy", "deploy"),
    ("publish", "modal deploy app.py", "deploy"),
    ("send", "curl -X POST -d '{\"content\":\"preview is up\"}' https://discord.com/api/webhooks/1/abc", "webhook-post"),
    ("send", "curl -s -d text=hi https://hooks.slack.com/services/T/B/x", "webhook-post"),
    ("send", "mail -s hello a@b.c < body.txt", "mail-command"),
    ("send", "gh pr comment 12 --repo someone/else --body hi", "gh-comment"),
    ("spend", "aws ec2 run-instances --image-id ami-1", "aws-create"),
    ("spend", "gcloud compute instances create vm1", "gcloud-create"),
    ("spend", "fly launch", "fly-create"),
    ("spend", "heroku create my-app", "heroku-create"),
    ("spend", "wrangler r2 bucket create media", "wrangler-create"),
    ("spend", "railway add --database postgres", "railway-create"),
    ("delete", "rm -rf ../other-project", "rm-outside"),
    ("delete", "sudo rm -rf /usr/local/x", "rm-outside"),
    ("delete", "find ~ -name '*.log' -delete", "find-delete"),
    ("delete", "git push --force origin main", "git-force-push"),
    ("delete", "git push -f", "git-force-push"),
    ("delete", "git push origin +main", "git-force-push"),
    ("delete", "git push --force-with-lease origin feat", "git-force-push"),
    ("delete", "git branch -D build/old", "git-delete-branch"),
    ("delete", "git branch --delete old", "git-delete-branch"),
    ("delete", "git branch -Df old", "git-delete-branch"),
    ("delete", "git branch -fd old", "git-delete-branch"),
    ("delete", "git push origin --delete old", "git-delete-branch"),
    ("delete", "git push origin :old", "git-delete-branch"),
    ("delete", "gh repo delete me/x --yes", "gh-delete"),
    ("delete", "gh api -X DELETE repos/me/x", "gh-delete"),
])
def test_default_patterns_catch_what_they_are_for(cls, command, name):
    assert name in matches(cls, command)


@pytest.mark.parametrize("command", [
    "git status", "git log --oneline", "git commit -m 'git push later'", "echo \"git push\"",
    "git pull --rebase", "git fetch origin", "git worktree remove ../wt", "git branch -a", "git branch --list",
    "git checkout -b feat", "git stash", "git remote -v",
    "ls -la", "cat docs/rights.md", "grep -rn 'rm -rf' src", "python -m pytest tests/test_kinds.py",
    "npm install", "npm test", "pip install -r requirements.txt", "docker build .", "modal run checks/modal_tests.py",
    "gh pr view 3", "gh pr create --fill", "gh repo view", "gh run list", "curl -s https://example.org/api",
    "curl http://127.0.0.1:8770/api/event", "wrangler dev", "railway status", "aws s3 ls", "gcloud config list",
    "fly status", "mkdir -p out && cp a b", "python -c \"print('mail')\"", "make email",
])
def test_default_patterns_leave_ordinary_work_alone(command):
    for cls in CLASS_KEYS:
        assert matches(cls, command) == [], (cls, command)


def test_rm_inside_the_folder_still_matches_the_regex_and_leaves_the_decision_to_the_test():
    c = next(c for c in STARTER["classes"] if c["key"] == "delete")
    rm = next(p for p in c["bash"] if p["name"] == "rm-outside")
    assert rm["test"] == "outside-folder" and re.match(rm["regex"], "rm -rf build")
    push = next(p for p in next(c for c in STARTER["classes"] if c["key"] == "publish")["bash"] if p["name"] == "git-push")
    assert push["test"] == "remote-public"
    comment = next(p for p in next(c for c in STARTER["classes"] if c["key"] == "send")["bash"] if p["name"] == "gh-comment")
    assert comment["test"] == "other-repo"


@pytest.mark.parametrize("cls, tool, name", [
    ("publish", "mcp__railway__deploy", "mcp-publish"),
    ("publish", "mcp__github__create_release", "mcp-publish"),
    ("send", "mcp__slack__post_message", "mcp-send"),
    ("send", "mcp__claude_ai_Gmail__send_message", "mcp-send"),
    ("send", "mcp__discord__send_message", "mcp-send"),
    ("spend", "mcp__stripe__create_payment_link", "mcp-spend"),
    ("spend", "mcp__aws__provision_cluster", "mcp-spend"),
    ("delete", "mcp__github__delete_branch", "mcp-delete"),
    ("delete", "mcp__plugin_figma_figma__delete_node", "mcp-delete"),
])
def test_default_tool_patterns_catch_what_they_are_for(cls, tool, name):
    assert name in tool_matches(cls, tool)


@pytest.mark.parametrize("tool", [
    "Bash", "Read", "Write", "Edit", "mcp__plugin_figma_figma__get_screenshot", "mcp__plugin_figma_figma__send_feedback",
    "mcp__claude_ai_Gmail__create_draft", "mcp__claude_ai_Gmail__search_messages", "mcp__slack__list_channels",
    "mcp__vhil-e-observatory__ask_question", "mcp__github__create_issue", "mcp__railway__list_services",
    "mcp__computer-use__screenshot",
])
def test_default_tool_patterns_leave_ordinary_tools_alone(tool):
    for cls in CLASS_KEYS:
        assert tool_matches(cls, tool) == [], (cls, tool)


# ---- the statements ------------------------------------------------------------------------------

def rights_statement(person="jonathan", copy="laptop", rights="rights-laptop-r1", replaces="", flip=None) -> dict:
    """The `rights` statement a person signs from the starter, as docs/rights.md builds it."""
    flip = flip or {}
    lines = [f"{l['key']}|{flip.get(l['key'], l['who'])}|{','.join(l['kinds'])}|{l['words']}"
             for l in STARTER["lines"]]
    classes = [f"{c['key']}|{flip.get(c['key'], c['who'])}|{c['line']}" for c in STARTER["classes"]]
    bash = [f"{c['key']}|{p['name']}|{p['test']}|{p['regex']}" for c in STARTER["classes"] for p in c["bash"]]
    tools = [f"{c['key']}|{p['name']}|{p['regex']}" for c in STARTER["classes"] for p in c["tools"]]
    return {"what": "rights", "person": person, "copy": copy, "rights": rights, "replaces": replaces,
            "lines": lines, "classes": classes, "bash": bash, "tools": tools}


def test_the_starter_makes_a_canonical_rights_statement_with_the_exact_keys():
    st = rights_statement()
    assert set(st) == {"what", "person", "copy", "rights", "replaces", "lines", "classes", "bash", "tools"}
    text = passkeys.canonical_statement(st)  # strings and lists of strings only
    assert passkeys.is_canonical(text) and text.startswith(b'{"bash":[')
    assert len(st["lines"]) == 14 and len(st["classes"]) == 4
    assert len(st["bash"]) <= 30 * 4 and len(text) < 20_000


def test_a_statements_entries_read_back_by_splitting_at_the_documented_bars():
    st = rights_statement()
    for entry, line in zip(st["lines"], STARTER["lines"]):
        key, who, kinds, words = entry.split("|", 3)
        assert (key, who, words) == (line["key"], line["who"], line["words"])
        assert (kinds.split(",") if kinds else []) == line["kinds"]
    for entry, c in zip(st["classes"], STARTER["classes"]):
        assert entry.split("|", 2) == [c["key"], c["who"], c["line"]]
    got = {}
    for entry in st["bash"]:
        cls, name, test, regex = entry.split("|", 3)
        got.setdefault(cls, []).append([name, test, regex])
    for c in STARTER["classes"]:
        assert got.get(c["key"], []) == [[p["name"], p["test"], p["regex"]] for p in c["bash"]]
    for entry in st["tools"]:
        cls, name, regex = entry.split("|", 2)
        assert any(p["name"] == name and p["regex"] == regex
                   for c in STARTER["classes"] if c["key"] == cls for p in c["tools"])


def test_the_floor_is_readable_from_a_statements_own_kinds():
    """The rule the gatekeeper checks on arrival: a line whose kinds hold a `[signed]` kind is `person`."""
    def floor_problems(st):
        out = []
        for entry in st["lines"]:
            key, who, kinds, _ = entry.split("|", 3)
            for kind in (kinds.split(",") if kinds else []):
                assert kind in TEAM.fields
                if kind in TEAM.signed_kinds and who != "person":
                    out.append(f"the line {key} covers {kind}, which only a person may write, so it cannot be set to {who}")
        return out
    assert floor_problems(rights_statement()) == []
    assert floor_problems(rights_statement(flip={"plan": "ai"})) == [
        "the line plan covers Version, which only a person may write, so it cannot be set to ai"]
    assert len(floor_problems(rights_statement(flip={"idea": "draft"}))) == 7
    assert floor_problems(rights_statement(flip={"voice": "ai", "money": "draft", "publish": "ai"})) == []
    assert "the line <key> covers <Kind>, which only a person may write, so it cannot be set to <who>" in DOC


def test_every_line_that_names_a_signed_kind_is_a_line_the_floor_can_check():
    named = {k for l in STARTER["lines"] for k in l["kinds"]}
    # every person kind of the plan, the event, the marks, the demo and the judgments is on some line
    assert {"Idea", "Version", "Event", "Answers", "Mark", "Demo", "Judgment"} <= named


ASK_ANSWER_EXAMPLE = ('{"answer":"once","ask":"ask-laptop-3f9a1c0be7d24a55","askanswer":"askanswer-laptop-a1",'
                      '"copy":"laptop","person":"jonathan","replaces":"","what":"ask answer","words":""}')


def test_the_ask_answer_example_is_canonical_and_on_the_page():
    st = json.loads(ASK_ANSWER_EXAMPLE)
    assert set(st) == {"what", "person", "copy", "askanswer", "ask", "answer", "words", "replaces"}
    assert passkeys.canonical_statement(st).decode() == ASK_ANSWER_EXAMPLE
    assert st["answer"] in {"once", "always", "no"}
    assert ASK_ANSWER_EXAMPLE in DOC
    assert re.fullmatch(r"ask-[a-z0-9]+-[0-9a-f]{16}", st["ask"])


def test_the_page_says_the_limit_in_the_reviews_words():
    assert "The hooks stop a helper that follows them. A helper that rewrites its own settings is outside this." in DOC
    for words in ("Allow once", "Always for this team", "carry on with other work", "Carry on with other work",
                  "the Rights screen", "the queue's screen", "signing routes"):
        assert words.lower() in DOC.lower(), words


def test_the_starter_is_not_a_kinds_file():
    """It is JSON so the kinds-file tests, which read every kinds/*.toml, do not take it for one."""
    assert STARTER_FILE.suffix == ".json" and not list((REPO / "kinds").glob("rights*.toml"))
    with pytest.raises(tomllib.TOMLDecodeError):
        tomllib.loads(STARTER_FILE.read_text())
