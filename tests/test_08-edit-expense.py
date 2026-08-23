"""
Tests for Step 8: Edit Expense.

Spec: .claude/specs/08-edit-expense.md

These tests are written strictly from the spec's stated behavior (routes,
ownership guards, validation rules, redirect targets, and the Definition of
Done checklist) — NOT from reading the edit_expense() view or the
get_expense_by_id() / update_expense() query helpers in app.py /
database/queries.py. They exist to catch implementation bugs, not to
confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).

This file seeds a *second* user directly via `db.get_db()` (matching the
direct-insert style already used in conftest for `seed_user`) so that
cross-user ownership guards (404 on GET/POST for another user's expense)
can be tested.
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


def _fetch_expenses_for_user(user_id):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM expenses WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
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


VALID_CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]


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
# Unit tests: database.queries.get_expense_by_id                     #
# ------------------------------------------------------------------ #

class TestGetExpenseByIdUnit:
    def test_valid_id_correct_user_returns_row(self, owned_expense):
        row = queries.get_expense_by_id(owned_expense["id"], owned_expense["user_id"])
        assert row is not None, "Expected a row for a valid id owned by this user"
        assert row["id"] == owned_expense["id"]
        assert row["amount"] == owned_expense["amount"]
        assert row["category"] == owned_expense["category"]
        assert row["date"] == owned_expense["date"]
        assert row["description"] == owned_expense["description"]

    def test_valid_id_wrong_user_returns_none(self, owned_expense, second_user):
        row = queries.get_expense_by_id(owned_expense["id"], second_user["id"])
        assert row is None, "A user must not be able to fetch another user's expense"

    def test_nonexistent_id_returns_none(self, seed_user):
        row = queries.get_expense_by_id(999999, seed_user["id"])
        assert row is None, "A non-existent expense id must return None"


# ------------------------------------------------------------------ #
# Unit tests: database.queries.update_expense                        #
# ------------------------------------------------------------------ #

class TestUpdateExpenseUnit:
    def test_valid_update_changes_db_row(self, owned_expense):
        queries.update_expense(
            owned_expense["id"],
            owned_expense["user_id"],
            amount=99.0,
            category="Transport",
            date="2026-08-02",
            description="Updated desc",
        )

        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == 99.0
        assert row["category"] == "Transport"
        assert row["date"] == "2026-08-02"
        assert row["description"] == "Updated desc"

    def test_wrong_user_id_leaves_row_unchanged(self, owned_expense, second_user):
        queries.update_expense(
            owned_expense["id"],
            second_user["id"],
            amount=99.0,
            category="Transport",
            date="2026-08-02",
            description="Should not apply",
        )

        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Row must not change when user_id doesn't match"
        assert row["category"] == owned_expense["category"]
        assert row["date"] == owned_expense["date"]
        assert row["description"] == owned_expense["description"]

    def test_wrong_user_id_does_not_raise(self, owned_expense, second_user):
        """Spec: 0 rows affected, no exception raised."""
        try:
            queries.update_expense(
                owned_expense["id"],
                second_user["id"],
                amount=1.0,
                category="Other",
                date="2026-01-01",
                description=None,
            )
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"update_expense must not raise for a mismatched user_id, got: {exc!r}")


# ------------------------------------------------------------------ #
# GET /expenses/<id>/edit — auth guard                                #
# ------------------------------------------------------------------ #

class TestGetEditExpenseAuthGuard:
    def test_get_unauthenticated_redirects_to_login(self, client, owned_expense):
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        assert resp.status_code == 302, "Unauthenticated GET must redirect, not render the form"
        assert "/login" in resp.headers["Location"]


# ------------------------------------------------------------------ #
# GET /expenses/<id>/edit — authenticated, own expense                #
# ------------------------------------------------------------------ #

class TestGetEditExpenseOwnExpense:
    def test_get_own_expense_returns_200(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        assert resp.status_code == 200

    def test_get_own_expense_form_prefilled_with_amount(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert "100" in body, "Expected the current amount to be pre-filled in the form"

    def test_get_own_expense_form_prefilled_with_date(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert owned_expense["date"] in body, "Expected the current date to be pre-filled in the form"

    def test_get_own_expense_form_prefilled_with_description(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert owned_expense["description"] in body, "Expected the current description to be pre-filled in the form"

    def test_get_own_expense_category_select_present(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert "<select" in body, "Expected a category <select> element"

    def test_get_own_expense_current_category_is_preselected(self, client, seed_user, owned_expense):
        """The <option> matching the expense's current category must carry `selected`."""
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)

        import re
        match = re.search(
            r'<option[^>]*value="Food"[^>]*>',
            body,
        )
        assert match is not None, "Expected an <option> for the current category 'Food'"
        assert "selected" in match.group(0), "The current category's <option> must be pre-selected"

    @pytest.mark.parametrize("category", VALID_CATEGORIES)
    def test_get_own_expense_category_select_contains_each_fixed_option(self, client, seed_user, owned_expense, category):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{owned_expense['id']}/edit")
        body = resp.get_data(as_text=True)
        assert category in body, f"Expected category option '{category}' in the form"


