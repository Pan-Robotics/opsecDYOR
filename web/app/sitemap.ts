import type { MetadataRoute } from "next";
import { serverApi } from "@/lib/api";
import { SITE } from "@/lib/seo";

// Regenerated hourly: the token list changes with the weekly refresh and
// in-place live refreshes move lastModified.
export const revalidate = 3600;

// data: the page shows the stored board, so it changes when the board does and
// takes the board's collected_at. The rest carry no lastmod: stamping them with
// the request time (as before) made every fetch claim a change, and search
// engines stop trusting a sitemap's lastmod once it is always "now".
const STATIC: { path: string; priority: number; changeFrequency: MetadataRoute.Sitemap[number]["changeFrequency"]; data?: boolean }[] = [
  { path: "/", priority: 1.0, changeFrequency: "weekly", data: true },
  { path: "/analyze", priority: 0.9, changeFrequency: "weekly" },
  { path: "/tokens", priority: 0.9, changeFrequency: "weekly", data: true },
  { path: "/screener", priority: 0.8, changeFrequency: "weekly", data: true },
  { path: "/compare", priority: 0.7, changeFrequency: "weekly" },
  { path: "/methodology", priority: 0.8, changeFrequency: "monthly" },
  { path: "/api-mcp", priority: 0.7, changeFrequency: "monthly" },
  { path: "/tools", priority: 0.6, changeFrequency: "monthly" },
  { path: "/narratives", priority: 0.6, changeFrequency: "daily" },
  { path: "/pricing", priority: 0.7, changeFrequency: "monthly" },
  { path: "/privacy", priority: 0.2, changeFrequency: "yearly" },
];

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const index = await serverApi.tokens(3600);
  const lastMod = index?.collected_at ? new Date(index.collected_at) : undefined;
  const entries: MetadataRoute.Sitemap = STATIC.map((s) => ({
    url: `${SITE.url}${s.path}`, ...(s.data && lastMod ? { lastModified: lastMod } : {}),
    changeFrequency: s.changeFrequency, priority: s.priority,
  }));
  for (const t of index?.tokens ?? []) {
    entries.push({
      url: `${SITE.url}/token/${encodeURIComponent(t.id)}`,
      ...(lastMod ? { lastModified: lastMod } : {}),
      changeFrequency: "weekly",
      // majors and qualified tiers first in a crawler's budget
      priority: t.tier?.startsWith("A") || t.tier?.startsWith("B") ? 0.8 : 0.6,
    });
  }
  return entries;
}
