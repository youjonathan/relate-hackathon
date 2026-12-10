"""Cards: from refused calls, helper words and left-out lines; saved once; loaded in order."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from gatekeeper.overnight import cards
from gatekeeper.overnight.layout import RunPaths
from gatekeeper.overnight.prompt import line_words

FIX = Path(__file__).parent / "fixtures" / "overnight"
PART = {"id": "laptop-drag", "title": "drag handles"}


class FromClaude(unittest.TestCase):
    def test_refused_calls_and_needs_line(self):
        got = cards.from_claude(FIX / "claude-denials.txt", PART, 2)
        self.assertEqual([c["source"] for c in got], ["refused-call", "refused-call", "helper-asked"])
        push = got[0]
        self.assertEqual(push["question"], "The helper on drag handles wanted to run "
                         "git push origin overnight/20261205-180000/laptop-drag. Should it?")
        self.assertEqual(push["call"], "git push origin overnight/20261205-180000/laptop-drag")
        self.assertEqual(push["why_person"], line_words(None, "public"))
        self.assertIn("Bash", push["evidence"])
        self.assertIn("git push", push["evidence"])
        self.assertEqual(push["part"], PART)
        self.assertEqual(push["n"], 2)
        self.assertEqual(got[1]["why_person"], line_words(None, "money"))
        self.assertEqual(got[2]["question"], 'Should the pitch line say "built overnight"?')
        self.assertEqual(got[2]["why_person"], "the helper said this needs a person")
        self.assertIsNone(got[2]["call"])

    def test_clean_and_missing(self):
        self.assertEqual(cards.from_claude(FIX / "claude-clean.txt", PART, 1), [])
        self.assertEqual(cards.from_claude(FIX / "nope.txt", PART, 1), [])

    def test_long_command_is_cut(self):
        with TemporaryDirectory() as tmp:
            stream = Path(tmp) / "s.txt"
            denial = {"tool_name": "Bash", "tool_use_id": "x", "tool_input": {"command": "git push " + "a" * 300}}
            stream.write_text("2026-12-05T18:00:00.000Z\t" + json.dumps(
                {"type": "result", "permission_denials": [denial], "result": ""}) + "\n")
            got = cards.from_claude(stream, PART, 1)
            self.assertEqual(len(got[0]["call"]), 120)


class FromClaudeWhole(unittest.TestCase):
    def test_needs_line_in_a_middle_message_and_a_refused_result_with_no_result_line(self):
        got = cards.from_claude(FIX / "claude-stopped.txt", PART, 2)
        self.assertEqual(sorted(c["source"] for c in got), ["helper-asked", "refused-call"])
        refused = [c for c in got if c["source"] == "refused-call"][0]
        self.assertEqual(refused["call"], "git push origin overnight/x/drag")
        self.assertEqual(refused["why_person"], line_words(None, "public"))
        asked = [c for c in got if c["source"] == "helper-asked"][0]
        self.assertEqual(asked["question"], "Which colour is the handle?")

    def test_the_same_call_in_both_places_is_one_card(self):
        got = cards.from_claude(FIX / "claude-denied-twice.txt", PART, 2)
        self.assertEqual([c["source"] for c in got].count("refused-call"), 1)

    def test_a_failed_call_that_was_not_refused_is_no_card(self):
        got = cards.from_claude(FIX / "claude-stopped.txt", PART, 2)
        self.assertFalse(any("npm test" in (c["call"] or "") for c in got))


class FromClaudeCompound(unittest.TestCase):
    COMMAND = ("cat > pantry/farewell.py <<'E'\ndef farewell(): pass\nE\n"
               "python3 -m unittest 2>&1 | tail -3; git push 2>&1 | tail -3")
    DENIAL = "Permission to use Bash with command tail -3; git push 2>&1 has been denied."

    def write(self, tmp, lines):
        path = Path(tmp) / "s.txt"
        path.write_text("".join("2026-12-05T18:00:00.000Z\t" + json.dumps(x) + "\n" for x in lines))
        return path

    def test_a_refused_part_of_a_compound_command_shows_the_refused_part(self):
        lines = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": self.COMMAND}}]}},
            {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "tool_use_id": "t1",
             "decision_reason_type": "subcommandResults", "message": self.DENIAL},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": self.DENIAL}]}},
            {"type": "result", "result": "", "permission_denials": [
                {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": self.COMMAND}}]}]
        with TemporaryDirectory() as tmp:
            got = cards.from_claude(self.write(tmp, lines), PART, 1)
        self.assertEqual(len(got), 1)
        self.assertIn("git push", got[0]["call"])
        self.assertNotIn("farewell", got[0]["call"])
        self.assertIn("git push", got[0]["question"])
        self.assertEqual(got[0]["why_person"], line_words(None, "public"))
        self.assertIn("farewell", got[0]["evidence"])  # the whole command stays as evidence

    def test_with_no_denial_text_the_first_part_the_deny_list_refuses_is_shown(self):
        lines = [{"type": "result", "result": "", "permission_denials": [
            {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": self.COMMAND}}]}]
        with TemporaryDirectory() as tmp:
            got = cards.from_claude(self.write(tmp, lines), PART, 1)
        self.assertEqual(got[0]["call"], "git push 2>&1")
        self.assertEqual(got[0]["why_person"], line_words(None, "public"))

    def test_a_push_inside_quotes_is_not_split_out_and_a_plain_command_stays_whole(self):
        self.assertEqual(cards.refused_part("echo 'a; git push' && ls"), "echo 'a; git push' && ls")
        self.assertEqual(cards.refused_part("ls -la"), "ls -la")


class RefusedPartOfALongCommand(unittest.TestCase):
    def test_a_here_document_body_that_mentions_a_push_is_not_a_part(self):
        command = ("cat > notes.txt <<'EOF'\nnever run git push origin main\nEOF\n"
                   "security find-generic-password -s thing -w")
        self.assertEqual(cards._segments(command), ["cat > notes.txt <<'EOF'", "security find-generic-password -s thing -w"])
        got = cards._refused_card(PART, 1, command, "Bash {}", None, "Permission denied for that call.")
        self.assertEqual(got["call"], "security find-generic-password -s thing -w")
        self.assertEqual(got["why_person"], line_words(None, "signin"))

    def test_every_here_document_form_and_the_quote_escape(self):
        for opener, closer in (("<<EOF", "EOF"), ('<<"EOF"', "EOF"), ("<<'EOF'", "EOF"), ("<<-EOF", "\t\tEOF")):
            command = f"cat {opener}\ngit push a\nEOF x\n{closer}\nls"
            self.assertEqual(cards._segments(command), [f"cat {opener}", "ls"], opener)
        self.assertEqual(cards._segments('echo "a \\" ; git push" && ls'), ['echo "a \\" ; git push"', "ls"])

    def test_a_here_string_is_not_a_here_document(self):
        command = 'cat <<< "hello"\ngit push origin main'
        self.assertEqual(cards._segments(command), ['cat <<< "hello"', "git push origin main"])
        self.assertEqual(cards.refused_part(command), "git push origin main")

    def test_a_shift_inside_arithmetic_is_not_a_here_document(self):
        for command in ("x=$((1<<3))\ngit push origin main", "x=$(( (1<<3) + 1 ))\ngit push origin main"):
            self.assertEqual(cards._segments(command), [command.split("\n")[0], "git push origin main"], command)
            self.assertEqual(cards.refused_part(command), "git push origin main")

    def test_bare_arithmetic_and_let_are_not_here_documents(self):
        for command in ("(( x = 1 << 3 ))\ngit push origin main", "let x=1<<3\ngit push origin main"):
            self.assertEqual(cards._segments(command), [command.split("\n")[0], "git push origin main"], command)
            self.assertEqual(cards.refused_part(command), "git push origin main")
        real = "cat <<EOF\ngit push origin main\nEOF\nls"
        self.assertEqual(cards._segments(real), ["cat <<EOF", "ls"])

    def test_arithmetic_after_if_while_and_for_is_not_a_here_document(self):
        for command in ("if (( x << 2 )); then\ngit push origin main", "while (( i << 1 ))\ngit push origin main",
                        "for (( i=1<<2; i<9; i++ ))\ngit push origin main"):
            first = command.split("\n")[0]
            self.assertIn("git push origin main", cards._segments(command), command)
            self.assertEqual(cards.refused_part(command), "git push origin main", command)
            self.assertEqual(cards._segments(command)[0], first.split("; then")[0] if "then" in first else first)
        real = "if true; then cat <<EOF\ngit push origin main\nEOF\nfi"
        self.assertNotIn("git push origin main", cards._segments(real))

    def test_denial_text_is_narrowed_to_its_first_refused_part(self):
        denial = "Permission to use Bash with command tail -3; git push 2>&1 has been denied."
        self.assertEqual(cards.refused_part("whatever", denial), "git push 2>&1")
        plain = "Permission to use Bash with command ls -la has been denied."
        self.assertEqual(cards.refused_part("whatever", plain), "ls -la")

    def test_a_long_push_is_read_whole_before_it_is_cut(self):
        command = "cd " + "d" * 80 + " && pytest -q tests | tail -20 && GIT_TRACE=0 git push origin HEAD"
        assert len(command) > 120
        got = cards._refused_card(PART, 1, command, "Bash {}", None)
        self.assertEqual(got["why_person"], line_words(None, "public"))
        self.assertLessEqual(len(got["call"]), 120)
        exact = "cd " + "d" * 80 + " && pytest -q tests | tail -20 && " + "x" * 40 + " && GIT_TRACE=0 git push origin HEAD"
        self.assertEqual(cards._refused_card(PART, 1, exact, "", None)["why_person"], line_words(None, "public"))

    def test_evidence_keeps_the_refused_part_the_denial_text_and_the_whole_command(self):
        command = "echo " + "z" * 790 + "; git push"
        denial = "Permission to use Bash with command git push has been denied."
        got = cards._refused_card(PART, 1, command, "Bash {}", None, denial)
        self.assertGreater(len(command), 800)
        self.assertLess(got["evidence"].index("git push"), got["evidence"].index("Permission to use"))
        self.assertIn("git push", got["evidence"])
        self.assertIn(denial, got["evidence"])
        self.assertIn("zzzz", got["evidence"])
        self.assertLessEqual(len(got["evidence"]), 2000)
        self.assertLessEqual(len(cards._card(PART, 1, "q", "e" * 900, "w", "helper-asked", None)["evidence"]), 400)


class FromClaudeSandbox(unittest.TestCase):
    def stream(self, tmp, command, text, error=True):
        path = Path(tmp) / "s.txt"
        lines = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": command}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "is_error": error, "content": text}]}}]
        path.write_text("".join("2026-12-05T18:00:00.000Z\t" + json.dumps(x) + "\n" for x in lines))
        return path

    def test_a_sandbox_refusal_that_is_not_a_permission_denial_is_a_card_with_the_command(self):
        with TemporaryDirectory() as tmp:
            for text in ("touch: /etc/x: Operation not permitted", "Sandbox: curl(4242) deny(1) network-outbound example.com:443",
                         "curl: (7) Failed to connect to example.com port 443: Connection refused",
                         "curl: (6) Could not resolve host: example.com",
                         "Connection blocked by network allowlist",
                         "curl: (56) CONNECT tunnel failed, response 403"):
                got = cards.from_claude(self.stream(tmp, "curl https://example.com -o /etc/x", text), PART, 2)
                self.assertEqual([c["source"] for c in got], ["refused-call"], text)
                self.assertEqual(got[0]["call"], "curl https://example.com -o /etc/x")
                self.assertIn(text, got[0]["evidence"])

    def test_a_registry_failure_and_a_plain_error_are_no_card(self):
        with TemporaryDirectory() as tmp:
            for text in ("curl: (6) Could not resolve host: registry.npmjs.org", "1 test failed: assert 1 == 2",
                         "curl: (7) Failed to connect to localhost port 3000: Connection refused",
                         "curl: (7) Failed to connect to 127.0.0.1 port 8000 after 0 ms: Connection refused",
                         "FAILED tests/test_sandbox_mode.py::test_it - AssertionError",
                         "ConnectionRefusedError: connection refused by localhost:3000"):
                self.assertEqual(cards.from_claude(self.stream(tmp, "npm install", text), PART, 2), [], text)
            self.assertEqual(cards.from_claude(
                self.stream(tmp, "ls", "Operation not permitted", error=False), PART, 2), [])


class FromCodex(unittest.TestCase):
    def test_needs_line_in_an_early_message(self):
        got = cards.from_codex(FIX / "codex-early-needs.txt", PART, 3)
        self.assertEqual([c["question"] for c in got], ["Which name goes on the poster?"])

    def test_refusals_and_needs_line(self):
        got = cards.from_codex(FIX / "codex-refused.txt", PART, 3)
        self.assertEqual([c["source"] for c in got], ["refused-call", "refused-call", "helper-asked"])
        self.assertEqual(got[0]["call"], "git push origin main")
        self.assertEqual(got[0]["why_person"], line_words(None, "public"))
        self.assertEqual(got[1]["call"], "curl https://example.com")
        self.assertEqual(got[1]["why_person"], cards.NOT_ALLOWED)
        self.assertEqual(got[2]["question"], "Which name goes on the poster?")

    def test_plain_failure_is_not_a_card(self):
        got = cards.from_codex(FIX / "codex-refused.txt", PART, 3)
        self.assertFalse(any("exit 1" in c["call"] for c in got if c["call"]))
        self.assertEqual(cards.from_codex(FIX / "codex-ok.txt", PART, 3), [])


class FromText(unittest.TestCase):
    def test_lines(self):
        text = "x\nNEEDS A PERSON: First?\nNEEDS A PERSON:\n  NEEDS A PERSON: Second?\n"
        got = cards.from_final_text(text, PART, 4)
        self.assertEqual([c["question"] for c in got], ["First?", "Second?"])
        self.assertTrue(all(c["source"] == "helper-asked" for c in got))
        self.assertEqual(cards.from_final_text("nothing", PART, 4), [])


class Table(unittest.TestCase):
    def test_mapping(self):
        cases = {
            "git push origin main": "public", "npm publish": "public", "gh pr create": "public", "sendmail a@b.c": "public",
            "railway up": "money", "aws s3 ls": "money", "ssh host": "signin", "security find-generic-password": "signin",
            "git branch -D old": "smaller", "git push --force origin x": "smaller",
        }
        for command, key in cases.items():
            self.assertEqual(cards.why_for(command), line_words(None, key), command)
        self.assertEqual(cards.why_for("ls -la"), cards.NOT_ALLOWED)
        self.assertEqual(cards.why_for("curl https://x"), cards.NOT_ALLOWED)


class LeftOut(unittest.TestCase):
    def test_left_out_only(self):
        decided = [
            {"type": "left out", "chose": "Left out the calendar link", "why": "Reminders go out by text only",
             "over": "Reminders by text and calendar link", "at": "2026-12-05T18:04:09Z",
             "task": {"work": "work-1", "title": "reminder texts"}},
            {"type": "choice", "chose": "x", "why": "y", "over": "", "at": "2026-12-05T18:05:00Z", "task": None},
        ]
        got = cards.from_left_out(decided, {"work-1": {"id": "reminders", "title": "reminder texts"}})
        self.assertEqual(len(got), 1)
        card = got[0]
        self.assertEqual(card["question"], "The helper left out: Left out the calendar link "
                         "(because Reminders go out by text only). Keep it out, or put it back?")
        self.assertEqual(card["source"], "left-out")
        self.assertEqual(card["why_person"], line_words(None, "smaller"))
        self.assertEqual(card["part"], {"id": "reminders", "title": "reminder texts"})
        self.assertEqual(card["at"], "2026-12-05T18:04:09Z")

    def test_unknown_work(self):
        got = cards.from_left_out([{"type": "left out", "chose": "a", "why": "b", "at": "t", "task": None}], {})
        self.assertEqual(got[0]["part"]["id"], "no-task")


class SaveLoad(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = RunPaths(Path(self.tmp.name))

    def test_same_question_is_one_card(self):
        one = cards.from_final_text("NEEDS A PERSON: Which name?", PART, 1)
        two = cards.from_final_text("NEEDS A PERSON:  which   NAME?", PART, 2)
        other = cards.from_final_text("NEEDS A PERSON: Which name?", {"id": "other", "title": "o"}, 1)
        self.assertEqual(len(cards.save(self.run, one + two)), 1)
        self.assertEqual(cards.save(self.run, one), [])
        self.assertEqual(len(cards.save(self.run, other)), 1)
        self.assertEqual(len(list(self.run.cards.glob("*.json"))), 2)
        saved = json.loads(next(self.run.cards.glob("*.json")).read_text())
        self.assertEqual(set(saved), {"id", "part", "n", "question", "evidence", "why_person", "source", "call", "at"})

    def test_load_order(self):
        asked = cards.from_final_text("NEEDS A PERSON: Early?", PART, 1)
        asked[0]["at"] = "2026-12-05T18:00:00Z"
        later = cards.from_final_text("NEEDS A PERSON: Later?", PART, 1)
        later[0]["at"] = "2026-12-05T19:00:00Z"
        left = cards.from_left_out([{"type": "left out", "chose": "a", "why": "b", "at": "2026-12-05T20:00:00Z",
                                     "task": None}], {})
        cards.save(self.run, later + asked + left)
        self.assertEqual([c["source"] for c in cards.load(self.run)], ["left-out", "helper-asked", "helper-asked"])
        self.assertEqual([c["question"] for c in cards.load(self.run)][1:], ["Early?", "Later?"])

    def test_load_empty(self):
        self.assertEqual(cards.load(self.run), [])


if __name__ == "__main__":
    unittest.main()
