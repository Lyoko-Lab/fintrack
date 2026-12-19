import { useState } from "react";
import type { CardPayment } from "../api";
import { compactMoney, dayHeading, money, shortDay } from "../format";
import { useI18n } from "../i18n";
import { DueState } from "./DueState";

const MIN_WEEKS = 9; // two months, so every card's next statement falls inside
const MAX_WEEKS = 10;
const LEVELS = 4; // shades of the one hue: the more owed that day, the bluer

const pad = (n: number) => String(n).padStart(2, "0");
const isoDay = (day: Date) => `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
const addDays = (day: Date, days: number) => new Date(day.getFullYear(), day.getMonth(), day.getDate() + days);
const parseDay = (iso: string) => {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day);
};
const daysBetween = (from: Date, to: Date) => Math.round((to.getTime() - from.getTime()) / 86_400_000);

/** Something due on a day: a card's latest statement, or a later one the forecast expects. */
interface Due {
  payment: CardPayment; // the card, with its latest statement
  date: string;
  amount: number | null; // still to pay; null when the statement's amount is unknown
  estimated: boolean; // a statement not issued yet, its amount the forecast's
}

const isOpen = (due: Due) => due.estimated || due.payment.state !== "paid";
const owed = (dues: Due[]) => dues.filter(isOpen).reduce((sum, due) => sum + (due.amount ?? 0), 0);
// Tiles are small: whole dollars, then $1.7K from a thousand up. The list beside has the exact amounts.
const tileMoney = (cents: number) => (cents < 100_000 ? money(cents, { whole: true }) : compactMoney(cents));
const cardName = (p: CardPayment) => `${p.account_name}${p.account_mask ? ` ··${p.account_mask}` : ""}`;

function CardName({ payment }: { payment: CardPayment }) {
  // The card first: when the line is cut short on a phone, the bank's name is what goes.
  return (
    <span className="payment-card">
      {cardName(payment)}
      {payment.institution_name ? <span className="muted"> · {payment.institution_name}</span> : null}
    </span>
  );
}

/** One card's latest statement: which card, how it stands, what is left to pay. */
export function PaymentLine({ payment }: { payment: CardPayment }) {
  const { t } = useI18n();
  return (
    <li className="payment-row">
      <div className="payment-main">
        <CardName payment={payment} />
        <span className="payment-meta">
          <DueState payment={payment} />
          {payment.minimum_cents ? <span>{t.payments.minimum(money(payment.minimum_cents))}</span> : null}
        </span>
      </div>
      <div className="payment-amount">
        <strong>{money(payment.remaining_cents)}</strong>
        <span>
          {payment.paid_cents > 0 && payment.statement_cents !== null
            ? t.payments.statementPaid(money(payment.statement_cents), money(payment.paid_cents))
            : t.payments.statementBalance}
        </span>
      </div>
    </li>
  );
}

/** A statement the card hasn't issued yet, with the amount the forecast expects on it. */
function EstimateLine({ due, today }: { due: Due; today: Date }) {
  const { t } = useI18n();
  return (
    <li className="payment-row">
      <div className="payment-main">
        <CardName payment={due.payment} />
        <span className="payment-meta">
          <DueState payment={{ ...due.payment, state: "due", days_left: daysBetween(today, parseDay(due.date)) }} />
          <span>{t.payments.nextStatement}</span>
        </span>
      </div>
      <div className="payment-amount">
        <strong>{t.payments.about(money(due.amount))}</strong>
        <span>{t.payments.estimated}</span>
      </div>
    </li>
  );
}

function Legend() {
  const { t } = useI18n();
  return (
    <div className="cal-legend" aria-hidden="true">
      <span className="cal-ramp">
        {t.payments.less}
        {Array.from({ length: LEVELS }, (_, i) => (
          <i key={i} className={`heat-${i + 1}`} />
        ))}
        {t.payments.more}
      </span>
      <span>
        <i className="cal-swatch settled-swatch">✓</i>
        {t.payments.paid}
      </span>
      <span>
        <i className="cal-swatch estimated-swatch" />
        {t.payments.estimated}
      </span>
      <span>
        <i className="cal-swatch today-swatch" />
        {t.payments.today}
      </span>
    </div>
  );
}

/**
 * The next two months as a mosaic of day tiles, from this week's Monday. A day with payments
 * due is shaded by how much is still owed on it, and a click lists its cards beside the calendar
 * (below it on a phone). Besides each card's latest statement, the calendar shows the statements
 * after it as the forecast expects them, outlined dashed with their amounts marked "≈". Shading
 * is one hue, so it reads as "how much", while how a payment stands is spelled out in words.
 */
export function PaymentCalendar({ payments }: { payments: CardPayment[] }) {
  const { t } = useI18n();
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const todayIso = isoDay(today);
  const start = addDays(today, -((today.getDay() + 6) % 7));

  const dues: Due[] = payments.flatMap((payment) => [
    ...(payment.due_date ? [{ payment, date: payment.due_date, amount: payment.remaining_cents, estimated: false }] : []),
    ...payment.upcoming.map((next) => ({ payment, date: next.due_date, amount: next.amount_cents, estimated: true })),
  ]);
  const byDay = new Map<string, Due[]>();
  for (const due of dues) byDay.set(due.date, [...(byDay.get(due.date) ?? []), due]);
  const lastDue = [...byDay.keys()].reduce((last, day) => (day > last ? day : last), todayIso);
  const weeks = Math.min(MAX_WEEKS, Math.max(MIN_WEEKS, Math.ceil((daysBetween(start, parseDay(lastDue)) + 1) / 7)));
  const most = Math.max(1, ...[...byDay.values()].map(owed));

  // The most urgent statement first (the server's order), else the next estimate.
  const first = dues.find((due) => !due.estimated && isOpen(due)) ?? dues.find((due) => due.estimated) ?? dues[0];
  const [selected, setSelected] = useState<string | null>(first?.date ?? null);
  const chosen = selected ? (byDay.get(selected) ?? []) : [];
  const overdue = payments.filter((p) => p.state === "overdue");
  const undated = payments.filter((p) => !p.due_date && p.state !== "paid");

  const owedText = (items: Due[]) => {
    const amount = money(owed(items));
    return items.some((due) => due.estimated && isOpen(due)) ? t.payments.about(amount) : amount;
  };

  const tile = (index: number) => {
    const day = addDays(start, index);
    const key = isoDay(day);
    const due = byDay.get(key);
    const amount = due ? owed(due) : 0;
    const level = amount > 0 ? Math.max(1, Math.ceil((amount / most) * LEVELS)) : 0;
    const settled = Boolean(due?.every((item) => !isOpen(item)));
    const estimated = Boolean(due?.some((item) => item.estimated));
    const className = [
      "cal-cell",
      key === todayIso && "today",
      key < todayIso && !amount && "past",
      level && `heat-${level}`,
      settled && "settled",
      estimated && "estimated",
      key === selected && "selected",
    ]
      .filter(Boolean)
      .join(" ");
    // The month goes on its own small line, where the grid starts and where a month begins.
    const label = (
      <span className="cal-day">
        {(index === 0 || day.getDate() === 1) && <span className="cal-month">{t.dates.monthTick(day.getMonth())}</span>}
        {day.getDate()}
      </span>
    );
    if (!due) {
      return (
        <div key={key} className={className} aria-hidden="true">
          {label}
        </div>
      );
    }
    const summary = settled ? t.payments.allPaid : estimated ? t.payments.toPayEstimated(money(amount)) : t.payments.toPay(money(amount));
    return (
      <button
        key={key}
        type="button"
        className={className}
        aria-pressed={key === selected}
        aria-label={t.payments.tile(shortDay(key), due.length, summary, due.some((item) => item.payment.state === "overdue" && !item.estimated))}
        onClick={() => setSelected(key)}
      >
        {label}
        <span className="cal-amount">{settled ? "✓" : estimated ? `≈${tileMoney(amount)}` : tileMoney(amount)}</span>
        <span className="cal-count">{t.payments.cards(due.length)}</span>
      </button>
    );
  };

  return (
    <div className="payment-calendar">
      {overdue.length > 0 && (
        <p className="notice error">
          <span aria-hidden="true">! </span>
          {t.payments.overdueList(t.common.list(overdue.map((p) => `${cardName(p)} ${money(p.remaining_cents)}`)))}
        </p>
      )}

      <div className="payment-calendar-body">
        <div className="calendar-wrap">
          <div className="calendar" role="group" aria-label={t.payments.calendar}>
            {t.dates.weekdaysFromMonday.map((name, index) => (
              <span key={index} className="cal-weekday" aria-hidden="true">
                {name}
              </span>
            ))}
            {Array.from({ length: weeks * 7 }, (_, index) => tile(index))}
          </div>
          <Legend />
        </div>

        {selected && chosen.length > 0 && (
          <div className="cal-details">
            <h3>{t.payments.day(dayHeading(selected), chosen.length, owed(chosen) > 0 ? owedText(chosen) : null)}</h3>
            <ul className="payments">
              {chosen.map((due) =>
                due.estimated ? (
                  <EstimateLine key={`${due.payment.account_id}-next`} due={due} today={today} />
                ) : (
                  <PaymentLine key={due.payment.account_id} payment={due.payment} />
                ),
              )}
            </ul>
            {chosen.some((due) => due.estimated) && <p className="payments-footnote">{t.payments.estimateNote}</p>}
          </div>
        )}
      </div>

      {undated.length > 0 && <p className="payments-footnote">{t.payments.undated(t.common.list(undated.map(cardName)))}</p>}
    </div>
  );
}
