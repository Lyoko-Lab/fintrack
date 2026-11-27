from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from ledger_fakes import add_account, add_txn
from plaid_fakes import FakePlaid

from fintrack.account_settings import InvalidSetting, edit_account
from fintrack.app import create_app
from fintrack.benefit_catalog import BY_ID, detect_product
from fintrack.benefits import InvalidBenefit, mark, periods, report
from fintrack.config import Settings
from fintrack.edits import edit_transaction
from fintrack.enrich import enrich_all

TODAY = date(2026, 11, 26)
PLATINUM = "amex_platinum"


def benefit(product: str, key: str):
    return next(b for b in BY_ID[product].benefits if b.key == key)


def card_of(result: dict[str, Any], account_id: int) -> dict[str, Any]:
    return next(card for card in result["cards"] if card["account_id"] == account_id)


def benefit_of(card: dict[str, Any], key: str) -> dict[str, Any]:
    return next(b for b in card["benefits"] if b["id"].endswith(f".{key}"))


def statuses(item: dict[str, Any]) -> list[str]:
    return [period["status"] for period in item["periods"]]


@pytest.mark.parametrize(
    ("institution", "names", "product"),
    [
        ("American Express", ["Platinum Card®"], "amex_platinum"),
        ("American Express", ["Business Platinum Card®"], None),
        ("American Express", ["Delta SkyMiles® Platinum Card"], None),
        ("American Express", ["American Express® Gold Card"], "amex_gold"),
        ("Chase", ["CREDIT CARD", "Chase Sapphire Reserve"], "chase_sapphire_reserve"),
        ("Chase", ["Chase Freedom"], "chase_freedom"),
        ("Chase", ["Freedom Unlimited"], "chase_freedom_unlimited"),
        ("Bank of America", ["Premium Rewards Elite"], "boa_premium_rewards_elite"),
        ("Bank of America", ["Bank of America Premium Rewards Visa Signature"], "boa_premium_rewards"),
        ("Capital One", ["Platinum"], None),  # not an issuer Fintrack knows
    ],
)
def test_a_card_is_recognized_by_its_bank_and_its_names(institution: str, names: list[str], product: str | None):
    found = detect_product(institution, names)
    assert (found.id if found else None) == product


def test_each_benefit_has_this_years_periods_on_its_own_cycle():
    uber = periods(benefit(PLATINUM, "uber_cash"), TODAY)
    assert [p.start.month for p in uber] == list(range(1, 13))
    assert [p.cents for p in uber][-2:] == [1_500, 3_500]  # more in December
    assert [(p.start, p.end) for p in periods(benefit(PLATINUM, "resy"), TODAY)][-1] == (date(2026, 10, 1), date(2026, 12, 31))
    assert len(periods(benefit(PLATINUM, "hotel"), TODAY)) == 2
    assert [(p.start, p.end) for p in periods(benefit(PLATINUM, "airline"), TODAY)] == [(date(2026, 1, 1), date(2026, 12, 31))]
    # A card year from the anniversary month: the one that has begun.
    travel = benefit("chase_sapphire_reserve", "travel")
    assert [(p.start, p.end) for p in periods(travel, TODAY, 3)] == [(date(2026, 3, 1), date(2027, 2, 28))]
    assert [(p.start, p.end) for p in periods(travel, TODAY, 12)] == [(date(2025, 12, 1), date(2026, 11, 30))]
    # Benefits that end, start, or change their amount.
    assert [p.start for p in periods(benefit(PLATINUM, "saks"), TODAY)] == [date(2026, 1, 1)]
    assert periods(benefit("chase_sapphire_reserve", "select_hotels"), date(2027, 1, 15)) == []
    doordash = periods(benefit("chase_sapphire_reserve", "doordash"), TODAY)
    assert [p.cents for p in doordash][8:10] == [2_500, 3_500]
    # Something to do is due before the period ends.
    assert periods(benefit("chase_freedom_flex", "categories"), TODAY)[-1].deadline == date(2026, 12, 14)


