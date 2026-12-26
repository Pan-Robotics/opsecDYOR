import type { Metadata } from "next";
import Link from "next/link";
import Pricing from "@/components/Pricing";
import { breadcrumbJsonLd, faqJsonLd, jsonLd, pageMeta } from "@/lib/seo";

// The plans page: the same table as the home page, with the questions a person
// has before paying. Server-rendered copy; checkout is on the accounts service.
export const metadata: Metadata = pageMeta({
  title: "Plans: free research, paid API keys, MCP and tools",
  description: "DYOR's analyzer, screener, compare view and token pages are free for everyone. Pro ($7.99 a month) and Business ($39.99 a month, 5 seats, more at $5.99 each) add API keys, the hosted MCP server at scale, the Tools page, deeper data and alerts. Pay by card or in USDC or USDT.",
  path: "/pricing",
});

const FAQ = [
  { q: "Is DYOR still free?",
    a: "Yes. The analyzer, screener, compare view and every token page are free, need no account, and stay that way. Free includes 10 live analyses a day and 25 API or MCP calls a day." },
  { q: "What do the paid tiers add?",
    a: "Alerts and depth rather than a different score: watchlist alerts in Telegram (a message when a watched token changes tier, picks up a gate flag, moves sharply in score, or has a large unlock coming; webhooks too), API keys with a monthly quota, keyed access to the hosted MCP server for AI agents, the full Tools page, and deeper data such as score history and the unlock calendar. Business adds seats and sends alerts to your team's Telegram group; Enterprise is a custom quota with an SLA." },
  { q: "How do Telegram alerts work?",
    a: "Watch tokens on DYOR (or with /watch in the bot), then connect Telegram from your account page: one tap opens the bot and links the chat. DYOR checks your watchlist daily and after each weekly board run, and messages you only when something changed. Anyone can use /score in the bot; alerts come with Pro." },
  { q: "Does paying change my scores?",
    a: "No. One scoring model runs for everyone and the paid upstream data feeds it for everyone. A free visitor and a paying subscriber see the same number for the same token; subscriptions fund the data and buy access to more of it." },
  { q: "How do API keys work?",
    a: "Create a key on your CryptoOpsec account page and send it as a bearer token or an X-API-Key header; MCP clients that only take a URL (such as a claude.ai connector) can add ?key= to the server URL. Calls made with a key count against your plan rather than the anonymous allowance. Keys are shown once and can be revoked at any time." },
  { q: "What does it cost?",
    a: "Pro is $7.99 a month or $79.90 a year; Business is $39.99 a month or $399.90 a year and includes 5 seats; extra seats are $5.99 a month ($59.90 a year) each. Enterprise is priced per deal." },
  { q: "How do I pay?",
    a: "By card through Stripe, which renews automatically and can be cancelled any time from the billing portal, or in USDC or USDT on Base, Arbitrum, Ethereum or Solana, which buys a fixed month or year with no renewal. Time already paid for is never lost: buying the same plan again adds to it, and switching plans converts the remaining time at its value." },
  { q: "How do seats work on Business?",
    a: "The account that buys Business creates a team and sends invite links. Each member signs in with their own wallet and shares the plan's quotas and keys allowance. Members can leave, and the owner can remove them, at any time. Business includes 5 seats and 5 API keys; the owner can add seats at $5.99 a month each (up to 50 in all), and each extra seat brings one more API key. Seats added mid-period are prorated, by card or in stablecoins." },
];

export default function PricingPage() {
  return (
    <div className="space-y-10">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(faqJsonLd(FAQ)) }} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(breadcrumbJsonLd([
        { name: "Home", path: "/" }, { name: "Plans", path: "/pricing" },
      ])) }} />
      <Pricing heading="h1" />
      <section>
        <h2 className="mb-3 font-semibold text-white">Questions</h2>
        <div className="space-y-3">
          {FAQ.map(({ q, a }) => (
            <details key={q} className="card group">
              <summary className="cursor-pointer font-medium text-white">{q}</summary>
              <p className="mt-2 text-sm text-muted">{a}</p>
            </details>
          ))}
        </div>
        <p className="mt-4 text-sm text-muted">
          Meanwhile: <Link href="/analyze" className="text-brand hover:text-brand2">analyze a token</Link>,{" "}
          <Link href="/screener" className="text-brand hover:text-brand2">open the screener</Link> or{" "}
          <Link href="/api-mcp" className="text-brand hover:text-brand2">read the API and MCP docs</Link>.
        </p>
      </section>
    </div>
  );
}
