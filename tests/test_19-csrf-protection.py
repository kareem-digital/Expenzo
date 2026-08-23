"""
Tests for Step 19: CSRF Protection.

Spec: .claude/specs/19-csrf-protection.md

These tests are written strictly from the spec's stated behavior (every POST
form must carry a valid `csrf_token`, missing/invalid tokens must return 400
with no database side effect, valid tokens must behave exactly as before
this step, and every relevant template must render the hidden
`name="csrf_token"` input) — NOT from reading the CSRFProtect wiring in
app.py or the Jinja templates themselves. They exist to catch implementation
bugs, not to confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).
The shared `app` fixture sets `WTF_CSRF_ENABLED=False` by default so the
pre-existing suite keeps passing unmodified; every test in this file
explicitly overrides that to `True` via
`client.application.config.update(WTF_CSRF_ENABLED=True)` since CSRF
enforcement is exactly what is under test here.

This file seeds a user and an owned expense directly via `db.get_db()`
inserts (matching the direct-insert style already used in conftest and in
tests/test_08-edit-expense.py / tests/test_delete_expense.py) so that the
edit/delete routes have a real row to operate against.
"""

import re

import pytest

import database.db as db


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id


def _enable_csrf(client):
    client.application.config.update(WTF_CSRF_ENABLED=True)


def _extract_csrf_token(body):
    """Extract the csrf_token hidden input's value from rendered HTML."""
    match = re.search(
        r'name="csrf_token"\s+value="([^"]+)"',
        body,
    )
    assert match is not None, "Expected a csrf_token hidden input in the rendered page"
    return match.group(1)


def _get_csrf_token(client, url):
    resp = client.get(url)
    body = resp.get_data(as_text=True)
    return _extract_csrf_token(body)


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


def _fetch_expense_by_id(expense_id):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM expenses WHERE id = ?",
            (expense_id,),
        ).fetchone()
    finally:
        conn.close()


def _fetch_user_by_email(email):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,),
        ).fetchone()
    finally:
        conn.close()


# ------------------------------------------------------------------ #
# Local fixtures                                                      #
# ------------------------------------------------------------------ #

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


# ------------------------------------------------------------------ #
# POST /register — CSRF enforcement                                  #
# ------------------------------------------------------------------ #