# ------------------------------------------------------------------ #
# GET /expenses/<id>/edit — ownership / not-found guards              #
# ------------------------------------------------------------------ #

class TestGetEditExpenseNotFoundOrNotOwned:
    def test_get_other_users_expense_returns_404(self, client, seed_user, other_users_expense):
        _login(client, seed_user["id"])
        resp = client.get(f"/expenses/{other_users_expense['id']}/edit")
        assert resp.status_code == 404, "A user must not be able to view another user's edit form"

    def test_get_nonexistent_id_returns_404(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/expenses/999999/edit")
        assert resp.status_code == 404, "A non-existent expense id must return 404"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — auth guard                               #
# ------------------------------------------------------------------ #

class TestPostEditExpenseAuthGuard:
    def test_post_unauthenticated_redirects_to_login(self, client, owned_expense):
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab",
            },
        )
        assert resp.status_code == 302, "Unauthenticated POST must redirect, not process the submission"
        assert "/login" in resp.headers["Location"]

    def test_post_unauthenticated_does_not_change_row(self, client, owned_expense):
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab",
            },
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Unauthenticated POST must not modify the database"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — happy path                               #
# ------------------------------------------------------------------ #

class TestPostEditExpenseHappyPath:
    def test_post_valid_data_redirects_to_profile(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab fare",
            },
        )
        assert resp.status_code == 302
        assert "/profile" in resp.headers["Location"]

    def test_post_valid_data_updates_row_in_db(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab fare",
            },
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == 150.0
        assert row["category"] == "Transport"
        assert row["date"] == "2026-08-10"
        assert row["description"] == "Cab fare"

    def test_post_valid_data_does_not_create_new_row(self, client, seed_user, owned_expense):
        """Editing must update in place, not insert an additional row."""
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab fare",
            },
        )
        rows = _fetch_expenses_for_user(seed_user["id"])
        assert len(rows) == 1, "Expected exactly one row for this user after editing"

    def test_post_valid_data_does_not_rerender_form(self, client, seed_user, owned_expense):
        """On success the spec says: redirect to profile, do NOT render the form again."""
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Transport",
                "date": "2026-08-10",
                "description": "Cab fare",
            },
        )
        assert resp.status_code == 302, "Successful submission must redirect (not return 200 with the form)"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — ownership / not-found guards             #
# ------------------------------------------------------------------ #

