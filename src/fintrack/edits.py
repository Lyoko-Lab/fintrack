"""The user's own edits to a transaction: its category, a note, and the benefit a credit pays back.

Stored in transaction_overrides, which neither sync nor enrichment overwrites. Setting
a field to None reverts it (category back to the automatic one, note removed, the credit's
benefit recognized automatically again).
"""

from __future__ import annotations

import sqlite3

from .benefits import check_assignment
from .db import transaction, utcnow
from .reports import is_assignable

EDITABLE_FIELDS = ("category_id", "note", "benefit_id")


class UnknownTransaction(LookupError):
    pass


class InvalidEdit(ValueError):
    pass


def edit_transaction(conn: sqlite3.Connection, transaction_id: int, changes: dict[str, str | None]) -> None:
    if unknown := set(changes) - set(EDITABLE_FIELDS):
        raise InvalidEdit(f"cannot edit {sorted(unknown)}")
    if "note" in changes:
        changes["note"] = (changes["note"] or "").strip() or None
    if "benefit_id" in changes:
        changes["benefit_id"] = changes["benefit_id"] or None
    with transaction(conn):
        if conn.execute("SELECT 1 FROM transactions WHERE id = ? AND removed_at IS NULL", (transaction_id,)).fetchone() is None:
            raise UnknownTransaction(transaction_id)
        if changes.get("category_id") is not None and not is_assignable(conn, changes["category_id"]):
            raise InvalidEdit(f"{changes['category_id']!r} is not an assignable category")
        if "benefit_id" in changes:
            check_assignment(conn, transaction_id, changes["benefit_id"])

        current = conn.execute(
            f"SELECT {', '.join(EDITABLE_FIELDS)} FROM transaction_overrides WHERE transaction_id = ?", (transaction_id,)
        ).fetchone()
        merged = {field: current[field] if current else None for field in EDITABLE_FIELDS} | changes
        if all(value is None for value in merged.values()):
            conn.execute("DELETE FROM transaction_overrides WHERE transaction_id = ?", (transaction_id,))
            return
        conn.execute(
            """
            INSERT INTO transaction_overrides (transaction_id, category_id, note, benefit_id, updated_at)
            VALUES (:transaction_id, :category_id, :note, :benefit_id, :updated_at)
            ON CONFLICT (transaction_id) DO UPDATE SET
                category_id = excluded.category_id, note = excluded.note, benefit_id = excluded.benefit_id,
                updated_at = excluded.updated_at
            """,
            {**merged, "transaction_id": transaction_id, "updated_at": utcnow()},
        )
