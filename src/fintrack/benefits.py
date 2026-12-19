"""Card benefits: what each credit card gives back, and how much of it is used.

A credit card is matched to a product in benefit_catalog.py: the one the user chose
(account_settings.card_product), else the one its names show. For each of the product's benefits,
the periods of this calendar year are laid out (for a benefit that renews on the account
anniversary, the current card year), and a period's used amount is the statement credits found
for it, up to the benefit's amount. A credit spent at checkout (Uber Cash, the Lyft and Instacart
credits) never reaches the statement, but it comes off before the card is charged, so a period with
a purchase from its merchants counts as used. The user's marks (benefit_marks) say what the
transactions can't: a period marked used counts in full, which is how the other credits that never
reach the statement, things to do and awards (a free night, a companion certificate) are tracked,
and one marked not used doesn't count. A mark is kept only where it differs from what the
transactions show. A reward for spending is earned once the card's purchases in the period reach
its threshold, counted from the ledger the way issuers count them: purchases net
of returns and credits, leaving out fees, interest, cash advances and payments to people. The
user can mark it earned when the issuer counted differently.

A statement credit is a benefit's when the user said so (transaction_overrides.benefit_id), else
when it is money into the card, not a payment, that reads like the benefit's credit; the first of
the product's benefits that matches wins. Credits can post days or weeks after the purchase they
pay back, so for a benefit that names its merchants, a credit counts in the period of the latest
such purchase on the card in the 90 days before it that no earlier credit has claimed.

The card year is the month the user set, else the month of the latest annual fee on the card;
failing both it is assumed to start in January, and the page asks for it.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .benefit_catalog import AS_OF, BY_ID, CATALOG, NONE, Benefit, CardProduct, detect_product
from .db import transaction, utcnow

ATTRIBUTION_DAYS = 90
ANNUAL_FEE = re.compile(r"\bannual\b.*\bfee\b|\bmembership\W+fee\b", re.I)
ANNUAL_FEE_DAYS = 400
# A reminder on the Overview starts this many days before a period ends: about the last quarter
# of a month or a quarter, and six weeks ahead for the longer periods.
REMIND_DAYS = {"monthly": 7, "quarterly": 21, "semiannual": 45, "annual": 45, "card_year": 45}
MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12, "card_year": 12}
# A credit the matching didn't place, listed so the user can say whose it is: money back that the
# bank calls a credit, or that landed in Cashback & credits. Refunds of purchases stay out.
_LOOKS_LIKE_CREDIT = re.compile(r"\bcredits?\b|\bstatement\b|\breimburse", re.I)
# What doesn't count as a purchase toward a spending threshold: fees and interest, cash advances,
# and payments to people.
_NOT_PURCHASES = ("fees.", "other.cash", "other.p2p")


class InvalidBenefit(ValueError):
    pass


class UnknownCard(LookupError):
    pass


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    deadline: date  # the end, or the day by which something has to be done
    cents: int | None


@dataclass(frozen=True)
class Txn:
    id: int
    day: date
    cents: int
    text: str
    name: str | None
    flow_type: str | None
    category_id: str | None
    benefit_id: str | None  # the user's say: a benefit, NONE, or None for automatic


@dataclass(frozen=True)
class Credit:
    txn: Txn
    benefit: Benefit
    day: date  # the day it counts on: the purchase it pays back, else its own
    assigned: bool


def _add_months(first: date, months: int) -> date:
    years, month = divmod(first.month - 1 + months, 12)
    return date(first.year + years, month + 1, 1)


def amount(benefit: Benefit, start: date) -> int | None:
    """The benefit's amount for the period starting on `start`."""
    if benefit.cents is None:
        return None
    cents = benefit.cents
    for since, changed in benefit.changes:
        if start >= since:
            cents = changed
    if benefit.cadence == "monthly":
        cents = dict(benefit.month_cents).get(start.month, cents)
    return cents


def periods(benefit: Benefit, today: date, card_year_month: int = 1) -> list[Period]:
    """This year's periods of a benefit (the card year it is in, for a card-year benefit), in order."""
    months = MONTHS[benefit.cadence]
    if benefit.cadence == "card_year":
        start = date(today.year, card_year_month, 1)
        starts = [start if start <= today else date(today.year - 1, card_year_month, 1)]
    else:
        starts = [date(today.year, month, 1) for month in range(1, 13, months)]
    result = []
    for start in starts:
        end = _add_months(start, months) - timedelta(days=1)
        if (benefit.starts and end < benefit.starts) or (benefit.ends and start > benefit.ends):
            continue
        deadline = end.replace(day=min(benefit.due_day, end.day)) if benefit.due_day else end
        result.append(Period(start, end, deadline, amount(benefit, start)))
    return result


