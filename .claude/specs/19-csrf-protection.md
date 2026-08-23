# Spec: CSRF Protection

## Overview
Step 19 adds Cross-Site Request Forgery protection to every state-changing
form in Expenzo. Today, none of the five POST forms (`login`, `register`,
`add_expense`, `edit_expense`, `delete_expense`) carry any CSRF token — a
malicious page could silently submit a form on a logged-in user's behalf
(most seriously, deleting or editing their expenses) with no protection at
all. This step wires up `Flask-WTF`'s `CSRFProtect`, adds the hidden token
field to every existing POST form, and adds a `400 Bad Request` response
when a token is missing or invalid. This is not a user-visible feature —
it's a security hardening pass that closes the single most visible gap a
technical reviewer would check on a portfolio submission.

## Depends on
- Step 2: Registration (`POST /register`)
- Step 3: Login / Logout (`POST /login`)
- Step 7: Add Expense (`POST /expenses/add`)
- Step 8: Edit Expense (`POST /expenses/<id>/edit`)
- Step 9: Delete Expense (`POST /expenses/<id>/delete`)

## Routes
No new routes. All five existing POST routes gain CSRF enforcement:
- `POST /register`
- `POST /login`
- `POST /expenses/add`
- `POST /expenses/<int:id>/edit`
- `POST /expenses/<int:id>/delete`

## Database changes
No database changes.

## Templates
- **Modify** (add a hidden CSRF token input as the first child of the
  `<form>` element, immediately after the opening `<form ...>` tag):
  - `templates/login.html`
  - `templates/register.html`
  - `templates/add_expense.html`
  - `templates/edit_expense.html`
  - `templates/profile.html` (the inline delete `<form>` per transaction row)

  Token field markup (identical in every template):
  ```html
  <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
  ```

## Files to change
- `requirements.txt`
  - Add `flask-wtf` (pins to the version resolved at install time, matching
    the existing `==` pin style already used for `flask`/`werkzeug`)
- `app.py`
  - Import `CSRFProtect` from `flask_wtf.csrf`
  - Instantiate `csrf = CSRFProtect(app)` immediately after `app = Flask(__name__)`
  - No changes to any view function — `CSRFProtect` enforces automatically
    on every `POST`/`PUT`/`PATCH`/`DELETE` request once initialized; the
    existing `app.secret_key` is reused as the signing key (Flask-WTF
    requires `SECRET_KEY` to already be set, which it is)
  - Register an error handler for `400` that renders a simple flashed
    message + redirect back to the referring page (or `/login` if no
    referrer) instead of Flask's default plain-text 400 page, so an
    expired/missing token degrades gracefully instead of showing a raw
    error page — only add this handler if it does not already exist
- `templates/login.html`, `templates/register.html`,
  `templates/add_expense.html`, `templates/edit_expense.html`,
  `templates/profile.html`
  - Add the hidden `csrf_token` input to each `<form>` as described above

## Files to create
No new files.

## New dependencies
- `flask-wtf` — provides `CSRFProtect` and the `csrf_token()` Jinja global;
  this is the minimal, targeted addition needed for CSRF and does not pull
  in `Flask-WTF`'s form/field classes (this project's forms stay
  hand-rolled HTML, only the CSRF piece is adopted)

## Rules for implementation
- No SQLAlchemy or ORMs — raw `sqlite3` only via `get_db()`
- Parameterised queries only — never string-format values into SQL
- Passwords hashed with werkzeug (unchanged by this step)
- Use CSS variables — never hardcode hex values (only relevant if the new
  400-handler page/flash needs styling — reuse existing `.flash-error`
  classes, do not invent new colors)
- All templates extend `base.html` (unchanged — this step only adds a
  hidden input to existing forms, no new pages)
- `CSRFProtect` must be initialized globally in `app.py` so protection is
  automatic and can never be forgotten on a future POST route — do NOT
  add per-route `@csrf.exempt` unless a route explicitly needs it (none do
  in this step)
- Do not disable CSRF in the app config for local development — CSRF stays
  enabled by default in every environment except the test fixture below
- `CSRFProtect`'s own `WTF_CSRF_ENABLED` config flag (default `True`) is
  independent of Flask's `TESTING` flag — it is NOT automatically disabled
  by `app.config["TESTING"] = True`. `tests/conftest.py`'s shared `app`
  fixture must explicitly set `WTF_CSRF_ENABLED=False` so the ~170
  pre-existing tests (which post form data with no token) keep passing
  unmodified
- New tests for this step must explicitly set `WTF_CSRF_ENABLED = True` on
  the app config (overriding the shared fixture's default) to verify
  enforcement actually works

## Tests to write
File: `tests/test_csrf_protection.py`

### Route tests
For each of the five POST routes (`/register`, `/login`, `/expenses/add`,
`/expenses/<id>/edit`, `/expenses/<id>/delete`), with `WTF_CSRF_ENABLED`
explicitly forced `True` on the test app config:

`POST` with no `csrf_token` field in the form data:
- Returns `400 Bad Request`
- No database row is created/updated/deleted as a side effect

`POST` with an invalid/garbage `csrf_token` value:
- Returns `400 Bad Request`
- No database row is created/updated/deleted as a side effect

`POST` with a valid `csrf_token` (fetched from the corresponding `GET` page
first, extracted from the rendered HTML):
- Behaves exactly as it did before this step (redirects/succeeds per that
  route's own existing spec)

### Template tests
- `GET /login`, `GET /register`, `GET /expenses/add`,
  `GET /expenses/<id>/edit` (as the owning user), and `GET /profile` (as a
  user with at least one expense) each return a response body containing
  `name="csrf_token"`

### Regression check
- The full existing test suite (`pytest`, no path filter) must still pass
  with 0 failures after this change, since the shared `app` fixture in
  `tests/conftest.py` sets `WTF_CSRF_ENABLED=False` by default, keeping
  CSRF inert for all pre-existing tests that don't explicitly opt into
  `WTF_CSRF_ENABLED = True`

## Definition of done
- [ ] `flask-wtf` is added to `requirements.txt` and installed
- [ ] Every one of the five POST forms renders a hidden `csrf_token` input
- [ ] Submitting any of the five POST forms without a valid token returns
      400, with no database side effect
- [ ] Submitting any of the five POST forms with a valid token behaves
      exactly as before this step
- [ ] The full pre-existing test suite still passes unmodified
- [ ] New CSRF-specific tests pass with `WTF_CSRF_ENABLED` explicitly forced
- [ ] No hardcoded hex colors introduced
- [ ] Currency displays are unaffected (still ₹ everywhere)
