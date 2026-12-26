import type { Metadata } from "next";
import { pageMeta } from "@/lib/seo";

export const metadata: Metadata = pageMeta({
  title: "Your watchlist",
  description: "The tokens you watch on DYOR: score, tier, the move since last week, gate flags and upcoming unlocks.",
  path: "/watchlist",
  noindex: true,
});

export default function WatchlistLayout({ children }: { children: React.ReactNode }) {
  return children;
}
