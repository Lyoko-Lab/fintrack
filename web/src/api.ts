// Typed client for the Fintrack API (src/fintrack/app.py). Money is always integer cents,
// signed from the owner's point of view: money in > 0, money out < 0.
import { serverError } from "./i18n";

export type FlowType = "income" | "expense" | "transfer";
export type ItemStatus = "active" | "login_required" | "error";
export type Granularity = "day" | "week" | "month" | "year";
export type CompareMode = "previous" | "year" | "average";
export type MatchField = "merchant" | "description";
export type Direction = "inflow" | "outflow";

export interface Item {
  id: number;
  institution_name: string | null;
  status: ItemStatus;
  transactions_status: string | null;
  last_synced_at: string | null;
  last_error: string | null;
}

export interface SyncRun {
  id: number;
  triggered_by: string;
  status: "running" | "success" | "partial" | "failed";
  started_at: string;
  finished_at: string | null;
}

export interface Status {
  env: "sandbox" | "production";
  plaid_configured: boolean;
  syncing: boolean;
  items: Item[];
  last_run: SyncRun | null;
  last_success_at: string | null;
}

export interface Account {
  id: number;
  item_id: number;
  name: string; // the user's nickname, else the bank's name
  bank_name: string;
  nickname: string | null;
  excluded: number; // 1: left out of totals and the forecast
  official_name: string | null;
  mask: string | null;
  type: string;
  subtype: string | null;
  current_cents: number | null;
  available_cents: number | null;
  limit_cents: number | null;
  balance_as_of: string | null;
  institution_name: string | null;
  card_product: string | null; // the card the user chose; "none": nothing to track; null: recognized from its names
  card_year_month: number | null; // 1-12, when the card year starts; null: from the annual fee
}

export interface AccountEdit {
  nickname?: string | null; // null: back to the bank's name
  excluded?: boolean;
  card_product?: string | null;
  card_year_month?: number | null;
}

export interface Comparison {
  current: number;
  previous: number;
}

/** A credit card's latest statement and what is left to pay on it. Amounts owed are positive. */
export interface CardPayment {
  account_id: number;
  account_name: string;
  account_mask: string | null;
  institution_name: string | null;
  statement_date: string | null;
  statement_cents: number | null;
  minimum_cents: number | null;
  due_date: string | null;
  last_payment_cents: number | null;
  last_payment_date: string | null;
  is_overdue: boolean | null;
  paid_cents: number; // paid into the card since the statement was issued
  remaining_cents: number | null; // still to pay on the statement; null when its amount is unknown
  days_left: number | null; // until the due date; negative once it has passed
  state: "due" | "overdue" | "paid";
  issued_on: string | null; // the statement date, estimated when the bank leaves it out
  upcoming: { due_date: string; amount_cents: number }[]; // the next statements, as the forecast expects them
}

/** One day of the cash flow forecast's line: net cash position, and the cash in the bank alone. */
export interface BalancePoint {
  date: string;
  net: number;
  cash: number;
}

/** Something the forecast expects on a day: recurring money in or out, or a card payment from the bank. */
export interface ForecastEvent {
  date: string;
  kind: "in" | "out" | "card";
  name: string;
  amount: number; // signed
  account_type: "depository" | "credit"; // where the money moves; card payments leave the bank
}

export interface RecurringSeries {
  name: string;
  direction: "in" | "out";
  cadence: "weekly" | "biweekly" | "semimonthly" | "monthly";
  amount: number; // signed, the typical recent amount
  next_date: string;
  account_name: string;
  account_type: "depository" | "credit";
}

export interface Forecast {
  today: string;
  as_of: string | null;
  history: BalancePoint[]; // the last 60 days, through today
  forecast: BalancePoint[]; // the next 60 days
  events: ForecastEvent[];
  recurring: RecurringSeries[];
  daily_spending: number; // everyday spending per day, recurring items aside
  cards_without_due_date: number; // their payments can't be placed
}

export interface Period {
  start: string;
  end: string;
}

export interface Overview {
  today: string;
  period: Period;
  previous_period: Period;
  income: Comparison;
  spending: Comparison;
  net_cash: Comparison & { cash: number; debt: number; as_of: string | null };
}

