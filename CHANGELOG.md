# Changelog

English | [简体中文](CHANGELOG.zh-CN.md)

What changed in each release. Versions follow [semantic versioning](https://semver.org/); before 1.0, a new minor version (0.x.0) may change anything. Each section becomes the notes of its GitHub release.

## Unreleased

## 0.7.0 - 2026-12-20

- Uber Cash, the Sapphire Reserve's Lyft credit and Chase's monthly Instacart credits no longer need marking by hand. They come off at checkout, so a month with an Uber ride or Eats order on any of your American Express cards, or a Lyft ride or Instacart order on the card, counts as used. If one wasn't used, mark it not used. DoorDash promos are chosen at checkout, so they are still yours to mark.

## 0.6.0 - 2026-12-19

- The Benefits page knows the co-branded cards: American Express's Hilton Honors, Marriott Bonvoy and Delta SkyMiles cards; Chase's Marriott Bonvoy, IHG One Rewards, World of Hyatt, United and Southwest cards; and Bank of America's Atmos Rewards Ascent. That makes 46 cards, the new ones checked against the issuers' own pages on December 19, 2026.
- Free nights, companion certificates and promo codes that an issuer deposits each card year are tracked: mark one used, and the Overview reminds you of one still unused before its card year ends.
- Rewards for spending, such as a free night once a card's purchases reach $15,000 in a calendar year, show how far the card's purchases have come, counted as the issuer counts them. You can mark one earned if the issuer counted otherwise.
- The Benefits page says whether a benefit renews each calendar year or each card year, and gives the card year's dates. The Sapphire Reserve's travel credit, for one, goes by the card year, while its other credits go by the calendar.

## 0.5.0 - 2026-12-19

- A Benefits page for credit card benefits. For the American Express, Chase and Bank of America cards Fintrack knows (15 of them, as of November 26, 2026), it shows each statement credit and perk: how much of this year's you have used, what is left in this period and until when, and what expired unused. Credits are recognized on your statements and counted in the period of the purchase they pay back. Benefits that never reach the statement, such as Uber Cash, and Freedom Flex's quarterly activation are marked used by hand. You can choose which card a card is, when its card year starts, and which benefit a credit counts toward.
- The Overview lists the card benefits ending soon with what is left on them, each of which can be marked used there.
- Upcoming card payments shows the next two months, with each card's next statements as the forecast expects them, outlined dashed and marked ≈.
- The forecast puts later card statements on the card's due day; after a statement at the end of a month, it used to land a day early.
- Fixed: a card whose bank leaves out the statement date, as Bank of America does, now counts as paid when autopay pays it; before, it showed as unpaid, and as overdue once its due date passed. Refunds and statement credits after a statement also count toward it, so autopay paying the smaller balance left after one no longer leaves the card looking unpaid.
- `fintrack status` says which statement details a bank leaves out.
- This release changes the database (one migration). When the server starts on it, it first backs the database up to `data/backups/`.

## 0.4.0 - 2026-11-14

- On the Accounts page, an account can be renamed (the new name shows everywhere; empty brings back the bank's) and left out of totals: it then counts toward no income, spending, net cash position or forecast, while its transactions still show.
- Every statement the bank reports about a card is kept, not only the latest, for features that look back at them.
- When the bank withdraws a transaction and sends it again under a new id, your category and note on it move to the new one.
- This release changes the database (two migrations). When the server starts on it, it first backs the database up to `data/backups/`.

## 0.3.0 - 2026-11-14

- A cash flow forecast on the Overview: the last two months of the cash in the bank, or of net cash position, continued two months ahead as a gray dashed line. It is built from your recurring income and bills (found automatically), everyday spending, and, for the cash in the bank, each card paid in full on its due date, as on the payment calendar. Hover or use the arrow keys to see a day's value and what is expected on it, and open "How the forecast is made" for the recurring items it found.

## 0.2.0 - 2026-11-07

- `fintrack update` goes to the latest stable release by default. `fintrack update 0.2.0` goes to a given release, and `fintrack update --dev` follows the latest code on GitHub. It won't move to a version older than your database's last migration.
- Pushing a version tag publishes a GitHub release once the tests and the build pass, with its notes taken from this changelog.
- Before a database change, the server copies your database to `data/backups/`, keeping the latest 5 copies.

## 0.1.0 - 2026-11-07

The first release of Fintrack, a personal finance system that runs on your Mac. It syncs your bank and credit card transactions every day into one ledger on your own machine, tells income, spending and transfers apart, and shows it all in a local web app.

- **Bank sync through Plaid**: OAuth banks such as Bank of America, Chase and American Express, with 2 years of history and a daily sync at 6:00 AM. Access tokens stay in the macOS Keychain.
- **One ledger**: transactions from every account in one feed; transfers between your accounts and credit card payments are matched and kept out of income and spending.
- **Categories**: about 60 categories, set automatically, plus your own rules ("merchant is…", "description contains…") that also recategorize past transactions. A category you set by hand always wins.
- **Insights**: income, spending and net by day, week, month or year, compared with the previous period, the same period last year or a 3-period average, with a spending breakdown by category.
- **Credit cards**: each card's statement, minimum payment and due date, and a calendar of upcoming payments on the Overview.
- **English and Simplified Chinese**, switchable in the sidebar.
- **Runs in the background** as a macOS LaunchAgent, and `uv run fintrack update` updates and redeploys in one step.
- **Private by design**: the server only listens on 127.0.0.1, and your data never leaves your Mac apart from Plaid fetching it.
