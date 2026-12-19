import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type LedgerRow, type Status } from "../api";
import { CashFlowForecast } from "../components/CashFlowForecast";
import { PaymentCalendar } from "../components/PaymentCalendar";
import { StatTile } from "../components/StatTile";
import { TransactionList } from "../components/TransactionList";
import { money, periodLabel, shortDay } from "../format";
import { benefitName, useI18n } from "../i18n";
import { Link } from "../router";

/** Credit card payments coming up, as a calendar of the next few weeks, with what is left to pay. */
function UpcomingPayments() {
  const { t } = useI18n();
  const payments = useQuery({ queryKey: ["card-payments"], queryFn: api.cardPayments });
  const all = payments.data ?? [];
  if (all.length === 0) return null;
  const open = all.filter((payment) => payment.state !== "paid");
  const paid = all.length - open.length;
  const total = open.reduce((sum, payment) => sum + (payment.remaining_cents ?? 0), 0);
  const next = all.reduce((sum, payment) => sum + (payment.upcoming[0]?.amount_cents ?? 0), 0);
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{t.overview.payments}</h2>
        <span className="muted small-text">
          {t.overview.paymentsSummary(open.length > 0 ? money(total) : null, paid)}
          {next > 0 && ` · ${t.overview.nextStatements(money(next))}`}
        </span>
        <Link to="accounts" className="panel-link">
          {t.overview.viewAccounts}
        </Link>
      </div>
      <PaymentCalendar payments={all} />
    </section>
  );
}

const BENEFITS_SHOWN = 6;

/** Benefits whose period ends soon with something left on them, soonest first; each can be marked used here. */
function EndingBenefits() {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const benefits = useQuery({ queryKey: ["benefits"], queryFn: api.benefits });
  const mark = useMutation({
    mutationFn: api.markBenefit,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["benefits"] }),
  });
  const ending = benefits.data?.ending ?? [];
  if (ending.length === 0) return null;
  const left = ending.reduce((sum, item) => sum + (item.left_cents ?? 0), 0);
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{t.overview.benefits}</h2>
        <span className="muted small-text">{t.overview.benefitsSummary(left > 0 ? money(left) : null, ending.length)}</span>
        <Link to="benefits" className="panel-link">
          {t.overview.viewBenefits}
        </Link>
      </div>
      <ul className="ending-benefits">
        {ending.slice(0, BENEFITS_SHOWN).map((item) => {
          const name = benefitName({ id: item.benefit_id, name: item.name });
          const day = shortDay(item.deadline);
          const award = item.tracking === "award"; // a free night or certificate, which lasts the card year
          return (
            <li key={`${item.account_id}:${item.benefit_id}`}>
              <span className="cell-stack">
                <span>{name}</span>
                <small>
                  {item.account_name}
                  {item.account_mask ? ` ··${item.account_mask}` : ""}
                </small>
              </span>
              <span className="cell-stack num">
                {item.left_cents !== null && <span>{money(item.left_cents)}</span>}
                <small className={item.days_left <= 3 ? "soon" : undefined}>
                  {award
                    ? t.overview.benefitUnused(day, item.days_left)
                    : item.left_cents === null
                      ? t.overview.benefitDue(day, item.days_left)
                      : t.overview.benefitEnds(day, item.days_left)}
                </small>
              </span>
              <button
                type="button"
                className="text-button"
                disabled={mark.isPending}
                aria-label={t.overview.markBenefit(name, `${item.account_name}${item.account_mask ? ` ··${item.account_mask}` : ""}`)}
                onClick={() =>
                  mark.mutate({ account_id: item.account_id, benefit_id: item.benefit_id, period_start: item.period_start, used: true })
                }
              >
                {item.left_cents === null && !award ? t.benefits.markDone : t.benefits.markUsed}
              </button>
            </li>
          );
        })}
      </ul>
      {mark.error && <p className="error small">{mark.error.message}</p>}
      {ending.length > BENEFITS_SHOWN && <p className="footnote">{t.overview.moreBenefits(ending.length - BENEFITS_SHOWN)}</p>}
    </section>
  );
}

export function OverviewPage({ status, onSelect }: { status: Status | undefined; onSelect(row: LedgerRow): void }) {
  const { t } = useI18n();
  const overview = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  const recent = useQuery({ queryKey: ["activity", "recent"], queryFn: () => api.activity({}, null, 12) });

  if (status && status.items.length === 0) {
    return (
      <>
        <header className="page-header">
          <h1>{t.overview.title}</h1>
        </header>
        <section className="panel empty-state">
          <h2>{t.overview.emptyTitle}</h2>
          <p>{t.overview.emptyText}</p>
          <Link to="accounts" className="button primary">
            {t.overview.emptyAction}
          </Link>
        </section>
      </>
    );
  }

  const data = overview.data;
  return (
    <>
      <header className="page-header">
        <div>
          <h1>{t.overview.title}</h1>
          <p className="page-subtitle">
            {data
              ? t.overview.period(
                  periodLabel(data.period.start, data.period.end),
                  periodLabel(data.previous_period.start, data.previous_period.end),
                )
              : " "}
          </p>
        </div>
      </header>

      {overview.error && <p className="notice error">{overview.error.message}</p>}
      <div className="kpi-row">
        {data ? (
          <>
            <StatTile
              label={t.overview.income}
              value={data.income.current}
              previous={data.income.previous}
              compareLabel={t.comparison.previousSoFar.month}
              upIsGood
            />
            <StatTile
              label={t.overview.spending}
              value={data.spending.current}
              previous={data.spending.previous}
              compareLabel={t.comparison.previousSoFar.month}
              upIsGood={false}
            />
            <StatTile
              label={t.overview.netCash}
              value={data.net_cash.current}
              previous={data.net_cash.previous}
              compareLabel={t.overview.sameDayLastMonth}
              upIsGood
              footnote={t.overview.netCashParts(
                money(data.net_cash.cash, { whole: true }),
                money(data.net_cash.debt, { whole: true }),
              )}
            />
          </>
        ) : (
          [0, 1, 2].map((i) => <div key={i} className="stat-tile skeleton" aria-hidden="true" />)
        )}
      </div>

      <CashFlowForecast />

      <UpcomingPayments />

      <EndingBenefits />

      <section className="panel">
        <div className="panel-header">
          <h2>{t.overview.recent}</h2>
          <Link to="activity" className="panel-link">
            {t.overview.viewAll}
          </Link>
        </div>
        {recent.data && recent.data.items.length > 0 ? (
          <TransactionList rows={recent.data.items} onSelect={onSelect} />
        ) : (
          <p className="empty">{recent.isPending ? t.common.loading : t.common.noTransactions}</p>
        )}
      </section>
    </>
  );
}
