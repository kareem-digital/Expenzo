# Spec: Search & Filter

## Overview
Step 14 extends the `/profile` page's existing date-filter pattern (Step 6)
with three additional filter dimensions: a free-text search over expense
descriptions, a multi-select category filter, and a min/max amount range
filter. All filters are driven by query-string parameters on the existing
`GET /profile` route (no new routes) and compose together — and with the
existing `date_from`/`date_to` filter — using AND semantics. This gives users
a single, combined way to narrow the transaction list, summary stats, and
category breakdown to exactly the expenses they're looking for.

## Depends on
- Step 1: Database setup (`expenses` table with `description`, `category`,
  `amount` columns must exist)
- Step 4: Profile page UI (template with all sections must exist)
- Step 5: Backend connection (`get_summary_stats`, `get_recent_transactions`,
  `get_category_breakdown` in `database/queries.py` must exist and be wired to
  `/profile`)
- Step 6: Date filter on profile (introduces the query-string filter pattern
  and filter bar UI this step extends)

## Routes
No new routes. The existing `GET /profile` route is modified to read
additional optional query parameters:
- `q` — free-text search string, matched against `expenses.description`
  (case-insensitive substring match)
- `category` — repeatable query param for multi-select category filter, e.g.
  `?category=Food&category=Bills`; only values in `EXPENSE_CATEGORIES` are
  honored
- `amount_min` — minimum amount (inclusive), decimal string
- `amount_max` — maximum amount (inclusive), decimal string

The existing `GET /expenses/export` route is also modified to accept and
apply the same four parameters, so the exported CSV matches whatever is
currently visible on the filtered profile page.

If any parameter is absent, malformed, or invalid, that specific filter is
dropped rather than erroring out (the rest of the active filters still
apply).

## Database changes
No database changes. `expenses.description` (`TEXT`), `expenses.category`
(`TEXT`), and `expenses.amount` (`REAL`) already support the needed
comparisons in SQLite.

## Templates
- **Modify**: `templates/profile.html`
  - Extend the existing `.profile-filter-bar` with:
    - A text `<input type="search">` bound to `q`, with a placeholder like
      "Search descriptions..."
    - A multi-select category control (checkboxes in a dropdown/popover, or a
      simple inline checkbox group) bound to repeated `category` params —
      each checkbox pre-checked when its category is in the active filter
    - Two `<input type="number" step="0.01">` fields bound to `amount_min`
      and `amount_max`
    - All of the above live inside the existing custom-range `<form
      method="get">` so "Apply" submits everything together; the quick
      preset links (This Month, etc.) must preserve any active `q`,
      `category`, and amount filters by passing them through as additional
      `url_for("profile", ...)` args
    - A "Clear filters" link back to plain `/profile` when any filter (date,
      search, category, or amount) is active
  - Update the "Export CSV" link to pass through `q`, `category`, and amount
    params alongside the existing date params

## Files to change
- `app.py`
  - In `profile()`: read `q`, `category` (via `request.args.getlist`),
    `amount_min`, `amount_max` from `request.args`; validate amounts parse as
    non-negative floats and `amount_min <= amount_max` when both present;
    validate each `category` value against `EXPENSE_CATEGORIES`, dropping
    unknown values; pass validated values to each query helper and back to
    the template for the filter bar's active state
  - In `export_expenses()`: same parameter extraction/validation, passed to
    `get_all_transactions`
  - Move `EXPENSE_CATEGORIES` above `profile()`/`export_expenses()` if needed
    for validation (it currently sits between the placeholder routes section
    and `/profile` already, so no move is actually required — confirm during
    implementation)
- `database/queries.py`
  - `get_summary_stats`, `get_recent_transactions`, `get_category_breakdown`,
    `get_all_transactions` — each gains optional `q=None, categories=None,
    amount_min=None, amount_max=None` params. Extend the existing
    `date_clause`/`params` accumulation pattern with additional clauses:
    - `AND description LIKE ? COLLATE NOCASE` with `f"%{q}%"` (parameterised,
      never string-formatted into the query) when `q` is truthy
    - `AND category IN (?, ?, ...)` built from a placeholder list sized to
      `len(categories)` when `categories` is non-empty
    - `AND amount >= ?` / `AND amount <= ?` when `amount_min`/`amount_max`
      are provided
- `templates/profile.html` — extend filter bar (see Templates section)
- `static/css/style.css` — add styles for the new search input, multi-select
  category control, amount range inputs, and "Clear filters" link, using
  existing CSS variables only

## Files to create
No new files.

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format user input (search text,
  amounts, categories) into SQL; use `?` placeholders for every value,
  including `LIKE` patterns and `IN (...)` lists
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- No inline styles
- Follow the Step 6 pattern exactly: build each query's WHERE clause
  incrementally by appending clause fragments and params, keeping the
  "no filters → identical to unfiltered behaviour" guarantee
- Category values must be validated against `EXPENSE_CATEGORIES` before use
  in a query, the same way `add_expense`/`edit_expense` validate category on
  write
- Amount bounds must be validated as parseable, non-negative floats; on
  `ValueError` or a negative value, drop that specific bound rather than
  erroring the whole request
- If `amount_min > amount_max` after validation, drop both bounds and flash
  "Minimum amount must not exceed maximum amount." (mirrors the existing
  `date_from > date_to` handling)
- All filters must compose with AND semantics and with the existing date
  filter — a combined `q` + `category` + amount + date request must apply
  all constraints together
- Every preset link, the custom-range form, and the Export CSV link must
  preserve all currently active filters (date, search, category, amount) —
  never silently drop one filter when applying another
- All amounts continue to display the ₹ symbol regardless of active filters

## Definition of done
- [ ] Visiting `/profile` with no query params returns the same data as
  before this step (unfiltered, all expenses)
- [ ] Entering a search term in `q` filters transactions, stats, and category
  breakdown to only expenses whose description contains that term
  (case-insensitive)
- [ ] Search is substring-based: searching "lunch" matches a description of
  "Lunch at a local cafe"
- [ ] Selecting one or more categories filters all three sections to only
  those categories
- [ ] Selecting no categories behaves identically to no category filter
  (shows all categories)
- [ ] Setting `amount_min` and/or `amount_max` filters all three sections to
  expenses within that amount range (inclusive)
- [ ] Combining search + category + amount + date filters simultaneously
  narrows results by all active constraints at once
- [ ] Submitting `amount_min > amount_max` shows a flash error and drops both
  amount bounds while preserving other active filters
- [ ] Submitting a non-numeric amount value does not crash the app — that
  bound is silently dropped
- [ ] Clicking a date preset (e.g. "This Month") while a search/category/
  amount filter is active preserves those other filters
- [ ] "Export CSV" downloads exactly the rows currently visible under the
  active combined filter set
- [ ] "Clear filters" returns to the plain unfiltered `/profile` view
- [ ] A filter combination matching zero expenses shows ₹0.00 total spent, 0
  transactions, and an empty category breakdown — no errors
