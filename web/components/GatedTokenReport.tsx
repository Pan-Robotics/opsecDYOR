"use client";

import type { Analysis } from "@/lib/api";
import { ungateAnalysis } from "@/lib/gates";
import GatesToggle, { useGates } from "./GatesToggle";
import TokenReport from "./TokenReport";

/** TokenReport behind the hard-disqualifier switch. The server render (and a
 *  first visit) shows the gated score; switching re-labels the loaded data. */
export default function GatedTokenReport(props: { a: Analysis; headingTag?: "h1" | "h2"; permalink?: boolean }) {
  const [on] = useGates();
  const a = on ? props.a : ungateAnalysis(props.a);
  return (
    <div className="space-y-3">
      <div className="flex justify-end"><GatesToggle /></div>
      <TokenReport {...props} a={a} />
    </div>
  );
}
