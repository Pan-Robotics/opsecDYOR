// The hard-disqualifier switch. Every score the API returns carries both views:
// `final_score` / `tier` with the gates applied, `raw_score` / `raw_tier` with
// none. Turning the gates off is a pure re-labelling of data already loaded, so
// it is instant and never re-runs a live analysis.
import type { Analysis, Score, TokenListing } from "./api";

export const GATES_KEY = "gates:on";

/** A score shown with the gates off: the raw score and its tier. */
export function ungateScore<T extends Score>(s: T): T {
  if (s.gates_applied === false || s.raw_score === undefined) return s;
  return { ...s, final_score: s.raw_score, tier: s.raw_tier ?? s.tier, gates_applied: false };
}

/** A board row shown with the gates off. Rows from before the switch existed
 *  carry no raw score and are left as they are. */
export function ungateRow<T extends TokenListing>(r: T): T {
  if (r.raw_score === undefined || r.gates_applied === false) return r;
  return { ...r, final_score: r.raw_score, tier: r.raw_tier ?? r.tier, gates_applied: false };
}

const byScore = (a: { final_score: number | null }, b: { final_score: number | null }) =>
  (b.final_score ?? -1) - (a.final_score ?? -1);

/** A whole analysis shown with the gates off: score, peers (re-ranked), ledger. */
export function ungateAnalysis(a: Analysis): Analysis {
  if (!a.score || a.score.gates_applied === false || a.score.raw_score === undefined) return a;
  const score = ungateScore(a.score);
  const peers = a.peers.map(ungateScore).sort(byScore);
  const idx = peers.findIndex((p) => p.token === score.token);
  const explain = a.explain
    ? {
        ...a.explain,
        gate: { ...a.explain.gate, applied: false, cap: null, final_score: a.explain.gate.raw_score },
        tier: { ...a.explain.tier, tier: score.tier },
      }
    : a.explain;
  return { ...a, score, peers, explain, rank: idx >= 0 ? idx + 1 : a.rank };
}

export function sortRows<T extends TokenListing>(rows: T[]): T[] {
  return [...rows].sort(byScore);
}
