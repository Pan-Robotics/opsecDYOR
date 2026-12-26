import type { Metadata } from "next";
import Link from "next/link";
import { SITE, appJsonLd, jsonLd } from "@/lib/seo";
import VideoEmbed from "@/components/VideoEmbed";
import Pricing from "@/components/Pricing";
import { BookOpen, Bot, ChartPie, Gauge, ListFilter, LockOpen, ScanSearch, ShieldAlert, TrendingUp, type LucideIcon } from "lucide-react";

export const metadata: Metadata = {
  title: { absolute: SITE.title },
  description: SITE.description,
  alternates: { canonical: "/" },
};

const FEATURES: { href: string; icon: LucideIcon; title: string; body: string }[] = [
  {
    href: "/analyze", icon: ScanSearch, title: "Analyze a token",
    body: "Search by name, ticker or contract address on any chain. You get a 0 to 100 score, an A to D tier, gate flags, a market snapshot, a peer ranking and an analyst memo.",
  },
  {
    href: "/screener", icon: ListFilter, title: "Screener",
    body: "Rank every scored token by composite score, by one domain or by one metric. Filter by asset class, tier, gate flags and coverage, then compare your picks side by side.",
  },
  {
    href: "/tools", icon: ChartPie, title: "Portfolio, barbell and backtest",
    body: "Score a whole portfolio, build a barbell of BTC plus qualified smaller positions, and check whether past tiers predicted later returns.",
  },
  {
    href: "/narratives", icon: TrendingUp, title: "Narrative rotation",
    body: "See which sectors are gaining momentum, ranked across more than 700 CoinGecko categories.",
  },
  {
    href: "/methodology", icon: BookOpen, title: "Methodology",
    body: "Every weight, tier threshold, gate and metric definition is published, so you can see why a token scored the way it did.",
  },
];

const STEPS = [
  ["Collect", "Market, revenue, on-chain, holder and developer data from DefiLlama, CoinGecko, Santiment, Coin Metrics, GoPlus, DexScreener, growthepie, Ethplorer, GitHub and Sourcify."],
  ["Classify", "Each token is typed as DeFi, L1, monetary, memecoin or stablecoin, and judged on what matters for that type."],
  ["Measure", "Ratios such as price to fees, FDV to market cap, unlock overhang and holder concentration."],
  ["Score", "Each metric is ranked against same-class peers and weighted by domain. Hard red flags cap or zero the result."],
  ["Tier", "The score maps to a tier from A to D, with a confidence and robustness reading."],
];

const CLASSES = [
  ["DeFi protocol", "Fees, revenue, TVL and value accrual."],
  ["L1 or platform", "Ecosystem TVL, adoption and developer activity."],
  ["Monetary", "Scarcity and accumulation. No revenue expected."],
  ["Memecoin", "Distribution, liquidity and social attention."],
  ["Stablecoin", "Adoption and distribution, not price."],
];

const POST = "https://x.com/ethplorer/status/2080368802261254331";