def purchases(txns: list[Txn], start: date, end: date) -> int:
    """The card's purchases from start to end, net of returns and credits: what a spending threshold counts."""
    total = 0
    for t in txns:
        if start <= t.day <= end and t.flow_type == "expense" and not (t.category_id or "").startswith(_NOT_PURCHASES):
            total -= t.cents
    return max(total, 0)


def seen(benefit: Benefit, txns: list[Txn], start: date, end: date) -> Txn | None:
    """For a credit spent at checkout, the period's first purchase from its merchants: the credit came off it."""
    if benefit.tracking != "manual" or benefit.merchants is None:
        return None
    return next(
        (t for t in txns
         if start <= t.day <= end and t.cents < 0 and t.flow_type != "transfer" and benefit.merchants.search(t.text)),
        None,
    )  # fmt: skip


def product_of(account: sqlite3.Row | dict[str, Any]) -> tuple[CardProduct | None, CardProduct | None]:
    """The card's product (None for a card with nothing to track) and the product its names show."""
    detected = detect_product(account["institution_name"], [account["official_name"], account["bank_name"], account["nickname"]])
    setting = account["card_product"]
    if setting == NONE:
        return None, detected
    return BY_ID.get(setting, detected), detected


def match_credits(product: CardProduct, txns: list[Txn]) -> tuple[list[Credit], list[Txn]]:
    """Which benefit each credit on the card pays back, and on which day it counts; and the credits left over.

    `txns` are the card's transactions in date order.
    """
    benefits = {benefit.id: benefit for benefit in product.benefits if benefit.tracking == "statement"}
    purchases = [t for t in reversed(txns) if t.cents < 0 and t.flow_type != "transfer"]  # latest first
    claimed: set[int] = set()
    credits, others = [], []
    for t in txns:
        if t.cents <= 0 or t.flow_type == "transfer" or t.benefit_id == NONE:
            continue
        assigned = t.benefit_id in benefits
        benefit = (
            benefits[t.benefit_id]
            if assigned
            else next((b for b in benefits.values() if b.credit and b.credit.search(t.text)), None)
        )
        if benefit is None:
            others.append(t)
            continue
        day = t.day
        if benefit.merchants:
            earliest = t.day - timedelta(days=ATTRIBUTION_DAYS)
            paid_back = next(
                (p for p in purchases
                 if earliest <= p.day <= t.day and p.id not in claimed and benefit.merchants.search(p.text)),
                None,
            )  # fmt: skip
            if paid_back is not None:
                claimed.add(paid_back.id)
                day = paid_back.day
        credits.append(Credit(t, benefit, day, assigned))
    return credits, others


def card_year_month(account: sqlite3.Row | dict[str, Any], txns: list[Txn], today: date) -> tuple[int, str]:
    """The month the card year starts, and where that came from: setting, annual_fee or assumed."""
    if account["card_year_month"]:
        return account["card_year_month"], "setting"
    since = today - timedelta(days=ANNUAL_FEE_DAYS)
    fees = [t for t in txns if t.cents < 0 and t.day >= since and ANNUAL_FEE.search(t.text)]
    if fees:
        return fees[-1].day.month, "annual_fee"
    return 1, "assumed"


def _status(period: Period, full: bool, used: int | None, today: date) -> str:
    """used (or earned), open (the period running now), upcoming, partial or missed (one that is over)."""
    if full:
        return "used"
    if period.start > today:
        return "upcoming"
    if period.deadline >= today:
        return "open"
    return "partial" if used else "missed"


