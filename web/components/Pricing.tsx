"use client";
import { track } from "@/lib/analytics";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Check as CheckIcon, Send } from "lucide-react";
import { ACCOUNTS_URL, captureCampaign, loginUrl, useAccount } from "@/lib/account";
import { ROWS, TELEGRAM_BOT_URL, TIERS, perMonthNote, priceLabel, type Period, type TierId } from "@/lib/tiers";

// The plans table. Checkout happens on accounts.cryptoopsec.com (card through Stripe,
// or USDC/USDT on Base, Arbitrum, Ethereum or Solana); signed-out visitors sign in
// with a wallet first and land on the same plan. Enterprise is a request, set up by hand.
//
// Layout: one card per tier up to the lg breakpoint, the comparison table above it.

const Check = () => <CheckIcon className="h-4 w-4 text-emerald-300" strokeWidth={2.25} aria-label="Included" role="img" />;
const Cell = ({ v }: { v: string | boolean }) =>
  v === true ? <Check /> : v === false ? <span className="text-muted">No</span> : <span>{v}</span>;

const checkoutUrl = (id: TierId, period: Period) =>
  id === "enterprise" ? `${ACCOUNTS_URL}/account?waitlist=enterprise` : `${ACCOUNTS_URL}/account?checkout=${id}&period=${period}#billing`;

export default function Pricing({ heading = "h2" }: { heading?: "h1" | "h2" }) {
  const { loading, user } = useAccount();
  const [period, setPeriod] = useState<Period>("month");

  useEffect(() => { captureCampaign(); }, []);

  const current = user && user.plan !== "free" ? user.plan : null;

  const go = (id: TierId) => {
    track("checkout_open", `${id}:${period}`);
    const dest = checkoutUrl(id, period);
    window.location.assign(user ? dest : loginUrl(dest));
  };

  const cta = (id: TierId) => {
    if (id === "free") return <Link href="/analyze" className="btn-ghost w-full">Start free</Link>;
    if (current === id) {
      return <a href={`${ACCOUNTS_URL}/account#billing`} className="btn-ghost w-full !border-emerald-500/40 !text-emerald-300">Manage your plan</a>;
    }
    const label = id === "enterprise" ? "Talk to us" : current ? `Switch to ${id === "pro" ? "Pro" : "Business"}` : `Get ${id === "pro" ? "Pro" : "Business"}`;
    return (
      <button type="button" onClick={() => go(id)} disabled={loading} className={id === "enterprise" ? "btn-ghost w-full" : "btn w-full"}>
        {label}
      </button>
    );
  };

  const Price = ({ id }: { id: TierId }) => {
    const t = TIERS.find((x) => x.id === id)!;
    const note = perMonthNote(t, period);
    return (
      <>
        <div className="text-sm font-normal text-brand">{priceLabel(t, period)}</div>
        {note && <div className="text-xs font-normal text-muted">{note}</div>}
      </>
    );
  };

  const Heading = heading;

  return (
    <section id="pricing" className="scroll-mt-24">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Heading className={heading === "h1" ? "text-2xl font-semibold text-white sm:text-3xl" : "section-title"}>
            Plans
          </Heading>
          <p className="mt-2 max-w-2xl text-sm text-muted">
            The score is free and the same for everyone. Paid plans add alerts in Telegram, API keys with monthly quotas,
            agent access at volume, the Tools page and deeper data.
          </p>
        </div>
        <div className="inline-flex rounded-lg border border-edge p-0.5 text-sm" role="group" aria-label="Billing period">
          {(["month", "year"] as Period[]).map((p) => (
            <button key={p} type="button" onClick={() => setPeriod(p)} aria-pressed={period === p}
              className={`rounded-md px-3 py-1.5 ${period === p ? "bg-brand/15 text-white" : "text-muted hover:text-white"}`}>
              {p === "month" ? "Monthly" : "Yearly, 2 months free"}
            </button>
          ))}
        </div>
      </div>

      {/* the alerts bot: the paid plans' most tangible extra, shown before the grid */}
      <div className="mt-4 flex flex-col gap-3 rounded-lg border border-brand/40 bg-brand/5 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex gap-3">
          <Send className="mt-0.5 h-5 w-5 shrink-0 text-brand" aria-hidden />
          <div>
            <div className="font-semibold text-white">Alerts in Telegram, from Pro</div>
            <p className="mt-1 text-sm text-muted">
              Watch a token and get a message when it changes tier, picks up a gate flag, moves sharply in score, or has a large
              unlock in the next 7 days. Checked daily. Manage the list from the chat with /watch and /list; Business sends
              alerts to your team&apos;s group.
            </p>
          </div>
        </div>
        <a href={TELEGRAM_BOT_URL} target="_blank" rel="noopener" onClick={() => track("cta_click", "pricing_telegram")}
          className="btn-ghost shrink-0 whitespace-nowrap">Try /score in the bot</a>
      </div>

      {/* phones and tablets: a card per tier */}
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:hidden">
        {TIERS.map((t) => (
          <div key={t.id} className={`card flex flex-col ${t.id === "pro" ? "border-brand/50" : ""}`}>
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="text-lg font-semibold text-white">{t.name}</h3>
              <div className="text-right"><Price id={t.id} /></div>
            </div>
            <div className="text-sm text-muted">{t.tagline}</div>
            <div className="mt-1 text-xs text-muted">For: {t.audience}</div>
            <div className="mt-3">{cta(t.id)}</div>
            <ul className="mt-4 space-y-2 text-sm">
              {ROWS.map((r) => (
                <li key={r.label} className="flex items-start justify-between gap-3 border-t border-edge/60 pt-2">
                  <span className="text-muted">{r.label}</span>
                  <span className="shrink-0 text-right text-white"><Cell v={r.values[t.id]} /></span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      {/* desktop: the comparison table */}
      <div className="card !p-0 scroll-x mt-4 hidden lg:block">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-edge align-top">
              <th className="p-4 text-left align-bottom text-sm font-medium text-muted">Compare plans</th>
              {TIERS.map((t) => (
                <th key={t.id} className={`w-[19%] p-4 text-left ${t.id === "pro" ? "bg-brand/5" : ""}`}>
                  <div className="text-lg font-semibold text-white">{t.name}</div>
                  <Price id={t.id} />
                  <div className="mt-1 text-xs font-normal text-muted">{t.tagline}</div>
                  <div className="mt-3 font-normal">{cta(t.id)}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => (
              <tr key={r.label} className="border-b border-edge/60">
                <td className="p-4">
                  <div className="font-medium text-white">{r.label}</div>
                  {r.hint && <div className="text-xs text-muted">{r.hint}</div>}
                </td>
                {TIERS.map((t) => (
                  <td key={t.id} className={`p-4 align-top ${t.id === "pro" ? "bg-brand/5" : ""}`}><Cell v={r.values[t.id]} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="mt-3 text-xs text-muted">
        Pay by card (renews automatically, cancel any time) or with USDC or USDT on Base, Arbitrum, Ethereum or Solana (a fixed
        period, no renewal). Checkout is on your CryptoOpsec account; signing in is a wallet signature, no email needed.
      </p>
    </section>
  );
}