export default function Home() {
  return (
    <div className="space-y-20 sm:space-y-24">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(appJsonLd()) }} />

      <section className="!mt-0 sm:pt-6">
        <h1 className="max-w-3xl text-[2.1rem] font-semibold leading-[1.1] text-white sm:text-[3.25rem]">
          Score any crypto token on the fundamentals that matter for its type.
        </h1>
        <p className="mt-5 max-w-2xl text-base leading-relaxed text-muted sm:text-lg">
          DYOR scores tokens on revenue, tokenomics and usage, and judges each one by its asset class, so Bitcoin is not
          measured like a DeFi app. Every score shows its working.
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Link href="/analyze" className="btn" data-track="cta" data-track-subject="hero-analyze">Analyze a token</Link>
          <Link href="/screener" className="btn-ghost" data-track="cta" data-track-subject="hero-screener">Open the screener</Link>
          <a href="#pricing" data-track="join_now" data-track-subject="hero" className="inline-flex min-h-[5rem] items-center justify-center rounded-xl bg-emerald-500 px-8 py-4 text-2xl font-semibold text-[#04101b] transition hover:bg-emerald-400">
            Join now
          </a>
          <Link href="/methodology" className="px-2 text-sm text-muted underline-offset-4 hover:text-white hover:underline" data-track="cta" data-track-subject="hero-methodology">How scoring works</Link>
        </div>

        {/* unsolicited public feedback on X from a source in the data stack */}
        <figure className="mt-14 max-w-3xl border-l-2 border-brand pl-5">
          <blockquote className="text-lg leading-relaxed text-white">
            Nice work, and thanks for including{" "}
            <a href={POST} target="_blank" rel="noopener noreferrer" className="text-brand hover:text-brand2">@ethplorer</a>{" "}
            in the data stack. We tested four projects in DYOR and found its risk signals broadly aligned with our own
            framework based on stablecoin reserves and the Printing-Press Index (PPI).
          </blockquote>
          <figcaption className="mt-3 text-sm text-muted">
            <a href={POST} target="_blank" rel="noopener noreferrer" className="font-medium text-white hover:text-brand">Ethplorer</a>,
            the Ethereum token explorer that supplies DYOR&apos;s holder data.{" "}
            <a href={POST} target="_blank" rel="noopener noreferrer" className="underline-offset-4 hover:text-white hover:underline">View the post on X</a>
          </figcaption>
        </figure>
      </section>

      {/* independent primers (Coin Bureau, Bankless) */}
      <section>
        <h2 className="section-title">Why fundamentals, why now</h2>
        <p className="mt-2 max-w-2xl text-sm text-muted">
          How the market has changed, how to research a token properly, and where it may go in 2027. Independent videos, not
          affiliated with DYOR.
        </p>
        <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          <VideoEmbed id="ymC44d3Godo" title="Crypto Has CHANGED (You Need To Know How)" by="Coin Bureau" />
          <VideoEmbed id="JbnZ4AzZ2ik" title="How to Research Crypto Like a Pro in 2026" by="Coin Bureau" />
          <VideoEmbed id="ftfKShZgCIo" title="The 6 Biggest Crypto Predictions for 2027" by="Bankless" />
        </div>
      </section>

      <section>
        <h2 className="section-title">What DYOR does</h2>
        <div className="mt-6 grid gap-x-12 md:grid-cols-2">
          {FEATURES.map((f) => (
            <Link key={f.href} href={f.href} className="group flex gap-4 border-t border-edge py-5">
              <f.icon className="mt-0.5 h-5 w-5 shrink-0 text-brand" strokeWidth={1.75} aria-hidden />
              <div>
                <h3 className="font-semibold text-white group-hover:text-brand">{f.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted">{f.body}</p>
              </div>
            </Link>
          ))}
          <div className="flex gap-4 border-t border-edge py-5">
            <Bot className="mt-0.5 h-5 w-5 shrink-0 text-brand" strokeWidth={1.75} aria-hidden />
            <div className="min-w-0">
            <h3 className="font-semibold text-white">For AI agents (MCP)</h3>
            <p className="mt-1.5 text-sm leading-relaxed text-muted">
              Claude, Cursor and other agents can call DYOR as tools through the hosted MCP server. Add it with one command:
            </p>
            <div className="mt-3 break-all rounded-lg border border-edge bg-panel px-3 py-2 font-mono text-xs text-white">claude mcp add --transport http dyor https://dyor.cryptoopsec.com/mcp</div>
            <Link href="/api-mcp" className="mt-3 inline-block text-sm font-medium text-brand hover:text-brand2">API and MCP docs</Link>
            </div>
          </div>
        </div>
      </section>

      <Pricing />

      <section>
        <h2 className="section-title">How it works</h2>
        <ol className="mt-6 grid gap-x-8 sm:grid-cols-2 lg:grid-cols-5">
          {STEPS.map(([h, b], i) => (
            <li key={h} className="border-t border-edge py-5">
              <div className="text-sm font-semibold text-white"><span className="tabular mr-2 text-brand">{i + 1}</span>{h}</div>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{b}</p>
            </li>
          ))}
        </ol>
      </section>

      <section>
        <h2 className="section-title">Each token is judged by its class</h2>
        <p className="mt-2 max-w-2xl text-sm text-muted">
          No protocol revenue is fatal for a DeFi app but expected for Bitcoin, so each class has its own scoring profile.
        </p>
        <dl className="mt-6 grid gap-x-8 sm:grid-cols-2 lg:grid-cols-5">
          {CLASSES.map(([label, desc]) => (
            <div key={label} className="border-t border-edge py-4">
              <dt className="font-semibold text-white">{label}</dt>
              <dd className="mt-1 text-sm text-muted">{desc}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="grid gap-x-12 gap-y-8 md:grid-cols-3">
        <div>
          <ShieldAlert className="h-6 w-6 text-brand" strokeWidth={1.75} aria-hidden />
          <h2 className="mt-3 text-lg font-semibold text-white">Hard disqualifiers</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            Some flaws cannot be averaged away. Extreme FDV to market cap, no audit on record, an unverified or honeypot
            contract, a live mint authority on a memecoin, or an abandoned project caps or zeroes the score. You can switch
            the gate off to see the raw number.
          </p>
        </div>
        <div>
          <Gauge className="h-6 w-6 text-brand" strokeWidth={1.75} aria-hidden />
          <h2 className="mt-3 text-lg font-semibold text-white">Confidence and robustness</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            Every score says how complete its data is and whether the tier holds when the weights change, so a thin or
            fragile result is labelled.
          </p>
        </div>
        <div>
          <LockOpen className="h-6 w-6 text-brand" strokeWidth={1.75} aria-hidden />
          <h2 className="mt-3 text-lg font-semibold text-white">Free to use</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            The analyzer, screener, compare view and token pages are free, need no account, and show everyone the same
            score. Paid <a href="#pricing" className="text-brand hover:text-brand2">plans</a> add API keys, agent access at
            volume and the Tools page.
          </p>
        </div>
      </section>

      <section className="flex flex-col items-start gap-4 border-t border-edge pt-8 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="text-lg font-semibold text-white">Search any token by name, symbol or contract address.</div>
          <div className="mt-1 text-sm text-muted">A research aid, not financial advice.</div>
        </div>
        <Link href="/analyze" className="btn whitespace-nowrap">Analyze a token</Link>
      </section>
    </div>
  );
}
