"""Fill a separate database with two years of made-up transactions, for building and checking the UI.

Real data never enters a development session (CLAUDE.md), so screens are checked against
this instead. It only ever writes .dev-data/fintrack-sandbox.db:

    uv run python scripts/seed_demo.py
    FINTRACK_ENV=sandbox FINTRACK_DATA_DIR=.dev-data FINTRACK_PORT=8788 uv run fintrack serve

(.claude/launch.json has the second command as `fintrack-demo`.) The banks, people and
merchants are invented or generic; the items use provider "demo", so nothing tries to sync them.
"""

from __future__ import annotations

import random
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from fintrack.config import REPO_ROOT, Settings
from fintrack.db import open_db, transaction, utcnow
from fintrack.enrich import enrich_all

DEMO_DIR = REPO_ROOT / ".dev-data"
DAYS = 730
OPENING_CHECKING_BALANCE = 800_000

# institution → [(key, account name, mask, type, subtype)]
INSTITUTIONS = {
    "Northwind Bank": [
        ("checking", "Everyday Checking", "0101", "depository", "checking"),
        ("rewards", "Rewards Card", "0202", "credit", "credit card"),
    ],
    "Contoso Card": [
        ("dining", "Dining Card", "0303", "credit", "credit card"),
        ("travel", "Travel Card", "0404", "credit", "credit card"),
        ("grocery", "Grocery Card", "0505", "credit", "credit card"),
    ],
    "Fabrikam Express": [
        ("online", "Online Card", "0606", "credit", "credit card"),
        ("spare", "Spare Card", "0707", "credit", "credit card"),
        ("hotel", "Hotel Card", "0808", "credit", "credit card"),
    ],
}
# How each bank's checking account describes paying that bank's cards.
CARD_PAYMENT = {
    "Northwind Bank": "NORTHWIND CREDIT CRD DES:AUTOPAY ID:000000",
    "Contoso Card": "CONTOSO CARD SERVICES DES:EPAY ID:000000",
    "Fabrikam Express": "FABRIKAM EXPRESS DES:ACH PMT ID:000000",
}
# Statements close at month end and are due on this day of the next month. Cards are paid in
# full on the due day, except the spare card, which is paid the day after its statement closes,
# and the rewards card, whose autopay pays a few days before the due date.
DUE_DAY = {"rewards": 22, "dining": 15, "travel": 15, "grocery": 15, "online": 5, "spare": 5, "hotel": 25}
PAID_EARLY = {"spare"}
AUTOPAY_DAYS_EARLY = {"rewards": 9}
# Banks whose statements come without their issue date, as Bank of America's do.
UNDATED_STATEMENTS = {"Northwind Bank"}
CREDIT_LIMIT = {
    "rewards": 1_000_000, "dining": 800_000, "travel": 1_500_000, "grocery": 600_000, "online": 1_200_000, "spare": 300_000,
    "hotel": 2_000_000,
}  # fmt: skip
# Which card each made-up card is, for its benefits: these banks aren't issuers Fintrack recognizes,
# so the cards are chosen as a user would on the Benefits page. The grocery card is left unrecognized.
CARD_PRODUCTS = {
    "online": "amex_platinum",
    "spare": "amex_gold",
    "travel": "chase_sapphire_reserve",
    "dining": "chase_freedom_flex",
    "rewards": "boa_premium_rewards",
    "hotel": "amex_hilton_aspire",  # statement credits, a free night each card year, and free nights for spending
}
# Benefits marked used by hand in this year's past periods, but for the ones starting in the months
# listed: credits that never reach a statement and that no purchase shows (DoorDash promos are
# chosen at checkout), and Freedom Flex's quarterly activation. Uber Cash and the Lyft credit show
# in the Uber Eats orders and Lyft rides. (card, benefit) → (months between periods, months left unmarked)
MARKED = {
    ("travel", "chase_sapphire_reserve.doordash"): (1, (2, 6)),
    ("dining", "chase_freedom_flex.categories"): (3, (4,)),
}
# What the user said about months of Uber Cash: March's was used on a ride it paid in full, so no
# purchase shows it; October's Platinum Uber Cash wasn't, though the Gold's Uber Eats order would
# say so. (card, benefit, month, used)
SAID = [("spare", "amex_gold.uber_cash", 3, 1), ("online", "amex_platinum.uber_cash", 10, 0)]