export interface LedgerRow {
  id: number;
  transaction_date: string;
  posted_date: string;
  pending: number;
  amount_cents: number;
  display_name: string | null;
  merchant_name: string | null;
  description: string | null;
  original_description: string | null;
  logo_url: string | null;
  pfc_detailed: string | null;
  account_id: number;
  account_name: string;
  account_mask: string | null;
  account_type: string;
  institution_name: string | null;
  category_id: string | null;
  category_name: string | null;
  category_group: string | null;
  flow_type: FlowType | null;
  category_edited: number;
  category_rule: string | null;
  user_rule_id: number | null;
  user_rule_field: MatchField | null;
  user_rule_pattern: string | null;
  transfer_peer_id: number | null;
  peer_account_name: string | null;
  peer_account_mask: string | null;
  note: string | null;
}

export interface Cursor {
  before: string;
  before_id: number;
}

export interface ActivityPage {
  items: LedgerRow[];
  next: Cursor | null;
}

export interface ActivityFilters {
  q?: string;
  account_id?: number;
  category_id?: string;
  flow_type?: FlowType;
  date_from?: string;
  date_to?: string;
}

export interface FlowTotals {
  income: number;
  spending: number;
  net: number;
}

export interface TrendPeriod extends Period, FlowTotals {
  complete: boolean; // false for the period still running, which ends today
}

export interface Trend {
  granularity: Granularity;
  today: string;
  periods: TrendPeriod[];
}

export interface CategoryAmount {
  id: string;
  name: string;
  current: number; // spending for expense categories, income for income ones
  comparison: number;
}

export interface CategoryGroup extends CategoryAmount {
  children: CategoryAmount[]; // empty when the category has no subcategories
}

export interface Breakdown {
  granularity: Granularity;
  comparison: CompareMode;
  period: Period & { complete: boolean };
  comparison_periods: Period[];
  totals: { current: FlowTotals; comparison: FlowTotals };
  spending: CategoryGroup[];
  income: CategoryGroup[];
  featured: string[]; // the past year's biggest spending groups, in order: the donut gives them fixed colors
}

export interface RuleCondition {
  match_field: MatchField;
  pattern: string;
  direction: Direction | null; // null: money moving either way
}

export interface Rule extends RuleCondition {
  id: number;
  category_id: string;
  category_name: string;
  flow_type: FlowType;
  transaction_count: number;
  created_at: string;
  updated_at: string;
}

export interface RuleChanges {
  pattern?: string;
  direction?: Direction | null;
  category_id?: string;
}

export interface Category {
  id: string;
  parent_id: string | null;
  name: string;
  kind: FlowType;
  assignable: number;
}

export interface TransactionEdit {
  category_id?: string | null;
  note?: string | null;
  benefit_id?: string | null; // the benefit a credit pays back; "none": no benefit; null: recognize it again
}

export type Cadence = "monthly" | "quarterly" | "semiannual" | "annual" | "card_year";
export type PeriodStatus = "used" | "open" | "upcoming" | "partial" | "missed";
/** statement: credits on the statement; manual: never on the statement, so the user marks it; award: a free
 * night or certificate the issuer deposits, marked once used; spend: earned once the card's purchases reach a threshold. */
export type BenefitTracking = "statement" | "manual" | "award" | "spend";

/** One period of a benefit: a month, a quarter, half a year, a year or a card year. Amounts are positive. */
export interface BenefitPeriod {
  start: string;
  end: string;
  deadline: string; // the end, or the day by which something has to be done
  cents: number | null; // null: something to do rather than money back
  used_cents: number | null;
  found_cents: number; // the statement credits found for it, before the cap
  spent_cents: number | null; // a reward for spending: the period's purchases so far
  marked: boolean | null; // the user's say: used (or earned), not used, or null to go by the transactions
  seen: BenefitCredit | null; // a credit spent at checkout: the purchase it came off, which shows it used
  status: PeriodStatus;
}

export interface CardBenefit {
  id: string; // "<product>.<benefit>"
  name: string;
  note: string;
  cadence: Cadence;
  tracking: BenefitTracking;
  enroll: boolean;
  ends: string | null;
  spend_cents: number | null; // a reward for spending: the purchases in a period that earn it
  from_purchases: boolean; // a credit spent at checkout: a period with a purchase from its merchants counts as used
  any_card: boolean; // ...a purchase on any of the issuer's cards, not only this one
  periods: BenefitPeriod[]; // this year's, or the current card year
  current: BenefitPeriod | null; // the one today is in
  value_cents: number;
  used_cents: number;
  left_cents: number; // what the current and coming periods still hold
  missed_cents: number; // what ended unused, as far as the statement shows
}

