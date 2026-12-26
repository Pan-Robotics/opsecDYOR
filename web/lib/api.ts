const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8077";

export type Score = {
  token: string;
  raw_score: number | null;
  final_score: number | null;
  tier: string;
  gates_applied?: boolean;      // false: scored with the hard disqualifiers off (final = raw)
  raw_tier?: string;            // the tier of raw_score, i.e. with no gate at all
  coverage: number | null;
  features_present: number;
  features_total: number;
  tier_stability?: number | null;
  scale?: number;               // 100 — every score / domain score / coverage is 0 to 100
  confidence?: string;
  flags: string[];
  advisories: string[];
  domain_scores: Record<string, number | null>;
  class?: ClassInfo;
  market?: Market;
};

export type ClassInfo = {
  name: string;
  label: string;
  description: string;
  domains: string[];
  weights?: Record<string, number>;   // this class's domain weights (fractions)
  required_domains: string[];
};

export type Market = {
  price: number | null;
  market_cap: number | null;
  fdv: number | null;
  volume_24h: number | null;
  circulating_supply: number | null;
  total_supply: number | null;
  ath_change_pct: number | null;
  price_change_24h_pct: number | null;
} | null;

/** A coin a name or ticker could mean (the "which one?" picker). */
export type Candidate = {
  id: string;
  symbol: string;
  name: string;
  thumb?: string | null;
  market_cap_rank: number | null;
  market_cap: number | null;
  volume_24h: number | null;
  corroborated: boolean;   // DefiLlama lists it
  best?: boolean;
};

export type SearchResult = { query: string; kind: "text" | "address"; ambiguous: boolean; why: string; candidates: Candidate[] };

export type Resolved = {
  name: string;
  symbol: string;
  gecko_id: string;
  image?: string | null;
  matched_by: string;
  market_cap_rank: number | null;
  chains: string[];
  platforms: Record<string, string>;
  explorers: Record<string, string>;
  coingecko_url: string;
  links: {
    homepage?: string | null; github?: string | null; twitter?: string | null;
    reddit?: string | null; telegram?: string | null; discord?: string | null;
    whitepaper?: string | null; explorers?: string[];
  };
  alternatives?: Candidate[];   // other coins the query named exactly, best first
  why?: string;                 // how this one was chosen over them
};

export type RecordData = {
  features: Record<string, number>;
  market: Market;
  categories: string[] | null;
  feeds: Record<string, string> | null;
  sources?: Record<string, string | null> | null;   // feed → that source's page for this token
  matched?: Record<string, string> | null;          // feed → how that source was tied to this coin
  stale?: Record<string, string | null> | null;     // feed → date of the stored values carried forward
  github_account?: string | null;
  contract_verified: boolean | null;
  audited: boolean | null;
  vc: { num_backers: number | null; had_public_sale: boolean | null };
  class: ClassInfo;
};

// --- the working behind the score (dyor/explain.py) ---------------------------
export type ExplainInput = {
  key: string; label: string; value: number | boolean | number[] | string | null;
  unit: string; source: string;
};
export type ExplainFeature = {
  feature: string; label: string; meaning: string; domain: string; direction: string;
  source: string | null; feed_status: string | null;
  inputs: ExplainInput[]; formula: string | null;
  value: number | null; unit: string | null;
  percentile: number | null; reference_n: number | null;
  weight: number | null; contribution: number | null;
  status: "scored" | "missing"; missing_reason: string | null;
};
export type ExplainDomain = {
  domain: string; label: string; description: string;
  weight: number; weight_renormalized: number | null;
  features_total: number; features_scored: number;
  score: number | null; penalized: boolean; required: boolean; contribution: number | null;
};
export type ExplainGateRule = {
  rule: string; action: string; cap: number | null; active_on_open_data: boolean; tripped: boolean;
  evidence: { label: string; value: number | boolean | string | null; unit: string; threshold: string | null }[];
};
export type Explain = {
  method: { class: string; class_label: string; normalization: string; reference_anchored: boolean;
            penalize_missing_core: boolean; missing_core_penalty: number | null; scale: number };
  features: ExplainFeature[];
  domains: ExplainDomain[];
  gate: { applied?: boolean; rules: ExplainGateRule[]; flags: string[]; cap: number | null;
          raw_score: number | null; final_score: number | null };
  tier: { tier: string; thresholds: { label: string; min: number }[]; stability: number | null;
          confidence: string; coverage: { present: number; total: number; pct: number | null } };
};

