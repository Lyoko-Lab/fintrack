"""The cards whose benefits Fintrack knows, and those benefits, as the issuers describe them.

Issuers add credits, retire them and change their amounts, so each card is dated (`as_of`: when
its terms were last checked against the issuer's own pages) and kept up to date by hand. A benefit
is tracked one of four ways:

  statement  it comes back as a statement credit, recognized by its description (`credit`);
             `merchants` finds the purchase a credit pays back, so that a credit posting weeks
             later still counts in the period of the purchase
  manual     it never reaches the statement (Uber Cash, TravelBank cash, DoorDash promos), or it is
             something to do (activating a quarter's categories), so the user marks it. A credit
             spent at checkout names its `merchants`: it comes off before the card is charged, so a
             purchase from them in a period shows it used (`any_card`: on any of the issuer's
             cards, as Uber Cash is spent with any Amex card), and the user marks one that wasn't
  award      a free night, a companion certificate or a promo code the issuer deposits each
             period; the user marks it once it is used
  spend      earned by spending: once the card's purchases in the period reach `spend`, its
             reward (a free night, a certificate, bonus points) is earned, counted from the ledger

Amounts are per period, in cents; None for something to do, an award or a reward for spending,
rather than money back. Periods follow the issuer's terms: the calendar (monthly, quarterly,
semiannual, annual) or the card year from the account anniversary (card_year). Patterns are regular
expressions, matched without regard to case against a transaction's bank description, Plaid's
name for it and the merchant name. No issuer publishes how its credits read on a statement, so the
patterns look for the brand next to the word "credit" rather than for exact text, and the user can
say which benefit a credit is when they miss.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

AS_OF = date(2026, 12, 19)  # the latest check: the co-branded cards, and the Sapphire Reserve again
_FIRST_CHECK = date(2026, 11, 26)
NONE = "none"  # a card with no benefits to track; a credit that is no benefit's

Cadence = Literal["monthly", "quarterly", "semiannual", "annual", "card_year"]
Tracking = Literal["statement", "manual", "award", "spend"]


@dataclass(frozen=True)
class Benefit:
    key: str
    name: str
    cents: int | None
    cadence: Cadence  # card_year starts on the account anniversary; the others go by the calendar
    tracking: Tracking = "statement"
    credit: re.Pattern[str] | None = None  # how its statement credit reads
    merchants: re.Pattern[str] | None = None  # how a purchase it pays back reads, or (manual) one it is spent on
    any_card: bool = False  # manual: spent with any of the issuer's cards, not only this one
    enroll: bool = False  # enroll or activate with the issuer first
    note: str = ""
    month_cents: tuple[tuple[int, int], ...] = ()  # (month, cents): a month with a different amount
    changes: tuple[tuple[date, int], ...] = ()  # (from, cents): a new amount for periods starting then or later
    starts: date | None = None
    ends: date | None = None
    due_day: int | None = None  # something to do: by this day of the period's last month
    spend: int | None = None  # a reward for spending: the purchases in the period that earn it, in cents
    id: str = ""  # "<product>.<key>", filled in by the product


@dataclass(frozen=True)
class CardProduct:
    id: str
    issuer: str
    name: str
    detect: re.Pattern[str]  # the account's names, as the bank or the user gives them
    unless: re.Pattern[str] | None
    benefits: tuple[Benefit, ...]
    as_of: date  # when its terms were last checked


def _re(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


def _credit(brand: str, unless: str | None = None) -> str:
    """The brand and the word credit, in either order; never in text with `unless` in it."""
    pattern = rf"(?:{brand}).*\bcredits?\b|\bcredits?\b.*(?:{brand})"
    return rf"^(?!.*(?:{unless})).*?(?:{pattern})" if unless else pattern


def _all(*words: str) -> str:
    """Names with every one of the words in them, in any order."""
    return "^" + "".join(rf"(?=.*(?:{word}))" for word in words)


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
_HILTON = (
    r"\bhilton\b|\bwaldorf\b|\bconrad\b|\bdoubletree\b|\bembassy\W+suites\b|\bhampton\W+inn\b|\bhomewood\W+suites\b"
    r"|\bhome2\b|\bcurio\b|\btapestry\b|\bcanopy\b|\bsignia\b|\blxr\b|\bmotto\b|\btempo\b"
)
_HYATT = r"\bhyatt\b|\bandaz\b|\balila\b|\bthompson\W+hotels?\b|\bmiraval\b"
_SOUTHWEST = r"\bsouthwest\b|\brapid\W+rewards\b"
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
# What a credit spent at checkout is spent on: rides and Eats orders, Lyft rides and Instacart
# orders, but not the memberships billed by the same names.
_UBER_TRIPS = _re(r"^(?!.*\buber\W*(?:one|pass)\b).*\buber\b")
_LYFT_RIDES = _re(r"^(?!.*\blyft\W*pink\b).*\blyft\b")
_INSTACART_ORDERS = _re(r"^(?!.*(?:\binstacart\s*(?:\+|plus\b)|\bmembership\b|\bsubscription\b)).*\binstacart\b")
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
_AIRLINE_PURCHASES = dict(credit=_re(_credit(_AIRLINES)), merchants=_re(_AIRLINES))
_HILTON_CREDIT = dict(
    credit=_re(_credit(r"\bhilton\b")),
    merchants=_re(_HILTON),
    note="Charged directly with a Hilton hotel, including room charges paid at checkout; not bookings through travel sites.",
)
_RIDESHARE = dict(credit=_re(_credit(r"\brideshare\b|\buber\b|\blyft\b")), merchants=_re(r"\buber\b(?!\W*eats)|\blyft\b"), enroll=True)
_DELTA_STAYS = dict(
    credit=_re(_credit(r"\bstays?\b")),
    merchants=_re(r"\bdelta\W*stays?\b"),
    note="New prepaid hotel or vacation rental bookings on Delta Stays; not Delta Vacations.",
)
_DELTA_RIDESHARE = "Uber, Lyft, Curb and Alto rides in the U.S.; not food delivery."
_CHASE_DOORDASH = Benefit(
    "doordash", "DoorDash promo", 1_000, "monthly", "manual", enroll=True,
    note="$10 off one non-restaurant order a month in the DoorDash app, with the DashPass that comes with the card "
         "(once a quarter instead if you activated DashPass before September 2026).",
)  # fmt: skip
_IHG_TRAVELBANK = Benefit(
    "travelbank", "United TravelBank cash", 2_500, "semiannual", "manual", enroll=True,
    note="$25 in United TravelBank around January 5 and July 5, once you register at ihg.com/united; each lasts "
         "about half a year.",
)  # fmt: skip


def _instacart(cents: int, credits: str) -> Benefit:
    # One credit comes off the month's first order on the card; one order doesn't use up several.
    return Benefit(
        "instacart", "Instacart credit", cents, "monthly", "manual", enroll=True,
        merchants=_INSTACART_ORDERS if cents == 1_000 else None,
        note=f"{credits} a month on Instacart orders of $10 or more, with the Instacart+ membership you activate with "
             "the card by December 31, 2027. It doesn't roll over.",
    )  # fmt: skip


def _ihg_airline(cents: int) -> Benefit:
    return Benefit(
        "airline", "Airline credit", cents, "annual", **_AIRLINE_PURCHASES, ends=date(2027, 12, 31),
        note=f"Once a calendar year, ${cents // 100} back after $250 or more of flights booked directly with an "
             "airline, through 2027.",
    )  # fmt: skip


def _ihg_dining(cents: int) -> Benefit:
    return Benefit(
        "dining", "Food & Beverage Reward", cents, "quarterly", "manual",
        note=f"A ${cents // 100} voucher in your IHG Rewards Wallet each quarter, for food and drink at IHG hotels; "
             "it expires at the end of the quarter.",
    )  # fmt: skip


def _united_rideshare(cents: int, december: int) -> Benefit:
    return Benefit(
        "rideshare", "Rideshare credit", cents, "monthly", **_RIDESHARE, month_cents=((12, december),),
        note=f"Rides paid with the card: ${cents // 100} a month, ${december // 100} in December; enroll each year.",
    )  # fmt: skip


def _avis(cents: int) -> Benefit:
    return Benefit(
        "avis", "Avis or Budget credit", cents, "card_year", "manual",
        note=f"${cents // 200} in United TravelBank for each of the first two Avis or Budget rentals of 2 days or more "
             "each card year, booked through MileagePlus Travel.",
    )  # fmt: skip


def _jsx(cents: int) -> Benefit:
    return Benefit("jsx", "JSX credit", cents, "card_year", credit=_re(_credit(r"\bjsx\b")), merchants=_re(r"\bjsx\b"),
                   note="Flights booked directly with JSX.")  # fmt: skip


def _farelock(cents: int) -> Benefit:
    return Benefit(
        "farelock", "FareLock credit", cents, "card_year",
        credit=_re(_credit(r"\bfare\W*lock\b")), merchants=_re(r"\bfare\W*lock\b"),
        note="Holding a United fare with FareLock.",
    )  # fmt: skip


def _renowned_hotels(cents: int) -> Benefit:
    return Benefit(
        "hotels", "Renowned Hotels credit", cents, "card_year",
        credit=_re(_credit(r"\brenowned\b|\bhotels?\b")), merchants=_re(r"\brenowned\b|\bunited\W+hotels?\b"),
        note="Prepaid (Pay Now) stays booked through Renowned Hotels & Resorts.",
    )  # fmt: skip


_UNITED_HOTELS = Benefit(
    "hotels", "United Hotels credit", 10_000, "card_year",
    credit=_re(_credit(r"\bhotels?\b")), merchants=_re(r"\bunited\W+hotels?\b"),
    note="$50 back on each of the first two prepaid (Pay Now) stays of $50 or more booked through United Hotels "
         "each card year.",
)  # fmt: skip


def _award(key: str, name: str, note: str) -> Benefit:
    """Something the issuer deposits each card year, such as a free night, for the user to use."""
    return Benefit(key, name, None, "card_year", "award", note=note)


def _for_spending(key: str, name: str, dollars: int, note: str, cadence: Cadence = "annual") -> Benefit:
    """A reward earned once the card's purchases in a calendar year (or card year) reach `dollars`."""
    return Benefit(key, name, None, cadence, "spend", spend=dollars * 100, note=note)