export interface BenefitTotals {
  value_cents: number;
  used_cents: number;
  left_cents: number;
  missed_cents: number;
}

export interface CardIdentity {
  account_id: number;
  account_name: string;
  account_mask: string | null;
  institution_name: string | null;
  excluded: number;
  product_id: string | null;
  product_name: string | null;
  card_product: string | null; // the user's choice, as on Account
  detected_product_id: string | null; // what the card's names show
}

export interface BenefitCredit {
  id: number;
  date: string;
  amount_cents: number;
  name: string | null;
}

export interface CardBenefits extends CardIdentity {
  card_year: { month: number; source: "setting" | "annual_fee" | "assumed"; start: string; end: string } | null;
  benefits: CardBenefit[];
  credits: (BenefitCredit & { benefit_id: string; counted_on: string; assigned: boolean })[];
  unrecognized: BenefitCredit[]; // money back that looks like a statement credit but matched no benefit
  totals: BenefitTotals;
}

export interface EndingBenefit {
  account_id: number;
  account_name: string;
  account_mask: string | null;
  product_name: string;
  benefit_id: string;
  name: string;
  tracking: BenefitTracking;
  period_start: string;
  deadline: string;
  days_left: number;
  left_cents: number | null; // null: something to do
}

export interface CardProductOption {
  id: string;
  issuer: string;
  name: string;
  benefits: number;
}

export interface Benefits {
  today: string;
  year: number;
  as_of: string; // the date the benefit terms were last checked
  products: CardProductOption[];
  cards: CardBenefits[];
  untracked: CardIdentity[]; // cards with no product, or one with nothing to track
  totals: BenefitTotals; // cards left out of totals aside
  ending: EndingBenefit[]; // soonest first
}

export interface BenefitMark {
  account_id: number;
  benefit_id: string;
  period_start: string;
  used: boolean;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : null;
    throw new Error(message ? serverError(message) : `${response.status} ${response.statusText}`);
  }
  return body as T;
}

function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
const patch = <T>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export const api = {
  status: () => request<Status>("/api/status"),
  overview: () => request<Overview>("/api/overview"),
  cardPayments: () => request<CardPayment[]>("/api/card-payments"),
  forecast: () => request<Forecast>("/api/forecast"),
  accounts: () => request<Account[]>("/api/accounts"),
  editAccount: (id: number, changes: AccountEdit) => patch<Account>(`/api/accounts/${id}`, changes),
  categories: () => request<Category[]>("/api/categories"),
  activity: (filters: ActivityFilters, cursor: Cursor | null, limit = 50) =>
    request<ActivityPage>(`/api/activity${query({ ...filters, ...cursor, limit })}`),
  editTransaction: (id: number, changes: TransactionEdit) => patch<LedgerRow>(`/api/transactions/${id}`, changes),
  benefits: () => request<Benefits>("/api/benefits"),
  markBenefit: (mark: BenefitMark) => post<null>("/api/benefits/marks", mark),
  rules: () => request<Rule[]>("/api/rules"),
  saveRule: (rule: RuleCondition & { category_id: string }) => post<Rule>("/api/rules", rule),
  editRule: (id: number, changes: RuleChanges) => patch<Rule>(`/api/rules/${id}`, changes),
  deleteRule: (id: number) => request<null>(`/api/rules/${id}`, { method: "DELETE" }),
  // A POST, so what the user types stays out of the server's access log.
  previewRule: (condition: RuleCondition) => post<{ matches: number }>("/api/rules/preview", condition),
  trend: (granularity: Granularity) => request<Trend>(`/api/insights/trend${query({ granularity })}`),
  breakdown: (granularity: Granularity, start: string | null, compare: CompareMode) =>
    request<Breakdown>(`/api/insights/breakdown${query({ granularity, start, compare })}`),
  startSync: () => post<{ started: boolean }>("/api/sync"),
  linkToken: (itemId?: number) => post<{ link_token: string }>("/api/link/token", { item_id: itemId ?? null }),
  exchange: (publicToken: string, institutionId: string | null, institutionName: string | null) =>
    post<{ item_id: number }>("/api/link/exchange", {
      public_token: publicToken,
      institution_id: institutionId,
      institution_name: institutionName,
    }),
  reconnected: (itemId: number) => post<{ item_id: number }>(`/api/items/${itemId}/reconnected`),
};
