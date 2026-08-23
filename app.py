import csv
import io
import sqlite3
from datetime import datetime

from flask import Flask, Response, render_template, request, redirect, url_for, flash, abort, session
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash

from database.db import init_db, seed_db, create_user, get_user_by_email, get_user_by_id
from database import queries as profile_queries

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-in-production"
csrf = CSRFProtect(app)


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    flash("Your session expired or the form was resubmitted. Please try again.", "error")
    return redirect(url_for("login")), 400


@app.context_processor
def inject_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return {"current_user": None}
    return {"current_user": get_user_by_id(user_id)}


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("profile"))

    if request.method == "GET":
        return render_template("register.html")

    if request.method != "POST":
        abort(405)

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not name or not email or not password or not confirm_password:
        flash("All fields are required.", "error")
        return render_template("register.html")

    if password != confirm_password:
        flash("Passwords do not match.", "error")
        return render_template("register.html")

    try:
        create_user(name, email, password)
    except sqlite3.IntegrityError:
        flash("Email already registered.", "error")
        return render_template("register.html")

    flash("Account created successfully! Please sign in.", "success")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("profile"))

    if request.method == "GET":
        return render_template("login.html")

    if request.method != "POST":
        abort(405)

    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")

    if not email or not password:
        flash("Please enter both email and password.", "error")
        return render_template("login.html")

    user = get_user_by_email(email)

    if user is None or not check_password_hash(user["password_hash"], password):
        flash("Invalid email or password.", "error")
        return render_template("login.html")

    session["user_id"] = user["id"]
    flash("Signed in successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("landing"))


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


# ------------------------------------------------------------------ #
# Profile filter helpers                                              #
# ------------------------------------------------------------------ #

def _preset_ranges():
    today = datetime.today().date()
    this_month_start = today.replace(day=1)

    def months_ago(base, months):
        year, month = base.year, base.month - months
        while month <= 0:
            month += 12
            year -= 1
        return base.replace(year=year, month=month, day=1)

    return {
        "this_month": (this_month_start.isoformat(), today.isoformat()),
        "last_3_months": (months_ago(today, 2).isoformat(), today.isoformat()),
        "last_6_months": (months_ago(today, 5).isoformat(), today.isoformat()),
        "all_time": (None, None),
    }


def _parse_date(value):
    if not value:
        return None
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return None
    return value


def _parse_amount(value):
    if not value:
        return None
    try:
        amount = float(value)
    except ValueError:
        return None
    if amount < 0:
        return None
    return amount


def _format_categories(raw_categories):
    return [
        {
            "name": cat["name"],
            "slug": cat["name"].lower(),
            "total": f"{cat['amount']:,.2f}",
            "percent": cat["pct"],
        }
        for cat in raw_categories
    ]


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
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/profile")
def profile():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    profile_user = profile_queries.get_user_by_id(user_id)
    if profile_user is None:
        session.clear()
        return redirect(url_for("login"))

    initials = "".join(part[0].upper() for part in profile_user["name"].split()[:2])
    user = {
        "name": profile_user["name"],
        "email": profile_user["email"],
        "initials": initials,
        "member_since": profile_user["member_since"],
    }

    date_from = _parse_date(request.args.get("date_from"))
    date_to = _parse_date(request.args.get("date_to"))

    if date_from and date_to and date_from > date_to:
        flash("Start date must be before end date.", "error")
        date_from = None
        date_to = None

    q = request.args.get("q", "").strip() or None
    selected_categories = [c for c in request.args.getlist("category") if c in EXPENSE_CATEGORIES]
    amount_min = _parse_amount(request.args.get("amount_min"))
    amount_max = _parse_amount(request.args.get("amount_max"))

    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        flash("Minimum amount must not exceed maximum amount.", "error")
        amount_min = None
        amount_max = None

    presets = _preset_ranges()
    if date_from is None and date_to is None:
        active_preset = "all_time"
    else:
        active_preset = "custom"
        for name, (preset_from, preset_to) in presets.items():
            if name != "all_time" and (preset_from, preset_to) == (date_from, date_to):
                active_preset = name
                break

    filter_kwargs = {
        "q": q,
        "categories": selected_categories,
        "amount_min": amount_min,
        "amount_max": amount_max,
    }

    filters_active = bool(
        date_from or date_to or q or selected_categories or amount_min is not None or amount_max is not None
    )

    summary = profile_queries.get_summary_stats(user_id, date_from=date_from, date_to=date_to, **filter_kwargs)
    stats = [
        {"label": "Total spent", "value": f"₹{summary['total_spent']:,.2f}"},
        {"label": "Transactions", "value": str(summary["transaction_count"])},
        {"label": "Top category", "value": summary["top_category"]},
    ]

    transactions = [
        {
            "id": tx["id"],
            "date": tx["date"],
            "description": tx["description"],
            "category": tx["category"],
            "category_slug": tx["category"].lower(),
            "amount": f"{tx['amount']:,.2f}",
        }
        for tx in profile_queries.get_recent_transactions(
            user_id, limit=10, date_from=date_from, date_to=date_to, **filter_kwargs
        )
    ]

    categories = _format_categories(
        profile_queries.get_category_breakdown(user_id, date_from=date_from, date_to=date_to, **filter_kwargs)
    )

    return render_template(
        "profile.html",
        user=user,
        stats=stats,
        transactions=transactions,
        categories=categories,
        active_preset=active_preset,
        date_from=date_from,
        date_to=date_to,
        presets=presets,
        q=q,
        selected_categories=selected_categories,
        expense_categories=EXPENSE_CATEGORIES,
        amount_min=amount_min,
        amount_max=amount_max,
        filters_active=filters_active,
    )


@app.route("/expenses/export")
def export_expenses():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    date_from = _parse_date(request.args.get("date_from"))
    date_to = _parse_date(request.args.get("date_to"))

    q = request.args.get("q", "").strip() or None
    selected_categories = [c for c in request.args.getlist("category") if c in EXPENSE_CATEGORIES]
    amount_min = _parse_amount(request.args.get("amount_min"))
    amount_max = _parse_amount(request.args.get("amount_max"))

    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        amount_min = None
        amount_max = None

    transactions = profile_queries.get_all_transactions(
        user_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        categories=selected_categories,
        amount_min=amount_min,
        amount_max=amount_max,
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Date", "Description", "Category", "Amount"])
    for tx in transactions:
        writer.writerow([tx["date"], tx["description"] or "", tx["category"], f"{tx['amount']:.2f}"])

    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="expenses.csv"'},
    )


@app.route("/analytics")
def analytics():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    raw_monthly_totals = profile_queries.get_monthly_totals(user_id)
    max_total = max((m["total"] for m in raw_monthly_totals), default=0)
    monthly_totals = [
        {
            "label": m["label"],
            "total": f"{m['total']:,.2f}",
            "percent": round((m["total"] / max_total) * 100) if max_total > 0 else 0,
        }
        for m in raw_monthly_totals
    ]

    momentum = profile_queries.get_month_over_month(user_id)
    trend = {
        "this_month": f"{momentum['this_month']:,.2f}",
        "last_month": f"{momentum['last_month']:,.2f}",
        "percent_change": (
            None if momentum["percent_change"] is None else round(momentum["percent_change"], 1)
        ),
    }

    categories = _format_categories(profile_queries.get_category_breakdown(user_id))

    return render_template(
        "analytics.html",
        monthly_totals=monthly_totals,
        trend=trend,
        categories=categories,
    )


@app.route("/budgets", methods=["GET", "POST"])
def budgets():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    if request.method == "POST":
        category = request.form.get("category", "")
        limit_raw = request.form.get("monthly_limit", "")

        if category not in EXPENSE_CATEGORIES:
            flash("Please select a valid category.", "error")
            return redirect(url_for("budgets"))

        try:
            monthly_limit = float(limit_raw)
            if monthly_limit <= 0:
                raise ValueError
        except ValueError:
            flash("Please enter a valid budget amount greater than 0.", "error")
            return redirect(url_for("budgets"))

        profile_queries.set_budget(user_id, category, monthly_limit)
        flash("Budget saved successfully.", "success")
        return redirect(url_for("budgets"))

    limits = profile_queries.get_budgets(user_id)
    spending = profile_queries.get_current_month_spending_by_category(user_id)

    category_budgets = []
    for name in EXPENSE_CATEGORIES:
        limit = limits.get(name)
        spent = spending.get(name, 0) or 0
        percent = min(round((spent / limit) * 100), 100) if limit else 0
        category_budgets.append(
            {
                "name": name,
                "slug": name.lower(),
                "limit": limit,
                "spent": spent,
                "percent": percent,
                "over_budget": limit is not None and spent >= limit,
            }
        )

    return render_template("budgets.html", category_budgets=category_budgets)


@app.route("/expenses/add", methods=["GET", "POST"])
def add_expense():
    if not session.get("user_id"):
        return redirect(url_for("login"))

    if request.method == "GET":
        return render_template(
            "add_expense.html",
            categories=EXPENSE_CATEGORIES,
            today=datetime.today().date().isoformat(),
        )

    if request.method != "POST":
        abort(405)

    amount_raw = request.form.get("amount", "")
    category = request.form.get("category", "")
    date_raw = request.form.get("date", "")
    description = request.form.get("description", "").strip()

    form_values = {
        "amount": amount_raw,
        "category": category,
        "date": date_raw,
        "description": description,
    }

    errors = []

    try:
        amount = float(amount_raw)
        if amount <= 0:
            errors.append("Please enter a valid amount greater than 0.")
    except ValueError:
        amount = None
        errors.append("Please enter a valid amount greater than 0.")

    if category not in EXPENSE_CATEGORIES:
        errors.append("Please select a valid category.")

    try:
        datetime.strptime(date_raw, "%Y-%m-%d")
    except ValueError:
        errors.append("Please enter a valid date.")

    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("add_expense.html", categories=EXPENSE_CATEGORIES, **form_values)

    profile_queries.insert_expense(
        user_id=session["user_id"],
        amount=amount,
        category=category,
        date=date_raw,
        description=description or None,
    )

    flash("Expense added successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])
def edit_expense(id):
    if not session.get("user_id"):
        return redirect(url_for("login"))

    expense = profile_queries.get_expense_by_id(id, session["user_id"])
    if expense is None:
        abort(404)

    if request.method == "GET":
        return render_template(
            "edit_expense.html",
            expense=expense,
            categories=EXPENSE_CATEGORIES,
        )

    if request.method != "POST":
        abort(405)

    amount_raw = request.form.get("amount", "")
    category = request.form.get("category", "")
    date_raw = request.form.get("date", "")
    description = request.form.get("description", "").strip()

    form_values = {
        "amount": amount_raw,
        "category": category,
        "date": date_raw,
        "description": description,
    }

    errors = []

    try:
        amount = float(amount_raw)
        if amount <= 0:
            errors.append("Please enter a valid amount greater than 0.")
    except ValueError:
        amount = None
        errors.append("Please enter a valid amount greater than 0.")

    if category not in EXPENSE_CATEGORIES:
        errors.append("Please select a valid category.")

    try:
        datetime.strptime(date_raw, "%Y-%m-%d")
    except ValueError:
        errors.append("Please enter a valid date.")

    if errors:
        for message in errors:
            flash(message, "error")
        return render_template(
            "edit_expense.html",
            expense={**expense, **form_values},
            categories=EXPENSE_CATEGORIES,
        )

    profile_queries.update_expense(
        expense_id=id,
        user_id=session["user_id"],
        amount=amount,
        category=category,
        date=date_raw,
        description=description or None,
    )

    flash("Expense updated successfully.", "success")
    return redirect(url_for("profile"))


@app.route("/expenses/<int:id>/delete", methods=["POST"])
def delete_expense(id):
    if not session.get("user_id"):
        return redirect(url_for("login"))

    expense = profile_queries.get_expense_by_id(id, session["user_id"])
    if expense is None:
        abort(404)

    profile_queries.delete_expense(id, session["user_id"])

    flash("Expense deleted successfully.", "success")
    return redirect(url_for("profile"))


if __name__ == "__main__":
    with app.app_context():
        init_db()
        seed_db()
    app.run(debug=True, port=5001)
