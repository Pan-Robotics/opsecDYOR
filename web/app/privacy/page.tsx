import type { Metadata } from "next";
import Link from "next/link";
import { pageMeta } from "@/lib/seo";
import { PrivacyChoices } from "@/components/AdConsent";

export const metadata: Metadata = pageMeta({
  title: "Privacy",
  description: "What DYOR and CryptoOpsec accounts record, the cookie-free visit counts, and the optional X ad pixel you can allow or refuse.",
  path: "/privacy",
});

export default function PrivacyPage() {
  return (
    <article className="mx-auto max-w-2xl space-y-6 text-sm leading-relaxed text-slate-300">
      <h1 className="text-2xl font-semibold text-white sm:text-3xl">Privacy</h1>

      <section className="space-y-2">
        <h2 className="section-title">Visit counts</h2>
        <p>
          Page views and a few actions (running an analysis, sharing a report) are counted by our own accounts service
          without cookies. Each record keeps the page, the referring site, campaign tags from the link, country, device
          type and browser family. The visitor key is a hash that changes every day, so visits cannot be linked across days.
          Browsers that send Global Privacy Control or Do Not Track send nothing. Counts are kept for 400 days.
        </p>
      </section>

      <section className="space-y-2">
        <h2 className="section-title">X ad pixel (only if you allow it)</h2>
        <p>
          We run ads on X. If you choose Allow, this site loads X&apos;s pixel, which lets X tell us whether people who
          saw or clicked an ad came here, signed up, joined the waitlist or bought a plan. X may set its own cookies and
          receives your IP address and browser details under{" "}
          <a href="https://x.com/en/privacy" className="text-brand hover:text-brand2">X&apos;s privacy policy</a>. For
          a sign-up, waitlist join or purchase we pass X only the kind of event, a random event id and, for a purchase,
          the amount and currency. We never send your wallet address, handle, email or account id.
        </p>
        <p>
          If you choose No thanks, or your browser sends Global Privacy Control or Do Not Track, nothing is loaded from X.
          Your choice is kept for six months in a cookie shared by the CryptoOpsec sites. You can change it at any time: <PrivacyChoices />.
        </p>
      </section>

      <section className="space-y-2">
        <h2 className="section-title">Your account</h2>
        <p>
          Signing in uses your wallet; there is no password or email. The account keeps the wallet addresses you link,
          your handle, signed-in sessions (with a hashed IP address, browser family and country), your watchlist and
          alert channels, any waitlist request and the contact you gave with it, and payment records. Card payments are
          handled by Stripe, and we never see the card number; for stablecoin payments we keep the transaction hash and
          paying address. You can export or delete the account from the{" "}
          <Link href="https://accounts.cryptoopsec.com/account" className="text-brand hover:text-brand2">account page</Link>.
        </p>
      </section>
    </article>
  );
}
