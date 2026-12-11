"""Pictures between two copies (src/gatekeeper/sync.py `exchange_pictures`, docs/pins.md): each laptop keeps its own pasted
picture and the pin on it while apart; a sync carries the files and the records both ways; a file is taken in only when its
bytes hash to its name and are a PNG or JPEG; a bad one is named once and never reaches the other copy; a running `up`'s own
round carries a picture too. Clipboard's people are Jonathan, Matthew and Emma."""

import os

import pytest

from gatekeeper import pictures, pins, sync
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import C, JONATHAN, L
from test_handout_records import sync_all
from test_hooks import CHOICE_MATCH
from test_pins_pictures import jpeg, png, sha
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, query, with_agents, world  # noqa: F401  (fixtures)

MATTHEW, EMMA = "Matthew", "Emma"


def folder_of(root):
    return root / "pictures"


def names_in(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def pinned(root, person, data, agent, words):
    """Store a picture, record it and a pin on it, as the page's routes would."""
    got = pictures.store_bytes(root, data)
    pic = pictures.record_route(root, person, {"hash": got["hash"], "ext": got["ext"], "source": "pasted", "part": CHOICE_MATCH})["picture"]
    pin = pins.record_pin(root, picture=pic, x=0.25, y=0.5, w=0, h=0, words=words, by=person, parts=[CHOICE_MATCH], to=[agent], n=1)
    return got, pic, pin


def test_two_laptops_apart_each_pin_a_picture_and_both_end_with_both(world, ups):
    up_a, up_b = with_agents(world, ups)
    emma, pic_a, pin_a = pinned(world.laptop, EMMA, png(60, 40, shade=1), LAPTOP_AGENT, "move this above the keyboard row")
    matthew, pic_b, pin_b = pinned(world.cloud, MATTHEW, jpeg(300, 200, shade=2), CLOUD_AGENT, "this button is hidden")
    assert names_in(folder_of(world.laptop)) == [f"{emma['hash']}.png"]
    assert names_in(folder_of(world.cloud)) == [f"{matthew['hash']}.jpg"]
    # a bad file in the shared folder: other bytes under a PNG's name, and a GIF under a good name
    shared = world.shared / "pictures"
    shared.mkdir(exist_ok=True)
    forged = f"{sha(b'the real bytes')}.png"
    (shared / forged).write_bytes(png(9, 9, shade=7))
    gif_name = f"{sha(b'GIF89a' + bytes(30))}.png"
    (shared / gif_name).write_bytes(b"GIF89a" + bytes(30))
    sync_all(world, up_a, up_b)
    both = sorted([f"{emma['hash']}.png", f"{matthew['hash']}.jpg"])
    assert names_in(folder_of(world.laptop)) == both and names_in(folder_of(world.cloud)) == both
    for root in (world.laptop, world.cloud):   # the same bytes on both, and each hashes to its name
        for name in both:
            data, kind = pictures.read_file(root, name)
            assert sha(data) == name.split(".")[0]
    assert (folder_of(world.cloud) / f"{emma['hash']}.png").read_bytes() == (folder_of(world.laptop) / f"{emma['hash']}.png").read_bytes()
    assert forged not in names_in(folder_of(world.laptop)) + names_in(folder_of(world.cloud))
    assert gif_name not in names_in(folder_of(world.laptop)) + names_in(folder_of(world.cloud))
    # the shared folder keeps the two good files and still holds the two bad ones, untouched
    assert names_in(shared) == sorted([*both, forged, gif_name])
    # both pins and both pictures are on both copies
    for root in (world.laptop, world.cloud):
        assert {r["i"] for r in query(root, "MATCH (p:Pin) RETURN p.id AS i")} == {pin_a, pin_b}
        rows = query(root, "MATCH (p:Pin)-[:PINNED_ON]->(c:Picture) RETURN p.id AS p, p.by AS by, p.words AS words, c.id AS c, c.hash AS h")
        assert {(r["p"], r["by"], r["c"], r["h"]) for r in rows} == {(pin_a, EMMA, pic_a, emma["hash"]), (pin_b, MATTHEW, pic_b, matthew["hash"])}
        # the file a pin points at is here to read
        for r in rows:
            assert pictures.read_file(root, f"{r['h']}.{'png' if r['h'] == emma['hash'] else 'jpg'}") is not None


def test_a_bad_picture_in_the_shared_folder_is_named_once_and_never_taken_in(world, ups):
    up_a, up_b = with_agents(world, ups)
    shared = world.shared / "pictures"
    shared.mkdir(exist_ok=True)
    forged = f"{sha(b'x')}.png"
    (shared / forged).write_bytes(png(2, 2))
    link_target = world.shared / "elsewhere.png"
    link_target.write_bytes(png(5, 5))
    linked = f"{sha(png(5, 5))}.png"
    os.symlink(link_target, shared / linked)
    (shared / "notes.txt").write_text("not a picture name")
    for up in (up_a, up_b):
        up.stop()
    warnings = []
    state = sync.SlipSharing()
    gk = world.open(world.laptop)
    sync.sync(gk, world.shared, warnings.append, state)
    sync.sync(gk, world.shared, warnings.append, state)   # a second round does not say it again
    gk.close()
    world._open = []
    said = [w for w in warnings if "picture file" in w]
    assert len(said) == 2 and any(forged in w for w in said) and any(linked in w for w in said)
    assert names_in(folder_of(world.laptop)) == []
    assert {r["file"] for r in state.refused_list() if r["in"].startswith("pictures")} == {forged, linked}


def test_a_running_up_carries_a_picture_to_the_other_laptop_in_its_own_round(world, ups):
    for up in with_agents(world, ups):
        up.stop()   # one `up` to a copy: these two sync on their own every 0.3 seconds
    up_a = ups(world.laptop, world.shared, L, every="0.3").ready()
    up_b = ups(world.cloud, world.shared, C, every="0.3").ready()
    got = pictures.store_bytes(world.laptop, png(33, 22, shade=3))
    name = f"{got['hash']}.png"
    wait_for(lambda: (folder_of(world.cloud) / name).is_file(), "the picture reaches the other laptop")
    assert pictures.read_file(world.cloud, name) is not None
    assert (world.shared / "pictures" / name).is_file()
    up_a.stop()
    up_b.stop()