def _benefit(account_id: int, benefit: Benefit, spans: list[Period], credits: list[Credit], txns: list[Txn],
             spending: list[Txn], marks: dict[tuple[int, str, str], bool], today: date) -> dict[str, Any]:  # fmt: skip
    """`spending`: the transactions a credit spent at checkout shows in, the card's or all of its issuer's."""
    rows = []
    for period in spans:
        found = sum(c.txn.cents for c in credits if c.benefit is benefit and period.start <= c.day <= period.end)
        said = marks.get((account_id, benefit.id, period.start.isoformat()))  # used, not used, or None: no mark
        shown = seen(benefit, spending, period.start, period.end)
        counted = shown is not None if said is None else said  # in full: the user said so, or a purchase showed it
        used = None if period.cents is None else period.cents if counted else min(found, period.cents)
        spent = None if benefit.spend is None else purchases(txns, period.start, period.end)
        if spent is not None and benefit.spend is not None:
            full = counted or spent >= benefit.spend  # earned
        elif used is not None and period.cents is not None:
            full = used >= period.cents
        else:
            full = counted  # something to do, or an award to use
        rows.append(
            {
                "start": period.start.isoformat(),
                "end": period.end.isoformat(),
                "deadline": period.deadline.isoformat(),
                "cents": period.cents,
                "used_cents": used,
                "found_cents": found,
                "spent_cents": spent,  # a reward for spending: the period's purchases so far
                "marked": said,  # the user's say: used (or earned), not used, or None to go by the transactions
                "seen": _txn_row(shown) if shown else None,  # the purchase a credit spent at checkout came off
                "status": _status(period, full, used, today),
            }
        )
    left = [row for row in rows if row["status"] in ("open", "upcoming") and row["cents"] is not None]
    over = [row for row in rows if row["status"] in ("partial", "missed") and row["cents"] is not None]
    current = next((row for row in rows if row["start"] <= today.isoformat() <= row["end"]), None)
    return {
        "id": benefit.id,
        "name": benefit.name,
        "note": benefit.note,
        "cadence": benefit.cadence,
        "tracking": benefit.tracking,
        "enroll": benefit.enroll,
        "ends": benefit.ends.isoformat() if benefit.ends else None,
        "spend_cents": benefit.spend,  # a reward for spending: the purchases that earn it
        # A credit spent at checkout: a period with a purchase from its merchants counts as used.
        "from_purchases": benefit.tracking == "manual" and benefit.merchants is not None,
        "any_card": benefit.any_card,  # ...on any of the issuer's cards
        "periods": rows,
        "current": current,
        "value_cents": sum(row["cents"] or 0 for row in rows),
        "used_cents": sum(row["used_cents"] or 0 for row in rows),
        "left_cents": sum(row["cents"] - row["used_cents"] for row in left),
        # Only what the statement shows, or the user says, can be called missed: an Uber Cash month with no
        # Uber purchase may well have been used, on a ride it paid in full.
        "missed_cents": sum(
            row["cents"] - row["used_cents"] for row in over if benefit.tracking == "statement" or row["marked"] is False
        ),
    }


def _txn_row(t: Txn) -> dict[str, Any]:
    return {"id": t.id, "date": t.day.isoformat(), "amount_cents": t.cents, "name": t.name}


def _card(account: sqlite3.Row, product: CardProduct, detected: CardProduct | None, txns: list[Txn],
          issuer_txns: list[Txn], marks: dict[tuple[int, str, str], bool], today: date) -> dict[str, Any]:  # fmt: skip
    card_year = None
    month = 1
    if any(benefit.cadence == "card_year" for benefit in product.benefits):
        month, source = card_year_month(account, txns, today)
        start = date(today.year, month, 1)
        start = start if start <= today else date(today.year - 1, month, 1)
        card_year = {"month": month, "source": source, "start": start.isoformat(),
                     "end": (_add_months(start, 12) - timedelta(days=1)).isoformat()}  # fmt: skip
    spans = {benefit.id: periods(benefit, today, month) for benefit in product.benefits}
    credits, others = match_credits(product, txns)
    benefits = [
        _benefit(account["id"], benefit, spans[benefit.id], credits, txns, issuer_txns if benefit.any_card else txns,
                 marks, today)
        for benefit in product.benefits
        if spans[benefit.id]
    ]
    shown = {(b["id"], p["start"], p["end"]) for b in benefits for p in b["periods"]}
    counted = [
        c for c in credits
        if any(c.benefit.id == benefit and start <= c.day.isoformat() <= end for benefit, start, end in shown)
    ]  # fmt: skip
    view_start = min((p["start"] for b in benefits for p in b["periods"]), default=today.isoformat())
    unrecognized = [
        t for t in others
        if t.day.isoformat() >= view_start and (t.category_id == "other.credits" or _LOOKS_LIKE_CREDIT.search(t.text))
    ]  # fmt: skip
    return {
        **_account(account, product, detected),
        "card_year": card_year,
        "benefits": benefits,
        "credits": [
            {**_txn_row(c.txn), "benefit_id": c.benefit.id, "counted_on": c.day.isoformat(), "assigned": c.assigned}
            for c in sorted(counted, key=lambda c: (c.txn.day, c.txn.id), reverse=True)
        ],
        "unrecognized": [_txn_row(t) for t in sorted(unrecognized, key=lambda t: (t.day, t.id), reverse=True)],
        "totals": _totals(benefits),
    }


