"""
Tests for Step 9: Delete Expense.

Spec: .claude/specs/09-delete-expense.md

These tests are written strictly from the spec's stated behavior (routes,
ownership guards, method restrictions, and the Definition of Done checklist)
— NOT from reading the delete_expense() view or the delete_expense() query
helper in app.py / database/queries.py. They exist to catch implementation
bugs, not to confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).

This file seeds a *second* user directly via `db.get_db()` (matching the
direct-insert style already used in conftest for `seed_user`, and in
tests/test_08-edit-expense.py) so that cross-user ownership guards (404 on
POST for another user's expense) can be tested.
"""

import pytest
from werkzeug.security import generate_password_hash

import database.db as db
from database import queries


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id


def _fetch_expense_by_id(expense_id):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM expenses WHERE id = ?",
            (expense_id,),
        ).fetchone()
    finally:
        conn.close()


def _insert_expense(user_id, amount, category, date, description):
    conn = db.get_db()
    try:
        cursor = conn.execute(
            """
            INSERT INTO expenses (user_id, amount, category, date, description)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, amount, category, date, description),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


# ------------------------------------------------------------------ #
# Local fixtures: two users, each owning at least one expense         #
# ------------------------------------------------------------------ #

@pytest.fixture
def second_user(app):
    """A second, independent user — used to test ownership guards."""
    conn = db.get_db()
    try:
        password_hash = generate_password_hash("otherpass123")
        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Other User", "other@example.com", password_hash),
        )
        conn.commit()
        user_id = cursor.lastrowid
    finally:
        conn.close()

    return {"id": user_id, "email": "other@example.com", "password": "otherpass123"}


@pytest.fixture
def owned_expense(seed_user):
    """A single expense owned by `seed_user`, with known field values."""
    expense_id = _insert_expense(
        seed_user["id"],
        amount=100.00,
        category="Food",
        date="2026-08-01",
        description="Groceries",
    )
    return {
        "id": expense_id,
        "user_id": seed_user["id"],
        "amount": 100.00,
        "category": "Food",
        "date": "2026-08-01",
        "description": "Groceries",
    }


@pytest.fixture
def other_users_expense(second_user):
    """A single expense owned by `second_user` — not the primary `seed_user`."""
    expense_id = _insert_expense(
        second_user["id"],
        amount=250.00,
        category="Bills",
        date="2026-08-05",
        description="Internet bill",
    )
    return {
        "id": expense_id,
        "user_id": second_user["id"],
        "amount": 250.00,
        "category": "Bills",
        "date": "2026-08-05",
        "description": "Internet bill",
    }


# ------------------------------------------------------------------ #
# Unit tests: database.queries.delete_expense                        #
# ------------------------------------------------------------------ #

class TestDeleteExpenseUnit:
    def test_valid_id_correct_user_removes_row(self, owned_expense):
        queries.delete_expense(owned_expense["id"], owned_expense["user_id"])
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is None, "Expected the row to be removed from the DB"

    def test_valid_id_wrong_user_leaves_row_and_raises_no_error(self, owned_expense, second_user):
        try:
            queries.delete_expense(owned_expense["id"], second_user["id"])
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"delete_expense must not raise for a mismatched user_id, got: {exc!r}")

        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is not None, "A user must not be able to delete another user's expense"
        assert row["amount"] == owned_expense["amount"]

    def test_nonexistent_id_does_not_raise(self, seed_user):
        try:
            queries.delete_expense(999999, seed_user["id"])
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"delete_expense must not raise for a non-existent id, got: {exc!r}")


# ------------------------------------------------------------------ #
# POST /expenses/<id>/delete — auth guard                            #
# ------------------------------------------------------------------ #

class TestPostDeleteExpenseAuthGuard:
    def test_post_unauthenticated_redirects_to_login(self, client, owned_expense):
        resp = client.post(f"/expenses/{owned_expense['id']}/delete")
        assert resp.status_code == 302, "Unauthenticated POST must redirect, not process the deletion"
        assert "/login" in resp.headers["Location"]

    def test_post_unauthenticated_does_not_delete_row(self, client, owned_expense):
        client.post(f"/expenses/{owned_expense['id']}/delete")
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is not None, "Unauthenticated POST must not modify the database"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/delete — happy path                             #
# ------------------------------------------------------------------ #

class TestPostDeleteExpenseHappyPath:
    def test_post_own_expense_redirects_to_profile(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(f"/expenses/{owned_expense['id']}/delete")
        assert resp.status_code == 302
        assert "/profile" in resp.headers["Location"]

    def test_post_own_expense_removes_row_from_db(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        client.post(f"/expenses/{owned_expense['id']}/delete")
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is None, "Expected the expense row to no longer exist after deletion"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/delete — ownership / not-found guards           #
# ------------------------------------------------------------------ #

class TestPostDeleteExpenseNotFoundOrNotOwned:
    def test_post_other_users_expense_returns_404(self, client, seed_user, other_users_expense):
        _login(client, seed_user["id"])
        resp = client.post(f"/expenses/{other_users_expense['id']}/delete")
        assert resp.status_code == 404, "A user must not be able to delete another user's expense"

    def test_post_other_users_expense_does_not_delete_row(self, client, seed_user, other_users_expense):
        _login(client, seed_user["id"])
        client.post(f"/expenses/{other_users_expense['id']}/delete")
        row = _fetch_expense_by_id(other_users_expense["id"])
        assert row is not None, "Another user's row must not be deleted"

    def test_post_nonexistent_id_returns_404(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.post("/expenses/999999/delete")
        assert resp.status_code == 404, "Deleting a non-existent expense id must return 404"


# ------------------------------------------------------------------ #
# GET /expenses/<id>/delete — method not allowed                      #
# ------------------------------------------------------------------ #

class TestGetDeleteExpenseMethodNotAllowed:
    def test_get_returns_405(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/delete")
        assert resp.status_code == 405, "GET on the delete route must return 405 Method Not Allowed"

    def test_get_unauthenticated_returns_405(self, client, owned_expense):
        """Method restriction is enforced at the routing layer, before the auth guard."""
        resp = client.get(f"/expenses/{owned_expense['id']}/delete")
        assert resp.status_code == 405


# ------------------------------------------------------------------ #
# Profile page — "Delete" button per transaction row                  #
# ------------------------------------------------------------------ #

class TestProfilePageDeleteButton:
    def test_profile_transaction_row_has_delete_form_to_correct_url(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        expected_action = f"/expenses/{owned_expense['id']}/delete"
        assert expected_action in body, (
            f"Expected a delete form posting to '{expected_action}' in the profile transactions table"
        )

    def test_profile_page_delete_button_text_present(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        assert "Delete" in body, "Expected a 'Delete' button/label in the transactions table"

    def test_profile_page_has_both_edit_and_delete_actions(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        assert "Edit" in body
        assert "Delete" in body

    def test_profile_page_delete_form_uses_post_method(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        expected_action = f"/expenses/{owned_expense['id']}/delete"

        import re
        match = re.search(
            r'<form[^>]*action="' + re.escape(expected_action) + r'"[^>]*>',
            body,
        )
        assert match is not None, "Expected a <form> posting to the delete URL"
        assert re.search(r'method="POST"', match.group(0), re.IGNORECASE), (
            "The delete form must use method=\"POST\""
        )