export type Analysis = {
  query: string;
  scale?: number;
  summary?: string | null;
  resolved: Resolved | null;
  score: Score | null;
  record: RecordData;
  explain?: Explain | null;
  peer_count: number;
  rank: number | null;
  on_board?: boolean;                       // a stored row exists → /token/<id> is a permanent page
  source?: { kind: "stored"; run_id: string | null; collected_at: string | null };
  peers: Score[];
  errors: { token: string; source: string; error: string }[];
  ok: boolean;
};

export type TokenListing = {
  id: string; name: string; symbol: string; image?: string | null;
  class: string | null; class_label: string;
  final_score: number | null; tier: string; flags: string[];
  raw_score?: number | null; raw_tier?: string; gates_applied?: boolean;
  coverage: number | null; confidence: string;
};
export type TokenDetail = TokenListing & {
  domain_scores: Record<string, number | null>;
  features: Record<string, number | boolean | null>;
  percentiles: Record<string, number | null>;
  market: { price: number | null; market_cap: number | null; fdv: number | null; volume_24h: number | null; tvl: number | null };
  advisories: string[];
  audited: boolean | null;
  days_since_last_commit: number | null;
};
export type TokenIndex<T = TokenListing> = {
  scale: number; run_id: string | null; collected_at: string | null; count: number; tokens: T[];
};
export type CompareResult = {
  scale: number; run_id: string | null; collected_at: string | null; tokens: Analysis[]; missing: string[];
};

// --- server-side access (RSC, route handlers, sitemap, OG images) --------------------
// Inside the server the API is a loopback hop (API_URL); the public URL is the
// fallback so a local build still resolves. Never used in the browser bundle.
const SERVER_API = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8077";

async function serverGet<T>(path: string, revalidate: number | false): Promise<T | null> {
  try {
    const r = await fetch(`${SERVER_API}${path}`, revalidate === false ? { cache: "no-store" } : { next: { revalidate } });
    if (!r.ok) return null;
    return (await r.json()) as T;
  } catch {
    return null;
  }
}

export const serverApi = {
  tokens: (revalidate: number | false = 600) => serverGet<TokenIndex>("/api/tokens", revalidate),
  compare: (ids: string[], revalidate: number | false = 600) =>
    serverGet<CompareResult>(`/api/compare?ids=${encodeURIComponent(ids.join(","))}`, revalidate),
  token: (id: string, revalidate: number | false = 3600) =>
    serverGet<Analysis>(`/api/token?id=${encodeURIComponent(id)}`, revalidate),
  methodology: (revalidate: number | false = 3600) => serverGet<Methodology>("/api/methodology", revalidate),
};

export type GateRule = { action: string; cap?: number; threshold?: number; active_on_open_data: boolean };

export type Methodology = {
  scale?: number;               // 100 — tier thresholds and gate caps are 0 to 100
  weights: Record<string, number>;
  weights_note?: string;
  class_weights?: Record<string, Record<string, number>>;
  tiers: { label: string; min: number; color: string }[];
  gating: Record<string, GateRule>;
  reference: { treasury_10y_yield_pct: number; reference_date: string };
  domains: Record<string, { label: string; description: string }>;
  glossary: { key: string; label: string; meaning: string; direction: string }[];
  break_thesis: string[];
  classes: ClassInfo[];
  class_labels: Record<string, { label: string; description: string }>;
};

async function req<T>(path: string, method = "GET"): Promise<T> {
  const r = await fetch(`${API}${path}`, { method, cache: "no-store" });
  if (!r.ok) {
    const e = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(e.detail || `HTTP ${r.status}`);
  }
  return r.json();
}
const get = <T>(p: string) => req<T>(p, "GET");

function penaltyParam(p?: boolean) {
  return p === undefined ? "" : `&penalize_missing_core=${p}`;
}