def _account(account: sqlite3.Row, product: CardProduct | None, detected: CardProduct | None) -> dict[str, Any]:
    return {
        "account_id": account["id"],
        "account_name": account["name"],
        "account_mask": account["mask"],
        "institution_name": account["institution_name"],
        "excluded": account["excluded"],
        "product_id": product.id if product else None,
        "product_name": product.name if product else None,
        "card_product": account["card_product"],  # what the user chose: a product id, NONE, or None to recognize it
        "detected_product_id": detected.id if detected else None,
    }


def _totals(benefits: list[dict[str, Any]]) -> dict[str, int]:
    return {key: sum(b[key] for b in benefits) for key in ("value_cents", "used_cents", "left_cents", "missed_cents")}


_CARDS = """
SELECT id, item_id, name, bank_name, nickname, official_name, mask, institution_name, excluded,
       card_product, card_year_month
FROM v_accounts WHERE type = 'credit'
"""


def _transactions(conn: sqlite3.Connection, since: date) -> dict[int, list[Txn]]:
    rows = conn.execute(
        """
        SELECT l.id, l.account_id, l.transaction_date, l.amount_cents, l.display_name, l.flow_type, l.category_id,
               COALESCE(l.original_description, '') || ' ' || COALESCE(l.description, '') || ' '
                   || COALESCE(l.merchant_name, '') AS text,
               o.benefit_id
        FROM v_ledger l
        LEFT JOIN transaction_overrides o ON o.transaction_id = l.id
        WHERE l.account_type = 'credit' AND l.transaction_date >= ?
        ORDER BY l.transaction_date, l.id
        """,
        (since.isoformat(),),
    )
    by_account: dict[int, list[Txn]] = {}
    for row in rows:
        by_account.setdefault(row["account_id"], []).append(
            Txn(row["id"], date.fromisoformat(row["transaction_date"]), row["amount_cents"], row["text"],
                row["display_name"], row["flow_type"], row["category_id"], row["benefit_id"])  # fmt: skip
        )
    return by_account


def _issuer_txns(accounts: list[sqlite3.Row], txns: dict[int, list[Txn]]) -> dict[str | None, list[Txn]]:
    """Each issuer's cards' transactions together, in date order: where a credit spent with any of them shows."""
    by_issuer: dict[str | None, list[Txn]] = {}
    for account in accounts:
        by_issuer.setdefault(account["institution_name"], []).extend(txns.get(account["id"], []))
    return {issuer: sorted(found, key=lambda t: (t.day, t.id)) for issuer, found in by_issuer.items()}


def report(conn: sqlite3.Connection, today: date) -> dict[str, Any]:
    """Every credit card's benefits this year, what is left of them, and what ends soon."""
    # Back far enough for a card year that began last year, the purchases its first credits pay
    # back, and the annual fee that dates it.
    since = min(date(today.year, 1, 1), today - timedelta(days=366)) - timedelta(days=ATTRIBUTION_DAYS)
    txns = _transactions(conn, since)
    marks = {
        (row["account_id"], row["benefit_id"], row["period_start"]): bool(row["used"])
        for row in conn.execute("SELECT account_id, benefit_id, period_start, used FROM benefit_marks")
    }
    accounts = conn.execute(_CARDS + "ORDER BY item_id, bank_name, id").fetchall()
    issuers = _issuer_txns(accounts, txns)
    cards, untracked = [], []
    for account in accounts:
        product, detected = product_of(account)
        if product is None or not product.benefits:
            untracked.append(_account(account, product, detected))
        else:
            card_txns = txns.get(account["id"], [])
            cards.append(_card(account, product, detected, card_txns, issuers[account["institution_name"]], marks, today))
    counted = [card for card in cards if not card["excluded"]]
    # The page is only as current as the least recently checked of the cards it shows.
    as_of = min((BY_ID[card["product_id"]].as_of for card in cards), default=AS_OF)
    return {
        "today": today.isoformat(),
        "year": today.year,
        "as_of": as_of.isoformat(),
        "products": [
            {"id": product.id, "issuer": product.issuer, "name": product.name, "benefits": len(product.benefits)}
            for product in CATALOG
        ],
        "cards": cards,
        "untracked": untracked,
        "totals": _totals([card["totals"] for card in counted]),
        "ending": ending(counted, today),
    }


