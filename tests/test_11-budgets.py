"""
Tests for Step 11: Budgets.

Spec: .claude/specs/11-budgets.md

These tests are written strictly from the spec's stated behavior (the
`budgets` table schema, the `get_budgets` / `set_budget` /
`get_current_month_spending_by_category` query contracts, the GET/POST
`/budgets` route behavior, validation rules, redirect targets, and the
Definition of Done checklist) — NOT from reading the budgets() view or the
query helpers in app.py / database/queries.py, nor from reading
templates/budgets.html. They exist to catch implementation bugs, not to
confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).

This file seeds users/expenses/budgets directly via `db.get_db()` inserts
(matching the direct-insert style already used in conftest and in
tests/test_19-csrf-protection.py) so unit tests can exercise the query
helpers against known data, and route tests can assert on real rows.

Per the spec, dates for "current month" vs "prior month" scenarios are
computed relative to `datetime.today()` rather than hardcoded, so these
tests keep passing regardless of when they're run.
"""

import re
from datetime import datetime

import pytest

import database.db as db
from database import queries


EXPENSE_CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]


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


def _insert_user(name, email, password_hash="x"):
    conn = db.get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, password_hash),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def _insert_expense(user_id, amount, category, date, description=None):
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


def _insert_budget_row(user_id, category, monthly_limit):
    """Direct raw insert, bypassing set_budget(), for arranging fixture state."""
    conn = db.get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO budgets (user_id, category, monthly_limit) VALUES (?, ?, ?)",
            (user_id, category, monthly_limit),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def _fetch_budgets_for_user(user_id):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM budgets WHERE user_id = ? ORDER BY id",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()


def _fetch_budget_row(user_id, category):
    conn = db.get_db()
    try:
        return conn.execute(
            "SELECT * FROM budgets WHERE user_id = ? AND category = ?",
            (user_id, category),
        ).fetchone()
    finally:
        conn.close()


def _current_month_date(day=10):
    """A date string in the current calendar month (relative, not hardcoded)."""
    today = datetime.today().date()
    return today.replace(day=day).isoformat()


def _prior_month_date():
    """A date string that is unambiguously in a prior calendar month/year."""
    today = datetime.today().date()
    year = today.year - 1
    month = today.month
    day = min(today.day, 28)
    return f"{year:04d}-{month:02d}-{day:02d}"


# ------------------------------------------------------------------ #
# Unit tests: database.queries.set_budget                            #
# ------------------------------------------------------------------ #

class TestSetBudgetUnit:
    def test_set_budget_new_pair_creates_row(self, seed_user):
        queries.set_budget(seed_user["id"], "Food", 5000.0)

        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is not None, "Expected a new budget row to exist"
        assert row["monthly_limit"] == 5000.0
        assert row["user_id"] == seed_user["id"]
        assert row["category"] == "Food"

    def test_set_budget_called_again_updates_in_place_not_duplicated(self, seed_user):
        queries.set_budget(seed_user["id"], "Food", 5000.0)
        queries.set_budget(seed_user["id"], "Food", 7500.0)

        rows = [
            r for r in _fetch_budgets_for_user(seed_user["id"])
            if r["category"] == "Food"
        ]
        assert len(rows) == 1, "Setting a budget for the same pair again must update, not insert a duplicate"
        assert rows[0]["monthly_limit"] == 7500.0, "The stored limit must reflect the latest call"

    def test_set_budget_does_not_affect_other_categories(self, seed_user):
        queries.set_budget(seed_user["id"], "Food", 5000.0)
        queries.set_budget(seed_user["id"], "Transport", 2000.0)

        rows = _fetch_budgets_for_user(seed_user["id"])
        assert len(rows) == 2, "Setting budgets for two distinct categories should produce two rows"


# ------------------------------------------------------------------ #
# Unit tests: database.queries.get_budgets                           #
# ------------------------------------------------------------------ #

