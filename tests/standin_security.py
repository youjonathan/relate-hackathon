#!/usr/bin/env python3
"""A stand-in for /usr/bin/security, for tests: `standin_security.py ARGS`, the same as `desktop/test/standin/security.js`.
Its items live in the JSON file named by RELATE_STANDIN_KEYCHAIN (`{"[service,account]": value}`). Every run appends one
line to <that file>.log: the JSON of its argv, nothing else (with RELATE_STANDIN_KEYCHAIN_ENVLOG=1 the line is
{argv, envKeys}: names of its environment, never values). RELATE_STANDIN_KEYCHAIN_LOCKED=1 makes `-i` store nothing.
`join` runs it as the Keychain program when RELATE_TEST_KEYCHAIN_PROGRAM names it."""
import json
import os
import sys

path = os.environ.get("RELATE_STANDIN_KEYCHAIN")
if not path:
    sys.stderr.write("security stand-in: RELATE_STANDIN_KEYCHAIN is not set\n")
    sys.exit(2)
argv = sys.argv[1:]
env_log = os.environ.get("RELATE_STANDIN_KEYCHAIN_ENVLOG") == "1"
with open(path + ".log", "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": argv, "envKeys": sorted(os.environ)} if env_log else argv, separators=(",", ":")) + "\n")


def load():
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(items):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, separators=(",", ":"), ensure_ascii=False)


def key(s, a):
    return json.dumps([s, a], separators=(",", ":"), ensure_ascii=False)


def words(line):
    """Split a line the way `security -i` reads it: words, "double quoted" parts and backslash escapes."""
    out, cur, quoted, i = [], None, False, 0
    while i < len(line):
        c = line[i]
        if quoted:
            if c == "\\" and i + 1 < len(line):
                i += 1
                cur += line[i]
            elif c == '"':
                quoted = False
            else:
                cur += c
        elif c == '"':
            quoted = True
            cur = "" if cur is None else cur
        elif c.isspace():
            if cur is not None:
                out.append(cur)
                cur = None
        else:
            cur = (cur or "") + c
        i += 1
    if cur is not None:
        out.append(cur)
    return out


def opt(w, name):
    return w[w.index(name) + 1] if name in w and w.index(name) + 1 < len(w) else None


def command(w):
    items = load()
    s, a = opt(w, "-s"), opt(w, "-a")
    if w and w[0] == "add-generic-password":
        if os.environ.get("RELATE_STANDIN_KEYCHAIN_LOCKED") == "1":
            return 0
        v = opt(w, "-w")
        if s is None or a is None or v is None:
            return 1
        items[key(s, a)] = v
        save(items)
        return 0
    if w and w[0] == "find-generic-password":
        k = key(s, a)
        if k not in items:
            return 44
        if "-w" in w:
            sys.stdout.write(items[k] + "\n")
        else:
            sys.stdout.write(f'keychain: "login.keychain-db"\nclass: "genp"\nattributes:\n    "acct"<blob>="{a}"\n    "svce"<blob>="{s}"\n')
        return 0
    if w and w[0] == "delete-generic-password":
        k = key(s, a)
        if k not in items:
            return 44
        del items[k]
        save(items)
        return 0
    return 1


if argv and argv[0] == "-i":
    for line in sys.stdin.read().split("\n"):
        if line.strip():
            command(words(line))
    sys.exit(0)
sys.exit(command(argv))