def ending(cards: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """What is left of benefits whose period ends soon, soonest first: what the Overview reminds of."""
    soon = []
    for card in cards:
        for benefit in card["benefits"]:
            current = benefit["current"]
            # A reward for spending is earned or not; there's nothing about it to use up before it ends.
            if current is None or current["status"] != "open" or benefit["tracking"] == "spend":
                continue
            days_left = (date.fromisoformat(current["deadline"]) - today).days
            if days_left > REMIND_DAYS[benefit["cadence"]]:
                continue
            soon.append(
                {
                    "account_id": card["account_id"],
                    "account_name": card["account_name"],
                    "account_mask": card["account_mask"],
                    "product_name": card["product_name"],
                    "benefit_id": benefit["id"],
                    "name": benefit["name"],
                    "tracking": benefit["tracking"],
                    "period_start": current["start"],
                    "deadline": current["deadline"],
                    "days_left": days_left,
                    "left_cents": None if current["cents"] is None else current["cents"] - current["used_cents"],
                }
            )
    return sorted(soon, key=lambda item: (item["deadline"], -(item["left_cents"] or 0), item["account_id"], item["benefit_id"]))


def _card_account(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row:
    account = conn.execute(_CARDS + "AND id = ?", (account_id,)).fetchone()
    if account is None:
        raise UnknownCard(account_id)
    return account


def mark(conn: sqlite3.Connection, account_id: int, benefit_id: str, period_start: date, used: bool) -> None:
    """Say whether a period of one of a card's benefits was used (or a reward earned).

    The mark is kept only where it differs from what the transactions show: saying a period a purchase
    showed used was used, or that one nothing showed wasn't, takes the user's mark back.
    """
    with transaction(conn):
        account = _card_account(conn, account_id)
        product, _ = product_of(account)
        benefit = next((b for b in product.benefits if b.id == benefit_id), None) if product else None
        if benefit is None:
            raise InvalidBenefit("This card doesn't have that benefit")
        if period_start.day != 1:
            raise InvalidBenefit("A benefit's period starts on the first of a month")
        end = _add_months(period_start, MONTHS[benefit.cadence]) - timedelta(days=1)
        txns = _transactions(conn, period_start)
        spending = (
            _issuer_txns(conn.execute(_CARDS).fetchall(), txns).get(account["institution_name"], [])
            if benefit.any_card
            else txns.get(account_id, [])
        )
        key = (account_id, benefit_id, period_start.isoformat())
        if used == (seen(benefit, spending, period_start, end) is not None):
            conn.execute("DELETE FROM benefit_marks WHERE account_id = ? AND benefit_id = ? AND period_start = ?", key)
        else:
            conn.execute(
                "INSERT INTO benefit_marks (account_id, benefit_id, period_start, used, created_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (account_id, benefit_id, period_start) DO UPDATE SET used = excluded.used, "
                "created_at = excluded.created_at",
                (*key, int(used), utcnow()),
            )


def check_assignment(conn: sqlite3.Connection, transaction_id: int, benefit_id: str | None) -> None:
    """Refuse to count a transaction toward a benefit its card doesn't have, or one that isn't a credit."""
    if benefit_id is None:
        return
    row = conn.execute("SELECT account_id, account_type, amount_cents FROM v_ledger WHERE id = ?", (transaction_id,)).fetchone()
    if row is None:
        return  # the caller reports the unknown transaction
    if row["account_type"] != "credit" or row["amount_cents"] <= 0:
        raise InvalidBenefit("Only money back on a credit card can count toward a benefit")
    if benefit_id == NONE:
        return
    product, _ = product_of(_card_account(conn, row["account_id"]))
    statement = {benefit.id for benefit in product.benefits if benefit.tracking == "statement"} if product else set()
    if benefit_id not in statement:
        raise InvalidBenefit("This card doesn't have that benefit")
