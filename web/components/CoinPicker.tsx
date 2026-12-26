"use client";
import { useEffect, useRef, useState } from "react";
import type { Candidate } from "@/lib/api";
import { fmtUsd } from "@/components/ui";

// "Which one did you mean?" A ticker is not an identity (ARROW is four unrelated
// coins), so when a name or ticker matches several, the person picks. Best match
// first; arrow keys, Enter and Escape work; a click outside closes it.
export default function CoinPicker({ query, why, candidates, onPick, onClose }: {
  query: string;
  why: string;
  candidates: Candidate[];
  onPick: (c: Candidate) => void;
  onClose: () => void;
}) {
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);

  useEffect(() => { list.current?.focus(); }, []);
  useEffect(() => {
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) onClose(); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [onClose]);

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(candidates.length - 1, i + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(0, i - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); onPick(candidates[active]); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  }

  return (
    <div ref={box} className="absolute left-0 right-0 top-full z-20 mt-1 overflow-hidden rounded-lg border border-edge bg-panel shadow-xl">
      <div className="border-b border-edge px-3 py-2 text-xs text-muted">
        <span className="text-white">{candidates.length} coins match &ldquo;{query}&rdquo;.</span> Which one do you mean?
      </div>
      <ul ref={list} role="listbox" tabIndex={-1} aria-label={`Coins matching ${query}`} onKeyDown={onKey}
        aria-activedescendant={`pick-${active}`} className="max-h-80 overflow-y-auto outline-none">
        {candidates.map((c, i) => (
          <li key={c.id} id={`pick-${i}`} role="option" aria-selected={i === active}>
            <button type="button" onClick={() => onPick(c)} onMouseEnter={() => setActive(i)}
              className={`flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm ${i === active ? "bg-panel2" : ""}`}>
              {c.thumb
                // eslint-disable-next-line @next/next/no-img-element
                ? <img src={c.thumb} alt="" width={22} height={22} className="h-[22px] w-[22px] shrink-0 rounded-full" />
                : <span className="h-[22px] w-[22px] shrink-0 rounded-full bg-panel2" />}
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2">
                  <span className="font-medium text-white">{c.name}</span>
                  <span className="text-xs text-muted">{c.symbol}</span>
                  {c.best && <span className="pill border border-brand/50 bg-brand/10 text-[10px] text-brand">Best match</span>}
                  {c.corroborated && <span className="text-[11px] text-emerald-300/90">on DefiLlama</span>}
                </span>
                <span className="block truncate text-xs text-muted">
                  {c.market_cap ? `${fmtUsd(c.market_cap)} market cap` : "no market cap"}
                  {" · "}{c.volume_24h ? `${fmtUsd(c.volume_24h)} traded in 24 h` : "no recent trading"}
                  {" · "}<code className="text-muted/80">{c.id}</code>
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      {why && <div className="border-t border-edge px-3 py-2 text-[11px] text-muted">Best match: {why}.</div>}
    </div>
  );
}