class TestPostEditExpenseNotFoundOrNotOwned:
    def test_post_other_users_expense_returns_404(self, client, seed_user, other_users_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{other_users_expense['id']}/edit",
            data={
                "amount": "1.0",
                "category": "Other",
                "date": "2026-01-01",
                "description": "hijack attempt",
            },
        )
        assert resp.status_code == 404, "A user must not be able to edit another user's expense"

    def test_post_other_users_expense_does_not_change_row(self, client, seed_user, other_users_expense):
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{other_users_expense['id']}/edit",
            data={
                "amount": "1.0",
                "category": "Other",
                "date": "2026-01-01",
                "description": "hijack attempt",
            },
        )
        row = _fetch_expense_by_id(other_users_expense["id"])
        assert row["amount"] == other_users_expense["amount"], "Another user's row must not be modified"
        assert row["category"] == other_users_expense["category"]
        assert row["date"] == other_users_expense["date"]
        assert row["description"] == other_users_expense["description"]

    def test_post_nonexistent_id_returns_404(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.post(
            "/expenses/999999/edit",
            data={
                "amount": "1.0",
                "category": "Other",
                "date": "2026-01-01",
                "description": "n/a",
            },
        )
        assert resp.status_code == 404, "Editing a non-existent expense id must return 404"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — validation errors                        #
# ------------------------------------------------------------------ #

class TestPostEditExpenseValidation:
    def test_post_missing_amount_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "",
                "category": "Food",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Missing amount must re-render the form, not redirect"
        body = resp.get_data(as_text=True)
        assert "<form" in body

    def test_post_missing_amount_does_not_change_row(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "",
                "category": "Food",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Invalid submission must not alter the row"

    def test_post_zero_amount_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "0",
                "category": "Food",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Zero amount must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Zero amount must not be persisted"

    def test_post_negative_amount_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "-10",
                "category": "Food",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Negative amount must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Negative amount must not be persisted"

    def test_post_non_numeric_amount_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "abc",
                "category": "Food",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Non-numeric amount must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["amount"] == owned_expense["amount"], "Non-numeric amount must not be persisted"

    def test_post_invalid_category_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "NotARealCategory",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Invalid category must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["category"] == owned_expense["category"], "Invalid category must not be persisted"

    def test_post_missing_category_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "",
                "date": "2026-08-01",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Missing category must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["category"] == owned_expense["category"]

    def test_post_invalid_date_string_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "not-a-date",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Invalid date must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["date"] == owned_expense["date"], "Invalid date must not be persisted"

    def test_post_missing_date_rerenders_form_with_error(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "",
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, "Missing date must re-render the form, not redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["date"] == owned_expense["date"]

    @pytest.mark.parametrize("bad_date", [
        "2026/08/10",
        "10-08-2026",
        "2026-13-40",
        "banana",
        "<script>alert(1)</script>",
        "' OR '1'='1",
    ])
    def test_post_various_malformed_or_malicious_dates_do_not_crash_or_update(self, client, seed_user, owned_expense, bad_date):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": bad_date,
                "description": "Groceries",
            },
        )
        assert resp.status_code == 200, f"Malformed date {bad_date!r} must not crash the app or redirect"
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["date"] == owned_expense["date"], f"Malformed date {bad_date!r} must not result in an updated row"

    def test_post_validation_error_repopulates_submitted_values(self, client, seed_user, owned_expense):
        """Spec: on validation error, re-render form with error message and SUBMITTED (not original) values pre-filled."""
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "0",
                "category": "Food",
                "date": "2026-08-01",
                "description": "New description entered by user",
            },
        )
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert "New description entered by user" in body, "Submitted description should be retained in the re-rendered form"
        assert "2026-08-01" in body, "Submitted date should be retained in the re-rendered form"


# ------------------------------------------------------------------ #
# POST /expenses/<id>/edit — optional description                    #
# ------------------------------------------------------------------ #

class TestPostEditExpenseOptionalDescription:
    def test_post_no_description_redirects_to_profile(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "2026-08-01",
                "description": "",
            },
        )
        assert resp.status_code == 302
        assert "/profile" in resp.headers["Location"]

    def test_post_no_description_row_updated_with_null_description(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "2026-08-01",
                "description": "",
            },
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["description"] is None, "Blank description must be stored as NULL, not empty string"

    def test_post_whitespace_only_description_stored_as_null(self, client, seed_user, owned_expense):
        """Spec: description is stripped of whitespace before storing; blank -> None."""
        _login(client, seed_user["id"])
        client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "2026-08-01",
                "description": "   ",
            },
        )
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["description"] is None, "Whitespace-only description must be stripped and stored as NULL"

    def test_post_description_omitted_entirely_still_succeeds(self, client, seed_user, owned_expense):
        """description field is optional; omitting it entirely from the POST body should not error."""
        _login(client, seed_user["id"])
        resp = client.post(
            f"/expenses/{owned_expense['id']}/edit",
            data={
                "amount": "150.0",
                "category": "Food",
                "date": "2026-08-01",
            },
        )
        assert resp.status_code == 302
        row = _fetch_expense_by_id(owned_expense["id"])
        assert row["description"] is None


# ------------------------------------------------------------------ #
# Profile page — "Edit" link per transaction row                     #
# ------------------------------------------------------------------ #

class TestProfilePageEditLink:
    def test_profile_transaction_row_has_edit_link_to_correct_url(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        expected_href = f"/expenses/{owned_expense['id']}/edit"
        assert expected_href in body, (
            f"Expected an Edit link pointing to '{expected_href}' in the profile transactions table"
        )

    def test_profile_page_has_actions_column_header(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        assert "Actions" in body, "Expected an 'Actions' column header in the transactions table"

    def test_profile_page_edit_link_text_present(self, client, seed_user, owned_expense):
        _login(client, seed_user["id"])
        resp = client.get("/profile")
        body = resp.get_data(as_text=True)
        assert "Edit" in body, "Expected an 'Edit' link/label in the transactions table"
