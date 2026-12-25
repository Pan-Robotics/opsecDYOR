"use client";
import { useEffect, useRef } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useAppStateHydrated } from "./AppState";
import GatesToggle, { useGates } from "./GatesToggle";

// The compare page renders on the server from its URL, so the shared gates switch
// is mirrored into ?gates=off. A shared ?gates=off link opens with the gates off;
// otherwise the switch drives the URL.
export default function CompareGates({ off }: { off: boolean }) {
  const hydrated = useAppStateHydrated();
  const [on, setOn] = useGates();
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const adopted = useRef(false);
  useEffect(() => {
    if (!hydrated) return;
    if (!adopted.current) {
      adopted.current = true;
      // An explicit ?gates=off (a shared link) wins; no parameter leaves the
      // visitor's own switch in charge.
      if (off && on) { setOn(false); return; }
    }
    if (on === !off) return;
    const next = new URLSearchParams(params.toString());
    if (on) next.delete("gates"); else next.set("gates", "off");
    const qs = next.toString();
    router.replace(qs ? `${path}?${qs}` : path, { scroll: false });
  }, [hydrated, on, off, params, path, router, setOn]);
  return <GatesToggle />;
}
