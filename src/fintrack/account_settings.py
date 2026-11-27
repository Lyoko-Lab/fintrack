"""The user's settings for an account: a nickname, whether it counts in totals, and which card it is.

Stored in account_settings, which sync never writes; v_accounts applies them. A nickname of None
goes back to the bank's name; a card product of None goes back to recognizing the card from its
names (benefits.py), and a card year month of None to dating the card year by its annual fee. An
account with every setting at its default loses its row.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .benefit_catalog import BY_ID as CARD_PRODUCTS
from .benefit_catalog import NONE as NO_CARD_PRODUCT
from .db import transaction, utcnow

EDITABLE_FIELDS = ("nickname", "excluded", "card_product", "card_year_month")
DEFAULTS: dict[str, Any] = {"nickname": None, "excluded": 0, "card_product": None, "card_year_month": None}
MAX_NICKNAME_LENGTH = 60


class UnknownAccount(LookupError):
    pass


class InvalidSetting(ValueError):
    pass


def edit_account(conn: sqlite3.Connection, account_id: int, changes: dict[str, Any]) -> None:
    if unknown := set(changes) - set(EDITABLE_FIELDS):
        raise InvalidSetting(f"cannot set {sorted(unknown)}")
    if "nickname" in changes:
        changes["nickname"] = (changes["nickname"] or "").strip() or None
        if changes["nickname"] and len(changes["nickname"]) > MAX_NICKNAME_LENGTH:
            raise InvalidSetting(f"An account's name can be at most {MAX_NICKNAME_LENGTH} characters")
    if "excluded" in changes:
        changes["excluded"] = int(bool(changes["excluded"]))
    if "card_product" in changes:
        changes["card_product"] = changes["card_product"] or None
        if changes["card_product"] not in (None, NO_CARD_PRODUCT, *CARD_PRODUCTS):
            raise InvalidSetting(f"Unknown card product {changes['card_product']!r}")
    if changes.get("card_year_month") is not None and changes["card_year_month"] not in range(1, 13):
        raise InvalidSetting("A card year starts in a month from 1 to 12")
    with transaction(conn):
        account = conn.execute("SELECT type FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if account is None:
            raise UnknownAccount(account_id)
        if account["type"] != "credit" and (changes.get("card_product") or changes.get("card_year_month")):
            raise InvalidSetting("Only a credit card has a card product")
        current = conn.execute(f"SELECT {', '.join(EDITABLE_FIELDS)} FROM account_settings WHERE account_id = ?",
                               (account_id,)).fetchone()  # fmt: skip
        merged = (dict(current) if current else DEFAULTS) | changes
        if merged == DEFAULTS:
            conn.execute("DELETE FROM account_settings WHERE account_id = ?", (account_id,))
            return
        conn.execute(
            """
            INSERT INTO account_settings (account_id, nickname, excluded, card_product, card_year_month, updated_at)
            VALUES (:account_id, :nickname, :excluded, :card_product, :card_year_month, :updated_at)
            ON CONFLICT (account_id) DO UPDATE SET
                nickname = excluded.nickname, excluded = excluded.excluded, card_product = excluded.card_product,
                card_year_month = excluded.card_year_month, updated_at = excluded.updated_at
            """,
            {**merged, "account_id": account_id, "updated_at": utcnow()},
        )


_ACCOUNTS = """
SELECT id, item_id, name, bank_name, nickname, excluded, official_name, mask, type, subtype, currency,
       current_cents, available_cents, limit_cents, balance_as_of, institution_name, card_product, card_year_month
FROM v_accounts
"""


def accounts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every account as the user sees it, bank by bank, deposit accounts first."""
    return [dict(row) for row in conn.execute(_ACCOUNTS + "ORDER BY item_id, type != 'depository', bank_name")]


def account(conn: sqlite3.Connection, account_id: int) -> dict[str, Any] | None:
    row = conn.execute(_ACCOUNTS + "WHERE id = ?", (account_id,)).fetchone()
    return dict(row) if row else None