@pytest.fixture
def platinum(db: sqlite3.Connection) -> int:
    card = add_account(db, "Platinum Card®", "credit", mask="1001", institution="American Express")
    add_txn(db, card, 50_000, "2026-11-02", "ONLINE PAYMENT - THANK YOU")  # a payment, not a credit
    add_txn(db, card, -2_500, "2026-10-03", "NYTIMES*NYTDIGITAL", merchant="The New York Times")
    add_txn(db, card, 2_500, "2026-10-04", "PLATINUM DIGITAL ENTERTAINMENT CREDIT")
    add_txn(db, card, -1_599, "2026-11-05", "DISNEY PLUS", merchant="Disney+")
    add_txn(db, card, 1_599, "2026-11-07", "PLATINUM DIGITAL ENTERTAINMENT CREDIT")
    add_txn(db, card, -12_000, "2026-10-20", "LULULEMON ATHLETICA 0123", merchant="lululemon")
    add_txn(db, card, 7_500, "2026-10-22", "AMEX LULULEMON CREDIT")
    add_txn(db, card, 5_000, "2026-11-01", "LULULEMON ATHLETICA 0123", merchant="lululemon",
            pfc="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")  # fmt: skip  # a return: a refund, not the credit
    add_txn(db, card, 10_000, "2026-02-10", "PLATINUM RESY CREDIT")
    add_txn(db, card, 12_000, "2026-11-15", "PLATINUM RESY CREDIT")  # more than a quarter's amount
    enrich_all(db)
    return card


def test_statement_credits_count_toward_their_benefit_up_to_its_amount(db: sqlite3.Connection, platinum: int):
    card = card_of(report(db, TODAY), platinum)
    assert (card["product_id"], card["card_product"], card["detected_product_id"]) == (PLATINUM, None, PLATINUM)

    entertainment = benefit_of(card, "entertainment")
    assert [p["used_cents"] for p in entertainment["periods"]][9:11] == [2_500, 1_599]
    assert statuses(entertainment)[8:] == ["missed", "used", "open", "upcoming"]
    assert entertainment["current"]["start"] == "2026-11-01"
    # A return at lululemon is a refund; only the credit counts.
    lululemon = benefit_of(card, "lululemon")
    assert statuses(lululemon) == ["missed", "missed", "missed", "used"]
    resy = benefit_of(card, "resy")
    assert [p["used_cents"] for p in resy["periods"]] == [10_000, 0, 0, 10_000]
    assert statuses(resy) == ["used", "missed", "missed", "used"]
    assert (resy["value_cents"], resy["used_cents"], resy["missed_cents"], resy["left_cents"]) == (40_000, 20_000, 20_000, 0)
    # Nothing else counted: the payment is a transfer, and the refund isn't a credit.
    assert {credit["benefit_id"] for credit in card["credits"]} == {f"{PLATINUM}.{key}" for key in ("entertainment", "lululemon", "resy")}
    assert card["unrecognized"] == []


def test_a_late_credit_counts_in_the_period_of_the_purchase_it_pays_back(db: sqlite3.Connection):
    card = add_account(db, "Platinum Card®", "credit", institution="American Express")
    add_txn(db, card, -9_800, "2026-09-29", "LULULEMON ATHLETICA 0123")
    add_txn(db, card, 7_500, "2026-10-02", "AMEX LULULEMON CREDIT")  # pays back September's purchase
    add_txn(db, card, -1_295, "2026-06-14", "WALMART+ MEMBERSHIP")
    add_txn(db, card, -1_295, "2026-07-14", "WALMART+ MEMBERSHIP")
    add_txn(db, card, 1_295, "2026-07-16", "WALMART+ CREDIT")  # June's went unpaid; this is July's
    add_txn(db, card, 7_000, "2026-11-20", "PLATINUM CLEAR CREDIT")  # no purchase to be found: counts on its day
    enrich_all(db)

    found = card_of(report(db, TODAY), card)
    assert statuses(benefit_of(found, "lululemon"))[2:] == ["used", "open"]
    walmart = benefit_of(found, "walmart")
    assert [p["used_cents"] for p in walmart["periods"]][5:7] == [0, 1_295]
    assert benefit_of(found, "clear")["used_cents"] == 7_000
    credit = next(c for c in found["credits"] if c["benefit_id"].endswith(".lululemon"))
    assert (credit["date"], credit["counted_on"]) == ("2026-10-02", "2026-09-29")


