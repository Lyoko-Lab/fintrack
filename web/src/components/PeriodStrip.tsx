import type { CSSProperties } from "react";
import type { BenefitPeriod, CardBenefit } from "../api";
import { money, rangeLabel, shortDay } from "../format";
import { messages, useI18n } from "../i18n";

/**
 * How a period looks: what the server says, except that a credit that never reaches the statement, or
 * an award, isn't "missed" unless the user said it went unused.
 */
export function shownStatus(benefit: CardBenefit, period: BenefitPeriod): string {
  const marksOnly = benefit.tracking === "manual" || benefit.tracking === "award";
  return marksOnly && period.status === "missed" && period.marked !== false ? "unmarked" : period.status;
}

/** A period by name: "November 2026", "Q4 2026", "July–December 2026", "2026", or the card year's dates. */
export function periodName(benefit: CardBenefit, period: BenefitPeriod): string {
  const words = messages();
  const [year, month] = period.start.split("-").map(Number);
  switch (benefit.cadence) {
    case "monthly":
      return words.dates.month(month - 1, year);
    case "quarterly":
      return words.benefits.quarter(Math.ceil(month / 3), year);
    case "semiannual":
      return words.benefits.half(month <= 6 ? 1 : 2, year);
    case "annual":
      return words.dates.year(year);
    case "card_year":
      return rangeLabel(period.start, period.end);
  }
}

/** Where a period stands, in words: "$25 used", "$75 still to use", "expired unused", "$1,200 to go". */
function statusText(benefit: CardBenefit, period: BenefitPeriod): string {
  const words = messages().benefits.status;
  const cents = period.cents;
  const used = period.used_cents ?? 0;
  if (benefit.tracking === "spend") {
    switch (period.status) {
      case "used":
        return period.marked ? words.markedEarned : words.earned;
      case "open":
        return words.toGo(money(Math.max((benefit.spend_cents ?? 0) - (period.spent_cents ?? 0), 0), { whole: true }));
      case "upcoming":
        return words.upcoming;
      default:
        return words.notReached;
    }
  }
  switch (shownStatus(benefit, period)) {
    case "used":
      if (period.marked) return words.marked;
      if (period.seen) return words.seen(period.seen.name ?? "", shortDay(period.seen.date));
      return cents === null ? words.done : words.used(money(used));
    case "partial":
      return words.partial(money(used), money(cents));
    case "open":
      if (cents === null) return benefit.tracking === "award" ? words.toUse : words.toDo;
      return words.open(money(cents - used));
    case "upcoming":
      return words.upcoming;
    case "missed":
      return period.marked === false ? words.markedUnused : cents === null ? words.notDone : words.missed;
    default:
      return words.unmarked;
  }
}

/**
 * A benefit's periods this year as a row of cells, one per month, quarter, half or year, shaded by
 * how much of each was used. Each cell names its period and state, and clicking one says it was used,
 * or wasn't: for credits that never reach the statement, and for a purchase that showed one used wrongly.
 */
export function PeriodStrip({
  benefit,
  disabled,
  onToggle,
}: {
  benefit: CardBenefit;
  disabled: boolean;
  onToggle(period: BenefitPeriod): void;
}) {
  const { t } = useI18n();
  return (
    <span className="period-strip" style={{ "--periods": benefit.periods.length } as CSSProperties}>
      {benefit.periods.map((period) => {
        const label = t.benefits.period(periodName(benefit, period), statusText(benefit, period));
        // Credits that filled a period, or purchases that earned it, leave nothing to say.
        const filled = period.status === "used" && !period.marked && !period.seen;
        const hint =
          period.marked === null && period.seen
            ? t.benefits.toggleSeenHint
            : period.marked === false
              ? t.benefits.toggleUnusedHint
              : benefit.tracking === "spend"
                ? t.benefits.toggleEarnedHint
                : t.benefits.toggleHint;
        // A reward for spending fills with the purchases made toward it.
        const progress =
          benefit.tracking === "spend" && benefit.spend_cents && period.status === "open"
            ? Math.min((period.spent_cents ?? 0) / benefit.spend_cents, 1)
            : null;
        return (
          <button
            key={period.start}
            type="button"
            className={`period-cell ${shownStatus(benefit, period)}${period.marked ? " marked" : ""}${progress === null ? "" : " progress"}`}
            style={progress === null ? undefined : ({ "--progress": `${Math.round(progress * 100)}%` } as CSSProperties)}
            aria-label={label}
            aria-pressed={period.status === "used"}
            title={period.status === "upcoming" || filled ? label : t.benefits.withHint(label, hint)}
            disabled={disabled || period.status === "upcoming" || filled}
            onClick={() => onToggle(period)}
          />
        );
      })}
    </span>
  );
}
