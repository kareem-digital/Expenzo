# Spec: CSV Export

## Overview
Step 13 lets a logged-in user download their expenses as a CSV file
straight from the profile page. An "Export CSV" button sits next to the
existing date filter bar and respects whatever date range is currently
active (a preset or a custom range) — exporting "All Time" when no filter
is applied. This reuses the same date-filter query pattern already
established for the profile summary/transactions/category breakdown, but
needs a new, unlimited query (the existing `get_recent_transactions` is
capped at `limit=10` for the on-page table, which is too small for a full
export).

## Depends on
- Step 1: Database setup (`users`, `expenses` tables exist)
- Step 3: Login / Logout (`session["user_id"]` is set and enforced)
- Step 6: Date Filter Profile (establishes `date_from`/`date_to` parsing,
  presets, and the filter bar UI this step's button lives in)

## Routes
- `GET /expenses/export` — streams a CSV file of the current user's
  expenses, optionally scoped by `date_from`/`date_to` query params — logged-in only

## Database changes
No database changes.

## Templates
- **Modify**: `templates/profile.html`
  - Add an "Export CSV" link/button inside `.profile-filter-bar`, pointing
    to `url_for('export_expenses', date_from=date_from, date_to=date_to)`
    so the export always carries forward whatever filter is currently
    active (Jinja/`url_for` naturally omits the query params entirely when
    `date_from`/`date_to` are `None`, giving an all-time export)

## Files to change
- `database/queries.py`
  - Add `get_all_transactions(user_id, date_from=None, date_to=None)` —
    same shape and date-scoping (`WHERE user_id = ? [AND date BETWEEN ? AND ?]`,
    `ORDER BY date DESC, id DESC`) as `get_recent_transactions`, but with
    **no `LIMIT` clause** — returns every matching row as a list of dicts
    (`id`, `date`, `description`, `category`, `amount`)
- `app.py`
  - Add `import csv` and `import io` at the top
  - Add `GET /expenses/export` route (`export_expenses`):
    - Redirect to `/login` if not authenticated (same pattern as every
      other protected route)
    - Parse and validate `date_from`/`date_to` from query params using the
      existing `_parse_date` helper (same invalid-date-format handling as
      `profile()`: an invalid/malformed date is treated as absent rather
      than erroring)
    - Call `profile_queries.get_all_transactions(user_id, date_from, date_to)`
    - Build CSV content in memory with the standard library `csv` module
      (`csv.writer` over an `io.StringIO` buffer) — header row
      `Date, Description, Category, Amount`, one row per expense
      (`description` written as `""` when `None`; `amount` formatted with
      two decimal places, no currency symbol, so the raw CSV number stays
      machine-readable)
    - Return the buffer's contents as a Flask `Response` with
      `mimetype="text/csv"` and a
      `Content-Disposition: attachment; filename="expenses.csv"` header
  - Add the "Export CSV" button in `profile.html` (see Templates)

## Files to create
No new files.

## New dependencies
No new dependencies — `csv` and `io` are Python standard library.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- `get_all_transactions` must scope every query to `WHERE user_id = ?` — a
  user must never be able to export another user's expenses
- Unauthenticated access to `GET /expenses/export` must redirect to `/login`
- `GET /expenses/export` is a plain link (no state change), so it is
  intentionally **not** a CSRF-protected form — GETs are exempt under
  `Flask-WTF`'s default CSRF policy already in place from Step 19
- Reuse the existing `_parse_date` helper for query-param validation —
  don't duplicate date-parsing logic
- Use CSS variables — never hardcode hex values (only relevant to the new
  button's styling — reuse existing `.btn-primary`/`.btn-ghost` classes,
  do not invent new colors)
- All templates extend `base.html` (unchanged — this step only adds a
  button to the existing profile page, no new pages)
- Currency must always be ₹ in the UI, but the CSV's `Amount` column must
  be a plain decimal number (no ₹ symbol and no thousands separator) so
  spreadsheet software parses it as a number, not text

## Tests to write
File: `tests/test_13-csv-export.py`

### Unit tests
| Function | Input | Expected output |
|---|---|---|
| `get_all_transactions` | `user_id` with more than 10 expenses, no date filter | returns all of them (not capped at 10) |
| `get_all_transactions` | `user_id` with expenses inside and outside a given `date_from`/`date_to` range | only in-range expenses are returned |
| `get_all_transactions` | expenses belonging to a different `user_id` | not included in the result |
| `get_all_transactions` | `user_id` with no expenses | returns an empty list |

### Route tests
`GET /expenses/export` — unauthenticated:
- Redirects to `/login` (302)

`GET /expenses/export` — authenticated, no date filter, user has expenses:
- Returns 200
- `Content-Type` starts with `text/csv`
- `Content-Disposition` header contains `attachment` and `filename="expenses.csv"`
- Response body's first line is the header row `Date,Description,Category,Amount`
- Response body contains one data row per expense the user owns

`GET /expenses/export` — authenticated, with `date_from`/`date_to` query params:
- Returns 200
- Only expenses within the range appear in the CSV body

`GET /expenses/export` — authenticated, user has zero expenses:
- Returns 200
- Response body is just the header row, no data rows

`GET /expenses/export` — authenticated, expenses exist for a different user:
- The other user's expenses never appear in the response body

### Template tests
- `GET /profile` (as an authenticated user) — response body contains an
  "Export CSV" link whose `href` targets `/expenses/export`

## Definition of done
- [ ] Visiting `/expenses/export` while logged out redirects to `/login`
- [ ] "Export CSV" button appears on the profile page next to the filter bar
- [ ] Clicking it with no filter applied downloads a CSV with every expense
- [ ] Clicking it while a preset or custom date range is active downloads
      a CSV scoped to just that range
- [ ] The downloaded file opens correctly as CSV (comma-separated, correct
      header row) in a spreadsheet program
- [ ] The `Amount` column contains plain numbers, no ₹ symbol
- [ ] A user can never export another user's expenses
- [ ] No hardcoded hex colors introduced