def test_a_marked_period_counts_in_full(db: sqlite3.Connection, platinum: int):
    uber = f"{PLATINUM}.uber_cash"
    mark(db, platinum, uber, date(2026, 11, 1), True)
    mark(db, platinum, uber, date(2026, 11, 1), True)  # twice is still once
    mark(db, platinum, f"{PLATINUM}.lululemon", date(2026, 7, 1), True)  # a credit Fintrack didn't recognize

    card = card_of(report(db, TODAY), platinum)
    cash = benefit_of(card, "uber_cash")
    assert cash["current"]["status"] == "used" and cash["current"]["used_cents"] == 1_500
    # Months nobody marked may still have been used in the Uber app: not counted as missed.
    assert statuses(cash)[0] == "missed" and cash["missed_cents"] == 0
    assert statuses(benefit_of(card, "lululemon"))[2] == "used"

    mark(db, platinum, uber, date(2026, 11, 1), False)
    assert benefit_of(card_of(report(db, TODAY), platinum), "uber_cash")["current"]["status"] == "open"
    with pytest.raises(InvalidBenefit):
        mark(db, platinum, "chase_sapphire_reserve.lyft", date(2026, 11, 1), True)
    with pytest.raises(InvalidBenefit):
        mark(db, platinum, uber, date(2026, 11, 15), True)


def test_the_user_can_say_which_benefit_a_credit_is(db: sqlite3.Connection, platinum: int):
    credit = add_txn(db, platinum, 30_000, "2026-08-03", "AMEX STATEMENT CREDIT")
    enrich_all(db)
    card = card_of(report(db, TODAY), platinum)
    assert [row["id"] for row in card["unrecognized"]] == [credit]

    edit_transaction(db, credit, {"benefit_id": f"{PLATINUM}.equinox"})
    card = card_of(report(db, TODAY), platinum)
    assert benefit_of(card, "equinox")["used_cents"] == 30_000
    assert next(c for c in card["credits"] if c["id"] == credit)["assigned"] is True
    assert card["unrecognized"] == []

    # Not a benefit at all: it leaves both lists.
    resy = next(c["id"] for c in card["credits"] if c["benefit_id"].endswith(".resy"))
    edit_transaction(db, resy, {"benefit_id": "none"})
    edit_transaction(db, credit, {"benefit_id": None})
    card = card_of(report(db, TODAY), platinum)
    assert benefit_of(card, "resy")["used_cents"] == 10_000
    assert [row["id"] for row in card["unrecognized"]] == [credit]

    purchase = add_txn(db, platinum, -4_000, "2026-11-20", "EQUINOX")
    for transaction_id, benefit_id in [
        (credit, "chase_sapphire_reserve.travel"),  # another card's
        (credit, f"{PLATINUM}.uber_cash"),  # never on the statement
        (purchase, f"{PLATINUM}.equinox"),  # not money back
    ]:
        with pytest.raises(InvalidBenefit):
            edit_transaction(db, transaction_id, {"benefit_id": benefit_id})


def test_a_credits_benefit_stays_with_it_when_it_posts(db: sqlite3.Connection, platinum: int):
    pending = add_txn(db, platinum, 30_000, "2026-08-03", "AMEX STATEMENT CREDIT", pending=True, external_id="p9")
    edit_transaction(db, pending, {"benefit_id": f"{PLATINUM}.equinox"})
    db.execute("UPDATE transactions SET removed_at = '2026-08-05T00:00:00Z' WHERE id = ?", (pending,))
    add_txn(db, platinum, 30_000, "2026-08-03", "AMEX STATEMENT CREDIT", posted="2026-08-05", pending_external_id="p9")
    enrich_all(db)

    assert benefit_of(card_of(report(db, TODAY), platinum), "equinox")["used_cents"] == 30_000


def test_the_card_year_comes_from_the_setting_or_the_annual_fee(db: sqlite3.Connection):
    card = add_account(db, "Sapphire Reserve", "credit", institution="Chase")
    add_txn(db, card, -79_500, "2026-03-12", "ANNUAL MEMBERSHIP FEE")
    add_txn(db, card, -42_000, "2026-04-01", "UNITED AIRLINES", pfc="TRAVEL_FLIGHTS")
    add_txn(db, card, 30_000, "2026-04-02", "TRAVEL CREDIT $300/YEAR")
    enrich_all(db)

    found = card_of(report(db, TODAY), card)
    assert found["card_year"] == {"month": 3, "source": "annual_fee", "start": "2026-03-01", "end": "2027-02-28"}
    assert benefit_of(found, "travel")["current"]["status"] == "used"

    edit_account(db, card, {"card_year_month": 7})
    found = card_of(report(db, TODAY), card)
    assert (found["card_year"]["source"], found["card_year"]["start"]) == ("setting", "2026-07-01")
    assert benefit_of(found, "travel")["used_cents"] == 0  # April's credit was in the year before

    other = add_account(db, "Sapphire Reserve", "credit", institution="Chase")
    assert card_of(report(db, TODAY), other)["card_year"]["source"] == "assumed"