class TestRegisterCsrf:
    REGISTER_DATA = {
        "name": "New User",
        "email": "newuser@example.com",
        "password": "newpass123",
        "confirm_password": "newpass123",
    }

    def test_post_missing_token_returns_400(self, client):
        _enable_csrf(client)
        resp = client.post("/register", data=dict(self.REGISTER_DATA))
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_token_does_not_create_user(self, client):
        _enable_csrf(client)
        client.post("/register", data=dict(self.REGISTER_DATA))
        row = _fetch_user_by_email(self.REGISTER_DATA["email"])
        assert row is None, "No user row must be created when csrf_token is missing"

    def test_post_invalid_token_returns_400(self, client):
        _enable_csrf(client)
        data = dict(self.REGISTER_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        resp = client.post("/register", data=data)
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_token_does_not_create_user(self, client):
        _enable_csrf(client)
        data = dict(self.REGISTER_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        client.post("/register", data=data)
        row = _fetch_user_by_email(self.REGISTER_DATA["email"])
        assert row is None, "No user row must be created when csrf_token is invalid"

    def test_post_valid_token_redirects_to_login(self, client):
        _enable_csrf(client)
        token = _get_csrf_token(client, "/register")
        data = dict(self.REGISTER_DATA)
        data["csrf_token"] = token
        resp = client.post("/register", data=data)
        assert resp.status_code == 302, "A valid csrf_token must let registration succeed as before"
        assert "/login" in resp.headers["Location"]

    def test_post_valid_token_creates_user_row(self, client):
        _enable_csrf(client)
        token = _get_csrf_token(client, "/register")
        data = dict(self.REGISTER_DATA)
        data["csrf_token"] = token
        client.post("/register", data=data)
        row = _fetch_user_by_email(self.REGISTER_DATA["email"])
        assert row is not None, "A valid csrf_token must allow the user row to be created"


# ------------------------------------------------------------------ #
# POST /login — CSRF enforcement                                     #
# ------------------------------------------------------------------ #

class TestLoginCsrf:
    def test_post_missing_token_returns_400(self, client, seed_user):
        _enable_csrf(client)
        resp = client.post(
            "/login",
            data={"email": seed_user["email"], "password": seed_user["password"]},
        )
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_token_does_not_authenticate(self, client, seed_user):
        _enable_csrf(client)
        client.post(
            "/login",
            data={"email": seed_user["email"], "password": seed_user["password"]},
        )
        with client.session_transaction() as sess:
            assert "user_id" not in sess, "Session must not be authenticated when csrf_token is missing"

    def test_post_invalid_token_returns_400(self, client, seed_user):
        _enable_csrf(client)
        resp = client.post(
            "/login",
            data={
                "email": seed_user["email"],
                "password": seed_user["password"],
                "csrf_token": "garbage-invalid-token",
            },
        )
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_token_does_not_authenticate(self, client, seed_user):
        _enable_csrf(client)
        client.post(
            "/login",
            data={
                "email": seed_user["email"],
                "password": seed_user["password"],
                "csrf_token": "garbage-invalid-token",
            },
        )
        with client.session_transaction() as sess:
            assert "user_id" not in sess, "Session must not be authenticated when csrf_token is invalid"

    def test_post_valid_token_redirects_to_profile(self, client, seed_user):
        _enable_csrf(client)
        token = _get_csrf_token(client, "/login")
        resp = client.post(
            "/login",
            data={
                "email": seed_user["email"],
                "password": seed_user["password"],
                "csrf_token": token,
            },
        )
        assert resp.status_code == 302, "A valid csrf_token must let login succeed as before"
        assert "/profile" in resp.headers["Location"]

    def test_post_valid_token_authenticates_session(self, client, seed_user):
        _enable_csrf(client)
        token = _get_csrf_token(client, "/login")
        client.post(
            "/login",
            data={
                "email": seed_user["email"],
                "password": seed_user["password"],
                "csrf_token": token,
            },
        )
        with client.session_transaction() as sess:
            assert sess.get("user_id") == seed_user["id"], "A valid csrf_token must allow the session to authenticate"


# ------------------------------------------------------------------ #
# POST /expenses/add — CSRF enforcement                               #
# ------------------------------------------------------------------ #

class TestAddExpenseCsrf:
    EXPENSE_DATA = {
        "amount": "42.00",
        "category": "Food",
        "date": "2026-08-20",
        "description": "CSRF test expense",
    }

    def test_post_missing_token_returns_400(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.post("/expenses/add", data=dict(self.EXPENSE_DATA))
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_token_does_not_create_expense(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        client.post("/expenses/add", data=dict(self.EXPENSE_DATA))
        conn = db.get_db()
        try:
            rows = conn.execute(
                "SELECT * FROM expenses WHERE user_id = ?", (seed_user["id"],)
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 0, "No expense row must be created when csrf_token is missing"

    def test_post_invalid_token_returns_400(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        data = dict(self.EXPENSE_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        resp = client.post("/expenses/add", data=data)
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_token_does_not_create_expense(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        data = dict(self.EXPENSE_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        client.post("/expenses/add", data=data)
        conn = db.get_db()
        try:
            rows = conn.execute(
                "SELECT * FROM expenses WHERE user_id = ?", (seed_user["id"],)
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 0, "No expense row must be created when csrf_token is invalid"

    def test_post_valid_token_redirects_to_profile(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        token = _get_csrf_token(client, "/expenses/add")
        data = dict(self.EXPENSE_DATA)
        data["csrf_token"] = token
        resp = client.post("/expenses/add", data=data)
        assert resp.status_code == 302, "A valid csrf_token must let expense creation succeed as before"
        assert "/profile" in resp.headers["Location"]

    def test_post_valid_token_creates_expense_row(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        token = _get_csrf_token(client, "/expenses/add")
        data = dict(self.EXPENSE_DATA)
        data["csrf_token"] = token
        client.post("/expenses/add", data=data)
        conn = db.get_db()
        try:
            rows = conn.execute(
                "SELECT * FROM expenses WHERE user_id = ?", (seed_user["id"],)
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 1, "A valid csrf_token must allow the expense row to be created"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — CSRF enforcement                         #
# ------------------------------------------------------------------ #

class TestEditExpenseCsrf:
    EDIT_DATA = {
        "amount": "150.00",
        "category": "Transport",
        "date": "2026-08-10",
        "description": "Cab fare",
    }

    def test_post_missing_token_returns_400(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data=dict(self.EDIT_DATA),
        )
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_token_does_not_update_row(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data=dict(self.EDIT_DATA),
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Row must not change when csrf_token is missing"
        assert row["category"] == owned_expense["category"]

    def test_post_invalid_token_returns_400(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        data = dict(self.EDIT_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        resp = client.post(f"/expenses/{owned_expense['id']}/edit", data=data)
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_token_does_not_update_row(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        data = dict(self.EDIT_DATA)
        data["csrf_token"] = "garbage-invalid-token"
        client.post(f"/expenses/{owned_expense['id']}/edit", data=data)
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Row must not change when csrf_token is invalid"
        assert row["category"] == owned_expense["category"]

    def test_post_valid_token_redirects_to_profile(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        token = _get_csrf_token(client, f"/expenses/{owned_expense['id']}/edit")
        data = dict(self.EDIT_DATA)
        data["csrf_token"] = token
        resp = client.post(f"/expenses/{owned_expense['id']}/edit", data=data)
        assert resp.status_code == 302, "A valid csrf_token must let editing succeed as before"
        assert "/profile" in resp.headers["Location"]

    def test_post_valid_token_updates_row_in_db(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        token = _get_csrf_token(client, f"/expenses/{owned_expense['id']}/edit")
        data = dict(self.EDIT_DATA)
        data["csrf_token"] = token
        client.post(f"/expenses/{owned_expense['id']}/edit", data=data)
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == 150.0, "A valid csrf_token must allow the row to be updated"
        assert row["category"] == "Transport"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/delete — CSRF enforcement                       #
# ------------------------------------------------------------------ #

class TestDeleteExpenseCsrf:
    def test_post_missing_token_returns_400(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.post(f"/expenses/{owned_expense['id']}/delete", data={})
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_token_does_not_delete_row(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        client.post(f"/expenses/{owned_expense['id']}/delete", data={})
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is not None, "Row must not be deleted when csrf_token is missing"

    def test_post_invalid_token_returns_400(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.post(
            f"/expenses/{owned_expense['id']}/delete",
            data={"csrf_token": "garbage-invalid-token"},
        )
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_token_does_not_delete_row(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        client.post(
            f"/expenses/{owned_expense['id']}/delete",
            data={"csrf_token": "garbage-invalid-token"},
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is not None, "Row must not be deleted when csrf_token is invalid"

    def test_post_valid_token_redirects_to_profile(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        # The delete form on the profile page is the canonical source of the token.
        token = _get_csrf_token(client, "/profile")
        resp = client.post(
            f"/expenses/{owned_expense['id']}/delete",
            data={"csrf_token": token},
        )
        assert resp.status_code == 302, "A valid csrf_token must let deletion succeed as before"
        assert "/profile" in resp.headers["Location"]

    def test_post_valid_token_removes_row_from_db(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        token = _get_csrf_token(client, "/profile")
        client.post(
            f"/expenses/{owned_expense['id']}/delete",
            data={"csrf_token": token},
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row is None, "A valid csrf_token must allow the row to be deleted"


# ------------------------------------------------------------------ #
# Template tests — hidden csrf_token input present                    #
# ------------------------------------------------------------------ #

class TestCsrfTokenRenderedInTemplates:
    def test_login_page_contains_csrf_token_input(self, client):
        _enable_csrf(client)
        resp = client.get("/login")
        body = resp.get_data(as_text=True)
        assert 'name="csrf_token"' in body, "Expected a hidden csrf_token input on the login page"

    def test_register_page_contains_csrf_token_input(self, client):
        _enable_csrf(client)
        resp = client.get("/register")
        body = resp.get_data(as_text=True)
        assert 'name="csrf_token"' in body, "Expected a hidden csrf_token input on the register page"

    def test_add_expense_page_contains_csrf_token_input(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.get("/expenses/add")
        body = resp.get_data(as_text=True)
        assert 'name="csrf_token"' in body, "Expected a hidden csrf_token input on the add expense page"

    def test_edit_expense_page_contains_csrf_token_input(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert 'name="csrf_token"' in body, "Expected a hidden csrf_token input on the edit expense page"

    def test_profile_page_contains_csrf_token_input(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        _enable_csrf(client)
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        assert 'name="csrf_token"' in body, "Expected a hidden csrf_token input on the profile page's delete form"
