"""clip: lists recent copies in colour. Standard library only."""
import sys

COPIES = [
    ("Flight BA 286, gate B12", True),
    ("meet at the library at 4", False),
    ("https://example.com/menu", False),
    ("Wifi: cafe-guest, ask at the till", True),
    ("order #4821 ready for pickup", False),
]
PINNED = {1, 4}

HELP = """usage: clip [--help] <command>

commands:
  list      show the copies, newest first
  pin N     pin copy number N
"""


def show():
    for n, (text, _) in enumerate(COPIES, 1):
        mark = "\033[33m*\033[0m" if n in PINNED else " "
        print("%s \033[36m%d\033[0m  \033[1m%s\033[0m" % (mark, n, text))


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(HELP)
        return 0
    if args[0] == "list":
        show()
        return 0
    if args[0] == "pin" and len(args) == 2 and args[1].isdigit() and 1 <= int(args[1]) <= len(COPIES):
        PINNED.add(int(args[1]))
        print("\033[32mpinned\033[0m copy %s" % args[1])
        return 0
    print("\033[31mclip: unknown command\033[0m", file=sys.stderr)
    return 2
