import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  api,
  type AccountEdit,
  type BenefitCredit,
  type BenefitMark,
  type BenefitPeriod,
  type Benefits,
  type CardBenefit,
  type CardBenefits,
  type CardIdentity,
  type CardProductOption,
} from "../api";
import { PeriodStrip, periodName } from "../components/PeriodStrip";
import { daysUntil, fullDay, money, rangeLabel, shortDay } from "../format";
import { benefitName, benefitNote, useI18n } from "../i18n";
import { invalidateLedger } from "../queries";

const AUTOMATIC = "automatic"; // the option that hands a credit back to automatic recognition

interface Actions {
  busy: boolean;
  edit(accountId: number, changes: AccountEdit): void;
  mark(mark: BenefitMark): void;
  assign(transactionId: number, benefitId: string | null): void;
}

export function BenefitsPage() {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const benefits = useQuery({ queryKey: ["benefits"], queryFn: api.benefits });
  const [problem, setProblem] = useState<string | null>(null);
  const onError = (error: Error) => setProblem(error.message);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["benefits"] });

  // Which card it is shows on the Accounts page too.
  const settings = useMutation({
    mutationFn: ({ id, changes }: { id: number; changes: AccountEdit }) => api.editAccount(id, changes),
    onSuccess: () => Promise.all([refresh(), queryClient.invalidateQueries({ queryKey: ["accounts"] })]),
    onError,
  });
  const marks = useMutation({ mutationFn: api.markBenefit, onSuccess: refresh, onError });
  // Saying which benefit a credit is edits the transaction, like its category does.
  const assign = useMutation({
    mutationFn: ({ id, benefitId }: { id: number; benefitId: string | null }) => api.editTransaction(id, { benefit_id: benefitId }),
    onSuccess: () => invalidateLedger(queryClient),
    onError,
  });
  const actions: Actions = {
    busy: settings.isPending || marks.isPending || assign.isPending,
    edit: (id, changes) => {
      setProblem(null);
      settings.mutate({ id, changes });
    },
    mark: (mark) => {
      setProblem(null);
      marks.mutate(mark);
    },
    assign: (id, benefitId) => {
      setProblem(null);
      assign.mutate({ id, benefitId });
    },
  };

  const data = benefits.data;
  return (
    <>
      <header className="page-header">
        <div>
          <h1>{t.benefits.title}</h1>
          <p className="page-subtitle">{t.benefits.subtitle}</p>
        </div>
      </header>

      {benefits.error && <p className="notice error">{benefits.error.message}</p>}
      {problem && <p className="notice error">{problem}</p>}
      {!data ? (
        benefits.isPending && <p className="empty">{t.common.loading}</p>
      ) : (
        <>
          {data.cards.length > 0 && (
            <div className="summary-row">
              <div>
                <span className="summary-label">{t.benefits.used}</span>
                <span className="summary-value">{money(data.totals.used_cents)}</span>
              </div>
              <div>
                <span className="summary-label">{t.benefits.left}</span>
                <span className="summary-value">{money(data.totals.left_cents)}</span>
              </div>
              <div>
                <span className="summary-label">{t.benefits.missed}</span>
                <span className="summary-value">{money(data.totals.missed_cents)}</span>
              </div>
            </div>
          )}
          {data.cards.map((card) => (
            <CardPanel key={card.account_id} card={card} data={data} actions={actions} />
          ))}
          {data.untracked.length > 0 && <OtherCards cards={data.untracked} products={data.products} actions={actions} />}
          {data.cards.length + data.untracked.length === 0 && (
            <section className="panel empty-state">
              <h2>{t.benefits.emptyTitle}</h2>
              <p>{t.benefits.emptyText}</p>
            </section>
          )}
          <p className="footnote">{t.benefits.footnote(fullDay(data.as_of))}</p>
        </>
      )}
    </>
  );
}

function CardName({ card }: { card: CardIdentity }) {
  return (
    <>
      {card.account_name} {card.account_mask && <span className="muted">··{card.account_mask}</span>}
    </>
  );
}

