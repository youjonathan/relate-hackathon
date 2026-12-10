#!/usr/bin/env python3
"""Make `src/gatekeeper/video/starter_rules.toml` from the mined video feedback (docs/video.md).

    python3 tools/video/make_starter.py [--with-quotes] RULES_JSON MINED_MD OUT_TOML

By default no quote, date or name is written: each rule carries `quotes = []` and `pieces`, the number of feedback pieces
behind it (the quoted evidence stays in the vault). `--with-quotes` puts his words back in, from the vault page.

RULES_JSON is `rules.json` and MINED_MD the "Relate Video Feedback Mined" page from the vault's Evidence folder
(`merged pieces.json` is read from beside RULES_JSON). Standard library only, apart from the package's own writer.
A quote that holds one of four example names is dropped; quotes from outside "In his words" are used only when a rule has none left; those names are held reversed so no file spells them.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from gatekeeper.video import rules as rules_mod  # noqa: E402

BANNED = [w[::-1] for w in ("hctaM tfihS", "ayaM", "oehT", "aynirP")]
CODE = {8: "voice", 12: "length", 16: "cuts", 19: "repeat", 20: "script", 22: "hook"}   # the checks piece 1 does in code
NAMES_TO_FLAG = ["John Doe", "Jane Doe", "Acme", "Lorem ipsum", "Foo Bar", "Company Name"]
MAX_QUOTES = 3
# stand-in words (picks page): the `why` line of each rule, one plain line from what the rule says
WHY = {
    1: "Viewers trust what looks real at first glance, and a drawn stand-in reads as fake.",
    2: "Seeing several different drafts side by side is how a team chooses; one draft at a time hides the choice.",
    3: "The maker owns the words, so a script that changes after approval breaks trust.",
    4: "The moon is part of the brand and has to look right and kind.",
    5: "A reference gives elements to borrow, never a film to copy, and only after a close look.",
    6: "Anything that looks AI-made makes the whole film feel cheap.",
    7: "One film with one core promise holds together; two plans pull it apart.",
    8: "A human voice carries the film; silence or a synthetic voice loses the viewer.",
    9: "A restrained frame looks chosen: few colours, every object placed on purpose.",
    10: "One distinctive typeface across the film looks designed; many default faces look assembled.",
    11: "Camera moves and clicks should look like one confident hand with a reason for each move.",
    12: "The film should be creative and still show the real product, built on the biggest features only.",
    13: "Believable, varied examples show the product works for more than one case.",
    14: "Text has to stay up long enough to read, and the film should start slow and speed up.",
    15: "A professional, sleek finish is what separates a launch film from a draft.",
    16: "A pause, a white flash or a jump in the background breaks the flow between moments.",
    17: "Knowing how launch films are written and made comes before making one.",
    18: "A picture of the idea works better than the idea written on the screen.",
    19: "The same app screen shown again and again gives the viewer nothing new to look at.",
    20: "Lines that sound written by a person need whole sentences, no hedges and no choppy runs.",
    21: "People on screen should be really using the thing, never acting panic or cliche reactions.",
    22: "A viewer decides in the first 30 seconds whether to keep watching.",
    23: "Nobody reads a frame full of text, so each frame holds few words and few things.",
    24: "One standalone symbol is a logo; set text is only a name.",
    25: "A problem the maker really lived, in the maker's own framing, is more believable.",
    26: "Every render and frame gets looked at by a person before anyone is shown it.",
    27: "A fresh reviewer who knows nothing sees what the maker no longer can.",
    28: "A first-time viewer has to understand the words, with no product jargon or unbelievable claims.",
    29: "Matching pieces in the same style look like one film.",
    30: "Filming a screen that is not finished puts the unfinished screen in the film.",
    31: "Once it looks good, only what shows gets fixed, and reviews stay light.",
    32: "Music planned with the cut puts the beat drop at the turn of the film.",
}


def clean_title(raw: str) -> str:
    return re.sub(r"\s*\(\d+\)\s*$", "", raw).strip()


def banned(text: str) -> bool:
    low = text.lower()
    return any(b.lower() in low for b in BANNED)


def check_for(number: int, text: str) -> str:
    if number in CODE:
        return f"code:{CODE[number]}"
    if text.startswith(("Not a program check", "Process check")):
        return "eye"
    head = re.split(r"[:+ ]", text, maxsplit=1)[0].lower()
    if head in ("frames", "transcript", "timing"):
        return head
    if head in ("motion", "audio"):
        return "timing"
    raise SystemExit(f"rule {number}: cannot tell the check from {text[:40]!r}")


def parse_md(md: str):
    """`{number: {"title", "ids": [F ids named under In his words, in order]}}` and `{number: check text}`."""
    rules, checks = {}, {}
    current = None
    for line in md.splitlines():
        m = re.match(r"### (\d+)\. (.*)$", line)
        if m:
            current = int(m.group(1))
            rules[current] = {"title": clean_title(m.group(2)), "ids": []}
            continue
        if line.startswith("## "):
            current = None
        if current and line.startswith("- **In his words:**"):
            rules[current]["ids"] = re.findall(r"\(\d{4}-\d\d-\d\d \d\d:\d\d, (F\d+)\)", line)
        m = re.match(r"- \*\*Rule (\d+)\*\* \(.*?\): (.*)$", line)
        if m:
            checks[int(m.group(1))] = m.group(2).strip()
    return rules, checks


def main(argv) -> int:
    with_quotes = "--with-quotes" in argv
    argv = [a for a in argv if a != "--with-quotes"]
    if len(argv) != 3:
        print(__doc__)
        return 2
    rules_json, mined_md, out = (Path(a) for a in argv)
    mined = json.loads(rules_json.read_text(encoding="utf-8"))["rules"]
    pieces = {p["id"]: p for p in json.loads((rules_json.parent / "merged pieces.json").read_text(encoding="utf-8"))}
    md_rules, md_checks = parse_md(mined_md.read_text(encoding="utf-8"))
    out_rules = []
    for r in sorted(mined, key=lambda r: r["number"]):
        n = r["number"]
        title = md_rules[n]["title"]
        scope = "any team" if r["scope"].startswith("any team") else "taste"
        quotes = []
        # his words under the rule first; the rule's other pieces only when none of those is left after the name filter
        for ids in (md_rules[n]["ids"], [i for i in r["ids"] if i not in md_rules[n]["ids"]]):
            for fid in ids:
                p = pieces.get(fid)
                if not p or banned(p["quote"]) or p.get("kind") != "quote" and len(quotes) >= 1:
                    continue
                quotes.append({"text": p["quote"], "said_by": "Jonathan",
                               "at": re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d", p["when"]).group(0)})
                if len(quotes) == MAX_QUOTES:
                    break
            if quotes:
                break
        if not with_quotes:
            quotes = []
        elif not quotes:
            raise SystemExit(f"rule {n}: no quote left after dropping the names")
        out_rules.append({"id": f"R{n}", "words": title, "why": WHY[n], "check": check_for(n, md_checks[n]),
                          "on": scope == "any team", "scope": scope, "source": "starter", "quotes": quotes,
                          "pieces": len(set(r["ids"]) | set(md_rules[n]["ids"]))})
    data = {"names_to_flag": NAMES_TO_FLAG, "team_next": 1, "rules": out_rules}
    text = rules_mod.dumps(data, header="# stand-in words (picks page): the rule words, reasons and names in this file\n"
                                        "# Made by tools/video/make_starter.py from the mined video feedback.")
    rules_mod.loads(text, out.name)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out}: {len(out_rules)} rules")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
