-- Whether the user says a benefit period was used (1) or wasn't (0). A credit spent at checkout
-- (Uber Cash, the Lyft and Instacart credits) counts as used in a period with a purchase from its
-- merchants (docs/DESIGN.md §6), so a mark is also how the user says that one wasn't. A mark is
-- kept only where it differs from what the transactions show. The marks made so far say used.
ALTER TABLE benefit_marks ADD COLUMN used INTEGER NOT NULL DEFAULT 1 CHECK (used IN (0, 1));