Row = tuple[str, int, date, str, str | None, str | None]
# account key, statement date, amount owed, minimum payment, due date, last payment (cents, date)
Statement = tuple[str, date, int, int, date, tuple[int, date] | None]


def generate(today: date, rng: random.Random) -> tuple[list[Row], list[Statement]]:
    """(account key, cents, date, bank description, merchant, Plaid category) for every made-up
    transaction, and each card's latest statement."""
    rows: list[Row] = []

    def add(key: str, cents: int, day: date, text: str, merchant: str | None = None, pfc: str | None = None) -> None:
        rows.append((key, cents, day, text, merchant, pfc))

    def pick(options: list[tuple[str, str, str]]) -> tuple[str, str, str]:
        return options[rng.randrange(len(options))]

    start = today - timedelta(days=DAYS)
    trips = {date(year, month, day) for year in range(start.year, today.year + 1) for month, day in ((3, 12), (6, 21), (9, 6), (12, 20))}
    day = start
    while day <= today:
        weekend = day.weekday() >= 5
        if day.weekday() == 4 and (day - date(2024, 1, 5)).days % 14 == 0:
            add("checking", 385_000, day, "NORTHWIND LABS DES:PAYROLL ID:000000 INDN:ALEX SAMPLE PPD", None, "INCOME_WAGES")
        if day.day == 1:
            add("checking", -260_000, day, "OAK STREET APTS DES:RENT ID:000000", "Oak Street Apartments", "RENT_AND_UTILITIES_RENT")
            add("rewards", -7_499, day, "COMCAST CABLE COMM", "Comcast", "RENT_AND_UTILITIES_INTERNET_AND_CABLE")
            add("rewards", -1_549, day, "NETFLIX.COM", "Netflix", "ENTERTAINMENT_TV_AND_MOVIES")
        if day.day == 3:
            add("rewards", -21_500, day, "BAYSIDE FITNESS CLUB", "Bayside Fitness", "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS")
        if day.day == 12:
            winter = day.month in (11, 12, 1, 2)
            add("rewards", -rng.randint(11_000, 19_000) if winter else -rng.randint(6_000, 11_000), day,
                "CITY POWER & GAS", "City Power & Gas", "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")  # fmt: skip
        if day.day == 18:
            add("rewards", -5_500, day, "MOBILE CARRIER AUTOPAY", "Mobile Carrier", "RENT_AND_UTILITIES_TELEPHONE")
        if day.day == 28:
            add("online", -1_199, day, "SPOTIFY USA", "Spotify", "ENTERTAINMENT_MUSIC_AND_AUDIO")
        if (day + timedelta(days=1)).day == 1:
            add("checking", rng.randint(150, 650), day, "INTEREST EARNED", None, "INCOME_INTEREST_EARNED")
        if day.month == 4 and day.day == 15:
            add("checking", rng.randint(80_000, 200_000), day, "IRS TREAS 310 TAX REF", None, "INCOME_TAX_REFUND")

        if not weekend and rng.random() < 0.6:
            name, merchant, pfc = pick([("BLUE BOTTLE COFFEE", "Blue Bottle Coffee", "FOOD_AND_DRINK_COFFEE"),
                                        ("STARBUCKS STORE 01234", "Starbucks", "FOOD_AND_DRINK_COFFEE")])  # fmt: skip
            add("dining", -rng.randint(450, 850), day, name, merchant, pfc)
        if rng.random() < (0.5 if weekend else 0.3):
            name, merchant, pfc = pick([("SWEETGREEN 123", "Sweetgreen", "FOOD_AND_DRINK_RESTAURANT"),
                                        ("HARBOR NOODLE HOUSE", "Harbor Noodle House", "FOOD_AND_DRINK_RESTAURANT"),
                                        ("CHIPOTLE 2210", "Chipotle", "FOOD_AND_DRINK_FAST_FOOD"),
                                        ("GREEN TABLE BISTRO", "Green Table Bistro", "FOOD_AND_DRINK_RESTAURANT")])  # fmt: skip
            add("dining", -rng.randint(1_400, 9_500), day, name, merchant, pfc)
        if weekend and rng.random() < 0.7:
            name, merchant, pfc = pick([("WHOLE FOODS MARKET", "Whole Foods Market", "FOOD_AND_DRINK_GROCERIES"),
                                        ("TRADER JOE S #123", "Trader Joe's", "FOOD_AND_DRINK_GROCERIES"),
                                        ("SAFEWAY #0456", "Safeway", "FOOD_AND_DRINK_GROCERIES")])  # fmt: skip
            add("grocery", -rng.randint(4_500, 18_000), day, name, merchant, pfc)
        if rng.random() < 0.25:
            name, merchant, pfc = pick([("UBER *TRIP", "Uber", "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
                                        ("LYFT *RIDE", "Lyft", "TRANSPORTATION_TAXIS_AND_RIDE_SHARES")])  # fmt: skip
            add("travel", -rng.randint(900, 4_500), day, name, merchant, pfc)
        if rng.random() < (0.5 if day.month == 12 else 0.2):
            name, merchant, pfc = pick([("AMAZON MKTPL*AB12CD", "Amazon", "GENERAL_MERCHANDISE_ONLINE_MARKETPLACES"),
                                        ("TARGET 00012345", "Target", "GENERAL_MERCHANDISE_SUPERSTORES"),
                                        ("UNIQLO USA", "Uniqlo", "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")])  # fmt: skip
            add("online", -rng.randint(1_200, 30_000 if day.month == 12 else 15_000), day, name, merchant, pfc)
        if rng.random() < 0.02:
            add("online", rng.randint(1_500, 6_000), day, "AMAZON MKTPL REFUND", "Amazon", "GENERAL_MERCHANDISE_ONLINE_MARKETPLACES")
        if rng.random() < 0.06:
            add("travel", -rng.randint(3_500, 7_000), day, "SHELL OIL 57444", "Shell", "TRANSPORTATION_GAS")
        if rng.random() < 0.01:
            add("rewards", -rng.randint(2_500, 25_000), day, "BAYVIEW MEDICAL GROUP", "Bayview Medical", "MEDICAL_PRIMARY_CARE")
        if rng.random() < 0.04:
            add("checking", -rng.randint(1_500, 6_000), day, "VENMO PAYMENT 1023456789")
        if rng.random() < 0.03:
            add("checking", rng.randint(2_000, 8_000), day, "Zelle payment from SAM SAMPLE Conf# demo")
        if rng.random() < 0.01:
            add("spare", -rng.randint(800, 4_000), day, "CORNER BOOKSHOP", "Corner Bookshop", "GENERAL_MERCHANDISE_BOOKSTORES_AND_NEWSSTANDS")
        if day in trips:
            add("travel", -rng.randint(28_000, 72_000), day - timedelta(days=21), "UNITED AIRLINES 0162", "United Airlines", "TRAVEL_FLIGHTS")
            add("travel", -rng.randint(45_000, 140_000), day + timedelta(days=4), "HARBORVIEW HOTEL", "Harborview Hotel", "TRAVEL_LODGING")
        day += timedelta(days=1)

    # Card benefits: purchases a card's credits pay back, and the credits a few days later, used in
    # some periods and left in others. One September purchase is paid back in October, and one
    # credit matches none of the card's benefits, as happens with real statements.
    for year in range(start.year, today.year + 1):
        for month in range(1, 13):
            first = date(year, month, 1)
            add("online", -1_599, first.replace(day=5), "DISNEY PLUS", "Disney+", "ENTERTAINMENT_TV_AND_MOVIES")
            if month not in (2, 8):
                add("online", 1_599, first.replace(day=7), "PLATINUM DIGITAL ENTERTAINMENT CREDIT")
            add("online", -999, first.replace(day=9), "UBER ONE MEMBERSHIP", "Uber One", "TRANSPORTATION_TAXIS_AND_RIDE_SHARES")
            add("online", 999, first.replace(day=10), "PLATINUM UBER ONE CREDIT")
            if month not in (4, 9):
                add("spare", -rng.randint(1_400, 3_200), first.replace(day=12), "GRUBHUB*ORDER", "Grubhub", "FOOD_AND_DRINK_RESTAURANT")
                add("spare", 1_000, first.replace(day=13), "AMEX DINING CREDIT")
            if month not in (3, 7):  # Uber Cash comes off an Uber Eats order paid with an Amex card
                add("spare", -(1_850 + 140 * (month % 5)), first.replace(day=17), "UBER *EATS", "Uber Eats",
                    "FOOD_AND_DRINK_RESTAURANT")  # fmt: skip
            # The hotel card: bills and travel, toward its free nights for spending.
            add("hotel", -(14_500 + 900 * (month % 4)), first.replace(day=20), "HARBOR MUTUAL INSURANCE", "Harbor Mutual",
                "GENERAL_SERVICES_INSURANCE")  # fmt: skip
            add("hotel", -(52_000 + 4_000 * (month % 3)), first.replace(day=23), "BRIGHTLINE HOME SERVICES", "Brightline",
                "HOME_IMPROVEMENT_REPAIR_AND_MAINTENANCE")  # fmt: skip
            if month % 3 == 2:
                add("hotel", -(38_000 + 6_000 * (month % 5)), first.replace(day=14), "DELTA AIR LINES", "Delta Air Lines",
                    "TRAVEL_FLIGHTS")  # fmt: skip
            if month in (5, 8, 11):
                add("hotel", -(61_000 + 7_000 * (month % 4)), first.replace(day=6), "HILTON GARDEN INN", "Hilton", "TRAVEL_LODGING")
        for key, cents, (month, day_of_month), text, merchant, pfc in [
            ("online", -20_900, (1, 15), "CLEARME.COM", "CLEAR", "TRAVEL_OTHER_TRAVEL"),
            ("online", 20_900, (1, 17), "PLATINUM CLEAR PLUS CREDIT", None, None),
            ("online", 10_000, (2, 20), "PLATINUM RESY CREDIT", None, None),
            ("online", -9_800, (3, 10), "LULULEMON ATHLETICA 0123", "lululemon", "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
            ("online", 7_500, (3, 12), "AMEX LULULEMON CREDIT", None, None),
            ("online", -68_000, (4, 3), "AMEX TRAVEL FINE HOTELS", "Amex Travel", "TRAVEL_LODGING"),
            ("online", 30_000, (4, 8), "PLATINUM HOTEL CREDIT", None, None),
            ("online", 10_000, (5, 22), "PLATINUM RESY CREDIT", None, None),
            ("online", -4_000, (6, 21), "UNITED AIRLINES BAG FEE", "United Airlines", "TRAVEL_FLIGHTS"),
            ("online", 4_000, (6, 24), "AMEX AIRLINE FEE CREDIT", None, None),
            ("online", 5_000, (8, 14), "AMEX STATEMENT CREDIT", None, None),
            ("online", -11_800, (9, 29), "LULULEMON ATHLETICA 0123", "lululemon", "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
            ("online", 7_500, (10, 2), "AMEX LULULEMON CREDIT", None, None),
            ("spare", 5_000, (3, 6), "AMEX RESY CREDIT", None, None),
            ("travel", -79_500, (3, 12), "ANNUAL MEMBERSHIP FEE", None, "BANK_FEES_OTHER_BANK_FEES"),
            ("travel", 15_000, (5, 16), "SAPPHIRE EXCLUSIVE TABLES DINING CREDIT", None, None),
            ("travel", 30_000, (6, 1), "TRAVEL CREDIT $300/YEAR", None, None),
            ("travel", -52_000, (6, 25), "CHASE TRAVEL THE EDIT", "Chase Travel", "TRAVEL_LODGING"),
            ("travel", 25_000, (6, 27), "THE EDIT HOTEL CREDIT", None, None),
            ("travel", -32_000, (8, 10), "STUBHUB", "StubHub", "ENTERTAINMENT_SPORTING_EVENTS_AMUSEMENT_PARKS_AND_MUSEUMS"),
            ("travel", 15_000, (8, 12), "STUBHUB CREDIT", None, None),
            ("rewards", -3_500, (9, 7), "UNITED AIRLINES BAG FEE", "United Airlines", "TRAVEL_FLIGHTS"),
            ("rewards", 3_500, (9, 9), "AIRLINE INCIDENTAL STATEMENT CREDIT", None, None),
            # The hotel card's annual fee dates its card year from February. The first half's resort
            # credit is used and the second's isn't yet; the third quarter's flight went without one.
            ("hotel", -55_000, (2, 3), "ANNUAL MEMBERSHIP FEE", None, "BANK_FEES_OTHER_BANK_FEES"),
            ("hotel", 5_000, (2, 16), "AMEX FLIGHT CREDIT", None, None),
            ("hotel", -84_000, (3, 6), "HILTON HAWAIIAN VILLAGE RESORT", "Hilton", "TRAVEL_LODGING"),
            ("hotel", 20_000, (3, 9), "HILTON RESORT CREDIT", None, None),
            ("hotel", 5_000, (5, 16), "AMEX FLIGHT CREDIT", None, None),
            ("hotel", 5_000, (11, 16), "AMEX FLIGHT CREDIT", None, None),
        ]:
            add(key, cents, date(year, month, day_of_month), text, merchant, pfc)

    # Each month's statement is paid in full from checking, on the due day (see DUE_DAY).
    owed: dict[tuple[str, int, int], int] = defaultdict(int)
    for key, cents, day, *_ in rows:
        if key != "checking":
            owed[(key, day.year, day.month)] -= cents
    institution_of = {key: name for name, accounts in INSTITUTIONS.items() for key, *_ in accounts}
    last_payment: dict[str, tuple[int, date]] = {}
    for (key, year, month), amount in sorted(owed.items(), key=lambda entry: entry[0][1:]):
        next_month = date(year + month // 12, month % 12 + 1, 1)
        paid_on = next_month if key in PAID_EARLY else next_month.replace(day=DUE_DAY[key]) - timedelta(days=AUTOPAY_DAYS_EARLY.get(key, 0))
        if amount > 0 and paid_on <= today:
            add("checking", -amount, paid_on, CARD_PAYMENT[institution_of[key]])
            add(key, amount, paid_on, "AUTOMATIC PAYMENT - THANK YOU")
            last_payment[key] = (amount, paid_on)

    # The latest statements closed at the end of last month and are due this month.
    closed = today.replace(day=1) - timedelta(days=1)
    statements: list[Statement] = []
    for key, due_day in DUE_DAY.items():
        amount = owed.get((key, closed.year, closed.month), 0)
        minimum = min(amount, max(2_500, round(amount * 0.02))) if amount > 0 else 0
        statements.append((key, closed, amount, minimum, today.replace(day=due_day), last_payment.get(key)))
    return [row for row in rows if start <= row[2] <= today], statements


def main() -> int:
    path = Settings(env="sandbox", data_dir=DEMO_DIR).db_path
    if path.exists():
        conn = open_db(path)
        foreign = conn.execute("SELECT COUNT(*) FROM items WHERE provider != 'demo'").fetchone()[0]
        conn.close()
        if foreign:
            print(f"{path} holds items that are not demo data; leaving it alone.", file=sys.stderr)
            return 1
        for suffix in ("", "-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)

    today = date.today()
    rows, statements = generate(today, random.Random(2026))
    conn = open_db(path)
    now = utcnow()
    with transaction(conn):
        ids: dict[str, int] = {}
        for institution, accounts in INSTITUTIONS.items():
            item_id = conn.execute(
                """
                INSERT INTO items (provider, external_id, institution_name, transactions_status, last_synced_at, created_at)
                VALUES ('demo', ?, ?, 'HISTORICAL_UPDATE_COMPLETE', ?, ?) RETURNING id
                """,
                (f"demo-{institution}", institution, now, now),
            ).fetchone()[0]
            for key, name, mask, type_, subtype in accounts:
                ids[key] = conn.execute(
                    """
                    INSERT INTO accounts (item_id, external_id, name, mask, type, subtype, currency, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'USD', ?) RETURNING id
                    """,
                    (item_id, f"demo-{key}", name, mask, type_, subtype, now),
                ).fetchone()[0]
        conn.executemany(
            """
            INSERT INTO transactions (account_id, external_id, pending, amount_cents, currency, transaction_date,
                                      posted_date, merchant_name, description, original_description, pfc_detailed,
                                      first_seen_at, updated_at)
            VALUES (?, ?, ?, ?, 'USD', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (ids[key], f"demo-{n}", int((today - day).days < 2), cents, day.isoformat(), day.isoformat(),
                 merchant, merchant or text, text, pfc, now, now)  # fmt: skip
                for n, (key, cents, day, text, merchant, pfc) in enumerate(rows)
            ],
        )
        # Balances: checking from an opening balance; a card owes whatever hasn't been paid yet.
        balances: dict[str, int] = defaultdict(int)
        for key, cents, *_ in rows:
            balances[key] += cents
        for key, account_id in ids.items():
            current = OPENING_CHECKING_BALANCE + balances[key] if key == "checking" else -balances[key]
            limit = CREDIT_LIMIT.get(key)
            conn.execute(
                "UPDATE accounts SET current_cents = ?, available_cents = ?, limit_cents = ?, balance_as_of = ? WHERE id = ?",
                (current, current if limit is None else limit - current, limit, today.isoformat(), account_id),
            )
        bank_of = {key: name for name, accounts in INSTITUTIONS.items() for key, *_ in accounts}
        conn.executemany(
            """
            INSERT INTO card_statements (account_id, statement_date, statement_cents, minimum_cents, due_date,
                                         last_payment_cents, last_payment_date, is_overdue, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            [
                (ids[key], None if bank_of[key] in UNDATED_STATEMENTS else closed.isoformat(), owed, minimum,
                 due.isoformat(), last[0] if last else None, last[1].isoformat() if last else None, now)  # fmt: skip
                for key, closed, owed, minimum, due, last in statements
            ],
        )
        conn.executemany(
            "INSERT INTO account_settings (account_id, card_product, updated_at) VALUES (?, ?, ?)",
            [(ids[key], product, now) for key, product in CARD_PRODUCTS.items()],
        )
        marks = [
            (ids[key], benefit, date(today.year, month, 1).isoformat(), 1, now)
            for (key, benefit), (step, unmarked) in MARKED.items()
            for month in range(1, 13, step)
            if month + step <= today.month and month not in unmarked  # periods that are over
        ] + [(ids[key], benefit, date(today.year, month, 1).isoformat(), used, now) for key, benefit, month, used in SAID if month < today.month]  # fmt: skip
        conn.executemany(
            "INSERT INTO benefit_marks (account_id, benefit_id, period_start, used, created_at) VALUES (?, ?, ?, ?, ?)", marks
        )
    enrich_all(conn)
    print(f"Wrote {len(rows)} made-up transactions to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