class TestGetBudgetsUnit:
    def test_get_budgets_two_set_returns_dict_with_correct_limits(self, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _insert_budget_row(seed_user["id"], "Transport", 2000.0)

        result = queries.get_budgets(seed_user["id"])

        assert set(result.keys()) == {"Food", "Transport"}, "Expected exactly the two set categories as keys"

    def test_get_budgets_two_set_values_have_correct_limits(self, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _insert_budget_row(seed_user["id"], "Transport", 2000.0)

        result = queries.get_budgets(seed_user["id"])

        food_limit = result["Food"]["monthly_limit"] if isinstance(result["Food"], dict) else result["Food"]
        transport_limit = (
            result["Transport"]["monthly_limit"] if isinstance(result["Transport"], dict) else result["Transport"]
        )
        assert food_limit == 5000.0
        assert transport_limit == 2000.0

    def test_get_budgets_none_set_returns_empty_dict(self, seed_user):
        result = queries.get_budgets(seed_user["id"])
        assert result == {}, "A user with no budgets set must get back an empty dict"

    def test_get_budgets_excludes_another_users_budgets(self, seed_user):
        other_id = _insert_user("Other User", "other@example.com")
        _insert_budget_row(other_id, "Food", 9999.0)

        result = queries.get_budgets(seed_user["id"])

        assert result == {}, "A different user's budgets must never appear in this user's result"

    def test_get_budgets_only_returns_calling_users_rows(self, seed_user):
        other_id = _insert_user("Other User", "other@example.com")
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _insert_budget_row(other_id, "Bills", 3000.0)

        result = queries.get_budgets(seed_user["id"])

        assert "Bills" not in result
        assert "Food" in result


# ------------------------------------------------------------------ #
# Unit tests: database.queries.get_current_month_spending_by_category #
# ------------------------------------------------------------------ #

class TestGetCurrentMonthSpendingByCategoryUnit:
    def test_only_current_month_expenses_counted(self, seed_user):
        _insert_expense(seed_user["id"], 100.0, "Food", _current_month_date(5))
        _insert_expense(seed_user["id"], 50.0, "Transport", _current_month_date(10))
        _insert_expense(seed_user["id"], 999.0, "Food", _prior_month_date())

        result = queries.get_current_month_spending_by_category(seed_user["id"])

        assert result.get("Food") == 100.0, "Only the current-month Food expense should be counted"
        assert result.get("Transport") == 50.0

    def test_prior_month_expense_totals_not_bled_into_current_month(self, seed_user):
        _insert_expense(seed_user["id"], 999.0, "Food", _prior_month_date())

        result = queries.get_current_month_spending_by_category(seed_user["id"])

        assert result.get("Food") is None or result.get("Food") != 999.0, (
            "A prior-month-only expense must not contribute to the current-month total"
        )

    def test_category_with_only_prior_month_expenses_absent_from_result(self, seed_user):
        _insert_expense(seed_user["id"], 999.0, "Health", _prior_month_date())

        result = queries.get_current_month_spending_by_category(seed_user["id"])

        assert "Health" not in result, "A category with no current-month expenses should not be a key"

    def test_excludes_another_users_expenses(self, seed_user):
        other_id = _insert_user("Other User", "other@example.com")
        _insert_expense(other_id, 500.0, "Food", _current_month_date(3))

        result = queries.get_current_month_spending_by_category(seed_user["id"])

        assert result == {}, "Another user's current-month expenses must never appear in this user's result"


# ------------------------------------------------------------------ #
# GET /budgets — auth guard                                          #
# ------------------------------------------------------------------ #

class TestGetBudgetsAuthGuard:
    def test_get_unauthenticated_redirects_to_login(self, client):
        resp = client.get("/budgets")
        assert resp.status_code == 302, "Unauthenticated GET must redirect, not render the page"
        assert "/login" in resp.headers["Location"]


# ------------------------------------------------------------------ #
# GET /budgets — authenticated                                       #
# ------------------------------------------------------------------ #

class TestGetBudgetsAuthenticated:
    def test_get_authenticated_returns_200(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/budgets")
        assert resp.status_code == 200

    @pytest.mark.parametrize("category", EXPENSE_CATEGORIES)
    def test_get_authenticated_lists_each_fixed_category(self, client, seed_user, category):
        _login(client, seed_user["id"])
        resp = client.get("/budgets")
        body = resp.get_data(as_text=True)
        assert category in body, f"Expected category '{category}' to be listed on the budgets page"

    def test_get_authenticated_category_with_budget_shows_limit_and_progress_bar(self, client, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _login(client, seed_user["id"])

        resp = client.get("/budgets")
        body = resp.get_data(as_text=True)

        assert "5,000" in body or "5000" in body, "Expected the set ₹ limit to appear on the page"
        assert "₹" in body, "Amounts must display with the ₹ currency symbol"
        assert "bar-track" in body, "Expected a progress bar track for a category with a set budget"
        assert "bar-fill" in body, "Expected a progress bar fill for a category with a set budget"

    def test_get_authenticated_category_without_budget_shows_no_budget_message(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/budgets")
        body = resp.get_data(as_text=True)

        assert "no budget set" in body.lower(), (
            "Expected a 'No budget set' (or equivalent) message for a category with no budget"
        )

    def test_get_authenticated_no_budgets_at_all_has_no_progress_bar(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/budgets")
        body = resp.get_data(as_text=True)

        assert "bar-fill" not in body, "No category has a budget set, so no progress bar fill should render"


# ------------------------------------------------------------------ #
# POST /budgets — auth guard                                         #
# ------------------------------------------------------------------ #

class TestPostBudgetsAuthGuard:
    def test_post_unauthenticated_redirects_to_login(self, client):
        resp = client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        assert resp.status_code == 302, "Unauthenticated POST must redirect, not process the submission"
        assert "/login" in resp.headers["Location"]

    def test_post_unauthenticated_does_not_insert_row(self, client, seed_user):
        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        rows = _fetch_budgets_for_user(seed_user["id"])
        assert len(rows) == 0, "Unauthenticated POST must not write to the database"


# ------------------------------------------------------------------ #
# POST /budgets — happy path (create)                                #
# ------------------------------------------------------------------ #

class TestPostBudgetsHappyPathCreate:
    def test_post_valid_new_budget_redirects_to_budgets(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        assert resp.status_code == 302
        assert "/budgets" in resp.headers["Location"]

    def test_post_valid_new_budget_creates_row_with_submitted_limit(self, client, seed_user):
        _login(client, seed_user["id"])
        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is not None, "Expected a new budget row to be created"
        assert row["monthly_limit"] == 5000.0


# ------------------------------------------------------------------ #
# POST /budgets — happy path (update existing)                       #
# ------------------------------------------------------------------ #

class TestPostBudgetsHappyPathUpdate:
    def test_post_existing_budget_different_limit_redirects_to_budgets(self, client, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _login(client, seed_user["id"])

        resp = client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "8000"},
        )
        assert resp.status_code == 302
        assert "/budgets" in resp.headers["Location"]

    def test_post_existing_budget_different_limit_updates_row_not_duplicated(self, client, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _login(client, seed_user["id"])

        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "8000"},
        )

        rows = [
            r for r in _fetch_budgets_for_user(seed_user["id"])
            if r["category"] == "Food"
        ]
        assert len(rows) == 1, "Re-submitting a limit for the same category must update, not duplicate"
        assert rows[0]["monthly_limit"] == 8000.0


# ------------------------------------------------------------------ #
# POST /budgets — validation errors                                  #
# ------------------------------------------------------------------ #

class TestPostBudgetsValidation:
    def test_post_invalid_category_does_not_create_row(self, client, seed_user):
        _login(client, seed_user["id"])
        client.post(
            "/budgets",
            data={"category": "NotARealCategory", "monthly_limit": "5000"},
        )
        rows = _fetch_budgets_for_user(seed_user["id"])
        assert len(rows) == 0, "Invalid category must not create a budget row"

    def test_post_invalid_category_redirects_to_budgets(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.post(
            "/budgets",
            data={"category": "NotARealCategory", "monthly_limit": "5000"},
        )
        assert resp.status_code == 302, "Invalid category must redirect back to /budgets"
        assert "/budgets" in resp.headers["Location"]

    def test_post_invalid_category_flash_error_visible_on_redirected_page(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.post(
            "/budgets",
            data={"category": "NotARealCategory", "monthly_limit": "5000"},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert re.search(r"(invalid|error|valid category)", body, re.IGNORECASE), (
            "Expected a flashed error message to be visible after following the redirect"
        )

    def test_post_invalid_category_does_not_update_existing_row(self, client, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _login(client, seed_user["id"])

        client.post(
            "/budgets",
            data={"category": "NotARealCategory", "monthly_limit": "9999"},
        )

        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row["monthly_limit"] == 5000.0, "An invalid category submission must not affect any existing budget"

    @pytest.mark.parametrize("bad_limit", ["abc", "0", "-100", ""])
    def test_post_non_numeric_or_non_positive_limit_does_not_create_row(self, client, seed_user, bad_limit):
        _login(client, seed_user["id"])
        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": bad_limit},
        )
        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is None, f"monthly_limit={bad_limit!r} must not create a budget row"

    @pytest.mark.parametrize("bad_limit", ["abc", "0", "-100", ""])
    def test_post_non_numeric_or_non_positive_limit_redirects_with_flash_error(self, client, seed_user, bad_limit):
        _login(client, seed_user["id"])
        resp = client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": bad_limit},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert re.search(r"(invalid|error|valid|greater than)", body, re.IGNORECASE), (
            f"Expected a flashed error message for monthly_limit={bad_limit!r}"
        )

    def test_post_non_positive_limit_does_not_update_existing_row(self, client, seed_user):
        _insert_budget_row(seed_user["id"], "Food", 5000.0)
        _login(client, seed_user["id"])

        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "-50"},
        )

        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row["monthly_limit"] == 5000.0, "A non-positive limit must not overwrite an existing budget"


# ------------------------------------------------------------------ #
# POST /budgets — CSRF enforcement                                   #
# ------------------------------------------------------------------ #

class TestPostBudgetsCsrf:
    def test_post_missing_csrf_token_returns_400(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)

        resp = client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        assert resp.status_code == 400, "POST with no csrf_token field must return 400"

    def test_post_missing_csrf_token_does_not_create_row(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)

        client.post(
            "/budgets",
            data={"category": "Food", "monthly_limit": "5000"},
        )
        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is None, "No budget row must be created when csrf_token is missing"

    def test_post_invalid_csrf_token_returns_400(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)

        resp = client.post(
            "/budgets",
            data={
                "category": "Food",
                "monthly_limit": "5000",
                "csrf_token": "garbage-invalid-token",
            },
        )
        assert resp.status_code == 400, "POST with an invalid csrf_token must return 400"

    def test_post_invalid_csrf_token_does_not_create_row(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)

        client.post(
            "/budgets",
            data={
                "category": "Food",
                "monthly_limit": "5000",
                "csrf_token": "garbage-invalid-token",
            },
        )
        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is None, "No budget row must be created when csrf_token is invalid"

    def test_post_valid_csrf_token_still_succeeds(self, client, seed_user):
        _login(client, seed_user["id"])
        _enable_csrf(client)

        token = _get_csrf_token(client, "/budgets")
        resp = client.post(
            "/budgets",
            data={
                "category": "Food",
                "monthly_limit": "5000",
                "csrf_token": token,
            },
        )
        assert resp.status_code == 302, "A valid csrf_token must let the submission succeed as before"

        row = _fetch_budget_row(seed_user["id"], "Food")
        assert row is not None, "A valid csrf_token must allow the budget row to be created"
        assert row["monthly_limit"] == 5000.0
