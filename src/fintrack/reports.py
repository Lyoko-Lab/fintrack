"""Read models for the UI: Overview metrics, the Activity feed, and the category list.

Everything reads v_ledger, so the numbers here are the same ones Ask will see later; income,
spending and net cash position come from measures.py, as on every other page.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from .measures import balances, positions, total_flow


def same_day_last_month(day: date) -> date:
    last_of_previous = day.replace(day=1) - timedelta(days=1)
    return last_of_previous.replace(day=min(day.day, last_of_previous.day))


def overview(conn: sqlite3.Connection, today: date) -> dict[str, Any]:
    """Month-to-date income and spending, and net cash position, each against the same point last month."""
    start = today.replace(day=1)
    previous_end = same_day_last_month(today)
    previous_start = previous_end.replace(day=1)
    flow, previous_flow = total_flow(conn, start, today), total_flow(conn, previous_start, previous_end)
    series = positions(conn, previous_end, today)
    then, now = series[0], series[-1]
    _, _, as_of = balances(conn)

    return {
        "today": today.isoformat(),
        "period": {"start": start.isoformat(), "end": today.isoformat()},
        "previous_period": {"start": previous_start.isoformat(), "end": previous_end.isoformat()},
        "income": {"current": flow.income, "previous": previous_flow.income},
        "spending": {"current": flow.spending, "previous": previous_flow.spending},
        "net_cash": {"current": now.net, "previous": then.net, "cash": now.cash, "debt": now.debt, "as_of": as_of},
    }


def activity(
    conn: sqlite3.Connection,
    *,
    limit: int = 50,
    before: tuple[str, int] | None = None,
    query: str | None = None,
    account_id: int | None = None,
    category_id: str | None = None,
    flow_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    """One page of the unified feed, newest first. `before` is the (date, id) cursor from the previous page."""
    clauses: list[str] = []
    params: list[Any] = []
    if date_from is not None:
        clauses.append("transaction_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        clauses.append("transaction_date <= ?")
        params.append(date_to.isoformat())
    if before is not None:
        clauses.append("(transaction_date < ? OR (transaction_date = ? AND id < ?))")
        params += [before[0], before[0], before[1]]
    if query:
        pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        clauses.append(
            "(display_name LIKE ? ESCAPE '\\' OR original_description LIKE ? ESCAPE '\\' OR note LIKE ? ESCAPE '\\')"
        )
        params += [pattern] * 3
    if account_id is not None:
        clauses.append("account_id = ?")
        params.append(account_id)
    if category_id:
        clauses.append("(category_id = ? OR category_id IN (SELECT id FROM categories WHERE parent_id = ?))")
        params += [category_id, category_id]
    if flow_type:
        clauses.append("flow_type = ?")
        params.append(flow_type)

    rows = conn.execute(
        f"SELECT * FROM v_ledger WHERE {' AND '.join(clauses) or '1'} ORDER BY transaction_date DESC, id DESC LIMIT ?",
        (*params, limit + 1),
    ).fetchall()
    items = [dict(row) for row in rows[:limit]]
    more = len(rows) > limit
    return {"items": items, "next": {"before": items[-1]["transaction_date"], "before_id": items[-1]["id"]} if more else None}


_PAYMENT_ORDER = {"overdue": 0, "due": 1, "paid": 2}


STATEMENT_TO_DUE_DAYS = 25  # a usual grace period, from a statement to its due date


def issued_on(conn: sqlite3.Connection, statement: dict[str, Any]) -> date | None:
    """When a card's latest statement was issued. Some banks leave the date out, so failing that it
    is the day before the statement's amount first showed up in the statement history (a sync runs
    every day), and failing that, a usual grace period before the due date."""
    if statement["statement_date"]:
        return date.fromisoformat(statement["statement_date"])
    history = conn.execute(
        "SELECT statement_cents, first_seen_at FROM card_statements WHERE account_id = ? ORDER BY id",
        (statement["account_id"],),
    ).fetchall()
    # The reports since the amount last changed; the bank may have moved the due date in between.
    run = 0
    while run < len(history) and history[-1 - run]["statement_cents"] == statement["statement_cents"]:
        run += 1
    if 0 < run < len(history):  # the amount was seen to arrive, not carried over from before the history began
        return date.fromisoformat(history[-run]["first_seen_at"][:10]) - timedelta(days=1)
    if statement["due_date"]:
        return date.fromisoformat(statement["due_date"]) - timedelta(days=STATEMENT_TO_DUE_DAYS)
    return None


def card_payments(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    """Each credit card's latest statement and what is still to pay on it, most urgent first.

    Paid so far is what went into the card after the statement was issued (see issued_on): its
    payments, but also refunds and statement credits, which banks take off the statement balance
    too, so autopay pays less after one. The bank's record of its last payment counts instead if
    it is larger, as the ledger may lag behind. `state` is paid, overdue, or due.
    """
    rows = conn.execute(
        """
        SELECT a.id AS account_id, a.name AS account_name, a.mask AS account_mask, a.institution_name,
               s.statement_date, s.statement_cents, s.minimum_cents, s.due_date,
               s.last_payment_cents, s.last_payment_date, s.is_overdue
        FROM v_card_statements s
        JOIN v_accounts a ON a.id = s.account_id
        WHERE a.type = 'credit'
        """
    ).fetchall()
    payments = []
    for row in rows:
        payment = dict(row)
        issued = issued_on(conn, payment)
        ledger_paid = 0
        if issued is not None:
            ledger_paid = conn.execute(
                "SELECT COALESCE(SUM(amount_cents), 0) FROM v_ledger WHERE account_id = ? AND amount_cents > 0 AND transaction_date > ?",
                (payment["account_id"], issued.isoformat()),
            ).fetchone()[0]
        last_date = payment["last_payment_date"]
        bank_paid = (payment["last_payment_cents"] or 0) if issued and last_date and last_date > issued.isoformat() else 0
        paid = max(ledger_paid, bank_paid)
        owed = payment["statement_cents"]
        due = date.fromisoformat(payment["due_date"]) if payment["due_date"] else None
        if owed is not None and paid >= owed:
            state = "paid"
        elif payment["is_overdue"] or (owed is not None and due is not None and due < today):
            state = "overdue"
        else:
            state = "due"
        payments.append(
            {
                **payment,
                "is_overdue": None if payment["is_overdue"] is None else bool(payment["is_overdue"]),
                "issued_on": None if issued is None else issued.isoformat(),  # the bank's date, or the estimate
                "paid_cents": paid,
                "remaining_cents": None if owed is None else max(owed - paid, 0),
                "days_left": None if due is None else (due - today).days,
                "state": state,
            }
        )
    return sorted(payments, key=lambda p: (_PAYMENT_ORDER[p["state"]], p["due_date"] or "9999-12-31", p["account_id"]))


def is_assignable(conn: sqlite3.Connection, category_id: str) -> bool:
    """Only the leaves of the taxonomy can be given to a transaction; the groups exist for totals."""
    row = conn.execute(
        "SELECT NOT EXISTS (SELECT 1 FROM categories k WHERE k.parent_id = c.id) FROM categories c WHERE c.id = ?",
        (category_id,),
    ).fetchone()
    return bool(row and row[0])


def categories(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT c.id, c.parent_id, c.name, c.kind,
               NOT EXISTS (SELECT 1 FROM categories k WHERE k.parent_id = c.id) AS assignable
        FROM categories c ORDER BY c.position
        """
    ).fetchall()
    return [dict(row) for row in rows]


def ledger_row(conn: sqlite3.Connection, transaction_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM v_ledger WHERE id = ?", (transaction_id,)).fetchone()
    return dict(row) if row else None
