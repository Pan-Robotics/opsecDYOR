// The plans, one place for the home page table and the pricing page. Prices and
// limits mirror the accounts service (opsecAccounts src/plans.ts), which sells and
// enforces them; keep the two in step.
/** The alerts bot: /score works for anyone; alerts need Pro. */
export const TELEGRAM_BOT_URL = "https://t.me/CryptoOpSec_Alerts_bot";

export type TierId = "free" | "pro" | "business" | "enterprise";
export type Period = "month" | "year";

export type Tier = {
  id: TierId; name: string; tagline: string; audience: string; paid: boolean;
  /** cents per period; null = not sold online */
  cents: Record<Period, number> | null;
};

export const TIERS: Tier[] = [
  { id: "free", name: "Free", tagline: "The research, open to everyone", audience: "Anyone doing their own research", paid: false, cents: { month: 0, year: 0 } },
  { id: "pro", name: "Pro", tagline: "Telegram alerts, keys, agents, tools", audience: "Analysts and agent builders", paid: true, cents: { month: 799, year: 7990 } },
  { id: "business", name: "Business", tagline: "Pro for a team, alerts in your group chat", audience: "Funds, research desks, trading teams", paid: true, cents: { month: 3999, year: 39990 } },
  { id: "enterprise", name: "Enterprise", tagline: "Your quota, your terms", audience: "Platforms and data buyers", paid: true, cents: null },
];

export const PAID_TIERS = TIERS.filter((t) => t.paid);
export const tierById = (id: string) => TIERS.find((t) => t.id === id);

const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;

/** "$7.99 a month", "$79.90 a year", "$0", "Custom". */
export function priceLabel(t: Tier, period: Period): string {
  if (!t.cents) return "Custom";
  if (t.cents.month === 0) return "$0";
  return `${usd(t.cents[period])} ${period === "year" ? "a year" : "a month"}`;
}

/** "$6.66 a month, billed yearly" under a yearly price. */
export function perMonthNote(t: Tier, period: Period): string | null {
  if (period !== "year" || !t.cents || t.cents.year === 0) return null;
  return `${usd(Math.round(t.cents.year / 12))} a month, billed yearly`;
}

// true: included; false: not included; string: the allowance or the shape it takes.
export type Row = { label: string; hint?: string; values: Record<TierId, string | boolean> };

export const ROWS: Row[] = [
  { label: "Analyzer, screener, compare, token pages", hint: "The score is the same for everyone; no account needed",
    values: { free: true, pro: true, business: true, enterprise: true } },
  { label: "Telegram alerts bot", hint: "A message when a watched token changes tier, picks up a gate flag, moves sharply in score, or has a large unlock in the next 7 days. Checked daily. Webhooks too.",
    values: { free: "/score in the bot", pro: "Your watchlist, in Telegram", business: "Team group chat", enterprise: "Custom routing" } },
  { label: "Live analyses per day", hint: "Fresh pulls from the sources, on top of the weekly board",
    values: { free: "10", pro: "200", business: "2,000", enterprise: "Custom" } },
  { label: "Tools: portfolio scorer, barbell builder, backtest",
    hint: "Free: 3 holdings, 2 satellites, the backtest summary",
    values: { free: "Sample", pro: true, business: true, enterprise: true } },
  { label: "REST API", hint: "Scores, tiers, percentiles and derived metrics, documented on the API page",
    values: { free: "25 calls a day", pro: "1 key, 10,000 calls a month", business: "5 keys (+1 per extra seat), 100,000 calls a month", enterprise: "Custom quota, SLA" } },
  { label: "Hosted MCP server for AI agents", hint: "Claude, Cursor and other agents call DYOR as tools",
    values: { free: "Shares the 25 a day", pro: "Keyed, shares the API quota", business: "Keyed, shares the API quota", enterprise: "Custom" } },
  { label: "Deeper data", hint: "Score history, the 12-month unlock calendar, developer and social figures over time",
    values: { free: "Locked preview", pro: true, business: true, enterprise: true } },
  { label: "Seats", hint: "Business: each extra seat is $5.99 a month ($59.90 a year) and adds one API key",
    values: { free: "1", pro: "1", business: "5, then $5.99 a seat", enterprise: "Custom" } },
  { label: "Support", values: { free: "Public channels", pro: "Priority", business: "Priority", enterprise: "Dedicated" } },
];
