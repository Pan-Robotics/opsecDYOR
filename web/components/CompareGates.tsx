"use client";
import { useEffect } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useAppStateHydrated } from "./AppState";
import GatesToggle, { useGates } from "./GatesToggle";

// The compare page renders on the server from its URL, so the shared gates switch
// is mirrored into ?gates=off (and back) whenever the two disagree.
export default function CompareGates({ off }: { off: boolean }) {
  const hydrated = useAppStateHydrated();
  const [on] = useGates();
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  useEffect(() => {
    if (!hydrated || on === !off) return;
    const next = new URLSearchParams(params.toString());
    if (on) next.delete("gates"); else next.set("gates", "off");
    const qs = next.toString();
    router.replace(qs ? `${path}?${qs}` : path, { scroll: false });
  }, [hydrated, on, off, params, path, router]);
  return <GatesToggle />;
}