def _product(id: str, issuer: str, name: str, detect: str, *benefits: Benefit, unless: str | None = None,
             as_of: date = AS_OF) -> CardProduct:  # fmt: skip
    assert issuer in ISSUERS
    benefits = tuple(replace(benefit, id=f"{id}.{benefit.key}") for benefit in benefits)
    return CardProduct(id, issuer, name, _re(detect), _re(unless) if unless else None, benefits, as_of)


CATALOG: tuple[CardProduct, ...] = (
    # American Express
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
                merchants=_UBER_TRIPS, any_card=True, note="$35 in December. " + _UBER_CASH),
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
        unless=_CO_BRANDED, as_of=_FIRST_CHECK,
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
        Benefit("uber_cash", "Uber Cash", 1_000, "monthly", "manual", merchants=_UBER_TRIPS, any_card=True,
                note=_UBER_CASH),
        unless=_CO_BRANDED, as_of=_FIRST_CHECK,
    ),
    _product("amex_green", "American Express", "Green Card", r"\bgreen\b", _CLEAR, unless=r"\bbusiness\b",
             as_of=_FIRST_CHECK),
    _product(
        "amex_blue_cash_preferred", "American Express", "Blue Cash Preferred", r"\bblue\W+cash\W+preferred\b",
        Benefit("disney", "Disney streaming credit", 1_000, "monthly", **_DISNEY),
        as_of=_FIRST_CHECK,
    ),
    _product(
        "amex_blue_cash_everyday", "American Express", "Blue Cash Everyday", r"\bblue\W+cash\W+everyday\b",
        Benefit("disney", "Disney streaming credit", 700, "monthly", **_DISNEY),
        Benefit(
            "home_chef", "Home Chef credit", 1_500, "monthly",
            credit=_re(_credit(r"\bhome\W*chef\b")), merchants=_re(r"\bhome\W*chef\b"), enroll=True,
            note="An auto-renewing Home Chef meal kit subscription.",
        ),
        as_of=_FIRST_CHECK,
    ),
    _product(
        "amex_hilton_aspire", "American Express", "Hilton Honors Aspire", r"\baspire\b",
        Benefit(
            "resort", "Hilton Resort credit", 20_000, "semiannual",
            credit=_re(_credit(r"\bresorts?\b|\bhilton\b", unless=r"\bflights?\b|\bairlines?\b|\bclear\b")),
            merchants=_re(_HILTON),
            note="Charged directly with a participating Hilton Resort, including room charges paid at checkout; not "
                 "Advance Purchase or non-refundable rates.",
        ),
        Benefit(
            "flight", "Flight credit", 5_000, "quarterly",
            credit=_re(_credit(r"\bflights?\b|" + _AIRLINES)),
            merchants=_re(_AIRLINES + r"|\bamex\W*travel\b|\bamerican express travel\b"),
            note="Flights bought directly from an airline, or through AmexTravel.com or the Amex Travel app.",
        ),
        replace(_CLEAR, enroll=True),
        _award("free_night", "Annual Free Night Reward",
               "One each card membership year, sent 8 to 14 weeks after the card's renewal month; it expires a year "
               "after it is issued."),
        _for_spending("free_night_30k", "Free Night Reward at $30,000", 30_000,
                      "Earned once purchases on the card reach $30,000 in a calendar year, net of returns; it expires a "
                      "year after it is issued."),
        _for_spending("free_night_60k", "Second Free Night Reward at $60,000", 60_000,
                      "Earned once purchases on the card reach $60,000 in the same calendar year."),
    ),  # fmt: skip
    _product(
        "amex_hilton_surpass", "American Express", "Hilton Honors Surpass", r"\bsurpass\b|\bascend\b",
        Benefit("hilton", "Hilton credit", 5_000, "quarterly", **_HILTON_CREDIT),
        _for_spending("free_night", "Free Night Reward at $15,000", 15_000,
                      "Earned once purchases on the card reach $15,000 in a calendar year, net of returns; it expires a "
                      "year after it is issued."),
    ),  # fmt: skip
    _product(
        "amex_hilton_business", "American Express", "Hilton Honors Business", _all(r"\bhilton\b", r"\bbusiness\b"),
        Benefit("hilton", "Hilton credit", 6_000, "quarterly", **_HILTON_CREDIT),
    ),
    _product("amex_hilton_honors", "American Express", "Hilton Honors", r"\bhilton\b",
             unless=r"\baspire\b|\bsurpass\b|\bascend\b|\bbusiness\b"),
    _product(
        "amex_marriott_brilliant", "American Express", "Marriott Bonvoy Brilliant", r"\bbrilliant\b",
        Benefit(
            "dining", "Dining credit", 2_500, "monthly",
            credit=_re(r"\bdining\W+credits?\b|" + _credit(r"\bmarriott\b|\bbonvoy\b|\bbrilliant\b")),
            note="Restaurants worldwide; not bars, grocery stores, or a restaurant inside a hotel or another business.",
        ),
        _award("free_night", "Annual Free Night Award",
               "A night of up to 85,000 points each year after the card renews, deposited 8 to 12 weeks after the "
               "renewal month; it expires a year after it is issued."),
        _for_spending("earned_choice", "Earned Choice Award at $60,000", 60_000,
                      "Once purchases reach $60,000 in a calendar year: five Nightly Upgrade Awards, a Free Night Award "
                      "of up to 85,000 points, or 50,000 points. Choose by February 1 of the next year."),
    ),  # fmt: skip
    _product(
        "amex_marriott_bevy", "American Express", "Marriott Bonvoy Bevy", r"\bbevy\b",
        _for_spending("free_night", "Free Night Award at $15,000", 15_000,
                      "A night of up to 50,000 points once purchases reach $15,000 in a calendar year; it expires a year "
                      "after it is issued."),
    ),  # fmt: skip
    _product(
        "amex_marriott_business", "American Express", "Marriott Bonvoy Business",
        _all(r"\bmarriott\b|\bbonvoy\b", r"\bbusiness\b"),
        _award("free_night", "Annual Free Night Award",
               "A night of up to 35,000 points each year after the card renews, deposited 8 to 12 weeks after the "
               "renewal month; it expires a year after it is issued."),
        _for_spending("free_night_60k", "Free Night Award at $60,000", 60_000,
                      "A night of up to 35,000 points once purchases reach $60,000 in a calendar year; it expires a year "
                      "after it is issued."),
    ),  # fmt: skip
    _product(
        "amex_delta_reserve", "American Express", "Delta SkyMiles Reserve", _all(r"\bdelta\b|\bskymiles\b", r"\breserve\b"),
        Benefit("resy", "Resy credit", 2_000, "monthly", **_RESY,
                note="U.S. Resy restaurants, and Tock from September 15, 2026."),
        Benefit("rideshare", "Rideshare credit", 1_000, "monthly", **_RIDESHARE, note=_DELTA_RIDESHARE),
        Benefit("stays", "Delta Stays credit", 20_000, "annual", **_DELTA_STAYS),
        _award("companion", "Companion Certificate",
               "A round-trip companion ticket with a round-trip fare you buy with the card, available in the card's "
               "renewal month; book and fly by the date on the certificate."),
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    _product(
        "amex_delta_platinum", "American Express", "Delta SkyMiles Platinum",
        _all(r"\bdelta\b|\bskymiles\b", r"\bplatinum\b"),
        Benefit("resy", "Resy credit", 1_000, "monthly", **_RESY, note="U.S. Resy restaurants."),
        Benefit("rideshare", "Rideshare credit", 1_000, "monthly", **_RIDESHARE, note=_DELTA_RIDESHARE),
        Benefit("stays", "Delta Stays credit", 15_000, "annual", **_DELTA_STAYS),
        _award("companion", "Companion Certificate",
               "A round-trip companion ticket with a round-trip fare you buy with the card, available in the card's "
               "renewal month; book and fly by the date on the certificate."),
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    _product(
        "amex_delta_gold", "American Express", "Delta SkyMiles Gold", _all(r"\bdelta\b|\bskymiles\b", r"\bgold\b"),
        Benefit("stays", "Delta Stays credit", 10_000, "annual", **_DELTA_STAYS),
        Benefit("rideshare", "Rideshare credit", 1_000, "monthly", **_RIDESHARE,
                note=_DELTA_RIDESHARE + " Enrollment opens 12 months after the account is opened."),
        _for_spending("flight_credit", "$200 Delta flight credit at $10,000", 10_000,
                      "A $200 Delta eCredit once purchases reach $10,000 in a calendar year; it expires a year after it "
                      "is issued."),
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    # Chase
    _product(
        "chase_sapphire_reserve", "Chase", "Sapphire Reserve", r"\bsapphire\W+reserve\b",
        Benefit("travel", "Travel credit", 30_000, "card_year", credit=_re(r"\btravel\W+credits?\b"),
                note="Applied automatically to the first $300 of travel each card year: Chase counts it by account "
                     "anniversary year, unlike the card's other credits, which go by the calendar."),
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
        Benefit("lyft", "Lyft credit", 1_000, "monthly", "manual", ends=date(2027, 9, 30), merchants=_LYFT_RIDES,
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
        as_of=_FIRST_CHECK,
    ),
    _product("chase_freedom_flex", "Chase", "Freedom Flex", r"\bfreedom\W+flex\b", _FIVE_PERCENT, as_of=_FIRST_CHECK),
    _product("chase_freedom_unlimited", "Chase", "Freedom Unlimited", r"\bfreedom\W+unlimited\b", as_of=_FIRST_CHECK),
    _product("chase_freedom", "Chase", "Freedom", r"\bfreedom\b", _FIVE_PERCENT,
             unless=r"\bflex\b|\bunlimited\b|\brise\b|\bstudent\b", as_of=_FIRST_CHECK),
    _product(
        "chase_marriott_boundless", "Chase", "Marriott Bonvoy Boundless", r"\bboundless\b",
        Benefit(
            "airline", "Airline credit", 5_000, "semiannual", **_AIRLINE_PURCHASES, enroll=True, ends=date(2026, 12, 31),
            note="$50 back each half of 2026 after $250 bought directly from airlines; activate it once. Cards opened "
                 "from June 4, 2026 get it through June 2027 instead.",
        ),
        _award("free_night", "Annual Free Night Award",
               "A night of up to 35,000 points on each account anniversary, deposited within 8 weeks; it expires 12 "
               "months after that."),
        _CHASE_DOORDASH,
    ),  # fmt: skip
    _product(
        "chase_marriott_bountiful", "Chase", "Marriott Bonvoy Bountiful", r"\bbountiful\b",
        _for_spending("free_night", "Free Night Award at $15,000", 15_000,
                      "A night of up to 50,000 points once purchases reach $15,000 in a calendar year, deposited within "
                      "12 weeks; it expires 12 months after that."),
        _CHASE_DOORDASH,
    ),  # fmt: skip
    _product("chase_marriott_bold", "Chase", "Marriott Bonvoy Bold", r"\bbold\b", _CHASE_DOORDASH),
    _product(
        "chase_ihg_premier_select", "Chase", "IHG One Rewards Premier Select", r"\bpremier\W+select\b",
        _award("free_night", "Anniversary Free Night",
               "A night of up to 60,000 points on each account anniversary; stay within 12 months."),
        _for_spending("free_night_40k", "Free Night at $40,000", 40_000,
                      "A night of up to 60,000 points once purchases reach $40,000 in a calendar year; stay within 12 "
                      "months."),
        _for_spending("points_15k", "20,000 bonus points at $15,000", 15_000,
                      "20,000 bonus points once purchases reach $15,000 in a calendar year."),
        _ihg_airline(20_000),
        _ihg_dining(7_500),
        _IHG_TRAVELBANK,
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
    ),  # fmt: skip
    _product(
        "chase_ihg_business", "Chase", "IHG One Rewards Business", _all(r"\bihg\b", r"\bbusiness\b"),
        _award("free_night", "Anniversary Free Night",
               "A night of up to 50,000 points on each account anniversary; stay within 12 months."),
        _for_spending("free_night_60k", "Free Night at $60,000", 60_000,
                      "A night of up to 50,000 points once purchases reach $60,000 in a calendar year; stay within 12 "
                      "months."),
        _for_spending("points_25k", "20,000 bonus points at $25,000", 25_000,
                      "20,000 bonus points once purchases reach $25,000 in a calendar year."),
        _ihg_airline(10_000),
        Benefit("expensify", "Expensify credit", 10_000, "annual", credit=_re(_credit(r"\bexpensify\b")),
                merchants=_re(r"\bexpensify\b"), note="An Expensify subscription paid with the card."),
        _ihg_dining(2_500),
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
    ),  # fmt: skip
    _product(
        "chase_ihg_premier", "Chase", "IHG One Rewards Premier", _all(r"\bihg\b", r"\bpremier\b"),
        _award("free_night", "Anniversary Free Night",
               "A night of up to 50,000 points on each account anniversary; stay within 12 months."),
        _for_spending("points_15k", "15,000 bonus points at $15,000", 15_000,
                      "15,000 bonus points, 5 elite night credits and Platinum Elite status once purchases reach $15,000 "
                      "in a calendar year."),
        _ihg_airline(10_000),
        _ihg_dining(2_500),
        _IHG_TRAVELBANK,
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
        unless=r"\bselect\b|\bbusiness\b",
    ),  # fmt: skip
    _product(
        "chase_ihg_traveler", "Chase", "IHG One Rewards Traveler", r"\bihg\b",
        _for_spending("points_15k", "10,000 bonus points at $15,000", 15_000,
                      "10,000 bonus points once purchases reach $15,000 in a calendar year."),
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
        unless=r"\bpremier\b|\bbusiness\b",
    ),  # fmt: skip
    _product(
        "chase_hyatt_business", "Chase", "World of Hyatt Business", _all(r"\bhyatt\b", r"\bbusiness\b"),
        Benefit("hyatt", "Hyatt credit", 10_000, "card_year", credit=_re(_credit(r"\bhyatt\b")), merchants=_re(_HYATT),
                note="$50 back twice each card year, on Hyatt purchases of $50 or more."),
        _CHASE_DOORDASH,
    ),  # fmt: skip
    _product(
        "chase_hyatt", "Chase", "World of Hyatt", r"\bhyatt\b",
        _award("free_night", "Anniversary Free Night",
               "A night at a Category 1–4 Hyatt hotel on each account anniversary, deposited within 10 weeks; stay "
               "within 12 months."),
        _for_spending("free_night_15k", "Free Night at $15,000", 15_000,
                      "A Category 1–4 night once purchases reach $15,000 in a calendar year, net of returns; stay within "
                      "12 months."),
        _CHASE_DOORDASH,
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    _product(
        "chase_united_club_business", "Chase", "United Club Business", _all(r"\bclub\b", r"\bbusiness\b"),
        _renowned_hotels(20_000),
        _united_rideshare(1_200, 1_800),
        _avis(10_000),
        _jsx(20_000),
        _farelock(5_000),
        _instacart(2_000, "Two $10 credits"),
        _for_spending("upgrades_40k", "Economy Plus upgrades at $40,000", 40_000,
                      "Two Economy Plus seat upgrades once purchases reach $40,000 in a calendar year; use them within 12 "
                      "months."),
    ),  # fmt: skip
    _product(
        "chase_united_club", "Chase", "United Club", r"\bunited\W+club\b|\bclub\W+infinite\b",
        _renowned_hotels(20_000),
        _united_rideshare(1_200, 1_800),
        _avis(10_000),
        _jsx(20_000),
        _instacart(2_000, "Two $10 credits"),
        _for_spending("miles_20k", "10,000-mile discount at $20,000", 20_000,
                      "A 10,000-mile award flight discount once purchases reach $20,000 in a calendar year; it expires 12 "
                      "months after it is issued."),
        _for_spending("miles_40k", "Second 10,000-mile discount at $40,000", 40_000,
                      "Another 10,000-mile discount once purchases reach $40,000 in the same calendar year."),
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    _product(
        "chase_united_business", "Chase", "United Business", _all(r"\bunited\b", r"\bbusiness\b"),
        Benefit("travel", "United travel credit", 12_500, "annual", "manual",
                note="$125 in United TravelBank each calendar year once you make five United purchases of $100 or more, "
                     "such as seat upgrades, Economy Plus, bag fees or inflight purchases."),
        _UNITED_HOTELS,
        _united_rideshare(800, 1_200),
        _avis(5_000),
        _jsx(10_000),
        _farelock(2_500),
        _instacart(1_000, "A $10 credit"),
        _for_spending("upgrades_25k", "Economy Plus upgrades at $25,000", 25_000,
                      "Two Economy Plus seat upgrades once purchases reach $25,000 in a calendar year; use them within 12 "
                      "months."),
        unless=r"\bclub\b",
    ),  # fmt: skip
    _product(
        "chase_united_quest", "Chase", "United Quest", r"\bquest\b",
        Benefit("travelbank", "United travel credit", 20_000, "card_year", "manual",
                note="$200 in United TravelBank each card year, for United flights."),
        _renowned_hotels(15_000),
        _united_rideshare(800, 1_200),
        _avis(8_000),
        _jsx(15_000),
        _instacart(1_500, "A $10 and a $5 credit"),
        _award("miles", "Anniversary 10,000-mile discount",
               "A 10,000-mile award flight discount on each account anniversary; it expires 12 months after it is "
               "issued."),
        _for_spending("miles_20k", "10,000-mile discount at $20,000", 20_000,
                      "A 10,000-mile award flight discount once purchases reach $20,000 in a calendar year; it expires 12 "
                      "months after it is issued."),
        _for_spending("upgrades_40k", "Economy Plus upgrades at $40,000", 40_000,
                      "Two Economy Plus seat upgrades once purchases reach $40,000 in a calendar year; use them within 12 "
                      "months."),
    ),  # fmt: skip
    _product(
        "chase_united_explorer", "Chase", "United Explorer", r"\bexplorer\b",
        Benefit("travel", "United travel credit", 10_000, "card_year",
                credit=_re(_credit(r"\btravel\b", unless=r"\bhotels?\b|\brideshare\b|\bjsx\b")), merchants=_re(r"\bunited\b"),
                note="A $100 statement credit each card year once you make seven United purchases of $100 or more, such "
                     "as seat upgrades, Economy Plus, bag fees or inflight purchases."),
        _UNITED_HOTELS,
        Benefit("rideshare", "Rideshare credit", 500, "monthly", **_RIDESHARE, note="Rides paid with the card."),
        _avis(5_000),
        _jsx(10_000),
        _instacart(1_000, "A $10 credit"),
        _for_spending("travel_10k", "$100 TravelBank cash at $10,000", 10_000,
                      "$100 in United TravelBank once purchases reach $10,000 in a calendar year, net of returns."),
        _for_spending("miles_20k", "10,000-mile discount at $20,000", 20_000,
                      "A 10,000-mile award flight discount once purchases reach $20,000 in a calendar year; it expires 12 "
                      "months after it is issued."),
    ),  # fmt: skip
    _product(
        "chase_united_gateway", "Chase", "United Gateway", r"\bgateway\b",
        _for_spending("bags_10k", "Checked bag certificates at $10,000", 10_000,
                      "Two first-checked-bag certificates and cardmember award pricing once purchases reach $10,000 in a "
                      "calendar year; use the certificates within 12 months."),
    ),  # fmt: skip
    _product(
        "chase_southwest_premier_business", "Chase", "Southwest Premier Business",
        _all(_SOUTHWEST, r"\bpremier\b", r"\bbusiness\b"),
        _award("promo", "15% promo code",
               "A code for 15% off a Southwest base fare (not Basic) each account anniversary; use it within a year."),
    ),  # fmt: skip
    _product("chase_southwest_performance_business", "Chase", "Southwest Performance Business",
             _all(_SOUTHWEST, r"\bperformance\b")),
    _product(
        "chase_southwest_priority", "Chase", "Southwest Priority", _all(_SOUTHWEST, r"\bpriority\b"),
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
    ),
    _product(
        "chase_southwest_premier", "Chase", "Southwest Premier", _all(_SOUTHWEST, r"\bpremier\b"),
        _award("promo", "15% promo code",
               "A code for 15% off a Southwest base fare (not Basic) each account anniversary; use it within a year."),
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    _product(
        "chase_southwest_plus", "Chase", "Southwest Plus", _all(_SOUTHWEST, r"\bplus\b"),
        _award("promo", "10% promo code",
               "A code for 10% off a Southwest fare each account anniversary; use it within a year."),
        _instacart(1_000, "A $10 credit"),
        _CHASE_DOORDASH,
        unless=r"\bbusiness\b",
    ),  # fmt: skip
    # Bank of America
    _product(
        "boa_premium_rewards_elite", "Bank of America", "Premium Rewards Elite", r"\bpremium\W+rewards\W+elite\b",
        Benefit("airline", "Airline incidental credit", 30_000, "annual", **_AIRLINE_INCIDENTALS),
        Benefit("lifestyle", "Lifestyle credit", 15_000, "annual", credit=_re(_credit(r"\blifestyle\b")),
                note="Streaming, food delivery, fitness subscriptions and rideshare."),
        as_of=_FIRST_CHECK,
    ),
    _product(
        "boa_premium_rewards", "Bank of America", "Premium Rewards", r"\bpremium\W+rewards\b",
        Benefit("airline", "Airline incidental credit", 10_000, "annual", **_AIRLINE_INCIDENTALS),
        unless=r"\belite\b", as_of=_FIRST_CHECK,
    ),
    _product(
        "boa_atmos_ascent", "Bank of America", "Atmos Rewards Ascent", r"\bascent\b|\balaska\W+airlines\b",
        _for_spending("companion", "Companion Fare at $6,000", 6_000,
                      "A $99 Companion Fare (plus taxes and fees from $23) at the next account anniversary, once "
                      "purchases reach $6,000 in the card year.", cadence="card_year"),
        unless=r"\bbusiness\b|\bsummit\b",
    ),  # fmt: skip
    _product("boa_customized_cash", "Bank of America", "Customized Cash Rewards", r"\bcustomi[sz]ed\W+cash\b",
             as_of=_FIRST_CHECK),
    _product("boa_unlimited_cash", "Bank of America", "Unlimited Cash Rewards", r"\bunlimited\W+cash\b",
             as_of=_FIRST_CHECK),
    _product("boa_travel_rewards", "Bank of America", "Travel Rewards", r"\btravel\W+rewards\b", unless=r"\bpremium\b",
             as_of=_FIRST_CHECK),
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
