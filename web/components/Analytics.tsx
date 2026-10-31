"use client";
import { useEffect } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { pageview, track } from "@/lib/analytics";

// Page views on every client-side navigation, plus two click conventions:
//   data-track="name" (and data-track-subject="...") on any element counts a feature action;
//   a link to another site counts as an outbound click with its host.
export default function Analytics() {
  const path = usePathname();
  const params = useSearchParams();
  const qs = params.toString();

  useEffect(() => {
    const subject = path === "/analyze" ? params.get("q") : path === "/compare" ? params.get("tokens") : null;
    pageview(path, params, subject);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, qs]);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      const target = e.target as Element | null;
      const tagged = target?.closest<HTMLElement>("[data-track]");
      if (tagged) { track(tagged.dataset.track!, tagged.dataset.trackSubject ?? null); return; }
      const a = target?.closest<HTMLAnchorElement>("a[href]");
      if (!a) return;
      try {
        const u = new URL(a.href, window.location.href);
        if ((u.protocol === "https:" || u.protocol === "http:") && u.host !== window.location.host) track("outbound", u.hostname.replace(/^www\./, ""));
      } catch { /* not a URL */ }
    };
    document.addEventListener("click", onClick, { capture: true });
    return () => document.removeEventListener("click", onClick, { capture: true });
  }, []);

  return null;
}
