"""Records from a newer release wait on a laptop that has not caught up, and are taken in once it has (docs/sync.md, "A
copy that is behind"). The newer release's kinds reach a laptop as the owner's signed kinds upgrade; a record written
under it names that upgrade in its signed `seen`, so a laptop without the upgrade holds the record (it is not refused, not
lost) and takes it after it has the upgrade, also across the restart the update makes."""

import json

from gatekeeper.copy import Copy
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.sync import export_records

from test_kinds_upgrade import install_v2, remark, trio, upgrade  # noqa: F401  (trio is a fixture)


def test_a_record_from_the_newer_release_waits_and_is_taken_after_the_laptop_catches_up(trio):  # noqa: F811
    # the owner's laptop moved to the newer release: its kinds upgrade is record 1; the cloud copy caught up and wrote
    upgrade(trio)
    export_records(trio.gk["laptop"], trio.shared)
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["received"]
    install_v2(trio, ["cloud"])
    assert remark(trio, "cloud").outcome == "accepted"
    export_records(trio.gk["cloud"], trio.shared)

    # the phone has not caught up: the record is held, with what it waits for named, and the phone's graph is unchanged
    told = trio.pull("phone", ["cloud"])
    assert [t.outcome for t in told] == ["waiting"] and told[0].waiting_for == (("laptop", 1),)
    assert "Remark" not in Copy.open(trio.dirs["phone"]).kinds.fields
    assert "remark-cloud-r1" not in json.dumps(trio.gk["phone"].snapshot())

    # the phone's app is updated: it is stopped and opened again, then asks again; still held, still not refused
    trio.gk["phone"].close()
    trio.gk["phone"] = Gatekeeper.open(trio.dirs["phone"], lock_attempts=2, lock_wait=0.05)
    assert [t.outcome for t in trio.pull("phone", ["cloud"])] == ["waiting"]
    assert "Refusal" not in json.dumps(trio.gk["phone"].snapshot())

    # it takes the owner's upgrade, then the slip that allows the new kind, and the waiting record is taken in
    assert [t.outcome for t in trio.pull("phone", ["laptop"])] == ["received"]
    install_v2(trio, ["phone"])
    assert [t.outcome for t in trio.pull("phone", ["cloud"])] == ["received"]
    assert "remark-cloud-r1" in json.dumps(trio.gk["phone"].snapshot())
