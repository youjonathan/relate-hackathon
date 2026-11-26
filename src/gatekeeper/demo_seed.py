"""The made-up web shop's starting project memory (demo data shown on camera)."""

from .actions import Action, AddItem, AddLink
from .store import Store

L, C = "laptop-helper", "cloud-helper"


def seed_actions() -> list[tuple[str, Action]]:
    return [
        (L, AddItem("Decision", "decision-email-login", {
            "title": "Use email login",
            "text": "Users sign in with an email link; no passwords.",
            "status": "active"})),
        (L, AddItem("Decision", "decision-prices-in-cents", {
            "title": "Store prices in cents",
            "text": "Every price is a whole number of cents.",
            "status": "active"})),
        (L, AddItem("Rule", "rule-no-hand-edit-db-setup", {
            "title": "Never hand-edit the database setup files",
            "text": "Change db/migrations/ only through the migration tool."})),
        (L, AddItem("Rule", "rule-login-change-needs-test", {
            "title": "Every login change needs a test",
            "text": "No change under src/auth/ merges without a test."})),
        (L, AddItem("CodeArea", "area-auth", {
            "path": "src/auth/", "summary": "Sign-in and accounts"})),
        (L, AddItem("CodeArea", "area-cart", {
            "path": "src/cart/", "summary": "Shopping cart and prices"})),
        (L, AddItem("CodeArea", "area-db-migrations", {
            "path": "db/migrations/", "summary": "Database setup files"})),
        (L, AddItem("Task", "task-7", {
            "title": "Add rate limiting to login", "status": "todo"})),
        (C, AddItem("Task", "task-12", {
            "title": "Add password reset email", "status": "todo"})),
        (L, AddLink("APPLIES_TO", "decision-email-login", "area-auth")),
        (L, AddLink("APPLIES_TO", "decision-prices-in-cents", "area-cart")),
        (L, AddLink("APPLIES_TO", "rule-no-hand-edit-db-setup", "area-db-migrations")),
        (L, AddLink("APPLIES_TO", "rule-login-change-needs-test", "area-auth")),
        (L, AddLink("TOUCHES", "task-7", "area-auth")),
        (C, AddLink("TOUCHES", "task-12", "area-auth")),
    ]


def seed(store: Store) -> None:
    for helper, action in seed_actions():
        result = store.apply(action, helper)
        if result.outcome != "applied":
            raise RuntimeError(f"seed step {action} failed: {result.outcome}: {result.detail}")
