"""What a helper is told, per program."""
from gatekeeper.overnight import prompt

PART = {"id": "p1", "title": "History"}


def text(program):
    return prompt.helper_prompt(PART, {"sentence": "x", "signer": "Jonathan"}, program, "claim p1", "pytest -q", [])


def test_a_claude_helper_is_told_about_the_registries_and_web_pages():
    said = text("claude")
    assert "beyond the package registries" in said and "You may read web pages." in said


def test_a_codex_helper_is_told_its_commands_have_no_network_at_all():
    said = text("codex")
    assert "Your commands have no network at all" in said
    assert "package registries" not in said and "read web pages" not in said
    assert "Each refused call goes to the person as a question." in said


def test_a_claude_helper_is_told_to_read_the_project_s_claude_md_and_a_codex_helper_is_not():
    assert "read it first: it holds the project's own instructions" in text("claude")
    assert "CLAUDE.md" not in text("codex")


def test_every_helper_is_told_what_left_out_means_and_what_it_does_not():
    for program in ("claude", "codex"):
        said = text(program)
        assert ("If you did less than the part asks for (something it asks for that you skipped, cut down or did not "
                "finish), record that too, with --left-out.") in said
        assert ("Something the part does not ask for is not left out: do not record it with --left-out.") in said
        assert "If you made anything smaller than what was asked" not in said


def test_a_part_with_no_done_when_list_is_asked_for_its_changed_lines_when_checks_are_on():
    def said(done_when=None, **more):
        return prompt.helper_prompt({**PART, **more}, {"sentence": "x", "signer": "Jonathan"}, "claude", "claim p1",
                                    "pytest -q", done_when)
    assert "`CHANGED: <path>`" in said(checks=True)
    assert "CHANGED:" not in said(checks=False)
    listed = said(["it works"], checks=True)  # a real list: the part's own list is not read, this one is
    assert "it works" in listed and listed.count("CHANGED:") == 1
    assert listed.index("CHANGED:") > listed.index("it works")
    assert "CHANGED:" not in said(["it works"], checks=False) and "it works" in said(["it works"], checks=False)