function CardPanel({ card, data, actions }: { card: CardBenefits; data: Benefits; actions: Actions }) {
  const { t } = useI18n();
  const ending = new Set(data.ending.filter((item) => item.account_id === card.account_id).map((item) => item.benefit_id));
  const heading = `card-${card.account_id}`;
  return (
    <section className={`panel${card.excluded ? " excluded-card" : ""}`} aria-labelledby={heading}>
      <div className="panel-header">
        <div className="institution-title">
          <h2 id={heading}>
            <CardName card={card} />
          </h2>
          <span className="muted small-text">{card.institution_name}</span>
        </div>
        {card.totals.value_cents > 0 && (
          <span className="muted small-text">
            {t.benefits.cardSummary(money(card.totals.used_cents), money(card.totals.left_cents))}
          </span>
        )}
      </div>
      <div className="card-controls">
        <ProductSelect card={card} products={data.products} actions={actions} />
        {card.card_year && <CardYearSelect card={card} actions={actions} />}
      </div>
      {card.excluded ? <p className="hint">{t.benefits.excluded}</p> : null}
      <div className="table-scroll">
        <table className="accounts-table benefits-table">
          <thead>
            <tr>
              <th>{t.benefits.columns.benefit}</th>
              <th>{t.benefits.columns.renews}</th>
              <th>{t.benefits.columns.period}</th>
              <th>{t.benefits.columns.year(data.year)}</th>
              <th>
                <span className="visually-hidden">{t.benefits.columns.actions}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {card.benefits.map((benefit) => (
              <BenefitRow
                key={benefit.id}
                accountId={card.account_id}
                issuer={card.institution_name}
                benefit={benefit}
                today={data.today}
                soon={ending.has(benefit.id)}
                actions={actions}
              />
            ))}
          </tbody>
        </table>
      </div>
      <Credits card={card} actions={actions} />
    </section>
  );
}

/** Which card an account is: recognized from its names, chosen from the list, or one with nothing to track. */
function ProductSelect({ card, products, actions }: { card: CardIdentity; products: CardProductOption[]; actions: Actions }) {
  const { t } = useI18n();
  const detected = products.find((product) => product.id === card.detected_product_id);
  const issuers = [...new Set(products.map((product) => product.issuer))];
  return (
    <label className="inline-field">
      <span>{t.benefits.card}</span>
      <select
        value={card.card_product ?? ""}
        disabled={actions.busy}
        aria-label={t.benefits.cardFor(card.account_name)}
        onChange={(event) => actions.edit(card.account_id, { card_product: event.target.value || null })}
      >
        <option value="">{detected ? t.benefits.recognized(detected.name) : t.benefits.choose}</option>
        {issuers.map((issuer) => (
          <optgroup key={issuer} label={issuer}>
            {products
              .filter((product) => product.issuer === issuer)
              .sort((a, b) => a.name.localeCompare(b.name))
              .map((product) => (
                <option key={product.id} value={product.id}>
                  {product.benefits > 0 ? product.name : t.benefits.nothingToTrack(product.name)}
                </option>
              ))}
          </optgroup>
        ))}
        <option value="none">{t.benefits.otherCard}</option>
      </select>
    </label>
  );
}

/** The month a card year starts, for benefits that renew on the account anniversary. */
function CardYearSelect({ card, actions }: { card: CardBenefits; actions: Actions }) {
  const { t } = useI18n();
  const year = card.card_year!;
  const automatic = year.source === "annual_fee" ? t.benefits.cardYearFromFee(t.dates.monthName(year.month - 1)) : t.benefits.cardYearUnknown;
  return (
    <>
      <label className="inline-field">
        <span>{t.benefits.cardYear}</span>
        <select
          value={year.source === "setting" ? String(year.month) : ""}
          disabled={actions.busy}
          aria-label={t.benefits.cardYearFor(card.account_name)}
          onChange={(event) => actions.edit(card.account_id, { card_year_month: event.target.value ? Number(event.target.value) : null })}
        >
          <option value="">{automatic}</option>
          {Array.from({ length: 12 }, (_, month) => (
            <option key={month} value={month + 1}>
              {t.dates.monthName(month)}
            </option>
          ))}
        </select>
      </label>
      {year.source === "assumed" && <span className="hint warn">{t.benefits.cardYearHint}</span>}
    </>
  );
}

