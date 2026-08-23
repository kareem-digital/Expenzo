from datetime import datetime

from database.db import get_db


def get_user_by_id(user_id):
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT name, email, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None

    created_at = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S")
    return {
        "name": row["name"],
        "email": row["email"],
        "member_since": created_at.strftime("%B %Y"),
    }


def _build_filter_clause(date_from=None, date_to=None, q=None, categories=None, amount_min=None, amount_max=None):
    clauses = []
    params = []

    if date_from and date_to:
        clauses.append("AND date BETWEEN ? AND ?")
        params += [date_from, date_to]

    if q:
        clauses.append("AND description LIKE ? COLLATE NOCASE")
        params.append(f"%{q}%")

    if categories:
        placeholders = ",".join("?" * len(categories))
        clauses.append(f"AND category IN ({placeholders})")
        params += list(categories)

    if amount_min is not None:
        clauses.append("AND amount >= ?")
        params.append(amount_min)

    if amount_max is not None:
        clauses.append("AND amount <= ?")
        params.append(amount_max)

    return " ".join(clauses), params


def get_summary_stats(user_id, date_from=None, date_to=None, q=None, categories=None, amount_min=None, amount_max=None):
    conn = get_db()
    filter_clause, filter_params = _build_filter_clause(date_from, date_to, q, categories, amount_min, amount_max)
    params = [user_id] + filter_params

    try:
        summary = conn.execute(
            f"""
            SELECT COALESCE(SUM(amount), 0) AS total_spent,
                   COUNT(*) AS transaction_count
            FROM expenses
            WHERE user_id = ?
            {filter_clause}
            """,
            params,
        ).fetchone()

        top = conn.execute(
            f"""
            SELECT category, SUM(amount) AS category_total
            FROM expenses
            WHERE user_id = ?
            {filter_clause}
            GROUP BY category
            ORDER BY category_total DESC
            LIMIT 1
            """,
            params,
        ).fetchone()
    finally:
        conn.close()

    return {
        "total_spent": summary["total_spent"],
        "transaction_count": summary["transaction_count"],
        "top_category": top["category"] if top else "—",
    }


def get_recent_transactions(user_id, limit=10, date_from=None, date_to=None, q=None, categories=None, amount_min=None, amount_max=None):
    conn = get_db()
    filter_clause, filter_params = _build_filter_clause(date_from, date_to, q, categories, amount_min, amount_max)
    params = [user_id] + filter_params + [limit]

    try:
        rows = conn.execute(
            f"""
            SELECT id, date, description, category, amount
            FROM expenses
            WHERE user_id = ?
            {filter_clause}
            ORDER BY date DESC, id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row["id"],
            "date": row["date"],
            "description": row["description"],
            "category": row["category"],
            "amount": row["amount"],
        }
        for row in rows
    ]


def get_all_transactions(user_id, date_from=None, date_to=None, q=None, categories=None, amount_min=None, amount_max=None):
    conn = get_db()
    filter_clause, filter_params = _build_filter_clause(date_from, date_to, q, categories, amount_min, amount_max)
    params = [user_id] + filter_params

    try:
        rows = conn.execute(
            f"""
            SELECT id, date, description, category, amount
            FROM expenses
            WHERE user_id = ?
            {filter_clause}
            ORDER BY date DESC, id DESC
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row["id"],
            "date": row["date"],
            "description": row["description"],
            "category": row["category"],
            "amount": row["amount"],
        }
        for row in rows
    ]


def insert_expense(user_id, amount, category, date, description):
    conn = get_db()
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