def test_the_overview_is_reminded_of_what_ends_soon(db: sqlite3.Connection, platinum: int):
    add_account(db, "Freedom Flex", "credit", institution="Chase")
    spare = add_account(db, "Gold Card", "credit", institution="American Express")
    edit_account(db, spare, {"excluded": True})  # left out of totals, and of reminders
    enrich_all(db)

    result = report(db, TODAY)
    ending = [(item["benefit_id"].split(".", 1)[1], item["deadline"], item["left_cents"]) for item in result["ending"]]
    # The month's last days first, the most left first among them.
    assert ending[:3] == [("uber_cash", "2026-11-30", 1_500), ("walmart", "2026-11-30", 1_295), ("entertainment", "2026-11-30", 901)]
    assert ending[3] == ("categories", "2026-12-14", None)  # Freedom Flex: activate by the 14th
    assert ("hotel", "2026-12-31", 30_000) in ending  # half a year: six weeks ahead
    assert not any(item["account_id"] == spare for item in result["ending"])
    assert result["totals"] == card_of(result, platinum)["totals"]  # Freedom Flex has no dollar amounts; Gold is left out
    # Two weeks earlier, nothing is close enough yet.
    assert report(db, date(2026, 11, 10))["ending"] == []


def test_the_card_can_be_chosen_by_hand(db: sqlite3.Connection, platinum: int):
    edit_account(db, platinum, {"card_product": "amex_gold"})
    card = card_of(report(db, TODAY), platinum)
    assert (card["product_id"], card["detected_product_id"]) == ("amex_gold", PLATINUM)

    edit_account(db, platinum, {"card_product": "none"})
    result = report(db, TODAY)
    assert result["cards"] == [] and result["untracked"][0]["card_product"] == "none"

    edit_account(db, platinum, {"card_product": None})
    assert card_of(report(db, TODAY), platinum)["product_id"] == PLATINUM
    assert db.execute("SELECT COUNT(*) FROM account_settings").fetchone()[0] == 0

    checking = add_account(db, "Adv Plus Banking", "depository")
    for account_id, changes in [
        (platinum, {"card_product": "amex_centurion"}),
        (platinum, {"card_year_month": 13}),
        (checking, {"card_product": PLATINUM}),
    ]:
        with pytest.raises(InvalidSetting):
            edit_account(db, account_id, changes)


def test_benefits_through_the_api(settings: Settings, plaid: FakePlaid, db: sqlite3.Connection, platinum: int):
    api = TestClient(create_app(settings, plaid_factory=plaid.client, run_scheduler=False), base_url="http://127.0.0.1")

    result = api.get("/api/benefits").json()
    assert [card["product_name"] for card in result["cards"]] == ["Platinum Card"]
    assert {"id": PLATINUM, "issuer": "American Express", "name": "Platinum Card", "benefits": 12} in result["products"]

    body = {"account_id": platinum, "benefit_id": f"{PLATINUM}.uber_cash", "period_start": "2026-11-01", "used": True}
    assert api.post("/api/benefits/marks", json=body).status_code == 204
    assert api.post("/api/benefits/marks", json={**body, "benefit_id": "amex_gold.dunkin"}).status_code == 422
    assert api.post("/api/benefits/marks", json={**body, "account_id": 9999}).status_code == 404

    credit = add_txn(db, platinum, 30_000, "2026-08-03", "AMEX STATEMENT CREDIT")
    assert api.patch(f"/api/transactions/{credit}", json={"benefit_id": f"{PLATINUM}.equinox"}).status_code == 200
    assert api.patch(f"/api/transactions/{credit}", json={"benefit_id": "amex_gold.dunkin"}).status_code == 422
    assert api.patch(f"/api/accounts/{platinum}", json={"card_product": "bogus"}).status_code == 422
    edited = api.patch(f"/api/accounts/{platinum}", json={"card_year_month": 4}).json()
    assert (edited["card_product"], edited["card_year_month"]) == (None, 4)
