# Spec: Analytics Dashboard

## Overview
Step 10 replaces the "Coming Soon" placeholder at `/analytics` with a real
analytics dashboard for the logged-in user. It shows a monthly spending
trend chart (last 6 months), a category breakdown chart (reusing the same
data shape already computed for the profile page's category bars), and a
month-over-month comparison stat (this month's total vs. last month's,
with a percentage delta). All charts are rendered as inline SVG generated
server-side in Jinja — no charting library, no client-side JS dependency,
consistent with the project's vanilla-only constraint. Two new query
helpers are added to `database/queries.py`: `get_monthly_totals` and
`get_month_over_month`.

## Depends on
- Step 1: Database setup (`expenses` table exists)
- Step 3: Login / Logout (`session["user_id"]` is set and enforced)
- Step 5: Profile page backend (`get_category_breakdown` already exists and
  is reused as-is for the category chart on this page)

## Routes
- `GET /analytics` — render the analytics dashboard with real data —
  logged-in only (route already exists as an auth-gated stub; this step
  fills it in, no new route path)

## Database changes
No new tables or columns. Both new query helpers read from the existing
`expenses` table (`user_id`, `amount`, `category`, `date`).

## Templates
- **Modify**: `templates/analytics.html`
  - Remove the "Coming Soon" card entirely
  - Add three sections, each in its own `.profile-panel`-style card
    (reuse existing panel/card classes from `style.css`, do not invent new
    layout containers):
    1. **Month-over-month summary** — two stat values (this month total,
       last month total) plus a percentage delta with an up/down
       indicator class (`.trend-up` / `.trend-down`, both driven by CSS
       variables, e.g. `--danger` for up-is-bad-spending and `--success`
       for down)
    2. **Monthly spending trend** — an inline `<svg>` bar chart, one bar
       per of the last 6 months, height proportional to that month's
       total, labelled with month abbreviation and ₹ total
    3. **Category breakdown** — reuse `get_category_breakdown` (already
       used on `/profile`) and render as an inline `<svg>` donut or a
       horizontal bar list matching the existing `.bar-track` /
       `.bar-fill-*` pattern from `profile.html` — do not duplicate the
       category-color CSS variables, reuse the existing `--cat-*` set

## Files to change
- `database/queries.py`
  - Add `get_monthly_totals(user_id, months=6)` — returns a list of
    `{"month": "YYYY-MM", "label": "Aug", "total": float}` dicts for the
    last N months (including months with zero expenses, so the chart
    always has 6 bars), most recent month last
  - Add `get_month_over_month(user_id)` — returns
    `{"this_month": float, "last_month": float, "percent_change": float or None}`;
    `percent_change` is `None` when `last_month` is `0` (avoid division by
    zero), otherwise `((this_month - last_month) / last_month) * 100`
- `app.py`
  - Import `get_monthly_totals` and `get_month_over_month` alongside the
    other `profile_queries` calls (called as
    `profile_queries.get_monthly_totals(...)`, consistent with how
    `get_category_breakdown` etc. are already called through the
    `profile_queries` alias)
  - Fill in the `analytics` view function: call
    `profile_queries.get_monthly_totals(user_id)`,
    `profile_queries.get_month_over_month(user_id)`, and
    `profile_queries.get_category_breakdown(user_id)` (no date filter —
    this page always shows all-time category mix, only the trend chart is
    time-windowed to 6 months); pass all three to the template
- `templates/analytics.html`
  - Replace the coming-soon content with the three real sections described
    above

## Files to create
No new files.

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- Foreign keys PRAGMA must be enabled on every connection (already done in
  `get_db()`)
- `get_monthly_totals` and `get_month_over_month` must both scope every
  query to `WHERE user_id = ?` — a user must never see another user's
  totals
- No new charting library or CDN script — charts are hand-built inline SVG
  in the Jinja template, computed from data already reduced to plain
  numbers/percentages in `database/queries.py` (no chart math in the
  template beyond simple scaling of a bar height/width)
- Use CSS variables — never hardcode hex values (this includes the SVG's
  `fill`/`stroke` — use `var(--cat-food)` etc. via inline `style` attributes
  on SVG elements, which is the accepted way to apply CSS variables inside
  inline SVG)
- All templates extend `base.html`
- No inline styles other than the SVG `style="fill: var(--...)"` pattern
  above — no hardcoded layout inline styles
- Currency must always display as ₹ — never £ or $
- `get_monthly_totals` must return exactly `months` entries even if some
  months have zero expenses (use a computed list of `YYYY-MM` keys and
  `LEFT JOIN`-style zero-fill in Python, not a SQL gap-fill)

## Tests to write
File: `tests/test_analytics_dashboard.py`

### Unit tests
| Function | Input | Expected output |
|---|---|---|
| `get_monthly_totals` | `user_id` with expenses in 3 of the last 6 months | list of exactly 6 dicts, 3 with `total > 0`, 3 with `total == 0`, ordered oldest → newest |
| `get_monthly_totals` | `user_id` with no expenses at all | list of exactly 6 dicts, all `total == 0` |
| `get_monthly_totals` | expenses belonging to a different `user_id` | not included in the totals |
| `get_month_over_month` | expenses in both this month and last month | correct `this_month`, `last_month`, and `percent_change` |
| `get_month_over_month` | expenses only in this month, none last month | `last_month == 0`, `percent_change is None` |
| `get_month_over_month` | no expenses at all | `this_month == 0`, `last_month == 0`, `percent_change is None` |

### Route tests
`GET /analytics` — unauthenticated:
- Redirects to `/login` (302)

`GET /analytics` — authenticated:
- Returns 200
- Response body does not contain "Coming Soon"
- Response body contains an `<svg` element (the trend chart)
- Response body contains a ₹ amount for the month-over-month total

`GET /analytics` — authenticated, another user's expenses do not appear:
- Totals shown belong only to the logged-in user

## Definition of done
- [ ] Visiting `/analytics` while logged out redirects to `/login`
- [ ] Visiting `/analytics` while logged in no longer shows "Coming Soon"
- [ ] The monthly trend chart shows exactly 6 months, oldest to newest, with
      correct ₹ totals per bar
- [ ] Months with no expenses render as a zero/empty bar, not an error
- [ ] The month-over-month card shows this month's total, last month's
      total, and a percentage change (or a neutral state when last month
      was ₹0)
- [ ] The category breakdown section matches the same category totals
      shown on `/profile` for the same user
- [ ] No chart depends on a new pip package or a CDN script
- [ ] All amounts display as ₹, never $ or £
