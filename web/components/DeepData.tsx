"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Lock } from "lucide-react";
import { api, type DeepData as Deep } from "@/lib/api";
import { metricByKey, fmtMetric } from "@/lib/metrics";
import { Spinner } from "./ui";

const GOLD = "#c9a31d";
const GRID = "#1c2c3f";

// Shape-only sample for the locked preview (blurred, hidden from assistive tech): never real data.
const SAMPLE: Deep = {
  token: "sample", locked: false,
  history: Array.from({ length: 10 }, (_, i) => ({ date: `2026-${String(i + 1).padStart(2, "0")}-01`, score: 52 + Math.sin(i / 1.7) * 9 + i, tier: "B" })),
  unlocks: { max_supply: 1, total_12m: 1, total_12m_share: 0.11,
    months: Array.from({ length: 12 }, (_, i) => ({ start: `m${i}`, tokens: 1, share: [0.004, 0.004, 0.03, 0.004, 0.004, 0.004, 0.02, 0.004, 0.004, 0.004, 0.025, 0.004][i] })),
    by_section: [{ label: "Investors", tokens: 1, share: 0.06 }, { label: "Team", tokens: 1, share: 0.04 }, { label: "Treasury", tokens: 1, share: 0.01 }] },
  series: Array.from({ length: 10 }, (_, i) => ({ date: `d${i}`, dev_activity: 4 + Math.cos(i) * 2, watchlist_users: 1e5 + i * 4e3, social_sentiment: 0.7 + Math.sin(i) * 0.05 })),
  series_fields: ["dev_activity", "watchlist_users", "social_sentiment"],
};

/** Deeper data: score history, the 12-month unlock calendar and key figures over time. Paid plans; a blurred preview otherwise. */
export default function DeepData({ id }: { id: string }) {
  const [d, setD] = useState<Deep | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api.deep(id).then((x) => { if (alive) setD(x); }).catch((e) => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [id]);

  return (
    <section className="card space-y-4" aria-labelledby="deep-title">
      <div>
        <h2 id="deep-title" className="font-semibold text-white">Deeper data</h2>
        <p className="mt-1 text-xs text-muted">How the score and the figures behind it moved across the weekly runs, and what unlocks over the next year.</p>
      </div>
      {error && <p className="text-sm text-rose-300">{error}</p>}
      {!d && !error && <Spinner />}
      {d?.locked && (
        <div className="relative">
          <div className="pointer-events-none select-none blur-[6px]" aria-hidden><Panels d={SAMPLE} /></div>
          <div className="absolute inset-0 flex items-center justify-center p-4">
            <div className="max-w-sm rounded-lg border border-edge bg-bg/95 p-5 text-center">
              <Lock className="mx-auto h-5 w-5 text-brand" aria-hidden />
              <p className="mt-2 font-semibold text-white">Deeper data comes with Pro</p>
              <p className="mt-1 text-sm text-muted">Score history, the 12-month unlock calendar, and developer and social figures over time, for every token.</p>
              <Link href="/pricing" className="btn mt-3 inline-flex">See plans</Link>
            </div>
          </div>
        </div>
      )}
      {d && !d.locked && <Panels d={d} />}
    </section>
  );
}

function Panels({ d }: { d: Deep }) {
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <ScoreHistory h={d.history ?? []} />
      <Unlocks u={d.unlocks ?? null} />
      <div className="lg:col-span-2"><Series rows={d.series ?? []} fields={d.series_fields ?? []} /></div>
    </div>
  );
}

function ScoreHistory({ h }: { h: NonNullable<Deep["history"]> }) {
  const pts = h.filter((p) => p.score !== null) as { date: string; score: number; tier: string }[];
  const W = 480, H = 160, P = 8;
  const x = (i: number) => P + (pts.length < 2 ? 0 : (i / (pts.length - 1)) * (W - 2 * P));
  const y = (v: number) => H - P - (v / 100) * (H - 2 * P);
  return (
    <div>
      <h3 className="text-sm font-medium text-white">Score history</h3>
      {pts.length < 2 ? (
        <p className="mt-2 text-sm text-muted">{pts.length ? `One run so far (${pts[0].score.toFixed(1)}, tier ${pts[0].tier}). ` : ""}History builds up as the weekly runs accumulate.</p>
      ) : (
        <>
          <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 h-40 w-full" role="img"
            aria-label={`Score from ${pts[0].score.toFixed(1)} on ${pts[0].date} to ${pts[pts.length - 1].score.toFixed(1)} on ${pts[pts.length - 1].date}`}>
            {[40, 60, 80].map((t) => (
              <g key={t}>
                <line x1={P} x2={W - P} y1={y(t)} y2={y(t)} stroke={GRID} strokeWidth={1} vectorEffect="non-scaling-stroke" />
                <text x={W - P} y={y(t) - 3} textAnchor="end" fontSize={10} fill="#7e96b8">{t === 80 ? "A" : t === 60 ? "B" : "C"} {t}</text>
              </g>
            ))}
            <polyline points={pts.map((p, i) => `${x(i)},${y(p.score)}`).join(" ")} fill="none" stroke={GOLD} strokeWidth={2}
              vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
            {pts.map((p, i) => (
              <g key={p.date + i}>
                <circle cx={x(i)} cy={y(p.score)} r={10} fill="transparent"><title>{`${p.date}: ${p.score.toFixed(1)}, tier ${p.tier}`}</title></circle>
                <circle cx={x(i)} cy={y(p.score)} r={i === pts.length - 1 ? 4 : 2.5} fill={GOLD} stroke="#050f19" strokeWidth={2} pointerEvents="none" />
              </g>
            ))}
          </svg>
          <div className="flex justify-between text-xs text-muted tabular"><span>{pts[0].date}</span><span>now {pts[pts.length - 1].score.toFixed(1)}, tier {pts[pts.length - 1].tier}</span></div>
        </>
      )}
    </div>
  );
}

