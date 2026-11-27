"""The cards whose benefits Fintrack knows, and those benefits, as the issuers describe them.

Issuers add credits, retire them and change their amounts, so the list is dated (AS_OF) and kept
up to date by hand. A benefit is tracked one of two ways:

  statement  it comes back as a statement credit, recognized by its description (`credit`);
             `merchants` finds the purchase a credit pays back, so that a credit posting weeks
             later still counts in the period of the purchase
  manual     it never reaches the statement (Uber Cash, DoorDash promos), or it is something to do
             (activating a quarter's categories), so the user marks it

Amounts are per period, in cents; None for something to do rather than money back. Patterns are
regular expressions, matched without regard to case against a transaction's bank description,
Plaid's name for it and the merchant name. No issuer publishes how its credits read on a
statement, so the patterns look for the brand next to the word "credit" rather than for exact
text, and the user can say which benefit a credit is when they miss.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

AS_OF = date(2026, 11, 26)
NONE = "none"  # a card with no benefits to track; a credit that is no benefit's

Cadence = Literal["monthly", "quarterly", "semiannual", "annual", "card_year"]
Tracking = Literal["statement", "manual"]


@dataclass(frozen=True)
class Benefit:
    key: str
    name: str
    cents: int | None
    cadence: Cadence  # card_year starts on the account anniversary; the others go by the calendar
    tracking: Tracking = "statement"
    credit: re.Pattern[str] | None = None  # how its statement credit reads
    merchants: re.Pattern[str] | None = None  # how a purchase it pays back reads
    enroll: bool = False  # enroll or activate with the issuer first
    note: str = ""
    month_cents: tuple[tuple[int, int], ...] = ()  # (month, cents): a month with a different amount
    changes: tuple[tuple[date, int], ...] = ()  # (from, cents): a new amount for periods starting then or later
    starts: date | None = None
    ends: date | None = None
    due_day: int | None = None  # something to do: by this day of the period's last month
    id: str = ""  # "<product>.<key>", filled in by the product


@dataclass(frozen=True)
class CardProduct:
    id: str
    issuer: str
    name: str
    detect: re.Pattern[str]  # the account's names, as the bank or the user gives them
    unless: re.Pattern[str] | None
    benefits: tuple[Benefit, ...]


def _re(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


def _credit(brand: str) -> str:
    """The brand and the word credit, in either order."""
    return rf"(?:{brand}).*\bcredits?\b|\bcredits?\b.*(?:{brand})"


# Each issuer by the name Plaid gives the institution.
ISSUERS = {
    "American Express": _re(r"american express|\bamex\b"),
    "Chase": _re(r"\bchase\b|jpmorgan"),
    "Bank of America": _re(r"bank of america|\bbofa\b"),
}

_CO_BRANDED = r"\bbusiness\b|\bcorporate\b|\bdelta\b|\bskymiles\b|\bhilton\b|\bmarriott\b|\bbonvoy\b"
_STREAMING = (
    r"\bdisney|\bhulu\b|\bespn|\bpeacock\b|\bparamount|\bnytimes\b|\bnew york times\b|\bnyt\b"
    r"|\bwsj\b|\bwall street journal\b|\bdow jones\b|\byoutube"
)
_AIRLINES = r"\bairlines?\b|\bair\W+lines\b|\bairways\b|\bjetblue\b"
_CLEAR = Benefit(
    "clear", "CLEAR+ credit", 21_900, "annual",
    credit=_re(_credit(r"\bclear\b|\bclearme\b|\balclear\b")),
    merchants=_re(r"\bclearme\b|\bclear\W*plus\b|\balclear\b|\bclear\b.*\bmembership\b"),
    note="A CLEAR+ membership paid with the card.",
)  # fmt: skip
_UBER_CASH = (
    "Added to your Uber account each month once the card is in the Uber app. It doesn't show on the statement, "
    "and it expires at the end of the month."
)
_RESY = dict(credit=_re(r"\bresy\b"), merchants=_re(r"\bresy\b"), enroll=True)
_DISNEY = dict(
    credit=_re(r"\bstreaming\W+credits?\b|" + _credit(r"\bdisney|\bhulu\b|\bespn")),
    merchants=_re(r"\bdisney|\bhulu\b|\bespn"),
    enroll=True,
    note="A Disney+, Hulu or ESPN subscription paid with the card.",
)
_FIVE_PERCENT = Benefit(
    "categories", "5% categories", None, "quarterly", "manual", due_day=14,
    note="Activate each quarter's 5% categories, on up to $1,500 of purchases, by the 14th of the quarter's last "
         "month; it then counts for the whole quarter.",
)  # fmt: skip
_AIRLINE_INCIDENTALS = dict(
    credit=_re(r"\bairline\W+incidental|" + _credit(_AIRLINES + r"|\bincidentals?\b")),
    merchants=_re(_AIRLINES),
    note="Seat upgrades, bag fees, in-flight purchases and airline lounge fees; not tickets.",
)


def _product(id: str, issuer: str, name: str, detect: str, *benefits: Benefit, unless: str | None = None) -> CardProduct:
    assert issuer in ISSUERS
    benefits = tuple(replace(benefit, id=f"{id}.{benefit.key}") for benefit in benefits)
    return CardProduct(id, issuer, name, _re(detect), _re(unless) if unless else None, benefits)


CATALOG: tuple[CardProduct, ...] = (
    _product(
        "amex_platinum", "American Express", "Platinum Card", r"\bplatinum\b",
        Benefit(
            "hotel", "Hotel credit", 30_000, "semiannual",
            credit=_re(_credit(r"\bhotels?\b|\bfhr\b")),
            merchants=_re(r"\bamex\W*travel\b|\bamerican express travel\b|\bfine hotels\b|\bhotel collection\b"),
            note="Prepaid Fine Hotels + Resorts, The Hotel Collection (2 nights or more) or Airbnb Luxe stays, "
                 "booked through Amex Travel.",
        ),
        Benefit("resy", "Resy credit", 10_000, "quarterly", **_RESY, note="U.S. Resy restaurants and other Resy purchases."),
        Benefit(
            "lululemon", "lululemon credit", 7_500, "quarterly",
            credit=_re(_credit(r"\blululemon\b")), merchants=_re(r"\blululemon\b"), enroll=True,
            note="U.S. lululemon stores (not outlets) and lululemon.com.",
        ),
        Benefit(
            "entertainment", "Digital entertainment credit", 2_500, "monthly",
            credit=_re(r"\bdigital\W+entertainment\b|" + _credit(r"\bentertainment\b|" + _STREAMING)),
            merchants=_re(_STREAMING), enroll=True,
            note="Disney+, Hulu, ESPN+, Peacock, Paramount+, The New York Times, The Wall Street Journal, "
                 "YouTube Premium or YouTube TV, billed directly.",
        ),
        Benefit("uber_cash", "Uber Cash", 1_500, "monthly", "manual", month_cents=((12, 3_500),),
                note="$35 in December. " + _UBER_CASH),
        Benefit(
            "uber_one", "Uber One credit", 12_000, "annual",
            credit=_re(r"\buber\W*one\b"), merchants=_re(r"\buber\W*one\b"), enroll=True,
            note="An auto-renewing Uber One membership paid with the card in the Uber app.",
        ),
        Benefit(
            "airline", "Airline fee credit", 20_000, "annual",
            credit=_re(_credit(_AIRLINES + r"|\bairline\W+fee\b|\bincidentals?\b")), merchants=_re(_AIRLINES), enroll=True,
            note="Incidental fees, such as checked bags and seat selection, on the one airline you select; not tickets.",
        ),
        _CLEAR,
        Benefit(
            "walmart", "Walmart+ credit", 1_295, "monthly",
            credit=_re(_credit(r"\bwalmart\b|\bwmt\b")),
            merchants=_re(r"\bwalmart\s*(?:\+|plus)|\bwmt\s*plus\b|\bwalmart\b.*\bmembership\b"), enroll=True,
            note="A monthly Walmart+ membership (not the yearly plan): $12.95 plus tax.",
        ),
        Benefit(
            "equinox", "Equinox credit", 30_000, "annual",
            credit=_re(_credit(r"\bequinox\b")), merchants=_re(r"\bequinox\b"), enroll=True,
            note="An Equinox club membership or Equinox+.",
        ),
        Benefit(
            "oura", "Oura Ring credit", 20_000, "annual",
            credit=_re(_credit(r"\boura\b|\bouraring\b")), merchants=_re(r"\boura\b|\bouraring\b"), enroll=True,
            note="An Oura Ring bought at ouraring.com; the membership doesn't count.",
        ),
        Benefit(
            "saks", "Saks credit", 5_000, "semiannual",
            credit=_re(_credit(r"\bsaks\b")), merchants=_re(r"\bsaks\b"), enroll=True, ends=date(2026, 6, 30),
            note="Ended on June 30, 2026.",
        ),
        unless=_CO_BRANDED,
    ),
    _product(
        "amex_gold", "American Express", "Gold Card", r"\bgold\b",
        Benefit("resy", "Resy credit", 5_000, "semiannual", **_RESY, note="U.S. Resy restaurants."),
        Benefit(
            "dining", "Dining credit", 1_000, "monthly",
            credit=_re(
                r"\bdining\W+credits?\b|"
                + _credit(r"\bgrubhub\b|\bseamless\b|\bcheesecake\b|\bfive guys\b|\bbuffalo wild wings\b|\bwonder\b"
                          r"|\bgoldbelly\b|\bwine\.com\b")
            ),
            merchants=_re(r"\bgrubhub\b|\bseamless\b|\bcheesecake\b|\bfive guys\b|\bbuffalo wild wings\b|\bwonder\b"),
            enroll=True,
            note="Grubhub (including Seamless), The Cheesecake Factory, Five Guys, Buffalo Wild Wings and Wonder.",
        ),
        Benefit(
            "dunkin", "Dunkin' credit", 700, "monthly",
            credit=_re(_credit(r"\bdunkin")), merchants=_re(r"\bdunkin"), enroll=True,
            note="U.S. Dunkin' shops, including reloading the Dunkin' app.",
        ),
        Benefit("uber_cash", "Uber Cash", 1_000, "monthly", "manual", note=_UBER_CASH),
        unless=_CO_BRANDED,
    ),
    _product("amex_green", "American Express", "Green Card", r"\bgreen\b", _CLEAR, unless=r"\bbusiness\b"),
    _product(
        "amex_blue_cash_preferred", "American Express", "Blue Cash Preferred", r"\bblue\W+cash\W+preferred\b",
        Benefit("disney", "Disney streaming credit", 1_000, "monthly", **_DISNEY),
    ),
    _product(
        "amex_blue_cash_everyday", "American Express", "Blue Cash Everyday", r"\bblue\W+cash\W+everyday\b",
        Benefit("disney", "Disney streaming credit", 700, "monthly", **_DISNEY),
        Benefit(
            "home_chef", "Home Chef credit", 1_500, "monthly",
            credit=_re(_credit(r"\bhome\W*chef\b")), merchants=_re(r"\bhome\W*chef\b"), enroll=True,
            note="An auto-renewing Home Chef meal kit subscription.",
        ),
    ),
    _product(
        "chase_sapphire_reserve", "Chase", "Sapphire Reserve", r"\bsapphire\W+reserve\b",
        Benefit("travel", "Travel credit", 30_000, "card_year", credit=_re(r"\btravel\W+credits?\b"),
                note="Applied automatically to the first $300 of travel each card year."),
        Benefit(
            "edit", "The Edit hotel credit", 50_000, "annual",
            credit=_re(r"\bthe\W+edit\b|" + _credit(r"\bedit\b")), merchants=_re(r"\bchase\W+travel\b|\bthe\W+edit\b"),
            note="Prepaid stays of 2 nights or more at The Edit, booked through Chase Travel: up to $250 a booking.",
        ),
        Benefit(
            "select_hotels", "Select hotels credit", 25_000, "annual",
            credit=_re(_credit(r"\bhotels?\b")), merchants=_re(r"\bchase\W+travel\b"),
            starts=date(2026, 1, 1), ends=date(2026, 12, 31),
            note="2026 only: prepaid stays of 2 nights or more at IHG, Montage, Pendry, Omni, Virgin, Minor or "
                 "Pan Pacific hotels, booked through Chase Travel.",
        ),
        Benefit(
            "dining", "Exclusive Tables dining credit", 15_000, "semiannual",
            credit=_re(r"\bexclusive\W+tables\b|\bdining\W+credits?\b|" + _credit(r"\bopentable\b|\bsapphire\b.*\bdining\b")),
            note="Sapphire Reserve Exclusive Tables restaurants on OpenTable.",
        ),
        Benefit(
            "stubhub", "StubHub credit", 15_000, "semiannual",
            credit=_re(_credit(r"\bstubhub\b|\bviagogo\b")), merchants=_re(r"\bstubhub\b|\bviagogo\b"), enroll=True,
            ends=date(2027, 12, 31), note="Tickets on StubHub or viagogo.",
        ),
        Benefit(
            "peloton", "Peloton credit", 1_000, "monthly",
            credit=_re(_credit(r"\bpeloton\b")), merchants=_re(r"\bpeloton\b"), enroll=True, ends=date(2027, 12, 31),
            note="A Peloton membership paid with the card.",
        ),
        Benefit(
            "doordash", "DoorDash promos", 2_500, "monthly", "manual", changes=((date(2026, 10, 1), 3_500),),
            note="In the DoorDash app, with DashPass: a $15 promo and two $10 promos on non-restaurant orders each month "
                 "($5 and two $10 until September 2026).",
        ),
        Benefit("lyft", "Lyft credit", 1_000, "monthly", "manual", ends=date(2027, 9, 30),
                note="In the Lyft app, once the card is your payment method there."),
        unless=r"\bbusiness\b",
    ),
    _product(
        "chase_sapphire_preferred", "Chase", "Sapphire Preferred", r"\bsapphire\W+preferred\b",
        Benefit(
            "hotel", "Chase Travel hotel credit", 10_000, "card_year",
            credit=_re(r"\btravel\W+credits?\b|" + _credit(r"\bhotels?\b")),
            note="Prepaid hotel stays booked through Chase Travel ($50 before June 15, 2026).",
        ),
        Benefit("doordash", "DoorDash promo", 1_000, "monthly", "manual",
                note="$10 off one non-restaurant order a month in the DoorDash app, with DashPass."),
    ),
    _product("chase_freedom_flex", "Chase", "Freedom Flex", r"\bfreedom\W+flex\b", _FIVE_PERCENT),
    _product("chase_freedom_unlimited", "Chase", "Freedom Unlimited", r"\bfreedom\W+unlimited\b"),
    _product("chase_freedom", "Chase", "Freedom", r"\bfreedom\b", _FIVE_PERCENT,
             unless=r"\bflex\b|\bunlimited\b|\brise\b|\bstudent\b"),
    _product(
        "boa_premium_rewards_elite", "Bank of America", "Premium Rewards Elite", r"\bpremium\W+rewards\W+elite\b",
        Benefit("airline", "Airline incidental credit", 30_000, "annual", **_AIRLINE_INCIDENTALS),
        Benefit("lifestyle", "Lifestyle credit", 15_000, "annual", credit=_re(_credit(r"\blifestyle\b")),
                note="Streaming, food delivery, fitness subscriptions and rideshare."),
    ),
    _product(
        "boa_premium_rewards", "Bank of America", "Premium Rewards", r"\bpremium\W+rewards\b",
        Benefit("airline", "Airline incidental credit", 10_000, "annual", **_AIRLINE_INCIDENTALS),
        unless=r"\belite\b",
    ),
    _product("boa_customized_cash", "Bank of America", "Customized Cash Rewards", r"\bcustomi[sz]ed\W+cash\b"),
    _product("boa_unlimited_cash", "Bank of America", "Unlimited Cash Rewards", r"\bunlimited\W+cash\b"),
    _product("boa_travel_rewards", "Bank of America", "Travel Rewards", r"\btravel\W+rewards\b", unless=r"\bpremium\b"),
)  # fmt: skip

BY_ID = {product.id: product for product in CATALOG}


def detect_product(institution: str | None, names: list[str | None]) -> CardProduct | None:
    """The product a card is, from its bank and its names; None when it isn't one Fintrack knows."""
    issuer = next((name for name, pattern in ISSUERS.items() if pattern.search(institution or "")), None)
    text = " · ".join(name for name in names if name)
    return next(
        (
            product
            for product in CATALOG
            if product.issuer == issuer and product.detect.search(text) and not (product.unless and product.unless.search(text))
        ),
        None,
    )
