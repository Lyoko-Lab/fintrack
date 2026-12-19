import type { CSSProperties } from "react";
import type { BenefitPeriod, CardBenefit } from "../api";
import { money, rangeLabel } from "../format";
import { messages, useI18n } from "../i18n";

/** How a period looks: what the server says, except that a hand-marked benefit or an award nobody marked isn't "missed". */
export function shownStatus(benefit: CardBenefit, period: BenefitPeriod): string {
  const marksOnly = benefit.tracking === "manual" || benefit.tracking === "award";
  return marksOnly && period.status === "missed" ? "unmarked" : period.status;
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
      return period.marked ? words.marked : cents === null ? words.done : words.used(money(used));
    case "partial":
      return words.partial(money(used), money(cents));
    case "open":
      if (cents === null) return benefit.tracking === "award" ? words.toUse : words.toDo;
      return words.open(money(cents - used));
    case "upcoming":
      return words.upcoming;
    case "missed":
      return cents === null ? words.notDone : words.missed;
    default:
      return words.unmarked;
  }
}

/**
 * A benefit's periods this year as a row of cells, one per month, quarter, half or year, shaded by
 * how much of each was used. Each cell names its period and state, and clicking one marks it used
 * (or takes the mark back), for credits that never reach the statement.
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
        const hint = benefit.tracking === "spend" ? t.benefits.toggleEarnedHint : t.benefits.toggleHint;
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
            aria-pressed={period.marked}
            title={period.status === "upcoming" ? label : `${label}. ${hint}`}
            disabled={disabled || period.status === "upcoming"}
            onClick={() => onToggle(period)}
          />
        );
      })}
    </span>
  );
}
