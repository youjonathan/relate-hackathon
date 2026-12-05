"""Makes the home a hidden sign-in self-test needs: `make-home.py HOME_FOLDER` (a new, temporary folder; never a real home).

Under HOME_FOLDER/.local/share/<PRODUCT_NAME>/team-1/ it writes `start.json` (a project, the person "ann" and a port),
`owner.pub` and `copy/` (a team copy with no slips), which is what `gatekeeper.desktop homes` and `people` read.
Run it with the repo's python:  .venv/bin/python desktop/test/standin/make-home.py "$T/home"
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from gatekeeper import copy as copy_mod, keys  # noqa: E402
from gatekeeper.name import PRODUCT_NAME  # noqa: E402

home = Path(sys.argv[1])
team = home / ".local" / "share" / PRODUCT_NAME / "team-1"
team.mkdir(parents=True)
_, public = keys.generate_keypair()
keys.save_public_key(public, team / "owner.pub")
copy_mod.init_copy(team / "copy", "laptop", team / "owner.pub", ROOT / "kinds" / "team.toml")
(team / "start.json").write_text(json.dumps({"project": str(home / "team-project"), "person": "ann", "port": 8771}))
print(f"made {team}")