export const api = {
  search: (q: string) => get<SearchResult>(`/api/search?q=${encodeURIComponent(q)}`),
  analyze: (q: string, peerMode = "stored", penalizeMissingCore?: boolean) =>
    get<Analysis>(
      `/api/analyze?q=${encodeURIComponent(q)}&peer_mode=${peerMode}${penaltyParam(penalizeMissingCore)}`),
  screener: (source = "sample", peerGroups = false, penalizeMissingCore?: boolean) =>
    get<{ source: string; count: number; results: Score[] }>(
      `/api/screener?source=${source}&peer_groups=${peerGroups}${penaltyParam(penalizeMissingCore)}`),
  narratives: (by = "market_cap_change_24h") =>
    get<{ by: string; rows: any[] }>(`/api/narratives?by=${by}`),
  methodology: () => get<Methodology>(`/api/methodology`),
  memo: (q: string, peerMode = "class") =>
    get<{ query: string; memo: string }>(`/api/memo?q=${encodeURIComponent(q)}&peer_mode=${peerMode}`),
  screenFilter: (params: Record<string, string>) =>
    get<{ matched: number; universe: number; results: ScreenRow[] }>(
      `/api/screen?${new URLSearchParams(params).toString()}`),
  portfolio: (tokens: string, peerMode = "class") =>
    get<PortfolioResult>(`/api/portfolio?tokens=${encodeURIComponent(tokens)}&peer_mode=${peerMode}`),
  barbell: (n = 5) => get<BarbellResult>(`/api/barbell?n=${n}`),
  backtest: () => get<BacktestResult>(`/api/backtest`),
  chart: (id: string, days = 30) =>
    get<ChartData>(`/api/chart?id=${encodeURIComponent(id)}&days=${days}`),
  openapi: () => get<OpenApiSchema>(`/openapi.json`),
  tokensDetail: (peerGroups = false, penalizeMissingCore?: boolean) =>
    get<TokenIndex<TokenDetail>>(`/api/tokens?detail=true&peer_groups=${peerGroups}${penaltyParam(penalizeMissingCore)}`),
  compare: (ids: string[]) => get<CompareResult>(`/api/compare?ids=${encodeURIComponent(ids.join(","))}`),
  tokens: () => get<TokenIndex>(`/api/tokens`),
  watchlistBoard: (ids: string[]) => get<WatchBoard>(`/api/watchlist/board?ids=${encodeURIComponent(ids.join(","))}`),
  deep: (id: string) => get<DeepData>(`/api/token/deep?id=${encodeURIComponent(id)}`),
};

export type WatchRow = {
  id: string; on_board: boolean; name?: string; symbol?: string | null; image?: string | null; class?: string | null;
  final_score?: number | null; tier?: string; flags?: string[];
  prev_score?: number | null; prev_tier?: string | null; change?: number | null;
  price?: number | null; price_change_24h_pct?: number | null;
  unlock_30d_share?: number | null; unlock_30d_usd?: number | null;
};
export type WatchBoard = { run_id: string | null; collected_at: string | null; previous_run: string | null; scale: number; tokens: WatchRow[] };

export type DeepData = {
  token: string; locked: boolean; upgrade?: string;
  unlocks?: {
    max_supply: number | null; total_12m: number; total_12m_share: number | null;
    months: { start: string; tokens: number; share: number | null }[];
    by_section: { label: string; tokens: number; share: number | null }[];
  } | null;
  history?: { date: string; score: number | null; tier: string }[];
  series?: Record<string, number | string | null>[];
  series_fields?: string[];
};

export type OpenApiParam = {
  name: string; in: string; required?: boolean;
  schema?: { default?: unknown; type?: string };
};
export type OpenApiOp = { summary?: string; description?: string; parameters?: OpenApiParam[] };
export type OpenApiSchema = { paths: Record<string, Record<string, OpenApiOp>> };

export type ChartData = {
  id: string; days: number; prices: [number, number][];
  first: number | null; last: number | null; change_pct: number | null;
};

export type ScreenRow = {
  token: string; class: string | null; score: number | null; tier: string;
  coverage: number | null; confidence: string; flags: string[];
};
export type PortfolioResult = {
  holdings: { token?: string; name?: string; symbol?: string; class?: string;
    score?: number | null; tier?: string | null; flags?: string[]; query?: string; error?: string }[];
  scored: number; tier_distribution: Record<string, number>;
  class_exposure: Record<string, number>; avg_score: number | null;
  flagged: string[]; notes: string[];
};
export type BarbellResult = {
  anchor: { token: string; tier: string | null; score: number | null };
  satellites: { token: string; class: string | null; score: number; tier: string }[];
  rationale: string;
  limited?: { satellites: number; asked: number; upgrade: string };
};
export type BacktestResult = {
  samples: number; tokens?: number; note: string;
  locked?: boolean; tiers?: string[]; upgrade?: string;
  by_tier?: Record<string, { n: number; avg_return: number; win_rate: number }>;
};