function BenefitRow({
  accountId,
  issuer,
  benefit,
  today,
  soon,
  actions,
}: {
  accountId: number;
  issuer: string | null;
  benefit: CardBenefit;
  today: string;
  soon: boolean;
  actions: Actions;
}) {
  const { t } = useI18n();
  const name = benefitName(benefit);
  // Clicking a period says it the other way round from how it stands: used, or not.
  const toggle = (period: BenefitPeriod) =>
    actions.mark({ account_id: accountId, benefit_id: benefit.id, period_start: period.start, used: period.status !== "used" });
  // Undo takes the user's mark back, so the period goes by its credits and purchases again.
  const undo = (period: BenefitPeriod) =>
    actions.mark({ account_id: accountId, benefit_id: benefit.id, period_start: period.start, used: period.seen !== null });
  const current = benefit.current;
  const spend = benefit.tracking === "spend";
  const award = benefit.tracking === "award";
  const toDo = benefit.tracking === "manual" && benefit.periods.some((period) => period.cents === null);
  const done = benefit.periods.filter((period) => period.status === "used").length;
  const total = benefit.periods.length;
  const tally = spend
    ? t.benefits.earnedCount(done, total)
    : award
      ? t.benefits.usedCount(done, total)
      : toDo
        ? t.benefits.doneOf(done, total)
        : t.benefits.usedOf(money(benefit.used_cents), money(benefit.value_cents));
  const markLabel = (period: BenefitPeriod) =>
    period.marked !== null
      ? t.benefits.unmarkFor(name, periodName(benefit, period))
      : period.status === "used"
        ? t.benefits.markUnusedFor(name, periodName(benefit, period))
        : spend
          ? t.benefits.markEarnedFor(name, periodName(benefit, period))
          : t.benefits.markFor(name, periodName(benefit, period));
  return (
    <tr>
      <td className="benefit-name">
        {name}
        <small className="benefit-note">{benefitNote(benefit)}</small>
        {(benefit.enroll || benefit.tracking !== "statement") && (
          <span className="tags">
            {benefit.enroll && <span className="tag">{t.benefits.enroll}</span>}
            {benefit.from_purchases ? (
              <span
                className="tag"
                title={benefit.any_card && issuer ? t.benefits.fromAnyCardHint(issuer) : t.benefits.fromPurchasesHint}
              >
                {t.benefits.fromPurchases}
              </span>
            ) : (
              (benefit.tracking === "manual" || award) && (
                <span className="tag" title={award ? t.benefits.awardHint : t.benefits.manualHint}>
                  {t.benefits.manual}
                </span>
              )
            )}
            {spend && (
              <span className="tag" title={t.benefits.spendHint}>
                {t.benefits.spend}
              </span>
            )}
          </span>
        )}
      </td>
      <td>
        {/* A card year doesn't line up with the calendar, so it names its dates. */}
        {benefit.cadence === "card_year" && current ? (
          <span className="cell-stack">
            <span>{t.benefits.cadence.card_year}</span>
            <small>{rangeLabel(current.start, current.end)}</small>
          </span>
        ) : (
          t.benefits.cadence[benefit.cadence]
        )}
      </td>
      <td>
        <PeriodState benefit={benefit} today={today} soon={soon} />
      </td>
      <td>
        <span className="cell-stack">
          <PeriodStrip benefit={benefit} disabled={actions.busy} onToggle={toggle} />
          <small>{tally}</small>
        </span>
      </td>
      <td className="row-actions">
        {/* A period that credits filled, or purchases earned, needs no mark; one a purchase showed used can be said
            not to be, and one still open, or over, can be marked. */}
        {current && (current.marked !== null || current.status !== "used" || current.seen !== null) && (
          <button
            type="button"
            className="text-button"
            disabled={actions.busy}
            aria-label={markLabel(current)}
            onClick={() => (current.marked !== null ? undo(current) : toggle(current))}
          >
            {current.marked !== null
              ? t.benefits.unmark
              : current.status === "used"
                ? t.benefits.markUnused
                : spend
                  ? t.benefits.markEarned
                  : toDo
                    ? t.benefits.markDone
                    : t.benefits.markUsed}
          </button>
        )}
      </td>
    </tr>
  );
}

/** The period today is in: what is left of it and until when, or that it's used. */
function PeriodState({ benefit, today, soon }: { benefit: CardBenefit; today: string; soon: boolean }) {
  const { t } = useI18n();
  const current = benefit.current;
  if (!current) {
    return <span className="muted">{benefit.ends && benefit.ends < today ? t.benefits.ended(shortDay(benefit.ends)) : "—"}</span>;
  }
  const days = daysUntil(today, current.deadline);
  const deadline = shortDay(current.deadline);
  if (current.status === "used") {
    const state =
      benefit.tracking === "spend"
        ? current.marked
          ? t.benefits.markedEarned
          : t.benefits.earned
        : current.marked
          ? t.benefits.markedUsed
          : current.cents === null
            ? t.benefits.done
            : t.benefits.usedState;
    const shown = (
      <span className="period-state used">
        <span aria-hidden="true">✓ </span>
        {state}
      </span>
    );
    // A credit spent at checkout names the purchase that shows it used.
    const seen = current.marked === null ? current.seen : null;
    return seen ? (
      <span className="cell-stack">
        {shown}
        <small>{t.benefits.seenOn(seen.name ?? "", shortDay(seen.date))}</small>
      </span>
    ) : (
      shown
    );
  }
  if (benefit.tracking === "spend") {
    // How far the card's purchases are toward the threshold, and until when they count.
    return (
      <span className="cell-stack">
        <span>{t.benefits.spentOf(money(current.spent_cents ?? 0, { whole: true }), money(benefit.spend_cents, { whole: true }))}</span>
        <small>{current.status === "missed" ? t.benefits.notReached : t.benefits.until(deadline, days)}</small>
      </span>
    );
  }
  if (benefit.tracking === "award") {
    return (
      <span className="cell-stack">
        <span>{t.benefits.notUsedYet}</span>
        <small className={soon ? "soon" : undefined}>{t.benefits.until(deadline, days)}</small>
      </span>
    );
  }
  if (current.cents === null) {
    return current.status === "missed" ? (
      <span className="period-state missed">{t.benefits.notDoneBy(deadline)}</span>
    ) : (
      <span className={`period-state${soon ? " soon" : ""}`}>{t.benefits.doBy(deadline, days)}</span>
    );
  }
  return (
    <span className="cell-stack">
      <span>{t.benefits.leftOf(money(current.cents - (current.used_cents ?? 0)), money(current.cents))}</span>
      <small className={soon ? "soon" : undefined}>{t.benefits.until(deadline, days)}</small>
    </span>
  );
}

