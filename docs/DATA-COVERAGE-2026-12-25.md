# Data-Source Coverage Pass — 2026-12-25

**Goal:** more coverage off Ethereum, above all for L1s and for Solana and
Ethereum tokens, using only keyless sources.

**Method.** I probed each candidate live, then ran the production universe
(123 tokens) through the new collector in an isolated copy (`/root/dyor-ci`)
with nothing persisted. Santiment was stubbed out so the run spent no quota;
its stored values were put back before comparing. The baseline is production
run `20261220T033931610482Z`.

## Result

**Feature slots present: 939 / 1708 (55%) → 1268 / 1708 (74%).**

| Class (n) | Feature | Before | After | Source |
|---|---|---|---|---|
| defi (66) | unlock_overhang, unlock_pct_of_volume | 0 | 50 | DefiLlama unlock datasets |
| | top10_concentration | 42 | 64 | GoPlus (Solana, other EVM chains) |
| | dex_liquidity (new) | — | 61 | DexScreener |
| | watchlist_growth (new) | — | 65 | store history |
| l1 (17) | unlock_overhang | 0 | 14 | DefiLlama unlock datasets |
| | inflation_rate (back in spec) | — | 4 | Coin Metrics |
| | address_growth | 7 | 9 | Coin Metrics, growthepie |
| | watchlist_growth | — | 17 | store history |
| meme (14) | top10_concentration | 8 | 13 | GoPlus (native Solana mints) |
| | dex_liquidity | — | 13 | DexScreener |
| monetary (12) | inflation_rate | — | 5 | Coin Metrics |
| | address_growth | 3 | 5 | Coin Metrics |

**Gates:** apart from one live-data flag (stakewise, $8 of 24h volume →
`dead_token`), no token picked up a new flag. In particular, nothing tripped
`unverified_contract` via GoPlus, `honeypot`, or the memecoin `supply_control`
cap.

## Sources

| Source | What it gives | Keyless limit | Notes |
|---|---|---|---|
| GoPlus | top holders, holder count, source verification, honeypot / sell tax, mint & freeze authority | ~12/min paced | It throttles with **HTTP 200 + `code: 4029`**. These replies are retried and then raised, never cached as "not indexed". Solana mints are case-sensitive: platform addresses are now lowercased only when they are hex. |
| DefiLlama `defillama-datasets.llama.fi/emissions/*` | full vesting schedules | static files | The `/emissions` API is 402, but the bucket is free. Matching uses gecko_id or contract address, never name. Farming / staking / burned / liquidity sections are issuance, not vesting. |
| Coin Metrics community | AdrActCnt, SplyCur | 16 native coins | No SOL, DOT, BNB, XTZ or NEO. Inflation is annualised over at least 180 days of supply history. |
| growthepie | daily active addresses, ~25 L2s | one file | 90 days of history. |
| DexScreener | pool liquidity per token | 300/min | Liquidity is summed over pools where the token is base or quote. |
| Store history | `watchlist_growth` | free | Compared against the stored record nearest 28 days old, within a 21–42 day window. |

Rejected: Blockscout (Cloudflare challenge). Public Solana RPC
`getTokenLargestAccounts` was also rejected (rate-limited; GoPlus covers it).

## Order of precedence

Each feature takes its primary feed first; the secondary feed fills only a
gap. The feed that actually supplied a value is recorded per token in
`_inputs.feature_sources`, and the ledger labels it from there.

- `top10_concentration`: Ethplorer, then GoPlus. GoPlus runs alone for a token
  native to another chain, because an Ethereum wrapper's holders are bridges
  and CEXs.
- `contract_verified`: Sourcify True stands, else GoPlus `is_open_source`.
- `address_growth`: Santiment (the baskets were built on it), then Coin
  Metrics, then growthepie, all using the same early-vs-late-third reduction.
- unlocks: DefiLlama datasets, then CryptoRank (off unless a key is set).

## After deploy

The reference baskets carry none of the new features until `dyor reference`
rebuilds them. Until then those features are shown but not scored. After the
rebuild every score re-anchors once. The pre-rebuild moves in the dry run
(top: zcash −21 on Coin Metrics address growth; the Solana memecoins +15 to
+20 on native holder data) mix the new feeds with five days of live drift.
