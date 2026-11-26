from gatekeeper.demo_seed import seed, seed_actions


def test_seed_counts_and_creators(store):
    seed(store)
    snap = store.snapshot()
    assert len(snap["items"]) == 9
    assert len(snap["links"]) == 6
    by = {i["id"]: i for i in snap["items"]}
    assert by["task-12"]["fields"]["created_by"] == "cloud-helper"
    assert by["task-7"]["fields"]["created_by"] == "laptop-helper"
    assert by["decision-email-login"]["fields"]["title"] == "Use email login"
    assert by["area-db-migrations"]["fields"]["path"] == "db/migrations/"
    assert ["task-12", "TOUCHES", "area-auth"] in snap["links"]
    assert ["rule-login-change-needs-test", "APPLIES_TO", "area-auth"] in snap["links"]


def test_two_seeds_identical(make_store):
    a, b = make_store(), make_store()
    seed(a)
    seed(b)
    assert a.snapshot() == b.snapshot()


def test_seed_actions_is_stable_list():
    assert seed_actions() == seed_actions()
    assert len(seed_actions()) == 15