const pct = (s: number | null | undefined, d = 1) => (s == null ? "n/a" : `${(s * 100).toFixed(d)}%`);
const monthLabel = (iso: string) => (/^\d{4}-\d{2}/.test(iso) ? new Date(iso + "T00:00:00Z").toLocaleDateString(undefined, { month: "short", timeZone: "UTC" }) : "");

function Unlocks({ u }: { u: Deep["unlocks"] }) {
  if (!u) {
    return (
      <div>
        <h3 className="text-sm font-medium text-white">Unlocks, next 12 months</h3>
        <p className="mt-2 text-sm text-muted">No vesting schedule for this token in DefiLlama&apos;s unlock data. Monetary coins and stablecoins have none by design.</p>
      </div>
    );
  }
  const max = Math.max(...u.months.map((m) => m.share ?? 0), 0.0001);
  const W = 480, H = 140, gap = 2, bw = (W - gap * 11) / 12;
  return (
    <div>
      <h3 className="text-sm font-medium text-white">Unlocks, next 12 months</h3>
      <p className="mt-1 text-xs text-muted">{pct(u.total_12m_share)} of max supply unlocks over the year, by month (vesting only; farming and staking issuance excluded).</p>
      <svg viewBox={`0 0 ${W} ${H + 14}`} className="mt-2 h-40 w-full" role="img" aria-label="Monthly unlocks as a share of max supply">
        <line x1={0} x2={W} y1={H} y2={H} stroke={GRID} strokeWidth={1} />
        {u.months.map((m, i) => {
          const h = ((m.share ?? 0) / max) * (H - 4);
          const bx = i * (bw + gap);
          return (
            <g key={m.start + i}>
              <rect x={bx} y={0} width={bw} height={H} fill="transparent"><title>{`${m.start}: ${pct(m.share, 2)} of max supply`}</title></rect>
              {h > 0.5 && <path d={`M${bx},${H} V${H - h + Math.min(4, h)} q0,-${Math.min(4, h)} ${Math.min(4, bw / 2)},-${Math.min(4, h)} H${bx + bw - Math.min(4, bw / 2)} q${Math.min(4, bw / 2)},0 ${Math.min(4, bw / 2)},${Math.min(4, h)} V${H} Z`} fill={GOLD} pointerEvents="none" />}
              <text x={bx + bw / 2} y={H + 12} textAnchor="middle" fontSize={10} fill="#7e96b8">{monthLabel(m.start)}</text>
            </g>
          );
        })}
      </svg>
      {u.by_section.length > 0 && (
        <ul className="mt-2 divide-y divide-edge/60 text-sm">
          {u.by_section.slice(0, 6).map((s) => (
            <li key={s.label} className="flex justify-between py-1"><span className="text-muted">{s.label}</span><span className="tabular text-white">{pct(s.share)}</span></li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Spark({ vals }: { vals: (number | null)[] }) {
  const pts = vals.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] !== null);
  if (pts.length < 2) return <div className="h-10" />;
  const ys = pts.map((p) => p[1]); const lo = Math.min(...ys), hi = Math.max(...ys), span = hi - lo || 1;
  const W = 160, H = 40, P = 3, n = vals.length - 1 || 1;
  const line = pts.map(([i, v]) => `${P + (i / n) * (W - 2 * P)},${H - P - ((v - lo) / span) * (H - 2 * P)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-10 w-full" preserveAspectRatio="none" aria-hidden>
      <polyline points={line} fill="none" stroke={GOLD} strokeWidth={2} vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function Series({ rows, fields }: { rows: NonNullable<Deep["series"]>; fields: string[] }) {
  if (!fields.length || rows.length < 1) {
    return <div><h3 className="text-sm font-medium text-white">Figures over time</h3><p className="mt-2 text-sm text-muted">No stored figures for this token yet.</p></div>;
  }
  const num = (v: unknown) => (typeof v === "number" ? v : null);
  return (
    <div>
      <h3 className="text-sm font-medium text-white">Figures over time</h3>
      <div className="mt-2 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        {fields.map((f) => {
          const m = metricByKey(f);
          const vals = rows.map((r) => num(r[f]));
          const last = [...vals].reverse().find((v) => v !== null) ?? null;
          return (
            <div key={f} title={m?.blurb}>
              <div className="text-xs text-muted">{m?.label ?? f}</div>
              <div className="tabular text-sm text-white">{fmtMetric(last, m?.unit)}</div>
              <Spark vals={vals} />
            </div>
          );
        })}
      </div>
      <details className="mt-3 text-xs text-muted">
        <summary className="cursor-pointer hover:text-white">Show the numbers</summary>
        <div className="scroll-x mt-2"><table className="w-full text-xs tabular">
          <thead><tr className="border-b border-edge text-left"><th className="p-1.5">Run</th>{fields.map((f) => <th key={f} className="p-1.5">{metricByKey(f)?.label ?? f}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i} className="border-b border-edge/60"><td className="p-1.5">{String(r.date)}</td>{fields.map((f) => <td key={f} className="p-1.5 text-white">{fmtMetric(num(r[f]), metricByKey(f)?.unit)}</td>)}</tr>
          ))}</tbody>
        </table></div>
      </details>
    </div>
  );
}
