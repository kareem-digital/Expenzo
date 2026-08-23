# Expenzo

Expenzo is a Flask-based personal expense tracker. It lets a user register an
account, log in, record expenses, and then explore that spending through a
filterable transaction list, a category breakdown, a monthly analytics
dashboard, and per-category budgets with progress tracking. It was built
incrementally as a step-by-step learning exercise — `file.txt` keeps a
running log of the feature prompts/commits that produced it, and
`.claude/specs/` holds the detailed spec for every step.

## Features

- **Accounts** — registration with hashed passwords (Werkzeug), login/logout
  backed by server-side sessions.
- **Expense tracking** — add, edit, and delete expenses, each with an
  amount, category, date, and optional description.
- **Profile dashboard** (`/profile`) — the main screen after logging in:
  - Summary stats: total spent, transaction count, top category
  - A recent-transactions table with inline Edit/Delete actions
  - A "By Category" breakdown with percentage bars
- **Search & filtering** on the profile page, all combinable and driven by
  the URL query string (so a filtered view is a shareable/bookmarkable
  link):
  - Date range — quick presets (This Month, Last 3 Months, Last 6 Months,
    All Time) or a custom `date_from`/`date_to` range
  - Free-text search over expense descriptions (case-insensitive)
  - Multi-select category filter
  - Minimum/maximum amount range
  - A "Clear filters" link resets everything back to the unfiltered view
- **CSV export** (`/expenses/export`) — downloads exactly the transactions
  matching the currently active filters.
- **Analytics dashboard** (`/analytics`) — a 6-month spending trend chart,
  month-over-month percentage change, and a category breakdown.
- **Budgets** (`/budgets`) — set a monthly spending limit per category and
  see progress bars showing how much of each budget has been used this
  month, with an over-budget indicator.
- **CSRF protection** on every state-changing form (Flask-WTF).

All monetary values are displayed in Indian Rupees (₹).

## Tech stack

- **Backend**: Python, Flask (single-file app, no blueprints)
- **Database**: SQLite via the standard library `sqlite3` module — no ORM,
  hand-written parameterised SQL only
- **Templates**: Jinja2, all extending a shared `base.html`
- **Frontend**: plain HTML/CSS/vanilla JS — no frontend framework, no build
  step, no per-page CSS files (one global stylesheet)
- **Testing**: pytest + pytest-flask

## Project structure

```
app.py                   Flask app — every route is defined here directly
database/
  db.py                  SQLite connection helper, schema creation, dev seed data
  queries.py             All parameterised SQL queries used by the routes
templates/                Jinja2 templates (one per page, all extend base.html)
  base.html               Shared layout: nav, footer, flash messages
  landing.html            Public marketing/landing page
  register.html           Sign-up form
  login.html               Sign-in form
  profile.html             Main dashboard: stats, filters, transactions, categories
  add_expense.html         Add-expense form
  edit_expense.html        Edit-expense form
  analytics.html           Spending trend + category charts
  budgets.html             Per-category budget setup + progress
  terms.html / privacy.html  Static legal pages
static/
  css/style.css           Single global stylesheet (CSS variables for theming)
  js/main.js              Vanilla JS (currently: the landing page's video modal)
tests/                    pytest test suite, one file per feature/step
.claude/specs/            One spec file per implemented feature step
file.txt                  Historical log of the prompts used to build each step
```

## Database schema

Three tables, created with `CREATE TABLE IF NOT EXISTS` in `database/db.py`:

- **`users`** — `id`, `name`, `email` (unique), `password_hash`, `created_at`
- **`expenses`** — `id`, `user_id` (FK → `users.id`), `amount`, `category`,
  `date`, `description` (nullable), `created_at`
- **`budgets`** — `id`, `user_id` (FK → `users.id`), `category`,
  `monthly_limit`, `created_at`, with a `UNIQUE (user_id, category)`
  constraint so each user has at most one budget per category

The SQLite file (`expense_tracker.db`) is gitignored — it's created and
seeded locally the first time the app runs, rather than committed.

Expense categories are a fixed list defined in `app.py`
(`EXPENSE_CATEGORIES`): Food, Transport, Bills, Health, Entertainment,
Shopping, Other.

## Routes

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/` | Public | Landing page |
| GET/POST | `/register` | Public | Create an account |
| GET/POST | `/login` | Public | Sign in |
| GET | `/logout` | Logged in | Clear the session |
| GET | `/terms` | Public | Terms of service |
| GET | `/privacy` | Public | Privacy policy |
| GET | `/profile` | Logged in | Dashboard: stats, transactions, category breakdown, search/filter bar |
| GET | `/expenses/export` | Logged in | Download the current filtered view as CSV |
| GET | `/analytics` | Logged in | Spending trend and category analytics |
| GET/POST | `/budgets` | Logged in | View and set per-category monthly budgets |
| GET/POST | `/expenses/add` | Logged in | Add a new expense |
| GET/POST | `/expenses/<id>/edit` | Logged in | Edit an existing expense |
| POST | `/expenses/<id>/delete` | Logged in | Delete an expense (with confirmation) |

Routes marked "Logged in" redirect to `/login` if there's no active session.

## Getting started

The virtual environment is already created at `venv/`.

**Activate it:**
```bash
# POSIX shell (e.g. git-bash on Windows)
source venv/Scripts/activate
```
```powershell
# PowerShell
venv\Scripts\Activate.ps1
```

**Install dependencies:**
```bash
pip install -r requirements.txt
```

**Run the app:**
```bash
python app.py
```
The app serves on **http://127.0.0.1:5001**. On first run it creates the
SQLite database and seeds it with a demo user and sample expenses:

- Email: `demo@expenzo.com`
- Password: `demo123`

**Run the tests:**
```bash
pytest
pytest tests/test_10-analytics-dashboard.py::test_name   # a single test
```

## Filtering example

Filters on `/profile` are plain query parameters, so they compose freely and
can be linked directly, e.g.:

```
/profile?q=grocery&category=Food&category=Bills&amount_min=100&amount_max=2000&date_from=2026-08-01&date_to=2026-08-23
```

returns only expenses in the Food or Bills categories, dated in August 2026,
between ₹100 and ₹2000, whose description contains "grocery" — and
`/expenses/export` with the same query string downloads exactly that set as
a CSV.

## Notes

- No SQLAlchemy or other ORM is used anywhere — all SQL is hand-written and
  parameterised.
- There is no per-page CSS split; every page shares `static/css/style.css`
  and themes via CSS custom properties.
- This project is a learning exercise — features were added incrementally,
  one spec at a time. See `.claude/specs/` for the exact requirements behind
  each feature, and `file.txt` for the historical sequence of build prompts.
