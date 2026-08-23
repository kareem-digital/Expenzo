"""
Tests for Step 13: CSV Export.

Spec: .claude/specs/13-csv-export.md

These tests are written strictly from the spec's stated behavior (the
`get_all_transactions` query contract, the `GET /expenses/export` route's
auth guard, date-scoping, CSV shape/headers/content-type/Content-Disposition,
and the "Export CSV" link on the profile page) — NOT from reading the
export_expenses() view or get_all_transactions() in app.py /
database/queries.py, nor from reading templates/profile.html. They exist to
catch implementation bugs, not to confirm current behavior.

Fixtures `app`, `client`, and `seed_user` are provided by tests/conftest.py
and follow the project's existing DB-isolation pattern (swap
`database.db.DB_PATH` to a temp sqlite file per test, `init_db()` on it).

This file seeds users/expenses directly via `db.get_db()` inserts (matching
the direct-insert style already used in conftest and in
tests/test_11-budgets.py / tests/test_19-csrf-protection.py) so unit tests
can exercise the query helper against known data, and route tests can assert
on the real CSV body.
"""

import csv
import io

import pytest

import database.db as db
from database import queries


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def _login(client, user_id):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id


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


def _insert_expenses(user_id, rows):
    """rows: list of (amount, category, date, description)"""
    conn = db.get_db()
    try:
        conn.executemany(
            """
            INSERT INTO expenses (user_id, amount, category, date, description)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(user_id, amount, category, date, description) for amount, category, date, description in rows],
        )
        conn.commit()
    finally:
        conn.close()


def _parse_csv_rows(body):
    """Parse a raw CSV response body into a list of rows (list of lists)."""
    reader = csv.reader(io.StringIO(body))
    return list(reader)


# ------------------------------------------------------------------ #
# Unit tests: database.queries.get_all_transactions                  #
# ------------------------------------------------------------------ #

class TestGetAllTransactionsUnit:
    def test_more_than_ten_expenses_returns_all_not_capped(self, seed_user):
        rows = [
            (10.00 + i, "Food", f"2026-01-{i + 1:02d}", f"expense_{i}")
            for i in range(15)
        ]
        _insert_expenses(seed_user["id"], rows)

        result = queries.get_all_transactions(seed_user["id"])

        assert len(result) == 15, "get_all_transactions must not be capped at 10 rows like get_recent_transactions"

    def test_date_range_filters_only_in_range_expenses(self, seed_user):
        _insert_expenses(seed_user["id"], [
            (100.00, "Food", "2026-03-10", "inside_range"),
            (200.00, "Bills", "2026-03-20", "inside_range_2"),
            (312.34, "Transport", "2026-01-05", "outside_before"),
            (498.76, "Shopping", "2026-05-01", "outside_after"),
        ])

        result = queries.get_all_transactions(seed_user["id"], date_from="2026-03-01", date_to="2026-03-31")

        amounts = {row["amount"] for row in result}
        assert amounts == {100.00, 200.00}, "Only expenses within date_from/date_to (inclusive) should be returned"

    def test_date_range_boundaries_are_inclusive(self, seed_user):
        _insert_expenses(seed_user["id"], [
            (11.11, "Food", "2026-04-01", "on_lower_bound"),
            (22.22, "Food", "2026-04-30", "on_upper_bound"),
            (33.33, "Food", "2026-03-31", "one_day_before"),
            (44.44, "Food", "2026-05-01", "one_day_after"),
        ])

        result = queries.get_all_transactions(seed_user["id"], date_from="2026-04-01", date_to="2026-04-30")

        amounts = {row["amount"] for row in result}
        assert amounts == {11.11, 22.22}, "date_from/date_to bounds must be inclusive on both ends"

    def test_excludes_another_users_expenses(self, seed_user):
        other_id = _insert_user("Other User", "other@example.com")
        _insert_expense(seed_user["id"], 50.00, "Food", "2026-01-01", "mine")
        _insert_expense(other_id, 999.00, "Food", "2026-01-01", "not_mine")

        result = queries.get_all_transactions(seed_user["id"])

        descriptions = {row["description"] for row in result}
        assert descriptions == {"mine"}, "Another user's expenses must never appear in this user's result"

    def test_no_expenses_returns_empty_list(self, seed_user):
        result = queries.get_all_transactions(seed_user["id"])
        assert result == [], "A user with no expenses must get back an empty list"


# ------------------------------------------------------------------ #
# GET /expenses/export — auth guard                                  #
# ------------------------------------------------------------------ #

class TestExportAuthGuard:
    def test_unauthenticated_redirects_to_login(self, client):
        resp = client.get("/expenses/export")
        assert resp.status_code == 302, "Unauthenticated GET must redirect, not stream the CSV"
        assert "/login" in resp.headers["Location"]

    def test_unauthenticated_with_date_params_still_redirects_to_login(self, client):
        resp = client.get("/expenses/export?date_from=2026-01-01&date_to=2026-01-31")
        assert resp.status_code == 302, "Date query params must not bypass the auth guard"
        assert "/login" in resp.headers["Location"]


# ------------------------------------------------------------------ #
# GET /expenses/export — authenticated, no filter                    #
# ------------------------------------------------------------------ #

class TestExportAuthenticatedNoFilter:
    def test_returns_200(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.00, "Food", "2026-01-01", "Groceries")

        resp = client.get("/expenses/export")
        assert resp.status_code == 200

    def test_content_type_is_text_csv(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.00, "Food", "2026-01-01", "Groceries")

        resp = client.get("/expenses/export")
        assert resp.content_type.startswith("text/csv"), (
            f"Expected Content-Type to start with text/csv, got {resp.content_type!r}"
        )

    def test_content_disposition_is_attachment_with_expected_filename(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.00, "Food", "2026-01-01", "Groceries")

        resp = client.get("/expenses/export")
        disposition = resp.headers.get("Content-Disposition", "")
        assert "attachment" in disposition, f"Expected an attachment disposition, got {disposition!r}"
        assert 'filename="expenses.csv"' in disposition, f"Expected filename=\"expenses.csv\", got {disposition!r}"

    def test_first_line_is_the_expected_header_row(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 100.00, "Food", "2026-01-01", "Groceries")

        resp = client.get("/expenses/export")
        body = resp.get_data(as_text=True)
        first_line = body.splitlines()[0]
        assert first_line == "Date,Description,Category,Amount", (
            f"Expected exact header row 'Date,Description,Category,Amount', got {first_line!r}"
        )

    def test_body_contains_one_data_row_per_expense(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expenses(seed_user["id"], [
            (100.00, "Food", "2026-01-01", "Groceries"),
            (50.00, "Food", "2026-01-05", "Snacks"),
            (200.00, "Bills", "2026-01-10", "Electricity"),
        ])

        resp = client.get("/expenses/export")
        body = resp.get_data(as_text=True)
        rows = _parse_csv_rows(body)

        header, data_rows = rows[0], rows[1:]
        assert header == ["Date", "Description", "Category", "Amount"]
        assert len(data_rows) == 3, "Expected exactly one CSV data row per expense the user owns"

    def test_amount_column_has_no_currency_symbol_and_two_decimal_places(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 1234.5, "Food", "2026-01-01", "Groceries")

        resp = client.get("/expenses/export")
        body = resp.get_data(as_text=True)

        assert "₹" not in body, "CSV Amount column must not contain the ₹ currency symbol"
        rows = _parse_csv_rows(body)
        amount_cell = rows[1][3]
        assert amount_cell == "1234.50", f"Expected plain two-decimal amount '1234.50', got {amount_cell!r}"

    def test_null_description_written_as_empty_string(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 75.00, "Food", "2026-01-01", None)

        resp = client.get("/expenses/export")
        body = resp.get_data(as_text=True)
        rows = _parse_csv_rows(body)

        data_row = rows[1]
        assert data_row[1] == "", "A None description must be written as an empty string in the CSV"


# ------------------------------------------------------------------ #
# GET /expenses/export — authenticated, with date filter             #
# ------------------------------------------------------------------ #

class TestExportAuthenticatedWithFilter:
    def test_only_in_range_expenses_appear_in_csv(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expenses(seed_user["id"], [
            (100.00, "Food", "2026-03-10", "inside_range"),
            (200.00, "Bills", "2026-03-20", "inside_range_2"),
            (312.34, "Transport", "2026-01-05", "outside_before"),
            (498.76, "Shopping", "2026-05-01", "outside_after"),
        ])

        resp = client.get("/expenses/export?date_from=2026-03-01&date_to=2026-03-31")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)

        assert "100.00" in body
        assert "200.00" in body
        assert "312.34" not in body, "Expense before the range must not appear in the exported CSV"
        assert "498.76" not in body, "Expense after the range must not appear in the exported CSV"

    def test_filtered_export_row_count_matches_in_range_expenses_only(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expenses(seed_user["id"], [
            (10.00, "Food", "2026-06-15", "in_range"),
            (20.00, "Food", "2026-06-16", "in_range_2"),
            (30.00, "Transport", "2026-07-15", "after_range"),
        ])

        resp = client.get("/expenses/export?date_from=2026-06-01&date_to=2026-06-30")
        body = resp.get_data(as_text=True)
        rows = _parse_csv_rows(body)

        assert len(rows) - 1 == 2, "Expected exactly the two in-range expenses as data rows"

    def test_malformed_date_param_does_not_crash_and_falls_back_to_unfiltered(self, client, seed_user):
        _login(client, seed_user["id"])
        _insert_expense(seed_user["id"], 65.00, "Food", "2026-02-01", "fixture_tx")

        resp = client.get("/expenses/export?date_from=not-a-date&date_to=2026-02-28")

        assert resp.status_code == 200, "Malformed date must not produce a server error"
        body = resp.get_data(as_text=True)
        assert "65.00" in body, "Should silently fall back to the unfiltered (all-time) export"


# ------------------------------------------------------------------ #
# GET /expenses/export — authenticated, zero expenses                #
# ------------------------------------------------------------------ #

class TestExportAuthenticatedNoExpenses:
    def test_returns_200_with_only_header_row(self, client, seed_user):
        _login(client, seed_user["id"])

        resp = client.get("/expenses/export")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        rows = _parse_csv_rows(body)

        assert len(rows) == 1, "A user with zero expenses should get back only the header row"
        assert rows[0] == ["Date", "Description", "Category", "Amount"]


# ------------------------------------------------------------------ #
# GET /expenses/export — cross-user isolation                        #
# ------------------------------------------------------------------ #

class TestExportCrossUserIsolation:
    def test_other_users_expenses_never_appear_in_response(self, client, seed_user):
        other_id = _insert_user("Other User", "other@example.com")
        _insert_expense(seed_user["id"], 50.00, "Food", "2026-01-01", "mine")
        _insert_expense(other_id, 999.99, "Bills", "2026-01-01", "not_mine_at_all")

        _login(client, seed_user["id"])
        resp = client.get("/expenses/export")
        body = resp.get_data(as_text=True)

        assert "999.99" not in body, "Another user's expense amount must never appear in the CSV"
        assert "not_mine_at_all" not in body, "Another user's expense description must never appear in the CSV"
        assert "50.00" in body, "The logged-in user's own expense should still be present"


# ------------------------------------------------------------------ #
# Template test: profile page "Export CSV" link                      #
# ------------------------------------------------------------------ #

class TestProfileExportLink:
    def test_profile_page_contains_export_csv_link_targeting_export_route(self, client, seed_user):
        _login(client, seed_user["id"])

        resp = client.get("/profile")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)

        assert "Export CSV" in body, "Expected an 'Export CSV' link/button on the profile page"
        assert "/expenses/export" in body, "Expected the Export CSV link's href to target /expenses/export"
