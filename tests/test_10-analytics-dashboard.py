"""
Tests for Step 10: Analytics Dashboard.

Spec: .claude/specs/10-analytics-dashboard.md

These tests are written strictly from the spec's stated behavior (the
`get_monthly_totals` / `get_month_over_month` query helper contracts, the
`GET /analytics` auth guard, and the Definition of Done checklist) — NOT
from reading the analytics() view or the query helpers in app.py /
database/queries.py. They exist to catch implementation bugs, not to
confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).

This file seeds a *second* user directly via `db.get_db()` (matching the
direct-insert style already used in conftest for `seed_user`, and in
tests/test_08-edit-expense.py / tests/test_delete_expense.py) so that the
"another user's data must not leak" guard can be tested.

All dates are computed relative to `date.today()` (via a small month-math
helper) rather than hardcoded absolute year-month strings, so the tests
remain correct no matter what day/month they are run on.
"""

from datetime import date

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


def _insert_expense(user_id, amount, category, date_str, description=None):
    conn = db.get_db()
    try:
        cursor = conn.execute(
            """
            INSERT INTO expenses (user_id, amount, category, date, description)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, amount, category, date_str, description),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def _shift_months(base_date, offset):
    """Return a `date` that is `offset` whole calendar months from `base_date`.

    offset=0 -> same month, offset=-1 -> previous month, etc. Day is fixed
    to 1 to avoid end-of-month overflow issues (e.g. Jan 31 - 1 month).
    """
    total_month_index = (base_date.year * 12 + (base_date.month - 1)) + offset
    year = total_month_index // 12
    month = total_month_index % 12 + 1
    return date(year, month, 1)


def _month_str(d):
    return d.strftime("%Y-%m")


def _date_str(d):
    return d.strftime("%Y-%m-%d")


TODAY = date.today()
THIS_MONTH = _shift_months(TODAY, 0)
LAST_MONTH = _shift_months(TODAY, -1)


# ------------------------------------------------------------------ #
# Local fixtures: a second, independent user                         #
# ------------------------------------------------------------------ #

@pytest.fixture
def second_user(app):
    """A second, independent user — used to test cross-user data isolation."""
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


# ------------------------------------------------------------------ #
# Unit tests: database.queries.get_monthly_totals                    #
# ------------------------------------------------------------------ #

class TestGetMonthlyTotalsUnit:
    def test_returns_exactly_six_entries_with_expenses_in_three_months(self, seed_user):
        """3 of the last 6 months have expenses; all 6 must still be present."""
        # Populate months at offsets 0 (this month), -2, -4 with expenses.
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(seed_user["id"], 50.0, "Food", _date_str(_shift_months(TODAY, -2)))
        _insert_expense(seed_user["id"], 75.0, "Bills", _date_str(_shift_months(TODAY, -4)))

        result = queries.get_monthly_totals(seed_user["id"], months=6)

        assert len(result) == 6, "Expected exactly 6 monthly buckets"

        populated = [m for m in result if m["total"] > 0]
        zeroed = [m for m in result if m["total"] == 0]
        assert len(populated) == 3, "Expected exactly 3 months with a non-zero total"
        assert len(zeroed) == 3, "Expected exactly 3 months zero-filled at total == 0"

    def test_ordered_oldest_to_newest(self, seed_user):
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))

        result = queries.get_monthly_totals(seed_user["id"], months=6)
        months_returned = [m["month"] for m in result]
        assert months_returned == sorted(months_returned), (
            "Expected months ordered oldest to newest"
        )
        assert months_returned[-1] == _month_str(THIS_MONTH), (
            "Expected the most recent month to be last in the list"
        )

    def test_specific_month_totals_correct_for_populated_months(self, seed_user):
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(seed_user["id"], 20.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(seed_user["id"], 75.0, "Bills", _date_str(_shift_months(TODAY, -3)))

        result = queries.get_monthly_totals(seed_user["id"], months=6)
        by_month = {m["month"]: m["total"] for m in result}

        assert by_month[_month_str(_shift_months(TODAY, 0))] == pytest.approx(120.0)
        assert by_month[_month_str(_shift_months(TODAY, -3))] == pytest.approx(75.0)

    def test_no_expenses_at_all_returns_six_zeroed_entries(self, seed_user):
        result = queries.get_monthly_totals(seed_user["id"], months=6)

        assert len(result) == 6, "Expected exactly 6 monthly buckets even with no data"
        for m in result:
            assert m["total"] == 0, f"Expected zero total for month {m.get('month')}"

    def test_other_users_expenses_are_not_included(self, seed_user, second_user):
        _insert_expense(second_user["id"], 500.0, "Food", _date_str(_shift_months(TODAY, 0)))

        result = queries.get_monthly_totals(seed_user["id"], months=6)
        total_across_all_months = sum(m["total"] for m in result)

        assert total_across_all_months == 0, (
            "Another user's expenses must not be counted in this user's monthly totals"
        )

    def test_other_users_expenses_do_not_inflate_this_users_month(self, seed_user, second_user):
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(second_user["id"], 500.0, "Food", _date_str(_shift_months(TODAY, 0)))

        result = queries.get_monthly_totals(seed_user["id"], months=6)
        by_month = {m["month"]: m["total"] for m in result}

        assert by_month[_month_str(_shift_months(TODAY, 0))] == pytest.approx(100.0), (
            "Only the logged-in user's own expenses must contribute to their monthly total"
        )

    def test_each_entry_has_month_label_and_total_keys(self, seed_user):
        result = queries.get_monthly_totals(seed_user["id"], months=6)
        for entry in result:
            assert "month" in entry
            assert "label" in entry
            assert "total" in entry


# ------------------------------------------------------------------ #
# Unit tests: database.queries.get_month_over_month                  #
# ------------------------------------------------------------------ #

class TestGetMonthOverMonthUnit:
    def test_expenses_in_both_months_correct_totals_and_percent_change(self, seed_user):
        _insert_expense(seed_user["id"], 150.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(seed_user["id"], 50.0, "Bills", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, -1)))

        result = queries.get_month_over_month(seed_user["id"])

        assert result["this_month"] == pytest.approx(200.0)
        assert result["last_month"] == pytest.approx(100.0)
        assert result["percent_change"] == pytest.approx(100.0), (
            "Expected ((200 - 100) / 100) * 100 == 100.0 percent change"
        )

    def test_last_month_zero_percent_change_is_none(self, seed_user):
        """Only this month has expenses; last month is 0 -> avoid division by zero."""
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))

        result = queries.get_month_over_month(seed_user["id"])

        assert result["this_month"] == pytest.approx(100.0)
        assert result["last_month"] == 0
        assert result["percent_change"] is None, (
            "percent_change must be None when last_month is 0, not raise or return inf"
        )

    def test_no_expenses_at_all(self, seed_user):
        result = queries.get_month_over_month(seed_user["id"])

        assert result["this_month"] == 0
        assert result["last_month"] == 0
        assert result["percent_change"] is None

    def test_other_users_expenses_are_not_included(self, seed_user, second_user):
        _insert_expense(second_user["id"], 999.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(second_user["id"], 999.0, "Food", _date_str(_shift_months(TODAY, -1)))

        result = queries.get_month_over_month(seed_user["id"])

        assert result["this_month"] == 0, "Another user's this-month expenses must not leak in"
        assert result["last_month"] == 0, "Another user's last-month expenses must not leak in"
        assert result["percent_change"] is None


# ------------------------------------------------------------------ #
# GET /analytics — auth guard                                        #
# ------------------------------------------------------------------ #

class TestGetAnalyticsAuthGuard:
    def test_get_unauthenticated_redirects_to_login(self, client):
        resp = client.get("/analytics")
        assert resp.status_code == 302, "Unauthenticated GET must redirect, not render the dashboard"
        assert "/login" in resp.headers["Location"]


# ------------------------------------------------------------------ #
# GET /analytics — authenticated                                     #
# ------------------------------------------------------------------ #

class TestGetAnalyticsAuthenticated:
    def test_get_authenticated_returns_200(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/analytics")
        assert resp.status_code == 200

    def test_get_authenticated_does_not_show_coming_soon(self, client, seed_user):
        _login(client, seed_user["id"])
        resp = client.get("/analytics")
        body = resp.get_data(as_text=True)
        assert "Coming Soon" not in body, "The 'Coming Soon' placeholder must be gone"

    def test_get_authenticated_contains_svg_element(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        resp = client.get("/analytics")
        body = resp.get_data(as_text=True)
        assert "<svg" in body, "Expected an inline <svg> chart on the analytics page"

    def test_get_authenticated_contains_rupee_amount(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        resp = client.get("/analytics")
        body = resp.get_data(as_text=True)
        assert "₹" in body, "Expected a ₹ (INR) amount on the analytics page"

    def test_get_authenticated_no_dollar_or_pound_currency_symbols(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.0, "Food", _date_str(_shift_months(TODAY, 0)))
        resp = client.get("/analytics")
        body = resp.get_data(as_text=True)
        assert "$" not in body, "Currency must never display as $"
        assert "£" not in body, "Currency must never display as £"


# ------------------------------------------------------------------ #
# GET /analytics — cross-user data isolation                         #
# ------------------------------------------------------------------ #

class TestGetAnalyticsCrossUserIsolation:
    def test_other_users_expense_amount_does_not_appear(self, client, seed_user, second_user):
        """Another user's distinctive amount must not be rendered on this user's dashboard."""
        _insert_expense(seed_user["id"], 42.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(second_user["id"], 987654.0, "Bills", _date_str(_shift_months(TODAY, 0)))

        _login(client, seed_user["id"])
        resp = client.get("/analytics")
        body = resp.get_data(as_text=True)

        assert "987654" not in body, (
            "Another user's expense amount must not appear on this user's analytics page"
        )

    def test_month_over_month_reflects_only_logged_in_users_data(self, client, seed_user, second_user):
        _insert_expense(seed_user["id"], 10.0, "Food", _date_str(_shift_months(TODAY, 0)))
        _insert_expense(second_user["id"], 5000.0, "Food", _date_str(_shift_months(TODAY, 0)))

        _login(client, seed_user["id"])
        resp = client.get("/analytics")

        assert resp.status_code == 200

        momentum = queries.get_month_over_month(seed_user["id"])
        assert momentum["this_month"] == pytest.approx(10.0), (
            "The logged-in user's this_month total must not include another user's expenses"
        )
