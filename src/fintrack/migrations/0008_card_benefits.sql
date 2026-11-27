-- Card benefits (docs/DESIGN.md §6): which card a credit card is, so its benefits can be tracked,
-- and what the user decided about them. Like the rest of account_settings and transaction_overrides,
-- sync never writes here. The benefits themselves are code (benefit_catalog.py), not data.

-- The card product, an id from benefit_catalog.py; 'none' for a card with no benefits to track;
-- NULL to recognize it from the account's names.
ALTER TABLE account_settings ADD COLUMN card_product TEXT CHECK (card_product IS NULL OR trim(card_product) <> '');
-- The month the card year starts, for benefits that reset on the account anniversary; NULL to
-- take it from the annual fee on the statement.
ALTER TABLE account_settings ADD COLUMN card_year_month INTEGER CHECK (card_year_month IS NULL OR card_year_month BETWEEN 1 AND 12);

-- The benefit a credit on a card pays back, set by the user: a benefit id from benefit_catalog.py,
-- 'none' for a credit that isn't a benefit (a refund, say), or NULL to recognize it automatically.
ALTER TABLE transaction_overrides ADD COLUMN benefit_id TEXT CHECK (benefit_id IS NULL OR trim(benefit_id) <> '');

-- Periods of a benefit the user marked as used: credits that never reach the statement (Uber Cash,
-- DoorDash promos), actions such as activating a quarter's categories, or a credit not recognized.
CREATE TABLE benefit_marks (
    account_id    INTEGER NOT NULL REFERENCES accounts (id),
    benefit_id    TEXT NOT NULL,
    period_start  TEXT NOT NULL,  -- the first day of the period
    created_at    TEXT NOT NULL,
    PRIMARY KEY (account_id, benefit_id, period_start)
);