/** The statement credits found on a card, and those that matched no benefit, each of which the user can place. */
function Credits({ card, actions }: { card: CardBenefits; actions: Actions }) {
  const { t } = useI18n();
  if (card.credits.length === 0 && card.unrecognized.length === 0) return null;
  const statement = card.benefits.filter((benefit) => benefit.tracking === "statement");
  return (
    <>
      {card.unrecognized.length > 0 && (
        <div className="benefit-credits">
          <h3>{t.benefits.unrecognized(card.unrecognized.length)}</h3>
          <p className="hint">{t.benefits.unrecognizedHint}</p>
          <ul>
            {card.unrecognized.map((credit) => (
              <CreditRow key={credit.id} credit={credit} benefits={statement} actions={actions} />
            ))}
          </ul>
        </div>
      )}
      {card.credits.length > 0 && (
        <details className="benefit-credits">
          <summary>{t.benefits.credits(card.credits.length)}</summary>
          <ul>
            {card.credits.map((credit) => (
              <CreditRow
                key={credit.id}
                credit={credit}
                benefits={statement}
                benefitId={credit.benefit_id}
                assigned={credit.assigned}
                countedOn={credit.counted_on}
                actions={actions}
              />
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function CreditRow({
  credit,
  benefits,
  benefitId,
  assigned = false,
  countedOn,
  actions,
}: {
  credit: BenefitCredit;
  benefits: CardBenefit[];
  benefitId?: string; // the benefit it counts toward; none for a credit that matched none
  assigned?: boolean;
  countedOn?: string;
  actions: Actions;
}) {
  const { t } = useI18n();
  const label = credit.name ?? t.transactions.noDescription;
  return (
    <li className="credit-row">
      <span className="muted">{shortDay(credit.date)}</span>
      <span className="cell-stack">
        <span>{label}</span>
        {countedOn && countedOn !== credit.date && <small>{t.benefits.countedOn(shortDay(countedOn))}</small>}
      </span>
      <span className="num">{money(credit.amount_cents, { signed: true })}</span>
      <select
        value={benefitId ?? ""}
        disabled={actions.busy}
        aria-label={t.benefits.countsToward(label)}
        onChange={(event) => actions.assign(credit.id, event.target.value === AUTOMATIC ? null : event.target.value)}
      >
        {benefitId === undefined && (
          <option value="" disabled>
            {t.benefits.chooseBenefit}
          </option>
        )}
        {benefits.map((benefit) => (
          <option key={benefit.id} value={benefit.id}>
            {benefitName(benefit)}
          </option>
        ))}
        <option value="none">{t.benefits.notBenefit}</option>
        {assigned && <option value={AUTOMATIC}>{t.benefits.recognizeAgain}</option>}
      </select>
    </li>
  );
}

/** Cards with no benefits to track, or that Fintrack doesn't recognize: the user can say which card each is. */
function OtherCards({ cards, products, actions }: { cards: CardIdentity[]; products: CardProductOption[]; actions: Actions }) {
  const { t } = useI18n();
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{t.benefits.otherCards}</h2>
      </div>
      <ul className="other-cards">
        {cards.map((card) => (
          <li key={card.account_id}>
            <span className="cell-stack">
              <span>
                <CardName card={card} />
              </span>
              <small>
                {card.product_name
                  ? t.benefits.nothingOn(card.product_name)
                  : card.card_product === "none"
                    ? t.benefits.nothingHere
                    : t.benefits.unknownCard}
              </small>
            </span>
            <ProductSelect card={card} products={products} actions={actions} />
          </li>
        ))}
      </ul>
    </section>
  );
}
