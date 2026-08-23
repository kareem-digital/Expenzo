# Spec: Budgets

## Overview
Step 11 lets a logged-in user set a monthly spending limit per category
(e.g. ₹5,000 for Food) and see their progress against it. A new `/budgets`
page lists all 7 fixed categories with a form to set/update each one's
monthly limit, plus a progress bar per category showing this month's
spending against that limit — visually flagged (via the existing
`--danger` CSS variable) once spending meets or exceeds the budget. This
reuses the category-total-for-the-current-month shape already computed for
the analytics dashboard, and follows the same auth-gated, single-table,
raw-SQL pattern as every other step so far.

## Depends on
- Step 1: Database setup (`users`, `expenses` tables exist)
- Step 3: Login / Logout (`session["user_id"]` is set and enforced)
- Step 7: Add Expense (establishes the 7 fixed `EXPENSE_CATEGORIES` and the
  form/validation pattern this step's set-budget form follows)
- Step 10: Analytics Dashboard (establishes the "current month totals by
  category" query shape this step's progress bars reuse)

## Routes
- `GET /budgets` — render all 7 categories with their current monthly
  limit (or "Not set") and this month's spending progress — logged-in only
- `POST /budgets` — set or update the monthly limit for one category —
  logged-in only

## Database changes
New table, added to `init_db()` in `database/db.py`:
```sql
CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    monthly_limit REAL NOT NULL,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id),
    UNIQUE (user_id, category)
);
```
The `UNIQUE (user_id, category)` constraint means one budget row per
category per user; setting a new limit for a category that already has
one is an `UPDATE`, not an `INSERT` (upsert via `INSERT ... ON CONFLICT`).

## Templates
- **Create**: `templates/budgets.html`
  - Extends `base.html`
  - One card per fixed category (`EXPENSE_CATEGORIES`, same 7 used by
    add/edit expense), each showing:
    - Category name with its existing `badge-<slug>` styling
    - A small inline form: `<input type="number" step="0.01" min="0.01">`
      pre-filled with the current limit (or blank if unset), a "Save"
      button — `method="POST" action="{{ url_for('budgets') }}"`, includes
      a hidden `category` field and the CSRF token
    - If a limit is set: a progress bar (`bar-track` / `bar-fill-<slug>`,
      matching the existing category-bar pattern from `profile.html`)
      showing `min(spent / limit * 100, 100)` percent, with the ₹ spent
      and ₹ limit text alongside, and a `.over-budget` state (using
      `--danger`) when `spent >= limit`
    - If no limit is set: just the form, no progress bar, with a
      "No budget set for this category yet" note

- **Modify**: `templates/base.html`
  - Add a "Budgets" nav link next to "Analytics" and "Dashboard" in the
    logged-in nav block, pointing to `url_for('budgets')`

## Files to change
- `database/db.py`
  - Add the `budgets` table to `init_db()`'s `executescript` call
- `database/queries.py`
  - Add `get_budgets(user_id)` — returns a flat dict keyed by category name,
    each value the `monthly_limit` float, for every budget row the user
    has set (categories with no row simply won't be keys — the route
    fills in the gaps)
  - Add `set_budget(user_id, category, monthly_limit)` — upserts a single
    row via `INSERT INTO budgets (...) VALUES (...) ON CONFLICT(user_id, category) DO UPDATE SET monthly_limit = excluded.monthly_limit`
  - Add `get_current_month_spending_by_category(user_id)` — returns a dict
    keyed by category name, each value the float total spent in the
    current calendar month (categories with no expenses this month simply
    won't be keys); scope the date filter the same way `get_month_over_month`
    does (`strftime('%Y-%m', date) = ?` against this month's key)
- `app.py`
  - Add `GET/POST /budgets` route:
    - GET: for each of the 7 `EXPENSE_CATEGORIES`, combine
      `profile_queries.get_budgets(user_id)` and
      `profile_queries.get_current_month_spending_by_category(user_id)`
      into one list of `{"name", "slug", "limit", "spent", "percent", "over_budget"}`
      dicts (limit/spent default to `None`/`0` when unset), pass to
      `budgets.html`
    - POST: read `category` and `monthly_limit` from the form; validate
      `category` is one of the 7 fixed values and `monthly_limit` is a
      positive number (same `float()`/`ValueError` pattern as
      `add_expense`); on success call `profile_queries.set_budget(...)`
      and redirect to `url_for("budgets")`; on validation error, flash the
      error and redirect to `url_for("budgets")` (no separate form state to
      preserve since this is a small inline per-category form, not a
      full-page form)
- `templates/base.html`
  - Add the "Budgets" nav link

## Files to create
- `templates/budgets.html` — the budgets page template

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL,
  including the upsert's `ON CONFLICT` clause (column names are fixed
  literals, all values still go through `?`)
- Foreign keys PRAGMA must be enabled on every connection (already done in
  `get_db()`)
- `get_budgets`, `set_budget`, and `get_current_month_spending_by_category`
  must all scope every query to `WHERE user_id = ?` — a user must never
  see or modify another user's budgets
- Unauthenticated access to `GET/POST /budgets` must redirect to `/login`
- `POST /budgets` validation: `category` must be one of the 7 fixed
  `EXPENSE_CATEGORIES` values (reject anything else, same as
  `add_expense`); `monthly_limit` must parse as `float()` and be `> 0`
- The `budgets` table's `UNIQUE (user_id, category)` constraint plus the
  `ON CONFLICT` upsert means re-submitting a limit for the same category
  updates it in place — never creates a duplicate row
- Use CSS variables — never hardcode hex values; reuse the existing
  `--cat-*`/`--danger` variables and `badge-*`/`bar-fill-*` classes rather
  than inventing new category colors
- All templates extend `base.html`
- No inline styles
- Currency must always display as ₹ — never £ or $
- CSRF token required on the `POST /budgets` form (per Step 19 — this
  project already has global `CSRFProtect` enabled, so the hidden
  `csrf_token` input is mandatory on this new form like every other)

## Tests to write
File: `tests/test_11-budgets.py`

### Unit tests
| Function | Input | Expected output |
|---|---|---|
| `set_budget` | new `user_id`/`category` pair | a new row exists with that `monthly_limit` |
| `set_budget` | `user_id`/`category` pair that already has a budget, called again with a different `monthly_limit` | the existing row is updated in place (still exactly one row for that pair), not duplicated |
| `get_budgets` | `user_id` with 2 budgets set | returns a dict with exactly those 2 categories as keys, correct limits |
| `get_budgets` | `user_id` with no budgets set | returns an empty dict |
| `get_budgets` | budgets belonging to a different `user_id` | not included in the result |
| `get_current_month_spending_by_category` | expenses in the current month across 2 categories, plus an expense from a prior month | only the current-month totals are included, prior-month expense excluded |
| `get_current_month_spending_by_category` | expenses belonging to a different `user_id` | not included in the result |

### Route tests
`GET /budgets` — unauthenticated:
- Redirects to `/login` (302)

`GET /budgets` — authenticated:
- Returns 200
- Response body lists all 7 fixed categories
- A category with a set budget shows its ₹ limit and a progress bar
- A category with no budget set shows "No budget set" (or equivalent) and no progress bar

`POST /budgets` — unauthenticated:
- Redirects to `/login` (302)

`POST /budgets` — authenticated, valid category and positive limit, no existing budget for that category:
- Redirects to `/budgets` (302)
- A new budget row exists with the submitted limit

`POST /budgets` — authenticated, valid category, existing budget for that category, different limit:
- Redirects to `/budgets` (302)
- The existing row is updated, not duplicated (still one row for that user+category)

`POST /budgets` — authenticated, invalid category:
- Does not create/update a budget row
- Flash error shown (redirects back to `/budgets`)

`POST /budgets` — authenticated, non-numeric or zero/negative `monthly_limit`:
- Does not create/update a budget row
- Flash error shown (redirects back to `/budgets`)

`POST /budgets` — missing CSRF token (with CSRF explicitly enabled in the test):
- Returns 400
- No budget row created/updated

## Definition of done
- [ ] Visiting `/budgets` while logged out redirects to `/login`
- [ ] Visiting `/budgets` while logged in shows all 7 categories
- [ ] Setting a budget for a category for the first time shows a progress
      bar afterward
- [ ] Re-submitting a different limit for the same category updates it
      (not a duplicate row)
- [ ] A category's progress bar reflects this month's spending only (not
      all-time)
- [ ] A category at or over its limit is visually flagged (danger color)
- [ ] Submitting an invalid category or a non-positive limit shows an
      error and does not change the database
- [ ] The nav bar has a "Budgets" link when logged in
- [ ] All amounts display as ₹, never $ or £
- [ ] No hardcoded hex colors introduced
