"""The demo video's rule list (docs/video.md): the starter file, the reader and writer, and `video rules`."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from gatekeeper import cli
from gatekeeper.video import cmd, rules
from test_video_check import no_real_claude  # noqa: F401  (autouse: no test here may start a real claude)

# the four example names no new file may spell, held reversed
BANNED = [w[::-1] for w in ("hctaM tfihS", "ayaM", "oehT", "aynirP")]
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "project"
    p.mkdir()
    return p


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "video")


def _banned_in(text: str) -> list[str]:
    low = text.lower()
    return [b for b in BANNED if b.lower() in low]


def test_starter_has_the_32_rules():
    data = rules.starter()
    assert [r["id"] for r in data["rules"]] == [f"R{n}" for n in range(1, 33)]
    for r in data["rules"]:
        assert rules.check_ok(r["check"]), r["id"]
        assert r["scope"] in rules.SCOPES and r["source"] == "starter"
        assert r["on"] == (r["scope"] == "any team"), r["id"]
        assert r["words"] and r["why"] and len(r["why"]) < 140, r["id"]
        assert r["quotes"] == [] and r["pieces"] > 0, r["id"]     # plain words and a count only; the quotes stay in the vault
    checks = {r["id"]: r["check"] for r in data["rules"]}
    assert {checks[f"R{n}"] for n in (8, 12, 16, 19, 20, 22)} == {"code:voice", "code:length", "code:cuts", "code:repeat",
                                                                 "code:script", "code:hook"}
    assert checks["R16"] == "code:cuts" and checks["R2"] == "eye" and checks["R24"] == "eye"


def test_pieces_are_optional_whole_numbers_and_survive_a_round_trip():
    data = rules.starter()
    assert rules.loads(rules.dumps(data))["rules"][0]["pieces"] == data["rules"][0]["pieces"] > 0
    plain = {"names_to_flag": [], "team_next": 1, "rules": [{"id": "T1", "words": "w", "why": "y", "check": "eye", "on": True,
                                                              "scope": "taste", "source": "team", "quotes": []}]}
    assert rules.loads(rules.dumps(plain))["rules"][0]["pieces"] == 0
    for bad in (-1, True, "3", 1.5):
        broken = rules.dumps(plain).replace('source = "team"', f'source = "team"\npieces = {str(bad).lower() if isinstance(bad, bool) else (chr(34) + bad + chr(34) if isinstance(bad, str) else bad)}')
        with pytest.raises(rules.RulesError, match="pieces must be a whole number"):
            rules.loads(broken)


def test_starter_holds_no_example_names_and_flags_placeholder_names():
    text = (ROOT / "src/gatekeeper/video/starter_rules.toml").read_text(encoding="utf-8")
    assert _banned_in(text) == []
    data = rules.starter()
    assert {"John Doe", "Lorem ipsum"} <= set(data["names_to_flag"])
    assert not _banned_in(" ".join(data["names_to_flag"]))
    assert text.startswith("# stand-in words (picks page)")


def test_the_code_check_names_are_the_ones_codechecks_has():
    from gatekeeper.video import codechecks
    assert set(rules.CODE_NAMES) == set(codechecks.CHECKS)


def test_round_trip_keeps_everything():
    data = rules.starter()
    again = rules.loads(rules.dumps(data))
    assert again == data
    odd = {"names_to_flag": ['A "quoted" name', "caf\u00e9"], "team_next": 4, "rules": [
        {"id": "T3", "words": 'say "hi"\\now', "why": "tab\there \u2014 dash", "check": "code:cuts", "on": False,
         "scope": "taste", "source": "team note n1", "pieces": 0,
         "quotes": [{"text": "line one\nline two \x7f", "said_by": "Emma", "at": "2026-12-09 10:00"}]}]}
    assert rules.loads(rules.dumps(odd)) == odd
    assert tomllib.loads(rules.dumps(odd))["rule"][0]["id"] == "T3"


def test_init_copies_the_starter_and_refuses_twice(project):
    target = rules.init(project)
    assert target == project / "demo-video" / "rules.toml"
    assert rules.load(target) == rules.starter()
    with pytest.raises(rules.RulesError, match="already exists"):
        rules.init(project)


def test_add_edit_off_on_drop(project):
    rules.init(project)
    rid = rules.add(project, "No blank screens", "a blank screen looks broken", "frames", quotes=["too blank"])
    assert rid == "T1"
    r = rules.find(rules.load(rules.rules_path(project)), "T1")
    assert r["on"] and r["scope"] == "any team" and r["source"] == "team" and r["quotes"][0]["text"] == "too blank"
    rules.edit(project, "T1", words="No blank screens at all", scope="taste", check="code:cuts")
    r = rules.find(rules.load(rules.rules_path(project)), "T1")
    assert (r["words"], r["scope"], r["check"]) == ("No blank screens at all", "taste", "code:cuts")
    rules.set_on(project, "R16", False)
    assert rules.find(rules.load(rules.rules_path(project)), "R16")["on"] is False
    rules.set_on(project, "R16", True)
    assert rules.find(rules.load(rules.rules_path(project)), "R16")["on"] is True
    rules.drop(project, "T1")
    assert [r["id"] for r in rules.load(rules.rules_path(project))["rules"]][-1] == "R32"
    assert rules.add(project, "Second", "why", "eye", source="team note n7") == "T2"    # T1 is never used again
    rules.drop(project, "R5")
    assert len(rules.load(rules.rules_path(project))["rules"]) == 32


@pytest.mark.parametrize("change,message", [
    (lambda d: d["rules"][0].update(check="magic"), r"rule R1 has an unknown check"),
    (lambda d: d["rules"][0].update(check="code:nothing"), r"rule R1 has an unknown check"),
    (lambda d: d["rules"][0].update(words=""), r"rule R1 has no words"),
    (lambda d: d["rules"][0].pop("why"), r"rule R1 has no why"),
    (lambda d: d["rules"][1].update(id="R1"), r"rule R1 appears twice"),
    (lambda d: d["rules"][0].update(id="X9"), r"rule X9 has no id like R1 or T1"),
    (lambda d: d["rules"][0].update(scope="everyone"), r"rule R1 has an unknown scope"),
    (lambda d: d["rules"][0].update(on="yes"), r"rule R1: on must be true or false"),
    (lambda d: d["rules"][0]["quotes"].append({"said_by": "x"}), r"rule R1 has a quote without text"),
    (lambda d: d["rules"][0].update(colour="red"), r"rule R1 has an unknown key colour"),
    (lambda d: d.update(names_to_flag="John"), r"names_to_flag must be a list"),
    (lambda d: d.update(team_next=0), r"team_next must be a whole number"),
])
def test_a_bad_file_is_refused_in_one_line(project, change, message):
    data = rules.starter()
    change(data)
    path = project / "demo-video" / "rules.toml"
    path.parent.mkdir()
    path.write_text(_raw(data), encoding="utf-8")   # by hand, so the writer's own checks cannot hide the fault
    with pytest.raises(rules.RulesError, match=message) as e:
        rules.load(path)
    assert "\n" not in str(e.value) and str(e.value).startswith("rules.toml")


def _raw(data: dict) -> str:
    """The text of `data` with no checking, as a hand-edited file would be."""
    def v(x):
        if isinstance(x, bool):
            return "true" if x else "false"
        if isinstance(x, int):
            return str(x)
        if isinstance(x, list):
            return "[" + ", ".join(v(i) for i in x) + "]"
        return json.dumps(x)
    out = [f"names_to_flag = {v(data['names_to_flag'])}", f"team_next = {v(data['team_next'])}"]
    for r in data["rules"]:
        out += ["[[rule]]"] + [f"{k} = {v(x)}" for k, x in r.items() if k != "quotes"]
        for q in r.get("quotes", []):
            out += ["[[rule.quotes]]"] + [f"{k} = {v(x)}" for k, x in q.items()]
    return "\n".join(out) + "\n"


def test_other_refusals(project):
    with pytest.raises(rules.RulesError, match="no rules file"):
        rules.load(rules.rules_path(project))
    rules.rules_path(project).parent.mkdir()
    rules.rules_path(project).write_text("not [valid", encoding="utf-8")
    with pytest.raises(rules.RulesError, match="not valid TOML"):
        rules.load(rules.rules_path(project))
    rules.rules_path(project).unlink()
    rules.init(project)
    with pytest.raises(rules.RulesError, match="no rule R99"):
        rules.set_on(project, "R99", True)
    with pytest.raises(rules.RulesError, match="no rule R99"):
        rules.drop(project, "R99")
    with pytest.raises(rules.RulesError, match="nothing to change"):
        rules.edit(project, "R1")
    with pytest.raises(rules.RulesError, match="unknown check"):
        rules.add(project, "w", "y", "nope")
    with pytest.raises(rules.RulesError, match="unknown check"):
        rules.edit(project, "R1", check="nope")
    with pytest.raises(rules.RulesError, match="unknown scope"):
        rules.add(project, "w", "y", "eye", scope="nobody")
    with pytest.raises(rules.RulesError, match="words is empty"):
        rules.add(project, "  ", "y", "eye")


def test_the_command_does_every_sub_command(project, tmp_path, on, capsys):
    copy = str(tmp_path / "home" / "copy")
    base = ["video", "rules", copy, "--project", str(project)]
    assert cli.main(base + ["--list"]) == 1 and "no rules file" in capsys.readouterr().err
    assert cli.main(base + ["--init"]) == 0 and "with 32 rules" in capsys.readouterr().out
    assert cli.main(base + ["--init"]) == 1 and "already exists" in capsys.readouterr().err
    assert cli.main(base) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 32 and out.startswith("R1  on   frames")
    assert cli.main(base + ["--add", "No blank screens", "--why", "looks broken", "--check", "frames"]) == 0
    assert capsys.readouterr().out.strip() == "added T1"
    assert cli.main(base + ["--add", "x"]) == 1 and "needs --why and --check" in capsys.readouterr().err
    assert cli.main(base + ["--edit", "T1", "--words", "No blank screens ever"]) == 0
    assert cli.main(base + ["--off", "T1"]) == 0 and capsys.readouterr().out.splitlines()[-1] == "T1 is off"
    assert cli.main(base + ["--on", "T1"]) == 0 and capsys.readouterr().out.splitlines()[-1] == "T1 is on"
    assert cli.main(base + ["--drop", "T1"]) == 0 and capsys.readouterr().out.splitlines()[-1] == "dropped T1"
    assert cli.main(base + ["--drop", "T1"]) == 1 and "no rule T1" in capsys.readouterr().err


def test_with_the_switch_off_every_sub_command_refuses(project, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    copy = str(tmp_path / "home" / "copy")
    for argv in (["rules", copy, "--init"], ["rules", copy], ["check", copy, "--file", "x.mp4"], ["show", copy],
                 ["--help"], ["rules", "--help"], [], ["nonsense", "--bogus"]):
        assert cli.main(["video", *argv, "--project", str(project)]) == 1
        err = capsys.readouterr().err
        assert err == "error: the demo video is switched off here (the switch video in src/gatekeeper/app/switches.json)\n"
    assert not (project / "demo-video").exists()
    assert json.loads((ROOT / "src/gatekeeper/app/switches.json").read_text())["video"] is False