def get_expense_by_id(expense_id, user_id):
    conn = get_db()
    try:
        row = conn.execute(
            """
            SELECT id, amount, category, date, description
            FROM expenses
            WHERE id = ? AND user_id = ?
            """,
            (expense_id, user_id),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None

    return {
        "id": row["id"],
        "amount": row["amount"],
        "category": row["category"],
        "date": row["date"],
        "description": row["description"],
    }


def update_expense(expense_id, user_id, amount, category, date, description):
    conn = get_db()
    try:
        conn.execute(
            """
            UPDATE expenses
            SET amount = ?, category = ?, date = ?, description = ?
            WHERE id = ? AND user_id = ?
            """,
            (amount, category, date, description, expense_id, user_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_expense(expense_id, user_id):
    conn = get_db()
    try:
        conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        )
        conn.commit()
    finally:
        conn.close()


def _shift_month(year, month, offset):
    """Return (year, month) offset by `offset` months (negative = past)."""
    total = (year * 12 + (month - 1)) + offset
    return total // 12, total % 12 + 1


def get_monthly_totals(user_id, months=6):
    today = datetime.today().date()

    month_keys = []
    for i in range(months):
        year, month = _shift_month(today.year, today.month, -i)
        month_keys.append(f"{year:04d}-{month:02d}")
    month_keys.reverse()

    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT strftime('%Y-%m', date) AS month, SUM(amount) AS total
            FROM expenses
            WHERE user_id = ?
            GROUP BY month
            """,
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    totals_by_month = {row["month"]: row["total"] for row in rows}

    return [
        {
            "month": key,
            "label": datetime.strptime(key, "%Y-%m").strftime("%b"),
            "total": totals_by_month.get(key, 0) or 0,
        }
        for key in month_keys
    ]


def get_month_over_month(user_id):
    today = datetime.today().date()
    this_month_key = f"{today.year:04d}-{today.month:02d}"

    last_month_year, last_month = _shift_month(today.year, today.month, -1)
    last_month_key = f"{last_month_year:04d}-{last_month:02d}"

    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT strftime('%Y-%m', date) AS month, SUM(amount) AS total
            FROM expenses
            WHERE user_id = ? AND strftime('%Y-%m', date) IN (?, ?)
            GROUP BY month
            """,
            (user_id, this_month_key, last_month_key),
        ).fetchall()
    finally:
        conn.close()

    totals_by_month = {row["month"]: row["total"] for row in rows}

    this_month_total = totals_by_month.get(this_month_key, 0) or 0
    last_month_total = totals_by_month.get(last_month_key, 0) or 0

    if last_month_total == 0:
        percent_change = None
    else:
        percent_change = ((this_month_total - last_month_total) / last_month_total) * 100

    return {
        "this_month": this_month_total,
        "last_month": last_month_total,
        "percent_change": percent_change,
    }


def get_budgets(user_id):
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT category, monthly_limit FROM budgets WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    return {row["category"]: row["monthly_limit"] for row in rows}


def set_budget(user_id, category, monthly_limit):
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO budgets (user_id, category, monthly_limit)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, category) DO UPDATE SET monthly_limit = excluded.monthly_limit
            """,
            (user_id, category, monthly_limit),
        )
        conn.commit()
    finally:
        conn.close()


def get_current_month_spending_by_category(user_id):
    today = datetime.today().date()
    this_month_key = f"{today.year:04d}-{today.month:02d}"

    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT category, SUM(amount) AS total
            FROM expenses
            WHERE user_id = ? AND strftime('%Y-%m', date) = ?
            GROUP BY category
            """,
            (user_id, this_month_key),
        ).fetchall()
    finally:
        conn.close()

    return {row["category"]: row["total"] for row in rows}


def get_category_breakdown(user_id, date_from=None, date_to=None, q=None, categories=None, amount_min=None, amount_max=None):
    conn = get_db()
    filter_clause, filter_params = _build_filter_clause(date_from, date_to, q, categories, amount_min, amount_max)
    params = [user_id] + filter_params

    try:
        rows = conn.execute(
            f"""
            SELECT category, SUM(amount) AS amount
            FROM expenses
            WHERE user_id = ?
            {filter_clause}
            GROUP BY category
            ORDER BY amount DESC
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return []

    grand_total = sum(row["amount"] for row in rows)
    floored = [int((row["amount"] / grand_total) * 100) for row in rows]
    remainder = 100 - sum(floored)
    floored[0] += remainder

    return [
        {"name": row["category"], "amount": row["amount"], "pct": pct}
        for row, pct in zip(rows, floored)
    ]
