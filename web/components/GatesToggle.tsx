"use client";

import { useStickyState } from "./AppState";
import { GATES_KEY } from "@/lib/gates";

/** One switch, shared by every page (screener, analyze, token, compare). */
export function useGates(): [boolean, (v: boolean) => void] {
  const [on, setOn] = useStickyState<boolean>(GATES_KEY, true);
  return [on, setOn];
}

export default function GatesToggle({ className = "" }: { className?: string }) {
  const [on, setOn] = useGates();
  return (
    <label className={`inline-flex cursor-pointer select-none items-center gap-2 text-sm ${className}`}
           title="Hard disqualifiers cap or zero a score (dead token, extreme dilution, honeypot ...). Switch them off to see the score on the numbers alone.">
      <button
        type="button"
        role="switch"
        aria-checked={on}
        onClick={() => setOn(!on)}
        className={`relative h-5 w-9 shrink-0 rounded-full border transition-colors ${on ? "border-brand bg-brand/80" : "border-edge bg-panel2"}`}
      >
        <span className={`absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white transition-all ${on ? "left-[1.1rem]" : "left-0.5"}`} />
      </button>
      <span className={on ? "text-white" : "text-amber-300"}>
        Hard disqualifiers {on ? "on" : "off"}
      </span>
    </label>
  );
}
