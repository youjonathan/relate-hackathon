"""The one reader of the switches (`read` and `on` are the older names for `all_on` and `is_on`): `src/gatekeeper/app/switches.json`, with the names in `RELATE_SWITCHES_ON` (comma-separated)
switched on for a run, and the names `up` wrote in the copy folder for the run it holds (`RUN_FILE`). The hooks, `up` and the
already-built code read all three with `is_on(name, copy folder)`, so they agree: a hook runs in its program's own environment
and never sees the `RELATE_SWITCHES_ON` that `start` or `up` was given, but it does read the copy's run file. The page server
reads the run file only for the names in `RUN_NAMES` (`page_read`), the switches the code reads with a copy folder; its other
switches, and every `on(name)` with no copy folder, follow its own process: the file and `RELATE_SWITCHES_ON`."""
import contextlib
import json
import os
from pathlib import Path

FILE = Path(__file__).resolve().parent / "app" / "switches.json"
ENV = "RELATE_SWITCHES_ON"
RUN_NAMES = ("wake", "sayback_ask", "decided", "built")  # the only names the page server's `/api/switches` takes from the run file: the ones the code reads with the copy folder (`is_on(name, copy)`)
RUN_FILE = "switches-on.json"  # in the copy folder, written by `up` for the run it holds: {"on": [names]}


def _names(text: str) -> set[str]:
    return {s.strip() for s in text.split(",") if s.strip()}


def from_file() -> dict:
    """The file's name-to-true/false object; a file that cannot be read, or is not an object, switches nothing on."""
    try:
        found = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v is True for k, v in found.items()} if isinstance(found, dict) else {}


def run_names(copy_dir) -> set[str]:
    """The names the copy's run file says are on; nothing when there is no file, or it is not what `write_run` writes."""
    if copy_dir is None:
        return set()
    try:
        on = json.loads((Path(copy_dir) / RUN_FILE).read_text(encoding="utf-8")).get("on")
    except (OSError, ValueError, AttributeError):
        return set()
    return {n for n in on if isinstance(n, str)} if isinstance(on, list) else set()


def all_on(copy_dir=None) -> dict:
    """Each name's switch: the file's lines with the names in the environment, and in the copy's run file, turned on."""
    out = from_file()
    for name in _names(os.environ.get(ENV, "")) | run_names(copy_dir):
        out[name] = True
    return out


def page_read(copy_dir=None) -> dict:
    """`GET /api/switches`: the page server's own process (the file and the environment) for every name, and the run file
    for the names in `RUN_NAMES`. The rule: a switch the code reads with the copy folder is read from the run file here too,
    and a switch it reads without one (`talk`, `questions`, `research`, `queue`) never comes from the run file, so the page
    agrees with `/api/talk` and the question routes, which read `on(name)` with no copy folder."""
    out = all_on(None)
    for name in run_names(copy_dir) & set(RUN_NAMES):
        out[name] = True
    return out


def is_on(name: str, copy_dir=None) -> bool:
    return all_on(copy_dir).get(name, False) is True


def write_run(copy_dir) -> bool:
    """`up` writes the names switched on for its run by the environment where every hook of the copy reads them;
    with none, an older file is taken away and nothing is written. True when a file is there now."""
    path = Path(copy_dir) / RUN_FILE
    names = sorted(_names(os.environ.get(ENV, "")))
    if not names:
        clear_run(copy_dir)
        return False
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"on": names}) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def clear_run(copy_dir) -> None:
    with contextlib.suppress(OSError):
        (Path(copy_dir) / RUN_FILE).unlink()


def read(copy_dir=None) -> dict:
    """Each switch: the file's value (only `true` is on), with the names in the environment turned on (`GET /api/switches`)."""
    return all_on(copy_dir)


def on(name: str, copy_dir=None) -> bool:
    """True when the named switch is on."""
    return is_on(name, copy_dir)
